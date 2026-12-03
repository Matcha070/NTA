"""เทส parser + การตัดสินผลของ get_default_gateway ด้วย output ดิบของแต่ละ OS"""

from pathlib import Path

from nta.tools.connectivity.gateway import (
    parse_linux,
    parse_macos,
    parse_windows,
    summarize_gateway,
)

FIX = Path(__file__).parent / "fixtures" / "gateway"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


# ---------- Windows ----------
def test_windows_parses_only_active_routes():
    routes = parse_windows(read("windows_two_routes.txt"))
    # แถว Persistent Routes (4 คอลัมน์) ต้องไม่ถูกนับ
    assert routes == [
        {"gateway": "26.0.0.1", "interface": "26.10.20.30", "metric": 9257},
        {"gateway": "192.168.1.1", "interface": "192.168.1.181", "metric": 30},
    ]


def test_windows_thai_headers_still_parse():
    text = (
        "ตารางเส้นทาง IPv4\n"
        "เส้นทางที่ใช้งานอยู่:\n"
        "ปลายทางเครือข่าย  เน็ตมาสก์  เกตเวย์  อินเทอร์เฟซ  เมตริก\n"
        "          0.0.0.0          0.0.0.0      192.168.1.1    192.168.1.181     25\n"
    )
    assert parse_windows(text) == [
        {"gateway": "192.168.1.1", "interface": "192.168.1.181", "metric": 25}
    ]


def test_windows_skips_non_ip_gateway():
    text = "          0.0.0.0          0.0.0.0         On-link    192.168.1.181     25\n"
    assert parse_windows(text) == []


def test_windows_no_route():
    assert parse_windows(read("windows_no_route.txt")) == []


# ---------- Linux ----------
def test_linux_parses_routes_with_via_only():
    assert parse_linux(read("linux_two_routes.txt")) == [
        {"gateway": "10.8.0.1", "interface": "tun0", "metric": 50},
        {"gateway": "192.168.0.1", "interface": "wlp2s0", "metric": 600},
    ]


def test_linux_missing_metric_is_zero():
    assert parse_linux("default via 10.0.0.1 dev enp3s0 proto static\n") == [
        {"gateway": "10.0.0.1", "interface": "enp3s0", "metric": 0}
    ]


# ---------- macOS ----------
def test_macos():
    assert parse_macos(read("macos.txt")) == [
        {"gateway": "172.20.10.1", "interface": "en0", "metric": 0}
    ]


def test_macos_no_default():
    assert parse_macos("route: writing to routing socket: not in table\n") == []


# ---------- summarize ----------
def test_matcha_machine_picks_wifi_lowest_metric():
    routes = [
        {"gateway": "26.0.0.1", "interface": "Radmin VPN", "metric": 9257},
        {"gateway": "192.168.1.1", "interface": "Wi-Fi", "metric": 30},
    ]
    r = summarize_gateway(routes)
    assert r.status == "pass"
    assert r.tool == "get_default_gateway"
    assert r.data["gateway"] == "192.168.1.1"
    assert r.data["interface"] == "Wi-Fi"
    assert "192.168.1.1" in r.summary
    assert "สำรอง" in r.summary  # บอกว่ามีอีกเส้นทางที่ไม่ได้ใช้


def test_vpn_wins_is_warn():
    r = summarize_gateway(parse_linux(read("linux_two_routes.txt")))
    assert r.status == "warn"
    assert r.data["interface"] == "tun0"
    assert "VPN" in r.summary


def test_no_gateway_is_fail():
    r = summarize_gateway([])
    assert r.status == "fail"
    assert r.data["gateway"] is None
