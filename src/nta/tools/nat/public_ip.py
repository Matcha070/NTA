"""public_ip_info ⚠️ — public IP ที่โลกเห็นเป็นของ ISP/องค์กรไหน (ถาม ipinfo.io)

แนวคิด:
- public IP = บ้านเลขที่ที่โลกเห็นเรา · ASN = เลขทะเบียนเครือข่ายของ ISP/องค์กร (ใช้ใน BGP)
- ใช้บอกว่าตอนนี้ออกเน็ตผ่านเน็ตบ้านหรือเน็ตมือถือ และยืนยันว่า VPN ทำงานจริง
- ตำแหน่งจาก IP = โดยประมาณ (มักเป็นจังหวัดของศูนย์ข้อมูล ISP) → ไม่เก็บพิกัด/รหัสไปรษณีย์
- ส่งคำขอออกไปบริการภายนอก (บริการจะเห็น IP ของเรา) → ต้องผ่าน confirm.py
"""

import ipaddress
import re
import time

import httpx

from nta.models import ToolResult

TOOL = "public_ip_info"
URL = "https://ipinfo.io/json"  # https เสมอ — ข้อมูลไม่ถูกแอบดู/แก้ระหว่างทาง
TIMEOUT_S = 5
KEEP = ("ip", "hostname", "city", "region", "country")  # ไม่เก็บ loc (พิกัด), postal


def parse_org(org: str | None) -> tuple[str | None, str | None]:
    """'AS64500 Example Co.' → ('AS64500', 'Example Co.')"""
    if not org:
        return None, None
    m = re.match(r"^(AS\d+)\s+(.*)$", org)
    return (m.group(1), m.group(2)) if m else (None, org)


def summarize_public_ip(info: dict, duration_ms: int = 0) -> ToolResult:
    asn, isp = parse_org(info.get("org"))
    data = {k: info.get(k) for k in KEEP} | {"asn": asn, "isp": isp}
    place = ", ".join(p for p in (info.get("city"), info.get("country")) if p)

    summary = f"public IP {data['ip']}"
    summary += f" เป็นของ {isp} ({asn})" if isp else " (ไม่รู้ว่าเป็นของใคร)"
    if place:
        summary += f" · ตำแหน่งโดยประมาณ {place} (มักเป็นศูนย์ข้อมูลของ ISP ไม่ใช่บ้านเรา)"

    return ToolResult(tool=TOOL, status="pass", summary=summary, data=data, duration_ms=duration_ms)


def _fail(summary: str, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        status="fail",
        summary=summary,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def _transport() -> httpx.BaseTransport | None:
    return None  # None = เน็ตจริง · เทสแทนที่ด้วย server ปลอม


def public_ip_info() -> ToolResult:
    """⚠️ ถาม ipinfo.io ว่า public IP ของเราเป็นของใคร — ต้องผ่าน confirm ก่อนเรียก"""
    t0 = time.perf_counter()
    try:
        with httpx.Client(transport=_transport(), timeout=TIMEOUT_S) as client:
            resp = client.get(URL, headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        return _fail(f"ติดต่อ ipinfo.io ไม่ได้ ({type(e).__name__}) — ไม่ได้ต่อเน็ต หรือถูกบล็อก", t0)

    if resp.status_code == 429:
        return _fail("ipinfo.io จำกัดจำนวนครั้งต่อวัน (429) — ลองใหม่ภายหลัง", t0)
    if resp.status_code != 200:
        return _fail(f"ipinfo.io ตอบ HTTP {resp.status_code}", t0)
    try:
        info = resp.json()
        ipaddress.ip_address(info["ip"])
    except (ValueError, KeyError, TypeError):
        return _fail(
            "ได้คำตอบที่ไม่ใช่ข้อมูล IP — อาจติดหน้า login Wi-Fi (captive portal) หรือถูกกรอง", t0
        )

    return summarize_public_ip(info, int((time.perf_counter() - t0) * 1000))
