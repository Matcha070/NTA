"""เทสสถิติที่ใช้ร่วมกัน — ตัวเลขชุดเดียวกับการบ้านคำนวณมือของ Matcha (Phase 1B)"""

from nta.stats import find_spikes, latency_stats, spread_stats

HOMEWORK = [20, 22, 21, 180, 23, 20]  # spike ครั้งเดียวที่ครั้งที่ 4


def test_homework_avg_and_jitter():
    s = latency_stats(HOMEWORK)
    assert s["avg_ms"] == 47.7  # 286 / 6 — spike ดึงค่าเฉลี่ยขึ้นเกินเท่าตัว
    assert s["jitter_ms"] == 64.4  # (2 + 1 + 159 + 157 + 3) / 5


def test_homework_median_and_p95():
    s = spread_stats(HOMEWORK)
    assert s["median_ms"] == 21.5  # เรียงแล้ว [20, 20, 21, 22, 23, 180] → (21 + 22) / 2
    assert s["p95_ms"] == 180


def test_odd_count_median():
    assert spread_stats([30, 10, 20])["median_ms"] == 20


def test_spread_empty():
    assert spread_stats([]) == {"median_ms": None, "p95_ms": None}


def test_spikes_are_far_above_median():
    # ช้ากว่าค่ากลาง ≥ 50 ms = spike → ครั้งที่ 4 (index 3)
    assert find_spikes(HOMEWORK) == [{"index": 3, "ms": 180}]


def test_no_spikes_when_steady():
    assert find_spikes([20, 25, 30, 22]) == []
    assert find_spikes([]) == []
