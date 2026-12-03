"""เทส public_ip_info — ใช้ server ปลอม (MockTransport) ไม่ส่ง IP จริงออกไปไหน"""

import httpx

from nta.tools.nat import public_ip as mod
from nta.tools.nat.public_ip import parse_org, public_ip_info, summarize_public_ip

IP = "198.51.100.23"  # IP ตัวอย่างสำหรับเอกสาร (RFC 5737)
SAMPLE = {
    "ip": IP,
    "hostname": "host-23.example.net",
    "city": "Bangkok",
    "region": "Bangkok",
    "country": "TH",
    "loc": "13.7500,100.5167",
    "postal": "10200",
    "org": "AS64500 Example Broadband Co., Ltd.",
    "timezone": "Asia/Bangkok",
}


def serve(status=200, json=None, text=None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.scheme == "https"  # ห้ามส่งแบบไม่เข้ารหัส
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=json if json is not None else SAMPLE)

    return httpx.MockTransport(handler)


# ---------- parse ----------
def test_parse_org_splits_asn_and_name():
    assert parse_org("AS64500 Example Broadband Co., Ltd.") == ("AS64500", "Example Broadband Co., Ltd.")


def test_parse_org_without_asn():
    assert parse_org("Some Org") == (None, "Some Org")
    assert parse_org(None) == (None, None)


# ---------- summarize ----------
def test_summary_names_isp_and_asn():
    r = summarize_public_ip(SAMPLE)
    assert r.status == "pass"
    assert r.tool == "public_ip_info"
    assert r.data["ip"] == IP
    assert r.data["asn"] == "AS64500"
    assert r.data["isp"] == "Example Broadband Co., Ltd."
    assert "Example Broadband" in r.summary
    assert "AS64500" in r.summary
    assert "โดยประมาณ" in r.summary  # ตำแหน่งจาก IP ไม่แม่น


def test_precise_location_is_never_kept():
    dumped = summarize_public_ip(SAMPLE).model_dump_json()
    assert "13.75" not in dumped  # พิกัด
    assert "10200" not in dumped  # รหัสไปรษณีย์


def test_missing_org_still_passes_with_ip():
    r = summarize_public_ip({"ip": IP, "country": "TH"})
    assert r.status == "pass"
    assert r.data["isp"] is None


# ---------- public_ip_info (I/O) ----------
def test_end_to_end_with_fake_server(monkeypatch):
    monkeypatch.setattr(mod, "_transport", lambda: serve())
    r = public_ip_info()
    assert r.status == "pass"
    assert r.data["asn"] == "AS64500"


def test_rate_limited(monkeypatch):
    monkeypatch.setattr(mod, "_transport", lambda: serve(status=429, json={"error": "rate"}))
    r = public_ip_info()
    assert r.status == "fail"
    assert "จำกัดจำนวนครั้ง" in r.summary


def test_not_json(monkeypatch):
    monkeypatch.setattr(mod, "_transport", lambda: serve(text="<html>login</html>"))
    r = public_ip_info()
    assert r.status == "fail"
    assert "captive portal" in r.summary


def test_answer_without_valid_ip_is_fail(monkeypatch):
    monkeypatch.setattr(mod, "_transport", lambda: serve(json={"ip": "not-an-ip"}))
    assert public_ip_info().status == "fail"


def test_unreachable(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(mod, "_transport", lambda: httpx.MockTransport(handler))
    r = public_ip_info()
    assert r.status == "fail"
    assert "ConnectError" in r.summary
