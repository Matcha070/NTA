"""เทส store.py — เก็บ snapshot ลง SQLite (ใช้ :memory: ไม่เขียนไฟล์จริง)"""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from nta.models import Snapshot, ToolResult
from nta.store import MonitorSample, Store

T0 = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)


def snap(label="หอ", minutes=0, target="example-game.test", results=None):
    """snapshot ปลอม — ค่าเครือข่ายเป็นตัวอย่าง ไม่ใช่ของจริง"""
    return Snapshot(
        label=label,
        taken_at=T0 + timedelta(minutes=minutes),
        network={"ssid": "TestWiFi", "gateway": "192.168.1.1", "link": "wifi"},
        target=target,
        results=results if results is not None else [
            ToolResult(tool="wifi_info", status="warn", summary="สัญญาณ -72 dBm",
                       data={"signal_dbm": -72, "band": "2.4"}, duration_ms=40),
            ToolResult(tool="segment_latency", target="example-game.test", status="pass",
                       summary="A 3 ms · B 12 ms · C 30 ms", data={"a_ms": 3.0, "c_ms": 30.0},
                       raw="raw lines", duration_ms=10_000),
        ],
    )


@pytest.fixture
def store():
    with Store(":memory:") as s:
        yield s


def test_save_then_load_gives_the_same_snapshot(store):
    original = snap()
    sid = store.save_snapshot(original)
    loaded = store.get_snapshot(sid)
    assert loaded == original.model_copy(update={"id": sid})  # ทุก field กลับมาครบ รวมลำดับผล


def test_unknown_id_is_none(store):
    assert store.get_snapshot(999) is None


def test_latest_snapshot_of_a_label(store):
    store.save_snapshot(snap("หอ", minutes=0))
    newer = store.save_snapshot(snap("หอ", minutes=30))
    store.save_snapshot(snap("hotspot", minutes=60))
    assert store.latest_snapshot("หอ").id == newer
    assert store.latest_snapshot("ไม่มี") is None


def test_list_is_newest_first_without_loading_results(store):
    for i, label in enumerate(["หอ", "hotspot", "หอ"]):
        store.save_snapshot(snap(label, minutes=i * 10))
    rows = store.list_snapshots()
    assert [(r.label, r.taken_at) for r in rows] == [
        ("หอ", T0 + timedelta(minutes=20)),
        ("hotspot", T0 + timedelta(minutes=10)),
        ("หอ", T0),
    ]
    assert rows[0].tools == ["wifi_info", "segment_latency"]  # ชื่อ tool พอ ไม่โหลดผลเต็ม
    assert len(store.list_snapshots(limit=2)) == 2


def test_label_is_data_not_sql(store):
    """SQL injection: label แปลกๆ ต้องถูกเก็บเป็นข้อความเฉยๆ ไม่กลายเป็นคำสั่ง"""
    evil = "x'); DROP TABLE snapshots; --"
    sid = store.save_snapshot(snap(evil))
    assert store.get_snapshot(sid).label == evil
    assert len(store.list_snapshots()) == 1  # ตารางยังอยู่


def test_failed_save_leaves_nothing_half_written(store):
    """transaction: บันทึก snapshot + ผลทุกตัว ต้องได้ครบ หรือไม่ได้อะไรเลย"""
    bad = snap(results=[
        ToolResult(tool="wifi_info", status="pass", summary="ok", duration_ms=1),
        ToolResult(tool="ping_host", status="pass", summary="ok", duration_ms=1,
                   data={"oops": object()}),  # แปลงเป็น JSON ไม่ได้ → พังกลางทาง
    ])
    with pytest.raises(TypeError):
        store.save_snapshot(bad)
    assert store.list_snapshots() == []
    assert store.db.execute("SELECT COUNT(*) FROM tool_results").fetchone()[0] == 0


def test_results_belong_to_a_snapshot(store):
    """foreign key: ผลที่ไม่มีแฟ้มของมันจะถูกปฏิเสธ"""
    with pytest.raises(sqlite3.IntegrityError):
        store.db.execute(
            "INSERT INTO tool_results (snapshot_id, position, tool, status, summary, data, "
            "duration_ms) VALUES (999, 0, 'ping_host', 'pass', 'x', '{}', 1)")


def test_file_store_keeps_data_between_runs(tmp_path):
    path = tmp_path / "sub" / "nta.sqlite3"  # สร้างโฟลเดอร์ให้เองถ้ายังไม่มี
    with Store(path) as s:
        sid = s.save_snapshot(snap())
    with Store(path) as s:  # เปิดใหม่ = เหมือนรัน nta อีกวัน
        assert s.get_snapshot(sid).label == "หอ"


def test_naive_time_is_refused(store):
    """เวลาไม่มี timezone เทียบข้ามเครื่อง/ข้ามวันแล้วงง → ต้องระบุเสมอ"""
    with pytest.raises(ValueError, match="timezone"):
        store.save_snapshot(snap().model_copy(update={"taken_at": datetime(2026, 12, 5, 20, 0)}))


# ---------- monitor_samples: ภาพนิ่งทุก N นาที ----------
def latency(status="pass", **data):
    """ผล latency_monitor ปลอม"""
    return ToolResult(tool="latency_monitor", target="example-game.test", status=status,
                      summary="...", data=data, raw="ping lines", duration_ms=20_000)


def sample(label="หอ", minutes=0, median=30.0):
    return MonitorSample(label=label, target="example-game.test",
                         taken_at=T0 + timedelta(minutes=minutes), status="pass",
                         median_ms=median, p95_ms=median + 10, jitter_ms=2.5, loss_pct=0)


def test_sample_from_latency_result_keeps_only_the_numbers():
    r = latency(median_ms=31.0, p95_ms=58.0, jitter_ms=4.2, loss_pct=5.0,
                spikes=[{"index": 3, "ms": 120}, {"index": 9, "ms": 95}], rtts_ms=[31.0] * 19)
    s = MonitorSample.from_result("หอ", T0, r)
    assert s == MonitorSample(label="หอ", target="example-game.test", taken_at=T0, status="pass",
                              median_ms=31.0, p95_ms=58.0, jitter_ms=4.2, loss_pct=5.0, spikes=2)


def test_a_failed_round_is_still_a_sample():
    """เน็ตล่มตี 3 = ข้อมูล ไม่ใช่ช่องว่าง → loss 100% ไม่มี median"""
    s = MonitorSample.from_result("หอ", T0, latency("fail", loss_pct=100.0, median_ms=None))
    assert (s.status, s.loss_pct, s.median_ms) == ("fail", 100.0, None)


def test_samples_come_back_oldest_first(store):
    for m in (20, 0, 10):  # บันทึกสลับลำดับ
        store.add_sample(sample(minutes=m))
    got = store.samples("หอ")
    assert [s.taken_at for s in got] == [T0 + timedelta(minutes=m) for m in (0, 10, 20)]
    assert got[0] == sample(minutes=0).model_copy(update={"id": got[0].id})


def test_samples_filter_by_label_and_time(store):
    for m in range(0, 60, 10):
        store.add_sample(sample("หอ", minutes=m))
    store.add_sample(sample("hotspot", minutes=30))
    since, until = T0 + timedelta(minutes=20), T0 + timedelta(minutes=40)
    got = store.samples("หอ", since=since, until=until)
    assert [s.taken_at for s in got] == [since, T0 + timedelta(minutes=30)]  # รวม since ไม่รวม until
    assert len(store.samples("hotspot")) == 1
    assert store.samples("ไม่มี") == []


def test_sample_with_naive_time_is_refused(store):
    with pytest.raises(ValueError, match="timezone"):
        store.add_sample(sample().model_copy(update={"taken_at": datetime(2026, 12, 5, 20, 0)}))


def test_monitor_labels_list_what_was_monitored(store):
    """หน้าเว็บใช้ทำเมนูเลือก: label ไหนมีกี่รอบ ล่าสุดเมื่อไหร่ (ใหม่สุดก่อน)"""
    for m in (0, 10):
        store.add_sample(sample("หอ", minutes=m))
    store.add_sample(sample("hotspot", minutes=30))
    assert store.monitor_labels() == [
        {"label": "hotspot", "rounds": 1, "last": T0 + timedelta(minutes=30)},
        {"label": "หอ", "rounds": 2, "last": T0 + timedelta(minutes=10)},
    ]
    with Store(":memory:") as empty:
        assert empty.monitor_labels() == []
