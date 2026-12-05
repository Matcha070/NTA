"""fact_check — ตัวเลขในคำตอบของ AI ต้องหาเจอในหลักฐาน (ผล tool หรือสิ่งที่ผู้ใช้พิมพ์เอง)

แนวคิด:
- system prompt สั่งว่า "ห้ามแต่งตัวเลข" แต่โมเดลเล็กไม่ทำตามทุกครั้ง → ตรวจซ้ำด้วยโค้ด (ครูตรวจการบ้าน)
- ผ่อนปรน: ปัดเศษได้ (47.6 → 48), ไม่สนเครื่องหมายลบ (-64 dBm), ข้ามเลข 0–10 (เลขข้อ, 4/4)
  และไม่นับ IP address / ชื่อที่มีตัวเลขปน (qwen3, h264)
- หาไม่เจอ ≠ ผิดแน่ๆ: อาจเป็นเกณฑ์ทั่วไป เช่น "เกมควรต่ำกว่า 100 ms" → แค่ติดป้ายให้ผู้ใช้รู้
"""

import re

IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
IPV6 = re.compile(r"\b[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,}\b")
# ไม่ติดตัวอักษร/จุดด้านหน้า (กัน qwen3, llama3.1) · คำตอบอาจมี 1,470 แต่ JSON ไม่มี
IN_ANSWER = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?")
IN_EVIDENCE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
SMALL = 10  # เลขจำนวนเต็ม 0–10 ไม่ตรวจ


def _evidence_pool(sources: list[str]) -> set[float]:
    return {float(m) for text in sources for m in IN_EVIDENCE.findall(text)}


def _found(value: float, pool: set[float]) -> bool:
    """เจอตรงตัว หรือเป็นค่าที่ปัดมาจากหลักฐาน (จำนวนเต็ม / ทศนิยม 1 ตำแหน่ง)"""
    return any(value in (b, round(b), round(b, 1)) for b in pool)


def unverified_numbers(answer: str, sources: list[str]) -> list[str]:
    """ตัวเลขในคำตอบที่หาไม่เจอในหลักฐาน (ตามลำดับที่เจอ ไม่ซ้ำ)"""
    text = IPV6.sub(" ", IPV4.sub(" ", answer))
    pool = _evidence_pool(sources)
    missing: list[str] = []
    for raw in IN_ANSWER.findall(text):
        value = float(raw.replace(",", ""))
        if value.is_integer() and value <= SMALL:
            continue
        if not _found(value, pool) and raw not in missing:
            missing.append(raw)
    return missing
