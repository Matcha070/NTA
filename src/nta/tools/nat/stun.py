"""stun_nat_check — ถาม STUN server 2 ตัวผ่าน UDP ว่า "เห็นเรามาจาก IP:port อะไร" แล้วเทียบ

STUN Binding (RFC 5389) เขียนเองด้วย socket:
  คำถาม = header 20 byte: type 0x0001 | length 0 | magic cookie 0x2112A442 | transaction ID 12 byte
  คำตอบ = type 0x0101 + attribute XOR-MAPPED-ADDRESS (port ⊕ 0x2112, IP ⊕ cookie)
  — XOR ไว้กัน router บางตัวที่ "ช่วย" แก้เลข IP ใน packet ทิ้ง

NAT type (ใช้ socket เดียวกันถาม 2 server):
  port ที่โลกเห็นเหมือนกัน → cone (router ใช้ประตูเดิม) → P2P ง่าย
  ต่างกัน → symmetric (คุยคนละที่ได้ประตูใหม่) → P2P ยาก เกมจับคู่ช้า/voice ต้องผ่าน relay
ความเป็นส่วนตัว: คำตอบมี public IP → เก็บแบบปิดบางส่วนเท่านั้น (IP เต็มดูที่ public_ip_info ⚠️)
"""

import ipaddress
import os
import socket
import struct
import time

import psutil

from nta.models import ToolResult

TOOL = "stun_nat_check"
COOKIE = 0x2112A442
BINDING_REQUEST, BINDING_SUCCESS = 0x0001, 0x0101
ATTR_MAPPED, ATTR_XOR_MAPPED = 0x0001, 0x0020
SERVERS = (("stun.l.google.com", 19302), ("stun.cloudflare.com", 3478))
WAIT_S = 1.5
TRIES = 2  # UDP หายได้ → ถามซ้ำ (แย่สุด 2 server × 2 × 1.5 = 6 วิ)
CGNAT_HINT = " · ℹ️ STUN ดู CGNAT ไม่ได้ — ดู traceroute ว่ามี hop 100.64.x.x ไหม"


def build_request(txid: bytes) -> bytes:
    return struct.pack("!HHI", BINDING_REQUEST, 0, COOKIE) + txid


def parse_response(data: bytes, txid: bytes) -> tuple[str, int] | None:
    """คืน (IP, port) ที่ server เห็น — หรือ None ถ้าไม่ใช่คำตอบที่ถูกต้องของคำถามนี้"""
    if len(data) < 20:
        return None
    mtype, length, cookie = struct.unpack("!HHI", data[:8])
    if mtype != BINDING_SUCCESS or cookie != COOKIE or data[8:20] != txid:
        return None
    found: dict[int, tuple[str, int]] = {}
    i, end = 20, min(len(data), 20 + length)
    while i + 4 <= end:
        atype, alen = struct.unpack("!HH", data[i : i + 4])
        value = data[i + 4 : i + 4 + alen]
        if atype in (ATTR_MAPPED, ATTR_XOR_MAPPED) and len(value) >= 8 and value[1] == 0x01:
            port = struct.unpack("!H", value[2:4])[0]
            ip_int = struct.unpack("!I", value[4:8])[0]
            if atype == ATTR_XOR_MAPPED:
                port ^= COOKIE >> 16
                ip_int ^= COOKIE
            found[atype] = (str(ipaddress.IPv4Address(ip_int)), port)
        i += 4 + alen + (-alen % 4)  # attribute เติม padding ให้ครบทีละ 4 byte
    return found.get(ATTR_XOR_MAPPED) or found.get(ATTR_MAPPED)


def mask_ip(ip: str) -> str:
    parts = ip.split(".")
    return ".".join(parts[:2] + ["x", "x"]) if len(parts) == 4 else "x"


def summarize_stun(
    local: tuple[str, int], answers: list[dict], local_ips: list[str], duration_ms: int = 0
) -> ToolResult:
    """local = (IP, port) ของ socket ในเครื่อง · answers = [{"server", "mapped": (IP, port)|None}]"""
    got = [a["mapped"] for a in answers if a["mapped"]]
    shown = [
        {"server": a["server"], "mapped": f"{mask_ip(a['mapped'][0])}:{a['mapped'][1]}" if a["mapped"] else None}
        for a in answers
    ]
    port_preserved = bool(got) and all(port == local[1] for _, port in got)
    public_masked = mask_ip(got[0][0]) if got else None

    if not got:
        status, nat_type = "fail", "unknown"
        summary = (
            f"STUN server ไม่ตอบเลย ({len(answers)} ตัว) — เครือข่ายนี้น่าจะบล็อก UDP ขาออก: "
            "เกม/voice chat ที่ใช้ UDP จะมีปัญหา (ถ้าไม่ใช่เครือข่ายของเรา ให้แจ้งผู้ดูแล)"
        )
    elif any(ip in local_ips for ip, _ in got):
        status, nat_type = "pass", "none"
        summary = (
            "UDP ออกเน็ตได้ ✓ · ไม่มี NAT — เครื่องนี้ได้ public IP ตรงๆ "
            "(ใครก็ส่งเข้าเครื่องได้ ควรเปิด firewall ไว้)"
        )
    else:
        seen = f"โลกเห็นเราเป็น {public_masked}:{got[0][1]}"
        if len(got) < 2:
            status, nat_type = "warn", "unknown"
            summary = f"UDP ออกเน็ตได้ ✓ · {seen} — แต่มี server ตอบแค่ตัวเดียว ยังบอก NAT type ไม่ได้"
        elif len(set(got)) == 1:
            status, nat_type = "pass", "cone"
            summary = (
                f"UDP ออกเน็ตได้ ✓ · {seen} (STUN {len(got)} ตัวเห็นตรงกัน) "
                "→ NAT แบบ cone: เกม/voice ต่อ P2P ได้ง่าย"
            )
            if port_preserved:
                summary += " · router คงเลข port เดิมไว้"
        else:
            status, nat_type = "warn", "symmetric"
            ports = ", ".join(str(p) for _, p in got)
            summary = (
                f"UDP ออกเน็ตได้ ✓ แต่ server แต่ละตัวเห็นเราคนละ port ({ports}) "
                "→ symmetric NAT (เข้มงวด): P2P ยาก เกมจับคู่ช้า/voice อาจต้องผ่าน relay "
                "(มักเจอใน CGNAT, หอพัก, เน็ตมือถือ)"
            )
        summary += CGNAT_HINT

    return ToolResult(
        tool=TOOL,
        status=status,
        summary=summary,
        data={
            "udp_ok": bool(got),
            "nat_type": nat_type,
            "port_preserved": port_preserved,
            "public_ip_masked": public_masked,
            "local_port": local[1],
            "answers": shown,
        },
        duration_ms=duration_ms,
    )


def _binding(sock: socket.socket, host: str, port: int) -> tuple[str, int] | None:
    """ส่ง Binding Request ไป 1 server (ถามซ้ำได้ TRIES ครั้ง) — ไม่ raise"""
    try:
        server_ip = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)[0][4][0]
    except OSError:
        return None
    for _ in range(TRIES):
        txid = os.urandom(12)
        try:
            sock.sendto(build_request(txid), (server_ip, port))
            deadline = time.perf_counter() + WAIT_S
            while (left := deadline - time.perf_counter()) > 0:
                sock.settimeout(left)
                data, _ = sock.recvfrom(2048)
                mapped = parse_response(data, txid)
                if mapped:
                    return mapped
        except (TimeoutError, OSError):
            continue
    return None


def _local_ips() -> list[str]:
    return [
        a.address
        for addrs in psutil.net_if_addrs().values()
        for a in addrs
        if a.family == socket.AF_INET
    ]


def stun_nat_check() -> ToolResult:
    """ถาม STUN server 2 ตัวจาก socket UDP เดียวกัน แล้วเทียบ IP:port ที่แต่ละตัวเห็น"""
    t0 = time.perf_counter()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", 0))  # port 0 = ให้ระบบเลือก port ว่าง
        local = sock.getsockname()
        answers = [{"server": f"{h}:{p}", "mapped": _binding(sock, h, p)} for h, p in SERVERS]
    return summarize_stun(local, answers, _local_ips(), int((time.perf_counter() - t0) * 1000))
