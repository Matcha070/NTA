"""เทส wifi_info: parser 3 OS (ไม่ผูกภาษา), การประเมินสัญญาณ และการรันคำสั่ง"""

from pathlib import Path

import pytest

from nta.platform_cmds import CommandError, CommandOutput
from nta.tools.connectivity import wifi
from nta.tools.connectivity.wifi import (
    parse_linux,
    parse_macos,
    parse_windows,
    summarize_wifi,
    wifi_info,
)

FIX = Path(__file__).parent / "fixtures" / "wifi"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


# ---------- parsers ----------
def test_windows_connected():
    assert parse_windows(read("windows_connected.txt")) == {
        "connected": True,
        "ssid": "HomeNet_5G",
        "band": "5 GHz",
        "channel": 100,
        "radio": "802.11ax",
        "signal_pct": 87,
        "rssi_dbm": -50,
        "rx_mbps": 1201,
        "tx_mbps": 1201,
    }


def test_windows_old_build_without_rssi():
    w = parse_windows(read("windows_weak_24.txt"))
    assert w["band"] == "2.4 GHz" and w["channel"] == 6
    assert w["signal_pct"] == 40 and w["rssi_dbm"] is None
    assert (w["rx_mbps"], w["tx_mbps"]) == (26, 39)


def test_windows_thai_labels():
    # หัวข้อเป็นภาษาไทย → อ่านจากรูปแบบค่าแทน
    w = parse_windows(read("windows_thai_mock.txt"))
    assert w["connected"] is True
    assert (w["band"], w["channel"], w["radio"]) == ("5 GHz", 36, "802.11ac")
    assert (w["signal_pct"], w["rssi_dbm"], w["rx_mbps"], w["tx_mbps"]) == (74, -63, 433, 390)


def test_windows_disconnected():
    assert parse_windows(read("windows_disconnected.txt")) == {"connected": False}


def test_windows_no_service():
    assert parse_windows(read("windows_no_wlansvc.txt")) == {"connected": False}


def test_linux_nmcli_picks_active_and_unescapes():
    w = parse_linux(read("linux_nmcli.txt"))
    assert w == {
        "connected": True,
        "ssid": "HomeNet_5G",
        "band": "5 GHz",
        "channel": 36,
        "signal_pct": 72,
        "rx_mbps": 540,
    }


def test_linux_none_active():
    assert parse_linux("no:Other:40:6:2437 MHz:54 Mbit/s\n") == {"connected": False}


def test_macos_current_network_only():
    w = parse_macos(read("macos.txt"))
    assert w == {
        "connected": True,
        "ssid": "HomeNet_5G",
        "band": "5 GHz",
        "channel": 149,
        "radio": "802.11ax",
        "rssi_dbm": -58,
        "noise_dbm": -92,
        "tx_mbps": 864,
    }


def test_macos_not_connected():
    assert parse_macos("Wi-Fi:\n  Interfaces:\n    en0:\n      Status: Off\n") == {
        "connected": False
    }


# ---------- summarize ----------
def test_strong_5ghz_is_pass():
    r = summarize_wifi(parse_windows(read("windows_connected.txt")))
    assert r.status == "pass"
    assert r.tool == "wifi_info"
    assert r.data["quality"] == "ดีมาก"
    assert "-50 dBm" in r.summary and "5 GHz" in r.summary


def test_weak_24ghz_is_warn_with_estimated_dbm():
    r = summarize_wifi(parse_windows(read("windows_weak_24.txt")))
    assert r.status == "warn"
    assert r.data["dbm"] == -80  # ประมาณจาก 40% → 40/2 - 100
    assert r.data["dbm_estimated"] is True
    assert "2.4 GHz" in r.summary  # แนะนำเรื่องย่านความถี่
    assert "link rate ต่ำ" in r.summary


def test_not_connected_is_pass_and_says_so():
    r = summarize_wifi({"connected": False})
    assert r.status == "pass"
    assert r.data["connected"] is False
    assert "ไม่ได้ต่อ Wi-Fi" in r.summary


def test_unreadable_is_warn_with_os_message():
    r = summarize_wifi({"connected": False}, unreadable="The Wireless AutoConfig Service is off")
    assert r.status == "warn"
    assert "AutoConfig" in r.summary


# ---------- wifi_info (ไม่แตะระบบจริง) ----------
@pytest.fixture
def fake(monkeypatch):
    calls = []
    behaviour = {"out": CommandOutput(0, read("windows_connected.txt"), ""), "error": None}

    def run(argv, timeout=10):
        calls.append(argv)
        if behaviour["error"]:
            raise behaviour["error"]
        return behaviour["out"]

    monkeypatch.setattr(wifi, "run_command", run)
    monkeypatch.setattr(wifi, "current_os", lambda: "windows")
    return calls, behaviour


def test_runs_read_only_command(fake):
    calls, _ = fake
    r = wifi_info()
    assert calls == [["netsh", "wlan", "show", "interfaces"]]
    assert r.status == "pass"


def test_command_error_message_is_reported(fake):
    _, behaviour = fake
    # เช่น Windows 11 ที่ปิด Location → netsh ตอบข้อความแล้ว exit code ≠ 0
    behaviour["out"] = CommandOutput(1, "\nNetwork shell commands need location permission.\n", "")
    r = wifi_info()
    assert r.status == "warn"
    assert "location permission" in r.summary


def test_missing_command_is_warn(fake):
    _, behaviour = fake
    behaviour["error"] = CommandError("ไม่พบคำสั่ง 'nmcli' ในเครื่องนี้")
    r = wifi_info()
    assert r.status == "warn"
    assert "nmcli" in r.summary
