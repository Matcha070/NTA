"""เทส tool diagnose — rule engine (nta check / perf --summary) ในรูป tool ตัวเดียวให้ agent"""

import pytest

import nta.check
import nta.perf
from nta.models import ToolResult
from nta.rules import engine
from nta.rules.engine import Diagnosis, Finding
from nta.tools import TOOL_REGISTRY
from nta.tools.diagnose import PERF_S, diagnose

ROOT = Finding("fail", "DNS", "DNS ของบ้านหาชื่อ web.lab.test ไม่เจอ", "เปลี่ยน DNS เป็น 1.1.1.1",
               ["dns_lookup"])
NOTE = Finding("info", "Wi-Fi", "ต่อสาย LAN อยู่", "ไม่ต้องทำอะไร")


def step_result(tool, summary):
    return ToolResult(tool=tool, status="pass", summary=summary, duration_ms=1)


@pytest.fixture
def suites(monkeypatch):
    """แทนชุด check/perf + engine ด้วยตัวปลอมที่จดว่าถูกเรียกด้วยอะไร"""
    seen = {}

    def fake_run(name):
        def run(*args, **kwargs):
            seen[name] = (args, kwargs)
            return [nta.check.CheckStep("1", "ping_host",
                                        result=step_result("ping_host", "avg 12.3 ms"))]
        return run

    def fake_judge(name):
        def judge(results):
            seen[name] = [r.tool for r in results]
            return Diagnosis("DNS ของบ้านล่ม", "fail", [ROOT, NOTE])
        return judge

    monkeypatch.setattr(nta.check, "run_check", fake_run("check"))
    monkeypatch.setattr(nta.perf, "run_perf", fake_run("perf"))
    monkeypatch.setattr(engine, "quick_diagnose", fake_judge("quick"))
    monkeypatch.setattr(engine, "slow_diagnose", fake_judge("slow"))
    return seen


def test_connect_runs_the_check_suite_and_quick_diagnose(suites):
    r = diagnose("connect", "web.lab.test")
    assert suites["check"] == (("web.lab.test",), {})
    assert suites["quick"] == ["ping_host"] and "slow" not in suites
    assert r.tool == "diagnose" and r.status == "fail" and r.target == "web.lab.test"


def test_connect_without_target_uses_the_default_site(suites):
    diagnose("connect")
    assert suites["check"] == ((nta.check.DEFAULT_TARGET,), {})


def test_slow_runs_the_perf_suite_for_a_fixed_short_time(suites):
    diagnose("slow")
    assert suites["perf"] == ((None, PERF_S), {})
    assert PERF_S <= 60  # กฎข้อ 3: วัดต่อเนื่อง ≤ 60 วิ
    assert "quick" not in suites


def test_summary_puts_the_root_cause_first_with_the_advice(suites):
    r = diagnose("connect", "web.lab.test")
    lines = r.summary.splitlines()
    assert lines[0] == "DNS ของบ้านล่ม"
    assert "ต้นเหตุ" in lines[1] and "DNS ของบ้านหาชื่อ" in lines[1] and "เปลี่ยน DNS" in lines[1]
    assert r.data["steps"] == [{"tool": "ping_host", "status": "pass", "summary": "avg 12.3 ms"}]
    assert r.data["root_cause"] == ROOT.what


@pytest.mark.parametrize(("kind", "target"), [
    ("fix_everything", None),
    ("connect", "web.lab.test; reboot"),
    ("slow", "a b"),
])
def test_bad_input_is_an_error_and_runs_nothing(suites, kind, target):
    r = diagnose(kind, target)
    assert r.status == "error"
    assert suites == {}


def test_registered_as_a_tool():
    assert TOOL_REGISTRY["diagnose"] is diagnose


def test_real_engine_on_a_healthy_network(monkeypatch):
    """ไม่ปลอม engine: tool ทุกตัวผ่าน → ข้อสรุปไม่ fail"""
    def ok(name):
        return lambda *a, **k: ToolResult(tool=name, status="pass", summary="ok", duration_ms=1)
    for name in TOOL_REGISTRY:
        monkeypatch.setitem(TOOL_REGISTRY, name, ok(name))
    r = diagnose("connect", "web.lab.test")
    assert r.status in ("pass", "warn") and r.summary
