"""dns_benchmark — ถามชื่อเว็บยอดนิยมกับ DNS 4 เจ้าพร้อมกัน แล้วจัดอันดับตามเวลาตอบ (median)

แนวคิด:
- ชื่อยอดนิยมมักอยู่ใน cache ของ resolver → เวลาที่วัดได้ ≈ ระยะทางไปถึง resolver
- DNS ทำงานแค่ "ครั้งแรก" ที่เปิดเว็บ (หลังจากนั้น browser/ระบบจำไว้) → ต่าง 10–20 ms แทบไม่รู้สึก
- เปลี่ยน DNS ไม่ทำให้โหลดไฟล์เร็วขึ้นหรือปิงเกมลดลง
- tool นี้แค่แนะนำ ไม่เปลี่ยน DNS ให้ (กฎความปลอดภัยข้อ 4)
"""

import ipaddress
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.tools.connectivity.dns_check import query
from nta.validation import InvalidInput, validate_target

TOOL = "dns_benchmark"
NAMES = ("google.com", "youtube.com", "facebook.com", "wikipedia.org", "github.com")
# (key, server) — server None = DNS ที่เครื่องตั้งไว้ (มักเป็น router → ISP)
RESOLVERS = (("system", None), ("1.1.1.1", "1.1.1.1"), ("8.8.8.8", "8.8.8.8"), ("9.9.9.9", "9.9.9.9"))
QUERY_TIMEOUT_S = 2  # 6 ชื่อ × 2 วิ = แย่สุด 12 วิ ต่อเจ้า (ทุกเจ้าวิ่งพร้อมกัน)
SWITCH_GAIN_MS = T.dns_switch_gain_ms  # เกณฑ์อยู่ใน config.py


def _row(key: str, queries: list[dict]) -> dict:
    times = [q["time_ms"] for q in queries if q["ok"]]
    server = next((q["server"] for q in queries if q["ok"]), queries[0]["server"] if queries else "")
    label = f"DNS เครื่อง ({server})" if key == "system" else key
    return {
        "key": key,
        "label": label,
        "server": server,
        "median_ms": statistics.median(times) if times else None,
        "asked": len(queries),
        "failed": len(queries) - len(times),
    }


def summarize_dns_benchmark(
    results: dict[str, list[dict]], names: list[str] | None = None, duration_ms: int = 0
) -> ToolResult:
    """results: {key ของ resolver: [ผล query ทีละชื่อ]}"""
    rows = [_row(key, results[key]) for key, _ in RESOLVERS if key in results]
    answered = sorted((r for r in rows if r["median_ms"] is not None), key=lambda r: r["median_ms"])
    rows = answered + [r for r in rows if r["median_ms"] is None]  # ตอบไม่ได้เลย = ท้ายตาราง
    fastest = answered[0] if answered else None
    system = next((r for r in rows if r["key"] == "system"), None)

    def show(r: dict) -> str:
        return f"{r['label']} " + ("ตอบไม่ได้" if r["median_ms"] is None else f"{r['median_ms']:g} ms")

    ranking = " · ".join(show(r) for r in rows)
    status = "pass"

    if fastest is None:
        status = "fail"
        summary = "ถาม DNS ไม่ได้เลยทุกเจ้า — ไม่ได้ต่อเน็ต หรือ UDP port 53 ถูกบล็อก"
    elif system is None or system["median_ms"] is None:
        status = "fail"
        summary = (
            f"{ranking} — DNS ของเครื่องตอบไม่ได้เลย แต่ {fastest['label']} ตอบได้ "
            f"→ ปัญหาที่ DNS ของ router/ISP · ลองตั้ง DNS เป็น {fastest['key']} เอง (NTA ไม่ได้เปลี่ยนให้)"
        )
    else:
        summary = f"{ranking} (median ของ {system['asked']} ชื่อ)"
        problems = []
        if system["failed"]:
            problems.append(f"DNS ของเครื่องตอบไม่ได้ {system['failed']}/{system['asked']} ครั้ง")
        gain = system["median_ms"] - fastest["median_ms"]
        if fastest is not system and gain > SWITCH_GAIN_MS:
            problems.append(
                f"{fastest['key']} เร็วกว่า {gain:g} ms ต่อการเปิดเว็บใหม่ "
                "— ถ้าอยากเปลี่ยนต้องตั้งเอง (NTA ไม่ได้เปลี่ยนให้)"
            )
        if problems:
            status = "warn"
            summary += " ⚠️ " + " · ".join(problems)
        else:
            summary += " — ✅ DNS ของเครื่องเร็วพอแล้ว ไม่จำเป็นต้องเปลี่ยน"
        if all(r["median_ms"] is None for r in rows if r["key"] != "system"):
            summary += " · ℹ️ DNS ภายนอกตอบไม่ได้เลย — บางเครือข่ายบล็อก DNS ภายนอก ใช้ของเครื่องต่อได้"

    return ToolResult(
        tool=TOOL,
        status=status,
        summary=summary,
        data={
            "names": names or [],
            "resolvers": rows,
            "fastest": fastest["key"] if fastest else None,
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


def dns_benchmark(target: str | None = None) -> ToolResult:
    """จับเวลา DNS ของเครื่อง, 1.1.1.1, 8.8.8.8, 9.9.9.9 (ใส่ target = เพิ่มชื่อนั้นเข้าไปด้วย)"""
    t0 = time.perf_counter()
    names = list(NAMES)
    if target is not None:
        try:
            target = validate_target(target)
        except InvalidInput as e:
            return _error(target, str(e), t0)
        try:
            ipaddress.ip_address(target.split("%")[0])
            return _error(target, "dns_benchmark ต้องใช้ชื่อ เช่น github.com ไม่ใช่ IP", t0)
        except ValueError:
            pass
        names = [target] + [n for n in names if n != target]

    def ask_all(server: str | None) -> list[dict]:
        return [query(server, name, "A", QUERY_TIMEOUT_S) for name in names]

    with ThreadPoolExecutor(max_workers=len(RESOLVERS)) as pool:  # ทุกเจ้าพร้อมกัน
        jobs = {key: pool.submit(ask_all, server) for key, server in RESOLVERS}
        results = {key: job.result() for key, job in jobs.items()}

    duration_ms = int((time.perf_counter() - t0) * 1000)
    result = summarize_dns_benchmark(results, names, duration_ms)
    return result.model_copy(update={"target": target})
