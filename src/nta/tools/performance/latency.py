"""latency_monitor — ping วินาทีละครั้งต่อเนื่อง 5–60 วิ แล้วสรุปแบบ "วิดีโอ" ไม่ใช่ "รูปถ่าย"

แนวคิด:
- ping_host 4 ครั้งอาจพลาดอาการกระตุก → วัดยาวขึ้นเห็น spike และ packet หายเป็นช่วงๆ
- ค่าเฉลี่ยโดน spike ดึงง่าย → รายงาน median (ค่ากลาง) และ p95 คู่กัน
- กฎความปลอดภัย: subprocess ≤ 30 วิ → แบ่ง ping เป็นก้อนละ ≤ 10 ครั้งแล้วรันต่อกัน
"""

import time

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.platform_cmds import CommandError, current_os, ping_cmd, run_command
from nta.resolve import resolve_host as _resolve
from nta.stats import find_spikes, latency_stats, spread_stats
from nta.tools.connectivity.ping import AVG_WARN_MS, JITTER_WARN_MS, LOSS_WARN_PCT, parse_ping
from nta.validation import InvalidInput, validate_duration, validate_target

TOOL = "latency_monitor"
DEFAULT_DURATION_S = 20
CHUNK = 10  # ping ต่อก้อน (≈ 10 วิ, แย่สุด ~22 วิ ถ้าหายหมด) → ไม่เกิน cap 30 วิ
SPIKE_WARN_PCT = T.spike_warn_pct  # เกณฑ์อยู่ใน config.py


def summarize_latency(
    target: str,
    ip: str,
    sent: int,
    rtts: list[float],
    duration_ms: int = 0,
    raw: str | None = None,
    truncated: bool = False,
) -> ToolResult:
    received = len(rtts)
    loss_pct = round((sent - received) / sent * 100, 1) if sent else 0
    stats = {**latency_stats(rtts), **spread_stats(rtts)}
    spikes = find_spikes(rtts)
    who = target if target == ip else f"{target} ({ip})"
    problems: list[str] = []

    if received == 0:
        status = "fail"
        summary = (
            f"{who} ไม่ตอบเลย 0/{sent} ตลอดการวัด — ไปไม่ถึง หรือปลายทางบล็อก ping "
            "(ลอง tcp_port_check / tcp_latency แทน)"
        )
    else:
        summary = (
            f"{who} ตอบ {received}/{sent} · median {stats['median_ms']:g} ms · "
            f"avg {stats['avg_ms']} · p95 {stats['p95_ms']:g} · jitter {stats['jitter_ms']} · "
            f"loss {loss_pct:g}%"
        )
        if spikes:
            summary += f" · spike {len(spikes)} ครั้ง (สูงสุด {max(s['ms'] for s in spikes):g} ms)"
        if loss_pct > LOSS_WARN_PCT:
            problems.append("packet หาย")
        if stats["median_ms"] > AVG_WARN_MS:
            problems.append("ช้าตลอด")
        if stats["jitter_ms"] > JITTER_WARN_MS:
            problems.append("jitter สูง")
        if len(spikes) / received * 100 > SPIKE_WARN_PCT:
            problems.append("กระตุกบ่อย (spike)")
        status = "warn" if problems else "pass"
        if problems:
            summary += " ⚠️ " + ", ".join(problems)
    if truncated:
        summary += " · หยุดก่อนครบเวลา (คำสั่ง ping ใช้ไม่ได้กลางทาง)"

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
            **stats,
            "spikes": spikes,
            "problems": problems,
            "rtts_ms": rtts,
            "truncated": truncated,
        },
        raw=raw,
        duration_ms=duration_ms,
    )


def _error(target: object, summary: str, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        target=target if isinstance(target, str) else None,
        status="error",
        summary=summary,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def latency_monitor(target: str, duration: int = DEFAULT_DURATION_S) -> ToolResult:
    """ping วินาทีละครั้งเป็นเวลา duration วินาที (5–60)"""
    t0 = time.perf_counter()
    try:
        target = validate_target(target)
        duration = validate_duration(duration)
    except InvalidInput as e:
        return _error(target, str(e), t0)

    try:
        ip = _resolve(target)
    except OSError:
        return ToolResult(
            tool=TOOL,
            target=target,
            status="fail",
            summary=f"แปลงชื่อ {target} เป็น IP ไม่ได้ — ปัญหา DNS หรือพิมพ์ชื่อผิด (ยังไม่ได้วัด)",
            data={"ip": None},
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    os_name = current_os()
    rtts: list[float] = []
    raws: list[str] = []
    sent, truncated = 0, False
    while sent < duration:
        count = min(CHUNK, duration - sent)
        try:
            out = run_command(ping_cmd(os_name, ip, count), timeout=min(30, count * 3 + 5))
        except CommandError as e:
            if sent == 0:
                return _error(target, str(e), t0)
            truncated = True
            break
        sent += count
        rtts += parse_ping(out.stdout)
        raws.append(out.stdout)

    duration_ms = int((time.perf_counter() - t0) * 1000)
    return summarize_latency(
        target, ip, sent, rtts, duration_ms, raw="\n".join(raws), truncated=truncated
    )
