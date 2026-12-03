"""ping_host — ขั้น [2]/[3] ของ bottom-up: ไปถึงปลายทางไหม ใช้เวลาเท่าไหร่ หายระหว่างทางไหม

แนวคิด (ไม่ผูกกับภาษาของ OS):
- ทำ DNS เองก่อน → ถ้าแปลงชื่อไม่ได้ รายงาน "ปัญหา DNS" ได้ตรงๆ
- ไม่เชื่อตัวเลขสรุปของ OS (Windows นับ "Destination host unreachable" เป็น "ได้รับ"!)
  → นับเองเฉพาะบรรทัดที่มีทั้ง TTL และเวลา ms = การตอบกลับจริง
- ping ไม่ผ่าน ≠ ปลายทางล่ม (หลายที่บล็อก ICMP) → ต้องยืนยันด้วย TCP
"""

import ipaddress
import re
import socket
import time

from nta.models import ToolResult
from nta.platform_cmds import CommandError, current_os, ping_cmd, run_command
from nta.stats import latency_stats
from nta.validation import InvalidInput, validate_count, validate_target

TOOL = "ping_host"

# เกณฑ์หยาบสำหรับ ping ครั้งเดียว — Phase 2 จะย้ายไป config.py และละเอียดขึ้นตามช่วงวัด
LOSS_WARN_PCT = 2
AVG_WARN_MS = 150
JITTER_WARN_MS = 30

_TTL = re.compile(r"ttl[=:]\s*\d+", re.IGNORECASE)
_TIME = re.compile(r"([=<])\s*(\d+(?:\.\d+)?)\s*ms\b", re.IGNORECASE)


def parse_ping(text: str) -> list[float]:
    """คืนเวลาไป-กลับ (ms) ของการตอบกลับจริงแต่ละครั้ง"""
    rtts = []
    for line in text.splitlines():
        if not _TTL.search(line):
            continue  # ไม่มี TTL = ไม่ใช่ echo reply จริง (timeout / unreachable / บรรทัดสรุป)
        m = _TIME.search(line)
        if m:
            op, value = m.groups()
            rtts.append(0.5 if op == "<" else float(value))  # Windows "time<1ms"
    return rtts


def summarize_ping(
    target: str, ip: str, sent: int, rtts: list[float], duration_ms: int = 0, raw: str | None = None
) -> ToolResult:
    received = len(rtts)
    loss_pct = round((sent - received) / sent * 100, 1)
    stats = latency_stats(rtts)
    who = target if target == ip else f"{target} ({ip})"

    if received == 0:
        status = "fail"
        summary = (
            f"{who} ไม่ตอบเลย {sent}/{sent} ครั้ง — ไปไม่ถึง หรือปลายทางบล็อก ping "
            "(ยืนยันด้วยการต่อ TCP port ก่อนสรุปว่าล่ม)"
        )
    else:
        summary = (
            f"{who} ตอบ {received}/{sent} · avg {stats['avg_ms']} ms "
            f"({stats['min_ms']:g}–{stats['max_ms']:g}) · jitter {stats['jitter_ms']} ms · "
            f"loss {loss_pct:g}%"
        )
        problems = []
        if loss_pct > LOSS_WARN_PCT:
            problems.append("packet หาย")
        if stats["avg_ms"] > AVG_WARN_MS:
            problems.append("ช้า")
        if stats["jitter_ms"] > JITTER_WARN_MS:
            problems.append("jitter สูง (เวลาแกว่ง)")
        status = "warn" if problems else "pass"
        if problems:
            summary += " ⚠️ " + ", ".join(problems)

    return ToolResult(
        tool=TOOL,
        target=target,
        status=status,
        summary=summary,
        data={
            "ip": ip,
            "sent": sent,
            "received": received,
            "loss_pct": loss_pct,
            "rtts_ms": rtts,
            **stats,
        },
        raw=raw,
        duration_ms=duration_ms,
    )


def _resolve(host: str) -> str:
    """แปลงชื่อเป็น IP (เลือก IPv4 ก่อน) — raise OSError ถ้าไม่ได้"""
    try:
        ipaddress.ip_address(host.split("%")[0])
        return host  # เป็น IP อยู่แล้ว
    except ValueError:
        pass
    infos = socket.getaddrinfo(host, None)
    v4 = [i[4][0] for i in infos if i[0] == socket.AF_INET]
    return v4[0] if v4 else infos[0][4][0]


def _error(target: object, summary: str, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        target=target if isinstance(target, str) else None,
        status="error",
        summary=summary,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def ping_host(target: str, count: int = 4) -> ToolResult:
    """ping ปลายทาง count ครั้ง (1–10)"""
    t0 = time.perf_counter()
    try:
        target = validate_target(target)
        count = validate_count(count)
    except InvalidInput as e:
        return _error(target, str(e), t0)

    try:
        ip = _resolve(target)
    except OSError:
        return ToolResult(
            tool=TOOL,
            target=target,
            status="fail",
            summary=f"แปลงชื่อ {target} เป็น IP ไม่ได้ — ปัญหา DNS หรือพิมพ์ชื่อผิด (ยังไม่ได้ ping)",
            data={"ip": None},
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    try:
        out = run_command(ping_cmd(current_os(), ip, count), timeout=min(30, count * 3 + 5))
    except CommandError as e:
        return _error(target, str(e), t0)

    rtts = parse_ping(out.stdout)
    duration = int((time.perf_counter() - t0) * 1000)
    return summarize_ping(target, ip, count, rtts, duration, raw=out.stdout)
