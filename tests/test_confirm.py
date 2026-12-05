"""เทส confirm — tool ⚠️ ต้องถาม y/n ก่อน และ "ไม่ตอบ" = ไม่ยอม"""

import pytest

from nta.confirm import confirm, confirm_message, needs_confirm
from nta.tools import TOOL_REGISTRY


def answer(text):
    return lambda prompt: text


def no_terminal(prompt):
    raise EOFError  # รันจาก script ไม่มีใครพิมพ์ตอบ


def test_heavy_tool_needs_confirm():
    assert needs_confirm("bandwidth_test")


def test_light_tool_does_not():
    assert not needs_confirm("ping_host")


def test_every_confirm_tool_is_a_real_tool():
    from nta.confirm import CONFIRM_TOOLS

    assert set(CONFIRM_TOOLS) <= set(TOOL_REGISTRY)


def test_message_explains_cost():
    msg = confirm_message("bandwidth_test", {})
    assert "MB" in msg  # บอกว่าใช้ data เท่าไหร่
    assert "bandwidth_test" in msg


@pytest.mark.parametrize("text", ["y", "Y", "yes", " yes ", "ใช่"])
def test_yes_answers(text):
    assert confirm("bandwidth_test", {}, ask=answer(text)) is True


@pytest.mark.parametrize("text", ["", "n", "no", "maybe", "ไม่"])
def test_anything_else_is_no(text):
    assert confirm("bandwidth_test", {}, ask=answer(text)) is False


def test_no_terminal_means_no():
    assert confirm("bandwidth_test", {}, ask=no_terminal) is False


def test_light_tool_is_allowed_without_asking():
    asked = []
    assert confirm("ping_host", {}, ask=asked.append) is True
    assert asked == []


# ---------- ถามเฉพาะบาง argument: run_test_suite + include_bandwidth ----------
def test_suite_is_light_without_bandwidth():
    assert not needs_confirm("run_test_suite", {"label": "หอ"})
    assert not needs_confirm("run_test_suite", {"label": "หอ", "include_bandwidth": False})


@pytest.mark.parametrize("value", [True, "true", "false", 1])  # ค่าแปลกๆ = ถามไว้ก่อน (ฝั่งปลอดภัย)
def test_suite_with_bandwidth_asks(value):
    assert needs_confirm("run_test_suite", {"label": "หอ", "include_bandwidth": value})


def test_suite_bandwidth_message_explains_cost():
    asked = []
    assert confirm("run_test_suite", {"label": "หอ", "include_bandwidth": True},
                   ask=lambda p: asked.append(p) or "n") is False
    assert "MB" in asked[0] and "run_test_suite" in asked[0]
