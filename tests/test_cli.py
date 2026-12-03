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
