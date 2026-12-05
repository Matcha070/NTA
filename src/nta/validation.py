"""ยามหน้าประตูของ Tool Layer — ทุกค่าที่จะส่งให้คำสั่ง network ต้องผ่านที่นี่ก่อน

หลักคิด: allowlist = รับเฉพาะรูปแบบที่ถูกต้อง (IP หรือ hostname ตาม RFC 1123)
ดีกว่าไล่ห้ามตัวอักษรอันตรายทีละตัว เพราะเรานึกตัวอันตรายได้ไม่มีวันครบ
"""

import ipaddress
import re

# ---------- ขอบเขตตามกฎความปลอดภัยข้อ 3 (plan.md Section 7) ----------
PING_COUNT_MAX = 10
HOPS_MAX = 30
TIMEOUT_MAX_S = 30
MONITOR_MIN_S = 5
MONITOR_MAX_S = 60
HOSTNAME_MAX_LEN = 253
LABEL_MAX = 40  # ชื่อเครือข่ายที่ผู้ใช้ตั้งเอง เช่น "หอ"

# 1 ท่อนของ hostname: 1–63 ตัว, a-z 0-9 และ -, ห้ามขึ้นต้น/ลงท้ายด้วย -
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
# zone id ของ IPv6 เช่น "4" (Windows) หรือ "wlan0" (Linux) — ห้ามขึ้นต้นด้วย -
_ZONE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


class InvalidInput(ValueError):
    """ค่าที่ส่งเข้ามาไม่ผ่านการตรวจ — tool ต้องตอบ status="error" ไม่รันคำสั่ง"""


def _show(value: object) -> str:
    """แสดงค่าที่ผิดในข้อความ error แบบสั้นและปลอดภัย (repr ทำให้ \\n ฯลฯ มองเห็นได้)"""
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def validate_target(target: object) -> str:
    """คืน target ที่ผ่านการตรวจ (ตัดช่องว่างหัวท้ายแล้ว) หรือ raise InvalidInput"""
    if not isinstance(target, str):
        raise InvalidInput(f"target ต้องเป็นข้อความ (ได้ {_show(target)})")
    t = target.strip()
    if not t:
        raise InvalidInput("target ว่างเปล่า")

    # 1) IPv6 ที่มี zone id เช่น fe80::1%4
    if "%" in t:
        addr, zone = t.split("%", 1)
        if not _ZONE.fullmatch(zone):
            raise InvalidInput(f"zone id ของ IPv6 ไม่ถูกต้อง: {_show(t)}")
        try:
            ipaddress.IPv6Address(addr)
        except ValueError:
            raise InvalidInput(f"ไม่ใช่ IPv6 ที่ถูกต้อง: {_show(t)}") from None
        return t

    # 2) IPv4 / IPv6 ธรรมดา
    try:
        ipaddress.ip_address(t)
        return t
    except ValueError:
        pass

    # 3) hostname ตาม RFC 1123 (จุดท้ายชื่อ เช่น "github.com." ถือว่าถูก)
    name = t.removesuffix(".")
    if not name or len(name) > HOSTNAME_MAX_LEN:
        raise InvalidInput(f"hostname ยาวเกิน {HOSTNAME_MAX_LEN} ตัวหรือว่างเปล่า")
    labels = name.split(".")
    if not all(_LABEL.fullmatch(label) for label in labels):
        raise InvalidInput(f"ไม่ใช่ IP หรือ hostname ที่ถูกต้อง: {_show(t)}")
    if labels[-1].isdigit():
        # เช่น "999.1.1.1" — หน้าตาเหมือน IP แต่ผิด ห้ามหลุดไปเป็น hostname
        raise InvalidInput(f"ดูเหมือน IP แต่ไม่ถูกต้อง: {_show(t)}")
    return t


def validate_label(label: object) -> str:
    """ชื่อที่ผู้ใช้ตั้งเอง เช่น "หอ" — เก็บผ่านช่อง ? อยู่แล้ว แต่จำกัดให้อ่านง่ายในตาราง/กราฟ"""
    text = label.strip() if isinstance(label, str) else ""
    if not text or len(text) > LABEL_MAX or not text.isprintable():
        raise InvalidInput(f"label ต้องเป็นข้อความ 1–{LABEL_MAX} ตัว บรรทัดเดียว (ได้ {_show(label)})")
    return text


def _int_in_range(name: str, value: object, low: int, high: int) -> int:
    # bool เป็น subclass ของ int ใน Python (True == 1) จึงต้องกันแยก
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInput(f"{name} ต้องเป็นจำนวนเต็ม (ได้ {_show(value)})")
    if not low <= value <= high:
        raise InvalidInput(f"{name} ต้องอยู่ระหว่าง {low}–{high} (ได้ {value})")
    return value


def validate_port(port: object) -> int:
    """port ทีละ 1 ตัว (ไม่รับเป็นช่วง — เราไม่ทำ port scan)"""
    return _int_in_range("port", port, 1, 65535)


def validate_count(count: object) -> int:
    """จำนวนครั้งของ ping"""
    return _int_in_range("count", count, 1, PING_COUNT_MAX)


def validate_hops(hops: object) -> int:
    """จำนวน hop สูงสุดของ traceroute"""
    return _int_in_range("hops", hops, 1, HOPS_MAX)


def validate_timeout(seconds: object) -> int:
    """timeout ของ subprocess (วินาที)"""
    return _int_in_range("timeout", seconds, 1, TIMEOUT_MAX_S)


def validate_duration(seconds: object) -> int:
    """ระยะเวลาวัดของ latency_monitor (วินาที)"""
    return _int_in_range("duration", seconds, MONITOR_MIN_S, MONITOR_MAX_S)
