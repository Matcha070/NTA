"""สถิติ latency — ใช้ร่วมกันระหว่าง ping_host และ latency_monitor (Phase 1B)"""

from itertools import pairwise


def latency_stats(rtts: list[float]) -> dict:
    """min / avg / max / jitter (ms)

    jitter = ค่าเฉลี่ยของ |ครั้งนี้ − ครั้งก่อน| → บอกว่าเวลาเดินทาง "แกว่ง" แค่ไหน
    """
    if not rtts:
        return {"min_ms": None, "avg_ms": None, "max_ms": None, "jitter_ms": None}
    diffs = [abs(now - prev) for prev, now in pairwise(rtts)]  # (ครั้งก่อน, ครั้งนี้)
    return {
        "min_ms": min(rtts),
        "avg_ms": round(sum(rtts) / len(rtts), 1),
        "max_ms": max(rtts),
        "jitter_ms": round(sum(diffs) / len(diffs), 1) if diffs else 0,
    }
