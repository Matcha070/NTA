"""เทส latency_monitor — แบ่ง ping เป็นก้อน ≤ 10 ครั้ง (แต่ละก้อน < 30 วิ) และสรุปผลแบบวิดีโอ"""

import pytest

from nta.platform_cmds import CommandError, CommandOutput
from nta.tools.performance import latency
from nta.tools.performance.latency import latency_monitor, summarize_latency


def reply_lines(rtts):
    return "\n".join(f"Reply from 1.1.1.1: bytes=32 time={ms}ms TTL=57" for ms in rtts)


# ---------- summarize ----------
def test_steady_is_pass():
    r = summarize_latency("1.1.1.1", "1.1.1.1", sent=10, rtts=[20, 21, 19, 22, 20, 21, 20, 19, 21, 20])
    assert r.status == "pass"
    assert r.tool == "latency_monitor"
    assert r.data["median_ms"] == 20
    assert r.data["spikes"] == []
    assert "median 20" in r.summary


def test_frequent_spikes_are_warn_even_if_median_is_fine():
    rtts = [20] * 16 + [180, 20, 170, 20]  # spike 2 ครั้งใน 20 = 10%
    r = summarize_latency("1.1.1.1", "1.1.1.1", sent=20, rtts=rtts)
    assert r.status == "warn"
    assert r.data["median_ms"] == 20
    assert len(r.data["spikes"]) == 2
    assert "spike" in r.summary
    assert "กระตุกบ่อย (spike)" in r.data["problems"]  # segment_latency อ่านจากตรงนี้


def test_single_rare_spike_is_reported_but_pass():
    rtts = [20] * 29 + [200]  # 1 ใน 30 ≈ 3% → กระตุกนานๆ ที แจ้งไว้แต่ไม่เตือน
    r = summarize_latency("1.1.1.1", "1.1.1.1", sent=30, rtts=rtts)
    assert len(r.data["spikes"]) == 1
    assert "spike 1 ครั้ง" in r.summary


def test_loss_is_warn():
    r = summarize_latency("1.1.1.1", "1.1.1.1", sent=20, rtts=[20] * 18)
    assert r.status == "warn"
    assert r.data["loss_pct"] == 10


def test_nothing_back_is_fail():
    r = summarize_latency("1.1.1.1", "1.1.1.1", sent=10, rtts=[])
    assert r.status == "fail"


def test_truncated_is_mentioned():
    r = summarize_latency("1.1.1.1", "1.1.1.1", sent=10, rtts=[20] * 10, truncated=True)
    assert r.data["truncated"] is True
    assert "หยุดก่อนครบ" in r.summary


# ---------- latency_monitor (ไม่แตะ network จริง) ----------
@pytest.fixture
def fake(monkeypatch):
    calls = []
    behaviour = {"fail_on_call": None}

    def run(argv, timeout=10):
        calls.append((argv, timeout))
        if behaviour["fail_on_call"] == len(calls):
            raise CommandError("ไม่พบคำสั่ง 'ping'")
        count = int(argv[argv.index("-n") + 1])
        return CommandOutput(0, reply_lines([20] * count), "")

    monkeypatch.setattr(latency, "run_command", run)
    monkeypatch.setattr(latency, "current_os", lambda: "windows")
    monkeypatch.setattr(latency, "_resolve", lambda host: "1.1.1.1")
    return calls, behaviour


def test_splits_into_chunks_under_30s(fake):
    calls, _ = fake
    r = latency_monitor("1.1.1.1", duration=25)
    counts = [int(argv[argv.index("-n") + 1]) for argv, _ in calls]
    assert counts == [10, 10, 5]  # ping วินาทีละครั้ง → 25 ครั้ง
    assert all(timeout <= 30 for _, timeout in calls)
    assert r.data["sent"] == 25 and r.data["received"] == 25


@pytest.mark.parametrize("duration", [4, 61, "30"])
def test_duration_limit(fake, duration):
    calls, _ = fake
    assert latency_monitor("1.1.1.1", duration=duration).status == "error"
    assert calls == []


@pytest.mark.parametrize("target", ["1.1.1.1 | calc", "-t", ""])
def test_bad_target_never_runs(fake, target):
    calls, _ = fake
    assert latency_monitor(target).status == "error"
    assert calls == []


def test_error_after_some_chunks_keeps_what_was_measured(fake):
    calls, behaviour = fake
    behaviour["fail_on_call"] = 2
    r = latency_monitor("1.1.1.1", duration=30)
    assert len(calls) == 2  # หยุดทันทีเมื่อก้อนที่ 2 พัง
    assert r.data["sent"] == 10 and r.data["truncated"] is True


def test_error_on_first_chunk_is_error(fake):
    _, behaviour = fake
    behaviour["fail_on_call"] = 1
    assert latency_monitor("1.1.1.1", duration=10).status == "error"


def test_dns_failure(fake, monkeypatch):
    calls, _ = fake

    def broken(host):
        raise OSError("nope")

    monkeypatch.setattr(latency, "_resolve", broken)
    r = latency_monitor("no-such-name.invalid")
    assert r.status == "fail" and "DNS" in r.summary
    assert calls == []
