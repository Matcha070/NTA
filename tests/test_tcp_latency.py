"""เทส tcp_latency — จับมือ TCP หลายครั้งแล้วสรุปเหมือน ping (ใช้แทนเมื่อปลายทางบล็อก ICMP)"""

import socket

import pytest

from nta.tools.performance import tcp_latency as mod
from nta.tools.performance.tcp_latency import summarize_tcp_latency, tcp_latency


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(mod, "PAUSE_S", 0)  # เทสไม่ต้องรอระหว่างครั้ง


@pytest.fixture
def listening_port():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    yield srv.getsockname()[1]
    srv.close()


@pytest.fixture
def closed_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def ok(ms):
    return {"state": "open", "ms": ms, "detail": None}


def bad(state):
    return {"state": state, "ms": None, "detail": None}


# ---------- summarize ----------
def test_steady_handshakes_are_pass():
    r = summarize_tcp_latency("example.com", "203.0.113.7", 443, [ok(20), ok(21), ok(19), ok(20)])
    assert r.status == "pass"
    assert r.tool == "tcp_latency"
    assert r.target == "example.com:443"
    assert r.data["median_ms"] == 20
    assert r.data["received"] == 4
    assert r.data["loss_pct"] == 0
    assert "median 20" in r.summary


def test_some_failed_handshakes_are_warn():
    r = summarize_tcp_latency("example.com", "203.0.113.7", 443, [ok(20), bad("timeout"), ok(21), ok(20)])
    assert r.status == "warn"
    assert r.data["loss_pct"] == 25
    assert "ต่อไม่ติด" in r.summary


def test_slow_median_is_warn():
    r = summarize_tcp_latency("far.example", "203.0.113.7", 443, [ok(220), ok(225), ok(221)])
    assert r.status == "warn"
    assert "ช้า" in r.summary


def test_all_timeouts_is_fail_mentioning_firewall():
    r = summarize_tcp_latency("example.com", "203.0.113.7", 443, [bad("timeout")] * 3)
    assert r.status == "fail"
    assert r.data["state"] == "timeout"
    assert "firewall" in r.summary


def test_all_refused_is_fail_no_service():
    r = summarize_tcp_latency("example.com", "203.0.113.7", 8080, [bad("refused")])
    assert r.status == "fail"
    assert r.data["state"] == "refused"
    assert "ไม่มีบริการ" in r.summary


def test_ipv6_label_has_brackets():
    r = summarize_tcp_latency("2606:4700::1111", "2606:4700::1111", 443, [ok(10)])
    assert r.target == "[2606:4700::1111]:443"


# ---------- tcp_latency (I/O) ----------
def test_real_open_port(listening_port):
    r = tcp_latency("127.0.0.1", port=listening_port, count=3)
    assert r.status == "pass"
    assert r.data["received"] == 3
    assert r.data["sent"] == 3


def test_real_closed_port_stops_after_first_refused(closed_port):
    r = tcp_latency("127.0.0.1", port=closed_port, count=5)
    assert r.status == "fail"
    assert r.data["state"] == "refused"
    assert r.data["sent"] == 1  # refused = ประตูปิดแน่นอน เคาะซ้ำไม่มีประโยชน์


def test_default_port_is_443(monkeypatch):
    seen = []

    def fake(ip, port, timeout):
        seen.append(port)
        return ok(15)

    monkeypatch.setattr(mod, "connect_once", fake)
    r = tcp_latency("127.0.0.1", count=2)
    assert seen == [443, 443]
    assert r.data["port"] == 443


def test_mixed_results_from_network(monkeypatch):
    results = iter([ok(30), bad("timeout"), ok(31), ok(29)])
    monkeypatch.setattr(mod, "connect_once", lambda ip, port, timeout: next(results))
    r = tcp_latency("127.0.0.1", count=4)
    assert r.status == "warn"
    assert r.data["received"] == 3


@pytest.mark.parametrize(
    "kwargs",
    [{"target": "bad;host"}, {"target": "1.1.1.1", "port": 0}, {"target": "1.1.1.1", "count": 11}],
)
def test_invalid_input_is_error(kwargs):
    assert tcp_latency(**kwargs).status == "error"


def test_dns_failure_is_fail(monkeypatch):
    def boom(host):
        raise OSError("nope")

    monkeypatch.setattr(mod, "_resolve", boom)
    r = tcp_latency("no-such-host.example")
    assert r.status == "fail"
    assert "DNS" in r.summary
