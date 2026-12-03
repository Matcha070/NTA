"""เทส get_interfaces ด้วยข้อมูลจำลองหน้าตาเหมือน psutil (ไม่แตะ network จริง)"""

import socket
from collections import namedtuple

import psutil

from nta.tools.connectivity.interfaces import classify, summarize_interfaces

Addr = namedtuple("Addr", "family address netmask broadcast ptp")
Stat = namedtuple("Stat", "isup duplex speed mtu flags")


def v4(ip, mask):
    return Addr(socket.AF_INET, ip, mask, None, None)


def v6(ip):
    return Addr(socket.AF_INET6, ip, None, None, None)


def mac(m="aa-bb-cc-dd-ee-ff"):
    return Addr(psutil.AF_LINK, m, None, None, None)


UP = Stat(True, 0, 866, 1500, "")
DOWN = Stat(False, 0, 0, 1500, "")


# ---------- fixtures ----------
# เครื่องของ Matcha (Windows 11) — adapter ที่ down มี 169.254 ค้างอยู่!
WINDOWS_ADDRS = {
    # IP สมมติ — ไม่ใช้เลขจริงของเครื่อง (กันข้อมูลส่วนตัวติดขึ้น GitHub)
    "Radmin VPN": [mac(), v4("26.10.20.30", "255.0.0.0"), v6("fdfd::1234:5678")],
    "Local Area Connection* 1": [mac(), v4("169.254.206.60", "255.255.0.0")],
    "Wi-Fi": [
        mac(),
        v4("192.168.1.181", "255.255.255.0"),
        v6("2400:1234:5678:9abc::1"),
        v6("fe80::1234:5678:9abc:def0"),
    ],
    "Bluetooth Network Connection": [mac(), v4("169.254.171.160", "255.255.0.0")],
    "Ethernet": [mac(), v4("169.254.113.101", "255.255.0.0")],
    "Loopback Pseudo-Interface 1": [v4("127.0.0.1", "255.0.0.0"), v6("::1")],
}
WINDOWS_STATS = {
    "Radmin VPN": UP,
    "Local Area Connection* 1": DOWN,
    "Wi-Fi": UP,
    "Bluetooth Network Connection": DOWN,
    "Ethernet": DOWN,
    "Loopback Pseudo-Interface 1": UP,
}

LINUX_ADDRS = {
    "lo": [v4("127.0.0.1", "255.0.0.0")],
    "enp3s0": [mac(), v4("10.0.0.23", "255.255.255.0")],
    "wlp2s0": [mac()],
    "docker0": [v4("172.17.0.1", "255.255.0.0")],
}
LINUX_STATS = {"lo": UP, "enp3s0": UP, "wlp2s0": DOWN, "docker0": UP}

MAC_ADDRS = {
    "lo0": [v4("127.0.0.1", "255.0.0.0")],
    "en0": [mac(), v4("172.20.10.4", "255.255.255.240")],  # hotspot iPhone
    "utun3": [v6("fe80::1")],
}
MAC_STATS = {"lo0": UP, "en0": UP, "utun3": UP}


# ---------- classify ----------
def test_classify_names():
    assert classify("Loopback Pseudo-Interface 1", ["127.0.0.1"]) == "loopback"
    assert classify("lo", ["127.0.0.1"]) == "loopback"
    assert classify("Radmin VPN", ["26.1.1.1"]) == "virtual"
    assert classify("vEthernet (WSL)", []) == "virtual"
    assert classify("docker0", []) == "virtual"
    assert classify("utun3", []) == "virtual"
    assert classify("Local Area Connection* 1", []) == "virtual"
    assert classify("Wi-Fi", ["192.168.1.181"]) == "physical"
    assert classify("enp3s0", []) == "physical"
    assert classify("en0", []) == "physical"


# ---------- summarize ----------
def test_windows_matcha_is_pass_and_ignores_down_apipa():
    r = summarize_interfaces(WINDOWS_ADDRS, WINDOWS_STATS)
    assert r.status == "pass"
    assert r.data["primary"] == ["Wi-Fi"]
    assert r.data["apipa"] == []  # 169.254 บน adapter ที่ down ไม่นับ
    names = [i["name"] for i in r.data["interfaces"]]
    assert "Ethernet" not in names  # แสดงเฉพาะตัวที่ up
    assert r.data["down_count"] == 3
    wifi = next(i for i in r.data["interfaces"] if i["name"] == "Wi-Fi")
    assert wifi["ipv4"] == [{"address": "192.168.1.181", "prefix": 24}]
    assert wifi["ipv6_global"] == ["2400:1234:5678:9abc::1"]
    assert "192.168.1.181/24" in r.summary


def test_linux_pass_on_ethernet():
    r = summarize_interfaces(LINUX_ADDRS, LINUX_STATS)
    assert r.status == "pass"
    assert r.data["primary"] == ["enp3s0"]


def test_macos_hotspot_pass():
    r = summarize_interfaces(MAC_ADDRS, MAC_STATS)
    assert r.status == "pass"
    assert r.data["primary"] == ["en0"]
    en0 = next(i for i in r.data["interfaces"] if i["name"] == "en0")
    assert en0["ipv4"][0]["prefix"] == 28


def test_dhcp_failed_apipa_on_up_adapter():
    addrs = {
        "Wi-Fi": [mac(), v4("169.254.10.20", "255.255.0.0")],
        "lo": [v4("127.0.0.1", "255.0.0.0")],
    }
    stats = {"Wi-Fi": UP, "lo": UP}
    r = summarize_interfaces(addrs, stats)
    assert r.status == "fail"
    assert r.data["apipa"] == ["Wi-Fi"]
    assert "DHCP" in r.summary


def test_only_vpn_has_ip_is_warn():
    stats = dict(WINDOWS_STATS, **{"Wi-Fi": DOWN})
    r = summarize_interfaces(WINDOWS_ADDRS, stats)
    assert r.status == "warn"
    assert r.data["primary"] == []
    assert "Radmin VPN" in r.summary


def test_nothing_connected_is_fail():
    addrs = {"lo": [v4("127.0.0.1", "255.0.0.0")], "Wi-Fi": [mac()]}
    stats = {"lo": UP, "Wi-Fi": DOWN}
    r = summarize_interfaces(addrs, stats)
    assert r.status == "fail"
    assert r.data["primary"] == []


def test_result_shape():
    r = summarize_interfaces(LINUX_ADDRS, LINUX_STATS)
    assert r.tool == "get_interfaces"
    assert r.target is None
    assert r.duration_ms >= 0
