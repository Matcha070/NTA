"""เทส bufferbloat_test — latency ตอนว่าง vs ตอนโหลดเต็มท่อ → เกรด A–F (ข้อมูลปลอมทั้งหมด)"""

import threading
import time

import pytest

from nta.tools.performance import bufferbloat as bb
from nta.tools.performance.bufferbloat import bufferbloat_test, grade, summarize_bufferbloat


def ok(ms):
    return {"state": "open", "ms": ms, "detail": None}


def lost():
    return {"state": "timeout", "ms": None, "detail": None}


def load(mbps=400, seconds=4, error=None):
    nbytes = int(mbps * 1_000_000 / 8 * seconds) if mbps else 0
    return {"bytes": nbytes, "seconds": seconds, "error": error, "colo": "BKK", "capped": False}


IDLE = [ok(15)] * 10  # median 15


# ---------- grade ----------
@pytest.mark.parametrize(
    ("added", "expected"),
    [(0, "A"), (30, "A"), (31, "B"), (60, "B"), (61, "C"), (100, "C"), (150, "D"), (200, "D"), (201, "F")],
)
def test_grade_thresholds(added, expected):
    assert grade(added) == expected


# ---------- summarize ----------
def test_small_increase_is_grade_a_pass():
    r = summarize_bufferbloat(IDLE, [ok(20)] * 10, [ok(25)] * 10, load(), load(200))
    assert r.status == "pass"
    assert r.tool == "bufferbloat_test"
    assert r.data["grade"] == "A"
    assert r.data["idle_ms"] == 15
    assert r.data["down_added_ms"] == 5
    assert r.data["up_added_ms"] == 10
    assert "เกรด A" in r.summary


def test_big_download_queue_is_warn_and_suggests_sqm():
    r = summarize_bufferbloat(IDLE, [ok(180)] * 10, [ok(30)] * 10, load(), load(200))
    assert r.status == "warn"
    assert r.data["grade"] == "D"  # +165 ms ตอนโหลด (ใช้ทิศที่แย่กว่า)
    assert r.data["worst_direction"] == "down"
    assert "+165 ms" in r.summary
    assert "SQM" in r.summary


def test_upload_side_can_be_the_worse_one():
    r = summarize_bufferbloat(IDLE, [ok(25)] * 10, [ok(400)] * 10, load(), load(200))
    assert r.data["grade"] == "F"
    assert r.data["worst_direction"] == "up"


def test_loss_under_load_is_reported():
    loaded = [ok(40)] * 8 + [lost(), lost()]
    r = summarize_bufferbloat(IDLE, loaded, [ok(30)] * 10, load(), load(200))
    assert r.data["down_loss_pct"] == 20
    assert "หาย" in r.summary


def test_data_used_is_reported():
    r = summarize_bufferbloat(IDLE, [ok(20)] * 10, [ok(20)] * 10, load(400, 4), load(200, 2))
    assert r.data["data_used_mb"] == 250  # 200 + 50
    assert "250 MB" in r.summary


def test_idle_latency_unmeasurable_is_fail():
    r = summarize_bufferbloat([lost()] * 5, [ok(20)] * 10, [ok(20)] * 10, load(), load())
    assert r.status == "fail"
    assert r.data["grade"] is None


def test_no_load_generated_is_fail():
    r = summarize_bufferbloat(IDLE, [ok(15)] * 3, [], load(None, error="ConnectError"), load(None))
    assert r.status == "fail"
    assert "speed test" in r.summary


def test_upload_load_failed_grades_on_download_only():
    r = summarize_bufferbloat(IDLE, [ok(50)] * 10, [], load(), load(None, error="ReadTimeout"))
    assert r.data["grade"] == "B"
    assert r.data["up_added_ms"] is None
    assert r.status == "warn"  # วัดไม่ครบ


# ---------- bufferbloat_test (I/O) ----------
def test_samples_while_load_runs(monkeypatch):
    """โหลดปลอมกิน 0.3 วิ — ระหว่างนั้น latency ปลอมพุ่งเป็น 200 ms"""
    loading = threading.Event()

    def fake_measure(direction, transport=None):
        loading.set()
        time.sleep(0.3)
        loading.clear()
        return load(400, 0.3)

    def fake_connect(ip, port, timeout):
        return ok(200 if loading.is_set() else 15)

    monkeypatch.setattr(bb, "measure", fake_measure)
    monkeypatch.setattr(bb, "connect_once", fake_connect)
    monkeypatch.setattr(bb, "IDLE_S", 0.1)
    monkeypatch.setattr(bb, "INTERVAL_S", 0.02)

    r = bufferbloat_test()
    assert r.data["idle_ms"] == 15
    assert r.data["down_loaded_ms"] == 200
    assert r.data["down_samples"] >= 5
    assert r.data["grade"] == "D"
