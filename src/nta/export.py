"""export — บันทึกแชทเป็นไฟล์ Markdown (/save ใน nta chat)

แนวคิด:
- บันทึกจาก session.transcript = สิ่งที่ผู้ใช้เห็นจริง (คำถาม, 📋 แผน, ⚙️ tool, 🧾 การ์ด, คำตอบ)
- 2 ฉบับ (เหมือนสำเนาบัตรประชาชน: ให้ธนาคารฉบับเต็ม · โพสต์ลงเน็ตต้องคาดเลขก่อน)
  - ส่วนตัว: ข้อมูลจริงครบ ไว้ในเครื่อง / ส่งผู้ดูแลเครือข่ายที่ต้องเห็น IP
  - แชร์ได้: บัง IP, MAC, ชื่อ Wi-Fi, เมือง ฯลฯ — ไว้ใส่ portfolio
- IP สาธารณะที่ทุกคนรู้จัก (1.1.1.1, 8.8.8.8 …) ไม่บัง — ไม่ใช่ข้อมูลส่วนตัว และบังแล้วอ่านไม่รู้เรื่อง
- ไฟล์ลง data/chats/ ซึ่งอยู่ใน .gitignore → ไม่หลุดขึ้น GitHub
"""

import ipaddress
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from nta.agent.fact_check import IPV4, IPV6
from nta.models import Report
from nta.report import CONFIDENCE, ICON

MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")
KNOWN_PUBLIC = {  # DNS สาธารณะที่ NTA ใช้วัด
    "1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9", "149.112.112.112",
    "2606:4700:4700::1111", "2606:4700:4700::1001", "2001:4860:4860::8888",
    "2001:4860:4860::8844",
}
# ค่าใน data ของ tool ที่ระบุตัวผู้ใช้/สถานที่ได้ → ป้ายที่ใช้แทน
SECRET_KEYS = {"ssid": "[SSID]", "hostname": "[SECRET]", "city": "[SECRET]",
               "region": "[SECRET]"}
PRIVATE_NOTE = "ส่วนตัว — มีข้อมูลจริงของเครือข่าย (IP, ชื่อ Wi-Fi) ตรวจก่อนแชร์"
SHARE_NOTE = "แชร์ได้ — บัง IP / MAC / ชื่อ Wi-Fi / ตำแหน่งแล้ว"


# ---------- บังข้อมูลส่วนตัว ----------
def _mask_ip(label: str) -> Callable[[re.Match], str]:
    def mask(m: re.Match) -> str:
        text = m.group()
        try:
            ipaddress.ip_address(text)
        except ValueError:  # หน้าตาคล้าย IP แต่ไม่ใช่ เช่น เวลา 12:30:45
            return text
        return text if text in KNOWN_PUBLIC else label
    return mask


def redact(text: str, secrets: set[str] | dict[str, str]) -> str:
    """บังค่าลับ (เช่น SSID) + MAC + IP ที่ไม่ใช่ DNS สาธารณะ"""
    labels = secrets if isinstance(secrets, dict) else dict.fromkeys(secrets, "[SECRET]")
    for value in sorted(labels, key=len, reverse=True):  # ยาวก่อน กันชื่อซ้อนกัน
        text = text.replace(value, labels[value])
    text = MAC.sub("[MAC]", text)  # ก่อน IPv6 (MAC แบบมี : หน้าตาคล้าย IPv6)
    text = IPV6.sub(_mask_ip("[IPv6]"), text)
    return IPV4.sub(_mask_ip("[IP]"), text)


def _secrets(transcript: list[dict]) -> dict[str, str]:
    found: dict[str, str] = {}
    for e in transcript:
        for key, label in SECRET_KEYS.items():
            value = e.get("data", {}).get(key)
            if isinstance(value, str) and len(value) >= 2:
                found[value] = label
    return found


# ---------- แปลงแต่ละเหตุการณ์เป็น Markdown ----------
def report_markdown(report: Report) -> list[str]:
    lines = [f"### 🧾 {report.title}", "", "**ผลที่พบ**", "",
             *(f"- {f}" for f in report.findings), ""]
    if report.likely_cause:
        lines += [f"**ต้นเหตุที่น่าจะเป็น:** {report.likely_cause}", ""]
    lines += [f"**ความมั่นใจ:** {CONFIDENCE[report.confidence]}", "", "**ควรทำ**", "",
              *(f"{i}. {r}" for i, r in enumerate(report.recommendations, 1)), "",
              f"**อธิบายแบบง่าย:** {report.beginner_explanation}"]
    return lines


def _plan(e: dict) -> list[str]:
    head = "🔄 **ปรับแผน:**" if e["revised"] else "📋 **แผน:**"
    plan = e["plan"]
    return [f"{head} {plan.understood_as}", "",
            *(f"{st.step}. `{st.action}` — {st.purpose}" for st in plan.steps)]


def _tool(e: dict) -> list[str]:
    args = ", ".join(f"{k}={v}" for k, v in e["args"].items())
    return [f"- ⚙️ `{e['name']}({args})` → {ICON.get(e['status'], '')} {e['summary']}"]


RENDER: dict[str, Callable[[dict], list[str]]] = {
    "user": lambda e: [f"**คุณ:** {e['text']}"],
    "nta": lambda e: [f"**NTA:** {e['text']}"],
    "plan": _plan,
    "tool": _tool,
    "report": lambda e: report_markdown(e["report"]),
}


def to_markdown(transcript: list[dict], model: str, when: datetime, share: bool = False) -> str:
    lines = ["# NTA — บันทึกการคุย", "",
             f"- วันที่: {when:%Y-%m-%d %H:%M}", f"- โมเดล: {model}",
             f"- ฉบับ: {SHARE_NOTE if share else PRIVATE_NOTE}", "", "---", ""]
    for e in transcript:
        lines += [*RENDER[e["kind"]](e), ""]
    text = "\n".join(lines)
    return redact(text, _secrets(transcript)) if share else text


def save_chat(transcript: list[dict], model: str, folder: Path, share: bool = False,
              when: datetime | None = None) -> Path:
    """เขียนไฟล์ nta-chat-YYYYmmdd-HHMMSS[-share].md ลงโฟลเดอร์ → path ของไฟล์"""
    when = when or datetime.now()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"nta-chat-{when:%Y%m%d-%H%M%S}{'-share' if share else ''}.md"
    path.write_text(to_markdown(transcript, model, when, share), encoding="utf-8")
    return path
