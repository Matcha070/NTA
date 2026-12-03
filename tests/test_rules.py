"""เทส rules/engine.py — quick_diagnose กิ่ง "ต่อไม่ติด" (bottom-up, plan 2.3) ครอบทุกกิ่ง

ใช้ ToolResult ปลอม: เริ่มจากชุดที่ผ่านหมด แล้วแทนทีละตัวให้พังตามกิ่งที่ต้องการเทส
"""

from nta.models import ToolResult
from nta.rules.engine import quick_diagnose

ROUTER = "192.168.1.1"


def res(tool, status="pass", summary="ok", target=None, **data):
    return ToolResult(
        tool=tool, status=status, summary=summary, target=target, data=data, duration_ms=1
    )


def ping(ip, status="pass", summary="ok"):
    return res("ping_host", status, summary, target=ip, ip=ip)


def check_results(**override):
    """ผลของ nta check ที่ผ่านทุกขั้น — override ด้วย key: interfaces, wifi, gateway, ..."""
    base = {
        "interfaces": res("get_interfaces", primary=["Wi-Fi"], apipa=[]),
        "wifi": res("wifi_info", summary="-50 dBm ดีมาก"),
        "gateway": res("get_default_gateway", gateway=ROUTER),
        "ping_router": ping(ROUTER),
        "ping_internet": ping("1.1.1.1"),
        "captive": res("captive_portal_check", captive=False, portal=None),
        "dns": res("dns_lookup", target="google.com",
                   system={"ok": True, "error": None}, public={"ok": True, "error": None}),
        "tcp": res("tcp_port_check", target="google.com:443", state="open"),
        "http": res("http_check", target="google.com",
                    tls={"ok": True}, http={"ok": True, "status": 200}),
    }
    base.update(override)
    return [r for r in base.values() if r is not None]


def fails(report):
    return [f for f in report.findings if f.severity == "fail"]


# ---------- ทุกอย่างปกติ ----------
def test_all_pass():
    r = quick_diagnose(check_results())
    assert r.status == "pass"
    assert r.headline.startswith("✅")
    assert r.findings == []


def test_empty_input():
    r = quick_diagnose([])
    assert r.status == "warn"
    assert "ไม่มีผล" in r.headline


# ---------- [1] IP ----------
def test_apipa_means_dhcp_failed():
    r = quick_diagnose(check_results(
        interfaces=res("get_interfaces", "fail", primary=[], apipa=["Wi-Fi"]),
    ))
    assert r.status == "fail"
    assert "169.254" in r.headline
    assert "DHCP" in r.findings[0].where
    assert r.findings[0].evidence == ["get_interfaces"]


def test_no_ip_at_all():
    r = quick_diagnose(check_results(interfaces=res("get_interfaces", "fail", primary=[], apipa=[])))
    assert r.status == "fail"
    assert "ไม่มี IP" in r.headline


def test_no_gateway():
    r = quick_diagnose(check_results(gateway=res("get_default_gateway", "fail", gateway=None)))
    assert r.status == "fail"
    assert "gateway" in r.headline


# ---------- [2]–[3] router / เน็ตนอกบ้าน ----------
def test_captive_portal_wins_even_if_ping_works():
    r = quick_diagnose(check_results(
        captive=res("captive_portal_check", "fail", captive=True, portal="login.hotel.example"),
    ))
    assert r.status == "fail"
    assert "login" in r.headline
    assert "login.hotel.example" in r.headline


def test_ping_blocked_but_web_works_is_not_a_problem():
    # plan: ping fail ≠ เน็ตล่ม
    r = quick_diagnose(check_results(ping_internet=ping("1.1.1.1", "fail")))
    assert r.status == "pass"
    assert r.findings[0].severity == "info"
    assert "บล็อก ping" in r.findings[0].what


def test_router_and_internet_both_dead_is_lan_problem():
    r = quick_diagnose(check_results(
        ping_router=ping(ROUTER, "fail"), ping_internet=ping("1.1.1.1", "fail"),
        tcp=res("tcp_port_check", "fail", state="timeout"),
        http=res("http_check", "fail", tls={"ok": False, "stage": "connect"}, http=None),
    ))
    assert r.status == "fail"
    assert "router" in fails(r)[0].where


def test_router_ok_internet_dead_is_isp():
    r = quick_diagnose(check_results(
        ping_internet=ping("1.1.1.1", "fail"),
        dns=res("dns_lookup", "fail", system={"ok": False, "error": "timeout"},
                public={"ok": False, "error": "timeout"}),
        tcp=res("tcp_port_check", "fail", state="timeout"),
        http=res("http_check", "fail", tls={"ok": False, "stage": "connect"}, http=None),
    ))
    assert r.status == "fail"
    assert "ISP" in fails(r)[0].where
    assert len(fails(r)) == 1  # DNS/TCP/HTTPS พังตามมา = ไม่ใช่ต้นเหตุ ไม่รายงานซ้ำ


def test_router_ignoring_ping_is_info_only():
    r = quick_diagnose(check_results(ping_router=ping(ROUTER, "fail")))
    assert r.status == "pass"
    assert any("router ไม่ตอบ ping" in f.what for f in r.findings)


# ---------- [4] DNS ----------
def test_system_dns_broken_public_ok():
    r = quick_diagnose(check_results(
        dns=res("dns_lookup", "fail", system={"ok": False, "error": "timeout"},
                public={"ok": True, "error": None}),
        tcp=res("tcp_port_check", "pass", state="open"),
    ))
    assert r.status == "fail"
    assert "DNS" in r.findings[0].where
    assert "1.1.1.1" in r.findings[0].advice
    assert "ไม่เปลี่ยนให้" in r.findings[0].advice


def test_dns_filtering_name():
    r = quick_diagnose(check_results(
        dns=res("dns_lookup", "fail", system={"ok": False, "error": "NXDOMAIN"},
                public={"ok": True, "error": None}),
    ))
    assert "กรอง" in r.findings[0].what


def test_name_does_not_exist():
    r = quick_diagnose(check_results(
        dns=res("dns_lookup", "fail", system={"ok": False, "error": "NXDOMAIN"},
                public={"ok": False, "error": "NXDOMAIN"}),
        tcp=res("tcp_port_check", "fail", state="dns_failed"),
        http=res("http_check", "fail", tls=None, http=None),
    ))
    assert "พิมพ์ผิด" in r.headline
    assert len(fails(r)) == 1


# ---------- [5] TCP ----------
def test_tcp_refused_is_server_side():
    r = quick_diagnose(check_results(
        tcp=res("tcp_port_check", "fail", target="example.com:443", state="refused"),
        http=res("http_check", "fail", tls={"ok": False, "stage": "connect"}, http=None),
    ))
    assert r.status == "fail"
    assert "ปลายทาง" in r.findings[0].where
    assert "ปิด" in r.findings[0].what


def test_tcp_timeout_is_firewall_or_down():
    r = quick_diagnose(check_results(tcp=res("tcp_port_check", "fail", state="timeout")))
    assert "firewall" in r.findings[0].what


# ---------- [6] HTTP / TLS ----------
def test_http_5xx_is_server_not_our_network():
    r = quick_diagnose(check_results(
        http=res("http_check", "fail", tls={"ok": True}, http={"ok": True, "status": 503}),
    ))
    assert r.status == "fail"
    assert "ไม่ใช่เน็ตเรา" in r.findings[0].what


def test_bad_certificate():
    r = quick_diagnose(check_results(
        http=res("http_check", "fail", summary="cert หมดอายุ",
                 tls={"ok": False, "stage": "tls", "error": "certificate has expired"}, http=None),
    ))
    assert "ใบรับรอง" in r.findings[0].where


# ---------- ข้อสังเกตรอง (ไม่หยุดการไล่) ----------
def test_weak_wifi_is_a_warning_when_everything_works():
    r = quick_diagnose(check_results(wifi=res("wifi_info", "warn", summary="-78 dBm อ่อน")))
    assert r.status == "warn"
    assert "Wi-Fi" in r.findings[0].where
    assert "-78 dBm" in r.headline


def test_unstable_internet_ping_suggests_perf():
    r = quick_diagnose(check_results(ping_internet=ping("1.1.1.1", "warn", "jitter 85 ms")))
    assert r.status == "warn"
    assert "nta perf" in r.findings[0].advice
