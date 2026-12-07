"""เทสหน้า "ผลวัดย้อนหลัง" ของเว็บ (Phase 7): API อ่านอย่างเดียวจาก store + หน้า /history"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nta.web.app
from nta.config import THRESHOLDS
from nta.models import Snapshot, ToolResult
from nta.store import MonitorSample, Store
from nta.validation import LABEL_MAX
from nta.web.app import create_app

BASE = "http://127.0.0.1:8765"
T0 = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)
STATIC = Path(nta.web.app.__file__).parent / "static"


def snap(label, minutes):
    return Snapshot(
        label=label, taken_at=T0 + timedelta(minutes=minutes),
        network={"ssid": "TestWiFi", "gateway": "192.168.50.1", "link": "wifi"},
        target="example-game.test",
        results=[ToolResult(tool="ping_host", target="1.1.1.1", status="pass",
                            summary="4/4 · avg 5.5 ms", data={"avg_ms": 5.5},
                            raw="Reply from 1.1.1.1 ...", duration_ms=3000)],
    )


def sample(label, minutes, median=30.0, status="pass"):
    return MonitorSample(label=label, target="example-game.test",
                         taken_at=T0 + timedelta(minutes=minutes), status=status,
                         median_ms=median, p95_ms=None if median is None else median + 10,
                         jitter_ms=2.0, loss_pct=100.0 if median is None else 0.0)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "nta.sqlite3"
    with Store(path) as s:
        s.save_snapshot(snap("หอ", 0))
        s.save_snapshot(snap("hotspot", 10))
        for m in range(0, 90, 10):  # 9 รอบ ข้าม 2 ชั่วโมง · รอบที่ 4 ล่ม
            s.add_sample(sample("หอ", m, None if m == 40 else 30.0 + m, "fail" if m == 40 else "pass"))
        s.add_sample(sample("hotspot", 200))
    return path


@pytest.fixture
def client(db):
    app = create_app(lambda: None, open_store=lambda: Store(db))
    return TestClient(app, base_url=BASE)


# ---------- snapshot ----------

def test_snapshot_list_is_newest_first(client):
    got = client.get("/api/snapshots").json()["snapshots"]
    assert [s["label"] for s in got] == ["hotspot", "หอ"]
    assert got[0]["tools"] == ["ping_host"]
    assert got[0]["taken_at"].startswith("2026-12-05T20:10")


def test_snapshot_detail_has_results_but_not_raw_output(client):
    sid = client.get("/api/snapshots").json()["snapshots"][0]["id"]
    got = client.get(f"/api/snapshots/{sid}").json()
    assert got["label"] == "hotspot" and got["network"]["ssid"] == "TestWiFi"
    assert got["results"] == [{"tool": "ping_host", "target": "1.1.1.1", "status": "pass",
                               "summary": "4/4 · avg 5.5 ms", "duration_ms": 3000}]


def test_unknown_snapshot_is_404(client):
    assert client.get("/api/snapshots/999").status_code == 404
    assert client.get("/api/snapshots/abc").status_code == 422


# ---------- monitor ----------

def test_monitor_labels(client):
    got = client.get("/api/monitor").json()["labels"]
    assert [(m["label"], m["rounds"]) for m in got] == [("hotspot", 1), ("หอ", 9)]


def test_monitor_samples_and_hourly_rows(client):
    got = client.get("/api/monitor/samples", params={"label": "หอ"}).json()
    assert got["label"] == "หอ" and got["slow_ms"] == THRESHOLDS.slow_ms  # เส้นเกณฑ์ในกราฟ
    assert len(got["samples"]) == 9
    down = got["samples"][4]
    assert (down["status"], down["median_ms"], down["loss_pct"]) == ("fail", None, 100.0)
    assert sum(h["rounds"] for h in got["hours"]) == 9
    assert sum(h["failed"] for h in got["hours"]) == 1


def test_monitor_hours_counts_back_from_the_last_round(client):
    got = client.get("/api/monitor/samples", params={"label": "หอ", "hours": 0.5}).json()
    assert [s["median_ms"] for s in got["samples"]] == [80.0, 90.0, 100.0, 110.0]


def test_unknown_monitor_label_is_empty(client):
    got = client.get("/api/monitor/samples", params={"label": "ไม่มี"}).json()
    assert got["samples"] == [] and got["hours"] == []


@pytest.mark.parametrize("params", [
    {}, {"label": ""}, {"label": "x" * (LABEL_MAX + 1)}, {"label": "a\nb"},
    {"label": "หอ", "hours": 0}, {"label": "หอ", "hours": 24 * 7 + 1},
])
def test_bad_monitor_query_is_422(client, params):
    assert client.get("/api/monitor/samples", params=params).status_code == 422


# ---------- อ่านอย่างเดียว ----------

@pytest.mark.parametrize("path", ["/api/snapshots", "/api/snapshots/1", "/api/monitor",
                                  "/api/monitor/samples"])
@pytest.mark.parametrize("method", ["post", "put", "delete"])
def test_history_api_is_read_only(client, path, method):
    assert getattr(client, method)(path).status_code == 405


def test_history_api_refuses_other_host_names(db):
    """DNS rebinding: เว็บร้ายอ่านผลวัด (มี SSID / gateway ของเรา) ไม่ได้"""
    c = TestClient(create_app(lambda: None, open_store=lambda: Store(db)),
                   base_url="http://evil.example:8765")
    assert c.get("/api/snapshots").status_code == 400


# ---------- หน้าเว็บ ----------

def test_history_page_is_served_with_the_same_protection(client):
    page = client.get("/history")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert '<script src="/static/history.js"' in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/static/history.js").status_code == 200


def test_history_page_never_renders_text_as_html():
    for name in ("history.html", "history.js"):
        code = (STATIC / name).read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert bad not in code, f"{name}: {bad}"


def test_chat_page_links_to_history():
    assert 'href="/history"' in (STATIC / "index.html").read_text(encoding="utf-8")
