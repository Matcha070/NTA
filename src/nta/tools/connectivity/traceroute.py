"""traceroute — packet ผ่าน router ตัวไหนบ้าง ไปเงียบที่ไหน และช้าขึ้นจริงตั้งแต่ hop ไหน

แนวคิด:
- traceroute ส่ง packet ที่ TTL = 1, 2, 3, … → router ตัวที่ TTL หมดส่ง ICMP "Time Exceeded" กลับมา
  → รู้ว่า hop ที่ n คือใคร และใช้เวลาไป-กลับเท่าไหร่
- `* * *` = router ตัวนั้นไม่ตอบ (มักตั้งไว้ไม่ให้ตอบ) ≠ เส้นทางขาด ถ้า hop ถัดไปยังตอบได้
- hop ที่ "ตอบช้า" แต่ hop ถัดไปเร็ว = router แค่ตอบช้าเอง ไม่ใช่คอขวด
  → ดูเวลาแบบ "ต่ำสุดจาก hop นี้ไปจนสุดทาง" (suffix min) แทนค่าดิบ
- parser ไม่ผูกภาษา: อ่านเฉพาะเลข hop, IP, เวลา ms และ `*`
"""

import ipaddress
import math
import re
import time
from itertools import pairwise

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.platform_cmds import (
    CommandError,
    current_os,
    run_command,
    tracepath_cmd,
    traceroute_cmd,
)
from nta.resolve import resolve_host as _resolve
from nta.validation import InvalidInput, validate_hops, validate_target

TOOL = "traceroute"
DEFAULT_HOPS = 15
JUMP_MS = T.traceroute_jump_ms  # เกณฑ์อยู่ใน config.py
_CGNAT = ipaddress.ip_network("100.64.0.0/10")

_HOP = re.compile(r"^\s*(\d+)\??:?\s+(.*)$")  # "  3  …" (Windows/Linux) หรือ " 3:  …" (tracepath)
_TIME = re.compile(r"(<)?\s*(\d+(?:\.\d+)?)\s*ms\b", re.IGNORECASE)
_STAR = re.compile(r"(?<!\S)\*(?!\S)")


def _as_ip(token: str) -> str | None:
    try:
        return str(ipaddress.ip_address(token.strip("()[],")))
    except ValueError:
        return None


def parse_traceroute(text: str) -> list[dict]:
    """คืนรายการ hop: {"hop", "ip" (ตัวแรกที่ตอบ), "rtts_ms", "lost" (จำนวน *)}"""
    hops: dict[int, dict] = {}
    for line in text.splitlines():
        m = _HOP.match(line)
        if not m:
            continue  # บรรทัดหัว/ท้าย เช่น "Tracing route to …", "Trace complete."
        number, rest = int(m.group(1)), m.group(2)
        hop = hops.setdefault(number, {"hop": number, "ip": None, "rtts_ms": [], "lost": 0})
        if hop["ip"] is None:
            hop["ip"] = next((ip for t in rest.split() if (ip := _as_ip(t))), None)
        for less, value in _TIME.findall(rest):
            hop["rtts_ms"].append(0.5 if less else float(value))  # Windows "<1 ms"
        hop["lost"] += len(_STAR.findall(rest))
    return [hops[n] for n in sorted(hops)]


def _floors(hops: list[dict]) -> list[tuple[int, float, float]]:
    """(hop, เวลาต่ำสุดของ hop นี้, เวลาต่ำสุดจาก hop นี้ไปจนสุดทาง)"""
    points = [(h["hop"], min(h["rtts_ms"])) for h in hops if h["rtts_ms"]]
    floors, lowest = [], math.inf
    for hop, best in reversed(points):
        lowest = min(lowest, best)
        floors.append((hop, best, lowest))
    return floors[::-1]


def find_jump(hops: list[dict]) -> dict | None:
    """hop ที่เวลาเพิ่มขึ้นมากที่สุดแบบ "ไม่ลดลงอีก" (≥ JUMP_MS) หรือ None"""
    floors = _floors(hops)
    best = None
    for (_, _, before), (hop, _, after) in pairwise(floors):
        added = round(after - before, 1)
        if added >= JUMP_MS and (best is None or added > best["added_ms"]):
            best = {"hop": hop, "from_ms": before, "to_ms": after, "added_ms": added}
    return best


def _same_ip(a: str | None, b: str) -> bool:
    return a is not None and ipaddress.ip_address(a) == ipaddress.ip_address(b.split("%")[0])


def summarize_traceroute(
    target: str,
    ip: str,
    hops: list[dict],
    duration_ms: int = 0,
    raw: str | None = None,
    truncated: bool = False,
    max_hops: int | None = None,
) -> ToolResult:
    who = target if target == ip else f"{target} ({ip})"
    answered = [h for h in hops if h["ip"]]
    dest = next((h for h in hops if _same_ip(h["ip"], ip)), None)
    last = answered[-1] if answered else None
    jump = find_jump(hops)
    slow = [hop for hop, best, floor in _floors(hops) if best - floor >= JUMP_MS]
    silent = [h["hop"] for h in hops if not h["ip"] and not h["rtts_ms"]]
    cgnat = any(ipaddress.ip_address(h["ip"]) in _CGNAT for h in answered)
    # hop สุดท้ายที่อนุญาตยังตอบอยู่ = แค่หมดโควตา hop ไม่ใช่ทางเงียบ
    hit_limit = (
        dest is None and last is not None and max_hops is not None and last["hop"] >= max_hops
    )

    notes = []
    if jump:
        notes.append(
            f"เวลาเพิ่มขึ้นถาวร +{jump['added_ms']:g} ms ที่ hop {jump['hop']} "
            f"({jump['from_ms']:g} → {jump['to_ms']:g} ms) = ช่วงทางไกลหรือคอขวด"
        )
    if slow:
        notes.append(f"hop {', '.join(map(str, slow))} ตอบช้าเอง แต่ hop ถัดไปเร็ว → ไม่ใช่ปัญหา")
    if silent:
        notes.append(f"{len(silent)} hop ไม่ตอบ (* * *) — ปกติ ถ้า hop ถัดไปยังตอบได้")
    if cgnat:
        notes.append("ISP ใช้ CGNAT (100.64.x.x) = แชร์ IP สาธารณะกับลูกค้าคนอื่น")
    if truncated:
        notes.append("คำสั่งทำงานเกินเวลา ได้ผลแค่บางส่วน")

    if not answered:
        status = "fail"
        summary = (
            f"ไม่มี router ไหนตอบเลยระหว่างทางไป {who} — อาจไม่มีเน็ต หรือ firewall บล็อก "
            "(ดู get_default_gateway / ping_host ก่อน)"
        )
    elif dest:
        status = "pass"
        summary = f"ถึง {who} ใน {dest['hop']} hop"
        if dest["rtts_ms"]:
            summary += f" · {min(dest['rtts_ms']):g} ms"
    elif hit_limit:
        status = "warn"
        summary = (
            f"ครบ {max_hops} hop แล้วยังไม่ถึง {who} (hop สุดท้ายยังตอบอยู่) — "
            "ปลายทางอยู่ไกลกว่านี้ ลองเพิ่ม --hops (สูงสุด 30)"
        )
    else:
        status = "warn"
        summary = (
            f"ไปถึงแค่ hop {last['hop']} ({last['ip']}) แล้วเงียบ — ปลายทางหรือ firewall "
            "ระหว่างทางอาจบล็อก traceroute (ไม่ได้แปลว่าล่ม ยืนยันด้วย tcp_port_check)"
        )
    if notes and answered:
        summary += " · " + " · ".join(notes)

    return ToolResult(
        tool=TOOL,
        target=target,
        status=status,
        summary=summary,
        data={
            "ip": ip,
            "reached": dest is not None,
            "hop_count": dest["hop"] if dest else None,
            "last_responding": {"hop": last["hop"], "ip": last["ip"]} if last else None,
            "jump": jump,
            "slow_reply_hops": slow,
            "silent_hops": silent,
            "cgnat": cgnat,
            "truncated": truncated,
            "hit_hop_limit": hit_limit,
            "hops": hops,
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


def traceroute(target: str, hops: int = DEFAULT_HOPS) -> ToolResult:
    """ไล่เส้นทางไปปลายทางสูงสุด hops hop (1–30) ใช้เวลาไม่เกิน 30 วินาที"""
    t0 = time.perf_counter()
    try:
        target = validate_target(target)
        hops = validate_hops(hops)
    except InvalidInput as e:
        return _error(target, str(e), t0)

    try:
        ip = _resolve(target)
    except OSError:
        return ToolResult(
            tool=TOOL,
            target=target,
            status="fail",
            summary=f"แปลงชื่อ {target} เป็น IP ไม่ได้ — ปัญหา DNS หรือพิมพ์ชื่อผิด (ยังไม่ได้ trace)",
            data={"ip": None},
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    os_name = current_os()
    commands = [traceroute_cmd(os_name, ip, hops)]
    if os_name == "linux":
        commands.append(tracepath_cmd(ip, hops))  # ใช้เมื่อเครื่องไม่มี traceroute

    output, truncated, last_error = None, False, None
    for argv in commands:
        try:
            output = run_command(argv, timeout=30).stdout
            break
        except CommandError as e:
            if e.timed_out:  # เกินเวลา: ยังใช้ hop ที่ได้มาแล้วได้
                output, truncated = e.partial_output, True
                break
            last_error = e
    if output is None:
        return _error(target, str(last_error), t0)

    duration = int((time.perf_counter() - t0) * 1000)
    return summarize_traceroute(
        target,
        ip,
        parse_traceroute(output),
        duration,
        raw=output,
        truncated=truncated,
        max_hops=hops,
    )
