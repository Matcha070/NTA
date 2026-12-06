"""เทส segment_latency — วัด router / 1.1.1.1 / ปลายทาง พร้อมกัน แล้วหาว่าช่วงไหนเริ่มแย่ (plan 2.5)"""

from nta.models import ToolResult
from nta.tools.performance import segment
from nta.tools.performance.latency import summarize_latency
from nta.tools.performance.segment import segment_latency, summarize_segments

ROUTER = "192.168.1.1"


def lat(ip, rtts, sent=None):
    """ผล latency_monitor ปลอม สร้างจากตัวเลขสมมติ"""
    return summarize_latency(ip, ip, sent=sent or max(len(rtts), 10), rtts=rtts)


def seg(result, name):
    return next(s for s in result.data["segments"] if s["segment"] == name)


STEADY_ROUTER = [2, 3, 2, 3, 2, 3, 2, 3, 2, 3]  # median 2.5, jitter 1
STEADY_NET = [15, 16, 15, 16, 15, 16, 15, 16, 15, 16]  # median 15.5
FAR_TARGET = [180, 181, 180, 181, 180, 181, 180, 181, 180, 181]  # median 180.5


# ---------- summarize ----------
def test_all_steady_is_pass_and_names_biggest_segment():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", STEADY_NET),
         "target": lat("203.0.113.7", [40] * 10)},
        target="game.example",
    )
    assert r.status == "pass"
    assert r.tool == "segment_latency"
    assert seg(r, "A")["added_ms"] == 2.5
    assert seg(r, "B")["added_ms"] == 13  # 15.5 − 2.5
    assert seg(r, "C")["added_ms"] == 24.5  # 40 − 15.5
    assert r.data["problem_segment"] is None
    assert r.data["worst_segment"] == "C"
    assert "ช่วง C" in r.summary


def test_jittery_router_blames_segment_a_even_if_everything_after_is_bad_too():
    wifi = [3, 40, 5, 60, 4, 35, 6, 50, 3, 45]  # Wi-Fi กระตุก → ทุกจุดถัดไปกระตุกตาม
    net = [15, 55, 17, 75, 16, 50, 18, 65, 15, 60]
    r = summarize_segments(
        {"router": lat(ROUTER, wifi), "internet": lat("1.1.1.1", net)}, target=None
    )
    assert r.status == "warn"
    assert r.data["problem_segment"] == "A"
    assert "ช่วง A" in r.summary
    assert "Wi-Fi" in r.summary


def test_slow_router_over_10ms_blames_a():
    r = summarize_segments(
        {"router": lat(ROUTER, [14] * 10), "internet": lat("1.1.1.1", [30] * 10)}, target=None
    )
    assert r.data["problem_segment"] == "A"
    assert seg(r, "A")["problems"] == ["router ตอบช้า (> 10 ms)"]


def test_router_fine_internet_slow_blames_b():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", [210] * 10)},
        target=None,
    )
    assert r.status == "warn"
    assert r.data["problem_segment"] == "B"
    assert "ISP" in r.summary


def test_isp_adding_150ms_to_1111_blames_b_even_below_general_slow_threshold():
    """scenario isp_slow: 1.1.1.1 มีศูนย์ใกล้บ้าน (anycast) ปกติไม่กี่สิบ ms — +150 ms ที่ช่วง B = ISP ช้า"""
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", [150] * 10)},
        target=None,
    )
    assert r.status == "warn"
    assert r.data["problem_segment"] == "B"
    assert seg(r, "B")["problems"] == ["ISP ช้า: ถึง 1.1.1.1 เพิ่ม 147.5 ms (ปกติไม่เกิน 80 ms)"]


def test_isp_threshold_boundary():
    at = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", [82.5] * 10)}, target=None
    )
    over = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", [83] * 10)}, target=None
    )
    assert seg(at, "B")["added_ms"] == 80 and at.data["problem_segment"] is None
    assert over.data["problem_segment"] == "B"


def test_only_far_target_blames_c():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", STEADY_NET),
         "target": lat("203.0.113.7", FAR_TARGET)},
        target="game.example",
    )
    assert r.status == "warn"
    assert r.data["problem_segment"] == "C"
    assert r.data["worst_segment"] == "C"


def test_internet_unreachable_is_fail_in_b():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", [], sent=10)},
        target=None,
    )
    assert r.status == "fail"
    assert r.data["problem_segment"] == "B"


def test_router_ignoring_ping_is_not_blamed():
    # บาง router ปิดการตอบ ping — ไม่ได้แปลว่า Wi-Fi พัง
    r = summarize_segments(
        {"router": lat(ROUTER, [], sent=10), "internet": lat("1.1.1.1", STEADY_NET)},
        target=None,
    )
    assert r.status == "pass"
    assert r.data["problem_segment"] is None
    assert seg(r, "A")["added_ms"] is None
    assert seg(r, "B")["added_ms"] == 15.5  # รวมช่วง A ไปด้วย เพราะไม่รู้เวลาถึง router
    assert "router ไม่ตอบ ping" in r.summary


def test_target_ignoring_ping_suggests_tcp_latency_not_fail():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", STEADY_NET),
         "target": lat("203.0.113.7", [], sent=10)},
        target="game.example",
    )
    assert r.status == "pass"
    assert r.data["problem_segment"] is None
    assert "tcp_latency" in r.summary


def test_no_gateway_measures_a_and_b_together():
    r = summarize_segments({"internet": lat("1.1.1.1", STEADY_NET)}, target=None)
    assert seg(r, "A")["endpoint"] is None
    assert seg(r, "B")["added_ms"] == 15.5
    assert "ไม่รู้ IP ของ router" in r.summary


def test_target_closer_than_1111_shows_zero_not_negative():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", STEADY_NET),
         "target": lat("203.0.113.7", [8] * 10)},
        target="cdn.example",
    )
    assert seg(r, "C")["added_ms"] == -7.5  # เก็บค่าจริงไว้ใน data
    assert "C (ระยะทาง/server) +0 ms" in r.summary  # แต่แสดงเป็น 0


def test_without_target_there_is_no_segment_c():
    r = summarize_segments(
        {"router": lat(ROUTER, STEADY_ROUTER), "internet": lat("1.1.1.1", STEADY_NET)},
        target=None,
    )
    assert [s["segment"] for s in r.data["segments"]] == ["A", "B"]


# ---------- segment_latency (I/O) ----------
def fake_gateway(ip):
    return lambda: ToolResult(
        tool="get_default_gateway", status="pass" if ip else "fail", summary="",
        data={"gateway": ip}, duration_ms=0,
    )


def fake_monitor(calls):
    def run(target, duration):
        calls.append((target, duration))
        return lat(target, STEADY_NET)

    return run


def test_measures_all_three_points(monkeypatch):
    calls = []
    monkeypatch.setattr(segment, "get_default_gateway", fake_gateway(ROUTER))
    monkeypatch.setattr(segment, "latency_monitor", fake_monitor(calls))
    r = segment_latency("game.example", duration=10)
    assert sorted(calls) == sorted([(ROUTER, 10), ("1.1.1.1", 10), ("game.example", 10)])
    assert r.target == "game.example"


def test_target_1111_is_not_measured_twice(monkeypatch):
    calls = []
    monkeypatch.setattr(segment, "get_default_gateway", fake_gateway(ROUTER))
    monkeypatch.setattr(segment, "latency_monitor", fake_monitor(calls))
    segment_latency("1.1.1.1", duration=5)
    assert len(calls) == 2


def test_no_gateway_skips_router(monkeypatch):
    calls = []
    monkeypatch.setattr(segment, "get_default_gateway", fake_gateway(None))
    monkeypatch.setattr(segment, "latency_monitor", fake_monitor(calls))
    segment_latency(duration=5)
    assert calls == [("1.1.1.1", 5)]


def test_invalid_target_is_error():
    r = segment_latency("bad;host")
    assert r.status == "error"


def test_duration_over_60_is_error():
    r = segment_latency(duration=61)
    assert r.status == "error"
