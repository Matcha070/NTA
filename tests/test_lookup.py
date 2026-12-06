"""lookup_concept: ห่อ kb.search เป็น ToolResult ให้ agent ค้นคลังความรู้ก่อนตอบคำถามความรู้."""

import pytest

from nta.tools.knowledge.lookup import QUESTION_MAX, lookup_concept


def write(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")


def test_finds_the_page_and_sends_it_in_full():
    r = lookup_concept("ทำไมเล่นเกมแล้ววาร์ป")
    assert r.tool == "lookup_concept"
    assert r.status == "pass"
    top = r.data["pages"][0]
    assert top["slug"] == "packet-loss"
    assert top["title"] == "Packet loss"
    assert "UDP" in top["body"]  # เนื้อหาเต็มของหน้าอันดับ 1
    assert "Packet loss" in r.summary


def test_only_the_best_page_is_sent_in_full():
    # context ของโมเดลเล็กจำกัด: อันดับ 2–3 ส่งแค่ชื่อ + สรุป
    r = lookup_concept("jitter กับ latency ต่างกันยังไง")
    pages = r.data["pages"]
    assert len(pages) == 2
    assert "body" in pages[0]
    assert "body" not in pages[1]
    assert pages[1]["summary"]


def test_kb_numbers_reach_the_model():
    # เกณฑ์ใน kb ต้องอยู่ในผล tool → fact_check ยอมรับเมื่อโมเดลยกมาตอบ
    r = lookup_concept("ปิงสูงแค่ไหนถึงเรียกว่าแย่")
    assert "150 ms" in r.data["pages"][0]["body"]


def test_no_page_is_a_fail_that_says_so():
    r = lookup_concept("วันนี้กินข้าวอะไรดี")
    assert r.status == "fail"
    assert r.data["pages"] == []
    assert "ไม่มี" in r.summary


@pytest.mark.parametrize("question", ["", "   ", None, 42, "ก" * (QUESTION_MAX + 1)])
def test_bad_question_is_an_error(question):
    r = lookup_concept(question)
    assert r.status == "error"
    assert r.data == {}


def test_broken_kb_page_is_an_error_not_a_crash(tmp_path):
    write(tmp_path, "broken.md", "# X\nสรุป: s\n")
    r = lookup_concept("ปิง", kb_dir=tmp_path)
    assert r.status == "error"
    assert "broken.md" in r.summary


def test_uses_the_given_kb_dir(tmp_path):
    write(tmp_path, "mine.md", "# Mine\nคำค้น: ปิง\nสรุป: s\nเนื้อหา")
    r = lookup_concept("ปิง", kb_dir=tmp_path)
    assert [p["slug"] for p in r.data["pages"]] == ["mine"]
