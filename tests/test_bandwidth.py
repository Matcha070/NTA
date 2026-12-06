"""เทส bandwidth_test — ใช้ server ปลอม (MockTransport) ไม่แตะเน็ตจริง ไม่เปลือง data

คิดเลขมือ: 12,500,000 byte ใน 10 วิ = 1,250,000 byte/วิ × 8 = 10,000,000 bit/วิ = 10 Mbps
"""

import httpx
import pytest

from nta.tools.performance import bandwidth as bw
from nta.tools.performance.bandwidth import bandwidth_test, measure, summarize_bandwidth

FAKE_PUBLIC_IP = "203.0.113.99"


def phase(mbps=None, seconds=10, error=None, colo="BKK", capped=False):
    """ผลวัด 1 ทิศ — ใส่ความเร็วที่ต้องการ แล้วแปลงกลับเป็น byte"""
    nbytes = int(mbps * 1_000_000 / 8 * seconds) if mbps else 0
    return {"bytes": nbytes, "seconds": seconds, "error": error, "colo": colo, "capped": capped}


# ---------- summarize ----------
def test_mbps_math():
    r = summarize_bandwidth(
        {"bytes": 12_500_000, "seconds": 10, "error": None, "colo": "BKK", "capped": False},
        phase(5),
    )
    assert r.data["down_mbps"] == 10
    assert r.data["up_mbps"] == 5
    assert r.tool == "bandwidth_test"


def test_fast_line_is_pass_and_shows_mb_per_s():
    r = summarize_bandwidth(phase(240), phase(48))
    assert r.status == "pass"
    assert "↓ 240 Mbps" in r.summary
    assert "30 MB/s" in r.summary  # 240 / 8
    assert "BKK" in r.summary
    assert "4K" in r.summary


def test_data_used_is_reported():
    r = summarize_bandwidth(phase(80), phase(16))  # 100 MB + 20 MB
    assert r.data["data_used_mb"] == 120
    assert "120 MB" in r.summary


def test_slow_download_is_warn():
    r = summarize_bandwidth(phase(6), phase(5))
    assert r.status == "warn"
    assert "ช้า" in r.summary


def test_slow_upload_is_warn():
    r = summarize_bandwidth(phase(200), phase(1))
    assert r.status == "warn"
    assert "upload" in r.summary


def test_no_download_is_fail():
    r = summarize_bandwidth(phase(error="ConnectError"), phase(error="ConnectError"))
    assert r.status == "fail"
    assert "speed test server" in r.summary


def test_upload_failed_but_download_ok_is_warn():
    r = summarize_bandwidth(phase(100), phase(error="ReadTimeout"))
    assert r.status == "warn"
    assert r.data["up_mbps"] is None


def test_capped_is_noted():
    r = summarize_bandwidth(phase(900, seconds=2.2, capped=True), phase(50))
    assert "เพดาน" in r.summary


@pytest.mark.parametrize(("down_cap", "up_cap", "arrow", "mb"), [
    (True, False, "↓", "250 MB"),
    (False, True, "↑", "50 MB"),  # eval: upload เร็วมากชนเพดาน · AI อ่านเป็น data cap ของ ISP
])
def test_cap_note_says_which_direction_and_that_it_is_ntas_own_limit(down_cap, up_cap, arrow, mb):
    r = summarize_bandwidth(phase(1.6, capped=down_cap), phase(1000, seconds=0.4, capped=up_cap))
    note = r.summary.split("ℹ️")[1]
    assert arrow in note and mb in note
    assert "NTA" in note and "ไม่ใช่ ISP" in note


# ---------- measure (server ปลอม) ----------
@pytest.fixture
def small(monkeypatch):
    """ย่อทุกอย่างให้เล็ก เทสจบในเสี้ยววินาที"""
    monkeypatch.setattr(bw, "DOWN_CHUNK", 50_000)
    monkeypatch.setattr(bw, "UP_CHUNK", 20_000)
    monkeypatch.setattr(bw, "DOWN_CAP_BYTES", 400_000)
    monkeypatch.setattr(bw, "UP_CAP_BYTES", 100_000)
    monkeypatch.setattr(bw, "PHASE_S", 2)


def fake_server(uploads=None):
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"cf-ray": "8f00aa11bb22cc33-BKK", "cf-meta-ip": FAKE_PUBLIC_IP}
        if request.url.path == "/__down":
            size = int(request.url.params["bytes"])
            return httpx.Response(200, content=b"\0" * size, headers=headers)
        if request.url.path == "/__up":
            if uploads is not None:
                uploads.append(len(request.content))
            return httpx.Response(200, headers=headers)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_download_stops_at_cap_and_reads_server_location(small):
    result = measure("down", transport=fake_server())
    assert result["error"] is None
    assert result["capped"] is True
    assert 400_000 <= result["bytes"] <= 400_000 + bw.STREAMS * 50_000
    assert result["colo"] == "BKK"


def test_upload_counts_posted_bytes(small):
    uploads = []
    result = measure("up", transport=fake_server(uploads))
    assert result["bytes"] == sum(uploads)
    assert all(n == 20_000 for n in uploads)
    assert result["capped"] is True


def test_upload_never_goes_over_the_promised_cap(small, monkeypatch):
    # ผลจริงครั้งแรก: บอกผู้ใช้ ≤ 50 MB แต่ใช้ 56 MB — 4 เส้นเริ่มส่งพร้อมกันก่อนจะนับ
    monkeypatch.setattr(bw, "UP_CHUNK", 30_000)  # 100,000 ÷ 30,000 ไม่ลงตัว
    uploads = []
    result = measure("up", transport=fake_server(uploads))
    assert sum(uploads) <= bw.UP_CAP_BYTES
    assert result["bytes"] == 90_000  # 3 ก้อน — ก้อนที่ 4 จะเกินเพดาน จึงไม่ส่ง
    assert result["capped"] is True


def test_unreachable_server_is_error(small):
    def handler(request):
        raise httpx.ConnectError("no route")

    result = measure("down", transport=httpx.MockTransport(handler))
    assert result["bytes"] == 0
    assert result["error"] == "ConnectError"


def test_public_ip_header_is_never_kept(small, monkeypatch):
    monkeypatch.setattr(bw, "_transport", lambda: fake_server())
    r = bandwidth_test()
    assert r.status in ("pass", "warn")
    assert FAKE_PUBLIC_IP not in r.model_dump_json()


# ---------- ที่อยู่ speed server (lab ตั้ง NTA_SPEED_URL ไปที่ server ของตัวเอง) ----------
def test_speed_url_defaults_to_cloudflare():
    assert bw.speed_base_url({}) == "https://speed.cloudflare.com"


def test_speed_url_from_env_without_trailing_slash():
    assert bw.speed_base_url({"NTA_SPEED_URL": "https://speed.lab.test/"}) == "https://speed.lab.test"


@pytest.mark.parametrize("bad", ["http://speed.lab.test", "speed.lab.test", "https://", ""])
def test_speed_url_must_be_https_or_default_is_used(bad):
    assert bw.speed_base_url({"NTA_SPEED_URL": bad}) == "https://speed.cloudflare.com"
