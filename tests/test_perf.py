"""เทส nta perf — ชุดวัด "ช้าเพราะอะไร" (Wi-Fi → การใช้เน็ต → ช่วง A/B/C → DNS → NAT)"""

import pytest
from typer.testing import CliRunner

from nta.cli import app
from nta.models import ToolResult
from nta.perf import perf_verdict, run_perf, segment_rows
from nta.tools import TOOL_REGISTRY
from nta.tools.performance.latency import summarize_latency
from nta.tools.performance.segment import summarize_segments

runner = CliRunner()


def res(tool, status="pass", summary="ok", **data):
    return ToolResult(tool=tool, status=status, summary=summary, data=data, duration_ms=1)


def lat(ip, rtts, sent=10):
    return summarize_latency(ip, ip, sent=sent, rtts=rtts)


GOOD_SEGMENT = summarize_segments(
    {"router": lat("192.168.1.1", [2, 3] * 5), "internet": lat("1.1.1.1", [15, 16] * 5)}, None
)
BAD_WIFI_SEGMENT = summarize_segments(
    {"router": lat("192.168.1.1", [3, 40, 5, 60, 4] * 2), "internet": lat("1.1.1.1", [20, 60] * 5)},
    None,
)


@pytest.fixture
def fake_tools(monkeypatch):
    """แทน tool จริงด้วยตัวปลอม — tool ⚠️ ถ้าถูกเรียกจะพังทันที"""
    calls = []

    def fake(name, result):
        def run(*args, **kwargs):
            calls.append((name, args, kwargs))
            return result

        monkeypatch.setitem(TOOL_REGISTRY, name, run)

    fake("wifi_info", res("wifi_info", summary="-50 dBm ดีมาก", connected=True))
    fake("network_usage", res("network_usage", summary="แทบไม่ได้ใช้", down_mbps=0.0, up_mbps=0.0))
    fake("segment_latency", GOOD_SEGMENT)
    fake("dns_benchmark", res("dns_benchmark", summary="DNS เครื่อง 15 ms", fastest="system"))
    fake("stun_nat_check", res("stun_nat_check", summary="cone", udp_ok=True, nat_type="cone"))
    for heavy in ("bandwidth_test", "bufferbloat_test", "public_ip_info"):
        monkeypatch.setitem(TOOL_REGISTRY, heavy, lambda *a, **k: pytest.fail("ห้ามรัน tool ⚠️"))
    return calls


# ---------- run_perf ----------
def test_runs_light_tools_in_order(fake_tools):
    steps = run_perf()
    assert [s.tool for s in steps] == [
        "wifi_info", "network_usage", "segment_latency", "dns_benchmark", "stun_nat_check",
    ]


def test_target_and_duration_go_to_segment_latency(fake_tools):
    run_perf("game.example", duration=15)
    seg = next(c for c in fake_tools if c[0] == "segment_latency")
    assert seg[2] == {"target": "game.example", "duration": 15}


def test_on_step_called_for_each_step(fake_tools):
    seen = []
    run_perf(on_step=seen.append)
    assert len(seen) == 5


# ---------- segment_rows ----------
def test_segment_rows_from_good_result():
    rows = segment_rows(GOOD_SEGMENT)
    assert [r["segment"] for r in rows] == ["A", "B"]
    assert rows[0]["status"] == "pass"
    assert "+2.5 ms" in rows[0]["text"]
    assert "+13 ms" in rows[1]["text"]


def test_problem_row_is_warn_with_reason():
    rows = segment_rows(BAD_WIFI_SEGMENT)
    assert rows[0]["status"] == "warn"
    assert "jitter" in rows[0]["text"]


def test_unreachable_internet_row_is_fail():
    seg = summarize_segments(
        {"router": lat("192.168.1.1", [2] * 10), "internet": lat("1.1.1.1", [])}, None
    )
    assert segment_rows(seg)[1]["status"] == "fail"


def test_router_silent_row_is_skipped():
    seg = summarize_segments(
        {"router": lat("192.168.1.1", []), "internet": lat("1.1.1.1", [15] * 10)}, None
    )
    assert segment_rows(seg)[0]["status"] == "skipped"


# ---------- perf_verdict ----------
def steps_with(fake_tools_unused=None, **overrides):
    from nta.check import CheckStep

    base = {
        "wifi_info": res("wifi_info"),
        "network_usage": res("network_usage", down_mbps=0.0, up_mbps=0.0),
        "segment_latency": GOOD_SEGMENT,
        "dns_benchmark": res("dns_benchmark", fastest="system"),
        "stun_nat_check": res("stun_nat_check", udp_ok=True, nat_type="cone"),
    } | overrides
    return [CheckStep(label=k, tool=k, result=v) for k, v in base.items()]


def test_all_good_names_biggest_segment():
    lines = perf_verdict(steps_with())
    assert lines[0].startswith("✅")
    assert "ช่วง B" in lines[0]


def test_problem_segment_is_the_headline():
    lines = perf_verdict(steps_with(segment_latency=BAD_WIFI_SEGMENT))
    assert "ช่วง A" in lines[0]
    assert lines[0].startswith("👉")


def test_weak_wifi_is_linked_to_segment_a():
    weak = res("wifi_info", status="warn", summary="-78 dBm อ่อน")
    lines = perf_verdict(steps_with(segment_latency=BAD_WIFI_SEGMENT, wifi_info=weak))
    assert any("สัญญาณ Wi-Fi" in line for line in lines)


def test_busy_machine_is_a_caveat():
    busy = res("network_usage", status="warn", down_mbps=40.0, up_mbps=1.0)
    lines = perf_verdict(steps_with(network_usage=busy))
    assert any("40 Mbps" in line and "เพี้ยน" in line for line in lines)


def test_strict_nat_is_mentioned_for_games():
    nat = res("stun_nat_check", status="warn", udp_ok=True, nat_type="symmetric")
    lines = perf_verdict(steps_with(stun_nat_check=nat))
    assert any("symmetric" in line for line in lines)


def test_suggests_heavy_tests_without_running_them():
    lines = perf_verdict(steps_with())
    assert any("bufferbloat_test" in line for line in lines)


# ---------- CLI ----------
def test_cli_perf_shows_segment_table(fake_tools):
    result = runner.invoke(app, ["perf"])
    assert result.exit_code == 0
    assert "ช่วง A" in result.output
    assert "ช่วง B" in result.output


def test_cli_perf_rejects_bad_target():
    result = runner.invoke(app, ["perf", "bad;host"])
    assert result.exit_code == 2


# ---------- nta perf --summary ----------
def test_cli_perf_summary_all_fine(fake_tools):
    out = runner.invoke(app, ["perf", "--summary"])
    assert out.exit_code == 0
    assert "✅" in out.output
    assert "bufferbloat_test" in out.output  # แนะนำวัดตอนมีโหลด
    assert "nta perf →" not in out.output  # ไม่มีตาราง


def test_cli_perf_summary_points_to_segment_a(fake_tools, monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "segment_latency", lambda **kw: BAD_WIFI_SEGMENT)
    out = runner.invoke(app, ["perf", "-s"])
    assert out.exit_code == 0  # ช้า = warn ไม่ใช่พัง
    assert "ช่วง A" in out.output
    assert "แออัด" in out.output  # สัญญาณ -50 dBm แรง → ไม่โทษสัญญาณ