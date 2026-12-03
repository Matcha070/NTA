"""nta perf — ชุดวัด "ช้าเพราะอะไร" (plan 2.5 + Section ช้า/ปิงสูง) เรียก tools ตามลำดับคงที่ ไม่ใช้ AI

[1] Wi-Fi → [2] เครื่องกำลังใช้เน็ตไหม → [3] แบ่งช่วงวัด A/B/C → [4] DNS → [5] NAT/UDP

ใช้แต่ tool เบาๆ (~17 วิ, data น้อย) — tool ⚠️ (bandwidth/bufferbloat/public_ip) แค่แนะนำ ไม่รันเอง
"""

from collections.abc import Callable

from nta.check import CheckStep, _is_ip
from nta.models import ToolResult
from nta.tools import TOOL_REGISTRY
from nta.tools.performance.segment import SEGMENTS

DEFAULT_PERF_S = 10
SHORT = {name: short for name, _key, short, _long in SEGMENTS}  # {"A": "Wi-Fi/LAN", ...}


def run_perf(
    target: str | None = None,
    duration: int = DEFAULT_PERF_S,
    on_step: Callable[[CheckStep], None] | None = None,
) -> list[CheckStep]:
    """target ต้องผ่าน validate_target มาแล้ว (หรือเป็น None = วัดแค่ช่วง A/B)"""
    tools = TOOL_REGISTRY  # อ่านตอนเรียก (เทสแทน tool ด้วยตัวปลอมได้)
    steps: list[CheckStep] = []
    dns_name = target if target and not _is_ip(target) else None

    def step(label: str, tool: str, call: Callable[[], ToolResult]) -> None:
        s = CheckStep(label, tool, result=call())
        steps.append(s)
        if on_step:
            on_step(s)

    step("1. สัญญาณ Wi-Fi", "wifi_info", lambda: tools["wifi_info"]())
    step("2. เครื่องนี้กำลังใช้เน็ตไหม", "network_usage", lambda: tools["network_usage"]())
    step(
        f"3. แบ่งช่วงวัด ({duration} วิ)",
        "segment_latency",
        lambda: tools["segment_latency"](target=target, duration=duration),
    )
    step(
        "4. DNS เร็วไหม",
        "dns_benchmark",
        lambda: tools["dns_benchmark"](dns_name) if dns_name else tools["dns_benchmark"](),
    )
    step("5. NAT / UDP (เกม, voice)", "stun_nat_check", lambda: tools["stun_nat_check"]())
    return steps


def segment_rows(result: ToolResult) -> list[dict]:
    """แตกผล segment_latency เป็นแถวละ 1 ช่วง → {segment, label, status, text}"""
    rows = []
    for s in result.data.get("segments", []):
        problems = s["problems"]
        if s["added_ms"] is None:
            if problems:
                status, text = "fail", ", ".join(problems)
            else:
                why = "ไม่รู้ IP ของ router" if s["endpoint"] is None else "ไม่ตอบ ping"
                status, text = "skipped", f"วัดไม่ได้ ({why})"
        else:
            status = "warn" if problems else "pass"
            text = (
                f"+{max(0, s['added_ms']):g} ms · ถึง {s['endpoint']} median {s['median_ms']:g} ms"
                f" · jitter {s['jitter_ms']} · loss {s['loss_pct']:g}%"
            )
            if problems:
                text += " ⚠️ " + ", ".join(problems)
        rows.append(
            {
                "segment": s["segment"],
                "label": f"ช่วง {s['segment']} {SHORT[s['segment']]}",  # ป้ายสั้น ให้ตารางมีที่ว่าง
                "status": status,
                "text": text,
            }
        )
    return rows


def perf_verdict(steps: list[CheckStep]) -> list[str]:
    """บรรทัดสรุปท้ายตาราง: บรรทัดแรก = ช่วงไหนแย่ที่สุด, ถัดไป = ข้อสังเกตที่เชื่อมผลหลายตัว"""
    r = {s.tool: s.result for s in steps if s.result}
    seg, wifi, usage = r.get("segment_latency"), r.get("wifi_info"), r.get("network_usage")
    dns, nat = r.get("dns_benchmark"), r.get("stun_nat_check")
    lines: list[str] = []

    problem = seg.data.get("problem_segment") if seg else None
    if problem:
        s = next(x for x in seg.data["segments"] if x["segment"] == problem)
        lines.append(f"👉 เริ่มแย่ที่ช่วง {problem} ({s['label']}): {', '.join(s['problems'])}")
    elif seg is None or seg.status in ("fail", "error"):
        lines.append(f"👉 แบ่งช่วงวัดไม่สำเร็จ: {seg.summary if seg else 'ไม่ได้วัด'}")
    elif seg.data.get("worst_segment"):
        worst = seg.data["worst_segment"]
        s = next(x for x in seg.data["segments"] if x["segment"] == worst)
        lines.append(
            f"✅ ทุกช่วงปกติ — เวลาส่วนใหญ่อยู่ที่ช่วง {worst} ({s['label']}, +{max(0, s['added_ms']):g} ms)"
        )

    if problem == "A" and wifi and wifi.status in ("warn", "fail"):
        lines.append(
            f"📶 สัญญาณ Wi-Fi ไม่ดี ({wifi.summary}) — น่าจะเป็นต้นเหตุของช่วง A: "
            "ขยับใกล้ router / ใช้ 5 GHz / เสียบสาย LAN"
        )
    if usage and usage.status == "warn":
        lines.append(
            f"⚠️ ตอนวัด เครื่องนี้ใช้เน็ตอยู่ ↓ {usage.data.get('down_mbps', 0):g} Mbps "
            "— ผลอาจเพี้ยน ลองปิดการโหลดแล้ววัดใหม่"
        )
    if dns and dns.status in ("warn", "fail"):
        lines.append(f"🌐 DNS: {dns.summary}")
    if nat and nat.data.get("udp_ok") is False:
        lines.append("🎮 UDP ถูกบล็อก — เกมออนไลน์/voice chat จะมีปัญหา")
    elif nat and nat.data.get("nat_type") == "symmetric":
        lines.append("🎮 NAT แบบ symmetric — เกมจับคู่ช้า/voice อาจต้องผ่าน relay")

    lines.append(
        "💡 วัดเพิ่ม (ใช้ data ~300 MB, ต้องยืนยัน): "
        "nta tool bandwidth_test (ความเร็ว) · nta tool bufferbloat_test (ปิงตอนเน็ตเต็ม)"
    )
    return lines
