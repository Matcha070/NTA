"""เทส stun_nat_check — สร้าง/อ่าน packet STUN (RFC 5389) และสรุป NAT type จากคำตอบ 2 server"""

import struct

import pytest

from nta.tools.nat import stun
from nta.tools.nat.stun import (
    COOKIE,
    build_request,
    mask_ip,
    parse_response,
    stun_nat_check,
    summarize_stun,
)

TXID = bytes(range(12))
PUBLIC = "198.51.100.23"  # IP ตัวอย่างสำหรับเอกสาร (RFC 5737) — ไม่ใช่ของใคร


def xor_mapped(ip: str, port: int) -> bytes:
    """attribute XOR-MAPPED-ADDRESS: port ⊕ 0x2112, IP ⊕ magic cookie"""
    ip_int = struct.unpack("!I", bytes(int(x) for x in ip.split(".")))[0]
    value = struct.pack("!BBHI", 0, 0x01, port ^ (COOKIE >> 16), ip_int ^ COOKIE)
    return struct.pack("!HH", 0x0020, len(value)) + value


def plain_mapped(ip: str, port: int) -> bytes:
    """attribute MAPPED-ADDRESS แบบเก่า (ไม่ XOR)"""
    value = struct.pack("!BBH", 0, 0x01, port) + bytes(int(x) for x in ip.split("."))
    return struct.pack("!HH", 0x0001, len(value)) + value


def response(*attrs: bytes, txid: bytes = TXID, mtype: int = 0x0101) -> bytes:
    body = b"".join(attrs)
    return struct.pack("!HHI", mtype, len(body), COOKIE) + txid + body


def software(text: bytes) -> bytes:
    """attribute อื่นที่ต้องข้าม — ความยาวไม่ลงตัว 4 จึงมี padding"""
    return struct.pack("!HH", 0x8022, len(text)) + text + b"\0" * (-len(text) % 4)


# ---------- packet ----------
def test_request_is_20_byte_binding_header():
    req = build_request(TXID)
    assert len(req) == 20
    assert struct.unpack("!HHI", req[:8]) == (0x0001, 0, COOKIE)
    assert req[8:] == TXID


def test_parse_xor_mapped_address():
    assert parse_response(response(xor_mapped(PUBLIC, 51234)), TXID) == (PUBLIC, 51234)


def test_parse_skips_padded_attributes_before_the_address():
    pkt = response(software(b"abc"), xor_mapped(PUBLIC, 40000))
    assert parse_response(pkt, TXID) == (PUBLIC, 40000)


def test_parse_falls_back_to_plain_mapped_address():
    assert parse_response(response(plain_mapped(PUBLIC, 3478)), TXID) == (PUBLIC, 3478)


def test_wrong_transaction_id_is_rejected():
    # packet ที่ไม่ใช่คำตอบของคำถามเรา (เช่นของปลอม/ของเก่า) ต้องไม่เชื่อ
    assert parse_response(response(xor_mapped(PUBLIC, 1), txid=b"x" * 12), TXID) is None


@pytest.mark.parametrize("pkt", [b"", b"garbage", response(xor_mapped(PUBLIC, 1), mtype=0x0111)])
def test_garbage_or_error_response_is_none(pkt):
    assert parse_response(pkt, TXID) is None


def test_mask_ip_hides_last_two_parts():
    assert mask_ip("198.51.100.23") == "198.51.x.x"


# ---------- summarize ----------
LOCAL = ("192.168.1.5", 51234)


def answers(*mapped):
    return [{"server": f"stun{i}", "mapped": m} for i, m in enumerate(mapped)]


def test_same_mapping_on_both_servers_is_cone_nat_pass():
    r = summarize_stun(LOCAL, answers((PUBLIC, 51234), (PUBLIC, 51234)), ["192.168.1.5"])
    assert r.status == "pass"
    assert r.tool == "stun_nat_check"
    assert r.data["udp_ok"] is True
    assert r.data["nat_type"] == "cone"
    assert r.data["port_preserved"] is True
    assert "cone" in r.summary


def test_different_ports_is_symmetric_nat_warn():
    r = summarize_stun(LOCAL, answers((PUBLIC, 40001), (PUBLIC, 40777)), ["192.168.1.5"])
    assert r.status == "warn"
    assert r.data["nat_type"] == "symmetric"
    assert "P2P" in r.summary


def test_mapped_equals_local_ip_means_no_nat():
    r = summarize_stun(("203.0.113.9", 5000), answers(("203.0.113.9", 5000)) * 2, ["203.0.113.9"])
    assert r.data["nat_type"] == "none"
    assert r.status == "pass"


def test_no_answers_means_udp_blocked_fail():
    r = summarize_stun(LOCAL, answers(None, None), ["192.168.1.5"])
    assert r.status == "fail"
    assert r.data["udp_ok"] is False
    assert "UDP" in r.summary


def test_only_one_answer_cannot_classify():
    r = summarize_stun(LOCAL, answers((PUBLIC, 51234), None), ["192.168.1.5"])
    assert r.status == "warn"
    assert r.data["udp_ok"] is True
    assert r.data["nat_type"] == "unknown"


def test_full_public_ip_never_appears_in_result():
    r = summarize_stun(LOCAL, answers((PUBLIC, 51234), (PUBLIC, 51234)), ["192.168.1.5"])
    dumped = r.model_dump_json()
    assert PUBLIC not in dumped
    assert "198.51.x.x" in dumped


def test_cgnat_hint_is_given():
    r = summarize_stun(LOCAL, answers((PUBLIC, 51234), (PUBLIC, 51234)), ["192.168.1.5"])
    assert "CGNAT" in r.summary


# ---------- stun_nat_check (I/O) ----------
def test_uses_one_socket_for_both_servers(monkeypatch):
    seen = []

    def fake_binding(sock, host, port):
        seen.append((sock.getsockname()[1], host))
        return (PUBLIC, sock.getsockname()[1])

    monkeypatch.setattr(stun, "_binding", fake_binding)
    r = stun_nat_check()
    assert len(seen) == len(stun.SERVERS)
    assert len({local_port for local_port, _ in seen}) == 1  # socket เดียวกัน = เทียบกันได้
    assert r.data["nat_type"] == "cone"
