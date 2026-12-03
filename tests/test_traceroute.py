"""เทส traceroute: parser (ทุก OS), จุดที่ช้าขึ้นจริง, การตัดสินผล และคำสั่งที่ปลอดภัย"""

from pathlib import Path

import pytest

from nta.platform_cmds import CommandError, CommandOutput, traceroute_cmd
from nta.tools.connectivity import traceroute as tr
from nta.tools.connectivity.traceroute import (
    find_jump,
    parse_traceroute,
    summarize_traceroute,
    traceroute,
)

FIX = Path(__file__).parent / "fixtures" / "traceroute"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


# ---------- parser ----------
def test_windows_ok():
    hops = parse_traceroute(read("windows_ok.txt"))
    assert [h["hop"] for h in hops] == list(range(1, 12))
    assert hops[0] == {"hop": 1, "ip": "192.168.1.1", "rtts_ms": [3, 2, 2], "lost": 0}
    assert hops[1] == {"hop": 2, "ip": None, "rtts_ms": [], "lost": 3}  # * * *
    assert hops[-1]["ip"] == "1.1.1.1"


def test_windows_sub_ms():
    hops = parse_traceroute(read("windows_spike_and_far.txt"))
    assert hops[0]["rtts_ms"] == [0.5, 0.5, 1]  # <1 ms → 0.5


def test_header_lines_ignored():
    # "Tracing route to 1.1.1.1 over a maximum of 15 hops" มีตัวเลขแต่ไม่ใช่ hop
    hops = parse_traceroute(read("windows_blocked.txt"))
    assert len(hops) == 6


def test_linux_traceroute_multiple_ips_per_hop():
    hops = parse_traceroute(read("linux_traceroute.txt"))
    assert hops[1] == {"hop": 2, "ip": None, "rtts_ms": [], "lost": 2}
    assert hops[2]["ip"] == "203.0.113.7"  # router ตัวแรกที่ตอบ (load balancing)
    assert hops[2]["rtts_ms"] == [9.871, 10.214]


def test_tracepath_merges_repeated_hop_lines():
    hops = parse_traceroute(read("linux_tracepath.txt"))
    assert [h["hop"] for h in hops] == [1, 2, 3]
    assert hops[0]["ip"] == "192.168.0.1"
    assert hops[0]["rtts_ms"] == [1.512, 1.43]
    assert hops[2] == {"hop": 3, "ip": "1.1.1.1", "rtts_ms": [11.903], "lost": 0}


def test_partial_hop_line():
    hops = parse_traceroute("  5    15 ms     *       14 ms  203.0.113.60 \n")
    assert hops == [{"hop": 5, "ip": "203.0.113.60", "rtts_ms": [15, 14], "lost": 1}]


# ---------- จุดที่ช้าขึ้น "ถาวร" ----------
def test_spike_that_recovers_is_not_a_jump():
    hops = parse_traceroute(read("windows_spike_and_far.txt"))
    jump = find_jump(hops)
    # hop 3 ตอบช้า 148 ms แต่ hop 4 กลับมา 11 ms → router ตอบช้าเอง ไม่ใช่คอขวด
    # จุดที่ช้าขึ้นจริงและไม่ลดลงอีกคือ hop 6: 13 → 176 ms
    assert jump["hop"] == 6
    assert jump["added_ms"] == 163


def test_no_jump_on_normal_path():
    assert find_jump(parse_traceroute(read("windows_ok.txt"))) is None


# ---------- summarize ----------
def test_reached_is_pass():
    hops = parse_traceroute(read("windows_ok.txt"))
    r = summarize_traceroute("1.1.1.1", "1.1.1.1", hops)
    assert r.status == "pass"
    assert r.tool == "traceroute"
    assert r.data["reached"] is True
    assert r.data["hop_count"] == 11
    assert "11 hop" in r.summary


def test_far_destination_notes_jump_and_slow_router():
    hops = parse_traceroute(read("windows_spike_and_far.txt"))
    r = summarize_traceroute("example.net", "192.0.2.80", hops)
    assert r.status == "pass"  # ไปถึง — เวลาที่เพิ่มคือระยะทาง ไม่ใช่ความเสีย
    assert r.data["jump"]["hop"] == 6
    assert r.data["slow_reply_hops"] == [3]
    assert r.data["cgnat"] is True  # hop 2 อยู่ใน 100.64.0.0/10
    assert "hop 6" in r.summary


def test_not_reached_is_warn_with_last_hop():
    hops = parse_traceroute(read("windows_blocked.txt"))
    r = summarize_traceroute("192.0.2.10", "192.0.2.10", hops)
    assert r.status == "warn"
    assert r.data["reached"] is False
    assert r.data["last_responding"] == {"hop": 3, "ip": "203.0.113.2"}
    assert "tcp_port_check" in r.summary  # ไม่ถึง ≠ ล่ม ต้องยืนยันด้วย TCP


def test_hop_limit_reached_is_not_silence():
    # hop สุดท้ายยังตอบอยู่ แค่ hop หมดโควตา → ไม่ใช่ "เงียบ" ให้แนะนำเพิ่ม --hops
    hops = parse_traceroute(read("windows_ok.txt"))[:6]
    r = summarize_traceroute("1.1.1.1", "1.1.1.1", hops, max_hops=6)
    assert r.status == "warn"
    assert r.data["hit_hop_limit"] is True
    assert "เงียบ" not in r.summary
    assert "--hops" in r.summary


def test_no_hop_answers_is_fail():
    hops = [{"hop": n, "ip": None, "rtts_ms": [], "lost": 3} for n in (1, 2, 3)]
    r = summarize_traceroute("1.1.1.1", "1.1.1.1", hops)
    assert r.status == "fail"


def test_truncated_is_mentioned():
    hops = parse_traceroute(read("windows_blocked.txt"))[:3]
    r = summarize_traceroute("192.0.2.10", "192.0.2.10", hops, truncated=True)
    assert r.data["truncated"] is True
    assert "เกินเวลา" in r.summary


# ---------- คำสั่งของแต่ละ OS ----------
def test_windows_cmd_stays_under_30s():
    for hops in (1, 15, 30):
        argv = traceroute_cmd("windows", "1.1.1.1", hops)
        assert argv[:5] == ["tracert", "-d", "-h", str(hops), "-w"]
        wait_ms = int(argv[5])
        assert hops * 3 * wait_ms <= 27_000 or wait_ms <= 300
    assert traceroute_cmd("windows", "1.1.1.1", 15)[5] == "600"


def test_linux_and_macos_cmd():
    assert traceroute_cmd("linux", "1.1.1.1", 15) == [
        "traceroute", "-n", "-m", "15", "-w", "1", "-q", "2", "1.1.1.1",
    ]
    assert traceroute_cmd("macos", "2001:db8::1", 15)[0] == "traceroute6"


# ---------- traceroute() (ไม่แตะ network จริง) ----------
@pytest.fixture
def fake(monkeypatch):
    calls = []
    behaviour = {"out": read("windows_ok.txt"), "error": None}

    def run(argv, timeout=10):
        calls.append((argv, timeout))
        if behaviour["error"]:
            raise behaviour["error"]
        return CommandOutput(0, behaviour["out"], "")

    monkeypatch.setattr(tr, "run_command", run)
    monkeypatch.setattr(tr, "current_os", lambda: "windows")
    monkeypatch.setattr(tr, "_resolve", lambda host: "1.1.1.1")
    return calls, behaviour


def test_runs_safe_command(fake):
    calls, _ = fake
    r = traceroute("1.1.1.1")
    argv, timeout = calls[0]
    assert argv[0] == "tracert" and argv[-1] == "1.1.1.1"
    assert timeout <= 30
    assert r.status == "pass"


@pytest.mark.parametrize("target", ["1.1.1.1 & del x", "-h", ""])
def test_bad_target_never_runs(fake, target):
    calls, _ = fake
    assert traceroute(target).status == "error"
    assert calls == []


def test_hops_limit(fake):
    calls, _ = fake
    assert traceroute("1.1.1.1", hops=31).status == "error"
    assert calls == []


def test_timeout_uses_partial_output(fake):
    _, behaviour = fake
    partial = "\n".join(read("windows_blocked.txt").splitlines()[:6])  # ถึงแค่ hop 3
    behaviour["error"] = CommandError("เกินเวลา", partial_output=partial, timed_out=True)
    r = traceroute("1.1.1.1")
    assert r.status == "warn"
    assert r.data["truncated"] is True
    assert r.data["last_responding"]["hop"] == 3


def test_linux_falls_back_to_tracepath(fake, monkeypatch):
    calls, _ = fake
    monkeypatch.setattr(tr, "current_os", lambda: "linux")

    def run(argv, timeout=10):
        calls.append((argv, timeout))
        if argv[0] == "traceroute":
            raise CommandError("ไม่พบคำสั่ง 'traceroute'")
        return CommandOutput(0, read("linux_tracepath.txt"), "")

    monkeypatch.setattr(tr, "run_command", run)
    r = traceroute("1.1.1.1")
    assert [c[0][0] for c in calls] == ["traceroute", "tracepath"]
    assert r.status == "pass"
