import pytest
from typer.testing import CliRunner

from nta import __version__
from nta.cli import app
from nta.models import ToolResult
from nta.tools import TOOL_REGISTRY

runner = CliRunner()


def test_help_shows_up():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "NTA" in result.output


def test_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def fake_tool() -> ToolResult:
    return ToolResult(tool="get_interfaces", status="pass", summary="ต่อเครือข่ายอยู่", duration_ms=1)


def test_tool_runs_registered_tool(monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "get_interfaces", fake_tool)
    result = runner.invoke(app, ["tool", "get_interfaces", "--explain"])
    assert result.exit_code == 0
    assert "ต่อเครือข่ายอยู่" in result.output
    assert "กำลังทำอะไร" in result.output


def test_tool_json_output(monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "get_interfaces", fake_tool)
    result = runner.invoke(app, ["tool", "get_interfaces", "--json"])
    assert result.exit_code == 0
    assert '"status": "pass"' in result.output


def heavy_tool(ran):
    def bandwidth_test() -> ToolResult:
        ran.append(True)
        return ToolResult(tool="bandwidth_test", status="pass", summary="↓ 100 Mbps", duration_ms=1)

    return bandwidth_test


def test_heavy_tool_declined_does_not_run(monkeypatch):
    ran = []
    monkeypatch.setitem(TOOL_REGISTRY, "bandwidth_test", heavy_tool(ran))
    result = runner.invoke(app, ["tool", "bandwidth_test"], input="n\n")
    assert ran == []
    assert result.exit_code == 1
    assert "MB" in result.output  # บอกต้นทุนก่อนถาม
    assert "[y/N]" in result.output  # Rich ต้องไม่กิน [y/N] เป็น markup
    assert "ไม่ได้รัน" in result.output


def test_heavy_tool_runs_after_yes(monkeypatch):
    ran = []
    monkeypatch.setitem(TOOL_REGISTRY, "bandwidth_test", heavy_tool(ran))
    result = runner.invoke(app, ["tool", "bandwidth_test"], input="y\n")
    assert ran == [True]
    assert result.exit_code == 0


def test_heavy_tool_with_yes_flag_skips_question(monkeypatch):
    ran = []
    monkeypatch.setitem(TOOL_REGISTRY, "bandwidth_test", heavy_tool(ran))
    result = runner.invoke(app, ["tool", "bandwidth_test", "--yes"])
    assert ran == [True]
    assert "[y/N]" not in result.output


def test_unknown_tool_rejected():
    result = runner.invoke(app, ["tool", "rm_everything"])
    assert result.exit_code == 2


def test_target_and_count_passed_through(monkeypatch):
    seen = {}

    def fake_ping(target: str, count: int = 4) -> ToolResult:
        seen.update(target=target, count=count)
        return ToolResult(tool="ping_host", status="pass", summary="ok", duration_ms=1)

    monkeypatch.setitem(TOOL_REGISTRY, "ping_host", fake_ping)
    result = runner.invoke(app, ["tool", "ping_host", "1.1.1.1", "--count", "2"])
    assert result.exit_code == 0
    assert seen == {"target": "1.1.1.1", "count": 2}


def test_port_passed_and_required(monkeypatch):
    seen = {}

    def fake_tcp(target: str, port: int, timeout: int = 3) -> ToolResult:
        seen.update(target=target, port=port)
        return ToolResult(tool="tcp_port_check", status="pass", summary="ok", duration_ms=1)

    monkeypatch.setitem(TOOL_REGISTRY, "tcp_port_check", fake_tcp)
    assert runner.invoke(app, ["tool", "tcp_port_check", "github.com", "-p", "443"]).exit_code == 0
    assert seen == {"target": "github.com", "port": 443}
    # ลืมใส่ --port
    assert runner.invoke(app, ["tool", "tcp_port_check", "github.com"]).exit_code == 2
    # ใส่ --count ให้ tool ที่ไม่รับ
    assert (
        runner.invoke(app, ["tool", "tcp_port_check", "github.com", "-p", "1", "-c", "2"]).exit_code
        == 2
    )


def test_missing_target_rejected(monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "ping_host", lambda target, count=4: None)
    result = runner.invoke(app, ["tool", "ping_host"])
    assert result.exit_code == 2


def test_target_rejected_for_tool_without_target(monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "get_interfaces", fake_tool)
    result = runner.invoke(app, ["tool", "get_interfaces", "1.1.1.1"])
    assert result.exit_code == 2


# ---------- nta monitor (ตัววัด/นาฬิกาปลอม · store เป็นไฟล์ชั่วคราว) ----------
@pytest.fixture
def monitor_env(monkeypatch, tmp_path):
    """แทน latency_monitor + sleep ด้วยของปลอม · env["sleep"] เปลี่ยนได้ในแต่ละเทส"""
    from nta import cli, monitor
    from nta.store import Store

    env = {"measured": [], "db": tmp_path / "nta.sqlite3", "sleep": lambda s: None}

    def measure(target, duration):
        env["measured"].append((target, duration))
        return ToolResult(tool="latency_monitor", target=target, status="pass", summary="ok",
                          data={"median_ms": 30.0, "p95_ms": 41.0, "jitter_ms": 2.0,
                                "loss_pct": 0.0, "spikes": []}, duration_ms=1)

    def run_monitor(plan, store, **kw):
        return monitor.run_monitor(plan, store, measure=measure,
                                   sleep=lambda s: env["sleep"](s), **kw)

    monkeypatch.setattr(cli, "run_monitor", run_monitor)
    monkeypatch.setattr(cli, "open_store", lambda: Store(env["db"]))
    env["saved"] = lambda: len(Store(env["db"]).samples("หอ"))
    return env


MONITOR = ["monitor", "--label", "หอ", "--target", "example-game.test", "--every", "10m",
           "--hours", "0.5"]


@pytest.mark.parametrize("change, hint", [
    (["--target", "x;ls"], "hostname"), (["--every", "1m"], "5m"), (["--hours", "48"], "24"),
])
def test_monitor_rejects_bad_values_before_asking(monitor_env, change, hint):
    result = runner.invoke(app, MONITOR + change)
    assert result.exit_code == 2
    assert hint in result.output
    assert "[y/N]" not in result.output
    assert monitor_env["measured"] == []


def test_monitor_tells_the_cost_and_can_be_declined(monitor_env):
    result = runner.invoke(app, MONITOR, input="n\n")
    assert result.exit_code == 1
    assert "3 รอบ" in result.output and "KB" in result.output  # บอกต้นทุนก่อนถาม (กฎข้อ 7)
    assert "[y/N]" in result.output
    assert monitor_env["measured"] == []


def test_monitor_runs_every_round_and_saves(monitor_env):
    result = runner.invoke(app, MONITOR + ["--yes"])
    assert result.exit_code == 0, result.output
    assert "[y/N]" not in result.output
    assert monitor_env["measured"] == [("example-game.test", 20)] * 3
    assert "[3/3]" in result.output and "median 30 ms" in result.output
    assert monitor_env["saved"]() == 3


def test_monitor_ctrl_c_keeps_measured_rounds(monitor_env):
    def stop(seconds):
        raise KeyboardInterrupt

    monitor_env["sleep"] = stop
    result = runner.invoke(app, MONITOR, input="y\n")
    assert result.exit_code == 130
    assert "เก็บไว้ 1 รอบ" in result.output
    assert monitor_env["saved"]() == 1


# ---------- nta compare (snapshot ปลอมใน store ไฟล์ชั่วคราว) ----------
@pytest.fixture
def compare_db(monkeypatch, tmp_path):
    from test_compare import segments, snap

    from nta import cli
    from nta.store import Store

    db = tmp_path / "nta.sqlite3"
    with Store(db) as s:
        s.save_snapshot(snap("หอ"))
        s.save_snapshot(snap("hotspot", minutes=15, ssid="Phone", seg=segments(3.0, 15.0, 31.6)))
    monkeypatch.setattr(cli, "open_store", lambda: Store(db))


def test_compare_shows_table_and_notable(compare_db):
    result = runner.invoke(app, ["compare", "หอ", "hotspot"])
    assert result.exit_code == 0, result.output
    assert "48.3 ms" in result.output and "31.6 ms" in result.output
    assert "hotspot ดีกว่า (31.6 vs 48.3 ms" in result.output
    assert "เทียบไม่แฟร์" not in result.output  # วัดห่างกัน 15 นาที ปลายทางเดียวกัน = แฟร์


def test_compare_unknown_label_lists_what_exists(compare_db):
    result = runner.invoke(app, ["compare", "หอ", "บ้าน"])
    assert result.exit_code == 1
    assert "บ้าน" in result.output and "hotspot" in result.output


def test_compare_same_label_is_rejected(compare_db):
    assert runner.invoke(app, ["compare", "หอ", "หอ"]).exit_code == 2


# ---------- nta suite (tool ปลอม · store ไฟล์ชั่วคราว) ----------
@pytest.fixture
def suite_env(monkeypatch, tmp_path):
    from test_suite import fake_tools

    from nta import cli
    from nta.store import Store

    db = tmp_path / "nta.sqlite3"
    monkeypatch.setattr(cli, "open_store", lambda: Store(db))
    return {"calls": fake_tools(monkeypatch), "db": db, "set_signal": lambda pct: fake_tools(
        monkeypatch, signal=pct)}


def test_suite_runs_and_saves(suite_env):
    from nta.store import Store

    result = runner.invoke(app, ["suite", "--label", "หอ", "example-game.test"])
    assert result.exit_code == 0, result.output
    assert "บันทึกผลวัด 'หอ'" in result.output
    assert "traceroute" in result.output  # แสดงผลทีละ tool
    assert Store(suite_env["db"]).latest_snapshot("หอ").target == "example-game.test"


def test_suite_bandwidth_needs_yes(suite_env):
    result = runner.invoke(app, ["suite", "--label", "หอ", "--bandwidth"], input="n\n")
    assert result.exit_code == 1
    assert "MB" in result.output and "[y/N]" in result.output
    assert suite_env["calls"] == []


def test_suite_bad_label_is_rejected(suite_env):
    assert runner.invoke(app, ["suite", "--label", "", "example-game.test"]).exit_code == 2
    assert suite_env["calls"] == []


def test_suite_then_compare_end_to_end(suite_env):
    """ผู้ใช้จริง: วัดที่หอ → สลับเครือข่าย → วัดอีกที่ → เทียบ (ไม่ใช้ AI เลย)"""
    assert runner.invoke(app, ["suite", "-l", "หอ", "example-game.test"]).exit_code == 0
    suite_env["set_signal"](40)  # อีกที่สัญญาณแย่กว่า
    assert runner.invoke(app, ["suite", "-l", "hotspot", "example-game.test"]).exit_code == 0
    result = runner.invoke(app, ["compare", "หอ", "hotspot"])
    assert result.exit_code == 0, result.output
    assert "สัญญาณ Wi-Fi: หอ ดีกว่า (80 vs 40 %" in result.output
    assert "Wi-Fi เดียวกันแต่สัญญาณต่างกัน 40%" in result.output  # fake ใช้ SSID เดียวกัน


def test_tool_command_refuses_tools_that_need_more_than_a_target():
    """nta tool run_test_suite x → ต้องบอกให้ใช้ nta suite ไม่ใช่ล่มด้วย TypeError"""
    result = runner.invoke(app, ["tool", "run_test_suite", "example-game.test"])
    assert result.exit_code == 2
    assert "label" in result.output and "nta suite" in result.output


def test_monitor_background_spawns_instead_of_running_here(monitor_env, monkeypatch, tmp_path):
    from nta.tools.history import background

    spawned = []
    monkeypatch.setattr(background, "STATE", tmp_path / "monitor.json")
    monkeypatch.setattr(background, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(background, "_spawn", lambda argv, log: spawned.append(argv) or 4321)
    monkeypatch.setattr(background, "_alive", lambda pid: False)
    result = runner.invoke(app, MONITOR + ["--background"], input="y\n")
    assert result.exit_code == 0, result.output
    assert "[y/N]" in result.output  # ยังถามก่อนเหมือนเดิม
    assert len(spawned) == 1 and "4321" in result.output
    assert monitor_env["measured"] == []  # ไม่ได้วัดในหน้าต่างนี้


# ---------- nta monitor-results (กราฟ · store ไฟล์ชั่วคราว) ----------
def test_monitor_results_draws_the_graph(monkeypatch, tmp_path):
    from test_monitor_results import night

    from nta import cli
    from nta.store import Store
    from nta.tools.history import monitor_results

    db = tmp_path / "nta.sqlite3"
    with Store(db) as st:
        for x in night():
            st.add_sample(x)
    monkeypatch.setattr(cli, "open_store", lambda: Store(db))
    monkeypatch.setattr(monitor_results, "_running_label", lambda: None)
    result = runner.invoke(app, ["monitor-results", "หอ"], terminal_width=120)
    assert result.exit_code == 0, result.output
    assert "█" in result.output and "แย่สุด" in result.output and "ทุกรอบ" in result.output
    missing = runner.invoke(app, ["monitor-results", "คาเฟ่"])
    assert missing.exit_code == 1 and "ยังไม่มีผล monitor" in missing.output
