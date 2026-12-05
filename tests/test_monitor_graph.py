"""เทสกราฟ monitor ใน terminal — sparkline + กราฟแท่งรายชั่วโมง (ข้อมูลสมมติ · เวลา UTC)"""

from datetime import UTC

import pytest
from rich.console import Console
from test_monitor_results import night

from nta.report import render_monitor, sparkline
from nta.store import Store
from nta.tools.history import monitor_results
from nta.tools.history.monitor_results import get_monitor_results


@pytest.mark.parametrize("values, line", [
    ([], ""),
    ([10, 30], "▁█"),                # ต่ำสุด = เตี้ยสุด · สูงสุด = สูงสุด
    ([10, 20, 30], "▁▅█"),
    ([10, None, 30], "▁×█"),         # รอบที่ล่ม = × ไม่ใช่ช่องว่าง
    ([5, 5], "▄▄"),                  # ค่าเท่ากันหมด = ระดับกลาง (ไม่หารด้วย 0)
    ([None], "×"),
])
def test_sparkline(values, line):
    assert sparkline(values) == line


@pytest.fixture
def screen(monkeypatch):
    """ผล get_monitor_results ของคืนตัวอย่าง วาดลงหน้าจอปลอม → คืนบรรทัดข้อความ"""
    monkeypatch.setattr(monitor_results, "TZ", UTC)
    monkeypatch.setattr(monitor_results, "_running_label", lambda: None)
    samples = night()
    with Store(":memory:") as st:
        for x in samples:
            st.add_sample(x)
        result = get_monitor_results("หอ", store=st)
    console = Console(record=True, width=120, color_system=None)
    render_monitor(result, [x.median_ms for x in samples], console)
    return console.export_text().splitlines()


def line_with(lines, text):
    return next(x for x in lines if text in x)


def row(lines, hour):
    """แถวในตาราง (ขึ้นต้นด้วย │) — บรรทัดสรุปด้านบนก็มีเวลาเหมือนกัน"""
    return next(x for x in lines if hour in x and x.startswith("│"))


def test_worst_and_best_hours_are_marked(screen):
    assert "แย่สุด" in row(screen, "22:00")   # มีรอบล่ม + loss 33%
    assert "ดีสุด" in row(screen, "20:00")


def test_slowest_hour_has_the_longest_bar(screen):
    bars = {h: row(screen, h).count("█") for h in ("20:00", "21:00", "22:00")}
    assert bars["21:00"] > bars["20:00"] > 0
    assert bars["21:00"] == max(bars.values())


def test_every_round_sparkline_shows_the_failed_round(screen):
    assert "×" in line_with(screen, "ทุกรอบ")


def test_not_found_result_prints_the_message_only():
    console = Console(record=True, width=120, color_system=None)
    with Store(":memory:") as st:
        result = get_monitor_results("ไม่มี", store=st)
    render_monitor(result, [], console)
    assert "ยังไม่มีผล monitor" in console.export_text()
