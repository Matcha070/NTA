"""explain.py: ข้อความโหมดอธิบาย (🔍 ทำอะไร / 🤔 ทำไม / 📊 อ่านผลยังไง) ต้องครบทุก tool ที่ผู้ใช้เห็น"""

import pytest

from nta.agent.tool_schemas import SCHEMAS
from nta.config import THRESHOLDS as T
from nta.explain import EXPLAIN

# tool ภายในของ agent: session จัดการเอง ไม่แสดง ⚙️ ให้ผู้ใช้ จึงไม่ต้องอธิบาย
INTERNAL = {"enable_tools", "report_plan", "show_report"}


@pytest.mark.parametrize("name", sorted(set(SCHEMAS) - INTERNAL))
def test_every_visible_tool_is_explained(name):
    info = EXPLAIN.get(name)
    assert info, f"{name} ไม่มีคำอธิบาย — โหมดอธิบายจะเงียบตอนรัน tool นี้"
    assert {"what", "why", "read"} <= set(info)
    assert all(info[k].strip() for k in ("what", "why", "read"))


def test_ping_explanation_uses_the_loss_threshold_from_config():
    # เคยเขียน loss>2% ทั้งที่ config ใช้ 1% → คำอธิบายกับผลวัดพูดขัดกัน
    assert f"loss>{T.loss_warn_pct:g}%" in EXPLAIN["ping_host"]["read"]
