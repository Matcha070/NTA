"""captive_portal_check — ติดหน้า login ของ Wi-Fi (หอ / ร้านกาแฟ / โรงแรม) อยู่ไหม

แนวคิด:
- ขอ "URL ตรวจเน็ต" ที่รู้คำตอบล่วงหน้า (แบบที่ Windows/Android ทำเองตอนต่อ Wi-Fi)
- ได้คำตอบตรง = ออกเน็ตได้จริง | โดน redirect หรือได้หน้าอื่น = มีคนดักกลางทาง = captive portal
- ใช้ HTTP ธรรมดา (HTTPS ดักแก้ไม่ได้โดยไม่ทำ cert เสีย) และไม่ตาม redirect (อยากรู้แค่ว่าถูกพาไปไหน)
"""

import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx

from nta.models import ToolResult
from nta.validation import InvalidInput, validate_timeout

TOOL = "captive_portal_check"
USER_AGENT = "NTA/0.1 (network troubleshooting check)"
BODY_LIMIT = 4096  # อ่านเนื้อหาแค่ส่วนต้น พอเทียบคำตอบ ไม่โหลดหน้า login ทั้งหน้า

PROBES: tuple[dict, ...] = (
    {
        "name": "google",
        "url": "http://connectivitycheck.gstatic.com/generate_204",
        "status": 204,
        "body": "",
    },
    {
        "name": "microsoft",
        "url": "http://www.msftconnecttest.com/connecttest.txt",
        "status": 200,
        "body": "Microsoft Connect Test",
    },
)


def probe(spec: dict, timeout: int, transport: httpx.BaseTransport | None = None) -> dict:
    """ขอ URL ตรวจเน็ต 1 ที่ — verdict: ok / redirect / modified / error (ไม่ raise)"""
    t0 = time.perf_counter()
    result = {"name": spec["name"], "url": spec["url"]}

    def done(**fields) -> dict:
        return {**result, **fields, "time_ms": int((time.perf_counter() - t0) * 1000)}

    try:
        with (
            httpx.Client(
                follow_redirects=False,
                timeout=timeout,
                transport=transport,
                headers={"User-Agent": USER_AGENT},
            ) as client,
            client.stream("GET", spec["url"]) as r,
        ):
            if r.is_redirect:
                return done(verdict="redirect", status=r.status_code,
                            location=r.headers.get("Location"))
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) >= BODY_LIMIT:
                    break
    except httpx.TimeoutException:
        return done(verdict="error", error="timeout")
    except httpx.HTTPError as e:
        return done(verdict="error", error=str(e) or type(e).__name__)

    text = body[:BODY_LIMIT].decode("utf-8", errors="replace").strip()
    same = r.status_code == spec["status"] and text == spec["body"]
    return done(verdict="ok" if same else "modified", status=r.status_code)


def summarize_captive(probes: list[dict], duration_ms: int = 0) -> ToolResult:
    ok = [p for p in probes if p["verdict"] == "ok"]
    intercepted = [p for p in probes if p["verdict"] in ("redirect", "modified")]
    errors = [p for p in probes if p["verdict"] == "error"]
    portal = next((p.get("location") for p in intercepted if p.get("location")), None)

    if intercepted and not ok:
        status = "fail"
        where = f" → ถูกพาไปที่ {urlsplit(portal).hostname or portal}" if portal else ""
        summary = (
            f"ติด captive portal (หน้า login ของ Wi-Fi){where} — เปิดเบราว์เซอร์ไปที่หน้านั้น "
            "แล้ว login/กดยอมรับเงื่อนไขก่อน เน็ตถึงจะใช้ได้"
        )
    elif intercepted:
        status = "warn"
        summary = (
            f"URL ตรวจเน็ต {len(intercepted)} ที่ถูกเปลี่ยนคำตอบ แต่อีก {len(ok)} ที่ปกติ — "
            "อาจมี proxy หรือตัวกรองเว็บของเครือข่ายแทรกอยู่"
        )
    elif ok:
        status = "pass"
        summary = "ไม่ติด captive portal — ออกเน็ตแบบ HTTP ได้และคำตอบไม่ถูกแก้"
        if errors:
            summary += f" (ติดต่อไม่ได้ {len(errors)} ที่: {errors[0]['error']})"
    else:
        status = "fail"
        reasons = ", ".join(sorted({p["error"] for p in errors}))
        summary = (
            f"ขอ URL ตรวจเน็ตไม่สำเร็จเลย ({reasons}) — ไม่เห็นอาการ captive portal "
            "แต่ยังออกเน็ตไม่ได้ (ดู ping_host / dns_lookup)"
        )

    return ToolResult(
        tool=TOOL,
        status=status,
        summary=summary,
        data={"captive": bool(intercepted) and not ok, "portal": portal, "probes": probes},
        duration_ms=duration_ms,
    )


def captive_portal_check(timeout: int = 5) -> ToolResult:
    """ถาม URL ตรวจเน็ตทุกที่พร้อมกัน แล้วสรุปว่าติดหน้า login ของ Wi-Fi ไหม"""
    t0 = time.perf_counter()
    try:
        timeout = validate_timeout(timeout)
    except InvalidInput as e:
        return ToolResult(tool=TOOL, status="error", summary=str(e), duration_ms=0)

    with ThreadPoolExecutor(max_workers=len(PROBES)) as pool:
        probes = list(pool.map(lambda spec: probe(spec, timeout), PROBES))
    return summarize_captive(probes, int((time.perf_counter() - t0) * 1000))
