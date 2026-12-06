"""เทส lab/eval_driver.py — ผู้ใช้ปลอมเล่นบทกับ ChatSession + LLM ปลอม (ไม่ต้องมี Docker/Ollama)"""

import importlib.util
from pathlib import Path

import pytest
from test_session import FakeLLM, call, say

import nta.agent.session as agent_session
from nta.agent.session import ChatSession
from nta.models import ToolResult
from nta.settings import Settings

_spec = importlib.util.spec_from_file_location(
    "lab_eval_driver", Path(__file__).parent.parent / "lab" / "eval_driver.py"
)
drv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(drv)

REPORT = {
    "title": "DNS ของบ้านล่ม",
    "findings": ["DNS ของเครื่องหาชื่อไม่เจอ แต่ 1.1.1.1 หาเจอ"],
    "likely_cause": "DNS ของ router",
    "confidence": "high",
    "recommendations": ["ลองเปลี่ยน DNS เป็น 1.1.1.1"],
    "beginner_explanation": "DNS เหมือนสมุดโทรศัพท์ของเน็ต",
}


def session(*replies) -> ChatSession:
    return ChatSession(Settings(), client=FakeLLM(*replies), ask_confirm=lambda _: "y")


def ticking():
    """นาฬิกาปลอม: เดินทีละ 2 วิ ทุกครั้งที่ถูกอ่าน"""
    t = [0.0]

    def clock():
        t[0] += 2.0
        return t[0]
    return clock


def test_stops_after_the_report_is_shown():
    s = session(call(("show_report", REPORT)), say("สรุปตามการ์ดครับ"))
    out = drv.run_dialog(s, {"say": "เข้า web.lab.test ไม่ได้"}, clock=ticking())
    assert len(out["turns"]) == 1
    assert out["reported"] is True
    assert "DNS ของ router" in out["report"]
    # หัวข้อ + ต้นเหตุ + คำตอบสุดท้าย · ไม่รวม findings
    assert out["cause"] == "DNS ของบ้านล่ม\nDNS ของ router\nสรุปตามการ์ดครับ"
    assert out["turns"][0]["seconds"] == 2.0
    assert out["guardrails"] == {"nudges": 0, "blocked": 0}


def test_asks_back_gets_the_follow_up_until_max_turns():
    s = session(say("ช่วยเล่าเพิ่มหน่อยครับ?"), say("ยังสรุปไม่ได้ครับ?"))
    out = drv.run_dialog(s, {"say": "เน็ตมีปัญหา", "follow_up": "ตรวจเลย", "max_turns": 2})
    assert [t["user"] for t in out["turns"]] == ["เน็ตมีปัญหา", "ตรวจเลย"]
    assert out["reported"] is False and out["report"] is None
    assert out["cause"] == "ยังสรุปไม่ได้ครับ?"  # ไม่มีรายงาน = คำตอบสุดท้าย


def test_default_follow_up_and_turn_cap():
    s = session(*[say("ถามกลับ?") for _ in range(drv.TURNS_CAP)])
    out = drv.run_dialog(s, {"say": "เน็ตเสีย", "max_turns": 99})
    assert len(out["turns"]) == drv.TURNS_CAP
    assert out["turns"][1]["user"] == drv.FOLLOW_UP


def test_measured_but_no_report_asks_for_a_summary(monkeypatch):
    # วัดแล้ว (ping) แต่ตอบเป็นข้อความธรรมดา → ข้อความถัดไปขอข้อสรุป ไม่ใช่ "ตรวจให้เลย"
    monkeypatch.setitem(agent_session.TOOL_REGISTRY, "ping_host", lambda **kw: _ok())
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("ปิงปกติครับ ต้องการให้ช่วยอะไรอีกไหม?"),
                call(("show_report", REPORT)), say("สรุปตามการ์ดครับ"))
    out = drv.run_dialog(s, {"say": "เน็ตเสีย"})
    assert [t["user"] for t in out["turns"]] == ["เน็ตเสีย", drv.ASK_SUMMARY]
    assert out["asked_summary"] == 1 and out["reported"] is True


def test_keeps_asking_for_a_summary_after_measuring_even_if_a_turn_runs_nothing(monkeypatch):
    # ลองจริง: รอบ 2 โมเดลสรุปเป็นข้อความ (ไม่รัน tool) → รอบ 3 ต้องยังขอสรุป ไม่กลับไป "ตรวจให้เลย"
    monkeypatch.setitem(agent_session.TOOL_REGISTRY, "ping_host", lambda **kw: _ok())
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("ปิงปกติครับ?"),
                say("น่าจะเป็น DNS ครับ"), say("DNS ครับ"))
    out = drv.run_dialog(s, {"say": "เน็ตเสีย"})
    assert [t["user"] for t in out["turns"]][1:] == [drv.ASK_SUMMARY, drv.ASK_SUMMARY]


def test_cause_uses_the_final_answer_when_likely_cause_is_empty():
    s = session(call(("show_report", {**REPORT, "likely_cause": None, "title": "ปัญหาเข้าเว็บ"})),
                say("ปัญหาเกิดจาก DNS ของ router ครับ"))
    out = drv.run_dialog(s, {"say": "เข้าเว็บไม่ได้"})
    assert out["cause"] == "ปัญหาเข้าเว็บ\nปัญหาเกิดจาก DNS ของ router ครับ"


def _ok():
    return ToolResult(tool="ping_host", target="1.1.1.1", status="pass", summary="avg 5 ms",
                      duration_ms=1)


def test_counts_blocked_tool_calls_and_nudges():
    # tool ที่ไม่มีจริง → ERROR (blocked) · คำตอบว่าง → สะกิดให้ตอบ (nudge)
    s = session(call(("hack_router", {})), say(""), say("ตอบแล้วครับ"))
    out = drv.run_dialog(s, {"say": "เน็ตเสีย", "max_turns": 1})
    assert out["guardrails"] == {"nudges": 1, "blocked": 1}
    assert out["tools"] == []
    assert out["tool_calls"] == 1


# ---------- compare_two: สลับเครือข่ายกลางบทสนทนา ----------
def _suite(label, **kw):
    return ToolResult(tool="run_test_suite", target=None, status="pass", summary=f"saved {label}",
                      duration_ms=1)


def test_switches_network_once_after_the_first_suite(monkeypatch):
    monkeypatch.setitem(agent_session.TOOL_REGISTRY, "run_test_suite", _suite)
    monkeypatch.setitem(agent_session.TOOL_REGISTRY, "compare_snapshots",
                        lambda **kw: ToolResult(tool="compare_snapshots", target=None,
                                                status="pass", summary="หอดีกว่า",
                                                duration_ms=1))
    switched = []
    s = session(
        call(("run_test_suite", {"label": "dorm"})), say("วัดหอแล้ว สลับไป hotspot แล้วบอกนะครับ"),
        call(("run_test_suite", {"label": "hotspot"})),
        call(("compare_snapshots", {"label_a": "dorm", "label_b": "hotspot"})),
        call(("show_report", {**REPORT, "title": "hotspot แย่กว่า"})), say("สรุปตามการ์ดครับ"),
    )
    script = {"say": "อยากเทียบหอกับ hotspot", "switch_to": "192.168.50.2", "switch_say": "พร้อม",
              "max_turns": 4}
    out = drv.run_dialog(s, script, switcher=switched.append)
    assert switched == ["192.168.50.2"]
    assert [t["user"] for t in out["turns"]] == ["อยากเทียบหอกับ hotspot", "พร้อม"]
    assert out["switched_after_turn"] == 1
    assert out["labels"] == ["dorm", "hotspot"]
    assert out["tools"] == ["run_test_suite", "run_test_suite", "compare_snapshots"]


def test_no_switch_without_a_measured_suite():
    switched = []
    s = session(say("ต่อเน็ตอะไรอยู่ครับ?"), say("ok"))
    out = drv.run_dialog(s, {"say": "เทียบเน็ต", "switch_to": "192.168.50.2", "max_turns": 2},
                         switcher=switched.append)
    assert switched == [] and out["switched_after_turn"] is None


def test_set_gateway_refuses_anything_but_an_ipv4_address(monkeypatch):
    ran = []
    monkeypatch.setattr(drv.subprocess, "run", lambda argv, **kw: ran.append(argv))
    for bad in ["192.168.50.2; reboot", "hotspot", "::1"]:
        with pytest.raises(ValueError):
            drv.set_gateway(bad)
    drv.set_gateway("192.168.50.2")
    assert ran == [["ip", "route", "replace", "default", "via", "192.168.50.2"]]


def test_before_the_switch_a_side_tool_still_gets_the_follow_up_not_a_summary(monkeypatch):
    # ลองจริง: agent รันแค่ wifi_info แล้วถามว่าต่อเครือข่ายไหน → ยังต้องตอบคำถาม ไม่ใช่ขอสรุป
    monkeypatch.setitem(agent_session.TOOL_REGISTRY, "ping_host", lambda **kw: _ok())
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("ต่อเครือข่ายไหนอยู่ครับ?"),
                say("ok"))
    script = {"say": "เทียบหอกับ hotspot", "follow_up": "หอครับ", "switch_to": "192.168.50.2",
              "max_turns": 2}
    out = drv.run_dialog(s, script, switcher=lambda gw: None)
    assert out["turns"][1]["user"] == "หอครับ"
