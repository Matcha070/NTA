"""Rule engine — อ่านผล tools ทั้งชุด แล้วชี้ "ต้นเหตุ" ตาม decision tree ใน plan.md

- quick_diagnose = กิ่ง "ต่อไม่ติด" (2.3, ผลจาก nta check)
- slow_diagnose = กิ่ง "ช้า/ปิงสูง" (2.5, ผลจาก nta perf): ช่วง A/B/C → bufferbloat → bandwidth

แนวคิด (กิ่งต่อไม่ติด):
- ไล่จากชั้นล่างขึ้นบน: IP → gateway → captive portal → ping → DNS → TCP → HTTPS
  (เหมือนหมอห้องฉุกเฉินที่ดูการหายใจก่อน แล้วค่อยดูกระดูกหัก)
- เจอชั้นแรกที่พัง = ต้นเหตุ → หยุด เพราะชั้นที่สูงกว่าพังตามเป็นผลที่ตามมา ไม่ต้องรายงานซ้ำ
- ไม่เจอต้นเหตุ → เก็บ "ข้อสังเกตรอง" (warn) เช่น Wi-Fi อ่อน ping ไม่นิ่ง
- แค่วินิจฉัยและแนะนำ ไม่แก้ระบบให้ (กฎความปลอดภัยข้อ 4)
"""

from dataclasses import dataclass, field
from typing import Literal

from nta.config import THRESHOLDS as T
from nta.models import ToolResult

Severity = Literal["fail", "warn", "info"]


@dataclass(frozen=True)
class Finding:
    severity: Severity  # fail = ต้นเหตุ, warn = ข้อสังเกตที่ควรแก้, info = รู้ไว้ ไม่ใช่ปัญหา
    where: str  # ปัญหาอยู่ชั้น/ช่วงไหน
    what: str  # เกิดอะไรขึ้น (ภาษาคน)
    advice: str  # ควรทำอะไรต่อ
    evidence: list[str] = field(default_factory=list)  # tool ที่เป็นหลักฐาน


@dataclass(frozen=True)
class Diagnosis:
    headline: str  # สรุป 1 บรรทัด
    status: Literal["pass", "warn", "fail"]
    findings: list[Finding]  # ต้นเหตุมาก่อนเสมอ


def _bad(r: ToolResult | None) -> bool:
    return r is not None and r.status == "fail"


def _index(results: list[ToolResult]) -> dict[str, ToolResult]:
    """จัดผลเป็น dict ตามชื่อ tool — ping_host แยกเป็น ping_router / ping_internet ด้วย gateway"""
    by: dict[str, ToolResult] = {}
    for r in results:
        if r.tool != "ping_host":
            by.setdefault(r.tool, r)
    gw = by.get("get_default_gateway")
    gateway_ip = gw.data.get("gateway") if gw else None
    for r in results:
        if r.tool == "ping_host":
            key = "ping_router" if gateway_ip and r.target == gateway_ip else "ping_internet"
            by.setdefault(key, r)
    return by


def _web_reachable(by: dict[str, ToolResult]) -> bool:
    """ไปถึงเว็บได้จริงไหม (จับมือ TCP สำเร็จ หรือได้คำตอบ HTTP อะไรก็ได้)"""
    tcp, http = by.get("tcp_port_check"), by.get("http_check")
    if tcp and tcp.data.get("state") == "open":
        return True
    return bool(http and (http.data.get("http") or {}).get("status"))


# ---------- ไล่หาต้นเหตุทีละชั้น (คืน Finding แรกที่ fail) ----------
def _check_ip(by: dict[str, ToolResult]) -> Finding | None:
    nic = by.get("get_interfaces")
    if not _bad(nic):
        return None
    if nic.data.get("apipa"):
        return Finding(
            "fail",
            "DHCP (การขอ IP จาก router)",
            "ได้ IP 169.254.x.x — เครื่องขอ IP จาก router ไม่สำเร็จ",
            "ตัดการเชื่อมต่อ Wi-Fi แล้วต่อใหม่ · ดูว่าเครื่องอื่นต่อได้ไหม "
            "ถ้าไม่ได้ทั้งหมด = router มีปัญหา (รีสตาร์ทถ้าเป็นของเรา หรือแจ้งผู้ดูแล)",
            ["get_interfaces"],
        )
    return Finding(
        "fail",
        "การ์ดเครือข่าย",
        "เครื่องไม่มี IP — ยังไม่ได้ต่อ Wi-Fi หรือสาย LAN",
        "ต่อ Wi-Fi หรือเสียบสาย LAN แล้วรัน nta check อีกครั้ง",
        ["get_interfaces"],
    )


def _check_gateway(by: dict[str, ToolResult]) -> Finding | None:
    if not _bad(by.get("get_default_gateway")):
        return None
    return Finding(
        "fail",
        "router (default gateway)",
        "ไม่มี default gateway — เครื่องไม่รู้ว่าจะส่งข้อมูลออกเน็ตผ่านทางไหน",
        "ต่อ Wi-Fi ใหม่ · ถ้าตั้ง IP เอง ให้ตรวจช่อง gateway",
        ["get_default_gateway"],
    )


def _check_captive(by: dict[str, ToolResult]) -> Finding | None:
    cp = by.get("captive_portal_check")
    if not (cp and cp.data.get("captive")):
        return None
    portal = cp.data.get("portal") or "หน้า login"
    return Finding(
        "fail",
        "captive portal (หน้า login ของเครือข่าย)",
        f"เครือข่ายนี้ต้อง login ก่อนใช้เน็ต ({portal})",
        "เปิด browser ไปที่เว็บ http ธรรมดา เช่น http://neverssl.com ให้หน้า login เด้งขึ้น "
        "แล้ว login หรือกดยอมรับเงื่อนไข",
        ["captive_portal_check"],
    )


def _check_ping(by: dict[str, ToolResult], notes: list[Finding]) -> Finding | None:
    """ping ไม่ผ่าน ≠ เน็ตล่มเสมอ — ถ้ายังเปิดเว็บได้ แปลว่าแค่ถูกบล็อก ping"""
    router_dead = _bad(by.get("ping_router"))
    internet_dead = _bad(by.get("ping_internet"))
    if internet_dead and _web_reachable(by):
        notes.append(Finding(
            "info",
            "ICMP (ping)",
            "เครือข่ายบล็อก ping แต่เปิดเว็บได้ — เน็ตใช้ได้ปกติ",
            "ไม่ต้องแก้ · ถ้าอยากวัด latency ใช้ tcp_latency แทน ping",
            ["ping_host", "tcp_port_check"],
        ))
    elif internet_dead and router_dead:
        return Finding(
            "fail",
            "Wi-Fi/LAN หรือ router",
            "ping ไม่ถึงทั้ง router และเน็ตนอกบ้าน — ติดตั้งแต่ในบ้าน",
            "ขยับใกล้ router หรือต่อ Wi-Fi ใหม่ · รีสตาร์ท router ถ้าเป็นของเรา "
            "· ถ้าเป็นเครือข่ายหอ/ที่ทำงาน แจ้งผู้ดูแล",
            ["ping_host"],
        )
    elif internet_dead:
        return Finding(
            "fail",
            "ISP (ผู้ให้บริการเน็ต) หรือสาย WAN ของ router",
            "router ตอบปกติ แต่ออกเน็ตนอกบ้านไม่ได้",
            "ดูไฟ Internet/WAN ที่ router · รีสตาร์ท router/modem "
            "· ถ้ายังไม่ได้ แจ้ง ISP พร้อมผลตรวจนี้",
            ["ping_host"],
        )
    elif router_dead:
        notes.append(Finding(
            "info",
            "router",
            "router ไม่ตอบ ping (บางรุ่นตั้งไว้แบบนี้) แต่ออกเน็ตได้ — ไม่ใช่ปัญหา",
            "ไม่ต้องแก้",
            ["ping_host"],
        ))
    return None


def _check_dns(by: dict[str, ToolResult]) -> Finding | None:
    dns = by.get("dns_lookup")
    if not _bad(dns):
        return None
    system = dns.data.get("system") or {}
    public = dns.data.get("public") or {}
    name = dns.target or "ชื่อนี้"
    if not system.get("ok") and public.get("ok"):
        if system.get("error") == "NXDOMAIN":
            return Finding(
                "fail",
                "DNS ของเครือข่าย",
                f"DNS ของเครือข่ายบอกว่าไม่มี {name} แต่ DNS สาธารณะหาเจอ "
                "— เครือข่ายนี้กรอง/บล็อกชื่อนี้",
                "ถ้าเป็นเครือข่ายหอ/ที่ทำงาน อาจเป็นนโยบาย — สอบถามผู้ดูแลเครือข่าย",
                ["dns_lookup"],
            )
        return Finding(
            "fail",
            "DNS ของ router/ISP",
            "DNS ของเครื่องไม่ตอบ แต่ DNS สาธารณะตอบได้ — เน็ตใช้ได้ แค่ \"สมุดโทรศัพท์\" เสีย",
            "รีสตาร์ท router · หรือตั้ง DNS เป็น 1.1.1.1 เองใน Settings (NTA ไม่เปลี่ยนให้)",
            ["dns_lookup"],
        )
    if system.get("error") == "NXDOMAIN" and public.get("error") == "NXDOMAIN":
        return Finding(
            "fail",
            "ชื่อเว็บ (DNS)",
            f"ไม่มีชื่อ {name} ในระบบ DNS — อาจพิมพ์ผิด หรือเว็บเลิกใช้ชื่อนี้แล้ว",
            "ตรวจตัวสะกดของชื่อเว็บ",
            ["dns_lookup"],
        )
    return Finding(
        "fail",
        "DNS",
        f"ถาม DNS ไม่ได้ทั้งของเครื่องและ DNS สาธารณะ ({dns.summary})",
        "ลองรัน nta check ใหม่อีกครั้ง · ถ้าเป็นเครือข่ายองค์กร แจ้งผู้ดูแล",
        ["dns_lookup"],
    )


def _dns_points_elsewhere(by: dict[str, ToolResult]) -> tuple[list, list] | None:
    """IP จาก DNS ของเครื่อง กับของ 1.1.1.1 ไม่ซ้ำกันเลย → (ของเครื่อง, ของ 1.1.1.1)

    คนละ IP เฉยๆ ปกติ (CDN ให้ IP ตามที่อยู่ของ DNS) — ใช้เป็นหลักฐานเฉพาะตอนต่อ IP นั้นไม่ได้
    """
    dns = by.get("dns_lookup")
    if dns is None:
        return None
    system = (dns.data.get("system") or {}).get("answers") or []
    public = (dns.data.get("public") or {}).get("answers") or []
    if system and public and not set(system) & set(public):
        return system, public
    return None


def _check_tcp(by: dict[str, ToolResult]) -> Finding | None:
    tcp = by.get("tcp_port_check")
    if not _bad(tcp):
        return None
    state, where = tcp.data.get("state"), tcp.target or "ปลายทาง"
    elsewhere = _dns_points_elsewhere(by)
    if elsewhere and state != "dns_failed":
        system, public = elsewhere
        port = tcp.data.get("port") or 443
        return Finding(
            "fail",
            "DNS ของ router/ISP (น่าจะชี้ IP ผิด)",
            f"ต่อ {', '.join(system)} (IP จาก DNS ของเครื่อง) ไม่ได้ ({state}) "
            f"และ 1.1.1.1 บอกว่าเว็บนี้อยู่ที่ {', '.join(public)} — DNS ของเครื่องน่าจะชี้ผิดหรือข้อมูลค้าง",
            f"ยืนยัน: nta tool tcp_port_check {public[0]} --port {port} · ถ้าต่อได้ = DNS ของเครื่องผิดจริง "
            "→ รีสตาร์ท router หรือตั้ง DNS เป็น 1.1.1.1 เองใน Settings (NTA ไม่เปลี่ยนให้)",
            ["dns_lookup", "tcp_port_check"],
        )
    if state == "refused":
        return Finding(
            "fail",
            "server ปลายทาง",
            f"{where} ปิด port นี้อยู่ (refused) — ไปถึงแล้ว แต่ server ไม่รับ",
            "เน็ตเราไม่ได้เสีย · รอสักพักแล้วลองใหม่ หรือแจ้งเจ้าของเว็บ",
            ["tcp_port_check"],
        )
    if state == "timeout":
        return Finding(
            "fail",
            "ระหว่างทาง หรือ server ปลายทาง",
            f"ต่อ {where} ไม่ได้ (timeout) — มี firewall ทิ้ง packet หรือ server ล่ม",
            "ลองเว็บอื่น: ถ้าเว็บอื่นได้ = ปัญหาที่ปลายทาง · "
            "ถ้าเป็นเครือข่ายองค์กร อาจถูกบล็อก ให้แจ้งผู้ดูแล",
            ["tcp_port_check"],
        )
    return Finding(
        "fail", "การเชื่อมต่อ TCP", tcp.summary, "ดูรายละเอียดด้วย nta tool tcp_port_check",
        ["tcp_port_check"],
    )


def _check_http(by: dict[str, ToolResult]) -> Finding | None:
    http = by.get("http_check")
    if not _bad(http):
        return None
    tls = http.data.get("tls") or {}
    code = (http.data.get("http") or {}).get("status")
    if code and code >= 500:
        return Finding(
            "fail",
            "server ปลายทาง",
            f"เว็บตอบ HTTP {code} = server ฝั่งเว็บมีปัญหา ไม่ใช่เน็ตเรา",
            "รอสักพักแล้วลองใหม่ · เช็กว่าเว็บล่มสำหรับทุกคนหรือเปล่า",
            ["http_check"],
        )
    if tls.get("ok") is False and tls.get("stage") == "tls":
        return Finding(
            "fail",
            "ใบรับรอง (certificate) ของเว็บ",
            f"ตรวจใบรับรองไม่ผ่าน: {http.summary}",
            "อย่ากรอกรหัสผ่าน/ข้อมูลส่วนตัวในเว็บนี้ · ถ้าเป็นทุกเว็บ ให้เช็กวันเวลาในเครื่อง",
            ["http_check"],
        )
    return Finding(
        "fail", "เว็บปลายทาง (HTTPS)", http.summary, "ดูรายละเอียดด้วย nta tool http_check",
        ["http_check"],
    )


# ---------- ข้อสังเกตรอง (ใช้เมื่อไม่เจอต้นเหตุ) ----------
SIDE_NOTES = {  # key ใน _index → (ช่วง, คำนำ, คำแนะนำ)
    "wifi_info": (
        "สัญญาณ Wi-Fi", "Wi-Fi ไม่ค่อยดี",
        "ขยับใกล้ router หรือลดสิ่งกีดขวาง · ถ้าทำได้ ลองต่อสาย LAN",
    ),
    "ping_router": (
        "Wi-Fi/LAN ในบ้าน", "ping router ไม่นิ่ง",
        "รัน nta perf เพื่อดูว่าช้าที่ช่วงไหน",
    ),
    "ping_internet": (
        "เส้นทางออกเน็ต", "ping เน็ตนอกบ้านไม่นิ่ง",
        "รัน nta perf เพื่อแยกว่าช้าที่ Wi-Fi, ISP หรือปลายทาง",
    ),
}


def _side_notes(by: dict[str, ToolResult]) -> list[Finding]:
    notes = []
    for key, r in by.items():
        tool = r.tool
        if key == "wifi_info" and r.status == "warn" and not _weak_wifi(by):
            # อ่าน Wi-Fi ไม่ได้ (เช่นใช้สาย LAN) = ตรวจไม่ได้ ไม่ใช่ Wi-Fi อ่อน
            notes.append(Finding("info", tool, r.summary, "ผลส่วนนี้ไม่นับในการวินิจฉัย", [tool]))
        elif r.status == "warn":
            where, lead, advice = SIDE_NOTES.get(
                key, (tool, tool, f"ดูรายละเอียดด้วย nta tool {tool}")
            )
            notes.append(Finding("warn", where, f"{lead}: {r.summary}", advice, [tool]))
        elif r.status == "error":
            notes.append(Finding(
                "info", tool, f"ตรวจขั้นนี้ไม่ได้: {r.summary}", "ผลส่วนนี้ไม่นับในการวินิจฉัย", [tool]
            ))
    return notes


CHECKS = (_check_ip, _check_gateway, _check_captive)  # ก่อน ping
LATER_CHECKS = (_check_dns, _check_tcp, _check_http)  # หลัง ping
EMPTY = Diagnosis("⚠️ ไม่มีผลการตรวจให้วิเคราะห์", "warn", [])


def _conclude(root: Finding | None, notes: list[Finding], ok_headline: str) -> Diagnosis:
    """รวมต้นเหตุ + ข้อสังเกต เป็น Diagnosis (ใช้ร่วมกันทั้งกิ่ง "ต่อไม่ติด" และ "ช้า")"""
    if root:
        icon = "❌" if root.severity == "fail" else "⚠️"
        return Diagnosis(f"{icon} {root.what}", root.severity, [root, *notes])
    warns = [f for f in notes if f.severity == "warn"]
    if warns:
        more = f" (และอีก {len(warns) - 1} ข้อ)" if len(warns) > 1 else ""
        return Diagnosis(f"⚠️ {warns[0].what}{more}", "warn", notes)
    extra = f" — มีข้อสังเกต {len(notes)} ข้อ" if notes else ""
    return Diagnosis(f"✅ {ok_headline}{extra}", "pass", notes)


def quick_diagnose(results: list[ToolResult]) -> Diagnosis:
    """กิ่ง "ต่อไม่ติด" (plan 2.3): ไล่ bottom-up → ต้นเหตุ 1 ข้อ หรือข้อสังเกตรอง"""
    if not results:
        return EMPTY
    by = _index(results)
    notes: list[Finding] = []

    root = next((f for check in CHECKS if (f := check(by))), None)
    root = root or _check_ping(by, notes)
    root = root or next((f for check in LATER_CHECKS if (f := check(by))), None)

    if root:
        return _conclude(root, notes, "")
    return _conclude(None, notes + _side_notes(by), "การเชื่อมต่อปกติ")


# ======================================================================
# กิ่ง "ช้า / ปิงสูง / กระตุก" (plan 2.5) — ผลจาก nta perf (+ bandwidth/bufferbloat ถ้ามี)
# ======================================================================
SEGMENT_HINTS = {  # ช่วง → (where, advice)
    "A": ("ช่วง A: Wi-Fi/LAN (เครื่อง ↔ router)", ""),  # advice ขึ้นกับสัญญาณ Wi-Fi
    "B": (
        "ช่วง B: ISP หรือเครือข่ายของหอ/ที่ทำงาน",
        (
            "วัดซ้ำหลายช่วงเวลา (กลางวัน vs หัวค่ำ) · ถ้าเป็นเน็ตบ้านเรา แจ้ง ISP พร้อมผลนี้ "
            "· ถ้าเป็นหอ/ที่ทำงาน แจ้งผู้ดูแล"
        ),
    ),
    "C": (
        "ช่วง C: ระยะทาง/เส้นทางไปยัง server",
        (
            "เลือก server/region ที่ใกล้กว่า (เช่น SG) · ใช้ traceroute ดูว่าเส้นทางอ้อมไหม "
            "· ช่วง A/B ปกติ = เน็ตเราไม่ใช่ต้นเหตุ"
        ),
    ),
}
WEAK_WIFI_ADVICE = "ขยับใกล้ router · ใช้ย่าน 5 GHz · หรือเสียบสาย LAN"
STRONG_WIFI_ADVICE = (
    "สัญญาณแรงแต่ยังแย่ = ช่อง Wi-Fi แออัด (บ้านข้างๆ ใช้ช่องเดียวกัน) "
    "หรือมีเครื่องอื่นในบ้านแย่งเน็ต (network_usage เห็นแค่เครื่องนี้) · ลองเสียบสาย LAN เทียบ"
)
UNKNOWN_LINK_ADVICE = (  # อ่าน Wi-Fi ไม่ได้ / ใช้สาย LAN — ไม่รู้สัญญาณ ห้ามเดา
    "ถ้าใช้สาย LAN: ลองเปลี่ยนสายหรือช่องเสียบที่ router · ถ้าใช้ Wi-Fi: ดูสัญญาณด้วย nta tool wifi_info "
    "· เช็กว่ามีเครื่องอื่นในบ้านแย่งเน็ตไหม (network_usage เห็นแค่เครื่องนี้) · ลองรีสตาร์ท router"
)


def _weak_wifi(by: dict[str, ToolResult]) -> bool:
    wifi = by.get("wifi_info")
    # ต้องรู้ว่าต่อ Wi-Fi อยู่จริง — ⚠️ "อ่าน Wi-Fi ไม่ได้" (เช่นเครื่องใช้สาย LAN) ไม่ใช่สัญญาณอ่อน
    return bool(wifi and wifi.status in ("warn", "fail") and wifi.data.get("connected") is True)


def _check_segment(by: dict[str, ToolResult]) -> Finding | None:
    """[1] ตอนเน็ตว่าง ช่วงไหนเริ่มแย่ → ต้นเหตุอยู่ช่วงนั้น"""
    seg = by.get("segment_latency")
    name = seg.data.get("problem_segment") if seg else None
    if not name:
        return None
    s = next(x for x in seg.data["segments"] if x["segment"] == name)
    where, advice = SEGMENT_HINTS[name]
    what = f"ช่วง {name} แย่: {', '.join(s['problems'])}"
    evidence = ["segment_latency"]
    if name == "A":
        if _weak_wifi(by):
            what += f" — สัญญาณ Wi-Fi {by['wifi_info'].summary}"
            advice = WEAK_WIFI_ADVICE
        elif by.get("wifi_info") and by["wifi_info"].data.get("connected") is True:
            advice = STRONG_WIFI_ADVICE
        else:
            advice = UNKNOWN_LINK_ADVICE
        evidence.append("wifi_info")
    severity = "fail" if seg.status == "fail" else "warn"
    return Finding(severity, where, what, advice, evidence)


def _bufferbloat(by: dict[str, ToolResult]) -> tuple[Finding | None, bool]:
    """→ (finding ถ้าเกรด C/D/F, แย่ถึงขั้นเป็นต้นเหตุไหม: เพิ่มเกิน bufferbloat_bad_ms)"""
    bb = by.get("bufferbloat_test")
    letter = bb.data.get("grade") if bb else None
    if letter not in ("C", "D", "F"):
        return None, False
    added = bb.data.get(f"{bb.data.get('worst_direction')}_added_ms")
    severe = added is None or added > T.bufferbloat_bad_ms  # None = คิวล้นจนวัดไม่ได้
    jump = f"เพิ่ม +{added:g} ms" if added is not None else "พุ่งจนจับมือไม่ได้ (คิวล้น)"
    return Finding(
        "warn",
        "bufferbloat (คิวใน router ตอนเน็ตเต็ม)",
        f"ตอนว่างปิงปกติ แต่ตอนเน็ตเต็มปิง{jump} (เกรด {letter})",
        "เปิด SQM หรือ QoS ใน router ของตัวเอง · เลี่ยงโหลดไฟล์ใหญ่ระหว่างเล่นเกม/call "
        "· ถ้าเป็นเครือข่ายหอ แจ้งผู้ดูแล",
        ["bufferbloat_test"],
    ), severe


def _check_bufferbloat(by: dict[str, ToolResult]) -> Finding | None:
    """[2] ตอนว่างปกติ แต่ตอนเน็ตเต็มปิงพุ่งเกินเกณฑ์ "แย่" (เกรด C = แค่ข้อสังเกต)"""
    finding, severe = _bufferbloat(by)
    return finding if severe else None


def _check_bandwidth(by: dict[str, ToolResult]) -> Finding | None:
    """[3] ปิงปกติทั้งหมด แต่โหลดช้า"""
    bw = by.get("bandwidth_test")
    down = bw.data.get("down_mbps") if bw else None
    if down is None:
        return None
    up = bw.data.get("up_mbps")
    if down >= T.slow_down_mbps and (up is None or up >= T.slow_up_mbps):
        return None
    up_text = f"{up:g} Mbps" if up is not None else "วัดไม่ได้"
    return Finding(
        "warn",
        "ความเร็ว (bandwidth) ของแพ็กเกจ/ISP",
        f"ปิงปกติทุกช่วง แต่ความเร็วต่ำ: ↓ {down:g} Mbps ↑ {up_text}",
        "เทียบกับความเร็วแพ็กเกจที่สมัคร · ถ้าใช้ Wi-Fi ลองวัดผ่านสาย LAN "
        "· เช็กว่ามีเครื่องอื่นในบ้านโหลดอยู่ไหม",
        ["bandwidth_test"],
    )


SLOW_CHECKS = (_check_segment, _check_bufferbloat, _check_bandwidth)


def _perf_notes(by: dict[str, ToolResult], root: Finding | None) -> list[Finding]:
    notes = []
    usage, dns, nat = by.get("network_usage"), by.get("dns_benchmark"), by.get("stun_nat_check")
    if usage and usage.status == "warn":
        notes.append(Finding(
            "warn", "เครื่องนี้",
            f"ตอนวัด เครื่องนี้ใช้เน็ตอยู่ ↓ {usage.data.get('down_mbps', 0):g} Mbps — ผลอาจเพี้ยน",
            "ปิดการโหลด/สตรีมแล้วรัน nta perf ใหม่", ["network_usage"],
        ))
    if _weak_wifi(by) and not (root and "wifi_info" in root.evidence):
        where, lead, advice = SIDE_NOTES["wifi_info"]
        notes.append(Finding("warn", where, f"{lead}: {by['wifi_info'].summary}", advice,
                             ["wifi_info"]))
    bloat, _ = _bufferbloat(by)
    if bloat and bloat != root:
        notes.append(bloat)
    if dns and dns.status in ("warn", "fail"):
        notes.append(Finding(
            "warn", "DNS", f"DNS: {dns.summary}",
            "DNS มีผลแค่ตอนเปิดเว็บใหม่ ไม่ทำให้ปิงเกมลดลง", ["dns_benchmark"],
        ))
    if nat and nat.data.get("udp_ok") is False:
        notes.append(Finding(
            "warn", "UDP / NAT", "UDP ถูกบล็อก — เกมออนไลน์และ voice chat จะมีปัญหา",
            "ถ้าเป็นเครือข่ายหอ/ที่ทำงาน แจ้งผู้ดูแลพร้อมผลนี้", ["stun_nat_check"],
        ))
    elif nat and nat.data.get("nat_type") == "symmetric":
        notes.append(Finding(
            "warn", "UDP / NAT", "NAT แบบ symmetric — เกมจับคู่ช้า voice อาจต้องผ่าน relay",
            "ถ้าเป็น router ของเรา ลองเปิด UPnP · ถ้าเป็นหอ แจ้งผู้ดูแล", ["stun_nat_check"],
        ))
    if not root and "bufferbloat_test" not in by:
        notes.append(Finding(
            "info", "ตอนมีโหลด", "ยังไม่ได้วัดว่าปิงพุ่งตอนเน็ตเต็มไหม",
            "ถ้าช้าเฉพาะตอนมีคนโหลด/ดู YouTube ลอง nta tool bufferbloat_test "
            "(⚠️ ใช้ data ~300 MB ต้องยืนยัน)",
            [],
        ))
    notes += [
        Finding("info", r.tool, f"ตรวจขั้นนี้ไม่ได้: {r.summary}", "ผลส่วนนี้ไม่นับในการวินิจฉัย",
                [r.tool])
        for r in by.values() if r.status == "error"
    ]
    return notes


def _ok_headline(by: dict[str, ToolResult]) -> str:
    seg = by.get("segment_latency")
    worst = seg.data.get("worst_segment") if seg else None
    if not worst:
        return "ไม่พบปัญหาความเร็ว"
    s = next(x for x in seg.data["segments"] if x["segment"] == worst)
    return f"ปิงทุกช่วงปกติ — เวลาส่วนใหญ่อยู่ที่ช่วง {worst} (+{max(0, s['added_ms']):g} ms)"


def slow_diagnose(results: list[ToolResult]) -> Diagnosis:
    """กิ่ง "ช้า" (plan 2.5): ช่วง A/B/C ตอนว่าง → bufferbloat ตอนโหลด → bandwidth"""
    if not results:
        return EMPTY
    by = _index(results)
    root = next((f for check in SLOW_CHECKS if (f := check(by))), None)
    return _conclude(root, _perf_notes(by, root), _ok_headline(by))
