"""เทส compare.py — เทียบ 2 snapshot (ตัวเลขสมมติ ไม่ใช่เครือข่ายจริง)"""

from datetime import UTC, datetime, timedelta

import pytest

from nta.compare import compare_snapshots
from nta.models import Snapshot, ToolResult

T0 = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)
GAME = "example-game.test"


def segments(a, b, c, jitter_c=3.0, loss_b=0.0):
    rows = [
        {"segment": "A", "median_ms": a, "jitter_ms": 1.0, "loss_pct": 0.0},
        {"segment": "B", "median_ms": b, "jitter_ms": 2.0, "loss_pct": loss_b},
    ]
    if c is not None:
        rows.append({"segment": "C", "median_ms": c, "jitter_ms": jitter_c, "loss_pct": 0.0})
    return ToolResult(tool="segment_latency", target=GAME, status="pass", summary="",
                      data={"segments": rows}, duration_ms=1)


def r(tool, **data):
    return ToolResult(tool=tool, status="pass", summary="", data=data, duration_ms=1)


def snap(label, *, signal=80, seg=None, dns=20.0, nat="cone", target=GAME, minutes=0,
         ssid="TestWiFi", extra=()):
    return Snapshot(
        label=label, taken_at=T0 + timedelta(minutes=minutes), target=target,
        network={"ssid": ssid, "link": "wifi"},
        results=[
            r("wifi_info", signal_pct=signal),
            seg or segments(3.0, 15.0, 48.3),
            r("dns_benchmark", resolvers=[{"key": "system", "median_ms": dns},
                                          {"key": "1.1.1.1", "median_ms": 12.0}]),
            r("stun_nat_check", nat_type=nat),
            *extra,
        ],
    )


def row(cmp, name):
    return next(x for x in cmp.rows if x.name == name)


def test_table_has_both_sides_and_who_is_better():
    cmp = compare_snapshots(snap("หอ"), snap("hotspot", seg=segments(5.0, 22.0, 31.6), signal=60))
    target = row(cmp, "ถึงปลายทาง (C)")
    assert (target.a, target.b, target.unit) == (48.3, 31.6, "ms")
    assert target.better == "b" and target.important  # ต่าง 16.7 ms และ > 20%
    assert row(cmp, "สัญญาณ Wi-Fi").better == "a"  # สัญญาณ: ยิ่งสูงยิ่งดี


def test_small_differences_are_noise_not_a_winner():
    cmp = compare_snapshots(snap("หอ"), snap("hotspot", seg=segments(3.2, 15.4, 47.9)))
    target = row(cmp, "ถึงปลายทาง (C)")
    assert target.better == "same" and not target.important  # 48.3 vs 47.9 = เท่ากัน
    assert row(cmp, "ถึง router (A)").better == "same"  # ต่าง 0.2 ms


def test_notable_lists_only_important_rows_with_numbers():
    cmp = compare_snapshots(snap("หอ"), snap("hotspot", seg=segments(3.0, 15.0, 31.6)))
    assert cmp.notable == ["ถึงปลายทาง (C): hotspot ดีกว่า (31.6 vs 48.3 ms · ต่าง 16.7 ms)"]


def test_text_rows_like_nat_type():
    cmp = compare_snapshots(snap("หอ"), snap("hotspot", nat="symmetric"))
    nat = row(cmp, "NAT type")
    assert (nat.a, nat.b, nat.important, nat.better) == ("cone", "symmetric", True, None)
    assert "NAT type: หอ = cone · hotspot = symmetric" in cmp.notable


def test_rows_missing_on_both_sides_are_hidden():
    cmp = compare_snapshots(snap("หอ"), snap("hotspot"))
    assert "download" not in [x.name for x in cmp.rows]  # ไม่ได้วัด bandwidth ทั้งคู่


def test_fair_comparison_has_no_warnings():
    cmp = compare_snapshots(snap("หอ"), snap("hotspot", minutes=15, ssid="Phone"))
    assert cmp.warnings == []


@pytest.mark.parametrize("b_kwargs, warning", [
    ({"target": "other-game.test"}, "คนละปลายทาง"),
    ({"minutes": 5 * 60}, "ห่างกัน 5 ชม."),
    ({"extra": [r("bandwidth_test", down_mbps=50.0, up_mbps=10.0)]}, "วัดไม่ครบชุดเดียวกัน"),
    ({"signal": 45}, "Wi-Fi เดียวกันแต่สัญญาณต่างกัน 35%"),
])
def test_unfair_comparisons_are_warned(b_kwargs, warning):
    cmp = compare_snapshots(snap("หอ"), snap("หอ", **b_kwargs))
    assert any(warning in w for w in cmp.warnings), cmp.warnings


def test_failed_measurement_is_shown_as_missing_not_zero():
    """C ไม่ตอบ (median None) ต้องเป็น "—" ไม่ใช่ 0 ms ที่ดูเหมือนเร็วสุด"""
    cmp = compare_snapshots(snap("หอ"), snap("hotspot", seg=segments(3.0, 15.0, None)))
    target = row(cmp, "ถึงปลายทาง (C)")
    assert (target.a, target.b, target.better, target.important) == (48.3, None, None, False)
