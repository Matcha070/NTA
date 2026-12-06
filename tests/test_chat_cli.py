"""เทสคำสั่ง nta chat — หน้าร้านของ agent (ใช้ LLM ปลอมจาก test_session)"""

import pytest
from test_session import FakeLLM, call, say
from typer.testing import CliRunner

from nta import cli
from nta.agent.llm_client import Health
from nta.agent.session import ChatSession
from nta.cli import app
from nta.models import ToolResult
from nta.tools import TOOL_REGISTRY

runner = CliRunner()


@pytest.fixture
def chat(monkeypatch):
    """Ollama พร้อมเสมอ + ทุก session ใช้ LLM ปลอมที่ตอบตาม replies"""
    state = {"replies": [], "sessions": [], "checked": [], "context": [], "ps": []}

    def fake_check(settings, transport=None):
        state["checked"].append(settings.model)
        ok = settings.model != "missing:1b"
        return Health(ok, f"Ollama พร้อม — โมเดล {settings.model}" if ok else "ไม่มีโมเดลนี้")

    def fake_make(settings):
        s = ChatSession(settings, client=FakeLLM(*state["replies"]),
                        ask_confirm=lambda prompt: cli.console.input(prompt, markup=False))
        state["sessions"].append(s)
        return s

    def fake_context(settings, transport=None):  # /api/ps ปลอม — ไม่ยิง Ollama จริงในเทส
        state["ps"].append(settings.model)
        return state["context"].pop(0) if state["context"] else None

    monkeypatch.setattr(cli, "check_llm", fake_check)
    monkeypatch.setattr(cli, "make_session", fake_make)
    monkeypatch.setattr(cli, "loaded_context", fake_context)
    return state


@pytest.fixture
def ran(monkeypatch):
    calls = []

    def fake(name):
        def run(**kwargs):
            calls.append(name)
            return ToolResult(tool=name, status="pass", summary="ok", duration_ms=1)
        return run

    for name in TOOL_REGISTRY:
        monkeypatch.setitem(TOOL_REGISTRY, name, fake(name))
    return calls


def test_stops_when_ollama_is_not_ready(monkeypatch):
    monkeypatch.setattr(cli, "check_llm", lambda s, transport=None: Health(False, "เปิด ollama serve"))
    out = runner.invoke(app, ["chat"], input="สวัสดี\n")
    assert out.exit_code == 1
    assert "ollama serve" in out.output
    assert "nta check" in out.output


def test_bad_settings_exit_2(monkeypatch):
    monkeypatch.setenv("NTA_BASE_URL", "not-a-url")
    out = runner.invoke(app, ["chat"])
    assert out.exit_code == 2
    assert "NTA_BASE_URL" in out.output


def test_chat_shows_tool_calls_live_and_answer(chat, ran):
    chat["replies"] = [call(("ping_host", {"target": "1.1.1.1"})), say("**ต่อเน็ตได้** ครับ")]
    out = runner.invoke(app, ["chat"], input="ping หน่อย\n/exit\n")
    assert out.exit_code == 0
    assert "Ollama พร้อม" in out.output
    assert "⚙️ ping_host" in out.output and "1.1.1.1" in out.output
    assert "ต่อเน็ตได้" in out.output and "**" not in out.output  # แสดงเป็น Markdown
    assert ran == ["ping_host"]


def test_end_of_input_exits_cleanly(chat):
    out = runner.invoke(app, ["chat"], input="")
    assert out.exit_code == 0


def test_model_option(chat):
    runner.invoke(app, ["chat", "--model", "llama3.1"], input="/exit\n")
    assert chat["checked"] == ["llama3.1"]
    assert chat["sessions"][0].settings.model == "llama3.1"


def test_reset_starts_a_fresh_session(chat):
    out = runner.invoke(app, ["chat"], input="/reset\n/exit\n")
    assert len(chat["sessions"]) == 2
    assert "เริ่มใหม่" in out.output


def test_switch_model_checks_it_first(chat):
    out = runner.invoke(app, ["chat"], input="/model missing:1b\n/model llama3.1\n/exit\n")
    assert "ไม่มีโมเดลนี้" in out.output
    assert chat["checked"] == ["qwen3:8b", "missing:1b", "llama3.1"]
    assert chat["sessions"][0].settings.model == "llama3.1"  # ความจำเดิมยังอยู่ แค่เปลี่ยนโมเดล


def test_unknown_command_points_to_help(chat):
    out = runner.invoke(app, ["chat"], input="/fly\n/help\n/exit\n")
    assert "/help" in out.output
    assert "/reset" in out.output and "/model" in out.output


def test_heavy_tool_asks_in_the_chat(chat, ran):
    chat["replies"] = [call(("enable_tools", {"groups": ["performance"]})),
                       call(("bandwidth_test", {})), say("ไม่ได้วัดความเร็ว")]
    out = runner.invoke(app, ["chat"], input="วัดความเร็ว\nn\n/exit\n")
    assert "[y/N]" in out.output
    assert "bandwidth_test" not in ran


def test_plan_and_revision_are_shown(chat, ran):
    plan = {"understood_as": "เน็ตช้า", "steps": [
        {"action": "wifi_info", "purpose": "ดูสัญญาณ"},
        {"action": "ping_host", "purpose": "ดูว่า [ISP] ช้าไหม"},
    ]}
    chat["replies"] = [call(("report_plan", plan)), call(("report_plan", plan)), say("เสร็จ")]
    out = runner.invoke(app, ["chat"], input="เน็ตช้า\n/exit\n")
    assert "📋" in out.output and "🔄" in out.output
    assert "1. wifi_info" in out.output and "ดูสัญญาณ" in out.output
    assert "[ISP]" in out.output  # ไม่ถูก Rich กินเป็น markup
    assert "⚙️ report_plan" not in out.output  # แสดงเป็นแผน ไม่ใช่บรรทัด tool


def test_report_card_is_shown(chat, ran):
    report = {"title": "เน็ตช้าเพราะ [Wi-Fi]", "findings": ["สัญญาณ -80 dBm"],
              "likely_cause": "อยู่ไกล router", "confidence": "high",
              "recommendations": ["ขยับเข้าใกล้ router"], "beginner_explanation": "ยิ่งไกลยิ่งอ่อน"}
    chat["replies"] = [call(("show_report", report)), say("ดูการ์ดด้านบนครับ")]
    out = runner.invoke(app, ["chat"], input="เน็ตช้า\n/exit\n")
    for text in ("[Wi-Fi]", "สัญญาณ -80 dBm", "อยู่ไกล router", "ขยับเข้าใกล้ router",
                 "ยิ่งไกลยิ่งอ่อน", "สูง"):
        assert text in out.output
    assert "⚙️ show_report" not in out.output


def test_unverified_numbers_get_a_note(chat):
    chat["replies"] = [say("jitter ของคุณ 343.7 ms"), say("jitter ของคุณ 343.7 ms")]  # เขียนใหม่แล้วยังแต่ง
    out = runner.invoke(app, ["chat"], input="jitter เท่าไร\n/exit\n")
    assert "ℹ️" in out.output
    assert "343.7" in out.output.split("ℹ️")[1]  # อยู่ในหมายเหตุ


def test_leftover_chinese_gets_a_note(chat):
    chat["replies"] = [say("มี 丢包"), say("ยังมี 丢包")]
    out = runner.invoke(app, ["chat"], input="เน็ตกระตุก\n/exit\n")
    assert "ภาษาอื่น" in out.output
    assert "丢包" in out.output.split("ภาษาอื่น")[1]


def test_no_note_when_numbers_check_out(chat):
    chat["replies"] = [say("ปิง 150 ms ถือว่าสูงสำหรับเกม")]
    out = runner.invoke(app, ["chat"], input="ปิงเกม 150\n/exit\n")
    assert "ℹ️" not in out.output


@pytest.mark.parametrize(("command", "suffix"), [("/save", ".md"), ("/save share", "-share.md")])
def test_save_writes_markdown(chat, monkeypatch, tmp_path, command, suffix):
    monkeypatch.setattr(cli, "CHATS_DIR", tmp_path)
    chat["replies"] = [say("สวัสดีครับ")]
    out = runner.invoke(app, ["chat"], input=f"หวัดดี\n{command}\n/exit\n")
    (path,) = tmp_path.iterdir()
    assert path.name.endswith(suffix)
    assert path.name in out.output.replace("\n", "")  # บอกผู้ใช้ว่าไฟล์อยู่ไหน
    md = path.read_text(encoding="utf-8")
    assert "**คุณ:** หวัดดี" in md and "**NTA:** สวัสดีครับ" in md


def test_save_with_nothing_to_save(chat, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "CHATS_DIR", tmp_path)
    out = runner.invoke(app, ["chat"], input="/save\n/exit\n")
    assert "ยังไม่มี" in out.output
    assert list(tmp_path.iterdir()) == []


def test_help_mentions_save(chat):
    out = runner.invoke(app, ["chat"], input="/help\n/exit\n")
    assert "/save" in out.output


# ---------- /explain: โหมดอธิบายสำหรับมือใหม่ ----------
PING = call(("ping_host", {"target": "1.1.1.1"}))
# ข้อความเต็ม ไม่ใช่แค่ emoji — "🤔 กำลังคิด…" ขึ้นทุกครั้งอยู่แล้ว
EXPLAINED = ("🔍 กำลังทำอะไร", "🤔 ทำไม", "↳ ✅ ok", "📊 อ่านผลยังไง")


def test_explain_flag_shows_what_why_and_how_to_read(chat, ran):
    chat["replies"] = [PING, say("ปกติ")]
    out = runner.invoke(app, ["chat", "--explain"], input="ping\n/exit\n")
    for mark in EXPLAINED:
        assert mark in out.output, mark
    assert "ICMP" in out.output  # ข้อความจาก explain.py ของ ping_host


def test_explain_is_off_by_default(chat, ran):
    chat["replies"] = [PING, say("ปกติ")]
    out = runner.invoke(app, ["chat"], input="ping\n/exit\n")
    assert not any(mark in out.output for mark in EXPLAINED)


def test_explain_can_be_turned_on_and_off(chat, ran):
    chat["replies"] = [PING, say("1"), PING, say("2")]
    out = runner.invoke(app, ["chat"], input="/explain on\nping\n/explain off\nping\n/exit\n")
    first, second = out.output.split("NTA ›")[:2]
    assert "🔍" in first
    assert "🔍" not in second.split("/explain off")[-1]


def test_explain_skips_how_to_read_when_the_tool_failed(chat, monkeypatch):
    """เจอจริง: dns_lookup ได้ IP แทนชื่อ → 💥 แต่ยังขึ้น "ได้ IP ทั้งคู่ = ปกติ" ชวนงง"""
    monkeypatch.setitem(TOOL_REGISTRY, "dns_lookup", lambda **kw: ToolResult(
        tool="dns_lookup", status="error", summary="ต้องใช้ชื่อ", duration_ms=1))
    chat["replies"] = [call(("dns_lookup", {"target": "1.1.1.1"})), say("ต้องใช้ชื่อครับ")]
    out = runner.invoke(app, ["chat", "--explain"], input="dns\n/exit\n")
    assert "↳ 💥 ต้องใช้ชื่อ" in out.output
    assert "📊" not in out.output


def test_explain_survives_reset(chat):
    runner.invoke(app, ["chat", "--explain"], input="/reset\n/exit\n")
    assert chat["sessions"][1].explain is True


def test_explain_bad_argument_shows_usage(chat):
    out = runner.invoke(app, ["chat"], input="/explain maybe\n/exit\n")
    assert "/explain on" in out.output and "/explain off" in out.output


def test_ctrl_c_cancels_only_that_question(chat):
    chat["replies"] = [KeyboardInterrupt(), say("ตอบคำถามใหม่")]
    out = runner.invoke(app, ["chat"], input="คำถามแรก\nคำถามใหม่\n/exit\n")
    assert out.exit_code == 0
    assert "ยกเลิก" in out.output
    assert "ตอบคำถามใหม่" in out.output
    roles = [m["role"] for m in chat["sessions"][0].messages]
    assert roles == ["system", "user", "assistant"]  # คำถามที่ยกเลิกถูกตัดออกจากความจำ
    texts = [e.get("text") for e in chat["sessions"][0].transcript]
    assert texts == ["คำถามใหม่", "ตอบคำถามใหม่"]  # และจากบันทึกที่ /save ด้วย


# ---------- เตือนเมื่อ context จริงของ Ollama น้อยกว่าที่ NTA คิด ----------
WARN = "Ollama ให้ context จริงแค่"


def test_warns_at_start_when_ollama_context_is_smaller(chat):
    chat["context"] = [4096]  # โมเดลโหลดอยู่แล้ว
    chat["replies"] = [say("สวัสดีครับ")]
    out = runner.invoke(app, ["chat"], input="หวัดดี\n/exit\n")
    assert out.output.count(WARN) == 1  # เตือนครั้งเดียว
    assert "OLLAMA_CONTEXT_LENGTH=8192" in out.output
    assert chat["ps"] == ["qwen3:8b"]  # รู้แล้ว ไม่ตรวจซ้ำทุกข้อความ


def test_not_loaded_yet_checks_again_after_the_first_answer(chat):
    chat["context"] = [None, 4096]  # ข้อความแรกทำให้ Ollama โหลดโมเดล
    chat["replies"] = [say("ตอบ 1"), say("ตอบ 2")]
    out = runner.invoke(app, ["chat"], input="ถาม 1\nถาม 2\n/exit\n")
    assert out.output.count(WARN) == 1
    assert out.output.index("ตอบ 1") < out.output.index(WARN) < out.output.index("ตอบ 2")
    assert chat["ps"] == ["qwen3:8b", "qwen3:8b"]


def test_no_warning_when_context_is_enough(chat):
    chat["context"] = [8192]
    chat["replies"] = [say("สวัสดีครับ")]
    out = runner.invoke(app, ["chat"], input="หวัดดี\n/exit\n")
    assert WARN not in out.output


def test_switching_model_checks_context_again(chat):
    chat["context"] = [8192, 4096]
    out = runner.invoke(app, ["chat"], input="/model llama3.1:8b\n/exit\n")
    assert chat["ps"] == ["qwen3:8b", "llama3.1:8b"]
    assert out.output.count(WARN) == 1


# ---------- Phase 5: --debug สถิติท้ายแต่ละ turn ----------
def test_stats_line_shows_calls_time_and_tokens():
    from nta.agent.session import TurnStats

    stats = TurnStats(tool_calls=2, llm_calls=3, model_s=12.34, context_tokens=2863, output_tokens=210)
    assert cli.stats_line(stats, context_length=4096) == (
        "🐞 tool 2 ครั้ง · ถามโมเดล 3 รอบ รวม 12.3 วิ · context ~2,863/4,096 token (70%) "
        "· โมเดลเขียน 210 token"
    )


def test_stats_line_says_when_api_gives_no_token_count():
    from nta.agent.session import TurnStats

    line = cli.stats_line(TurnStats(llm_calls=1, context_tokens=100), context_length=8192)
    assert "โมเดลเขียน ? token" in line


def test_debug_flag_prints_stats_after_each_answer(chat, ran):
    chat["replies"] = [call(("ping_host", {"target": "1.1.1.1"})), say("ok"), say("ok2")]
    out = runner.invoke(app, ["chat", "--debug"], input="ping หน่อย\nขอบคุณ\n/exit\n")
    assert out.exit_code == 0
    lines = [line for line in out.output.splitlines() if "🐞" in line]
    assert len(lines) == 2
    assert "tool 1 ครั้ง · ถามโมเดล 2 รอบ" in lines[0]
    assert "tool 0 ครั้ง · ถามโมเดล 1 รอบ" in lines[1]


def test_no_stats_without_debug(chat, ran):
    chat["replies"] = [say("ok")]
    out = runner.invoke(app, ["chat"], input="หวัดดี\n/exit\n")
    assert "🐞" not in out.output