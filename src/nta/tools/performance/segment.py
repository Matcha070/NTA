"""segment_latency — วัด router / 1.1.1.1 / ปลายทาง "พร้อมกัน" แล้วแบ่งเวลาเป็น 3 ช่วง (plan 2.5)

  [เครื่องเรา] ──Wi-Fi──▶ [Router] ──ISP──▶ [1.1.1.1] ──────▶ [ปลายทาง]
               ช่วง A               ช่วง B                ช่วง C

แนวคิด:
- วัดพร้อมกัน (thread ละจุด) → ทุกจุดเจอสภาพเน็ตเดียวกัน เทียบกันแฟร์
- เวลาที่ "เพิ่ม" ของแต่ละช่วง = median ของจุดนี้ − median ของจุดก่อนหน้า
- ไล่จากใกล้ไปไกล: ช่วงแรกที่เริ่มแย่ = ต้นเหตุ (Wi-Fi กระตุก → ทุกจุดหลังจากนั้นกระตุกตาม)
- router อยู่ในบ้าน จึงใช้เกณฑ์เข้มกว่า: > 10 ms หรือ jitter > 5 ms = ช่วง A มีปัญหา
"""

import time
from concurrent.futures import ThreadPoolExecutor

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.tools.connectivity.gateway import get_default_gateway
from nta.tools.performance.latency import DEFAULT_DURATION_S, latency_monitor
from nta.validation import InvalidInput, validate_duration, validate_target

TOOL = "segment_latency"
INTERNET_IP = "1.1.1.1"
ROUTER_WARN_MS = T.router_warn_ms  # เกณฑ์อยู่ใน config.py
ROUTER_JITTER_WARN_MS = T.router_jitter_warn_ms  # เกณฑ์อยู่ใน config.py
ISP_WARN_MS = T.isp_warn_ms  # เกณฑ์อยู่ใน config.py

# (ชื่อช่วง, key ของจุดปลายช่วง, ป้ายสั้นในบรรทัดสรุป, คำอธิบายเมื่อเป็นต้นเหตุ)
SEGMENTS = [
    ("A", "router", "Wi-Fi/LAN", "Wi-Fi/LAN ระหว่างเครื่องกับ router"),
    ("B", "internet", "ISP", "ISP / เครือข่ายของหอหรือที่ทำงาน"),
    ("C", "target", "ระยะทาง/server", "ระยะทาง / เส้นทาง / server ปลายทาง"),
]


def _router_problems(data: dict) -> list[str]:
    """เกณฑ์ router เข้มกว่าจุดอื่น — แทนเกณฑ์ 'ช้าตลอด' / 'jitter สูง' ของ latency_monitor"""
    problems = []
    if data["median_ms"] > ROUTER_WARN_MS:
        problems.append(f"router ตอบช้า (> {ROUTER_WARN_MS} ms)")
    if data["jitter_ms"] > ROUTER_JITTER_WARN_MS:
        problems.append(f"jitter > {ROUTER_JITTER_WARN_MS} ms")
    return problems + [p for p in data["problems"] if p not in ("ช้าตลอด", "jitter สูง")]


def summarize_segments(
    results: dict[str, ToolResult], target: str | None, duration_ms: int = 0
) -> ToolResult:
    """results: {"router"?, "internet", "target"?} → ผล latency_monitor ของแต่ละจุด"""
    segments: list[dict] = []
    notes: list[str] = []
    problem: tuple[str, str, list[str]] | None = None  # (ช่วง, คำอธิบาย, ปัญหา)
    status = "pass"
    prev_median: float | None = None  # เวลาถึงจุดก่อนหน้า (เครื่องเรา = 0)

    for name, key, _short, long in SEGMENTS:
        if key == "target" and key not in results:
            break
        r = results.get(key)
        data = r.data if r else {}
        replied = bool(r) and r.status not in ("fail", "error")
        median = data.get("median_ms") if replied else None

        added = None
        if median is not None:
            base = prev_median if prev_median is not None else 0
            added = round(median - base, 1)

        problems: list[str] = []
        if key == "router":
            if r is None:
                notes.append("ไม่รู้ IP ของ router — ช่วง B รวมช่วง A ไปด้วย")
            elif not replied:
                notes.append("router ไม่ตอบ ping (บาง router ปิดไว้) — ดูช่วง A จาก wifi_info แทน")
            else:
                problems = _router_problems(data)
        elif key == "internet":
            problems = list(data["problems"]) if replied else ["1.1.1.1 ไม่ตอบเลย — ออกเน็ตไม่ได้"]
            if not replied:
                status = "fail"
            elif added is not None and added > ISP_WARN_MS:
                problems.append(f"ISP ช้า: ถึง 1.1.1.1 เพิ่ม {added:g} ms (ปกติไม่เกิน {ISP_WARN_MS:g} ms)")
        elif not replied:
            notes.append("ปลายทางไม่ตอบ ping (อาจบล็อก ICMP) — วัดช่วง C ด้วย tcp_latency แทน")
        else:
            problems = data["problems"]

        segments.append(
            {
                "segment": name,
                "label": long,
                "endpoint": data.get("ip"),
                "median_ms": median,
                "jitter_ms": data.get("jitter_ms") if replied else None,
                "loss_pct": data.get("loss_pct"),
                "added_ms": added,
                "problems": problems,
            }
        )
        if problems and problem is None:
            problem = (name, long, problems)
        if median is not None:
            prev_median = median

    def show(s: dict) -> str:
        short = next(x[2] for x in SEGMENTS if x[0] == s["segment"])
        value = "—" if s["added_ms"] is None else f"+{max(0, s['added_ms']):g} ms"
        return f"{s['segment']} ({short}) {value}"

    measured = [s for s in segments if s["added_ms"] is not None]
    worst = max(measured, key=lambda s: s["added_ms"])["segment"] if measured else None

    summary = " · ".join(show(s) for s in segments)
    if problem:
        name, long, problems = problem
        if status != "fail":
            status = "warn"
        summary += f" — 👉 เริ่มแย่ที่ช่วง {name} ({long}): {', '.join(problems)}"
    elif worst:
        summary += f" — ✅ ทุกช่วงปกติ กินเวลามากสุดที่ช่วง {worst}"
    if notes:
        summary += " · ℹ️ " + " · ".join(notes)

    return ToolResult(
        tool=TOOL,
        target=target,
        status=status,
        summary=summary,
        data={
            "segments": segments,
            "problem_segment": problem[0] if problem else None,
            "worst_segment": worst,
        },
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


def segment_latency(target: str | None = None, duration: int = DEFAULT_DURATION_S) -> ToolResult:
    """วัด router, 1.1.1.1 และ target (ถ้ามี) พร้อมกันนาน duration วินาที (5–60)"""
    t0 = time.perf_counter()
    try:
        if target is not None:
            target = validate_target(target)
        duration = validate_duration(duration)
    except InvalidInput as e:
        return _error(target, str(e), t0)

    endpoints = {
        "router": get_default_gateway().data.get("gateway"),
        "internet": INTERNET_IP,
        "target": target if target != INTERNET_IP else None,
    }
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            key: pool.submit(latency_monitor, ip, duration) for key, ip in endpoints.items() if ip
        }
        results = {key: f.result() for key, f in futures.items()}

    return summarize_segments(results, target, int((time.perf_counter() - t0) * 1000))
