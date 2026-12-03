"""เทส dns_benchmark — ถามชื่อเดียวกันกับ DNS 4 เจ้า แล้วจัดอันดับตาม median"""

from nta.tools.performance import dns_bench
from nta.tools.performance.dns_bench import dns_benchmark, summarize_dns_benchmark

ROUTER = "192.168.1.1"


def ok(ms, server):
    return {"server": server, "ok": True, "answers": ["203.0.113.1"], "time_ms": ms, "error": None}


def bad(error, server, ms=2000):
    return {"server": server, "ok": False, "answers": [], "time_ms": ms, "error": error}


def run(server, times):
    """ผลของ 1 resolver: ตัวเลข = ตอบใน x ms, ข้อความ = error"""
    return [ok(t, server) if isinstance(t, int) else bad(t, server) for t in times]


def results(system, cf=(12, 11, 13, 12, 12), google=(25, 24, 26, 25, 25), quad9=(40, 41, 39, 40, 40)):
    return {
        "system": run(ROUTER, system),
        "1.1.1.1": run("1.1.1.1", cf),
        "8.8.8.8": run("8.8.8.8", google),
        "9.9.9.9": run("9.9.9.9", quad9),
    }


def row(r, key):
    return next(x for x in r.data["resolvers"] if x["key"] == key)


# ---------- summarize ----------
def test_ranks_by_median_and_passes_when_system_is_close():
    r = summarize_dns_benchmark(results(system=(15, 14, 16, 15, 15)))
    assert r.status == "pass"
    assert r.tool == "dns_benchmark"
    assert [x["key"] for x in r.data["resolvers"]] == ["1.1.1.1", "system", "8.8.8.8", "9.9.9.9"]
    assert row(r, "system")["median_ms"] == 15
    assert row(r, "system")["server"] == ROUTER
    assert r.data["fastest"] == "1.1.1.1"
    assert "ไม่จำเป็นต้องเปลี่ยน" in r.summary


def test_much_slower_system_dns_suggests_fastest_but_does_not_change_it():
    r = summarize_dns_benchmark(results(system=(120, 118, 125, 119, 121)))
    assert r.status == "warn"
    assert "1.1.1.1" in r.summary
    assert "เร็วกว่า 108 ms" in r.summary  # 120 − 12
    assert "ไม่ได้เปลี่ยนให้" in r.summary


def test_median_ignores_failed_queries():
    r = summarize_dns_benchmark(results(system=(15, "timeout", 16, 14, 15)))
    assert row(r, "system")["median_ms"] == 15
    assert row(r, "system")["failed"] == 1


def test_system_dns_dropping_queries_is_warn():
    r = summarize_dns_benchmark(results(system=(15, "timeout", 16, "SERVFAIL", 15)))
    assert r.status == "warn"
    assert "ตอบไม่ได้ 2/5" in r.summary


def test_system_dns_dead_but_public_works_is_fail():
    r = summarize_dns_benchmark(results(system=("timeout",) * 5))
    assert r.status == "fail"
    assert row(r, "system")["median_ms"] is None
    assert r.data["resolvers"][-1]["key"] == "system"  # ตอบไม่ได้เลย = ท้ายตาราง
    assert "router/ISP" in r.summary


def test_public_dns_blocked_but_system_fine_is_pass_with_note():
    blocked = ("timeout",) * 5
    r = summarize_dns_benchmark(
        results(system=(15, 14, 16, 15, 15), cf=blocked, google=blocked, quad9=blocked)
    )
    assert r.status == "pass"
    assert r.data["fastest"] == "system"
    assert "บล็อก DNS ภายนอก" in r.summary


def test_everything_dead_is_fail():
    dead = ("timeout",) * 5
    r = summarize_dns_benchmark(results(system=dead, cf=dead, google=dead, quad9=dead))
    assert r.status == "fail"
    assert r.data["fastest"] is None
    assert "ถาม DNS ไม่ได้เลย" in r.summary


# ---------- dns_benchmark (I/O) ----------
def fake_query(calls):
    def q(server, name, record, timeout):
        calls.append((server, name))
        return ok(10, server or ROUTER)

    return q


def test_asks_every_resolver_every_name(monkeypatch):
    calls = []
    monkeypatch.setattr(dns_bench, "query", fake_query(calls))
    r = dns_benchmark()
    names = dns_bench.NAMES
    assert len(calls) == 4 * len(names)
    assert {s for s, _ in calls} == {None, "1.1.1.1", "8.8.8.8", "9.9.9.9"}
    assert r.data["names"] == list(names)


def test_target_is_added_first(monkeypatch):
    calls = []
    monkeypatch.setattr(dns_bench, "query", fake_query(calls))
    r = dns_benchmark("my-game.example")
    assert r.data["names"][0] == "my-game.example"
    assert len(calls) == 4 * (len(dns_bench.NAMES) + 1)


def test_invalid_target_is_error():
    assert dns_benchmark("bad;name").status == "error"


def test_ip_target_is_error():
    assert dns_benchmark("1.1.1.1").status == "error"
