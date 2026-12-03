"""เทส config — เกณฑ์ตัวเลขอยู่ที่เดียว และ tools ทุกตัวใช้ค่าจากที่นี่ (ไม่ใช่ตัวเลขของตัวเอง)"""

import dataclasses

import pytest

from nta.config import THRESHOLDS as T


def test_values_from_plan_phase_2():
    assert T.router_warn_ms == 10
    assert T.router_jitter_warn_ms == 5
    assert T.loss_warn_pct == 1
    assert T.wifi_weak_dbm == -70
    assert T.bufferbloat_bad_ms == 100


def test_thresholds_cannot_be_changed_by_accident():
    with pytest.raises(dataclasses.FrozenInstanceError):
        T.loss_warn_pct = 50


def test_bufferbloat_bad_is_a_grade_boundary():
    assert T.bufferbloat_bad_ms in T.bufferbloat_grade_ms


@pytest.mark.parametrize(
    ("module", "name", "field"),
    [
        ("nta.tools.connectivity.ping", "LOSS_WARN_PCT", "loss_warn_pct"),
        ("nta.tools.connectivity.ping", "AVG_WARN_MS", "slow_ms"),
        ("nta.tools.connectivity.ping", "JITTER_WARN_MS", "jitter_warn_ms"),
        ("nta.stats", "SPIKE_MS", "spike_ms"),
        ("nta.tools.performance.latency", "SPIKE_WARN_PCT", "spike_warn_pct"),
        ("nta.tools.performance.segment", "ROUTER_WARN_MS", "router_warn_ms"),
        ("nta.tools.performance.segment", "ROUTER_JITTER_WARN_MS", "router_jitter_warn_ms"),
        ("nta.tools.connectivity.wifi", "WEAK_DBM", "wifi_weak_dbm"),
        ("nta.tools.connectivity.wifi", "LOW_RATE_MBPS", "wifi_low_rate_mbps"),
        ("nta.tools.connectivity.traceroute", "JUMP_MS", "traceroute_jump_ms"),
        ("nta.tools.connectivity.dns_check", "SLOW_MS", "dns_slow_ms"),
        ("nta.tools.connectivity.http", "SLOW_MS", "http_slow_ms"),
        ("nta.tools.performance.dns_bench", "SWITCH_GAIN_MS", "dns_switch_gain_ms"),
        ("nta.tools.performance.usage", "BUSY_MBPS", "busy_mbps"),
        ("nta.tools.performance.usage", "IDLE_MBPS", "idle_mbps"),
        ("nta.tools.performance.bandwidth", "SLOW_DOWN_MBPS", "slow_down_mbps"),
        ("nta.tools.performance.bandwidth", "SLOW_UP_MBPS", "slow_up_mbps"),
    ],
)
def test_tools_read_their_numbers_from_config(module, name, field):
    import importlib

    assert getattr(importlib.import_module(module), name) == getattr(T, field)


def test_bufferbloat_grades_come_from_config():
    from nta.tools.performance.bufferbloat import GRADES

    assert tuple(limit for limit, _ in GRADES) == T.bufferbloat_grade_ms
