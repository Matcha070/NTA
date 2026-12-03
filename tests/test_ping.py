"""เทส ping_host: parser (ไม่ผูกภาษา), สถิติ, การตัดสินผล และการสร้างคำสั่ง"""

from pathlib import Path

import pytest

from nta.platform_cmds import CommandOutput
from nta.stats import latency_stats
from nta.tools.connectivity import ping
from nta.tools.connectivity.ping import parse_ping, ping_host, summarize_ping

FIX = Path(__file__).parent / "fixtures" / "ping"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


# ---------- parser ----------
def test_windows_ok():
    assert parse_ping(read("windows_ok.txt")) == [27, 93, 124, 42]


def test_windows_unreachable_counts_zero_replies():
    # Windows บอก Received = 2 แต่ไม่มีการตอบกลับจริงเลย
    assert parse_ping(read("windows_unreachable.txt")) == []


def test_windows_partial_timeout_and_sub_ms():
    assert parse_ping(read("windows_partial_timeout.txt")) == [0.5, 2]  # time<1ms → 0.5


def test_windows_thai_localized():
    assert parse_ping(read("windows_thai.txt")) == [20, 22]


def test_linux_ignores_summary_line():
    assert parse_ping(read("linux_ok.txt")) == [12.4, 11.9, 13.1]


def test_macos_timeout():
    assert parse_ping(read("macos_timeout.txt")) == []


# ---------- stats ----------
def test_stats_matcha_homework():
    # การบ้าน Phase 0: |93-27| + |124-93| + |42-124| = 66+31+82 = 179 → 179/3
    s = latency_stats([27, 93, 124, 42])
    assert s == {"min_ms": 27, "avg_ms": 71.5, "max_ms": 124, "jitter_ms": 59.7}


def test_stats_single_and_empty():
    assert latency_stats([10])["jitter_ms"] == 0
    assert latency_stats([]) == {"min_ms": None, "avg_ms": None, "max_ms": None, "jitter_ms": None}


# ---------- summarize ----------
def test_all_lost_is_fail():
    r = summarize_ping("10.255.255.1", "10.255.255.1", sent=4, rtts=[])
    assert r.status == "fail"
    assert r.data["loss_pct"] == 100
    assert "บล็อก ping" in r.summary  # ต้องเตือนว่า ping ไม่ผ่าน ≠ ล่มเสมอไป


def test_loss_is_warn():
    r = summarize_ping("192.168.1.1", "192.168.1.1", sent=4, rtts=[0.5, 2])
    assert r.status == "warn"
    assert r.data["received"] == 2
    assert r.data["loss_pct"] == 50


def test_high_jitter_is_warn():
    r = summarize_ping("1.1.1.1", "1.1.1.1", sent=4, rtts=[27, 93, 124, 42])
    assert r.status == "warn"
    assert "jitter" in r.summary


def test_good_is_pass():
    r = summarize_ping("1.1.1.1", "1.1.1.1", sent=3, rtts=[12.4, 11.9, 13.1])
    assert r.status == "pass"
    assert r.tool == "ping_host"
    assert r.target == "1.1.1.1"


def test_hostname_shows_resolved_ip():
    r = summarize_ping("github.com", "20.0.0.1", sent=2, rtts=[46, 46])
    assert r.data["ip"] == "20.0.0.1"
    assert "github.com" in r.summary and "20.0.0.1" in r.summary


# ---------- ping_host (ไม่แตะ network จริง) ----------
@pytest.fixture
def fake_run(monkeypatch):
    calls = []

    def run(argv, timeout=10):
        calls.append((argv, timeout))
        return CommandOutput(0, read("windows_ok.txt"), "")

    monkeypatch.setattr(ping, "run_command", run)
    monkeypatch.setattr(ping, "current_os", lambda: "windows")
    monkeypatch.setattr(ping, "_resolve", lambda host: "1.1.1.1")
    return calls


def test_builds_safe_windows_command(fake_run):
    r = ping_host("1.1.1.1", count=4)
    argv, timeout = fake_run[0]
    assert argv == ["ping", "-n", "4", "-w", "2000", "1.1.1.1"]
    assert timeout <= 30
    assert r.data["received"] == 4


@pytest.mark.parametrize("target", ["google.com; rm -rf /", "-t", ""])
def test_bad_target_never_runs(fake_run, target):
    r = ping_host(target)
    assert r.status == "error"
    assert fake_run == []


def test_count_limit(fake_run):
    r = ping_host("1.1.1.1", count=50)
    assert r.status == "error"
    assert fake_run == []


def test_dns_failure_reported_without_ping(fake_run, monkeypatch):
    def broken(host):
        raise OSError("no such host")

    monkeypatch.setattr(ping, "_resolve", broken)
    r = ping_host("no-such-name.invalid")
    assert r.status == "fail"
    assert "DNS" in r.summary
    assert fake_run == []
