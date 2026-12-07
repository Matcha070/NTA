"""เทส agent/session.py — agent loop + guardrails ด้วย LLM ปลอม (กำหนดคำตอบไว้ล่วงหน้าทีละรอบ)"""

import json
from types import SimpleNamespace

import httpx
import openai
import pytest

from nta.agent.session import MAX_CALLS_PER_TURN, ChatSession, estimate_tokens
from nta.agent.tool_schemas import GROUPS, schemas_for
from nta.models import ToolResult
from nta.settings import Settings
from nta.tools import TOOL_REGISTRY


# ---------- LLM ปลอม ----------
class FakeLLM:
    """แทน openai.OpenAI — ตอบตามลำดับที่กำหนด และจดว่าถูกเรียกด้วยอะไร"""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):  # รวม KeyboardInterrupt (ไม่ใช่ลูกของ Exception)
            raise reply
        # usage = จำนวน token ที่ API รายงาน (ใส่ไว้ที่ reply ได้ ถ้าเทสต้องการ)
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)],
                               usage=getattr(reply, "usage", None))


def say(text):
    return SimpleNamespace(content=text, tool_calls=None)


def call(*calls):
    """call(("ping_host", {"target": "1.1.1.1"}), ...) — arguments เป็น string แบบที่ Ollama ส่งมา"""
    return SimpleNamespace(content="", tool_calls=[
        SimpleNamespace(
            id=f"c{i}",
            function=SimpleNamespace(
                name=name, arguments=args if isinstance(args, str) else json.dumps(args)
            ),
        )
        for i, (name, args) in enumerate(calls)
    ])


def tool_names(request):
    return [t["function"]["name"] for t in request.get("tools") or []]


def tool_replies(session):
    return [m["content"] for m in session.messages if m["role"] == "tool"]


@pytest.fixture
def ran(monkeypatch):
    """แทน tool จริงด้วยตัวปลอมที่จดการเรียก — ไม่ออกเน็ต"""
    calls = []

    def fake(name):
        def run(**kwargs):
            calls.append((name, kwargs))
            return ToolResult(tool=name, status="pass", summary=f"{name} ok",
                              data={"n": 1}, raw="RAW-OUTPUT", duration_ms=1)
        return run

    for name in TOOL_REGISTRY:
        monkeypatch.setitem(TOOL_REGISTRY, name, fake(name))
    return calls


def session(*replies, answers=("n",)):
    answers = list(answers)
    s = ChatSession(Settings(), client=FakeLLM(*replies), ask_confirm=lambda _: answers.pop(0))
    return s


# ---------- ตอบตรงๆ ----------
def test_plain_answer_ends_the_turn():
    s = session(say("สวัสดี ถามเรื่องเน็ตได้เลย"))
    assert s.ask("หวัดดี") == "สวัสดี ถามเรื่องเน็ตได้เลย"
    req = s.client.requests[0]
    assert req["model"] == "qwen3:8b"
    assert req["temperature"] == 0
    assert "ping_host" in tool_names(req) and "tcp_port_check" not in tool_names(req)  # core เท่านั้น
    assert [m["role"] for m in s.messages] == ["system", "user", "assistant"]


def test_think_block_is_hidden():
    s = session(say("<think>user wants hello</think>\n\nสวัสดีครับ"))
    assert s.ask("hi") == "สวัสดีครับ"


# ---------- เรียก tool ----------
def test_tool_call_runs_and_result_goes_back(ran):
    seen = []
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("ping ปกติ"))
    s.on_tool = lambda name, args: seen.append(name)
    assert s.ask("ping 1.1.1.1 หน่อย") == "ping ปกติ"
    assert ran == [("ping_host", {"target": "1.1.1.1"})]
    assert seen == ["ping_host"]
    reply = json.loads(tool_replies(s)[0])
    assert reply["status"] == "pass" and reply["summary"] == "ping_host ok"
    assert "RAW-OUTPUT" not in tool_replies(s)[0]  # ไม่ส่ง raw ให้โมเดล
    assert s.messages[-3]["tool_calls"][0]["function"]["name"] == "ping_host"


def test_unexpected_arguments_are_dropped(ran):
    s = session(call(("ping_host", {"target": "1.1.1.1", "timeout": 999})), say("ok"))
    s.ask("ping")
    assert ran == [("ping_host", {"target": "1.1.1.1"})]  # timeout ไม่อยู่ในเมนู → ตัดทิ้ง


def test_bad_json_asks_the_model_to_fix(ran):
    s = session(call(("ping_host", "{target: 1.1.1.1")), say("ขอโทษครับ"))
    assert s.ask("ping") == "ขอโทษครับ"
    assert ran == []
    assert "not valid JSON" in tool_replies(s)[0]


def test_unknown_tool_is_refused(ran):
    s = session(call(("format_disk", {})), say("ทำไม่ได้"))
    s.ask("ลบดิสก์")
    assert ran == []
    assert "unknown tool" in tool_replies(s)[0]


def test_tool_from_closed_group_needs_enable_tools(ran):
    s = session(call(("tcp_port_check", {"target": "github.com", "port": 443})), say("ok"))
    s.ask("ลองดูหน่อย")  # ไม่มีคำบอกอาการ → กลุ่มยังปิด
    assert ran == []
    assert "enable_tools" in tool_replies(s)[0]


# eval Phase 6: ผิด 4/5 ข้อเพราะ tool ที่ตรงอาการอยู่หลัง enable_tools แล้วโมเดลไม่เคยเปิด
@pytest.mark.parametrize(("text", "groups", "tool"), [
    ("เข้าเว็บ web.lab.test ไม่ได้ ช่วยดูหน่อยครับ", {"connectivity"}, "http_check"),
    ("เช็ค port 443 ของ github.com ให้หน่อย", {"connectivity"}, "tcp_port_check"),
    ("เข้าเว็บได้ปกติ แต่เกมออนไลน์กับ voice chat ต่อไม่ติด", {"nat"}, "stun_nat_check"),
    ("เวลามีคนโหลดไฟล์ ปิงพุ่งมาก", {"performance"}, "bufferbloat_test"),
    ("เน็ตกระตุกเป็นพักๆ", {"performance"}, "segment_latency"),
])
def test_symptom_words_open_the_matching_groups_before_asking(ran, text, groups, tool):
    s = session(say("ok"))
    s.ask(text)
    assert groups <= s.groups
    assert tool in tool_names(s.client.requests[0])


@pytest.mark.parametrize(("text", "nat"), [
    # eval รอบ 2: "เกม" อย่างเดียวเปิด nat → AI ตรวจ NAT แทนแยกช่วง แล้วบอกว่าเน็ตปกติ
    ("เน็ตกระตุกเป็นพักๆ เล่นเกมแล้ววาร์ปบ่อย", False),  # NAT ไม่ทำให้กระตุก
    ("เกมต่อไม่ติดเลย", True),
    ("เข้าเกมไม่ได้ แต่เว็บปกติ", True),
    ("เกมหาห้องไม่เจอ", True),
])
def test_nat_opens_only_when_a_game_cannot_connect(ran, text, nat):
    s = session(say("ok"))
    s.ask(text)
    assert ("nat" in s.groups) is nat


@pytest.mark.auto_diagnose
# ---------- eval รอบ 1–3: AI 7–9/12 (ไม่เรียก tool ที่ตรงอาการ) vs rule engine 12/12 ----------
# → ข้อความที่บอกอาการ = รัน diagnose (rule engine) ให้ก่อนถามโมเดล แล้วโมเดลอธิบายผล
@pytest.mark.parametrize(("text", "args"), [
    ("เข้าเว็บ web.lab.test ไม่ได้ ช่วยดูหน่อยครับ", {"kind": "connect", "target": "web.lab.test"}),
    ("เน็ตใช้ไม่ได้เลย เข้าเว็บไหนก็ไม่ได้", {"kind": "connect"}),
    ("เน็ตกระตุกเป็นพักๆ เล่นเกมแล้ววาร์ปบ่อย", {"kind": "slow"}),
    ("เข้า web.lab.test ช้ามาก แต่เว็บอื่นปกติ", {"kind": "slow", "target": "web.lab.test"}),
    ("เข้าเว็บได้ปกติ แต่เกมออนไลน์กับ voice chat ต่อไม่ติดเลย", {"kind": "slow"}),  # perf มี NAT
])
def test_symptoms_run_the_rule_engine_before_asking_the_model(ran, text, args):
    s = session(say("ok"), say("ไม่ทำการ์ด"))  # ผล engine อย่างเดียวก็สะกิดให้ทำการ์ด
    s.ask(text)
    assert ran == [("diagnose", args)]
    first = s.client.requests[0]["messages"]
    assert first[-1]["role"] == "tool" and "diagnose ok" in first[-1]["content"]
    assert s.stats.tool_calls == 1  # นับรวมในเพดาน 15
    assert [e["name"] for e in s.transcript if e["kind"] == "tool"] == ["diagnose"]


@pytest.mark.auto_diagnose
@pytest.mark.parametrize("text", [
    "ping 1.1.1.1",  # ขอวัดอย่างเดียว → ทำแค่นั้น
    "เช็ค port 443 ของ github.com ให้หน่อย",
    "IP ของเครื่องผมคืออะไร",
    "ตอนนี้ต่อเน็ตหออยู่ อยากรู้ว่าเน็ตหอกับ hotspot มือถือ อันไหนดีกว่ากัน",
])
def test_no_rule_engine_run_without_a_described_problem(ran, text):
    s = session(say("ok"))
    s.ask(text)
    assert "diagnose" not in [n for n, _ in ran]


@pytest.mark.auto_diagnose
def test_rule_engine_runs_once_per_chat(ran):
    # ยังไม่มีการ์ด → ทุก turn ที่ตอบข้อความเฉยๆ ถูกสะกิด 1 ครั้ง (เหมือนกติกาเดิม)
    s = session(say("ok"), say("ไม่ทำการ์ด"), say("ok"), say("ไม่ทำการ์ด"))
    s.ask("เน็ตกระตุก")
    s.ask("ยังกระตุกอยู่เลย")
    assert [n for n, _ in ran] == ["diagnose"]


@pytest.mark.auto_diagnose
def test_rule_engine_result_alone_is_enough_for_a_report_card(ran):
    s = session(say("DNS ของบ้านเสียครับ"), call(("show_report", NO_NUMBERS)), say("ดูการ์ดครับ"))
    shown = reported(s)
    assert s.ask("เข้าเว็บ web.lab.test ไม่ได้") == "ดูการ์ดครับ"
    assert len(shown) == 1


def test_no_symptom_words_keep_the_menu_small(ran):
    s = session(say("ok"))
    s.ask("IP ของเครื่องผมคืออะไร")
    assert s.groups == {"core"}


def test_system_prompt_names_the_tool_for_each_symptom():
    from nta.agent.session import SYSTEM_PROMPT

    for tool in ("tcp_port_check", "http_check", "stun_nat_check", "bufferbloat_test"):
        assert tool in SYSTEM_PROMPT, tool


def test_enable_tools_opens_more_tools_next_round(ran):
    s = session(call(("enable_tools", {"groups": ["performance"]})),
                call(("network_usage", {})), say("ใช้เน็ตน้อย"))
    s.ask("ตอนนี้ใช้เน็ตเยอะไหม")
    assert "network_usage" not in tool_names(s.client.requests[0])
    assert "network_usage" in tool_names(s.client.requests[1])
    assert ran == [("network_usage", {})]
    assert s.groups == {"core", "performance"}


def test_tool_crash_does_not_break_the_chat(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("driver exploded")

    monkeypatch.setitem(TOOL_REGISTRY, "get_interfaces", boom)
    s = session(call(("get_interfaces", {})), say("tool พัง"))
    assert s.ask("IP อะไร") == "tool พัง"
    assert "ERROR" in tool_replies(s)[0] and "driver exploded" in tool_replies(s)[0]


def test_missing_arguments_are_explained_not_crashed(ran):
    """เจอใน demo Phase 7: โมเดลเรียก compare_snapshots() ไม่ใส่ label → TypeError ดิบโผล่ในแชท"""
    s = session(call(("ping_host", {})), call(("ping_host", {"target": "1.1.1.1"})), say("ok"))
    shown = []
    s.on_tool_done = shown.append
    s.ask("ping ให้หน่อย")
    assert ran == [("ping_host", {"target": "1.1.1.1"})]  # รอบที่ขาด target ไม่ได้รัน tool เลย
    reply = tool_replies(s)[0]
    assert "missing required argument" in reply and "target" in reply
    assert (shown[0]["status"], shown[0]["summary"]) == ("error", "โมเดลส่งค่าไม่ครบ: ขาด target")
    assert "TypeError" not in reply + shown[0]["summary"]


# ---------- guardrails ----------
def test_same_call_third_time_reuses_result(ran):
    same = ("ping_host", {"target": "1.1.1.1"})
    s = session(call(same), call(same), call(same), say("พอแล้ว"))
    s.ask("ping")
    assert len(ran) == 2
    assert "Already ran" in tool_replies(s)[2]


def test_tool_limit_then_summary_without_tools(ran):
    many = [call(("ping_host", {"target": f"h{i}.test"})) for i in range(MAX_CALLS_PER_TURN + 3)]
    s = session(*many[:MAX_CALLS_PER_TURN], say("สรุปจากที่มี"))
    assert s.ask("วัดทุกอย่าง") == "สรุปจากที่มี"
    assert len(ran) == MAX_CALLS_PER_TURN == 15
    last = s.client.requests[-1]
    assert not last.get("tools")  # รอบสรุป ไม่ให้เรียก tool อีก
    assert "limit" in last["messages"][-1]["content"]


def test_extra_calls_in_one_message_beyond_limit_are_skipped(ran):
    batch = call(*[("ping_host", {"target": f"h{i}.test"}) for i in range(MAX_CALLS_PER_TURN + 2)])
    s = session(batch, say("สรุป"))
    s.ask("วัดรวดเดียว")
    assert len(ran) == MAX_CALLS_PER_TURN
    assert len(tool_replies(s)) == MAX_CALLS_PER_TURN + 2  # ทุก call ต้องมีคำตอบ ไม่งั้น API งง
    assert "limit" in tool_replies(s)[-1]


@pytest.mark.parametrize(("answer", "runs"), [("n", 0), ("y", 1)])
def test_heavy_tool_asks_user_first(ran, answer, runs):
    s = session(call(("enable_tools", {"groups": ["performance"]})),
                call(("bandwidth_test", {})), say("เสร็จ"), answers=[answer])
    s.ask("วัดความเร็ว")
    assert len([c for c in ran if c[0] == "bandwidth_test"]) == runs
    if not runs:
        assert "declined" in tool_replies(s)[-1]


# ---------- คำตอบว่าง (เจอจริงกับ qwen3:8b หลังเรียก tool) ----------
def test_empty_answer_gets_one_nudge_without_tools(ran):
    s = session(call(("wifi_info", {})), say("<think>hmm</think>"), say("ใช้ Wi-Fi ครับ"))
    assert s.ask("เน็ตช้า") == "ใช้ Wi-Fi ครับ"
    last = s.client.requests[-1]
    assert not last.get("tools")
    assert "empty" in last["messages"][-1]["content"]


def test_still_empty_after_nudge_tells_the_user(ran):
    s = session(say(""), say("   "))
    text = s.ask("เน็ตช้า")
    assert "nta check --summary" in text
    assert len(s.client.requests) == 2  # สะกิดครั้งเดียว ไม่วนไม่จบ


# ---------- ภาษาจีนหลุด (เจอจริง: "丢包") ----------
def test_chinese_answer_is_rewritten_once(ran):
    s = session(say("ตอนนี้มี 丢包 ครับ"), say("ตอนนี้มี packet loss ครับ"))
    assert s.ask("เน็ตกระตุก") == "ตอนนี้มี packet loss ครับ"
    assert s.foreign == []
    last = s.client.requests[-1]
    assert not last.get("tools")
    assert "丢包" in last["messages"][-1]["content"]  # บอกโมเดลว่าคำไหนผิด


def test_still_chinese_after_rewrite_is_flagged(ran):
    s = session(say("มี 丢包"), say("ยังมี 丢包 อยู่"))
    assert s.ask("เน็ตกระตุก") == "ยังมี 丢包 อยู่"
    assert s.foreign == ["丢包"]
    assert len(s.client.requests) == 2  # เขียนใหม่ครั้งเดียว ไม่วน


def test_empty_rewrite_keeps_the_first_answer(ran):
    s = session(say("มี 丢包 2%"), say(""))
    assert s.ask("เน็ตกระตุก") == "มี 丢包 2%"
    assert s.foreign == ["丢包"]


def test_thai_english_answer_is_not_rewritten(ran):
    s = session(say("ping ต่ำ ถือว่าดี ✅"))  # ไม่มีตัวเลข: เทสนี้ตรวจแค่ด่านภาษา
    s.ask("ปิงเป็นไง")
    assert len(s.client.requests) == 1
    assert s.foreign == []


def test_numbers_are_checked_on_the_final_answer(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("avg 47.6 丢包"),
                say("avg 99.9 ms"), say("avg 99.9 ms ครับ"))
    s.ask("ping")
    assert s.unverified == ["99.9"]  # ตรวจตัวเลขจากคำตอบที่ผู้ใช้เห็นจริง
    assert len(s.client.requests) == 4  # ด่านภาษา 1 ครั้ง + ด่านตัวเลข 1 ครั้ง


# ---------- หลายข้อความ / LLM ล่ม ----------
def test_history_carries_over_between_messages():
    s = session(say("ช่วยสลับไปใช้ hotspot แล้วบอกผมนะครับ"), say("โอเค วัดต่อเลย"))
    s.ask("เทียบ Wi-Fi กับ hotspot")
    s.ask("สลับแล้ว")
    second = s.client.requests[1]["messages"]
    assert any("hotspot" in (m.get("content") or "") for m in second if m["role"] == "assistant")


def test_llm_down_gives_fallback_message():
    err = openai.APIConnectionError(request=httpx.Request("POST", "http://localhost:11434/v1"))
    s = session(err)
    text = s.ask("เน็ตช้า")
    assert "nta check --summary" in text


def avg_ping(monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "ping_host", lambda **kw: ToolResult(
        tool="ping_host", status="pass", summary="avg 47.6 ms", data={"avg_ms": 47.6}, duration_ms=1))


INVENTED_ANSWER = "เฉลี่ย 47.6 ms แต่ jitter 343.7 ms"


def test_invented_numbers_get_one_rewrite(monkeypatch):
    # ลองจริง: เห็นหน้า kb แล้วยังแถมเกณฑ์ 200/500 ms ที่แต่งเอง 2/4 รอบ
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say(INVENTED_ANSWER),
                say("เฉลี่ย 47.6 ms ถือว่าดีครับ"))
    assert s.ask("ping") == "เฉลี่ย 47.6 ms ถือว่าดีครับ"
    assert s.unverified == []
    note = s.client.requests[-1]
    assert not note.get("tools")  # รอบเขียนใหม่ ไม่ให้เรียก tool
    assert "343.7" in note["messages"][-1]["content"]


def test_numbers_still_invented_after_the_rewrite_are_flagged(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say(INVENTED_ANSWER),
                say("jitter 343.7 ms จริงๆ"))
    assert s.ask("ping") == "jitter 343.7 ms จริงๆ"
    assert s.unverified == ["343.7"]  # UI ติดป้าย ℹ️
    assert len(s.client.requests) == 3  # เขียนใหม่ได้ครั้งเดียว ไม่วน


def test_empty_number_rewrite_keeps_the_first_answer(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say(INVENTED_ANSWER),
                say("<think>…</think>"))
    assert s.ask("ping") == INVENTED_ANSWER
    assert s.unverified == ["343.7"]


def test_answer_without_invented_numbers_is_not_rewritten(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("เฉลี่ย 47.6 ms"))
    s.ask("ping")
    assert len(s.client.requests) == 2


def test_results_from_earlier_messages_count_as_evidence(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("47.6 ms"),
                say("เมื่อกี้ได้ 47.6 ms ครับ"))
    s.ask("ping")
    s.ask("เมื่อกี้ได้เท่าไร")
    assert s.unverified == []


# ---------- report_plan: แผนก่อนลงมือ ----------
PLAN = {
    "understood_as": "เน็ตช้า อยากรู้ว่าช้าตรงไหน",
    "steps": [
        {"action": "wifi_info", "purpose": "ดูสัญญาณ Wi-Fi"},
        {"action": "segment_latency", "purpose": "หาว่าช่วงไหนช้า"},
    ],
}


def planned(s):
    shown = []
    s.on_plan = lambda plan, revised: shown.append((plan, revised))
    return shown


def test_plan_is_shown_with_step_numbers(ran):
    s = session(call(("report_plan", PLAN)), say("เริ่มเลย"))
    shown = planned(s)
    s.ask("เน็ตช้า")
    (plan, revised), = shown
    assert plan.understood_as == "เน็ตช้า อยากรู้ว่าช้าตรงไหน"
    assert [st.step for st in plan.steps] == [1, 2]  # โค้ดเติมเลขข้อให้ ไม่ต้องให้โมเดลนับ
    assert plan.steps[1].action == "segment_latency"
    assert revised is False
    assert ran == []  # ไม่ใช่ tool วัดเน็ต
    assert "step 1" in tool_replies(s)[0]  # บอกให้โมเดลลงมือต่อ


def test_second_plan_in_a_turn_is_a_revision(ran):
    s = session(call(("report_plan", PLAN)), call(("report_plan", PLAN)), say("ok"),
                call(("report_plan", PLAN)), say("ok"))
    shown = planned(s)
    s.ask("เน็ตช้า")
    s.ask("ตอนนี้ช้าอีกแล้ว")
    assert [revised for _, revised in shown] == [False, True, False]  # ข้อความใหม่ = แผนใหม่


@pytest.mark.parametrize("bad", [
    {"understood_as": "x", "steps": [{"action": "ping_host", "purpose": "y"}]},  # ขั้นเดียว
    {"steps": PLAN["steps"]},  # ไม่มี understood_as
    {"understood_as": "x", "steps": ["ping_host", "wifi_info"]},  # ขั้นเป็น string
])
def test_bad_plan_goes_back_to_the_model(ran, bad):
    s = session(call(("report_plan", bad)), say("ok"))
    shown = planned(s)
    s.ask("เน็ตช้า")
    assert shown == []
    assert tool_replies(s)[0].startswith("ERROR: invalid plan")


def test_plan_without_a_screen_does_not_crash(ran):
    s = session(call(("report_plan", PLAN)), say("ok"))
    assert s.ask("เน็ตช้า") == "ok"


# ---------- show_report: การ์ดสรุป ----------
REPORT = {
    "title": "เน็ตช้าเพราะ Wi-Fi",
    "findings": ["ping ไป 1.1.1.1 avg 47.6 ms"],
    "likely_cause": "สัญญาณ Wi-Fi อ่อน",
    "confidence": "medium",
    "recommendations": ["ขยับเข้าใกล้ router", "ลองต่อสาย LAN"],
    "beginner_explanation": "สัญญาณอ่อนทำให้ข้อมูลต้องส่งซ้ำ",
}


def reported(s):
    shown = []
    s.on_report = shown.append
    return shown


def test_report_is_shown_and_kept(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("ping_host", {"target": "1.1.1.1"})), call(("show_report", REPORT)),
                say("สรุปอยู่ในการ์ดด้านบนครับ"))
    shown = reported(s)
    s.ask("เน็ตช้า")
    (report,) = shown
    assert report.title == "เน็ตช้าเพราะ Wi-Fi" and report.confidence == "medium"
    assert s.report is report  # เก็บไว้ให้ /save
    assert "do not repeat" in tool_replies(s)[-1]  # ไม่ให้โมเดลพิมพ์ซ้ำยาวๆ
    assert s.unverified == []


# ---------- eval Phase 6: โมเดลไม่เคยทำการ์ด (0/13) → วัดแล้วตอบข้อความเฉยๆ = สะกิด 1 ครั้ง ----------
NO_NUMBERS = {**REPORT, "findings": ["ping ปกติ", "DNS ของบ้านหาชื่อไม่เจอ"]}
TWO_TOOLS = call(("ping_host", {"target": "1.1.1.1"}), ("dns_lookup", {"target": "a.lab.test"}))


def test_measured_but_answered_in_plain_text_gets_one_push_to_show_report(ran):
    s = session(TWO_TOOLS, say("DNS ของบ้านเสียครับ"),
                call(("show_report", NO_NUMBERS)), say("สรุปอยู่ในการ์ดครับ"))
    shown = reported(s)
    assert s.ask("เข้าเว็บไม่ได้") == "สรุปอยู่ในการ์ดครับ"
    assert len(shown) == 1 and s.reported_this_turn
    push = s.client.requests[2]
    assert tool_names(push) == ["show_report"]  # เมนูมีแค่การ์ด
    assert s.transcript[-2] == {"kind": "report", "report": shown[0]}  # การ์ด แล้วคำปิดท้าย


@pytest.mark.parametrize("replies", [
    (call(("ping_host", {"target": "1.1.1.1"})), say("ปิงปกติครับ")),  # ขอวัดอย่างเดียว ไม่ต้องมีการ์ด
    (TWO_TOOLS, say("ต่อ Wi-Fi หรือสาย LAN อยู่ครับ?")),  # ถามกลับ = ยังไม่จบ
    (TWO_TOOLS, call(("show_report", NO_NUMBERS)), say("ดูการ์ดครับ")),  # ทำการ์ดเองแล้ว
])
def test_no_push_when_one_check_a_question_or_already_reported(ran, replies):
    s = session(*replies)
    s.ask("ช่วยดูหน่อย")
    assert len(s.client.requests) == len(replies)


def test_ignoring_the_push_keeps_the_first_answer(ran):
    s = session(TWO_TOOLS, say("DNS ของบ้านเสียครับ"), say("ไม่ทำการ์ดครับ"))
    assert s.ask("เข้าเว็บไม่ได้") == "DNS ของบ้านเสียครับ"
    assert s.report is None


def test_push_counts_toward_the_tool_limit(ran):
    s = session(TWO_TOOLS, say("DNS ของบ้านเสียครับ"),
                call(("show_report", NO_NUMBERS)), say("สรุปอยู่ในการ์ดครับ"))
    s.ask("เข้าเว็บไม่ได้")
    assert s.stats.tool_calls == 3


@pytest.mark.parametrize(("bad", "field"), [
    ({**REPORT, "confidence": "very high"}, "confidence"),
    ({k: v for k, v in REPORT.items() if k != "title"}, "title"),
    ({**REPORT, "findings": []}, "findings"),
    ({**REPORT, "recommendations": "ต่อสาย"}, "recommendations"),
])
def test_bad_report_goes_back_to_the_model(ran, bad, field):
    s = session(call(("show_report", bad)), say("ok"))
    shown = reported(s)
    s.ask("เน็ตช้า")
    assert shown == [] and s.report is None
    reply = tool_replies(s)[0]
    assert reply.startswith("ERROR: invalid report") and field in reply


def test_report_with_chinese_goes_back_to_the_model(ran):
    s = session(call(("show_report", {**REPORT, "likely_cause": "丢包 สูง"})), say("ok"))
    shown = reported(s)
    s.ask("เน็ตช้า")
    assert shown == []
    assert "丢包" in tool_replies(s)[0]


def test_tool_names_in_the_report_go_back_to_the_model(ran):
    """เจอจริงกับ qwen3:8b: "ควรทำ: ตรวจ NAT ด้วย stun_nat_check" — ผู้ใช้ทำตามไม่ได้"""
    bad = {**REPORT, "recommendations": ["ตรวจ NAT ด้วย stun_nat_check"]}
    s = session(call(("show_report", bad)), say("ok"))
    shown = reported(s)
    s.ask("เน็ตช้า")
    assert shown == []
    assert "stun_nat_check" in tool_replies(s)[0]


def test_numbers_in_the_report_are_checked(monkeypatch):
    avg_ping(monkeypatch)
    made_up = {**REPORT, "findings": ["avg 47.6 ms", "jitter 343.7 ms"]}
    s = session(call(("ping_host", {"target": "1.1.1.1"})), call(("show_report", made_up)),
                say("ดูการ์ดด้านบน"), say("ได้เลย"))
    s.ask("เน็ตช้า")
    assert s.unverified == ["343.7"]  # คำตอบสั้นไม่มีตัวเลข แต่รายงานมี
    s.ask("ขอบคุณ")
    assert s.unverified == []  # รายงานเก่าไม่ถูกตรวจซ้ำทุกข้อความ


# ---------- transcript: สิ่งที่ผู้ใช้เห็นจริง (ให้ /save) ----------
def kinds(s):
    return [e["kind"] for e in s.transcript]


def test_transcript_records_what_the_user_saw(monkeypatch):
    avg_ping(monkeypatch)
    s = session(call(("report_plan", PLAN)), call(("ping_host", {"target": "1.1.1.1"})),
                call(("show_report", REPORT)), say("ดูการ์ดด้านบน"))
    s.ask("เน็ตช้า")
    assert kinds(s) == ["user", "plan", "tool", "report", "nta"]
    tool = s.transcript[2]
    assert (tool["name"], tool["args"], tool["status"], tool["summary"]) == (
        "ping_host", {"target": "1.1.1.1"}, "pass", "avg 47.6 ms")
    assert tool["data"] == {"avg_ms": 47.6}  # เก็บไว้หาข้อมูลส่วนตัว (เช่น SSID) ตอนบัง
    assert s.transcript[-1]["text"] == "ดูการ์ดด้านบน"


def test_declined_tool_is_recorded_as_skipped(ran):
    s = session(call(("enable_tools", {"groups": ["performance"]})),
                call(("bandwidth_test", {})), say("ไม่ได้วัด"), answers=["n"])
    s.ask("วัดความเร็ว")
    assert kinds(s) == ["user", "tool", "nta"]  # enable_tools ไม่ใช่สิ่งที่ผู้ใช้สนใจ
    assert s.transcript[1]["status"] == "skipped"


def test_on_tool_done_reports_each_finished_tool(ran):
    done = []
    s = session(call(("enable_tools", {"groups": ["performance"]})),
                call(("ping_host", {"target": "1.1.1.1"}), ("bandwidth_test", {})), say("ok"),
                answers=["n"])
    s.on_tool_done = done.append
    s.ask("วัด")
    assert [(e["name"], e["status"]) for e in done] == [("ping_host", "pass"),
                                                         ("bandwidth_test", "skipped")]


def test_internal_nudges_are_not_in_the_transcript(ran):
    s = session(say("มี 丢包"), say("มี packet loss"))
    s.ask("เน็ตกระตุก")
    assert [e.get("text") for e in s.transcript] == ["เน็ตกระตุก", "มี packet loss"]


# ---------- บีบ context (guardrail 5) ----------
@pytest.fixture
def big_ping(monkeypatch):
    """ping ที่ data ก้อนใหญ่ (~6,000 ตัวอักษร) — 2 ครั้งก็เกิน 70% ของ context 4096"""
    monkeypatch.setitem(TOOL_REGISTRY, "ping_host", lambda **kw: ToolResult(
        tool="ping_host", target=kw["target"], status="pass", summary="avg 47.6 ms",
        data={"avg_ms": 47.6, "rtts": [10000 + i for i in range(1000)]}, duration_ms=1))


def small_session(*replies):
    return ChatSession(Settings(context_length=4096), client=FakeLLM(*replies))


def test_old_tool_results_shrink_to_one_line_when_context_is_nearly_full(big_ping):
    ping = ("ping_host", {"target": "1.1.1.1"})
    s = small_session(call(ping), say("avg 47.6 ms"), call(ping), say("ยัง 47.6 ms"))
    s.ask("ping")
    s.ask("ping อีกที")
    after_second_ping = s.client.requests[3]["messages"]
    old, new = [m["content"] for m in after_second_ping if m["role"] == "tool"]
    assert old.startswith("[older result, details removed]")
    assert "ping_host" in old and "pass" in old and "avg 47.6 ms" in old
    assert "10999" not in old  # data ก้อนใหญ่หายไป
    assert "10999" in new  # ผลของข้อความปัจจุบันยังอยู่ครบ


def test_tool_menu_is_estimated_with_its_own_ratio():
    # วัดกับ Ollama จริง: เมนู tool (JSON อังกฤษ) ~4.5 ตัวอักษร/token · ข้อความไทย/ตัวเลข ~2.4–3.4
    from nta.agent.session import CHARS_PER_TOKEN, TOOL_CHARS_PER_TOKEN

    msgs, tools = [{"role": "user", "content": "สวัสดี"}], [{"name": "x" * 90}]
    assert estimate_tokens(msgs, tools) == (len(json.dumps(msgs, ensure_ascii=False)) // CHARS_PER_TOKEN
                                            + len(json.dumps(tools)) // TOOL_CHARS_PER_TOKEN)
    assert CHARS_PER_TOKEN < TOOL_CHARS_PER_TOKEN < 4.5  # ยังประมาณเกินจริงไว้เผื่อ


def test_prompt_and_core_menu_leave_room_for_the_chat():
    """ก่อนแก้: prompt + เมนู core = 95% ของงบตั้งแต่ข้อความแรก → แชท 2 ข้อความก็ถูกบีบแล้ว"""
    from nta.agent.session import COMPACT_AT, SYSTEM_PROMPT

    used = estimate_tokens([{"role": "system", "content": SYSTEM_PROMPT}], schemas_for({"core"}))
    # ก่อนเพิ่ม diagnose ใช้ ~91% · ตอนนี้ ~80% · เพดานกัน prompt/เมนูโตจนไม่เหลือที่ให้ผล tool
    assert used < Settings().context_length * COMPACT_AT * 0.85


def test_short_chats_are_not_compacted(ran):
    ping = ("ping_host", {"target": "1.1.1.1"})
    s = session(call(ping), say("ok"), call(ping), say("ok"))
    s.ask("ping")
    s.ask("ping อีกที")
    assert all(not r.startswith("[older") for r in tool_replies(s))


def test_compacted_results_still_count_as_evidence(big_ping):
    ping = ("ping_host", {"target": "1.1.1.1"})
    s = small_session(call(ping), say("ok"), call(ping), say("ok"), say("รอบแรก rtt 10500 ms"))
    s.ask("ping")
    s.ask("ping อีกที")  # รอบนี้ผลแรกถูกย่อ
    s.ask("รอบแรกได้เท่าไร")
    assert s.unverified == []  # fact_check ยังเห็นตัวเลขจากผลเต็ม


def test_errors_are_kept_short_when_compacted(big_ping):
    ping = ("ping_host", {"target": "1.1.1.1"})
    s = small_session(call(("format_disk", {}), ping), say("ok"), call(ping), say("ok"))
    s.ask("ping")
    s.ask("ping อีกที")
    assert "unknown tool" in tool_replies(s)[0]  # ข้อความ error สั้นอยู่แล้ว ไม่ต้องย่อ


def test_system_prompt_has_the_lessons_from_real_runs():
    from nta.agent.session import SYSTEM_PROMPT

    assert "Never ask the user something a tool already answered" in SYSTEM_PROMPT
    assert "do not calculate" in SYSTEM_PROMPT
    assert "แพ็กเก็ต" in SYSTEM_PROMPT
    assert "never Chinese" in SYSTEM_PROMPT
    assert "call tools yourself" in SYSTEM_PROMPT
    assert "do not ask for permission" in SYSTEM_PROMPT
    # eval "ping 1.1.1.1 หน่อย": เรียก tool เกินทุกรอบ + ลืมผล ping 1/4
    assert "run only the tool that answers it" in SYSTEM_PROMPT
    assert "Answer what the user asked first" in SYSTEM_PROMPT
    assert "Never invent a server name" in SYSTEM_PROMPT
    # ลองจริง: กฎ "assume ... do not ask" ทำให้ hotspot ถูกตั้งชื่อเป็น home_wifi
    assert "Ask which network the user is on now" in SYSTEM_PROMPT
    assert "do not ask)" not in SYSTEM_PROMPT
    # Phase 5: คำถามความรู้ → ค้น kb ก่อน แล้วตอบตามนั้น (RAG ลดการมั่ว)
    assert "call lookup_concept first" in SYSTEM_PROMPT


SUITE_DORM = ("run_test_suite", {"label": "หอ", "target": "example-game.test"})
SUITE_HOTSPOT = ("run_test_suite", {"label": "hotspot", "target": "example-game.test"})
HISTORY = ("enable_tools", {"groups": ["history"]})


def test_second_network_waits_for_the_user_to_switch(ran):
    """โมเดลจริง: ตอบ "พร้อม" แล้ววัดหอ+hotspot ติดกันใน turn เดียว = วัดเครือข่ายเดิม 2 ป้าย"""
    s = session(call(HISTORY), call(SUITE_DORM), call(SUITE_HOTSPOT), say("สลับไป hotspot ก่อนนะครับ"))
    s.ask("เทียบหอกับ hotspot")
    assert [name for name, _ in ran] == ["run_test_suite"]
    assert ran[0][1]["label"] == "หอ"
    assert "switch" in tool_replies(s)[-1]
    assert s.transcript[-2]["status"] == "skipped"  # ผู้ใช้เห็นว่าข้ามไป ไม่ใช่เงียบ


def test_next_message_can_measure_the_other_network(ran):
    s = session(call(HISTORY), call(SUITE_DORM), say("สลับแล้วพิมพ์ พร้อม"),
                call(SUITE_HOTSPOT), say("เสร็จ"))
    s.ask("เทียบหอกับ hotspot")
    s.ask("พร้อม")
    assert [kw["label"] for _, kw in ran] == ["หอ", "hotspot"]


FAKE_SERVER = ("run_test_suite", {"label": "หอ", "target": "game-server.example.com"})


def test_invented_placeholder_target_is_not_run(ran):
    """ลองจริง: ผู้ใช้ไม่ได้บอกเซิร์ฟเวอร์ → โมเดลแต่ง game-server.example.com แล้วโทษ DNS ของเครื่อง"""
    s = session(call(FAKE_SERVER), say("เล่นเกมอะไรครับ"))
    s.ask("เน็ตหอกับ hotspot อันไหนเล่นเกมดีกว่า")
    assert ran == []
    assert "invented" in tool_replies(s)[0]
    assert s.transcript[-2]["status"] == "skipped"


@pytest.mark.parametrize("target", ["x.example", "game.invalid", "EXAMPLE.NET.", "a.example.org"])
def test_other_placeholder_domains(ran, target):
    s = session(call(("ping_host", {"target": target})), say("ok"))
    s.ask("ping เกมหน่อย")
    assert ran == []


@pytest.mark.parametrize("target", ["example.com", "github.com", "myexample.com", "1.1.1.1"])
def test_real_or_user_typed_targets_still_run(ran, target):
    s = session(call(("ping_host", {"target": target})), say("ok"))
    s.ask("ping example.com หน่อย")  # ผู้ใช้พิมพ์ example.com เอง = ตั้งใจวัดเว็บนั้นจริง
    assert [kw["target"] for _, kw in ran] == [target]


# ---------- Matcha ลองจริงรอบ 2: label เดาผิด · เทียบกับของเก่า · speed test ที่ไม่ได้ขอ ----------
def test_speed_test_is_dropped_when_the_user_did_not_ask_for_speed(ran):
    """โมเดลใส่ include_bandwidth=True เอง → ~300 MB บน hotspot · ไม่ถามยืนยัน (answers ว่าง)"""
    s = session(call(("run_test_suite", {"label": "หอ", "include_bandwidth": True})), say("ok"),
                answers=())
    s.ask("เน็ตหอกับ hotspot อันไหนเล่นเกมดีกว่า")
    assert ran == [("run_test_suite", {"label": "หอ"})]
    assert "speed" in tool_replies(s)[0]


@pytest.mark.parametrize("text", ["วัดความเร็วเน็ตหอด้วย", "ขอ speed test", "download ได้กี่ Mbps"])
def test_speed_test_still_asks_when_the_user_wants_speed(ran, text):
    s = session(call(("run_test_suite", {"label": "หอ", "include_bandwidth": True})), say("ok"),
                answers=("y",))
    s.ask(text)
    assert ran == [("run_test_suite", {"label": "หอ", "include_bandwidth": True})]


def test_comparing_with_an_older_label_is_questioned_once(ran):
    """วัด home_wifi + dorm_wifi ในแชทนี้ แต่โมเดลเทียบกับ 'hotspot' อันเก่าจากแชทก่อน"""
    old = ("compare_snapshots", {"label_a": "hotspot", "label_b": "dorm_wifi"})
    s = session(call(("run_test_suite", {"label": "home_wifi"})), say("สลับเน็ตแล้วบอกนะ"),
                call(("run_test_suite", {"label": "dorm_wifi"})), call(old), call(old), say("เทียบแล้ว"),
                say("ไม่ทำการ์ด"))  # ไม่สนการสะกิดให้ทำการ์ด
    s.ask("เทียบหอกับ hotspot")
    s.ask("ที่วัดเมื่อกี้คือ hotspot ตอนนี้ต่อหอแล้ว")
    assert [name for name, _ in ran] == ["run_test_suite", "run_test_suite", "compare_snapshots"]
    note = tool_replies(s)[2]
    assert "not measured in this chat" in note and "home_wifi" in note and "dorm_wifi" in note


def test_comparing_labels_measured_in_this_chat_runs_at_once(ran):
    s = session(call(("run_test_suite", {"label": "หอ"})), say("สลับ"),
                call(("run_test_suite", {"label": "hotspot"})),
                call(("compare_snapshots", {"label_a": "หอ", "label_b": "hotspot"})), say("เทียบแล้ว"),
                say("ไม่ทำการ์ด"))  # ไม่สนการสะกิดให้ทำการ์ด
    s.ask("เทียบหอกับ hotspot")
    s.ask("พร้อม")
    assert [name for name, _ in ran] == ["run_test_suite", "run_test_suite", "compare_snapshots"]


def test_compare_saved_results_without_enabling_a_group(ran):
    s = session(call(("compare_snapshots", {"label_a": "หอ", "label_b": "hotspot"})), say("hotspot ดีกว่า"))
    s.ask("วัดไว้แล้วชื่อ หอ กับ hotspot เทียบให้หน่อย")
    assert [name for name, _ in ran] == ["compare_snapshots"]
    assert "compare_snapshots" in tool_names(s.client.requests[0])


def test_system_prompt_names_every_tool_group():
    """โมเดลจริง: prompt บอกแค่ 3 กลุ่ม → เทียบหอ/hotspot ไม่เคยเปิด history (ถามกลับวนแทน)"""
    from nta.agent.session import SYSTEM_PROMPT

    unlock = next(line for line in SYSTEM_PROMPT.splitlines() if "enable_tools" in line)
    for group in GROUPS:
        if group != "core":
            assert group in unlock, group
    assert "history group" in SYSTEM_PROMPT


def test_real_client_points_at_ollama():
    s = ChatSession(Settings())
    assert str(s.client.base_url).startswith("http://localhost:11434/v1")
    assert s.client.api_key == "ollama"  # Ollama ไม่ใช้ key จริง แต่ SDK บังคับให้มีค่า


# ---------- Phase 5: คำถามความรู้ → ค้น kb ให้ก่อนถามโมเดล (RAG แบบบังคับ) ----------
# ลองจริง 3/3 รอบ: "ปิงคืออะไร" โมเดลไม่เรียก lookup_concept แล้วแต่งเกณฑ์ 50/100 ms เอง
# ลองจริง: "ทำไมเล่นเกมแล้วศัตรูวาร์ป" ไม่ค้น kb → แต่ง 100 ms · Matcha เลือกให้ "ทำไม" ค้นด้วย
# (คำถามแบบขอให้ตรวจ เช่น "ทำไมเน็ตช้า" ก็ได้หน้า kb ไปด้วย — หน้า kb บอกวิธีวัดใน NTA อยู่แล้ว)
@pytest.mark.parametrize("text", ["ปิงคืออะไร", "jitter กับ latency ต่างกันยังไง",
                                  "NAT หมายถึงอะไร", "What is jitter?",
                                  "ทำไมเล่นเกมแล้วศัตรูวาร์ป", "ทำไมเน็ตช้า", "Why is my ping high?"])
def test_concept_question_is_looked_up_before_the_model(ran, text):
    s = session(say("ตอบ"))
    s.ask(text)
    assert ran == [("lookup_concept", {"question": text})]
    first = s.client.requests[0]["messages"]  # โมเดลเห็นหน้า kb ตั้งแต่รอบแรก
    assert first[-2]["tool_calls"][0]["function"]["name"] == "lookup_concept"
    assert first[-1]["role"] == "tool" and "lookup_concept ok" in first[-1]["content"]
    assert first[-1]["tool_call_id"] == first[-2]["tool_calls"][0]["id"]
    assert [e["kind"] for e in s.transcript] == ["user", "tool", "nta"]


@pytest.mark.parametrize("text", ["ping 1.1.1.1 หน่อย", "เน็ตช้ามาก ช่วยดูหน่อย",
                                  "เน็ตหอกับ hotspot อันไหนดีกว่า",
                                  "ทำไม่ได้", "whyfi"])  # "ทำไม่ได้" ≠ ทำไม · why ต้องเป็นคำเต็ม
def test_other_messages_are_not_looked_up(ran, text):
    session(say("ok")).ask(text)
    assert ran == []


def test_no_kb_page_adds_nothing(monkeypatch):
    monkeypatch.setitem(TOOL_REGISTRY, "lookup_concept", lambda **kw: ToolResult(
        tool="lookup_concept", status="fail", summary="ไม่มีหน้า", data={"pages": []},
        duration_ms=1))
    s = session(say("ok"))
    s.ask("อธิบายผลให้หน่อย")  # มีคำว่าอธิบาย แต่ไม่ใช่เรื่องใน kb
    assert not any(m["role"] == "tool" for m in s.messages)
    assert [e["kind"] for e in s.transcript] == ["user", "nta"]


def test_auto_lookup_counts_toward_the_tool_limit(ran):
    batch = call(*[("ping_host", {"target": f"h{i}.test"}) for i in range(MAX_CALLS_PER_TURN)])
    s = session(batch, say("สรุป"))
    s.ask("ปิงคืออะไร วัดให้หน่อย")
    assert len(ran) == MAX_CALLS_PER_TURN  # lookup 1 + ping 14 (กฎความปลอดภัยข้อ 5)
    assert ran[0][0] == "lookup_concept"
    assert "limit" in tool_replies(s)[-1]

# ---------- Phase 5: สถิติท้าย turn (nta chat --debug) ----------
def fake_clock(*times):
    """นาฬิกาปลอม: แต่ละรอบที่ถามโมเดลอ่านเวลา 2 ครั้ง (ก่อน/หลัง)"""
    return iter(times).__next__


def with_usage(reply, completion_tokens):
    reply.usage = SimpleNamespace(prompt_tokens=0, completion_tokens=completion_tokens)
    return reply


def test_stats_of_a_plain_answer():
    s = session(say("สวัสดี"))
    s.clock = fake_clock(10.0, 12.5)
    s.ask("หวัดดี")
    assert s.stats.tool_calls == 0
    assert s.stats.llm_calls == 1
    assert s.stats.model_s == pytest.approx(2.5)
    assert s.stats.context_tokens == estimate_tokens(s.client.requests[0]["messages"],
                                                     s.client.requests[0]["tools"])


def test_stats_add_up_tool_calls_and_model_rounds(ran):
    s = session(call(("ping_host", {"target": "1.1.1.1"}), ("dns_lookup", {"target": "a.test"})),
                say("ต่อ Wi-Fi อยู่ไหมครับ?"))  # ถามกลับ = ไม่มีรอบสะกิดการ์ด
    s.clock = fake_clock(0.0, 3.0, 3.5, 5.0)  # รอบแรก 3 วิ · รอบสอง 1.5 วิ
    s.ask("เน็ตช้า")
    assert s.stats.tool_calls == 2
    assert s.stats.llm_calls == 2
    assert s.stats.model_s == pytest.approx(4.5)
    # context ใหญ่สุดของ turn = รอบหลัง (มีผล tool เพิ่มแล้ว)
    last = s.client.requests[-1]
    assert s.stats.context_tokens == estimate_tokens(last["messages"], last["tools"])


def test_output_tokens_come_from_api_usage(ran):
    s = session(with_usage(call(("ping_host", {"target": "1.1.1.1"})), 12),
                with_usage(say("สรุป"), 30))
    s.ask("ping 1.1.1.1")
    assert s.stats.output_tokens == 42


def test_output_tokens_unknown_when_api_does_not_say():
    s = session(say("ok"))
    s.ask("หวัดดี")
    assert s.stats.output_tokens is None  # ไม่เดา — UI แสดงว่าไม่รู้


def test_stats_start_fresh_each_turn(ran):
    s = session(call(("ping_host", {"target": "1.1.1.1"})), say("ok"), say("ok อีกที"))
    s.ask("ping 1.1.1.1")
    s.ask("ขอบคุณ")
    assert s.stats.tool_calls == 0
    assert s.stats.llm_calls == 1


def test_auto_lookup_and_rewrites_are_counted(ran):
    # lookup ที่โค้ดเรียกให้ = 1 tool · คำตอบมีเลขแต่ง → ขอเขียนใหม่ = ถามโมเดลอีกรอบ
    s = session(say("ปิงดีคือต่ำกว่า 37 ms"), say("ปิงยิ่งต่ำยิ่งดี"))
    s.ask("ปิงคืออะไร")
    assert s.stats.tool_calls == 1
    assert s.stats.llm_calls == 2
    # รอบเขียนใหม่ไม่ส่งเมนู tools จึงเล็กกว่า → ยังต้องรายงานรอบที่ใหญ่สุด
    first = s.client.requests[0]
    assert s.stats.context_tokens == estimate_tokens(first["messages"], first["tools"])