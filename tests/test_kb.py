"""kb.py: อ่านหน้า docs/kb/*.md และค้นหน้าที่ตรงกับคำถาม (RAG แบบเล็กสุด ไม่มี embedding)."""

import pytest

from nta import kb


@pytest.fixture(scope="module")
def pages():
    return kb.load()


def slugs(results):
    return [p.slug for p in results]


def write(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")


# ---------- อ่านหน้า ----------

def test_real_kb_pages_load(pages):
    assert {"latency", "jitter", "packet-loss", "nat-type"} <= {p.slug for p in pages}


def test_kb_has_20_to_30_pages(pages):
    assert 20 <= len(pages) <= 30  # plan Phase 5


def test_pages_are_short():
    # โมเดลเล็ก context จำกัด และหน้าอันดับ 1 ถูกส่งไปทั้งหน้า (README: ~25 บรรทัด)
    for path in kb.KB_DIR.glob("*.md"):
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 28, path.name


def test_readme_is_not_a_page(pages):
    assert "readme" not in {p.slug.lower() for p in pages}


def test_page_fields_are_parsed(pages):
    jitter = next(p for p in pages if p.slug == "jitter")
    assert jitter.title == "Jitter"
    assert "ปิงไม่นิ่ง" in jitter.keywords
    assert jitter.summary.startswith("ความไม่สม่ำเสมอ")
    assert "## เปรียบเทียบ" in jitter.body
    assert "คำค้น:" not in jitter.body  # body = เนื้อหาหลังหัว ไม่ซ้ำบรรทัดคำค้น


def test_keywords_are_lowercase_and_trimmed(tmp_path):
    write(tmp_path, "x.md", "# X\nคำค้น:  Foo Bar ,ปิง,  \nสรุป: s\n")
    assert kb.load(tmp_path)[0].keywords == ("foo bar", "ปิง")


@pytest.mark.parametrize("text", [
    "คำค้น: a\nสรุป: s\n",            # ไม่มี # title
    "# X\nสรุป: s\n",                 # ไม่มีคำค้น
    "# X\nคำค้น: a\n",                # ไม่มีสรุป
    "# X\nคำค้น:  ,  \nสรุป: s\n",    # คำค้นว่าง
])
def test_bad_page_names_the_file(tmp_path, text):
    write(tmp_path, "broken.md", text)
    with pytest.raises(kb.KbFormatError, match="broken.md"):
        kb.load(tmp_path)


def test_pages_load_in_a_stable_order(tmp_path):
    for name in ("b.md", "a.md"):
        write(tmp_path, name, f"# {name}\nคำค้น: k\nสรุป: s\n")
    assert slugs(kb.load(tmp_path)) == ["a", "b"]


# ---------- ค้น ----------

def test_thai_question_without_spaces_finds_packet_loss(pages):
    assert slugs(kb.search("ทำไมเล่นเกมแล้ววาร์ป", pages))[0] == "packet-loss"


def test_longer_match_ranks_first(pages):
    # "ปิงไม่นิ่ง" ตรง jitter ยาวกว่า "ปิง" ที่ตรง latency
    found = slugs(kb.search("ปิงไม่นิ่งเลย", pages))
    assert found[0] == "jitter"
    assert "latency" in found


def test_one_specific_keyword_beats_two_short_ones(tmp_path):
    write(tmp_path, "long.md", "# L\nคำค้น: ปิงไม่นิ่ง\nสรุป: s\n")
    write(tmp_path, "short.md", "# S\nคำค้น: ปิง, ไม่\nสรุป: s\n")
    assert slugs(kb.search("ปิงไม่นิ่ง", kb.load(tmp_path))) == ["long", "short"]


def test_english_keyword_is_case_insensitive(pages):
    assert slugs(kb.search("NAT type คืออะไร", pages))[0] == "nat-type"


def test_english_keyword_glued_to_thai_still_matches(pages):
    # คนไทยมักพิมพ์อังกฤษติดไทย ไม่เว้นวรรค
    assert slugs(kb.search("ทำไมNATเข้มงวด", pages))[0] == "nat-type"


def test_english_keyword_needs_whole_word(pages):
    # "ms" ไม่ควรตรงกับ "items", "nat" ไม่ควรตรงกับ "natural"
    assert kb.search("my items look natural", pages) == []


def test_segments_page_uses_thresholds_from_config():
    """เปลี่ยนเกณฑ์ใน config.py แล้วลืมแก้ kb = AI ตอบตัวเลขเก่า"""
    from pathlib import Path

    from nta.config import THRESHOLDS as T

    text = (Path(__file__).parent.parent / "docs" / "kb" / "segments.md").read_text(encoding="utf-8")
    assert f"เกิน {T.router_warn_ms:g} ms" in text
    assert f"jitter เกิน {T.router_jitter_warn_ms:g} ms" in text
    assert f"เกิน {T.isp_warn_ms:g} ms" in text


def test_no_match_returns_empty(pages):
    assert kb.search("วันนี้กินข้าวอะไรดี", pages) == []
    assert kb.search("   ", pages) == []


def test_ties_are_sorted_by_slug(tmp_path):
    for name in ("b.md", "a.md"):
        write(tmp_path, name, f"# {name}\nคำค้น: ปิง\nสรุป: s\n")
    assert slugs(kb.search("ปิง", kb.load(tmp_path))) == ["a", "b"]


@pytest.mark.parametrize("limit, most", [(1, 1), (2, 2), (10, 3), (0, 1)])
def test_limit_is_kept_between_1_and_3(tmp_path, limit, most):
    for i in range(5):
        write(tmp_path, f"p{i}.md", f"# P{i}\nคำค้น: ปิง\nสรุป: s\n")
    assert len(kb.search("ปิง", kb.load(tmp_path), limit=limit)) == most


def test_pages_do_not_name_tools(pages):
    # ลองจริง: หน้า kb มี ping_host / stun_nat_check → โมเดลลอกไปบอกผู้ใช้ (ผู้ใช้เรียกเองไม่ได้)
    # ยกเว้นชื่อที่เป็นคำทั่วไปด้วย (traceroute = ชื่อคำสั่งที่คนพิมพ์เองได้) → ตรวจเฉพาะชื่อแบบโค้ดที่มี _
    from nta.agent.tool_schemas import SCHEMAS

    code_names = [n for n in SCHEMAS if "_" in n]
    assert "ping_host" in code_names
    for p in pages:
        text = f"{p.title}\n{p.summary}\n{p.body}"
        assert not [n for n in code_names if n in text], p.slug


# คำถามแบบที่คนพิมพ์จริง → หน้าที่ควรได้อันดับ 1 (กันหน้าใหม่มาแย่งอันดับ)
@pytest.mark.parametrize("question, top", [
    ("ปิงคืออะไร", "latency"),
    ("ทำไมเล่น valorant แล้วปิงขึ้นๆลงๆ", "jitter"),
    ("เสียงใน discord ขาดๆ", "jitter"),
    ("เน็ตหลุดบ่อยมาก", "packet-loss"),
    ("ศัตรูวาร์ปไปมา", "packet-loss"),
    ("เกมบอก NAT Strict แก้ยังไง", "nat-type"),
    ("ต่อเพื่อนไม่ได้ในเกม", "nat-type"),
    ("DNS คืออะไร", "dns"),
    ("เปิดเว็บแรกๆ ช้ามาก", "dns"),
    ("ความเร็วเน็ตกี่ mbps ถึงพอ", "bandwidth"),
    ("มีคนดู youtube แล้วปิงพุ่ง", "bufferbloat"),
    ("IP address คืออะไร", "ip-address"),
    ("default gateway คืออะไร", "gateway"),
    ("ได้ IP 169.254 แปลว่าอะไร", "dhcp"),
    ("ping ไม่ผ่านแปลว่าเว็บล่มไหม", "icmp"),
    ("port 443 คืออะไร", "port"),
    ("TCP กับ UDP ต่างกันยังไง", "tcp-udp"),
    ("CGNAT คืออะไร", "cgnat"),
    ("ต้อง login ก่อนใช้ wifi หอ", "captive-portal"),
    ("เว็บขึ้นว่าใบรับรองหมดอายุ", "tls-https"),
    ("เว็บขึ้น error 500", "http-status"),
    ("traceroute อ่านยังไง", "traceroute"),
    ("สัญญาณ wifi -75 dBm แย่ไหม", "wifi-signal"),
    ("2.4GHz กับ 5GHz ต่างกันยังไง", "wifi-band"),
    ("ช่วง A ช่วง B หมายถึงอะไร", "segments"),
    ("ทำไมเน็ตหอช้าตอนกลางคืน", "shared-network"),
    ("connection refused กับ timeout ต่างกันยังไง", "timeout-refused"),
    ("subnet /24 คืออะไร", "subnet"),
    ("p95 คืออะไร", "percentile"),
    ("หอจำกัดความเร็ว", "qos"),
    ("เทียบเน็ต 2 ที่ยังไงให้แฟร์", "compare-fairly"),
    ("เข้าเว็บไม่ได้เลย", "bottom-up"),
])
def test_real_questions_find_the_right_page(pages, question, top):
    assert slugs(kb.search(question, pages))[0] == top


def test_search_loads_the_real_kb_by_default():
    assert slugs(kb.search("วาร์ป"))[0] == "packet-loss"
