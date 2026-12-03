"""เทส tcp_port_check — open/refused ใช้ socket จริงบน 127.0.0.1, timeout/unreachable จำลอง"""

import errno
import socket

import pytest

from nta.tools.connectivity import tcp
from nta.tools.connectivity.tcp import tcp_port_check


@pytest.fixture
def listening_port():
    """เปิด server จิ๋วรอที่ 127.0.0.1:<port ว่าง>"""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))  # port 0 = ให้ระบบเลือก port ว่างให้
    srv.listen()
    yield srv.getsockname()[1]
    srv.close()


@pytest.fixture
def closed_port():
    """port ที่ไม่มีใครรออยู่แน่นอน"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_open_port(listening_port):
    r = tcp_port_check("127.0.0.1", listening_port)
    assert r.status == "pass"
    assert r.tool == "tcp_port_check"
    assert r.target == f"127.0.0.1:{listening_port}"
    assert r.data["state"] == "open"
    assert r.data["connect_ms"] >= 0


def test_refused_port(closed_port):
    r = tcp_port_check("127.0.0.1", closed_port)
    assert r.status == "fail"
    assert r.data["state"] == "refused"
    assert "ไม่มีบริการ" in r.summary


def fake_connect(exc):
    def connect(address, timeout):
        raise exc

    return connect


def test_timeout(monkeypatch):
    monkeypatch.setattr(tcp.socket, "create_connection", fake_connect(TimeoutError()))
    r = tcp_port_check("192.0.2.1", 443)
    assert r.status == "fail"
    assert r.data["state"] == "timeout"
    assert "firewall" in r.summary


@pytest.mark.parametrize("code", [errno.ENETUNREACH, errno.EHOSTUNREACH])
def test_unreachable(monkeypatch, code):
    monkeypatch.setattr(tcp.socket, "create_connection", fake_connect(OSError(code, "unreachable")))
    r = tcp_port_check("192.0.2.1", 443)
    assert r.status == "fail"
    assert r.data["state"] == "unreachable"


def test_connects_to_resolved_ip(monkeypatch):
    seen = {}

    class Conn:
        def close(self):
            pass

    def connect(address, timeout):
        seen["address"] = address
        return Conn()

    monkeypatch.setattr(tcp, "_resolve", lambda host: "20.0.0.1")
    monkeypatch.setattr(tcp.socket, "create_connection", connect)
    r = tcp_port_check("github.com", 443)
    assert seen["address"] == ("20.0.0.1", 443)
    assert r.status == "pass"
    assert "github.com" in r.summary and "20.0.0.1" in r.summary


def test_dns_failure(monkeypatch):
    def broken(host):
        raise OSError("no such host")

    monkeypatch.setattr(tcp, "_resolve", broken)
    r = tcp_port_check("no-such-name.invalid", 443)
    assert r.status == "fail"
    assert "DNS" in r.summary


@pytest.mark.parametrize("port", [0, 65536, -1, "443", True, None])
def test_bad_port_never_connects(monkeypatch, port):
    monkeypatch.setattr(tcp.socket, "create_connection", fake_connect(AssertionError("ห้ามต่อ")))
    r = tcp_port_check("127.0.0.1", port)
    assert r.status == "error"


@pytest.mark.parametrize("target", ["google.com; rm -rf /", "-t", ""])
def test_bad_target_never_connects(monkeypatch, target):
    monkeypatch.setattr(tcp.socket, "create_connection", fake_connect(AssertionError("ห้ามต่อ")))
    r = tcp_port_check(target, 443)
    assert r.status == "error"
