"""ตั้งค่าร่วมของทุกเทส

auto-diagnose (session.py): ข้อความบอกอาการ เช่น "เน็ตช้า" → รัน rule engine ~20 วิ ก่อนถามโมเดล
เทสส่วนใหญ่ใช้ข้อความแบบนี้เป็นตัวอย่างทั่วไป → ปิดไว้เป็นค่าเริ่มต้น กันเทสวัดเน็ตจริง/ผูกกับฟีเจอร์นี้
เทสที่ทดสอบเรื่องนี้โดยตรงใส่ @pytest.mark.auto_diagnose
"""

import pytest

import nta.agent.session as agent_session


@pytest.fixture(autouse=True)
def _no_auto_diagnose(request, monkeypatch):
    if request.node.get_closest_marker("auto_diagnose") is None:
        monkeypatch.setattr(agent_session, "diagnose_kind", lambda text: None)
