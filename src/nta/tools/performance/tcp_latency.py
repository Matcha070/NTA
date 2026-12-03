"""tcp_latency — วัดเวลาด้วยการ "จับมือ TCP" หลายครั้ง ใช้แทน ping เมื่อปลายทางบล็อก ICMP

แนวคิด:
- SYN → SYN-ACK ใช้เวลา ≈ 1 รอบไป-กลับ (RTT) เท่ากับที่ ping วัด
- server ที่ให้บริการเว็บ/เกม ต้องรับการจับมืออยู่แล้ว → วัดได้แม้ ping ถูกบล็อก
- จับมือแล้ววางสายทันที ไม่ส่งข้อมูล · ทีละ 1 port · 1–10 ครั้ง (ไม่ทำ port scan)
- เว็บที่ใช้ CDN: เวลาที่ได้คือถึง "ด่านหน้า" ที่ใกล้เรา ไม่ใช่ server ต้นทาง
"""

import time

from nta.models import ToolResult
from nta.resolve import resolve_host as _resolve
from nta.stats import latency_stats, spread_stats
from nta.tools.connectivity.ping import AVG_WARN_MS, JITTER_WARN_MS, LOSS_WARN_PCT
from nta.tools.connectivity.tcp import FAILURE_TEXT, SERVICES, connect_once, tcp_label
from nta.validation import InvalidInput, validate_count, validate_port, validate_target

TOOL = "tcp_latency"
DEFAULT_PORT = 443
DEFAULT_COUNT = 5
# Windows ส่ง SYN ซ้ำ 2 รอบหลังได้ RST → กว่าจะรู้ว่า refused ใช้ ~2.05 วิ (วัดจริง)
# จึงต้อง > 2 วิ ไม่งั้นรายงาน timeout ผิด · 10 ครั้ง × (2.5 + 0.2) ≈ 27 วิ ไม่เกินกรอบ 30 วิ
CONNECT_TIMEOUT_S = 2.5
PAUSE_S = 0.2  # เว้นระหว่างครั้ง ไม่รัวใส่ server


def summarize_tcp_latency(
    target: str, ip: str, port: int, attempts: list[dict], duration_ms: int = 0
) -> ToolResult:
    """attempts: ผลของ connect_once ทีละครั้ง ตามลำดับ"""
    sent = len(attempts)
    rtts = [a["ms"] for a in attempts if a["state"] == "open"]
    received = len(rtts)
    loss_pct = round((sent - received) / sent * 100, 1) if sent else 0
    stats = {**latency_stats(rtts), **spread_stats(rtts)}
    service = SERVICES.get(port)
    door = f"port {port}" + (f" ({service})" if service else "")
    who = target if target == ip else f"{target} ({ip})"
    problems: list[str] = []

    if received == 0:
        first = attempts[0] if attempts else {"state": "error", "detail": "ไม่ได้ลองเลย"}
        state = first["state"]
        why = FAILURE_TEXT[state].format(timeout=CONNECT_TIMEOUT_S, detail=first.get("detail"))
        status = "fail"
        summary = f"{who} {door}: จับมือไม่สำเร็จเลย 0/{sent} — {why}"
    else:
        state = "open"
        summary = (
            f"{who} {door}: จับมือ {received}/{sent} · median {stats['median_ms']:g} ms · "
            f"avg {stats['avg_ms']} · p95 {stats['p95_ms']:g} · jitter {stats['jitter_ms']} · "
            f"ต่อไม่ติด {loss_pct:g}%"
        )
        if loss_pct > LOSS_WARN_PCT:
            problems.append("บางครั้งต่อไม่ติด")
        if stats["median_ms"] > AVG_WARN_MS:
            problems.append("ช้าตลอด")
        if stats["jitter_ms"] > JITTER_WARN_MS:
            problems.append("jitter สูง")
        status = "warn" if problems else "pass"
        if problems:
            summary += " ⚠️ " + ", ".join(problems)

    return ToolResult(
        tool=TOOL,
        target=tcp_label(target, port),
        status=status,
        summary=summary,
        data={
            "ip": ip,
            "port": port,
            "service": service,
            "state": state,
            "sent": sent,
            "received": received,
            "loss_pct": loss_pct,
            **stats,
            "problems": problems,
            "attempts": [a["state"] for a in attempts],
            "rtts_ms": rtts,
        },
        duration_ms=duration_ms,
    )


def _error(summary: str, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        status="error",
        summary=summary,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def tcp_latency(target: str, port: int = DEFAULT_PORT, count: int = DEFAULT_COUNT) -> ToolResult:
    """จับมือ TCP กับ target:port จำนวน count ครั้ง (1–10) แล้วสรุปเวลา"""
    t0 = time.perf_counter()
    try:
        host = validate_target(target)
        port = validate_port(port)
        count = validate_count(count)
    except InvalidInput as e:
        return _error(str(e), t0)

    try:
        ip = _resolve(host)
    except OSError:
        return ToolResult(
            tool=TOOL,
            target=tcp_label(host, port),
            status="fail",
            summary=f"แปลงชื่อ {host} เป็น IP ไม่ได้ — ปัญหา DNS หรือพิมพ์ชื่อผิด (ยังไม่ได้เชื่อมต่อ)",
            data={"ip": None, "port": port, "state": "dns_failed"},
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    attempts: list[dict] = []
    for i in range(count):
        if i:
            time.sleep(PAUSE_S)
        attempts.append(connect_once(ip, port, CONNECT_TIMEOUT_S))
        if attempts[-1]["state"] == "refused":
            break  # ประตูปิดแน่นอน เคาะซ้ำไม่มีประโยชน์

    duration_ms = int((time.perf_counter() - t0) * 1000)
    return summarize_tcp_latency(host, ip, port, attempts, duration_ms)
