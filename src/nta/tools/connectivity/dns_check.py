"""dns_lookup — ขั้น [4] ของ bottom-up: แปลงชื่อเป็น IP ได้ไหม (DNS ของเครื่อง vs 1.1.1.1)

แนวคิด: ถามคำถามเดียวกันกับ 2 resolver พร้อมกัน แล้วเทียบ
- เครื่องพัง แต่ 1.1.1.1 ได้  → DNS ของ router/ISP มีปัญหา
- เครื่องตอบ IP ภายใน แต่ 1.1.1.1 ตอบ IP จริง → ถูกเปลี่ยนคำตอบ (captive portal / DNS กรองเว็บ)
- ตอบคนละ IP สาธารณะ → ปกติ (CDN เลือก server ใกล้ๆ ให้)
"""

import ipaddress
import time
from concurrent.futures import ThreadPoolExecutor

import dns.exception
import dns.resolver

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.validation import InvalidInput, validate_target

TOOL = "dns_lookup"
PUBLIC_RESOLVER = "1.1.1.1"
RECORD_TYPES = ("A", "AAAA")
QUERY_TIMEOUT_S = 3
SLOW_MS = T.dns_slow_ms  # เกณฑ์อยู่ใน config.py


def query(server: str | None, name: str, record: str, timeout: int) -> dict:
    """ถาม resolver 1 ตัว (server=None = ใช้ของเครื่อง) — ไม่ raise เสมอ คืน dict"""
    t0 = time.perf_counter()
    res = None
    try:
        if server is None:
            res = dns.resolver.Resolver(configure=True)
        else:
            res = dns.resolver.Resolver(configure=False)
            res.nameservers = [server]
        res.timeout = res.lifetime = timeout
        ans = res.resolve(name, record, search=False)
        return {
            "server": str(ans.nameserver),  # ใครเป็นคนตอบจริง
            "ok": True,
            "answers": sorted(r.to_text() for r in ans),
            "time_ms": int((time.perf_counter() - t0) * 1000),
            "error": None,
        }
    except dns.resolver.NXDOMAIN:
        error = "NXDOMAIN"  # ไม่มีชื่อนี้
    except dns.resolver.NoAnswer:
        error = "NOANSWER"  # มีชื่อ แต่ไม่มี record ชนิดนี้
    except dns.exception.Timeout:
        error = "timeout"  # ไม่มีใครตอบ
    except dns.resolver.NoNameservers:
        error = "SERVFAIL"  # server ตอบว่าหาให้ไม่ได้
    except dns.exception.DNSException as e:
        error = type(e).__name__
    return {
        "server": server or (",".join(res.nameservers) if res else "system"),
        "ok": False,
        "answers": [],
        "time_ms": int((time.perf_counter() - t0) * 1000),
        "error": error,
    }


def _looks_internal(answers: list[str]) -> bool:
    """IP ภายใน / 0.0.0.0 / loopback — ไม่ควรเป็นคำตอบของเว็บสาธารณะ"""
    ips = [ipaddress.ip_address(a) for a in answers]
    return bool(ips) and all(
        ip.is_private or ip.is_unspecified or ip.is_loopback or ip.is_link_local for ip in ips
    )


def summarize_dns(
    name: str, record: str, system: dict, public: dict, duration_ms: int = 0
) -> ToolResult:
    sys_t, pub_t = system["time_ms"], public["time_ms"]
    sys_err, pub_err = system["error"], public["error"]

    if system["ok"] and public["ok"]:
        if _looks_internal(system["answers"]) and not _looks_internal(public["answers"]):
            status = "warn"
            summary = (
                f"DNS ของเครื่องตอบ {name} เป็น IP ภายใน {', '.join(system['answers'])} "
                f"แต่ 1.1.1.1 ตอบ {', '.join(public['answers'])} → คำตอบถูกเปลี่ยน "
                "(ติด captive portal หน้า login Wi-Fi หรือ DNS กรองเว็บ?)"
            )
        else:
            summary = f"{name} → {', '.join(system['answers'])} (DNS เครื่อง {sys_t} ms, 1.1.1.1 {pub_t} ms)"
            if set(system["answers"]) != set(public["answers"]):
                summary += " · 1.1.1.1 ตอบคนละ IP ได้เพราะ CDN (ปกติ)"
            status = "pass"
            if sys_t > SLOW_MS:
                status = "warn"
                summary += f" ⚠️ DNS ของเครื่องช้า ({sys_t} ms)"
    elif public["ok"]:
        status = "fail"
        if sys_err == "NXDOMAIN":
            reason = "บอกว่าไม่มีชื่อนี้ แต่ 1.1.1.1 หาเจอ → DNS ของเครือข่ายบล็อก/กรองชื่อนี้"
        else:
            reason = f"ตอบไม่ได้ ({sys_err}) แต่ 1.1.1.1 หาเจอ → ปัญหาที่ DNS ของ router/ISP"
        summary = f"DNS ของเครื่อง ({system['server']}) {reason}"
    elif system["ok"]:
        status = "warn"
        summary = (
            f"{name} → {', '.join(system['answers'])} ด้วย DNS ของเครื่อง แต่ถาม 1.1.1.1 ไม่ได้ "
            f"({pub_err}) — บางเครือข่ายบล็อก DNS ภายนอก ใช้งานปกติได้"
        )
    elif pub_err == "NXDOMAIN":
        # 1.1.1.1 ตอบชัดเจนว่าไม่มีชื่อนี้ (ไม่ได้เงียบ) → เชื่อถือได้
        status = "fail"
        if sys_err == "NXDOMAIN":
            summary = f"ไม่มีชื่อนี้อยู่จริง: {name} (พิมพ์ผิด?) — ทั้ง DNS เครื่องและ 1.1.1.1 ตอบ NXDOMAIN"
        else:
            summary = (
                f"ไม่มีชื่อนี้อยู่จริง: {name} (1.1.1.1 ตอบ NXDOMAIN) · และ DNS ของเครื่องก็ตอบไม่ได้ ({sys_err})"
            )
    elif sys_err == pub_err == "NOANSWER":
        status = "warn"
        summary = f"มีชื่อ {name} แต่ไม่มี record {record}" + (
            " (เว็บนี้ไม่รองรับ IPv6)" if record == "AAAA" else ""
        )
    else:
        status = "fail"
        summary = (
            f"ถาม DNS ไม่ได้ทั้งสองที่ (เครื่อง: {sys_err}, 1.1.1.1: {pub_err}) "
            "— ไม่ได้ต่อเน็ต หรือ UDP port 53 ถูกบล็อก"
        )

    return ToolResult(
        tool=TOOL,
        target=name,
        status=status,
        summary=summary,
        data={"record": record, "system": system, "public": public},
        duration_ms=duration_ms,
    )


def _error(target: object, summary: str, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        target=target if isinstance(target, str) else None,
        status="error",
        summary=summary,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def dns_lookup(target: str, record: str = "A") -> ToolResult:
    """แปลงชื่อเป็น IP ด้วย DNS ของเครื่องและ 1.1.1.1 พร้อมกัน แล้วเทียบผล"""
    t0 = time.perf_counter()
    try:
        name = validate_target(target)
    except InvalidInput as e:
        return _error(target, str(e), t0)
    try:
        ipaddress.ip_address(name.split("%")[0])
        return _error(name, "dns_lookup ต้องใช้ชื่อ เช่น github.com ไม่ใช่ IP", t0)
    except ValueError:
        pass
    record = record.upper() if isinstance(record, str) else record
    if record not in RECORD_TYPES:
        return _error(name, f"record ต้องเป็น {' หรือ '.join(RECORD_TYPES)}", t0)

    with ThreadPoolExecutor(max_workers=2) as pool:  # ถามสองที่พร้อมกัน
        sys_job = pool.submit(query, None, name, record, QUERY_TIMEOUT_S)
        pub_job = pool.submit(query, PUBLIC_RESOLVER, name, record, QUERY_TIMEOUT_S)
        system, public = sys_job.result(), pub_job.result()

    return summarize_dns(name, record, system, public, int((time.perf_counter() - t0) * 1000))
