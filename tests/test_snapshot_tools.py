"""เทส tool list_snapshots / compare_snapshots (ฝั่ง agent) — store :memory: · ค่าสมมติ"""

import pytest
from test_compare import segments, snap

from nta.store import Store
from nta.tools.history.snapshots import compare_snapshots, list_snapshots


@pytest.fixture
def store():
    with Store(":memory:") as s:
        s.save_snapshot(snap("หอ"))
        s.save_snapshot(snap("hotspot", minutes=15, ssid="Phone", seg=segments(3.0, 15.0, 31.6)))
        yield s


def test_list_snapshots_newest_first(store):
    r = list_snapshots(store=store)
    assert r.tool == "list_snapshots" and r.status == "pass"
    assert [s["label"] for s in r.data["snapshots"]] == ["hotspot", "หอ"]
    assert "hotspot" in r.summary and "หอ" in r.summary


def test_list_snapshots_empty():
    with Store(":memory:") as empty:
        r = list_snapshots(store=empty)
    assert r.data["snapshots"] == [] and "ยังไม่มี" in r.summary


@pytest.mark.parametrize("limit", [0, 51, "5", True])
def test_list_snapshots_limit_is_checked(store, limit):
    assert list_snapshots(limit=limit, store=store).status == "error"


def test_compare_gives_numbers_for_the_model_to_copy(store):
    r = compare_snapshots("หอ", "hotspot", store=store)
    assert r.tool == "compare_snapshots" and r.status == "pass"
    assert "hotspot ดีกว่า (31.6 vs 48.3 ms · ต่าง 16.7 ms)" in r.summary
    row = next(x for x in r.data["rows"] if x["name"] == "ถึงปลายทาง (C)")
    assert row == {"name": "ถึงปลายทาง (C)", "a": 48.3, "b": 31.6, "unit": "ms",
                   "better": "hotspot"}  # ชื่อ label แทน "a"/"b" — โมเดลไม่ต้องเดา
    assert r.data["warnings"] == []


def test_compare_warns_in_summary(store):
    store.save_snapshot(snap("บ้าน", minutes=6 * 60))
    r = compare_snapshots("หอ", "บ้าน", store=store)
    assert r.status == "warn" and "เทียบไม่แฟร์" in r.summary and "ห่างกัน 6 ชม." in r.summary


def test_compare_unknown_label_lists_known_ones(store):
    r = compare_snapshots("หอ", "คาเฟ่", store=store)
    assert r.status == "fail"
    assert "คาเฟ่" in r.summary and "hotspot" in r.summary


@pytest.mark.parametrize("a, b", [("หอ", "หอ"), ("", "hotspot"), ("หอ", None)])
def test_compare_bad_labels(store, a, b):
    assert compare_snapshots(a, b, store=store).status == "error"
