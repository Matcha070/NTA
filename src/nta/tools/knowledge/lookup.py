"""lookup_concept — ห่อ kb.search เป็น ToolResult ให้ agent ค้นคลังความรู้ก่อนตอบ (RAG แบบเล็กสุด)

แนวคิด:
- สอบแบบเปิดหนังสือ: โมเดลเล็กจำความรู้ไม่แม่น → ให้หยิบหน้า kb ที่เกี่ยวข้องมาอ่านก่อนตอบ
- context จำกัด: หน้าอันดับ 1 ส่งเต็ม ส่วนอันดับ 2–3 ส่งแค่ชื่อ + สรุป (อยากได้เต็ม = ค้นซ้ำด้วยชื่อหน้า)
- ตัวเลขเกณฑ์ใน kb อยู่ในผล tool → fact_check ยอมรับเมื่อโมเดลยกมาตอบ
- ไม่แตะ network ไม่แก้ระบบ — อ่านไฟล์ใน docs/kb อย่างเดียว
"""

import time
from pathlib import Path

from nta import kb
from nta.models import ToolResult

QUESTION_MAX = 200


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def lookup_concept(question: str, kb_dir: Path = kb.KB_DIR) -> ToolResult:
    """หาหน้า kb ที่ตรงกับคำถาม 1–3 หน้า"""
    t0 = time.perf_counter()
    tool = "lookup_concept"
    if not isinstance(question, str) or not question.strip() or len(question) > QUESTION_MAX:
        return ToolResult(tool=tool, status="error", duration_ms=_ms(t0),
                          summary=f"question ต้องเป็นข้อความ 1–{QUESTION_MAX} ตัวอักษร")
    try:
        found = kb.search(question, kb.load(kb_dir))
    except kb.KbFormatError as e:
        return ToolResult(tool=tool, status="error", summary=f"หน้า kb ผิดรูปแบบ: {e}",
                          duration_ms=_ms(t0))
    if not found:
        return ToolResult(tool=tool, status="fail", data={"pages": []}, duration_ms=_ms(t0),
                          summary="ไม่มีหน้าในคลังความรู้ที่ตรงกับคำถามนี้ — ถ้าตอบจากความรู้ทั่วไป "
                                  "ให้บอกผู้ใช้ว่าไม่ได้มาจากคลังความรู้ของ NTA")
    pages = [{"slug": p.slug, "title": p.title, "summary": p.summary} for p in found]
    pages[0]["body"] = found[0].body
    return ToolResult(tool=tool, status="pass", data={"pages": pages}, duration_ms=_ms(t0),
                      summary=f"เจอ {len(pages)} หน้า: " + " · ".join(p.title for p in found))
