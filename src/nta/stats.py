"""สถิติ latency — ใช้ร่วมกันระหว่าง ping_host และ latency_monitor (Phase 1B)"""

import math
import statistics
from itertools import pairwise

from nta.config import THRESHOLDS as T

SPIKE_MS = T.spike_ms  # เกณฑ์อยู่ใน config.py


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


def spread_stats(rtts: list[float]) -> dict:
    """median (ค่ากลาง — spike ดึงไม่ค่อยได้) และ p95 (95% ของครั้งที่วัดเร็วกว่าค่านี้)"""
    if not rtts:
        return {"median_ms": None, "p95_ms": None}
    ordered = sorted(rtts)
    rank = math.ceil(0.95 * len(ordered)) - 1  # nearest-rank percentile
    return {"median_ms": statistics.median(ordered), "p95_ms": ordered[rank]}


def find_spikes(rtts: list[float], over_ms: float = SPIKE_MS) -> list[dict]:
    """ครั้งที่ช้ากว่าค่ากลาง ≥ over_ms — index นับจาก 0 ตามลำดับการตอบ"""
    if not rtts:
        return []
    middle = statistics.median(rtts)
    return [{"index": i, "ms": ms} for i, ms in enumerate(rtts) if ms - middle >= over_ms]
