"""test_dialogs — เล่น "บทละคร" ใน tests/dialogs/*.yaml กับ ChatSession + LLM ปลอม (ไม่เรียก Ollama)

ไฟล์ YAML 1 ไฟล์ = 1 บทสนทนา (กี่ข้อความก็ได้):

    name: อธิบายสั้นๆ ว่าเคสนี้ทดสอบอะไร
    tools:                       # ผลปลอมของ tool (ไม่ออกเน็ต) · ไม่ระบุ = pass "<ชื่อ> ok"
      ping_host: {status: pass, summary: avg 47.6 ms, data: {avg_ms: 47.6}}
    confirm: [n]                 # คำตอบผู้ใช้ตอน tool ⚠️ ถามก่อน (ตามลำดับ)
    turns:
      - user: ping 1.1.1.1 หน่อย
        tools: {...}             # (ไม่บังคับ) เปลี่ยนผลปลอมเฉพาะข้อความนี้
        model:                   # บทของโมเดล: ตอบทีละรอบตามลำดับ
          - call: {ping_host: {target: 1.1.1.1}}   # หลาย key / list = หลาย call ในรอบเดียว
          - say: ข้อความตอบ
        expect: {...}            # ดู Expect ด้านล่าง

กติกาของตัวเล่นบท:
- key ที่ไม่รู้จัก (พิมพ์ผิด) = fail — ไม่ปล่อยให้เทสผ่านเพราะไม่ได้ตรวจอะไรเลย
- บทของโมเดลต้องใช้ครบพอดีในแต่ละข้อความ — เหลือ/ขาด = agent ทำงานไม่ตรงที่คิด
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, ConfigDict, Field
from test_session import FakeLLM, call, say

from nta.agent.session import ChatSession
from nta.models import ToolResult
from nta.settings import Settings
from nta.tools import TOOL_REGISTRY

DIALOGS = Path(__file__).parent / "dialogs"
STRICT = ConfigDict(extra="forbid")


class Expect(BaseModel):
    """สิ่งที่ต้องเป็นจริงหลังจบข้อความนั้น — ไม่ระบุ = ไม่ตรวจ"""

    model_config = STRICT
    answer: str | None = None              # คำตอบตรงทุกตัวอักษร
    answer_has: list[str] = []             # ข้อความย่อยที่ต้องอยู่ในคำตอบ
    ran: list[str] | None = None           # tool วัดเน็ตที่รันจริง ตามลำดับ
    tool_replies_have: list[str] = []      # ข้อความที่ต้องอยู่ในผล tool ที่ส่งกลับให้โมเดล
    transcript: list[str] | None = None    # ชนิดของเหตุการณ์ที่ผู้ใช้เห็น (user/plan/tool/report/nta)
    unverified: list[str] | None = None    # ตัวเลขที่หาที่มาไม่เจอ
    foreign: list[str] | None = None       # คำจีน/ญี่ปุ่น/เกาหลีที่หลุด
    llm_calls: int | None = None           # ถามโมเดลกี่รอบในข้อความนี้


class Turn(BaseModel):
    model_config = STRICT
    user: str
    tools: dict[str, dict[str, Any]] = {}
    model: list[dict[str, Any]] = Field(min_length=1)
    expect: Expect = Expect()


class Dialog(BaseModel):
    model_config = STRICT
    name: str
    tools: dict[str, dict[str, Any]] = {}
    confirm: list[str] = []
    turns: list[Turn] = Field(min_length=1)


class ScriptedLLM(FakeLLM):
    def create(self, **kwargs):
        if not self.replies:
            pytest.fail("agent ถามโมเดลเกินบทที่เขียนไว้")
        return super().create(**kwargs)


def reply(step: dict[str, Any]):
    """{say: ...} หรือ {call: {...}} / {call: [{...}, {...}]} → ข้อความของโมเดลปลอม"""
    assert len(step) == 1, f"1 รอบของโมเดล = say หรือ call อย่างเดียว: {step}"
    (kind, value), = step.items()
    if kind == "say":
        return say(str(value))
    if kind == "call":
        items = value if isinstance(value, list) else [value]
        return call(*[pair for item in items for pair in item.items()])
    raise AssertionError(f"ไม่รู้จัก '{kind}' — ใช้ say หรือ call")


def fake_tools(monkeypatch, specs: dict[str, dict], ran: list[str]):
    """แทนทุก tool ด้วยตัวปลอมที่จดชื่อ และคืนผลตาม specs"""
    def fake(name):
        def run(**kwargs):
            ran.append(name)
            spec = {"status": "pass", "summary": f"{name} ok", **specs.get(name, {})}
            return ToolResult(tool=name, duration_ms=1, **spec)
        return run

    for name in TOOL_REGISTRY:
        monkeypatch.setitem(TOOL_REGISTRY, name, fake(name))


def check(expect: Expect, seen: dict[str, Any]):
    for key, want in expect.model_dump(exclude_defaults=True).items():
        if key.endswith(("_has", "_have")):
            text = "\n".join(seen[key.rsplit("_", 1)[0]]) if key != "answer_has" else seen["answer"]
            missing = [w for w in want if w not in text]
            assert not missing, f"{key}: ไม่เจอ {missing}\n--- ได้ ---\n{text}"
        else:
            assert seen[key] == want, f"{key}: อยากได้ {want!r} แต่ได้ {seen[key]!r}"


def play(dialog: Dialog, monkeypatch):
    answers = list(dialog.confirm)
    client = ScriptedLLM()
    s = ChatSession(Settings(), client=client, ask_confirm=lambda _: answers.pop(0))
    for n, turn in enumerate(dialog.turns, 1):
        ran: list[str] = []
        fake_tools(monkeypatch, {**dialog.tools, **turn.tools}, ran)
        client.replies = [reply(step) for step in turn.model]
        msgs, events, calls = len(s.messages), len(s.transcript), len(client.requests)
        answer = s.ask(turn.user)
        assert not client.replies, f"ข้อความที่ {n}: บทของโมเดลเหลือ {len(client.replies)} รอบ"
        seen = {
            "answer": answer,
            "ran": ran,
            "tool_replies": [m["content"] for m in s.messages[msgs:] if m["role"] == "tool"],
            "transcript": [e["kind"] for e in s.transcript[events:]],
            "unverified": s.unverified,
            "foreign": s.foreign,
            "llm_calls": len(client.requests) - calls,
        }
        try:
            check(turn.expect, seen)
        except AssertionError as e:
            raise AssertionError(f"ข้อความที่ {n} ({turn.user!r}): {e}") from None
    assert not answers, f"คำตอบ confirm เหลือ {answers} — tool ⚠️ ไม่ได้ถามผู้ใช้"


def load(path: Path) -> Dialog:
    return Dialog.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("path", sorted(DIALOGS.glob("*.yaml")), ids=lambda p: p.stem)
def test_dialog(path, monkeypatch):
    play(load(path), monkeypatch)


# ---------- ตัวเล่นบทเองก็ต้องเชื่อถือได้ ----------
def test_there_are_dialogs():
    assert len(list(DIALOGS.glob("*.yaml"))) >= 5


def test_typo_in_expect_is_an_error():
    with pytest.raises(ValueError, match="anwser"):
        Dialog.model_validate({"name": "x", "turns": [
            {"user": "hi", "model": [{"say": "hello"}], "expect": {"anwser": "hello"}}]})


def test_wrong_expectation_fails(monkeypatch):
    dialog = Dialog.model_validate({"name": "x", "turns": [
        {"user": "hi", "model": [{"say": "hello"}], "expect": {"answer": "bye"}}]})
    with pytest.raises(AssertionError, match="bye"):
        play(dialog, monkeypatch)


def test_leftover_script_fails(monkeypatch):
    dialog = Dialog.model_validate({"name": "x", "turns": [
        {"user": "hi", "model": [{"say": "hello"}, {"say": "again"}]}]})
    with pytest.raises(AssertionError, match="เหลือ 1"):
        play(dialog, monkeypatch)
