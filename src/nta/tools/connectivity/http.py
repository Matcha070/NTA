"""http_check — ขั้น [6] ของ bottom-up: เว็บตอบอะไร (status, redirect, เวลา) และ TLS cert ใช้ได้ไหม

ลำดับ: DNS → (https) ตรวจ TLS certificate → ขอหน้าเว็บ (อ่านแค่ส่วนหัว ไม่โหลดทั้งหน้า)
- 2xx = สำเร็จ, 3xx = redirect, 4xx = ฝั่งผู้ขอ (ไม่มีหน้า/ไม่ให้เข้า), 5xx = ฝั่ง server พัง
- cert ไม่ผ่าน → หยุด ไม่ขอหน้าเว็บ (Wi-Fi ที่ต้อง login มักยื่น cert ปลอม)
"""

import socket
import ssl
import time

import httpx

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.resolve import resolve_host as _resolve
from nta.validation import InvalidInput, validate_target, validate_timeout

TOOL = "http_check"
SCHEMES = ("http", "https")
MAX_REDIRECTS = 5
CERT_WARN_DAYS = 14
SLOW_MS = T.http_slow_ms  # เกณฑ์อยู่ใน config.py
USER_AGENT = "NTA/0.1 (network troubleshooting check)"


def check_tls(host: str, port: int, timeout: int) -> dict:
    """จับมือ TLS แล้วอ่าน certificate — ไม่ raise คืน dict เสมอ"""
    ctx = ssl.create_default_context()  # ตรวจ CA + ชื่อ + วันหมดอายุ
    try:
        with (
            socket.create_connection((host, port), timeout=timeout) as sock,
            ctx.wrap_socket(sock, server_hostname=host) as tls,
        ):
            cert = tls.getpeercert()
            version = tls.version()
    # stage บอกว่าพังขั้นไหน: "tls" = เห็นบัตรแล้วแต่ไม่ผ่าน, "connect" = ต่อไม่สำเร็จ (ยังไม่เห็นบัตร)
    except ssl.SSLCertVerificationError as e:
        return {"ok": False, "stage": "tls", "error": e.verify_message or str(e)}
    except ssl.SSLError as e:
        return {"ok": False, "stage": "tls", "error": f"TLS error: {e.reason or e}"}
    except TimeoutError:
        return {"ok": False, "stage": "connect", "error": "timeout"}
    except ConnectionRefusedError:
        return {"ok": False, "stage": "connect", "error": f"refused (ไม่มีบริการที่ port {port})"}
    except OSError as e:
        return {"ok": False, "stage": "connect", "error": str(e)}

    expires = ssl.cert_time_to_seconds(cert["notAfter"])
    issuer = dict(item[0] for item in cert.get("issuer", ()))
    return {
        "ok": True,
        "error": None,
        "days_left": int((expires - time.time()) // 86400),
        "not_after": cert["notAfter"],
        "issuer": issuer.get("organizationName") or issuer.get("commonName"),
        "version": version,
    }


def fetch(url: str, timeout: int, transport: httpx.BaseTransport | None = None) -> dict:
    """GET แล้วอ่านแค่ status/headers (stream) — ไม่ raise คืน dict เสมอ"""
    t0 = time.perf_counter()

    def failed(error: str) -> dict:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "error": error, "time_ms": ms, "redirects": []}

    try:
        with (
            httpx.Client(
                follow_redirects=True,
                max_redirects=MAX_REDIRECTS,
                timeout=timeout,
                transport=transport,
                headers={"User-Agent": USER_AGENT},
            ) as client,
            client.stream("GET", url) as r,
        ):
            return {
                "ok": True,
                "error": None,
                "status": r.status_code,
                "time_ms": int((time.perf_counter() - t0) * 1000),
                "final_url": str(r.url),
                "redirects": [{"status": h.status_code, "url": str(h.url)} for h in r.history],
                "server": r.headers.get("Server"),
            }
    except httpx.TimeoutException:
        return failed("timeout")
    except httpx.TooManyRedirects:
        return failed(f"redirect วนเกิน {MAX_REDIRECTS} ครั้ง")
    except httpx.HTTPError as e:
        return failed(str(e) or type(e).__name__)


def summarize_http(
    host: str, scheme: str, tls: dict | None, resp: dict | None, duration_ms: int = 0
) -> ToolResult:
    url = f"{scheme}://{f'[{host}]' if ':' in host else host}/"
    data = {"url": url, "tls": tls, "http": resp}

    def result(status: str, summary: str) -> ToolResult:
        return ToolResult(
            tool=TOOL,
            target=url,
            status=status,
            summary=summary,
            data=data,
            duration_ms=duration_ms,
        )

    if tls is not None and not tls["ok"] and tls.get("stage") == "connect":
        return result(
            "fail",
            f"{url} ต่อ port 443 ไม่สำเร็จ ({tls['error']}) — ยังไม่ถึงขั้นตรวจใบรับรอง "
            "(server ไม่ตอบ / firewall / ไปไม่ถึง)",
        )
    if tls is not None and not tls["ok"]:
        return result(
            "fail",
            f"{url} TLS certificate ใช้ไม่ได้: {tls['error']} → เบราว์เซอร์จะขึ้นเตือน 🔒❌ "
            "(ถ้าใช้ Wi-Fi สาธารณะ/หอ อาจติด captive portal ที่ยังไม่ได้ login)",
        )
    if resp is None or not resp["ok"]:
        error = resp["error"] if resp else "ไม่ได้ขอหน้าเว็บ"
        return result("fail", f"{url} ขอหน้าเว็บไม่สำเร็จ: {error}")

    code = resp["status"]
    summary = f"{url} ตอบ {code} ใน {resp['time_ms']} ms"
    if resp["redirects"]:
        summary += f" (redirect {len(resp['redirects'])} ครั้ง → {resp['final_url']})"
    if tls is not None:
        summary += f" · cert ใช้ได้อีก {tls['days_left']} วัน"

    if code >= 500:
        return result("fail", summary + " ❌ ฝั่ง server มีปัญหา (ไม่ใช่เน็ตของเรา)")
    problems = []
    if code >= 400:
        problems.append("เว็บทำงาน แต่ไม่มีหน้านี้/ไม่ให้เข้า (4xx)")
    elif code >= 300:
        problems.append("ยังเป็น redirect อยู่")
    if tls is not None and tls["days_left"] < CERT_WARN_DAYS:
        problems.append(f"cert ใกล้หมดอายุ (เหลือ {tls['days_left']} วัน)")
    if resp["time_ms"] > SLOW_MS:
        problems.append("ตอบช้า")
    if problems:
        return result("warn", summary + " ⚠️ " + ", ".join(problems))
    return result("pass", summary)


def _error(target: object, summary: str, t0: float) -> ToolResult:
    return ToolResult(
        tool=TOOL,
        target=target if isinstance(target, str) else None,
        status="error",
        summary=summary,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def http_check(target: str, scheme: str = "https", timeout: int = 5) -> ToolResult:
    """ขอหน้าแรกของเว็บ (และตรวจ TLS cert ถ้าเป็น https)"""
    t0 = time.perf_counter()
    try:
        host = validate_target(target)
        timeout = validate_timeout(timeout)
    except InvalidInput as e:
        return _error(target, str(e), t0)
    if scheme not in SCHEMES:
        return _error(host, f"scheme ต้องเป็น {' หรือ '.join(SCHEMES)}", t0)

    try:
        _resolve(host)
    except OSError:
        return ToolResult(
            tool=TOOL,
            target=host,
            status="fail",
            summary=f"แปลงชื่อ {host} เป็น IP ไม่ได้ — ปัญหา DNS หรือพิมพ์ชื่อผิด (ยังไม่ได้ขอหน้าเว็บ)",
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    tls = None
    if scheme == "https":
        tls = check_tls(host, 443, timeout)
        if not tls["ok"]:
            ms = int((time.perf_counter() - t0) * 1000)
            return summarize_http(host, scheme, tls, None, ms)

    url = f"{scheme}://{f'[{host}]' if ':' in host else host}/"
    resp = fetch(url, timeout)
    return summarize_http(host, scheme, tls, resp, int((time.perf_counter() - t0) * 1000))
