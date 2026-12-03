"""network_usage — ตอนนี้ "เครื่องนี้" กำลังใช้เน็ตกี่ Mbps (ดูก่อนวัด latency/ความเร็ว)

แนวคิด:
- การ์ดเครือข่ายมีตัวนับ byte สะสม (เหมือนมิเตอร์น้ำ) → อ่าน 2 ครั้งห่างกัน 5 วิ แล้วลบกัน
- Mbps = byte × 8 / วินาที / 1,000,000  (Mbps = megabit, MB/s = megabyte → ต่างกัน 8 เท่า)
- นับยอดรวมเฉพาะ adapter จริง: traffic ที่วิ่งผ่าน VPN ถูกนับที่ Wi-Fi ด้วย บวกรวมจะนับซ้ำ
- เห็นเฉพาะเครื่องนี้ — มือถือ/ทีวีในบ้านที่ใช้เน็ตอยู่ ต้องดูจากหน้า admin ของ router
"""

import time

import psutil

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.tools.connectivity.interfaces import classify

TOOL = "network_usage"
SAMPLE_S = 5
BUSY_MBPS = T.busy_mbps  # เกณฑ์อยู่ใน config.py
IDLE_MBPS = T.idle_mbps  # เกณฑ์อยู่ใน config.py

_sleep = time.sleep  # แยกไว้ให้เทสแทนที่ได้


def _mbps(byte_count: int, seconds: float) -> float:
    return round(byte_count * 8 / seconds / 1_000_000, 2)


def _delta(after: dict, before: dict, key: str) -> int:
    return max(0, after[key] - before[key])  # ตัวนับเริ่มใหม่ → ไม่ติดลบ


def summarize_usage(
    before: dict[str, dict], after: dict[str, dict], seconds: float, duration_ms: int = 0
) -> ToolResult:
    """before/after: {ชื่อ adapter: {bytes_recv, bytes_sent, errin, errout, dropin, dropout}}"""
    interfaces = []
    for name, a in after.items():
        b = before.get(name)
        kind = classify(name, [])
        if b is None or kind == "loopback":
            continue
        down_bytes, up_bytes = _delta(a, b, "bytes_recv"), _delta(a, b, "bytes_sent")
        errors = _delta(a, b, "errin") + _delta(a, b, "errout")
        drops = _delta(a, b, "dropin") + _delta(a, b, "dropout")
        if not (down_bytes or up_bytes or errors or drops):
            continue
        interfaces.append(
            {
                "name": name,
                "kind": kind,
                "down_mbps": _mbps(down_bytes, seconds),
                "up_mbps": _mbps(up_bytes, seconds),
                "errors": errors,
                "drops": drops,
            }
        )

    physical = [i for i in interfaces if i["kind"] == "physical"]
    down = round(sum(i["down_mbps"] for i in physical), 2)
    up = round(sum(i["up_mbps"] for i in physical), 2)
    bad_packets = sum(i["errors"] + i["drops"] for i in physical)
    busiest = (
        max(physical, key=lambda i: i["down_mbps"] + i["up_mbps"])["name"] if physical else None
    )

    if max(down, up) < IDLE_MBPS:
        summary = (
            f"เครื่องนี้แทบไม่ได้ใช้เน็ต (↓ {down:g} ↑ {up:g} Mbps) — เหมาะกับการวัด latency/ความเร็ว"
        )
    else:
        summary = (
            f"เครื่องนี้ใช้เน็ต ↓ {down:g} Mbps ↑ {up:g} Mbps "
            f"(≈ {round(down / 8, 1):g} MB/s) ส่วนใหญ่ผ่าน {busiest}"
        )
    busy = max(down, up) >= BUSY_MBPS
    if busy:
        summary += " ⚠️ กำลังโหลด/สตรีมอยู่ — ผลวัด latency/ความเร็วตอนนี้อาจเพี้ยน"
    if bad_packets:
        summary += f" ⚠️ packet เสีย/ถูกทิ้ง {bad_packets} ครั้งใน {seconds:g} วิ"
    summary += " · นับเฉพาะเครื่องนี้ ไม่เห็นเครื่องอื่นในบ้าน"

    return ToolResult(
        tool=TOOL,
        status="warn" if busy or bad_packets else "pass",
        summary=summary,
        data={
            "seconds": seconds,
            "down_mbps": down,
            "up_mbps": up,
            "busiest": busiest,
            "bad_packets": bad_packets,
            "interfaces": interfaces,
        },
        duration_ms=duration_ms,
    )


def _read_counters() -> dict[str, dict]:
    return {name: c._asdict() for name, c in psutil.net_io_counters(pernic=True).items()}


def network_usage() -> ToolResult:
    """อ่านตัวนับ byte ของทุก adapter 2 ครั้งห่างกัน 5 วินาที"""
    t0 = time.perf_counter()
    before = _read_counters()
    _sleep(SAMPLE_S)
    after = _read_counters()
    return summarize_usage(before, after, SAMPLE_S, int((time.perf_counter() - t0) * 1000))
