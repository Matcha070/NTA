"""เทส http_check — fetch ใช้ server ปลอม (httpx.MockTransport), summarize ใช้ข้อมูลจำลอง"""

import httpx
import pytest

from nta.tools.connectivity import http
from nta.tools.connectivity.http import fetch, http_check, summarize_http


# ---------- fetch กับ server ปลอม ----------
def transport(handler):
    return httpx.MockTransport(handler)


def test_fetch_follows_redirect():
    def handler(request):
        if request.url.scheme == "http":
            return httpx.Response(301, headers={"Location": "https://example.com/"})
        return httpx.Response(200, headers={"Server": "nginx"})

    r = fetch("http://example.com/", timeout=5, transport=transport(handler))
    assert r["ok"] is True
    assert r["status"] == 200
    assert r["final_url"] == "https://example.com/"
    assert r["redirects"] == [{"status": 301, "url": "http://example.com/"}]
    assert r["server"] == "nginx"


def test_fetch_server_error():
    r = fetch("https://example.com/", 5, transport(lambda req: httpx.Response(503)))
    assert r["ok"] is True  # ได้คำตอบ HTTP กลับมา (แม้จะเป็น error ของ server)
    assert r["status"] == 503


def test_fetch_timeout():
    def handler(request):
        raise httpx.ConnectTimeout("timed out", request=request)

    r = fetch("https://example.com/", 5, transport(handler))
    assert r["ok"] is False
    assert r["error"] == "timeout"


def test_fetch_redirect_loop():
    def handler(request):
        return httpx.Response(302, headers={"Location": str(request.url)})

    r = fetch("https://example.com/", 5, transport(handler))
    assert r["ok"] is False
    assert "redirect" in r["error"]


# ---------- summarize ----------
TLS_OK = {"ok": True, "error": None, "days_left": 60, "issuer": "Sectigo", "version": "TLSv1.3"}


def resp(status, ms=200, redirects=None, final="https://example.com/"):
    return {
        "ok": True,
        "error": None,
        "status": status,
        "time_ms": ms,
        "final_url": final,
        "redirects": redirects or [],
        "server": None,
    }


def test_200_is_pass():
    r = summarize_http("example.com", "https", TLS_OK, resp(200))
    assert r.status == "pass"
    assert r.tool == "http_check"
    assert r.target == "https://example.com/"
    assert "200" in r.summary
    assert r.data["tls"]["days_left"] == 60


def test_redirect_is_reported():
    hop = [{"status": 301, "url": "http://example.com/"}]
    r = summarize_http("example.com", "http", None, resp(200, redirects=hop))
    assert r.status == "pass"
    assert "redirect" in r.summary


def test_5xx_is_fail_and_blames_server():
    r = summarize_http("example.com", "https", TLS_OK, resp(503))
    assert r.status == "fail"
    assert "ฝั่ง server" in r.summary


def test_4xx_is_warn():
    r = summarize_http("example.com", "https", TLS_OK, resp(404))
    assert r.status == "warn"


def test_expired_cert_is_fail():
    tls = {"ok": False, "stage": "tls", "error": "certificate has expired"}
    r = summarize_http("expired.badssl.com", "https", tls, None)
    assert r.status == "fail"
    assert "certificate has expired" in r.summary
    assert "captive portal" in r.summary  # คำใบ้สำหรับ Wi-Fi สาธารณะ


def test_connect_timeout_is_not_blamed_on_cert():
    # เจอจริงกับ badssl.com: ต่อ TCP ไม่ติด = ยังไม่เห็นบัตร ห้ามโทษ certificate
    tls = {"ok": False, "stage": "connect", "error": "timeout"}
    r = summarize_http("self-signed.badssl.com", "https", tls, None)
    assert r.status == "fail"
    assert "certificate" not in r.summary
    assert "timeout" in r.summary
    assert r.data["tls"]["stage"] == "connect"


def test_check_tls_reports_connect_stage(monkeypatch):
    def no_answer(address, timeout):
        raise TimeoutError

    monkeypatch.setattr(http.socket, "create_connection", no_answer)
    assert http.check_tls("example.com", 443, 5) == {
        "ok": False,
        "stage": "connect",
        "error": "timeout",
    }


def test_cert_expiring_soon_is_warn():
    r = summarize_http("example.com", "https", dict(TLS_OK, days_left=5), resp(200))
    assert r.status == "warn"
    assert "หมดอายุ" in r.summary


def test_slow_is_warn():
    r = summarize_http("example.com", "https", TLS_OK, resp(200, ms=4500))
    assert r.status == "warn"
    assert "ช้า" in r.summary


def test_connection_failed_is_fail():
    failed = {"ok": False, "error": "timeout", "time_ms": 5000, "redirects": []}
    r = summarize_http("example.com", "https", TLS_OK, failed)
    assert r.status == "fail"
    assert "timeout" in r.summary


# ---------- http_check: ตรวจ input + ลำดับการทำงาน ----------
@pytest.fixture
def fakes(monkeypatch):
    calls = []
    monkeypatch.setattr(http, "_resolve", lambda host: "93.0.0.1")
    monkeypatch.setattr(
        http, "check_tls", lambda host, port, timeout: calls.append("tls") or TLS_OK
    )
    monkeypatch.setattr(http, "fetch", lambda url, timeout: calls.append(url) or resp(200))
    return calls


def test_https_checks_tls_then_fetches(fakes):
    r = http_check("example.com")
    assert fakes == ["tls", "https://example.com/"]
    assert r.status == "pass"


def test_http_skips_tls(fakes):
    http_check("example.com", scheme="http")
    assert fakes == ["http://example.com/"]


def test_bad_cert_skips_fetch(fakes, monkeypatch):
    monkeypatch.setattr(
        http,
        "check_tls",
        lambda host, port, timeout: {"ok": False, "error": "self-signed certificate"},
    )
    r = http_check("example.com")
    assert r.status == "fail"
    assert fakes == []  # ไม่ขอหน้าเว็บเมื่อบัตรไม่ผ่าน


@pytest.mark.parametrize(
    "target, scheme", [("example.com; rm -rf /", "https"), ("-t", "https"), ("example.com", "ftp")]
)
def test_bad_input_does_nothing(fakes, target, scheme):
    r = http_check(target, scheme=scheme)
    assert r.status == "error"
    assert fakes == []


def test_dns_failure(fakes, monkeypatch):
    def broken(host):
        raise OSError("no such host")

    monkeypatch.setattr(http, "_resolve", broken)
    r = http_check("no-such-name.invalid")
    assert r.status == "fail"
    assert "DNS" in r.summary
    assert fakes == []
