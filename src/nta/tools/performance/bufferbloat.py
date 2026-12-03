"""bufferbloat_test ⚠️ — latency ตอนเน็ตว่าง vs ตอนโหลด/อัปเต็มท่อ → เกรด A–F

แนวคิด:
- router บางตัวมีคิว (buffer) ใหญ่เกิน → ตอนมีคนโหลดเต็มท่อ packet เกมต้องต่อท้ายคิว ปิงพุ่ง
  (เหมือนคนถือของชิ้นเดียวต้องต่อแถวหลังรถเข็นเต็มคันที่แคชเชียร์)
- วัด latency ด้วยการจับมือ TCP กับ 1.1.1.1:443 ทุก 0.2 วิ (ping บน Windows ได้แค่วินาทีละครั้ง
  แต่โหลดอาจจบใน 4 วิ เพราะชนเพดาน data) — วัดตอนว่าง แล้ววัดซ้ำระหว่าง measure() กำลังโหลด
- เกรดจาก latency ที่ "เพิ่มขึ้น" (median ตอนโหลด − median ตอนว่าง) ของทิศที่แย่กว่า
- ใช้ data เท่า bandwidth_test (~300 MB) → ต้องผ่าน confirm.py
"""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.stats import spread_stats
from nta.tools.connectivity.ping import LOSS_WARN_PCT
from nta.tools.connectivity.tcp import connect_once
from nta.tools.performance.bandwidth import _transport, measure

TOOL = "bufferbloat_test"
PROBE_IP = "1.1.1.1"
PROBE_PORT = 443
PROBE_TIMEOUT_S = 2
IDLE_S = 3
INTERVAL_S = 0.2
GRADES = tuple(zip(T.bufferbloat_grade_ms, "ABCD", strict=True))  # เกณฑ์อยู่ใน config.py
VERDICT = {
    "A": "✅ router จัดคิวดีมาก — เล่นเกม/video call ระหว่างมีคนโหลดได้สบาย",
    "B": "✅ ดี — มีคนโหลดแล้วกระทบเกม/call เล็กน้อย",
    "C": "⚠️ bufferbloat ปานกลาง",
    "D": "⚠️ bufferbloat หนัก",
    "F": "⚠️ bufferbloat หนักมาก",
}
FIX_HINT = (
    " — ตอนมีคนโหลด/อัป เกมและ video call จะหน่วง · ลองเปิด SQM หรือ QoS ใน router ของตัวเอง"
)


def grade(added_ms: float) -> str:
    for limit, letter in GRADES:
        if added_ms <= limit:
            return letter
    return "F"


def _side(samples: list[dict]) -> dict:
    rtts = [s["ms"] for s in samples if s["state"] == "open"]
    loss = round((len(samples) - len(rtts)) / len(samples) * 100, 1) if samples else 0
    return {"median": spread_stats(rtts)["median_ms"], "loss": loss, "count": len(samples)}


def summarize_bufferbloat(
    idle: list[dict],
    down_loaded: list[dict],
    up_loaded: list[dict],
    down_load: dict,
    up_load: dict,
    duration_ms: int = 0,
) -> ToolResult:
    """idle/*_loaded: ผล connect_once ทีละครั้ง · *_load: ผล measure() ของ bandwidth"""
    base = _side(idle)
    sides = {"down": _side(down_loaded), "up": _side(up_loaded)}
    loads = {"down": down_load, "up": up_load}
    used_mb = round((down_load["bytes"] + up_load["bytes"]) / 1_000_000)

    added: dict[str, float | None] = {}
    for d, s in sides.items():
        if not loads[d]["bytes"] or base["median"] is None:
            added[d] = None
        elif s["median"] is None:  # จับมือไม่ได้เลยตอนโหลด = คิวล้นสุดๆ
            added[d] = float("inf")
        else:
            added[d] = round(s["median"] - base["median"], 1)

    measured = {d: a for d, a in added.items() if a is not None}
    worst = max(measured, key=lambda d: measured[d]) if measured else None
    letter = grade(measured[worst]) if worst else None

    if base["median"] is None:
        status = "fail"
        summary = f"วัด latency ตอนว่างไม่ได้ ({PROBE_IP}:{PROBE_PORT} ไม่ตอบ) — ยังเทียบไม่ได้"
    elif not down_load["bytes"]:
        status = "fail"
        summary = (
            f"สร้างโหลดไม่ได้ — ติดต่อ speed test server ไม่ได้ ({down_load['error']}) "
            "จึงวัด bufferbloat ไม่ได้"
        )
    else:

        def show(d: str, word: str) -> str:
            s, a = sides[d], added[d]
            if a is None:
                return f"{word}วัดไม่ได้ ({loads[d]['error'] or 'ไม่มีโหลด'})"
            if a == float("inf"):
                return f"{word}จับมือไม่ได้เลย (คิวล้น)"
            return f"{word} {s['median']:g} ms (+{max(0, a):g} ms)"

        summary = (
            f"ว่าง {base['median']:g} ms → {show('down', 'ตอนโหลด')} · {show('up', 'ตอนอัป')}"
            f" → เกรด {letter} {VERDICT[letter]}"
        )
        if letter in ("C", "D", "F"):
            summary += FIX_HINT
        status = "pass" if letter in ("A", "B") else "warn"
        lossy = [d for d in sides if loads[d]["bytes"] and sides[d]["loss"] > LOSS_WARN_PCT]
        for d in lossy:
            word = "โหลด" if d == "down" else "อัป"
            summary += f" · packet หาย {sides[d]['loss']:g}% ตอน{word}"
        if lossy or added["up"] is None:
            status = "warn" if status == "pass" else status
        summary += f" · ใช้ data ~{used_mb} MB"

    def num(a: float | None) -> float | None:
        return None if a is None or a == float("inf") else a

    return ToolResult(
        tool=TOOL,
        target=PROBE_IP,
        status=status,
        summary=summary,
        data={
            "grade": letter,
            "worst_direction": worst,
            "idle_ms": base["median"],
            "down_loaded_ms": sides["down"]["median"],
            "up_loaded_ms": sides["up"]["median"],
            "down_added_ms": num(added["down"]),
            "up_added_ms": num(added["up"]),
            "down_loss_pct": sides["down"]["loss"],
            "up_loss_pct": sides["up"]["loss"],
            "idle_samples": base["count"],
            "down_samples": sides["down"]["count"],
            "up_samples": sides["up"]["count"],
            "data_used_mb": used_mb,
        },
        duration_ms=duration_ms,
    )


def _probe() -> dict:
    return connect_once(PROBE_IP, PROBE_PORT, PROBE_TIMEOUT_S)


def _sample_until(stop: Callable[[], bool]) -> list[dict]:
    samples = [_probe()]  # อย่างน้อย 1 ครั้งเสมอ
    while not stop():
        time.sleep(INTERVAL_S)
        samples.append(_probe())
    return samples


def _under_load(direction: str) -> tuple[dict, list[dict]]:
    """เริ่มโหลดใน thread แยก แล้ววัด latency ไปเรื่อยๆ จนโหลดเสร็จ"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(measure, direction, _transport())
        samples = _sample_until(job.done)
        return job.result(), samples


def bufferbloat_test() -> ToolResult:
    """⚠️ วัด latency ตอนว่าง (3 วิ) → ระหว่าง download → ระหว่าง upload แล้วให้เกรด"""
    t0 = time.perf_counter()
    idle_end = time.perf_counter() + IDLE_S
    idle = _sample_until(lambda: time.perf_counter() >= idle_end)
    down_load, down_loaded = _under_load("down")
    if down_load["bytes"]:
        up_load, up_loaded = _under_load("up")
    else:
        up_load, up_loaded = {**down_load, "bytes": 0}, []
    duration_ms = int((time.perf_counter() - t0) * 1000)
    return summarize_bufferbloat(idle, down_loaded, up_loaded, down_load, up_load, duration_ms)
