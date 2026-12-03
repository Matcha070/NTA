"""เทส captive_portal_check — ใช้ server ปลอม (httpx.MockTransport) แทน Wi-Fi หอ/ร้านกาแฟจริง"""

import httpx
import pytest

from nta.tools.connectivity import captive_portal as cp
from nta.tools.connectivity.captive_portal import (
    PROBES,
    captive_portal_check,
    probe,
    summarize_captive,
)

GOOGLE = PROBES[0]  # http://connectivitycheck.gstatic.com/generate_204 → 204 ว่าง
MICROSOFT = PROBES[1]  # http://www.msftconnecttest.com/connecttest.txt → 200 "Microsoft Connect Test"


def server(handler):
    return httpx.MockTransport(handler)


# ---------- probe ----------
def test_probe_ok_google():
    r = probe(GOOGLE, 5, server(lambda req: httpx.Response(204)))
    assert r["verdict"] == "ok"
    assert r["status"] == 204


def test_probe_ok_microsoft():
    r = probe(MICROSOFT, 5, server(lambda req: httpx.Response(200, text="Microsoft Connect Test")))
    assert r["verdict"] == "ok"


def test_probe_redirect_is_not_followed():
    calls = []

    def portal(req):
        calls.append(str(req.url))
        return httpx.Response(302, headers={"Location": "http://192.168.1.1/login?x=1"})

    r = probe(GOOGLE, 5, server(portal))
    assert r["verdict"] == "redirect"
    assert r["location"] == "http://192.168.1.1/login?x=1"
    assert len(calls) == 1  # ไม่ตามไปหน้า login จริง


def test_probe_replaced_content():
    login_page = "<html><body>Please log in to Dorm Wi-Fi</body></html>"
    r = probe(GOOGLE, 5, server(lambda req: httpx.Response(200, text=login_page)))
    assert r["verdict"] == "modified"
    assert r["status"] == 200


def test_probe_timeout():
    def slow(req):
        raise httpx.ConnectTimeout("timed out", request=req)

    r = probe(GOOGLE, 5, server(slow))
    assert r["verdict"] == "error"
    assert r["error"] == "timeout"


def test_probe_connect_error():
    def down(req):
        raise httpx.ConnectError("Name or service not known", request=req)

    r = probe(GOOGLE, 5, server(down))
    assert r["verdict"] == "error"
    assert "Name or service not known" in r["error"]


# ---------- summarize ----------
def p(verdict, **extra):
    return {"name": "x", "url": "http://x/", "verdict": verdict, **extra}


def test_all_ok_is_pass():
    r = summarize_captive([p("ok"), p("ok")])
    assert r.status == "pass"
    assert r.tool == "captive_portal_check"
    assert r.data["captive"] is False


def test_all_intercepted_is_fail_with_portal_host():
    r = summarize_captive(
        [p("redirect", location="http://login.dorm.example/?u=1"), p("modified", status=200)]
    )
    assert r.status == "fail"
    assert r.data["captive"] is True
    assert r.data["portal"] == "http://login.dorm.example/?u=1"
    assert "login.dorm.example" in r.summary


def test_some_intercepted_is_warn():
    r = summarize_captive([p("ok"), p("modified", status=200)])
    assert r.status == "warn"
    assert "proxy" in r.summary


def test_all_errors_is_fail_but_not_captive():
    r = summarize_captive([p("error", error="timeout"), p("error", error="timeout")])
    assert r.status == "fail"
    assert r.data["captive"] is False
    assert "ไม่เห็นอาการ captive portal" in r.summary


def test_ok_plus_error_is_pass_with_note():
    r = summarize_captive([p("ok"), p("error", error="timeout")])
    assert r.status == "pass"
    assert "1 ที่" in r.summary


# ---------- captive_portal_check (ไม่ออกเน็ตจริง) ----------
def test_check_runs_every_probe(monkeypatch):
    seen = []

    def fake_probe(spec, timeout, transport=None):
        seen.append(spec["url"])
        return {"name": spec["name"], "url": spec["url"], "verdict": "ok", "status": 204}

    monkeypatch.setattr(cp, "probe", fake_probe)
    r = captive_portal_check()
    assert sorted(seen) == sorted(s["url"] for s in PROBES)
    assert r.status == "pass"


def test_probes_use_plain_http():
    # HTTPS ถูกดักโดยไม่ทำ cert เสียไม่ได้ → ต้องตรวจด้วย HTTP ธรรมดา
    assert all(s["url"].startswith("http://") for s in PROBES)


@pytest.mark.parametrize("timeout", [0, 31])
def test_timeout_limit(timeout):
    assert captive_portal_check(timeout=timeout).status == "error"
