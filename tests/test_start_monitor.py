"""เทส start_monitor — เปิด nta monitor เบื้องหลัง (spawn ปลอม: ไม่เปิดโปรแกรมจริง)"""

import json
import sys

import pytest

from nta.tools.history import background
from nta.tools.history.background import monitor_argv, start_monitor

GAME = "example-game.test"


@pytest.fixture
def env(monkeypatch, tmp_path):
    """state/log อยู่ใน tmp · spawn ปลอมจด argv · alive ควบคุมได้"""
    e = {"spawned": [], "alive": set(), "fail": False}

    def spawn(argv, log_path):
        if e["fail"]:
            raise OSError("ไม่มีสิทธิ์")
        e["spawned"].append((argv, log_path))
        pid = 4000 + len(e["spawned"])
        e["alive"].add(pid)
        return pid

    monkeypatch.setattr(background, "STATE", tmp_path / "monitor.json")
    monkeypatch.setattr(background, "LOG_DIR", tmp_path / "monitor-logs")
    monkeypatch.setattr(background, "_spawn", spawn)
    monkeypatch.setattr(background, "_alive", lambda pid: pid in e["alive"])
    e["tmp"] = tmp_path
    return e


def test_argv_is_a_list_with_canonical_values():
    from nta.monitor import make_plan

    argv = monitor_argv(make_plan("หอ", GAME, "10m", 8))
    assert argv == [sys.executable, "-m", "nta", "monitor", "--label=หอ", f"--target={GAME}",
                    "--every=600s", "--hours=8", "--duration=20", "--yes"]


def test_label_starting_with_dash_stays_a_value():
    from nta.monitor import make_plan

    assert "--label=--yes" in monitor_argv(make_plan("--yes", GAME, "10m", 1))


def test_start_spawns_records_and_says_how_to_stop(env):
    r = start_monitor("หอ", GAME, every="10m", hours=8)
    assert r.tool == "start_monitor" and r.status == "pass", r.summary
    (argv, log_path), = env["spawned"]
    assert argv[:4] == [sys.executable, "-m", "nta", "monitor"]
    assert log_path.parent == env["tmp"] / "monitor-logs"
    assert r.data["pid"] == 4001 and r.data["rounds"] == 48
    assert "4001" in r.summary and "48 รอบ" in r.summary
    assert ("Stop-Process -Id 4001" if sys.platform == "win32" else "kill 4001") in r.summary
    state = json.loads((env["tmp"] / "monitor.json").read_text(encoding="utf-8"))
    assert (state["pid"], state["label"], state["target"]) == (4001, "หอ", GAME)


def test_log_name_cannot_escape_the_log_folder(env):
    start_monitor("../../etc/x", GAME, hours=1)
    (_, log_path), = env["spawned"]
    assert log_path.parent == env["tmp"] / "monitor-logs"
    assert ".." not in log_path.name and "/" not in log_path.name


def test_only_one_monitor_at_a_time(env):
    start_monitor("หอ", GAME, hours=1)
    r = start_monitor("hotspot", GAME, hours=1)
    assert r.status == "fail"
    assert "หอ" in r.summary and "4001" in r.summary  # บอกว่าตัวไหนทำงานอยู่
    assert len(env["spawned"]) == 1


def test_finished_monitor_does_not_block(env):
    start_monitor("หอ", GAME, hours=1)
    env["alive"].clear()  # ตัวแรกจบไปแล้ว
    assert start_monitor("hotspot", GAME, hours=1).status == "pass"


@pytest.mark.parametrize("kwargs", [
    {"every": "1m"}, {"hours": 48}, {"target": "x; rm -rf /"}, {"label": ""}, {"duration": 90},
])
def test_unsafe_values_spawn_nothing(env, kwargs):
    args = {"label": "หอ", "target": GAME} | kwargs
    assert start_monitor(**args).status == "error"
    assert env["spawned"] == []


def test_spawn_failure_leaves_no_state(env):
    env["fail"] = True
    r = start_monitor("หอ", GAME, hours=1)
    assert r.status == "error" and "ไม่มีสิทธิ์" in r.summary
    assert not (env["tmp"] / "monitor.json").exists()


def test_needs_confirmation():
    from nta.confirm import confirm_message, needs_confirm

    assert needs_confirm("start_monitor", {"label": "หอ"})
    assert "เบื้องหลัง" in confirm_message("start_monitor", {"label": "หอ", "hours": 8})
