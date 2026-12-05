"""เทส get_monitor_results — สรุป monitor รายชั่วโมง (เวลา UTC ในเทส · ตัวเลขสมมติ)"""

from datetime import UTC, datetime, timedelta

import pytest

from nta.store import MonitorSample, Store
from nta.tools.history import monitor_results
from nta.tools.history.monitor_results import get_monitor_results, hourly

T0 = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)  # 20:00


def s(minutes, median=30.0, p95=40.0, loss=0.0, status="pass", label="หอ", jitter=2.0):
    return MonitorSample(label=label, target="example-game.test",
                         taken_at=T0 + timedelta(minutes=minutes), status=status,
                         median_ms=median, p95_ms=p95, jitter_ms=jitter, loss_pct=loss)


def night():
    """20:00 ดี · 21:00 ช้า (คนใช้เยอะ) · 22:00 ดี แต่มีรอบล่ม 1 รอบ"""
    return [
        s(0), s(20, median=32.0), s(40, median=28.0),
        s(60, median=80.0, p95=150.0), s(80, median=90.0, p95=210.0), s(100, median=85.0),
        s(120), s(140, median=None, p95=None, jitter=None, loss=100.0, status="fail"), s(160),
    ]


def test_hourly_groups_and_summarizes():
    hours = hourly(night(), tz=UTC)
    assert [h["hour"] for h in hours] == ["05/12 20:00", "05/12 21:00", "05/12 22:00"]
    h21 = hours[1]
    assert (h21["rounds"], h21["median_ms"], h21["p95_ms"], h21["failed"]) == (3, 85.0, 210.0, 0)
    h22 = hours[2]
    assert h22["failed"] == 1 and h22["loss_pct"] == pytest.approx(33.3, abs=0.1)
    assert h22["median_ms"] == 30.0  # รอบที่ล่มไม่มี median → ไม่เอามาคิดเป็น 0


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(monitor_results, "TZ", UTC)
    monkeypatch.setattr(monitor_results, "_running_label", lambda: None)
    with Store(":memory:") as st:
        for x in night():
            st.add_sample(x)
        st.add_sample(s(30, median=500.0, label="hotspot"))  # label อื่นต้องไม่ปน
        yield st


def test_loss_beats_slowness_when_picking_the_worst_hour(store):
    r = get_monitor_results("หอ", store=store)
    assert r.tool == "get_monitor_results"
    assert r.data["worst_hour"] == "05/12 22:00"  # packet หาย 33% แย่กว่าช้า 85 ms
    assert r.data["best_hour"] == "05/12 20:00"
    assert r.status == "warn"
    assert "22:00" in r.summary and "รอบล่ม 1" in r.summary


def test_without_loss_the_slowest_hour_is_worst(store):
    store.db.execute("DELETE FROM monitor_samples WHERE status = 'fail'")
    r = get_monitor_results("หอ", store=store)
    assert r.data["worst_hour"] == "05/12 21:00"
    assert "median 85 ms" in r.summary and "median 30 ms" in r.summary  # แย่สุด vs ดีสุด


def test_window_counts_back_from_the_latest_round_not_from_now(store):
    """วัดไว้หลายวันก่อนก็ยังดูได้ · hours=1 = [รอบล่าสุด − 1 ชม., รอบล่าสุด] = 21:40–22:40"""
    r = get_monitor_results("หอ", hours=1, store=store)
    assert r.data["rounds"] == 4
    assert [h["hour"] for h in r.data["hours"]] == ["05/12 21:00", "05/12 22:00"]


def test_no_samples(store):
    r = get_monitor_results("คาเฟ่", store=store)
    assert r.status == "fail" and "ยังไม่มีผล monitor" in r.summary


def test_still_running_is_mentioned(store, monkeypatch):
    monkeypatch.setattr(monitor_results, "_running_label", lambda: "หอ")
    r = get_monitor_results("หอ", store=store)
    assert r.data["running"] is True and "ยังวัดอยู่" in r.summary


@pytest.mark.parametrize("kwargs", [{"label": ""}, {"hours": 0}, {"hours": 200}, {"hours": "24"}])
def test_bad_input(store, kwargs):
    assert get_monitor_results(**({"label": "หอ"} | kwargs), store=store).status == "error"
