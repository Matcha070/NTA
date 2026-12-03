"""tcp_port_check — ขั้น [5] ของ bottom-up: เคาะประตู (TCP port) ปลายทางได้ไหม

จับมือ TCP 3 จังหวะ (SYN → SYN-ACK → ACK) แล้วปิดทันที ไม่ส่งข้อมูล
- open        = ได้ SYN-ACK → บริการเปิดอยู่
- refused     = ได้ RST ทันที → ถึงเครื่องแล้วแต่ไม่มีบริการที่ port นี้
- timeout     = เงียบ → firewall ทิ้ง packet (DROP) หรือไปไม่ถึง
- unreachable = ไม่มีเส้นทางไป
ทีละ 1 port เท่านั้น — ไม่ทำ port scan (กฎความปลอดภัยข้อ 3)
"""

import errno
import socket
import time

from nta.models import ToolResult
from nta.resolve import resolve_host as _resolve
from nta.validation import InvalidInput, validate_port, validate_target, validate_timeout

TOOL = "tcp_port_check"

# errno ของ "ไม่มีเส้นทาง" (ค่าบน Windows คือ WSAENETUNREACH / WSAEHOSTUNREACH)
_UNREACHABLE = {errno.ENETUNREACH, errno.EHOSTUNREACH, 10051, 10065}

SERVICES = {
    22: "SSH",
    53: "DNS",
    80: "HTTP",
    443: "HTTPS",
    3389: "Remote Desktop",
    11434: "Ollama",
}


def _result(status: str, label: str, summary: str, data: dict, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        target=label,
        status=status,
        summary=summary,
        data=data,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def tcp_port_check(target: str, port: int, timeout: int = 3) -> ToolResult:
    """ลองเปิดการเชื่อมต่อ TCP ไปที่ target:port ครั้งเดียว"""
    t0 = time.perf_counter()
    try:
        host = validate_target(target)
        port = validate_port(port)
        timeout = validate_timeout(timeout)
    except InvalidInput as e:
        return _result("error", None, str(e), {}, t0)

    label = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    service = SERVICES.get(port)
    door = f"port {port}" + (f" ({service})" if service else "")

    try:
        ip = _resolve(host)
    except OSError:
        return _result(
            "fail",
            label,
            f"แปลงชื่อ {host} เป็น IP ไม่ได้ — ปัญหา DNS หรือพิมพ์ชื่อผิด (ยังไม่ได้เชื่อมต่อ)",
            {"ip": None, "port": port, "state": "dns_failed"},
            t0,
        )

    who = host if host == ip else f"{host} ({ip})"
    data = {"ip": ip, "port": port, "service": service}
    c0 = time.perf_counter()
    try:
        conn = socket.create_connection((ip, port), timeout=timeout)
        connect_ms = round((time.perf_counter() - c0) * 1000, 1)
        conn.close()
    except ConnectionRefusedError:
        return _result(
            "fail",
            label,
            f"{who} {door}: refused — ถึงเครื่องแล้ว แต่ไม่มีบริการรอที่ port นี้",
            {**data, "state": "refused"},
            t0,
        )
    except TimeoutError:
        return _result(
            "fail",
            label,
            f"{who} {door}: timeout {timeout} วิ — ไม่มีใครตอบ (firewall ทิ้ง packet หรือไปไม่ถึง)",
            {**data, "state": "timeout"},
            t0,
        )
    except OSError as e:
        if e.errno in _UNREACHABLE:
            return _result(
                "fail",
                label,
                f"{who} {door}: unreachable — ไม่มีเส้นทางไปปลายทาง (ไม่มีเน็ต/routing)",
                {**data, "state": "unreachable"},
                t0,
            )
        return _result(
            "fail", label, f"{who} {door}: เชื่อมต่อไม่ได้ ({e})", {**data, "state": "error"}, t0
        )

    return _result(
        "pass",
        label,
        f"{who} {door}: เปิดอยู่ ✓ จับมือ TCP ใช้ {connect_ms:g} ms",
        {**data, "state": "open", "connect_ms": connect_ms},
        t0,
    )
