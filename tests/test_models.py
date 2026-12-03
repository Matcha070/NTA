import pytest
from pydantic import ValidationError

from nta.models import RAW_MAX_CHARS, InvestigationPlan, PlanStep, ToolResult


def make_result(**overrides):
    fields = {"tool": "ping_host", "status": "pass", "summary": "ok", "duration_ms": 5}
    fields.update(overrides)
    return ToolResult(**fields)


def test_tool_result_defaults():
    r = make_result()
    assert r.data == {}
    assert r.target is None
    assert r.raw is None


def test_status_must_be_known_value():
    with pytest.raises(ValidationError):
        make_result(status="ok")


def test_raw_is_truncated():
    r = make_result(raw="x" * (RAW_MAX_CHARS + 500))
    assert len(r.raw) <= RAW_MAX_CHARS + 20  # + ข้อความบอกว่าตัด
    assert r.raw.endswith("…(ตัดออก)")


def test_short_raw_untouched():
    assert make_result(raw="hello").raw == "hello"


def test_plan_needs_2_to_8_steps():
    step = PlanStep(step=1, action="ping_host", purpose="ดูว่าออกเน็ตได้ไหม")
    InvestigationPlan(understood_as="เน็ตช้า", steps=[step, step])
    with pytest.raises(ValidationError):
        InvestigationPlan(understood_as="เน็ตช้า", steps=[step])
    with pytest.raises(ValidationError):
        InvestigationPlan(understood_as="เน็ตช้า", steps=[step] * 9)
