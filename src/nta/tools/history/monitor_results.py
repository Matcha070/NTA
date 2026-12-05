"""get_monitor_results — สรุปผล monitor รายชั่วโมง → ชั่วโมงไหนแย่สุด/ดีสุด (Phase 4)

แนวคิด:
- เหมือนดูกล้องวงจรปิดทั้งคืน: จัดภาพเป็นกองละชั่วโมง แล้วสรุปแต่ละกองเป็นตัวเลขไม่กี่ตัว
- จัดกลุ่มตามเวลาเครื่องเรา (คนคิดเป็น "สองทุ่ม" ไม่ใช่ UTC) — ใน store เก็บเป็น UTC
- ต่อชั่วโมง: median ของ median ทุกรอบ · p95 สูงสุด · jitter เฉลี่ย · loss เฉลี่ย (รอบล่มนับ 100%)
  · รอบที่ล่มไม่มี median → ไม่นับเป็น 0 ms (ไม่งั้นชั่วโมงที่ล่มจะดูเร็วสุด)
- "แย่สุด" = ล่ม/หาย ก่อน ช้า: loss ≥ 1% ชนะเสมอ แล้วค่อยดู median
- ช่วงเวลาย้อนจาก "รอบล่าสุดของ label" ไม่ใช่จากตอนนี้ → monitor เมื่อหลายวันก่อนก็ยังดูได้
"""

import statistics
import time
from datetime import timedelta, tzinfo

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.store import MonitorSample, Store
from nta.validation import InvalidInput, validate_label

TOOL = "get_monitor_results"
HOURS_MAX = 24 * 7
TZ: tzinfo | None = None  # None = เวลาเครื่อง · เทสตั้งเป็น UTC ให้ผลแน่นอน


def _running_label() -> str | None:
    from nta.tools.history.background import running  # ตอนเรียก: กัน circular import

    state = running()
    return state.get("label") if state else None


def hourly(samples: list[MonitorSample], tz: tzinfo | None = None) -> list[dict]:
    """รวม sample เป็นรายชั่วโมง เรียงตามเวลา"""
    groups: dict[str, list[MonitorSample]] = {}
    for s in samples:
        key = s.taken_at.astimezone(tz).strftime("%d/%m %H:00")
        groups.setdefault(key, []).append(s)
    out = []
    for hour, rows in groups.items():  # sample เรียงตามเวลามาแล้ว → dict รักษาลำดับ
        medians = [r.median_ms for r in rows if r.median_ms is not None]
        p95s = [r.p95_ms for r in rows if r.p95_ms is not None]
        jitters = [r.jitter_ms for r in rows if r.jitter_ms is not None]
        losses = [r.loss_pct if r.loss_pct is not None else 100.0 for r in rows]
        out.append({
            "hour": hour,
            "rounds": len(rows),
            "median_ms": round(statistics.median(medians), 1) if medians else None,
            "p95_ms": max(p95s) if p95s else None,
            "jitter_ms": round(statistics.fmean(jitters), 1) if jitters else None,
            "loss_pct": round(statistics.fmean(losses), 1),
            "failed": sum(r.status in ("fail", "error") for r in rows),
        })
    return out


def _badness(h: dict) -> tuple[float, float]:
    """ยิ่งมากยิ่งแย่: (loss ที่เกินเกณฑ์, median) — ไม่มี median เลย = แย่สุด"""
    loss = h["loss_pct"] if h["loss_pct"] >= T.loss_warn_pct else 0.0
    return loss, h["median_ms"] if h["median_ms"] is not None else float("inf")


def _describe(h: dict) -> str:
    if h["median_ms"] is None:
        return f"{h['hour']} ไม่ได้คำตอบเลย (loss {h['loss_pct']:g}%)"
    return f"{h['hour']} median {h['median_ms']:g} ms · p95 {h['p95_ms']:g} · loss {h['loss_pct']:g}%"


def recent_samples(store: Store, label: str, hours: float) -> list[MonitorSample]:
    """sample ของ label ย้อนหลัง hours ชม. นับจากรอบล่าสุด (ใช้ทั้งสรุปและ sparkline ของกราฟ)"""
    every = store.samples(label)
    if not every:
        return []
    since = every[-1].taken_at - timedelta(hours=hours)
    return [s for s in every if s.taken_at >= since]


def hour_problem(h: dict) -> bool:
    """ชั่วโมงนี้มีปัญหาไหม (เกณฑ์เดียวกับคำเตือนอื่นใน config.py) — ใช้ทั้งสรุปและกราฟ"""
    return bool(h["median_ms"] is None or h["median_ms"] > T.slow_ms
                or h["loss_pct"] > T.loss_warn_pct or h["failed"]
                or (h["jitter_ms"] or 0) > T.jitter_warn_ms)


def get_monitor_results(label: str, hours: float = 24, store: Store | None = None) -> ToolResult:
    """สรุปผล monitor ของ label ย้อนหลัง N ชม. นับจากรอบล่าสุด"""
    t0 = time.perf_counter()

    def result(status: str, summary: str, data: dict | None = None) -> ToolResult:
        return ToolResult(tool=TOOL, status=status, summary=summary, data=data or {},
                          duration_ms=int((time.perf_counter() - t0) * 1000))

    try:
        label = validate_label(label)
        if isinstance(hours, bool) or not isinstance(hours, int | float) \
                or not 0 < hours <= HOURS_MAX:
            raise InvalidInput(f"hours ต้องเป็นตัวเลข มากกว่า 0 และไม่เกิน {HOURS_MAX} (ได้ {hours!r})")
    except InvalidInput as e:
        return result("error", str(e))

    if store is None:
        with Store() as st:
            samples = recent_samples(st, label, hours)
    else:
        samples = recent_samples(store, label, hours)
    if not samples:
        return result("fail", f"ยังไม่มีผล monitor ชื่อ '{label}' — เริ่มด้วย start_monitor ก่อน")

    rows = hourly(samples, TZ)
    worst = max(rows, key=_badness)
    best = min(rows, key=_badness)
    failed = sum(h["failed"] for h in rows)
    running = _running_label() == label
    first = samples[0].taken_at.astimezone(TZ).strftime("%d/%m %H:%M")
    last = samples[-1].taken_at.astimezone(TZ).strftime("%d/%m %H:%M")

    summary = f"{label}: {len(samples)} รอบ ({first}–{last}) · แย่สุด {_describe(worst)}"
    if best is not worst:
        summary += f" · ดีสุด {_describe(best)}"
    if failed:
        summary += f" · รอบล่ม {failed}"
    if running:
        summary += " · ยังวัดอยู่ (ผลยังไม่ครบ)"
    return result("warn" if hour_problem(worst) else "pass", summary, {
        "label": label, "rounds": len(samples), "from": first, "to": last, "hours": rows,
        "worst_hour": worst["hour"], "best_hour": best["hour"], "failed": failed,
        "running": running,
    })
