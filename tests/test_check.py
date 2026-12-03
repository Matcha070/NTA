"""เทส nta check — ลำดับ bottom-up, การข้ามขั้น และตารางสรุป (ใช้ tool ปลอมทั้งหมด ไม่ออกเน็ต)"""

import pytest
from typer.testing import CliRunner

from nta.check import run_check, tally
from nta.cli import app
from nta.models import ToolResult
from nta.tools import TOOL_REGISTRY


def result(tool, status="pass", **data):
    return ToolResult(tool=tool, status=status, summary=f"{tool} {status}", data=data, duration_ms=1)


@pytest.fixture
def fake_tools(monkeypatch):
    """แทนทุก tool ด้วยตัวปลอมที่จดว่าถูกเรียกด้วยอะไร — ปรับผลได้ผ่าน outcome"""
    calls = []
    outcome = {"get_interfaces": "pass", "gateway": "192.168.1.1"}

    def interfaces():
        calls.append(("get_interfaces",))
        return result("get_interfaces", outcome["get_interfaces"])

    def wifi():
        calls.append(("wifi_info",))
        return result("wifi_info")

    def gateway():
        calls.append(("get_default_gateway",))
        gw = outcome["gateway"]
        return result("get_default_gateway", "pass" if gw else "fail", gateway=gw)

    def ping(target, count=4):
        calls.append(("ping_host", target))
        return result("ping_host")

    def captive(timeout=5):
        calls.append(("captive_portal_check",))
        return result("captive_portal_check")

    def dns(target, record="A"):
        calls.append(("dns_lookup", target))
        return result("dns_lookup")

    def tcp(target, port, timeout=3):
        calls.append(("tcp_port_check", target, port))
        return result("tcp_port_check", "warn")

    def http(target, scheme="https", timeout=5):
        calls.append(("http_check", target, scheme))
        return result("http_check", "fail")

    for name, func in {
        "get_interfaces": interfaces,
        "wifi_info": wifi,
        "get_default_gateway": gateway,
        "ping_host": ping,
        "captive_portal_check": captive,
        "dns_lookup": dns,
        "tcp_port_check": tcp,
        "http_check": http,
    }.items():
        monkeypatch.setitem(TOOL_REGISTRY, name, func)
    return calls, outcome


def test_bottom_up_order_and_arguments(fake_tools):
    calls, _ = fake_tools
    steps = run_check("github.com")
    assert calls == [
        ("get_interfaces",),
        ("wifi_info",),
        ("get_default_gateway",),
        ("ping_host", "192.168.1.1"),  # ping router ด้วย IP จากขั้น gateway
        ("ping_host", "1.1.1.1"),
        ("captive_portal_check",),
        ("dns_lookup", "github.com"),
        ("tcp_port_check", "github.com", 443),
        ("http_check", "github.com", "https"),
    ]
    assert len(steps) == 9
    assert all(s.result is not None for s in steps)


def test_no_gateway_skips_only_router_ping(fake_tools):
    calls, outcome = fake_tools
    outcome["gateway"] = None
    steps = run_check("github.com")
    router = steps[3]
    assert router.result is None and "gateway" in router.skipped
    assert ("ping_host", "1.1.1.1") in calls
    assert len(calls) == 8


def test_no_ip_skips_everything_after(fake_tools):
    calls, outcome = fake_tools
    outcome["get_interfaces"] = "fail"
    steps = run_check("github.com")
    assert calls == [("get_interfaces",)]  # ไม่เสียเวลารอ timeout ขั้นที่เหลือ
    assert all(s.skipped for s in steps[1:])
    assert len(steps) == 9


def test_ip_target_skips_dns(fake_tools):
    calls, _ = fake_tools
    steps = run_check("1.1.1.1")
    dns_step = next(s for s in steps if s.tool == "dns_lookup")
    assert dns_step.result is None and "IP" in dns_step.skipped
    assert not any(c[0] == "dns_lookup" for c in calls)


def test_on_step_reports_progress(fake_tools):
    seen = []
    run_check("github.com", on_step=lambda step: seen.append(step.tool))
    assert seen[0] == "get_interfaces" and len(seen) == 9


def test_tally_counts_statuses(fake_tools):
    counts = tally(run_check("github.com"))
    assert counts == {"pass": 7, "warn": 1, "fail": 1, "error": 0, "skipped": 0}


# ---------- คำสั่ง nta check ----------
runner = CliRunner()


def test_cli_check_prints_table_and_fails_on_fail(fake_tools):
    out = runner.invoke(app, ["check", "github.com"])
    assert out.exit_code == 1  # มี ❌ อย่างน้อย 1 ขั้น → exit code ไม่ใช่ 0 (ใช้ใน script ได้)
    for text in ("✅", "⚠️", "❌", "http_check fail", "DNS"):
        assert text in out.output


def test_cli_check_default_target_and_success(fake_tools, monkeypatch):
    calls, _ = fake_tools
    monkeypatch.setitem(TOOL_REGISTRY, "http_check", lambda target, **kw: result("http_check"))
    monkeypatch.setitem(
        TOOL_REGISTRY, "tcp_port_check", lambda target, port, **kw: result("tcp_port_check")
    )
    out = runner.invoke(app, ["check"])
    assert out.exit_code == 0
    assert ("dns_lookup", "google.com") in calls


def test_cli_check_rejects_bad_target(fake_tools):
    calls, _ = fake_tools
    out = runner.invoke(app, ["check", "google.com; rm -rf /"])
    assert out.exit_code == 2
    assert calls == []


# ---------- nta check --summary (ใช้ rule engine สรุป ไม่ใช้ AI) ----------
def test_cli_check_summary_shows_diagnosis_only(fake_tools):
    out = runner.invoke(app, ["check", "github.com", "--summary"])
    assert out.exit_code == 1
    assert "เว็บปลายทาง" in out.output  # ต้นเหตุจาก engine
    assert "http_check fail" in out.output  # หลักฐาน
    assert "รวม:" not in out.output  # ไม่มีตาราง


def test_cli_check_summary_ping_blocked_is_not_a_failure(fake_tools, monkeypatch):
    def ping(target, count=4):
        status = "fail" if target == "1.1.1.1" else "pass"
        return ToolResult(tool="ping_host", target=target, status=status, summary="ping",
                          duration_ms=1)

    monkeypatch.setitem(TOOL_REGISTRY, "ping_host", ping)
    monkeypatch.setitem(TOOL_REGISTRY, "tcp_port_check",
                        lambda target, port, **kw: result("tcp_port_check", state="open"))
    monkeypatch.setitem(TOOL_REGISTRY, "http_check", lambda target, **kw: result("http_check"))
    out = runner.invoke(app, ["check", "-s"])
    assert out.exit_code == 0  # ตารางมี ❌ แต่ engine รู้ว่าแค่บล็อก ping
    assert "✅" in out.output
    assert "บล็อก ping" in out.output