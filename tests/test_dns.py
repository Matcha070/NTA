"""เทส dns_lookup: การตัดสินผลจากคำตอบของ 2 resolver + การตรวจ input (ไม่แตะ network จริง)"""

import pytest

from nta.tools.connectivity import dns_check
from nta.tools.connectivity.dns_check import dns_lookup, summarize_dns


def ok(answers, server="192.168.1.1", ms=20):
    return {"server": server, "ok": True, "answers": answers, "time_ms": ms, "error": None}


def bad(error, server="192.168.1.1", ms=3000):
    return {"server": server, "ok": False, "answers": [], "time_ms": ms, "error": error}


PUBLIC = "1.1.1.1"


def test_both_ok_same_is_pass():
    r = summarize_dns("github.com", "A", ok(["20.0.0.1"]), ok(["20.0.0.1"], PUBLIC))
    assert r.status == "pass"
    assert r.tool == "dns_lookup"
    assert r.target == "github.com"
    assert r.data["system"]["answers"] == ["20.0.0.1"]


def test_different_public_ips_is_still_pass():
    # CDN ตอบคนละเลขเป็นเรื่องปกติ (github.com ได้ 57.x กับ 20.x)
    r = summarize_dns("github.com", "A", ok(["57.155.223.240"]), ok(["20.205.243.166"], PUBLIC))
    assert r.status == "pass"
    assert "CDN" in r.summary


def test_system_broken_public_ok_is_fail():
    r = summarize_dns("github.com", "A", bad("timeout"), ok(["20.0.0.1"], PUBLIC))
    assert r.status == "fail"
    assert "DNS ของเครื่อง" in r.summary


def test_public_blocked_system_ok_is_warn():
    r = summarize_dns("github.com", "A", ok(["20.0.0.1"]), bad("timeout", PUBLIC))
    assert r.status == "warn"
    assert "1.1.1.1" in r.summary


def test_name_does_not_exist():
    r = summarize_dns("githb.com", "A", bad("NXDOMAIN", ms=20), bad("NXDOMAIN", PUBLIC, 15))
    assert r.status == "fail"
    assert "ไม่มีชื่อนี้" in r.summary


def test_public_says_nxdomain_while_system_times_out():
    # เจอจริงบนเครื่อง Matcha: router ไม่ตอบ แต่ 1.1.1.1 ยืนยันว่าไม่มีชื่อนี้
    r = summarize_dns("no-such.com", "A", bad("timeout"), bad("NXDOMAIN", PUBLIC, 50))
    assert r.status == "fail"
    assert "ไม่มีชื่อนี้" in r.summary
    assert "ทั้งสองที่" not in r.summary
    assert "timeout" in r.summary  # ยังต้องบอกว่า DNS ของเครื่องก็มีปัญหา


def test_system_answers_private_but_public_is_real_is_warn():
    # Wi-Fi หอ/ร้านกาแฟที่ต้อง login ก่อน มักตอบทุกชื่อเป็น IP ของหน้า login
    r = summarize_dns("github.com", "A", ok(["10.10.0.1"]), ok(["20.0.0.1"], PUBLIC))
    assert r.status == "warn"
    assert "captive portal" in r.summary


def test_blocked_with_zero_ip_is_warn():
    # DNS ที่กรองเว็บมักตอบ 0.0.0.0
    r = summarize_dns("ads.example.com", "A", ok(["0.0.0.0"]), ok(["93.0.0.1"], PUBLIC))
    assert r.status == "warn"


def test_both_unreachable_is_fail():
    r = summarize_dns("github.com", "A", bad("timeout"), bad("timeout", PUBLIC))
    assert r.status == "fail"
    assert "ทั้งสองที่" in r.summary


def test_slow_system_dns_is_warn():
    r = summarize_dns("github.com", "A", ok(["20.0.0.1"], ms=900), ok(["20.0.0.1"], PUBLIC))
    assert r.status == "warn"
    assert "ช้า" in r.summary


# ---------- dns_lookup: ตรวจ input ก่อนถาม ----------
@pytest.fixture
def fake_query(monkeypatch):
    calls = []

    def query(server, name, record, timeout):
        calls.append((server, name, record))
        return ok(["20.0.0.1"], server or "192.168.1.1")

    monkeypatch.setattr(dns_check, "query", query)
    return calls


def test_queries_system_and_public(fake_query):
    r = dns_lookup("github.com")
    assert r.status == "pass"
    assert sorted(fake_query, key=str) == sorted(
        [(None, "github.com", "A"), ("1.1.1.1", "github.com", "A")], key=str
    )


@pytest.mark.parametrize("target", ["1.1.1.1", "google.com; rm -rf /", ""])
def test_rejects_ip_and_bad_input(fake_query, target):
    r = dns_lookup(target)
    assert r.status == "error"
    assert fake_query == []


def test_rejects_unknown_record_type(fake_query):
    r = dns_lookup("github.com", record="ANY")
    assert r.status == "error"
    assert fake_query == []
