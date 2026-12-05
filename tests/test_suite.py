"""เทส run_test_suite — ชุดวัดมาตรฐาน (tool ปลอมทั้งหมด · store :memory: · ค่าเครือข่ายสมมติ)"""

import pytest

from nta.models import ToolResult
from nta.store import Store
from nta.tools import TOOL_REGISTRY
from nta.tools.history.suite import SEGMENT_S, run_test_suite

GAME = "example-game.test"
BASE = ["wifi_info", "get_default_gateway", "segment_latency", "dns_benchmark", "stun_nat_check"]


def fake_tools(monkeypatch, signal=80) -> list[tuple[str, dict]]:
    """แทนทุก tool ในชุดด้วยตัวปลอม → คืนรายการที่จดว่าเรียกตัวไหน ด้วย args อะไร"""
    seen: list[tuple[str, dict]] = []
    data = {
        "wifi_info": {"connected": True, "ssid": "TestWiFi", "signal_pct": signal},
        "get_default_gateway": {"gateway": "192.168.1.1", "interface": "Wi-Fi"},
    }
    status = {"dns_benchmark": "warn"}

    def fake(name):
        def tool(*args, **kwargs):
            assert not args, f"{name} ควรเรียกด้วย keyword args"
            seen.append((name, kwargs))
            return ToolResult(tool=name, status=status.get(name, "pass"), summary=f"{name} ok",
                              data=data.get(name, {}), duration_ms=1)
        return tool

    for name in BASE + ["tcp_latency", "traceroute", "bandwidth_test"]:
        monkeypatch.setitem(TOOL_REGISTRY, name, fake(name))
    return seen


@pytest.fixture
def calls(monkeypatch):
    return fake_tools(monkeypatch)


@pytest.fixture
def store():
    with Store(":memory:") as s:
        yield s


def test_base_suite_runs_in_fixed_order_and_is_saved(calls, store):
    result = run_test_suite("หอ", store=store)
    assert [name for name, _ in calls] == BASE
    assert result.tool == "run_test_suite" and result.status == "warn"  # แย่สุดของทั้งชุด
    snap = store.get_snapshot(result.data["snapshot_id"])
    assert snap.label == "หอ" and snap.target is None
    assert [r.tool for r in snap.results] == BASE
    assert snap.network == {"ssid": "TestWiFi", "gateway": "192.168.1.1", "link": "wifi"}


def test_target_adds_tcp_and_traceroute_with_fixed_params(calls, store):
    run_test_suite("หอ", target=GAME, store=store)
    assert [name for name, _ in calls] == BASE + ["tcp_latency", "traceroute"]
    args = dict(calls)
    assert args["segment_latency"] == {"target": GAME, "duration": SEGMENT_S}  # ล็อกไว้ทุกครั้ง
    assert args["dns_benchmark"] == {"target": GAME}
    assert args["tcp_latency"] == {"target": GAME}


def test_ip_target_skips_dns_name(calls, store):
    run_test_suite("หอ", target="203.0.113.5", store=store)
    assert dict(calls)["dns_benchmark"] == {}  # IP ไม่มีชื่อให้ถาม DNS


def test_bandwidth_only_when_asked(calls, store):
    run_test_suite("หอ", include_bandwidth=True, store=store)
    assert [name for name, _ in calls][-1] == "bandwidth_test"


def test_summary_is_short_and_data_has_each_tool_summary(calls, store):
    result = run_test_suite("หอ", store=store)
    assert "หอ" in result.summary and f"#{result.data['snapshot_id']}" in result.summary
    assert "✅ 4" in result.summary and "⚠️ 1" in result.summary
    assert "nta " not in result.summary  # agent เรียก tool เอง ไม่สั่งผู้ใช้รันคำสั่ง
    assert result.data["tools"] == [
        {"tool": n, "status": "warn" if n == "dns_benchmark" else "pass", "summary": f"{n} ok"}
        for n in BASE]


def test_progress_callback(calls, store):
    seen = []
    run_test_suite("หอ", store=store, on_step=lambda r: seen.append(r.tool))
    assert seen == BASE


@pytest.mark.parametrize("kwargs", [{"label": ""}, {"label": "x" * 41}, {"target": "x; rm -rf /"}])
def test_bad_input_runs_nothing_and_saves_nothing(calls, store, kwargs):
    result = run_test_suite(**({"label": "หอ"} | kwargs), store=store)
    assert result.status == "error"
    assert calls == []
    assert store.list_snapshots() == []


@pytest.mark.parametrize("value", ["true", "false", 1])
def test_include_bandwidth_must_be_a_real_bool(calls, store, value):
    """โมเดลส่ง "false" เป็นข้อความ → ห้ามตีความเป็น "ใช่" แล้ววัดหนักเงียบๆ"""
    assert run_test_suite("หอ", include_bandwidth=value, store=store).status == "error"
    assert calls == []
