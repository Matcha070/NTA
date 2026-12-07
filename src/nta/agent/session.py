"""ChatSession — agent loop: ส่ง [ประวัติแชท + เมนู tools] ให้โมเดล → รัน tool ที่ขอ → วนจนโมเดลตอบเป็นข้อความ

แนวคิด:
- โมเดลจำอะไรเองไม่ได้ → self.messages คือความจำทั้งหมด ส่งไปทุกรอบ (งานข้ามข้อความได้มาฟรี)
- โมเดล "ขอ" ให้เรียก tool เท่านั้น — โค้ดนี้เป็นคนตรวจใบสั่งและรันจริง (เหมือนหมอสั่งแล็บ)
- โมเดลตอบเป็นข้อความ (ตอบ / ถามกลับ / ขอให้ผู้ใช้ทำอะไร) = จบ turn แล้วรอผู้ใช้
- guardrails สำหรับโมเดลเล็ก: ≤ 15 tool call ต่อข้อความ, call ซ้ำครั้งที่ 3 = ใช้ผลเดิม,
  JSON พัง/tool ไม่รู้จัก/กลุ่มยังไม่เปิด = ส่ง error ให้แก้, tool ⚠️ ต้องถามผู้ใช้ก่อน
- บีบ context: ก่อนส่งแต่ละรอบ ถ้าประมาณแล้วเกิน 70% ของ context → ผล tool ของข้อความก่อนๆ
  เหลือบรรทัดเดียว (tool: status — summary) ส่วนผลเต็มเก็บใน self.full_results ให้ fact_check
- report_plan = แบบฟอร์ม (structured output): pydantic ตรวจ → UI แสดง 📋 / 🔄; ผิด → ส่ง error ให้แก้
- show_report = การ์ดสรุป: pydantic + lang_check ก่อนแสดง, ตัวเลขในรายงานเข้า fact_check ด้วย
- lookup_concept = เปิดหนังสือก่อนตอบ: คำถามความรู้ค้น docs/kb ก่อน (ตัวเลขเกณฑ์จาก kb ผ่าน fact_check)
- self.stats = สถิติของ turn ล่าสุด (tool กี่ครั้ง, ถามโมเดลกี่รอบ, ใช้เวลา, token) ให้ --debug แสดง
"""

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

import openai
from pydantic import ValidationError

from nta.agent.fact_check import unverified_numbers
from nta.agent.lang_check import foreign_words
from nta.agent.tool_schemas import GROUPS, SCHEMAS, schemas_for
from nta.confirm import confirm, needs_confirm
from nta.models import InvestigationPlan, Report
from nta.settings import Settings
from nta.tools import TOOL_REGISTRY
from nta.tools.knowledge.lookup import QUESTION_MAX
from nta.validation import InvalidInput, validate_target

MAX_CALLS_PER_TURN = 15  # กฎความปลอดภัยข้อ 5
REPEAT_LIMIT = 3  # tool เดิม + argument เดิม ครั้งที่ 3 → ไม่รันซ้ำ
LLM_TIMEOUT_S = 120  # โมเดลบนเครื่องอาจคิดนาน
GROUP_OF = {name: group for group, names in GROUPS.items() for name in names}
THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
COMPACT_AT = 0.7  # ใช้ context เกิน 70% → ย่อผล tool เก่า (เผื่อที่ให้คำตอบของโมเดล)
# ประมาณ token จากจำนวนตัวอักษร — usage.prompt_tokens ของ Ollama เป็น 0 ได้เมื่อ prompt ถูก cache
# จึงใช้นับไม่ได้. วัดกับ qwen3:8b: ไทย ~3.4 ตัวอักษร/token, JSON ตัวเลขเยอะ ~2.4 (ตัวเลขแยกทีละหลัก)
# → ใช้ 2 ให้ประมาณเกินเสมอ: ย่อเร็วไปหน่อยไม่เป็นไร แต่ประมาณขาด = Ollama ตัดของทิ้งเงียบๆ
CHARS_PER_TOKEN = 2
# เมนู tool = JSON ภาษาอังกฤษ: วัดกับ qwen3:8b (prompt_eval_count) ได้ ~4.5 ตัวอักษร/token
# ใช้ 2 แบบข้อความ = เกินจริง 2.2 เท่า → prompt + เมนู core กินงบ 95% ตั้งแต่ข้อความแรก
# ใช้ 3 = ยังประมาณเกิน ~1.5 เท่าไว้เผื่อ
TOOL_CHARS_PER_TOKEN = 3
COMPACTED = "[older result, details removed]"
LIMIT_NOTE = (
    f"Tool limit reached ({MAX_CALLS_PER_TURN} calls). Do not call tools. "
    "Summarize for the user in Thai what you found so far and what to try next."
)

SYSTEM_PROMPT = """\
You are NTA, a friendly network assistant running locally on the user's computer. \
The user is a networking beginner.
Talk in Thai; keep technical terms in English and explain them simply.

What you can do in each reply:
- Answer questions directly. For concept questions (what is X, why does Y happen), call \
lookup_concept first and base the answer on it; add the user's own results if this chat has them.
- Ask the user a short question when you need information (which game/server, which network, \
when the problem happens). Asking ends your turn.
- Investigate with tools. Start with the core tools; call enable_tools to unlock more groups: \
connectivity, performance, nat, history (background monitor). For anything needing 3+ tool \
calls, call report_plan first; call it again if results change your plan. When the investigation reaches a conclusion, \
call show_report.
- Problems: NTA runs diagnose (tested rule engine) when the user describes a problem. Its \
first ❌ finding is the root cause: base your answer and show_report on it; never contradict \
it with a guess. If it finds nothing but the problem remains, measure what it skips: \
bufferbloat_test, bandwidth_test, the user's game server. Call diagnose for a new problem.
- Ask the user to do something you cannot (switch Wi-Fi, move closer to the router, plug in a \
cable), then end your turn and continue when they reply.

Methods (guidance, not fixed rules):
- Can't connect: work bottom-up — interface/IP → gateway → 1.1.1.1 → captive portal → DNS → \
TCP port → HTTP/TLS. Stop at the first broken layer: that is the root cause. If ping and DNS \
work but the site still fails, run tcp_port_check (port 443) and http_check before you conclude; \
dns_lookup already compares the system DNS with 1.1.1.1 — if their IPs differ and the system \
DNS IP does not connect, the cause is wrong DNS. Never conclude from ping and DNS alone.
- Slow / high ping / lag: measure segment by segment (segment_latency): A Wi-Fi/LAN, B ISP, \
C distance/server. Check wifi_info and network_usage early.
- Ping jumps only while someone downloads or uploads: run bufferbloat_test.
- Games: lag, warping or stutter is latency/jitter — measure segments with segment_latency \
first; NAT does not cause lag. Check UDP/NAT with stun_nat_check only when the game, \
matchmaking or voice chat cannot connect. Never state a NAT type or UDP result you did not measure.
- Comparing networks (e.g. dorm Wi-Fi vs phone hotspot): if the user says both are already \
measured, call compare_snapshots with those labels now. Otherwise: Ask which network the user \
is on now unless they already said (the Wi-Fi name cannot tell a dorm from a hotspot), and end \
your turn. Then run_test_suite with that label, ask the user to switch and end your turn; when \
they reply (e.g. "พร้อม"), run_test_suite with the other label and the same target, then \
compare_snapshots with the two labels measured in this chat. \
Remind the user to test from the same spot and close in time. Use list_snapshots to reuse saved \
results.
- Bad times of day: start_monitor (history group); later answer from get_monitor_results.

Rules:
- When the user asks for one specific check (e.g. "ping 1.1.1.1"), run only the tool that \
answers it. Investigate more only if that result shows a problem or the user asks for more.
- Answer what the user asked first, with the result that answers it (e.g. the ping numbers). \
Do not reply only about the last or failed tool.
- Read every tool result before you reply. Never ask the user something a tool already answered \
(after wifi_info you already know Wi-Fi vs cable, signal and band). If a core tool can answer a \
question, call it instead of asking the user.
- Never invent a server name or use example domains. If the user did not name a server, ask \
once, or measure without a target (run_test_suite and segment_latency work without one).
- Every number you state must come from a tool result. Copy numbers exactly with their units; \
do not calculate new numbers yourself (use compare_snapshots to compare). Never invent numbers.
- Thai wording: keep latency, jitter, packet loss, ping, DNS in English. A packet is แพ็กเก็ต, \
never แพ็กเกจ. Write only Thai and English — never Chinese or any other language.
- Tool names are for you, not the user: call tools yourself instead of telling the user to run \
them, and never mention tools you do not have.
- When the user asks you to check or measure something, do it now — do not ask for permission. \
NTA itself asks the user before heavy tests.
- Reuse earlier results in this conversation instead of re-running tools unless conditions changed.
- A failed ping does not prove a host is down (ICMP is often blocked); confirm with \
tcp_port_check or tcp_latency.
- Heavy or privacy-sensitive tools ask the user for confirmation; if declined, continue without them.
- Never suggest destructive commands, scanning networks the user does not own, or bypassing \
rules of networks the user does not manage (dorm, work). Suggest legitimate options and offer \
a report for the network admin.
"""

# โดเมนที่ RFC 2606 สงวนไว้เป็นตัวอย่าง — ไม่มีเซิร์ฟเวอร์จริง (โมเดลชอบแต่ง game-server.example.com)
PLACEHOLDER = re.compile(r"(^|\.)(example\.(com|net|org)|example|invalid)$")
INVENTED = (
    "Skipped: '{target}' looks invented (a reserved example domain the user never typed). "
    "Never invent a server name: ask the user which server or game, or measure without a target."
)
# speed test ~300 MB: รันเฉพาะเมื่อผู้ใช้พูดถึงความเร็วเอง (ลองจริง: โมเดลเปิดเองบน hotspot)
SPEED_WORDS = re.compile(
    r"ความเร็ว|speed|bandwidth|mbps|download|upload|ดาวน์โหลด|อัปโหลด|อัพโหลด", re.IGNORECASE
)
NO_SPEED = (
    "Note: include_bandwidth was dropped — a speed test uses ~300 MB and the user did not ask "
    "about speed. Result without it:\n"
)
OLD_LABEL = (
    "Skipped: {old} was not measured in this chat (measured here: {here}). It is an older saved "
    "result, maybe from another network or day. Compare the labels measured here; if the user "
    "said one was named wrong, explain which is which. Call again only if the user wants the "
    "older result."
)
# คำถามความรู้ → ค้น kb ให้ก่อนถามโมเดล (ลองจริง 3/3: "ปิงคืออะไร" โมเดลไม่ค้นแล้วแต่งเกณฑ์เอง)
# "ทำไม" รวมด้วย (ลองจริง: "ทำไมศัตรูวาร์ป" ไม่ค้นแล้วแต่งเกณฑ์) — "ทำไมเน็ตช้า" ที่ขอให้ตรวจก็ได้หน้า kb
# ไปด้วย ซึ่งบอกวิธีวัดใน NTA อยู่แล้ว · (?!่) กัน "ทำไม่ได้" (ไม้เอก) ที่มีตัวอักษร ทำไม อยู่ข้างใน
CONCEPT_WORDS = re.compile(
    r"คืออะไร|หมายถึง|หมายความว่า|ต่างกัน|ต่างจาก|อธิบาย|ทำไม(?!่)"
    r"|\bwhat\s+is\b|\bwhat's\b|\bexplain\b|\bwhy\b",
    re.IGNORECASE,
)
AUTO_LOOKUP_ID = "auto_lookup"
# อาการในข้อความผู้ใช้ → เปิดกลุ่ม tool ให้ก่อนถามโมเดล (eval Phase 6: ผิด 4/5 ข้อเพราะ tool ที่ตรง
# อาการอยู่หลัง enable_tools แล้ว qwen3:8b ไม่เคยเปิด) · เปิดเฉพาะกลุ่มที่ตรง ไม่เปิดหมด = เมนูสั้น
SYMPTOM_GROUPS = {
    "connectivity": re.compile(
        r"เข้า\S*ไม่ได้|ต่อไม่ได้|ต่อไม่ติด|เชื่อมต่อไม่ได้|ใช้ไม่ได้|เว็บ|website|https?\b|port|พอร์ต",
        re.IGNORECASE),
    "performance": re.compile(
        r"ช้า|กระตุก|วาร์ป|แลค|แล็ก|\blag|ปิง(สูง|พุ่ง|เยอะ|ขึ้น)|jitter|ความเร็ว|speed|โหลด"
        r"|bufferbloat", re.IGNORECASE),
    # NAT มีผลแค่ "ต่อติดไหม" ไม่ทำให้กระตุก → "เกม" อย่างเดียวไม่เปิด (eval รอบ 2: lan_jitter
    # "เล่นเกมแล้ววาร์ป" เปิด nat → AI ตรวจ NAT แทนแยกช่วง แล้วสรุปว่าเน็ตปกติ)
    "nat": re.compile(
        r"voice|udp|\bnat\b|discord|matchmaking|หาห้อง"
        r"|(เกม|game).*(ต่อไม่ติด|ต่อไม่ได้|เข้าไม่ได้|เชื่อมต่อไม่ได้)|(เข้า|ต่อ)(เกม|game)\S*ไม่ได้",
        re.IGNORECASE),
}
SWITCH_FIRST = (
    "Skipped: '{done}' was already measured in this message, so the user is still on that "
    "network. Ask the user to switch to '{label}' and end your turn; measure it after they reply."
)
EMPTY_NOTE = (
    "Your last reply was empty. Do not call tools. Reply to the user now in Thai: "
    "what you found so far, or a short question if you need more information."
)
FOREIGN_NOTE = (
    "Your reply contains non-Thai/English words: {words}. Do not call tools. "
    "Rewrite the whole reply in Thai, keeping technical terms in English."
)
NUMBERS_NOTE = (
    "Your reply has numbers that are not in any tool result, knowledge base page or user "
    "message: {numbers}. Do not call tools. Rewrite the whole reply in Thai using only numbers "
    "from those sources; remove the others."
)
# eval รอบ 1–3: AI เลือก tool เอง 7–9/12 (แกว่ง) vs rule engine 12/12 → ข้อความบอกอาการ = รัน
# diagnose ให้ก่อนถามโมเดล 1 ครั้งต่อแชท · ช้า/กระตุก/เกม-voice ต่อไม่ติด → slow (perf มี NAT ด้วย)
# · เข้าไม่ได้ → connect · ขอวัดอย่างเดียว ("ping 1.1.1.1", "เช็ค port 443") = ไม่ใช่อาการ ไม่รัน
CANT_CONNECT = re.compile(r"ไม่ได้|ต่อไม่ติด|เข้าไม่ถึง|ล่ม", re.IGNORECASE)
HOST_IN_TEXT = re.compile(r"(?<![\w.-])(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[a-z0-9-]+\.)+[a-z]{2,})(?![\w-])",
                          re.IGNORECASE)
AUTO_DIAGNOSE_ID = "auto_diagnose"
# eval Phase 6: qwen3:8b ไม่เคยเรียก show_report เอง (0/13) แม้ผู้ใช้ขอให้สรุป → วัดไปแล้ว ≥ 2 tool
# (ต่างชนิด) แต่ตอบเป็นข้อความเฉยๆ = สะกิด 1 ครั้งโดยให้เมนูมีแค่ show_report · วัดอย่างเดียว = ไม่บังคับ
REPORT_AFTER = 2
NOT_MEASURED = {"lookup_concept", "list_snapshots", "enable_tools", "report_plan", "show_report"}
REPORT_NOTE = (
    "You have measured enough to conclude. Call show_report now, in Thai, using only what the "
    "tool results show and only numbers from them. If the results do not point to one cause, "
    "say so in likely_cause and use confidence low."
)
ONLY_REPORT = "Skipped: only show_report is allowed now."
NO_ANSWER = (
    "AI ไม่ได้ให้คำตอบ (ตอบว่าง 2 ครั้ง) — ลองถามใหม่ด้วยคำอื่น "
    "หรือใช้ `nta check --summary` / `nta perf --summary` (ไม่ใช้ AI)"
)

LLM_DOWN = (
    "คุยกับ AI ไม่ได้ตอนนี้ ({error}) — ตรวจว่าเปิด Ollama อยู่ (`ollama serve`) "
    "· ระหว่างนี้ใช้ `nta check --summary` หรือ `nta perf --summary` ได้ (ไม่ใช้ AI)"
)


def strip_think(text: str | None) -> str:
    """ตัด <think>…</think> (ความคิดภายในของ qwen3) ออกก่อนแสดงผู้ใช้"""
    return THINK.sub("", text or "").strip()


def estimate_tokens(messages, tools) -> int:
    """ประมาณจำนวน token ของสิ่งที่จะส่งให้โมเดล — เมนู tool ใช้อัตราของตัวเอง (JSON อังกฤษ อัดแน่นกว่า)"""
    return (len(json.dumps(messages, ensure_ascii=False)) // CHARS_PER_TOKEN
            + len(json.dumps(tools, ensure_ascii=False)) // TOOL_CHARS_PER_TOKEN)


def compact_line(content: str) -> str:
    """ผล tool เต็ม → บรรทัดเดียว; ข้อความที่ไม่ใช่ ToolResult (error/ข้อความระบบ) สั้นอยู่แล้ว เก็บไว้"""
    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        return content
    if not isinstance(result, dict) or "tool" not in result:
        return content
    return f"{COMPACTED} {result['tool']}: {result.get('status')} — {result.get('summary', '')}"


def _problems(e: ValidationError) -> str:
    """error ของ pydantic → บรรทัดสั้นๆ บอกช่องที่ผิด ให้โมเดลแก้ได้ตรงจุด"""
    return "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())


@dataclass
class TurnStats:
    """สถิติของ 1 turn (ข้อความผู้ใช้ 1 ข้อความ) — ไว้ดูว่าช้า/เปลืองเพราะอะไร"""

    tool_calls: int = 0  # รวม lookup ที่โค้ดเรียกให้ (นับในเพดาน 15 เหมือนกัน)
    llm_calls: int = 0  # รวมรอบสะกิด/ขอเขียนใหม่
    model_s: float = 0.0  # เวลารอโมเดลรวม (ไม่รวมเวลารัน tool)
    context_tokens: int = 0  # ประมาณ · รอบที่ใหญ่สุดของ turn — เทียบกับ context_length
    output_tokens: int | None = None  # จาก usage ของ API · None = API ไม่บอก (ไม่เดา)


def _assistant_entry(msg) -> dict:
    """แปลงข้อความของโมเดลเป็น dict สำหรับเก็บในประวัติ (เขียนเองชัดๆ ไม่พึ่งรูปแบบภายในของ SDK)"""
    entry: dict = {"role": "assistant", "content": msg.content or ""}
    if msg.tool_calls:
        entry["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.function.name, "arguments": c.function.arguments},
            }
            for c in msg.tool_calls
        ]
    return entry


def diagnose_kind(text: str) -> str | None:
    """ชนิดของ diagnose จากคำบอกอาการ — None = ไม่ได้เล่าอาการ (เช่นขอวัดอย่างเดียว)"""
    if CONCEPT_WORDS.search(text):  # คำถามความรู้ ("jitter คืออะไร", "ทำไมเน็ตช้า") → เปิด kb ไม่ต้องวัด
        return None
    if SYMPTOM_GROUPS["performance"].search(text) or SYMPTOM_GROUPS["nat"].search(text):
        return "slow"
    if SYMPTOM_GROUPS["connectivity"].search(text) and CANT_CONNECT.search(text):
        return "connect"
    return None


def target_in(text: str) -> str | None:
    """ชื่อเว็บ/IP แรกในข้อความที่ผ่าน validation.py (ไม่มี/ไม่ผ่าน = None)"""
    for m in HOST_IN_TEXT.finditer(text):
        try:
            return validate_target(m.group())
        except InvalidInput:
            continue
    return None


class ChatSession:
    def __init__(
        self,
        settings: Settings,
        client=None,
        ask_confirm: Callable[[str], str] = input,
    ):
        # Ollama ไม่ต้องใช้ key จริง แต่ SDK บังคับให้มีค่า
        self.client = client or openai.OpenAI(
            base_url=settings.base_url, api_key=settings.api_key or "ollama", timeout=LLM_TIMEOUT_S
        )
        self.settings = settings
        self.ask_confirm = ask_confirm
        self.on_tool: Callable[[str, dict], None] | None = None  # ให้ UI แสดง ⚙️ แบบ live
        self.on_tool_done: Callable[[dict], None] | None = None  # tool เสร็จ/ข้าม (ให้ /explain)
        self.explain = False  # โหมดอธิบายของ UI (เก็บไว้ที่นี่ให้ข้าม /reset ได้)
        # ให้ UI แสดง 📋 แผน (revised=True → 🔄 ปรับแผน ใน turn เดียวกัน)
        self.on_plan: Callable[[InvestigationPlan, bool], None] | None = None
        self.planned_this_turn = False
        self.on_report: Callable[[Report], None] | None = None  # ให้ UI แสดงการ์ดสรุป
        self.report: Report | None = None  # รายงานล่าสุดของแชท (ให้ /save)
        self.reported_this_turn = False
        self.suite_label: str | None = None  # label ที่ run_test_suite วัดไปแล้วใน turn นี้
        self.measured: list[str] = []  # label ที่วัดในแชทนี้ (ทั้งแชท) — กันเทียบกับของเก่า
        self.old_warned: set[str] = set()  # label เก่าที่เตือนไปแล้ว → เรียกซ้ำ = ตั้งใจ
        self.groups: set[str] = {"core"}
        self.diagnosed = False  # รัน diagnose อัตโนมัติไปแล้วในแชทนี้ (1 ครั้งต่อแชท)
        self.unverified: list[str] = []  # ตัวเลขในคำตอบล่าสุดที่หาไม่เจอในหลักฐาน
        self.foreign: list[str] = []  # คำภาษาอื่นที่ยังเหลือในคำตอบล่าสุด (หลังขอให้เขียนใหม่แล้ว)
        self.messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        # ตำแหน่งใน messages → ผลเต็มก่อนถูกย่อ (ใช้ตำแหน่ง เพราะ tool_call_id ซ้ำข้ามข้อความได้)
        self.full_results: dict[int, str] = {}
        self.turn_start = 0  # index ของข้อความผู้ใช้ใน turn นี้ — ผลก่อนหน้านี้ย่อได้
        # สิ่งที่ผู้ใช้เห็นจริงตามลำดับ (คำถาม/แผน/tool/การ์ด/คำตอบ) — ไม่รวมข้อความสะกิดภายใน
        self.transcript: list[dict] = []
        self.stats = TurnStats()
        self.clock: Callable[[], float] = time.perf_counter  # เทสแทนด้วยนาฬิกาปลอม

    # ---------- 1 ข้อความของผู้ใช้ = 1 turn ----------
    def ask(self, user_text: str) -> str:
        """ประมวลผล 1 ข้อความของผู้ใช้ → คำตอบ (หรือคำถามกลับ) ของ agent"""
        self.transcript.append({"kind": "user", "text": user_text})
        answer = self._turn(user_text)
        self.transcript.append({"kind": "nta", "text": answer})
        return answer

    def _turn(self, user_text: str) -> str:
        self.turn_start = len(self.messages)
        self.messages.append({"role": "user", "content": user_text})
        self.unverified, self.foreign = [], []
        self.planned_this_turn = self.reported_this_turn = False
        self.suite_label = None
        self.stats = TurnStats()
        seen: Counter = Counter()
        self.groups |= {g for g, words in SYMPTOM_GROUPS.items() if words.search(user_text)}
        # นับรวมในเพดาน 15 call ด้วย
        calls = self._auto_diagnose(user_text) + self._auto_lookup(user_text)
        self.stats.tool_calls = calls
        try:
            while True:
                msg = self._complete(schemas_for(self.groups))
                self.messages.append(_assistant_entry(msg))
                if not msg.tool_calls:
                    return self._final(msg)  # ตอบ/ถามกลับ → จบ turn รอผู้ใช้
                for tc in msg.tool_calls:
                    if calls >= MAX_CALLS_PER_TURN:  # ทุก call ต้องได้คำตอบ ไม่งั้น API งง
                        self._reply(tc.id, "Skipped: tool limit reached for this message.")
                        continue
                    calls += 1
                    self.stats.tool_calls = calls
                    self._handle(tc, seen)
                if calls >= MAX_CALLS_PER_TURN:
                    self.messages.append({"role": "user", "content": LIMIT_NOTE})
                    msg = self._complete(None)  # รอบสรุป: ไม่ส่งเมนู tools
                    self.messages.append(_assistant_entry(msg))
                    return self._final(msg)
        except openai.APIError as e:
            return LLM_DOWN.format(error=type(e).__name__)

    def _final(self, msg) -> str:
        """ด่านตรวจคำตอบสุดท้ายของ turn (แต่ละด่านสะกิดโมเดลได้ 1 ครั้ง แบบไม่มีเมนู tools)

        1. ว่าง (เช่นมีแค่ <think>) → ขอให้ตอบ · ยังว่าง → บอกผู้ใช้ตรงๆ
        2. มีภาษาจีน/ญี่ปุ่น/เกาหลี → ขอให้เขียนใหม่ · ยังมี → self.foreign ให้ UI ติดป้าย
        3. ตัวเลขในคำตอบที่หาที่มาไม่เจอ → ขอให้เขียนใหม่ (ลองจริง: เห็นหน้า kb แล้วยังแถมเกณฑ์
           ที่แต่งเอง) · ยังแต่ง → self.unverified ให้ UI ติดป้าย (ตรวจกับคำตอบที่ผู้ใช้เห็นจริง)
        4. วัดแล้วแต่ไม่ทำการ์ด (และไม่ได้ถามกลับ) → สะกิดให้ทำการ์ด · ไม่ทำ = ใช้คำตอบเดิม
        """
        answer = strip_think(msg.content)
        if not answer:
            answer = self._retry(EMPTY_NOTE) or NO_ANSWER
        if words := foreign_words(answer):
            answer = self._retry(FOREIGN_NOTE.format(words=", ".join(words))) or answer
        if numbers := unverified_numbers(answer, self._evidence()):  # การ์ดแสดงไปแล้ว แก้ไม่ได้ → ไม่นับ
            answer = self._retry(NUMBERS_NOTE.format(numbers=", ".join(numbers))) or answer
        if self._needs_report(answer):
            answer = self._push_report() or answer
        self.foreign = foreign_words(answer)
        self._check_numbers(answer)
        return answer

    def _retry(self, note: str) -> str:
        self.messages.append({"role": "user", "content": note})
        msg = self._complete(None)
        self.messages.append(_assistant_entry(msg))
        return strip_think(msg.content)

    def _needs_report(self, answer: str) -> bool:
        """วัดไปแล้ว ≥ REPORT_AFTER tool (ต่างชนิด, หลังการ์ดใบล่าสุด) แต่ turn นี้ไม่มีการ์ด และไม่ได้ถามกลับ"""
        if (self.reported_this_turn or answer == NO_ANSWER or answer.rstrip().endswith("?")
                or self.stats.tool_calls >= MAX_CALLS_PER_TURN):
            return False
        last = max((i for i, e in enumerate(self.transcript) if e["kind"] == "report"), default=-1)
        names = {e["name"] for e in self.transcript[last + 1:]
                 if e["kind"] == "tool" and e["status"] not in ("skipped", "error")
                 and e["name"] not in NOT_MEASURED}
        # diagnose = ชุดตรวจหลายขั้น + ข้อสรุปของ engine ในตัว → ตัวเดียวก็พอทำการ์ด
        return len(names) >= REPORT_AFTER or "diagnose" in names

    def _push_report(self) -> str:
        """สะกิด 1 ครั้ง (เมนูมีแค่ show_report) → คำปิดท้ายหลังแสดงการ์ด · ไม่ทำ/การ์ดผิด = "" """
        self.messages.append({"role": "user", "content": REPORT_NOTE})
        msg = self._complete([SCHEMAS["show_report"]])
        self.messages.append(_assistant_entry(msg))
        for tc in msg.tool_calls or []:  # ทุก call ต้องได้คำตอบ ไม่งั้น API งง
            self.stats.tool_calls += 1
            if tc.function.name == "show_report":
                self._handle(tc, Counter())
            else:
                self._reply(tc.id, ONLY_REPORT)
        if not self.reported_this_turn:
            return ""
        closing = self._complete(None)
        self.messages.append(_assistant_entry(closing))
        return strip_think(closing.content)

    def _check_numbers(self, answer: str) -> None:
        """ตัวเลขในคำตอบต้องมาจากผล tool / ผู้ใช้จริง (ทั้งแชท ไม่ใช่แค่ turn นี้)"""
        if self.reported_this_turn and self.report:  # รายงานคือสิ่งที่ผู้ใช้จะเอาไปแจ้งต่อ
            answer = f"{answer}\n{self.report.text()}"
        self.unverified = unverified_numbers(answer, self._evidence())

    def _evidence(self) -> list[str]:
        """ที่มาที่ยอมรับของตัวเลข: ผล tool (รวมหน้า kb, ผลเต็มแม้ถูกย่อแล้ว) + ข้อความที่ผู้ใช้พิมพ์เอง

        ไม่รวมข้อความสะกิดภายใน (role user เหมือนกัน) — NUMBERS_NOTE มีเลขที่แต่งอยู่ในตัว
        ถ้านับ เลขที่แต่งซ้ำจะกลายเป็น "มีที่มา"
        """
        tools = [self.full_results.get(i, m["content"])
                 for i, m in enumerate(self.messages) if m["role"] == "tool"]
        return tools + [e["text"] for e in self.transcript if e["kind"] == "user"]

    def _compact_if_needed(self, tools: list[dict] | None) -> None:
        """guardrail 5: ใกล้เต็ม context → ย่อผล tool ของข้อความก่อนๆ (ของ turn นี้เก็บไว้ครบ)"""
        budget = self.settings.context_length * COMPACT_AT
        if estimate_tokens(self.messages, tools or []) <= budget:
            return
        for i, m in enumerate(self.messages[: self.turn_start]):
            if m["role"] == "tool" and i not in self.full_results:
                self.full_results[i] = m["content"]
                self.messages[i] = {**m, "content": compact_line(m["content"])}  # dict ใหม่

    def _complete(self, tools: list[dict] | None):
        self._compact_if_needed(tools)
        kwargs: dict = {
            "model": self.settings.model,
            "messages": self.messages,
            "temperature": 0,  # ตอบนิ่ง ทำซ้ำได้
        }
        if tools:
            kwargs["tools"] = tools
        start = self.clock()
        response = self.client.chat.completions.create(**kwargs)
        self._count(response, estimate_tokens(self.messages, tools or []), self.clock() - start)
        return response.choices[0].message

    def _count(self, response, context_tokens: int, seconds: float) -> None:
        s = self.stats
        s.llm_calls += 1
        s.model_s += seconds
        s.context_tokens = max(s.context_tokens, context_tokens)
        out = getattr(getattr(response, "usage", None), "completion_tokens", None)
        if out is not None:
            s.output_tokens = (s.output_tokens or 0) + out

    # ---------- ตรวจใบสั่ง แล้วรัน tool ----------
    def _handle(self, tc, seen: Counter) -> None:
        name = tc.function.name
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = None
        if not isinstance(args, dict):  # JSON พัง หรือไม่ใช่ {...}
            return self._reply(tc.id, "ERROR: arguments are not valid JSON object. Fix and call again.")

        if name == "enable_tools":
            asked = args.get("groups")
            asked = asked if isinstance(asked, list) else []
            self.groups |= {g for g in asked if g in GROUPS}
            return self._reply(
                tc.id, f"Enabled groups: {sorted(self.groups)}. New tools are available next step."
            )
        if name == "report_plan":
            return self._reply(tc.id, self._plan(args))
        if name == "show_report":
            return self._reply(tc.id, self._report(args))
        if name not in TOOL_REGISTRY:  # allowlist
            return self._reply(tc.id, f"ERROR: unknown tool '{name}'. Use only the listed tools.")
        group = GROUP_OF[name]
        if group not in self.groups:
            return self._reply(
                tc.id, f"ERROR: {name} is in group '{group}'. "
                f"Call enable_tools with groups=['{group}'] first."
            )

        allowed = SCHEMAS[name]["function"]["parameters"]["properties"]
        args = {k: v for k, v in args.items() if k in allowed}  # ตัด argument นอกเมนู (เช่น timeout)
        # ขาดช่องที่เมนูบังคับ → บอกโมเดลว่าขาดอะไร ไม่เรียก tool (ไม่งั้นได้ TypeError ดิบโผล่ในแชท)
        missing = [k for k in SCHEMAS[name]["function"]["parameters"].get("required", [])
                   if k not in args]
        if missing:
            self._record_tool(name, args, "error", f"โมเดลส่งค่าไม่ครบ: ขาด {', '.join(missing)}")
            return self._reply(tc.id, f"ERROR: missing required argument(s) for {name}: "
                                      f"{', '.join(missing)}. Call it again with them.")
        key = (name, json.dumps(args, sort_keys=True))
        seen[key] += 1
        if seen[key] >= REPEAT_LIMIT:
            return self._reply(tc.id, "Already ran this with the same arguments. "
                                      "Use the earlier result.")
        if self._invented(args.get("target")):
            self._record_tool(name, args, "skipped", "ชื่อปลายทางถูกแต่งขึ้น (ผู้ใช้ไม่ได้พิมพ์)")
            return self._reply(tc.id, INVENTED.format(target=args["target"]))
        if name == "run_test_suite":  # 2 เครือข่ายใน turn เดียว = ผู้ใช้ยังไม่ได้สลับ → ผลเทียบหลอก
            label = str(args.get("label", "")).strip()
            if self.suite_label not in (None, label):
                self._record_tool(name, args, "skipped", "รอผู้ใช้สลับเครือข่ายก่อน")
                return self._reply(tc.id, SWITCH_FIRST.format(done=self.suite_label, label=label))
            self.suite_label = label
        note = ""
        if args.get("include_bandwidth") not in (None, False) and not SPEED_WORDS.search(self._typed()):
            del args["include_bandwidth"]
            note = NO_SPEED
        if name == "compare_snapshots" and self.measured:
            old = [str(args.get(k, "")).strip() for k in ("label_a", "label_b")]
            old = [x for x in old if x not in self.measured and x not in self.old_warned]
            if old:
                self.old_warned |= set(old)
                self._record_tool(name, args, "skipped", "ถามย้ำ: เทียบกับผลวัดเก่า ไม่ใช่ที่วัดในแชทนี้")
                return self._reply(tc.id, OLD_LABEL.format(old=", ".join(old),
                                                           here=", ".join(self.measured)))
        if needs_confirm(name, args) and not confirm(name, args, ask=self.ask_confirm):
            self._record_tool(name, args, "skipped", "ผู้ใช้ไม่อนุญาตให้วัด")
            return self._reply(tc.id, "User declined this test. Continue without it.")

        if self.on_tool:
            self.on_tool(name, args)
        try:
            result = TOOL_REGISTRY[name](**args)  # tool + validation.py ตรวจค่าเองอีกชั้น
        except Exception as e:  # noqa: BLE001 — ตั้งใจ: tool พังแบบไหนก็ต้องไม่ทำให้แชทล่ม
            self._record_tool(name, args, "error", f"{type(e).__name__}: {e}")
            return self._reply(tc.id, f"ERROR: {name} failed: {type(e).__name__}: {e}")
        self._record_tool(name, args, result.status, result.summary, result.data)
        if name == "run_test_suite" and result.status not in ("error", "fail"):
            label = str(args.get("label", "")).strip()
            if label not in self.measured:
                self.measured.append(label)
        self._reply(tc.id, note + result.model_dump_json(exclude={"raw", "duration_ms"}))

    def _auto_lookup(self, user_text: str) -> int:
        """คำถามความรู้ที่ kb มีหน้าตรง → ใส่ผล lookup_concept ไว้ในประวัติเหมือนโมเดลเรียกเอง

        prompt บอกให้ค้นก่อนแล้ว แต่โมเดลเล็กไม่ทำตาม → บังคับด้วยโค้ด · ไม่เจอหน้า = ไม่ใส่อะไร
        คืนจำนวน tool call ที่ใช้ไป (0 หรือ 1)
        """
        if not CONCEPT_WORDS.search(user_text):
            return 0
        args = {"question": user_text[:QUESTION_MAX]}
        try:
            result = TOOL_REGISTRY["lookup_concept"](**args)
        except Exception:  # noqa: BLE001 — ค้นไม่ได้ก็แค่ให้โมเดลตอบเองตามปกติ
            return 0
        if result.status != "pass":
            return 0
        if self.on_tool:
            self.on_tool("lookup_concept", args)
        self._inject(AUTO_LOOKUP_ID, "lookup_concept", args, result)
        return 1

    def _auto_diagnose(self, user_text: str) -> int:
        """ข้อความบอกอาการ → รัน rule engine (diagnose) ให้ แล้วใส่ผลในประวัติเหมือนโมเดลเรียกเอง

        1 ครั้งต่อแชท (อาการเดิมพิมพ์ซ้ำ ไม่ต้องวัด ~20 วิ ใหม่ · โมเดลเรียก diagnose เองได้ถ้าจำเป็น)
        คืนจำนวน tool call ที่ใช้ไป (0 หรือ 1)
        """
        kind = diagnose_kind(user_text)
        if kind is None or self.diagnosed:
            return 0
        self.diagnosed = True
        args: dict = {"kind": kind}
        if target := target_in(user_text):
            args["target"] = target
        if self.on_tool:  # ใช้เวลา ~20 วิ → ให้ UI แสดง ⚙️ ก่อนเริ่ม
            self.on_tool("diagnose", args)
        try:
            result = TOOL_REGISTRY["diagnose"](**args)
        except Exception:  # noqa: BLE001 — ตรวจไม่ได้ก็ให้โมเดลวัดเองตามปกติ
            return 0
        self._inject(AUTO_DIAGNOSE_ID, "diagnose", args, result)
        return 1

    def _inject(self, call_id: str, name: str, args: dict, result) -> None:
        """ใส่ผล tool ที่โค้ดรันให้ ลงประวัติในรูป "โมเดลเรียก tool แล้วได้ผล" (โมเดลอ่านต่อได้เลย)"""
        self.messages.append({"role": "assistant", "content": "", "tool_calls": [{
            "id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]})
        self._record_tool(name, args, result.status, result.summary, result.data)
        self._reply(call_id, result.model_dump_json(exclude={"raw", "duration_ms"}))

    def _typed(self) -> str:
        """ทุกข้อความที่ผู้ใช้พิมพ์เองในแชทนี้ (ตัวเล็ก) — ไม่รวมข้อความสะกิดภายใน"""
        return " ".join(e["text"].lower() for e in self.transcript if e["kind"] == "user")

    def _invented(self, target: object) -> bool:
        """target เป็นโดเมนตัวอย่างที่ผู้ใช้ไม่เคยพิมพ์เอง = โมเดลแต่ง (พิมพ์เอง = ตั้งใจวัดจริง)"""
        if not isinstance(target, str):
            return False
        host = target.strip().lower().rstrip(".")
        return bool(PLACEHOLDER.search(host)) and host not in self._typed()

    def _record_tool(self, name: str, args: dict, status: str, summary: str,
                     data: dict | None = None) -> None:
        event = {"kind": "tool", "name": name, "args": args, "status": status,
                 "summary": summary, "data": data or {}}
        self.transcript.append(event)
        if self.on_tool_done:
            self.on_tool_done(event)

    def _plan(self, args: dict) -> str:
        """report_plan: ตรวจแบบฟอร์มด้วย pydantic → แสดงผู้ใช้ · ผิด = ส่ง error ให้โมเดลแก้"""
        steps = args.get("steps")
        if isinstance(steps, list):  # เลขข้อโค้ดเติมเอง (ขั้นที่ไม่ใช่ {...} ปล่อยให้ pydantic ฟ้อง)
            steps = [{**st, "step": i} if isinstance(st, dict) else st
                     for i, st in enumerate(steps, 1)]
        try:
            plan = InvestigationPlan(understood_as=args.get("understood_as"), steps=steps)
        except ValidationError as e:
            return f"ERROR: invalid plan — {_problems(e)}. Fix and call report_plan again."
        self.transcript.append({"kind": "plan", "plan": plan, "revised": self.planned_this_turn})
        if self.on_plan:
            self.on_plan(plan, self.planned_this_turn)
        self.planned_this_turn = True
        return "Plan shown to the user. Now carry out step 1 with the tools."

    def _report(self, args: dict) -> str:
        """show_report: pydantic + lang_check ก่อนแสดง · ตัวเลขตรวจตอนจบ turn พร้อมคำตอบ"""
        try:
            report = Report.model_validate(args)
        except ValidationError as e:
            return f"ERROR: invalid report — {_problems(e)}. Fix and call show_report again."
        if words := foreign_words(report.text()):
            return (f"ERROR: the report contains non-Thai/English words: {', '.join(words)}. "
                    "Rewrite them in Thai and call show_report again.")
        text = report.text()
        if tools := [n for n in SCHEMAS if n in text]:  # ชื่อ tool = ผู้ใช้ทำตามไม่ได้
            return (f"ERROR: the report mentions tool names: {', '.join(tools)}. The user cannot "
                    "run them. Describe what to check or do in plain Thai and call show_report "
                    "again.")
        self.report = report
        self.reported_this_turn = True
        self.transcript.append({"kind": "report", "report": report})
        if self.on_report:
            self.on_report(report)
        return ("Report shown to the user. Now end with 1-2 short sentences in Thai; "
                "do not repeat the report.")

    def _reply(self, call_id: str, content: str) -> None:
        self.messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
