"""settings — ค่าตั้งของ LLM: คุยกับใคร (base_url) ใช้โมเดลอะไร context ใหญ่แค่ไหน

แนวคิด:
- อ่านจาก env จริงก่อน แล้วค่อย .env (ไฟล์นี้อยู่ใน .gitignore) แล้วค่อยค่าเริ่มต้น
  (เหมือนคำสั่งหน้างานชนะคู่มือ และคู่มือชนะค่าโรงงาน)
- ค่าว่าง เช่น `NTA_API_KEY=` ใน .env.example = ใช้ค่าเริ่มต้น
- api_key ไม่แสดงใน repr/log (กันหลุดตอน debug)
- NTA_CONTEXT_LENGTH = ขนาด context ที่ "เรา" จะใช้คำนวณตอนบีบประวัติแชท
  ส่วนขนาดจริงของ Ollama ต้องตั้งฝั่ง server: OLLAMA_CONTEXT_LENGTH=8192 ollama serve
  (docs ล่าสุด: ค่าเริ่มต้นขึ้นกับ VRAM — การ์ดจอ < 24 GiB ได้แค่ 4k)
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

DEFAULTS = {
    "NTA_BASE_URL": "http://localhost:11434/v1",  # Ollama แบบ OpenAI-compatible
    "NTA_MODEL": "qwen3:8b",
    "NTA_API_KEY": "",
    "NTA_CONTEXT_LENGTH": 8192,
}
CONTEXT_MIN, CONTEXT_MAX = 4096, 262_144
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class SettingsError(ValueError):
    """ค่าตั้งผิด — ข้อความบอกชื่อตัวแปรและวิธีแก้"""


@dataclass(frozen=True)
class Settings:
    base_url: str = DEFAULTS["NTA_BASE_URL"]
    model: str = DEFAULTS["NTA_MODEL"]
    api_key: str = field(default="", repr=False)  # ไม่โชว์ใน repr
    context_length: int = DEFAULTS["NTA_CONTEXT_LENGTH"]

    @property
    def host(self) -> str:
        """ที่อยู่ของ API ดั้งเดิมของ Ollama (/api/tags) = base_url ตัด /v1 ออก"""
        url = self.base_url.rstrip("/")
        return url.removesuffix("/v1")

    @property
    def is_local(self) -> bool:
        return urlsplit(self.base_url).hostname in LOCAL_HOSTS


def _check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or " " in url:
        raise SettingsError(
            f"NTA_BASE_URL ไม่ถูกต้อง: {url!r} — ตัวอย่างที่ถูก: http://localhost:11434/v1"
        )
    return url


def _check_context(value: object) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = None
    if n is None or not CONTEXT_MIN <= n <= CONTEXT_MAX:
        raise SettingsError(
            f"NTA_CONTEXT_LENGTH ต้องเป็นตัวเลข {CONTEXT_MIN}–{CONTEXT_MAX} (ได้ {value!r})"
        )
    return n


def load_settings(
    env: Mapping[str, str] | None = None, dotenv_path: str | Path = ".env"
) -> Settings:
    """env=None → ใช้ os.environ จริง · เทสส่ง dict มาเองได้"""
    env = os.environ if env is None else env
    from_file = dotenv_values(dotenv_path) if Path(dotenv_path).is_file() else {}

    def get(key: str):
        for source in (env, from_file):
            value = source.get(key)
            if value:  # ไม่มี หรือว่าง → ไปดูแหล่งถัดไป
                return value.strip()
        return DEFAULTS[key]

    return Settings(
        base_url=_check_url(get("NTA_BASE_URL")),
        model=get("NTA_MODEL"),
        api_key=get("NTA_API_KEY"),
        context_length=_check_context(get("NTA_CONTEXT_LENGTH")),
    )
