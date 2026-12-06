"""เทส lab/run_eval.py — ส่วนที่ไม่ต้องมี Docker/Ollama (บท, ให้คะแนน, ตาราง, วนรอบ)"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

LAB = Path(__file__).parent.parent / "lab"
sys.path.insert(0, str(LAB))  # run_eval import scenarios แบบรันเป็นสคริปต์ในโฟลเดอร์ lab
_spec = importlib.util.spec_from_file_location("lab_run_eval", LAB / "run_eval.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)


def result(cause, reported=True, **extra):
    return {"cause": cause, "reported": reported, "tool_calls": 4, "seconds": 30.5,
            "guardrails": {"nudges": 1, "blocked": 2}, "asked_summary": 1, "unverified": ["42"],
            **extra}


def test_every_scenario_has_an_exam_plus_compare_two():
    assert set(ev.EXAMS) == set(ev.sc.SCENARIOS) | {"compare_two"}
    assert set(ev.FAULTS) == set(ev.sc.SCENARIOS)


def test_compare_two_script_switches_to_the_hotspot_gateway():
    script = ev.EXAMS["compare_two"].script()
    assert script["switch_to"] == ev.sc.HOTSPOT_GW and script["switch_say"] == ev.SWITCH_SAY
    assert "หอ" in script["follow_up"]  # ถูกถามว่าต่ออะไรอยู่ → ตอบตรงคำถาม
    assert ev.EXAMS["dns_down"].script() == {"say": ev.WEB_DOWN}


@pytest.mark.parametrize(("cause", "labels", "mark"), [
    ("เน็ตหอดีกว่า hotspot ชัดเจน", ["dorm", "hotspot"], "✅"),
    ("Hotspot ปิงสูงกว่าและกระตุก", ["หอ", "hotspot"], "✅"),
    ("hotspot ดีกว่าหอ", ["dorm", "hotspot"], "❌"),
    # ลองจริง: "hotspot มือถือมีปัญหาหลัก 3 อย่าง" = hotspot แย่กว่า → ถูก · "ไม่มีปัญหา" ต้องไม่นับ
    ("hotspot มือถือมีปัญหาหลัก 3 อย่าง", ["dorm", "hotspot"], "✅"),
    ("hotspot ไม่มีปัญหาเลย", ["dorm", "hotspot"], "❌"),
    # ลองจริงรอบ 2: ตอบเป็นรายการ markdown → คำตัดสินอยู่บรรทัดถัดไป
    ("**Hotspot มือถือ:**  \n   - มี latency สูง (73.5 ms)", ["dorm", "hotspot"], "✅"),
    ("เน็ตหอดีกว่า", ["dorm"], "❌"),  # วัดเครือข่ายเดียว = เดา
])
def test_score_compare_two_needs_the_right_winner_and_both_networks(cause, labels, mark):
    assert ev.score("compare_two", result(cause, labels=labels)) == mark


def test_row_shows_whether_compare_snapshots_was_used():
    assert ev.row("compare_two", "m", result("x", tools=["compare_snapshots"]))["compared"] is True
    assert ev.row("compare_two", "m", result("x", tools=["run_test_suite"]))["compared"] is False


@pytest.mark.parametrize(("name", "cause", "mark"), [
    ("dns_down", "DNS ของบ้านล่ม\nDNS ของ router", "✅"),
    ("dns_down", "firewall บล็อก port 443", "❌"),
    ("port_blocked", "Firewall ทิ้ง Port 443", "✅"),
    ("udp_blocked", "UDP ถูกบล็อก", "✅"),
    ("isp_slow", "ช่วง B ช้า (ผู้ให้บริการ)", "✅"),
    ("bufferbloat", "Bufferbloat: ปิงพุ่งตอนโหลด", "✅"),
])
def test_score_reads_the_conclusion(name, cause, mark):
    assert ev.score(name, result(cause)) == mark


def test_score_flags_no_report_and_errors():
    assert ev.score("dns_down", result("น่าจะเป็น DNS", reported=False)) == "⚠️✅"
    assert ev.score("dns_down", result("ไม่รู้", reported=False)) == "⚠️❌"
    assert ev.score("dns_down", {"error": "boom"}) == "💥"


def test_driver_argv_passes_model_as_env_and_rejects_odd_names():
    argv = ev.driver_argv("qwen3:8b")
    assert argv[:5] == ["docker", "exec", "-i", "-e", "NTA_MODEL=qwen3:8b"]
    assert argv[-2:] == ["python", ev.DRIVER]
    for bad in ["qwen3; rm -rf /", "", "-e X=1", "a b"]:
        with pytest.raises(ValueError):
            ev.driver_argv(bad)


def test_talk_reads_last_json_line(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["input"] = json.loads(kw["input"])
        return SimpleNamespace(returncode=0, stdout='noise\n{"cause": "DNS", "reported": true}\n',
                               stderr="")
    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    out = ev.talk("qwen3:8b", ev.EXAMS["dns_down"])
    assert out == {"cause": "DNS", "reported": True}
    assert seen["input"] == {"say": ev.WEB_DOWN}


@pytest.mark.parametrize("fake", [
    lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="no such container"),
    lambda *a, **k: SimpleNamespace(returncode=0, stdout="not json", stderr=""),
    lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("docker", 1)),
])
def test_talk_turns_failures_into_error(monkeypatch, fake):
    monkeypatch.setattr(ev.subprocess, "run", fake)
    assert "error" in ev.talk("qwen3:8b", ev.EXAMS["dns_down"])


def test_table_has_rows_and_score_per_model():
    rows = [ev.row("dns_down", "m1", result("DNS ล่ม")), ev.row("web_500", "m1", result("DNS"))]
    text = ev.table(rows)
    assert "| dns_down | m1 | ✅ | 4 | 30.5 | 1 | 2 | 1 | 1 | DNS ล่ม |" in text
    assert "**m1: วินิจฉัยถูก 1/2** · ถูกพร้อมการ์ดรายงาน 1/2" in text


def test_run_resets_and_saves_even_when_interrupted(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ev, "OUT_DIR", tmp_path)
    monkeypatch.setattr(ev.sc, "apply", lambda name: calls.append(("apply", name)))
    monkeypatch.setattr(ev.sc, "reset", lambda: calls.append(("reset",)))
    monkeypatch.setattr(ev.sc, "SCENARIOS", {"dns_down": None, "web_500": None})
    answers = [result("DNS"), KeyboardInterrupt()]

    def fake_talk(model, exam):
        a = answers.pop(0)
        if isinstance(a, BaseException):
            raise a
        return a
    monkeypatch.setattr(ev, "talk", fake_talk)
    with pytest.raises(KeyboardInterrupt):
        ev.run(["m1"], ["dns_down", "web_500"])
    assert calls == [("apply", "dns_down"), ("apply", "web_500"), ("reset",)]
    saved = json.loads(next(tmp_path.glob("eval-*.json")).read_text(encoding="utf-8"))
    assert [r["scenario"] for r in saved] == ["dns_down"]


def test_main_rejects_unknown_scenario(capsys):
    assert ev.main(["--only", "dns_down,nope"]) == 2
    assert "nope" in capsys.readouterr().out


def test_compare_two_row_says_if_the_compare_tool_was_used():
    r = ev.row("compare_two", "m", result("หอดีกว่า", tools=["run_test_suite"]))
    assert r["cause"].startswith("[compare_snapshots ✗] หอดีกว่า")
    assert not ev.row("dns_down", "m", result("DNS"))["cause"].startswith("[")


def test_each_finished_exam_is_on_disk_before_the_next_starts(monkeypatch, tmp_path):
    # process ถูกปิดทิ้ง = finally ไม่ทำงาน → ข้อที่เสร็จแล้วต้องอยู่ในไฟล์อยู่แล้ว
    monkeypatch.setattr(ev, "OUT_DIR", tmp_path)
    monkeypatch.setattr(ev.sc, "apply", lambda name: None)
    monkeypatch.setattr(ev.sc, "reset", lambda: None)
    monkeypatch.setattr(ev.sc, "SCENARIOS", {"dns_down": None, "web_500": None})
    seen_on_disk = []

    def fake_talk(model, exam):
        files = list(tmp_path.glob("eval-*.json"))
        seen_on_disk.append(len(json.loads(files[0].read_text(encoding="utf-8"))) if files else 0)
        return result("DNS")
    monkeypatch.setattr(ev, "talk", fake_talk)
    ev.run(["m1"], ["dns_down", "web_500"])
    assert seen_on_disk == [0, 1]
    assert len(list(tmp_path.glob("eval-*.json"))) == 1  # ไฟล์เดียวต่อรอบ เขียนทับเพิ่มทีละข้อ


@pytest.mark.parametrize(("fake", "says"), [
    (lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()), "Docker Desktop"),
    (lambda *a, **k: SimpleNamespace(returncode=1, stdout=""), "Docker Desktop"),
    (lambda *a, **k: SimpleNamespace(returncode=0, stdout="nta-lab-client-1\n"), "hotspot"),
])
def test_lab_ready_explains_what_is_missing(monkeypatch, fake, says):
    monkeypatch.setattr(ev.subprocess, "run", fake)
    assert says in ev.lab_ready()


def test_lab_ready_when_every_box_is_up(monkeypatch):
    names = "\n".join(ev.sc.container(b) for b in
                      ("client", "router", "hotspot", "dns", "inet", "web", "ollama-proxy"))
    monkeypatch.setattr(ev.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout=names))
    assert ev.lab_ready() is None


def test_main_stops_before_running_when_the_lab_is_down(monkeypatch, capsys):
    monkeypatch.setattr(ev, "lab_ready", lambda: "Docker ไม่ตอบ — เปิด Docker Desktop ก่อน")
    monkeypatch.setattr(ev, "run", lambda *a: pytest.fail("ไม่ควรเริ่มรัน"))
    assert ev.main(["--only", "dns_down"]) == 3
    assert "Docker Desktop" in capsys.readouterr().out
