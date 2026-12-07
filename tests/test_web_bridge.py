"""เทส web/bridge — ต่อ ChatSession (รอทีละขั้น) เข้ากับหน้าเว็บผ่านคิว event"""

import json
import threading

from nta.models import InvestigationPlan, Report
from nta.web.bridge import WebChat

PLAN = InvestigationPlan(understood_as="เน็ตช้า", steps=[
    {"step": 1, "action": "segment_latency", "purpose": "วัดช่วง A/B/C"},
    {"step": 2, "action": "show_report", "purpose": "สรุป"},
])
REPORT = Report(title="สรุป", findings=["ช่วง A 22 ms"], confidence="high",
                recommendations=["ใช้สาย LAN"], beginner_explanation="Wi-Fi ช้า")


class FakeSession:
    """แทน ChatSession: ask() เรียก callback ตามบทที่ให้ไว้ (เหมือนของจริงที่เรียกระหว่าง turn)"""

    def __init__(self, script=None):
        self.script = script or (lambda s, text: f"ตอบ: {text}")
        self.ask_confirm = input
        self.on_tool = self.on_tool_done = self.on_plan = self.on_report = None

    def ask(self, text):
        return self.script(self, text)


def drain(chat, timeout=5):
    """อ่าน event จนเจอ idle (จบ turn)"""
    out = []
    while True:
        e = chat.events.get(timeout=timeout)
        out.append(e)
        if e["kind"] == "idle":
            return out


def kinds(events):
    return [e["kind"] for e in events]


def test_a_turn_streams_user_answer_then_idle():
    chat = WebChat(FakeSession())
    assert chat.send("เน็ตช้า")
    events = drain(chat)
    assert kinds(events) == ["user", "answer", "idle"]
    assert events[0]["text"] == "เน็ตช้า" and events[1]["text"] == "ตอบ: เน็ตช้า"
    assert not chat.busy


def test_session_callbacks_become_json_events():
    def script(s, text):
        s.on_tool("ping_host", {"target": "1.1.1.1"})
        s.on_tool_done({"kind": "tool", "name": "ping_host", "args": {"target": "1.1.1.1"},
                        "status": "pass", "summary": "avg 12 ms", "data": {"raw": "x"}})
        s.on_plan(PLAN, False)
        s.on_report(REPORT)
        return "จบ"

    chat = WebChat(FakeSession(script))
    chat.send("ping 1.1.1.1")
    events = drain(chat)
    assert kinds(events) == ["user", "tool", "tool_done", "plan", "report", "answer", "idle"]
    done = events[2]
    assert done["status"] == "pass" and done["summary"] == "avg 12 ms"
    assert "data" not in done  # ผลดิบไม่ส่งไปหน้าเว็บ (ยาว + ไม่จำเป็น)
    assert events[3]["plan"]["understood_as"] == "เน็ตช้า" and events[3]["revised"] is False
    assert events[4]["report"]["likely_cause"] is None
    for e in events:
        json.dumps(e)  # ทุก event ส่งเป็น JSON ได้


def test_only_one_turn_at_a_time():
    release = threading.Event()

    def slow(s, text):
        release.wait(5)
        return "ช้า"

    chat = WebChat(FakeSession(slow))
    assert chat.send("ข้อความแรก")
    assert chat.busy
    assert not chat.send("ส่งซ้อน")  # กำลังทำอยู่ = ปฏิเสธ ไม่ต่อคิว
    release.set()
    assert kinds(drain(chat)) == ["user", "answer", "idle"]
    assert chat.send("ข้อความที่สอง")  # จบแล้วส่งใหม่ได้
    drain(chat)


QUESTION = "⚠️ bufferbloat_test: ใช้ data ~300 MB\nรันเลยไหม? [y/N] "


def confirm_script(s, text):
    return f"ผู้ใช้ตอบ {s.ask_confirm(QUESTION)}"


def wait_for(chat, kind):
    while (e := chat.events.get(timeout=5))["kind"] != kind:
        pass
    return e


def test_confirm_waits_for_the_button():
    chat = WebChat(FakeSession(confirm_script))
    assert not chat.answer_confirm(True)  # ยังไม่มีคำถาม = กดไม่ได้
    chat.send("วัด bufferbloat")
    asked = wait_for(chat, "confirm")
    assert "300 MB" in asked["text"]
    assert chat.answer_confirm(True)
    assert not chat.answer_confirm(False)  # ตอบไปแล้ว กดซ้ำไม่เปลี่ยนผล
    assert wait_for(chat, "answer")["text"] == "ผู้ใช้ตอบ y"


def test_no_button_is_no():
    chat = WebChat(FakeSession(confirm_script))
    chat.send("วัด bufferbloat")
    wait_for(chat, "confirm")
    assert chat.answer_confirm(False)
    assert wait_for(chat, "answer")["text"] == "ผู้ใช้ตอบ n"


def test_nobody_answers_means_no():
    """กฎข้อ 7: ไม่มีใครตอบ = ไม่ยอม"""
    chat = WebChat(FakeSession(confirm_script), confirm_timeout=0.05)
    chat.send("วัด bufferbloat")
    events = drain(chat)
    assert kinds(events) == ["user", "confirm", "confirm_timeout", "answer", "idle"]
    assert events[3]["text"] == "ผู้ใช้ตอบ n"
    assert not chat.answer_confirm(True)  # หมดเวลาแล้ว กดทีหลังไม่มีผล


def test_a_new_turn_drops_events_nobody_read():
    """ปิดแท็บกลาง turn → event ที่เหลือค้างคิว · turn ใหม่ต้องไม่ได้ของเก่าปนมา"""
    chat = WebChat(FakeSession())
    chat.send("ข้อความแรก")
    while chat.busy:  # รอจบ turn แต่ไม่อ่านคิว (เหมือนไม่มีใครฟังแล้ว)
        threading.Event().wait(0.01)
    chat.send("ข้อความที่สอง")
    events = drain(chat)
    assert events[0] == {"kind": "user", "text": "ข้อความที่สอง"}


def test_a_crash_ends_the_turn_with_an_error_event():
    def boom(s, text):
        raise RuntimeError("Ollama ไม่ตอบ")

    chat = WebChat(FakeSession(boom))
    chat.send("เน็ตช้า")
    events = drain(chat)
    assert kinds(events) == ["user", "error", "idle"]
    assert "Ollama ไม่ตอบ" in events[1]["text"]
    assert chat.send("ลองใหม่")  # ไม่ค้างสถานะ busy
    drain(chat)
