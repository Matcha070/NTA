"""เทส rules/engine.py — quick_diagnose กิ่ง "ต่อไม่ติด" (bottom-up, plan 2.3) ครอบทุกกิ่ง

ใช้ ToolResult ปลอม: เริ่มจากชุดที่ผ่านหมด แล้วแทนทีละตัวให้พังตามกิ่งที่ต้องการเทส
"""

import pytest

from nta.models import ToolResult
from nta.rules.engine import quick_diagnose, slow_diagnose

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


def dns_answers(system, public):
    """dns_lookup ที่ตอบได้ทั้งคู่ (status pass) แต่ได้ IP ตามที่กำหนด"""
    return res("dns_lookup", target="web.example",
               system={"ok": True, "error": None, "answers": system},
               public={"ok": True, "error": None, "answers": public})


@pytest.mark.parametrize("state", ["timeout", "refused"])
def test_tcp_fails_and_dns_disagrees_with_public_blames_dns(state):
    """scenario wrong_dns: DNS ของเครื่องชี้ IP ที่ 1.1.1.1 ไม่รู้จักเลย แล้วต่อ IP นั้นไม่ได้"""
    r = quick_diagnose(check_results(
        dns=dns_answers(["203.0.113.99"], ["203.0.113.80"]),
        tcp=res("tcp_port_check", "fail", target="web.example:443", state=state,
                ip="203.0.113.99", port=443),
        http=res("http_check", "fail", tls={"ok": False, "stage": "connect"}, http=None),
    ))
    root = r.findings[0]
    assert r.status == "fail"
    assert "DNS" in root.where
    assert "203.0.113.99" in root.what and "203.0.113.80" in root.what
    assert "tcp_port_check 203.0.113.80 --port 443" in root.advice  # วิธียืนยันด้วยตัวเอง
    assert "ไม่เปลี่ยนให้" in root.advice
    assert root.evidence == ["dns_lookup", "tcp_port_check"]
    assert len(fails(r)) == 1


def test_dns_differs_from_public_but_tcp_works_is_normal_cdn():
    r = quick_diagnose(check_results(dns=dns_answers(["203.0.113.5"], ["203.0.113.6"])))
    assert r.status == "pass"


def test_partly_overlapping_answers_keep_firewall_diagnosis():
    r = quick_diagnose(check_results(
        dns=dns_answers(["203.0.113.5", "203.0.113.6"], ["203.0.113.6", "203.0.113.7"]),
        tcp=res("tcp_port_check", "fail", state="timeout", ip="203.0.113.5", port=443),
    ))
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
    r = quick_diagnose(check_results(wifi=WEAK_WIFI))
    assert r.status == "warn"
    assert "Wi-Fi" in r.findings[0].where
    assert "-78 dBm" in r.headline


# เครื่องที่ใช้สาย LAN (หรือไม่มีตัวอ่าน Wi-Fi) → wifi_info เป็น ⚠️ "อ่านไม่ได้" แต่ไม่ใช่ Wi-Fi อ่อน
WEAK_WIFI = res("wifi_info", "warn", summary="-78 dBm อ่อน", connected=True)
UNREADABLE_WIFI = res("wifi_info", "warn", summary="อ่านข้อมูล Wi-Fi ไม่ได้: ไม่มี nmcli",
                      connected=None)


def test_unreadable_wifi_is_not_weak_wifi():
    r = quick_diagnose(check_results(wifi=UNREADABLE_WIFI))
    assert r.status == "pass"
    assert r.headline.startswith("✅")
    assert not any("ใกล้ router" in f.advice for f in r.findings)
    note = next(f for f in r.findings if "wifi_info" in f.evidence)
    assert note.severity == "info"
    assert "อ่านข้อมูล Wi-Fi ไม่ได้" in note.what


def test_unstable_internet_ping_suggests_perf():
    r = quick_diagnose(check_results(ping_internet=ping("1.1.1.1", "warn", "jitter 85 ms")))
    assert r.status == "warn"
    assert "nta perf" in r.findings[0].advice


# ======================================================================
# slow_diagnose — กิ่ง "ช้า / ปิงสูง / กระตุก" (แบ่งช่วงวัด, plan 2.5)
# ======================================================================
def segments(problem=None, problems=("jitter สูง",), status=None):
    rows = [
        {"segment": name, "label": f"ช่วง {name}", "endpoint": "x", "median_ms": added,
         "jitter_ms": 1, "loss_pct": 0, "added_ms": added,
         "problems": list(problems) if name == problem else []}
        for name, added in (("A", 3), ("B", 12), ("C", 25))
    ]
    return res("segment_latency", status or ("warn" if problem else "pass"),
               segments=rows, problem_segment=problem, worst_segment="C")


def perf_results(**override):
    """ผลของ nta perf ที่ปกติทุกอย่าง (+ bandwidth/bufferbloat ถ้า override ใส่มา)"""
    base = {
        "wifi": res("wifi_info", summary="-48 dBm ดีมาก", connected=True),
        "usage": res("network_usage", down_mbps=0.1, up_mbps=0.0),
        "segment": segments(),
        "dns": res("dns_benchmark", summary="DNS เร็วพอ"),
        "nat": res("stun_nat_check", udp_ok=True, nat_type="cone"),
        "bandwidth": None,
        "bufferbloat": None,
    }
    base.update(override)
    return [r for r in base.values() if r is not None]


def test_slow_all_fine_suggests_heavy_tests():
    r = slow_diagnose(perf_results())
    assert r.status == "pass"
    assert r.headline.startswith("✅")
    assert "ช่วง C" in r.headline  # บอกว่าเวลาส่วนใหญ่อยู่ช่วงไหน
    assert [f.severity for f in r.findings] == ["info"]
    assert "bufferbloat_test" in r.findings[0].advice


def test_slow_empty_input():
    assert slow_diagnose([]).status == "warn"


def test_segment_a_with_weak_wifi_blames_signal():
    r = slow_diagnose(perf_results(
        segment=segments("A"), wifi=WEAK_WIFI,
    ))
    assert r.status == "warn"
    root = r.findings[0]
    assert "ช่วง A" in root.where
    assert "-78 dBm" in root.what
    assert "ใกล้ router" in root.advice
    assert "wifi_info" in root.evidence
    assert len(r.findings) == 1  # Wi-Fi อ่อนถูกรวมในต้นเหตุแล้ว ไม่แจ้งซ้ำ


def test_segment_a_with_strong_wifi_points_to_crowding():
    r = slow_diagnose(perf_results(segment=segments("A")))
    assert "แออัด" in r.findings[0].advice
    assert "เครื่องอื่น" in r.findings[0].advice


def test_segment_a_with_unreadable_wifi_does_not_blame_signal():
    """scenario lan_jitter บนเครื่องสาย LAN: ไม่รู้สัญญาณ → ห้ามบอกว่า "สัญญาณแรง" หรือ "อ่อน" """
    r = slow_diagnose(perf_results(segment=segments("A"), wifi=UNREADABLE_WIFI))
    advice = r.findings[0].advice
    assert "ใกล้ router" not in advice
    assert "สัญญาณแรง" not in advice
    assert "สาย LAN" in advice and "เครื่องอื่น" in advice


def test_segment_b_is_isp_or_dorm():
    r = slow_diagnose(perf_results(segment=segments("B")))
    assert "ISP" in r.findings[0].where
    assert "หลายช่วงเวลา" in r.findings[0].advice


def test_segment_c_is_distance():
    r = slow_diagnose(perf_results(segment=segments("C")))
    assert "ช่วง C" in r.findings[0].where
    assert "ใกล้กว่า" in r.findings[0].advice


def test_internet_unreachable_in_segment_is_fail():
    r = slow_diagnose(perf_results(
        segment=segments("B", problems=("1.1.1.1 ไม่ตอบเลย — ออกเน็ตไม่ได้",), status="fail"),
    ))
    assert r.status == "fail"
    assert r.headline.startswith("❌")


def test_bufferbloat_when_idle_is_fine():
    r = slow_diagnose(perf_results(bufferbloat=res(
        "bufferbloat_test", "warn", grade="D", worst_direction="down",
        down_added_ms=150.0, up_added_ms=20.0,
    )))
    assert r.status == "warn"
    assert "bufferbloat" in r.findings[0].where
    assert "+150 ms" in r.findings[0].what
    assert "SQM" in r.findings[0].advice


def test_low_bandwidth_when_ping_is_fine():
    r = slow_diagnose(perf_results(
        bandwidth=res("bandwidth_test", "warn", down_mbps=5.0, up_mbps=1.0),
        bufferbloat=res("bufferbloat_test", grade="A", worst_direction="down",
                        down_added_ms=5.0, up_added_ms=3.0),
    ))
    assert r.status == "warn"
    assert "5 Mbps" in r.findings[0].what
    assert "แพ็กเกจ" in r.findings[0].advice


def test_heavy_tests_fine_means_no_suggestion():
    r = slow_diagnose(perf_results(
        bandwidth=res("bandwidth_test", down_mbps=200.0, up_mbps=50.0),
        bufferbloat=res("bufferbloat_test", grade="A", worst_direction="down",
                        down_added_ms=5.0, up_added_ms=3.0),
    ))
    assert r.status == "pass"
    assert r.findings == []


def test_busy_machine_warns_results_may_be_skewed():
    r = slow_diagnose(perf_results(
        usage=res("network_usage", "warn", down_mbps=40.0, up_mbps=1.0),
    ))
    assert r.status == "warn"
    assert "เพี้ยน" in r.findings[0].what


def test_udp_blocked_asks_admin():
    r = slow_diagnose(perf_results(nat=res("stun_nat_check", "fail", udp_ok=False)))
    assert r.status == "warn"
    assert "UDP" in r.findings[0].what
    assert "ผู้ดูแล" in r.findings[0].advice


def test_symmetric_nat_is_a_note():
    r = slow_diagnose(perf_results(nat=res("stun_nat_check", "warn", udp_ok=True,
                                          nat_type="symmetric")))
    assert any("symmetric" in f.what for f in r.findings)


def test_slow_dns_does_not_explain_high_ping():
    r = slow_diagnose(perf_results(dns=res("dns_benchmark", "warn", summary="ISP DNS ช้า")))
    assert r.status == "warn"
    assert "ไม่ทำให้ปิง" in r.findings[0].advice

def test_moderate_bufferbloat_is_only_a_note():
    # เกรด C (+80 ms) ยังไม่ถึงเกณฑ์ "แย่" (config.bufferbloat_bad_ms) → ต้นเหตุคือ bandwidth
    r = slow_diagnose(perf_results(
        bandwidth=res("bandwidth_test", "warn", down_mbps=5.0, up_mbps=1.0),
        bufferbloat=res("bufferbloat_test", "warn", grade="C", worst_direction="up",
                        down_added_ms=10.0, up_added_ms=80.0),
    ))
    assert "bandwidth" in r.findings[0].where
    assert any("bufferbloat" in f.where and f.severity == "warn" for f in r.findings[1:])