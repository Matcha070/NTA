"""เทส export.py — บันทึกแชทเป็น Markdown (ฉบับเต็ม / ฉบับแชร์ที่บังข้อมูลส่วนตัว)

ค่าในเทสเป็นของปลอมทั้งหมด (IP ช่วงตัวอย่างตาม RFC 5737/3849, ชื่อ Wi-Fi สมมติ)
"""

from datetime import datetime

from nta.export import redact, save_chat, to_markdown
from nta.models import InvestigationPlan, PlanStep, Report

WHEN = datetime(2026, 12, 5, 14, 30)
REPORT = Report(
    title="Wi-Fi อ่อนที่ DemoNet-5G",
    findings=["IP 192.168.1.10 ping 1.1.1.1 avg 5.2 ms"],
    likely_cause="อยู่ไกล router",
    confidence="high",
    recommendations=["ขยับเข้าใกล้ router"],
    beginner_explanation="ยิ่งไกลสัญญาณยิ่งอ่อน",
)
PLAN = InvestigationPlan(understood_as="เน็ตช้า", steps=[
    PlanStep(step=1, action="wifi_info", purpose="ดูสัญญาณ"),
    PlanStep(step=2, action="ping_host", purpose="ดูว่าออกเน็ตได้"),
])
TRANSCRIPT = [
    {"kind": "user", "text": "เน็ตช้า ผมต่อ DemoNet-5G อยู่"},
    {"kind": "plan", "plan": PLAN, "revised": False},
    {"kind": "tool", "name": "wifi_info", "args": {}, "status": "pass",
     "summary": "DemoNet-5G -60 dBm", "data": {"ssid": "DemoNet-5G"}},
    {"kind": "tool", "name": "ping_host", "args": {"target": "1.1.1.1"}, "status": "pass",
     "summary": "avg 5.2 ms", "data": {"ip": "1.1.1.1"}},
    {"kind": "tool", "name": "bandwidth_test", "args": {}, "status": "skipped",
     "summary": "ผู้ใช้ไม่อนุญาตให้วัด", "data": {}},
    {"kind": "report", "report": REPORT},
    {"kind": "nta", "text": "สรุปอยู่ในการ์ดครับ"},
]


def test_full_markdown_has_everything_the_user_saw():
    md = to_markdown(TRANSCRIPT, model="qwen3:8b", when=WHEN)
    assert md.startswith("# NTA")
    assert "2026-12-05 14:30" in md and "qwen3:8b" in md
    for text in ("**คุณ:** เน็ตช้า", "📋 **แผน:** เน็ตช้า", "1. `wifi_info` — ดูสัญญาณ",
                 "`ping_host(target=1.1.1.1)`", "avg 5.2 ms", "⏭️", "### 🧾 Wi-Fi อ่อน",
                 "- IP 192.168.1.10 ping", "**ความมั่นใจ:** สูง", "1. ขยับเข้าใกล้ router",
                 "**NTA:** สรุปอยู่ในการ์ดครับ", "DemoNet-5G"):
        assert text in md, text
    assert "ส่วนตัว" in md  # เตือนว่าฉบับนี้มีข้อมูลจริง


def test_share_copy_hides_private_values_everywhere():
    md = to_markdown(TRANSCRIPT, model="qwen3:8b", when=WHEN, share=True)
    assert "DemoNet-5G" not in md and "[SSID]" in md  # ทั้งในคำถาม ผล tool และการ์ด
    assert "192.168.1.10" not in md and "[IP]" in md
    assert "1.1.1.1" in md  # IP สาธารณะที่ทุกคนรู้จัก — บังแล้วอ่านไม่รู้เรื่อง
    assert "แชร์ได้" in md


def test_redact_masks_ips_macs_and_secrets():
    text = ("me 203.0.113.7 gw 10.0.0.1 v6 2001:db8::1 mac AA-BB-CC-DD-EE-FF "
            "dns 8.8.8.8 2606:4700:4700::1111 city Exampleville")
    out = redact(text, secrets={"Exampleville"})
    assert out == ("me [IP] gw [IP] v6 [IPv6] mac [MAC] "
                   "dns 8.8.8.8 2606:4700:4700::1111 city [SECRET]")


def test_redact_leaves_times_and_numbers_alone():
    text = "เวลา 12:30:45 ping 47.6 ms version 1.2"
    assert redact(text, secrets=set()) == text


def test_save_chat_writes_into_the_folder(tmp_path):
    path = save_chat(TRANSCRIPT, model="qwen3:8b", folder=tmp_path / "chats", share=True,
                     when=WHEN)
    assert path.parent == tmp_path / "chats"
    assert path.name == "nta-chat-20261205-143000-share.md"
    assert "[SSID]" in path.read_text(encoding="utf-8")
