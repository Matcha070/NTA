"""เทส agent/tool_schemas.py — "เมนู" ที่ส่งให้โมเดล ต้องตรงกับ tools จริงเสมอ"""

import inspect

import pytest

from nta.agent.tool_schemas import GROUPS, SCHEMAS, schemas_for
from nta.confirm import CONFIRM_TOOLS
from nta.tools import TOOL_REGISTRY

CONTROL = {"enable_tools", "report_plan", "show_report"}  # tool ฝั่ง agent (ไม่ได้อยู่ใน TOOL_REGISTRY)


def names(schemas):
    return [s["function"]["name"] for s in schemas]


def test_every_registry_tool_is_in_exactly_one_group():
    grouped = [n for tools in GROUPS.values() for n in tools if n not in CONTROL]
    assert sorted(grouped) == sorted(TOOL_REGISTRY)  # ไม่ขาด ไม่ซ้ำ


def test_every_grouped_tool_has_a_schema():
    for tools in GROUPS.values():
        for n in tools:
            assert n in SCHEMAS


@pytest.mark.parametrize("name", sorted(TOOL_REGISTRY))
def test_schema_matches_function_signature(name):
    """argument ใน schema ต้องมีจริงในฟังก์ชัน และตัวที่บังคับต้องตรงกัน"""
    fn = SCHEMAS[name]["function"]
    params = fn["parameters"]
    sig = inspect.signature(TOOL_REGISTRY[name]).parameters
    assert set(params["properties"]) <= set(sig)
    must = {p for p, v in sig.items() if v.default is inspect.Parameter.empty}
    assert set(params.get("required", [])) == must
    assert "timeout" not in params["properties"]  # โมเดลไม่ได้ตั้ง timeout เอง


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_schema_shape(name):
    s = SCHEMAS[name]
    assert s["type"] == "function"
    fn = s["function"]
    assert fn["name"] == name
    assert 10 < len(fn["description"]) <= 300  # สั้นพอสำหรับโมเดลเล็ก
    assert fn["parameters"]["type"] == "object"


def test_limits_follow_safety_rules():
    props = {n: SCHEMAS[n]["function"]["parameters"]["properties"] for n in SCHEMAS}
    assert (props["ping_host"]["count"]["minimum"], props["ping_host"]["count"]["maximum"]) == (1, 10)
    assert props["traceroute"]["hops"]["maximum"] == 30
    assert (props["tcp_port_check"]["port"]["minimum"], props["tcp_port_check"]["port"]["maximum"]) == (1, 65535)
    assert props["latency_monitor"]["duration"]["maximum"] == 60


def test_heavy_tools_say_they_need_confirmation():
    for n in CONFIRM_TOOLS:
        assert "confirm" in SCHEMAS[n]["function"]["description"].lower()


def test_core_only_at_start():
    got = names(schemas_for({"core"}))
    assert got == list(GROUPS["core"])
    assert "enable_tools" in got
    assert "tcp_port_check" not in got


def test_enabling_a_group_adds_its_tools_after_core():
    got = names(schemas_for({"core", "performance"}))
    assert got[: len(GROUPS["core"])] == list(GROUPS["core"])
    assert "segment_latency" in got


def test_unknown_group_is_ignored():
    assert schemas_for({"core", "bogus"}) == schemas_for({"core"})


def test_report_plan_is_a_core_form_without_step_numbers():
    assert "report_plan" in GROUPS["core"]
    params = SCHEMAS["report_plan"]["function"]["parameters"]
    assert params["required"] == ["understood_as", "steps"]
    step = params["properties"]["steps"]["items"]
    assert set(step["properties"]) == {"action", "purpose"}  # เลขข้อ โค้ดเติมเอง
    assert params["properties"]["steps"]["minItems"] == 2


def test_show_report_matches_the_report_model():
    from nta.models import Report

    assert "show_report" in GROUPS["core"]
    params = SCHEMAS["show_report"]["function"]["parameters"]
    assert set(params["properties"]) == set(Report.model_fields)
    assert params["properties"]["confidence"]["enum"] == ["low", "medium", "high"]
    assert "likely_cause" not in params["required"]  # ยังสรุปต้นเหตุไม่ได้ก็ส่งรายงานได้


def test_saved_results_are_in_core():
    """โมเดลจริง: "วัดไว้แล้ว เทียบเลย" มองไม่เห็น compare ในเมนู → พูดว่า "กำลังเทียบ" แต่ไม่เรียก
    ย้ายแค่ compare → "ช่วงไหนแย่สุด" หยิบ compare มาตอบแทน get_monitor_results (ที่ยังซ่อนอยู่)
    run_test_suite ซ่อนอยู่ → "หอ vs hotspot" ถามกลับ แล้วพูดว่า "กำลังวัด" แต่ไม่เรียก"""
    for name in SAVED:
        assert name in GROUPS["core"]


def test_enable_tools_lists_the_other_groups():
    groups = SCHEMAS["enable_tools"]["function"]["parameters"]["properties"]["groups"]
    assert set(groups["items"]["enum"]) == set(GROUPS) - {"core"}


# เทียบเครือข่าย/ดูผลเก่า ใช้ได้ตั้งแต่ข้อความแรก (ไม่มีตัวไหนต้องถามยืนยันโดยปริยาย)
SAVED = ("run_test_suite", "list_snapshots", "compare_snapshots", "get_monitor_results")


def test_history_group_and_bandwidth_switch():
    assert set(GROUPS["history"]) == {"start_monitor"}  # เบื้องหลังหลายชั่วโมง + ถามยืนยันเสมอ
    props = SCHEMAS["run_test_suite"]["function"]["parameters"]["properties"]
    assert props["include_bandwidth"]["type"] == "boolean"
    assert "confirm" in props["include_bandwidth"]["description"].lower()
    for name in (*GROUPS["history"], *SAVED):  # ห้ามโมเดลส่ง store / on_step เข้ามาเอง
        assert {"store", "on_step"}.isdisjoint(SCHEMAS[name]["function"]["parameters"]["properties"])


def test_lookup_concept_is_in_core_with_a_short_question():
    from nta.tools.knowledge.lookup import QUESTION_MAX

    assert "lookup_concept" in GROUPS["core"]  # คำถามความรู้มาได้ตั้งแต่ข้อความแรก
    props = SCHEMAS["lookup_concept"]["function"]["parameters"]["properties"]
    assert set(props) == {"question"}  # โมเดลเลือกโฟลเดอร์ kb เองไม่ได้
    assert props["question"]["maxLength"] == QUESTION_MAX
