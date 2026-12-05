"""เทส monitor.py — วัดซ้ำทุก N นาที (นาฬิกาปลอม: ไม่รอจริง ไม่ ping จริง)"""

from datetime import UTC, datetime, timedelta

import pytest

from nta.models import ToolResult
from nta.monitor import make_plan, parse_every, run_monitor, validate_hours, validate_label
from nta.store import Store
from nta.validation import InvalidInput

T0 = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)


# ---------- ตรวจค่า (กฎความปลอดภัยข้อ 3) ----------
@pytest.mark.parametrize("text, seconds", [
    ("10m", 600), ("5m", 300), ("1h", 3600), ("300s", 300), (" 15M ", 900), ("24h", 86400),
])
def test_parse_every(text, seconds):
    assert parse_every(text) == seconds


@pytest.mark.parametrize("text", ["4m", "299s", "25h", "10", "abc", "", "-10m", "1.5h", "10m;ls"])
def test_parse_every_rejects(text):
    with pytest.raises(InvalidInput):
        parse_every(text)


@pytest.mark.parametrize("hours", [0, -1, 24.5, float("nan")])
def test_hours_out_of_range(hours):
    with pytest.raises(InvalidInput):
        validate_hours(hours)


def test_hours_ok():
    assert validate_hours(0.5) == 0.5
    assert validate_hours(24) == 24


def test_label():
    assert validate_label("  หอ  ") == "หอ"
    for bad in ["", "   ", "x" * 41, "หอ\nชั้น 3"]:
        with pytest.raises(InvalidInput):
            validate_label(bad)


def test_plan_counts_rounds():
    plan = make_plan("หอ", "example-game.test", "10m", 8)
    assert (plan.every_s, plan.rounds, plan.round_s) == (600, 48, 20)  # 0, 10, ..., 470 นาที
    assert plan.data_kb == 144  # 48 รอบ × 20 ping × 150 byte — data น้อยมาก
    assert make_plan("หอ", "example-game.test", "1h", 0.5).rounds == 1  # สั้นกว่า 1 รอบ = วัดครั้งเดียว


@pytest.mark.parametrize("kwargs", [
    {"target": "x; rm -rf /"}, {"every": "1m"}, {"hours": 48}, {"round_s": 90}, {"label": ""},
])
def test_plan_rejects_bad_values(kwargs):
    args = {"label": "หอ", "target": "example-game.test", "every": "10m", "hours": 1} | kwargs
    with pytest.raises(InvalidInput):
        make_plan(**args)


# ---------- loop วัด ----------
class FakeClock:
    """นาฬิกาปลอม: sleep แค่บวกเวลา · การวัดแต่ละรอบกินเวลา 20 วิ"""

    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []
        self.measured: list[tuple[str, int, float]] = []

    def monotonic(self) -> float:
        return self.t

    def now(self) -> datetime:
        return T0 + timedelta(seconds=self.t)

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s

    def measure(self, target: str, duration: int) -> ToolResult:
        self.measured.append((target, duration, self.t))
        self.t += duration
        if len(self.measured) == 2:  # รอบ 2 เน็ตล่ม
            return ToolResult(tool="latency_monitor", target=target, status="fail",
                              summary="ไม่ตอบ", data={"loss_pct": 100.0}, duration_ms=20_000)
        return ToolResult(tool="latency_monitor", target=target, status="pass", summary="ok",
                          data={"median_ms": 30.0, "p95_ms": 41.0, "jitter_ms": 2.0,
                                "loss_pct": 0.0, "spikes": []}, duration_ms=20_000)


def run(plan, clock, store, **kw):
    return run_monitor(plan, store, measure=clock.measure, clock=clock.monotonic,
                       now=clock.now, sleep=clock.sleep, **kw)


@pytest.fixture
def store():
    with Store(":memory:") as s:
        yield s


def test_rounds_follow_the_schedule_without_drift(store):
    clock = FakeClock()
    plan = make_plan("หอ", "example-game.test", "10m", 0.5)  # 3 รอบ
    run(plan, clock, store)
    assert [t for _, _, t in clock.measured] == [0, 600, 1200]  # ตรงเวลาเป๊ะ ไม่เลื่อนทีละ 20 วิ
    assert clock.sleeps == [580, 580]  # ไม่หลับหลังรอบสุดท้าย


def test_every_round_is_saved_including_the_failed_one(store):
    clock = FakeClock()
    seen = []
    samples = run(make_plan("หอ", "example-game.test", "10m", 0.5), clock, store,
                  on_sample=lambda i, s: seen.append((i, s.status)))
    assert seen == [(0, "pass"), (1, "fail"), (2, "pass")]
    saved = store.samples("หอ")
    assert saved == samples
    assert [s.taken_at for s in saved] == [T0, T0 + timedelta(minutes=10), T0 + timedelta(minutes=20)]
    assert saved[1].loss_pct == 100.0 and saved[1].median_ms is None


def test_stopping_midway_keeps_what_was_measured(store):
    """Ctrl+C ระหว่างรอ = KeyboardInterrupt → รอบที่วัดแล้วยังอยู่ใน store"""
    clock = FakeClock()

    def sleep(s):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_monitor(make_plan("หอ", "example-game.test", "10m", 1), store, measure=clock.measure,
                    clock=clock.monotonic, now=clock.now, sleep=sleep)
    assert len(store.samples("หอ")) == 1
