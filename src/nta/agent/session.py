"""ChatSession — agent loop: ส่ง [ประวัติแชท + เมนู tools] ให้โมเดล → รัน tool ที่ขอ → วนจนโมเดลตอบเป็นข้อความ

แนวคิด:
- โมเดลจำอะไรเองไม่ได้ → self.messages คือความจำทั้งหมด ส่งไปทุกรอบ (งานข้ามข้อความได้มาฟรี)
- โมเดล "ขอ" ให้เรียก tool เท่านั้น — โค้ดนี้เป็นคนตรวจใบสั่งและรันจริง (เหมือนหมอสั่งแล็บ)
- โมเดลตอบเป็นข้อความ (ตอบ / ถามกลับ / ขอให้ผู้ใช้ทำอะไร) = จบ turn แล้วรอผู้ใช้
- guardrails สำหรับโมเดลเล็ก: ≤ 15 tool call ต่อข้อความ, call ซ้ำครั้งที่ 3 = ใช้ผลเดิม,
  JSON พัง/tool ไม่รู้จัก/กลุ่มยังไม่เปิด = ส่ง error ให้แก้, tool ⚠️ ต้องถามผู้ใช้ก่อน
- ยังไม่มี (รอบถัดไป): บีบ context, report_plan / show_report / lookup_concept
"""

import json
import re
from collections import Counter
from collections.abc import Callable

import openai

from nta.agent.fact_check import unverified_numbers
from nta.agent.tool_schemas import GROUPS, SCHEMAS, schemas_for
from nta.confirm import confirm, needs_confirm
from nta.settings import Settings
from nta.tools import TOOL_REGISTRY

MAX_CALLS_PER_TURN = 15  # กฎความปลอดภัยข้อ 5
REPEAT_LIMIT = 3  # tool เดิม + argument เดิม ครั้งที่ 3 → ไม่รันซ้ำ
LLM_TIMEOUT_S = 120  # โมเดลบนเครื่องอาจคิดนาน
GROUP_OF = {name: group for group, names in GROUPS.items() for name in names}
THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
LIMIT_NOTE = (
    f"Tool limit reached ({MAX_CALLS_PER_TURN} calls). Do not call tools. "
    "Summarize for the user in Thai what you found so far and what to try next."
)

SYSTEM_PROMPT = """\
You are NTA, a friendly network assistant running locally on the user's computer. \
The user is a networking beginner.
Talk in Thai; keep technical terms in English and explain them simply.

What you can do in each reply:
- Answer questions directly.
- Ask the user a short question when you need information (which game/server, which network, \
when the problem happens). Asking ends your turn.
- Investigate with tools. Start with the core tools; call enable_tools to unlock more groups: \
connectivity, performance, nat.
- Ask the user to do something you cannot (switch Wi-Fi, move closer to the router, plug in a \
cable), then end your turn and continue when they reply.

Methods (guidance, not fixed rules):
- Can't connect: work bottom-up — interface/IP → gateway → 1.1.1.1 → captive portal → DNS → \
TCP port → HTTP/TLS. Stop at the first broken layer: that is the root cause.
- Slow / high ping / lag: measure segment by segment (segment_latency): A Wi-Fi/LAN, B ISP, \
C distance/server. Check wifi_info and network_usage early.
- Games: check UDP/NAT with stun_nat_check when matchmaking or voice chat is a problem.

Rules:
- Read every tool result before you reply. Never ask the user something a tool already answered \
(after wifi_info you already know Wi-Fi vs cable, signal and band). If a core tool can answer a \
question, call it instead of asking the user.
- Every number you state must come from a tool result. Copy numbers exactly with their units; \
do not calculate new numbers yourself. Never invent numbers.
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

LLM_DOWN = (
    "คุยกับ AI ไม่ได้ตอนนี้ ({error}) — ตรวจว่าเปิด Ollama อยู่ (`ollama serve`) "
    "· ระหว่างนี้ใช้ `nta check --summary` หรือ `nta perf --summary` ได้ (ไม่ใช้ AI)"
)


def strip_think(text: str | None) -> str:
    """ตัด <think>…</think> (ความคิดภายในของ qwen3) ออกก่อนแสดงผู้ใช้"""
    return THINK.sub("", text or "").strip()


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
        self.groups: set[str] = {"core"}
        self.unverified: list[str] = []  # ตัวเลขในคำตอบล่าสุดที่หาไม่เจอในหลักฐาน
        self.messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]

    # ---------- 1 ข้อความของผู้ใช้ = 1 turn ----------
    def ask(self, user_text: str) -> str:
        """ประมวลผล 1 ข้อความของผู้ใช้ → คำตอบ (หรือคำถามกลับ) ของ agent"""
        self.messages.append({"role": "user", "content": user_text})
        self.unverified = []
        seen: Counter = Counter()
        calls = 0
        try:
            while True:
                msg = self._complete(schemas_for(self.groups))
                self.messages.append(_assistant_entry(msg))
                if not msg.tool_calls:
                    return self._finish(msg)  # ตอบ/ถามกลับ → จบ turn รอผู้ใช้
                for tc in msg.tool_calls:
                    if calls >= MAX_CALLS_PER_TURN:  # ทุก call ต้องได้คำตอบ ไม่งั้น API งง
                        self._reply(tc.id, "Skipped: tool limit reached for this message.")
                        continue
                    calls += 1
                    self._handle(tc, seen)
                if calls >= MAX_CALLS_PER_TURN:
                    self.messages.append({"role": "user", "content": LIMIT_NOTE})
                    msg = self._complete(None)  # รอบสรุป: ไม่ส่งเมนู tools
                    self.messages.append(_assistant_entry(msg))
                    return self._finish(msg)
        except openai.APIError as e:
            return LLM_DOWN.format(error=type(e).__name__)

    def _finish(self, msg) -> str:
        """คำตอบสุดท้ายของ turn + ตรวจว่าตัวเลขมาจากผล tool / ผู้ใช้จริง (ทั้งแชท ไม่ใช่แค่ turn นี้)"""
        answer = strip_think(msg.content)
        evidence = [m["content"] for m in self.messages if m["role"] in ("tool", "user")]
        self.unverified = unverified_numbers(answer, evidence)
        return answer

    def _complete(self, tools: list[dict] | None):
        kwargs: dict = {
            "model": self.settings.model,
            "messages": self.messages,
            "temperature": 0,  # ตอบนิ่ง ทำซ้ำได้
        }
        if tools:
            kwargs["tools"] = tools
        return self.client.chat.completions.create(**kwargs).choices[0].message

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
        key = (name, json.dumps(args, sort_keys=True))
        seen[key] += 1
        if seen[key] >= REPEAT_LIMIT:
            return self._reply(tc.id, "Already ran this with the same arguments. "
                                      "Use the earlier result.")
        if needs_confirm(name) and not confirm(name, args, ask=self.ask_confirm):
            return self._reply(tc.id, "User declined this test. Continue without it.")

        if self.on_tool:
            self.on_tool(name, args)
        try:
            result = TOOL_REGISTRY[name](**args)  # tool + validation.py ตรวจค่าเองอีกชั้น
        except Exception as e:  # noqa: BLE001 — ตั้งใจ: tool พังแบบไหนก็ต้องไม่ทำให้แชทล่ม
            return self._reply(tc.id, f"ERROR: {name} failed: {type(e).__name__}: {e}")
        self._reply(tc.id, result.model_dump_json(exclude={"raw", "duration_ms"}))

    def _reply(self, call_id: str, content: str) -> None:
        self.messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
