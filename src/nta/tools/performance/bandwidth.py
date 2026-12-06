"""bandwidth_test ⚠️ — วัดความเร็ว download/upload กับ speed.cloudflare.com

(env NTA_SPEED_URL ของระบบ — ไม่ใช่ .env — เปลี่ยน server ได้ · lab ตั้งเป็น https://speed.lab.test)

แนวคิด:
- โหลด/ส่งข้อมูลขยะให้เร็วที่สุด แล้วนับ byte ÷ เวลา → Mbps (= byte × 8 / วินาที / 1,000,000)
- เปิด 4 การเชื่อมต่อพร้อมกัน: TCP เส้นเดียวต้องรอ ACK เป็นช่วงๆ เติมท่อกว้างๆ ไม่เต็ม
- ใช้ data จริง → ต้องถามก่อน (confirm.py) + มีเพดาน: ≤ 10 วิ/ทิศ, ↓ ≤ 250 MB, ↑ ≤ 50 MB
- server ส่ง public IP ของเรากลับมาใน header (cf-meta-ip) → ไม่เก็บเด็ดขาด
  เก็บแค่รหัสศูนย์ข้อมูลท้าย cf-ray (เช่น BKK) ไว้บอกว่าวัดกับ server ที่ไหน
"""

import os
import threading
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor

import httpx

from nta.config import THRESHOLDS as T
from nta.models import ToolResult

TOOL = "bandwidth_test"
DEFAULT_URL = "https://speed.cloudflare.com"


def speed_base_url(env: Mapping[str, str]) -> str:
    """NTA_SPEED_URL = speed server อื่นที่มี /__down + /__up แบบเดียวกัน (lab ใช้ของตัวเอง)

    ต้องเป็น https:// ที่มีชื่อเครื่อง ไม่งั้นใช้ค่าเริ่มต้น
    """
    url = (env.get("NTA_SPEED_URL") or "").rstrip("/")
    return url if url.startswith("https://") and len(url) > len("https://") else DEFAULT_URL


BASE_URL = speed_base_url(os.environ)
STREAMS = 4
PHASE_S = 10  # ต่อทิศ
DOWN_CHUNK = 25_000_000  # byte ต่อ 1 คำขอ download
UP_CHUNK = 2_000_000  # byte ต่อ 1 คำขอ upload (เล็ก = นับได้ละเอียด)
DOWN_CAP_BYTES = 250_000_000
UP_CAP_BYTES = 50_000_000
REQUEST_TIMEOUT_S = 10
SLOW_DOWN_MBPS = T.slow_down_mbps  # เกณฑ์อยู่ใน config.py
SLOW_UP_MBPS = T.slow_up_mbps  # เกณฑ์อยู่ใน config.py


class _Meter:
    """ตัวนับ byte ที่หลาย thread บวกพร้อมกันได้"""

    def __init__(self, cap: int, deadline: float):
        self.cap, self.deadline = cap, deadline
        self.bytes = 0
        self.reserved = 0  # byte ที่จองไว้แล้ว (รวมก้อนที่กำลังส่ง)
        self.hit_cap = False
        self.colo: str | None = None
        self._lock = threading.Lock()

    def add(self, n: int) -> None:
        with self._lock:
            self.bytes += n

    def reserve(self, n: int) -> bool:
        """จองโควตาก่อนส่ง — กัน 4 เส้นเริ่มส่งพร้อมกันจนเกินเพดาน (เคยใช้จริง 56 จาก 50 MB)"""
        with self._lock:
            if time.perf_counter() >= self.deadline:
                return False
            if self.reserved + n > self.cap:
                self.hit_cap = True
                return False
            self.reserved += n
            return True

    @property
    def capped(self) -> bool:
        return self.hit_cap or self.bytes >= self.cap

    @property
    def done(self) -> bool:
        return self.bytes >= self.cap or time.perf_counter() >= self.deadline

    def note_server(self, response: httpx.Response) -> None:
        ray = response.headers.get("cf-ray", "")  # เช่น 8f00aa11bb22cc33-BKK
        if self.colo is None and "-" in ray:
            self.colo = ray.rsplit("-", 1)[1]


def _download(client: httpx.Client, meter: _Meter) -> None:
    while not meter.done:
        with client.stream("GET", f"{BASE_URL}/__down", params={"bytes": DOWN_CHUNK}) as r:
            r.raise_for_status()
            meter.note_server(r)
            for chunk in r.iter_bytes(65_536):
                meter.add(len(chunk))
                if meter.done:
                    break


def _upload(client: httpx.Client, meter: _Meter) -> None:
    payload = b"0" * UP_CHUNK
    while meter.reserve(len(payload)):
        r = client.post(f"{BASE_URL}/__up", content=payload)
        r.raise_for_status()
        meter.note_server(r)
        meter.add(len(payload))


def measure(direction: str, transport: httpx.BaseTransport | None = None) -> dict:
    """วัด 1 ทิศ ("down" | "up") → {"bytes", "seconds", "error", "colo", "capped"}"""
    worker, cap = (_download, DOWN_CAP_BYTES) if direction == "down" else (_upload, UP_CAP_BYTES)
    t0 = time.perf_counter()
    meter = _Meter(cap, t0 + PHASE_S)
    errors: list[BaseException] = []
    with httpx.Client(transport=transport, timeout=REQUEST_TIMEOUT_S) as client:

        def run() -> None:
            try:
                worker(client, meter)
            except (httpx.HTTPError, OSError) as e:
                errors.append(e)

        with ThreadPoolExecutor(max_workers=STREAMS) as pool:
            for _ in range(STREAMS):
                pool.submit(run)
    seconds = time.perf_counter() - t0
    return {
        "bytes": meter.bytes,
        "seconds": seconds,  # ไม่ปัดตรงนี้ — ปัดก่อนหารจะได้ 0 วิ ตอนเร็วมากๆ
        "error": type(errors[0]).__name__ if errors and not meter.bytes else None,
        "colo": meter.colo,
        "capped": meter.capped,
    }


def _mbps(phase: dict) -> float | None:
    if not phase["bytes"] or not phase["seconds"]:
        return None
    return round(phase["bytes"] * 8 / phase["seconds"] / 1_000_000, 1)


def _level(down: float) -> str:
    if down >= 100:
        return "เร็วมาก — สตรีม 4K หลายจอพร้อมกันได้"
    if down >= 25:
        return "ดี — พอสำหรับสตรีม 4K 1 จอ"
    if down >= SLOW_DOWN_MBPS:
        return "พอใช้ — HD / video call ได้"
    return "ช้า — video call/สตรีม HD อาจกระตุก"


def summarize_bandwidth(down: dict, up: dict, duration_ms: int = 0) -> ToolResult:
    down_mbps, up_mbps = _mbps(down), _mbps(up)
    used_mb = round((down["bytes"] + up["bytes"]) / 1_000_000)
    colo = down.get("colo") or up.get("colo")

    if down_mbps is None:
        status = "fail"
        summary = (
            f"ติดต่อ speed test server ไม่ได้ ({down['error'] or 'ไม่ได้ข้อมูลเลย'}) "
            "— ไม่ได้ต่อเน็ต หรือเครือข่ายนี้บล็อก speed.cloudflare.com"
        )
    else:
        up_text = f"↑ {up_mbps:g} Mbps" if up_mbps is not None else f"↑ วัดไม่ได้ ({up['error']})"
        summary = (
            f"↓ {down_mbps:g} Mbps (≈ {round(down_mbps / 8, 1):g} MB/s) · {up_text}"
            + (f" · server {colo}" if colo else "")
            + f" · ใช้ data ~{used_mb} MB — {_level(down_mbps)}"
        )
        problems = []
        if down_mbps < SLOW_DOWN_MBPS:
            problems.append("download ช้า")
        if up_mbps is None:
            problems.append("วัด upload ไม่ได้")
        elif up_mbps < SLOW_UP_MBPS:
            problems.append("upload ช้า — video call/ส่งไฟล์ขึ้น cloud จะช้า")
        status = "warn" if problems else "pass"
        if problems:
            summary += " ⚠️ " + ", ".join(problems)
        # บอกทิศ + บอกว่าเป็นเพดานของ NTA เอง — eval: "ถึงเพดาน data" เฉยๆ AI อ่านเป็น data cap ของ ISP
        caps = [f"{arrow} {cap // 1_000_000} MB" for arrow, phase, cap in
                (("↓", down, DOWN_CAP_BYTES), ("↑", up, UP_CAP_BYTES)) if phase.get("capped")]
        if caps:
            summary += (f" · ℹ️ {', '.join(caps)}: หยุดวัดก่อนครบเวลาเพราะครบเพดาน data ที่ NTA "
                        "ตั้งเองกันเปลืองเน็ต (ไม่ใช่ ISP จำกัด) — ทิศนั้นจริงอาจเร็วกว่านี้เล็กน้อย")

    return ToolResult(
        tool=TOOL,
        status=status,
        summary=summary,
        data={
            "down_mbps": down_mbps,
            "up_mbps": up_mbps,
            "down_bytes": down["bytes"],
            "up_bytes": up["bytes"],
            "data_used_mb": used_mb,
            "server": colo,
            "down_seconds": round(down["seconds"], 2),
            "up_seconds": round(up["seconds"], 2),
            "capped": bool(down.get("capped") or up.get("capped")),
        },
        duration_ms=duration_ms,
    )


def _transport() -> httpx.BaseTransport | None:
    return None  # None = เน็ตจริง · เทสแทนที่ด้วย server ปลอม


def bandwidth_test() -> ToolResult:
    """⚠️ วัด download แล้วตามด้วย upload (ทิศละ ≤ 10 วิ) — ต้องผ่าน confirm ก่อนเรียก"""
    t0 = time.perf_counter()
    down = measure("down", _transport())
    up = measure("up", _transport()) if down["bytes"] else {**down, "bytes": 0}
    return summarize_bandwidth(down, up, int((time.perf_counter() - t0) * 1000))
