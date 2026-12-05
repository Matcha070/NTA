"""llm_client — ด่านตรวจก่อนแชท: Ollama เปิดอยู่ไหม และมีโมเดลที่ตั้งไว้หรือยัง

แนวคิด:
- Ollama มี 2 ประตู: /v1/... (OpenAI-compatible ใช้คุยกับโมเดล) และ /api/... (ของ Ollama เอง)
  → เช็กด้วย GET /api/tags = รายชื่อโมเดลที่ดาวน์โหลดไว้แล้ว
- ไม่มี tag = ":latest" (llama3.1 == llama3.1:latest)
- พังแบบไหนก็บอก "วิธีแก้" + ทางเลือกที่ไม่ใช้ AI (nta check --summary)
- NTA ไม่ดาวน์โหลดโมเดลให้เอง (ไฟล์หลาย GB) — แค่บอกคำสั่งให้ผู้ใช้รันเอง
- GET /api/ps = โมเดลที่โหลดอยู่ + context_length ที่ใช้จริง → เทียบกับ NTA_CONTEXT_LENGTH
  (เจอจริง: Ollama ให้ 4096 แต่ NTA คิดว่า 8192 → ตัวบีบ context เริ่มช้าเกินไป)
"""

from dataclasses import dataclass, field

import httpx

from nta.settings import Settings

TIMEOUT_S = 3
FALLBACK = "ระหว่างนี้ใช้ nta check --summary หรือ nta perf --summary ได้ (ไม่ใช้ AI)"


@dataclass(frozen=True)
class Health:
    ok: bool
    message: str  # ภาษาคน + วิธีแก้
    models: list[str] = field(default_factory=list)


def _full_name(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


def _transport() -> httpx.BaseTransport | None:
    return None  # None = Ollama จริง · เทสแทนที่ด้วย server ปลอม


def check_llm(settings: Settings, transport: httpx.BaseTransport | None = None) -> Health:
    """GET {host}/api/tags → Health(ok, message, models)"""
    if not settings.is_local:
        return Health(True, f"ใช้ LLM นอกเครื่อง ({settings.base_url}) — ข้ามการตรวจ Ollama")

    url = f"{settings.host}/api/tags"
    try:
        with httpx.Client(transport=transport or _transport(), timeout=TIMEOUT_S) as client:
            response = client.get(url)
        response.raise_for_status()
        models = [m["name"] for m in response.json().get("models", [])]
    except (httpx.ConnectError, httpx.TimeoutException):
        return Health(
            False,
            f"ติดต่อ Ollama ที่ {settings.host} ไม่ได้ — เปิดแอป Ollama หรือรัน `ollama serve` "
            f"แล้วลองใหม่ · {FALLBACK}",
        )
    except httpx.HTTPStatusError as e:
        return Health(False, f"Ollama ตอบ HTTP {e.response.status_code} — ลองรีสตาร์ท Ollama · {FALLBACK}")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return Health(
            False,
            f"{settings.host} ตอบกลับมาแต่ไม่ใช่รูปแบบของ Ollama — ตรวจ NTA_BASE_URL · {FALLBACK}",
        )

    wanted = _full_name(settings.model)
    if wanted not in {_full_name(m) for m in models}:
        have = ", ".join(models) if models else "(ยังไม่มีเลย)"
        return Health(
            False,
            f"Ollama เปิดอยู่ แต่ยังไม่มีโมเดล {settings.model} — ดาวน์โหลดเองด้วย "
            f"`ollama pull {settings.model}` (ไฟล์หลาย GB) หรือเปลี่ยน NTA_MODEL เป็นตัวที่มี: {have}",
            models,
        )
    return Health(True, f"Ollama พร้อม — โมเดล {settings.model}", models)


def loaded_context(settings: Settings, transport: httpx.BaseTransport | None = None) -> int | None:
    """GET {host}/api/ps → context ที่โมเดลซึ่งโหลดอยู่ใช้จริง (คอลัมน์ CONTEXT ของ `ollama ps`)

    None = ยังไม่รู้: โมเดลยังไม่ถูกโหลด / ตรวจไม่ได้ / LLM นอกเครื่อง — เป็นแค่คำแนะนำ เลยไม่ล่ม
    """
    if not settings.is_local:
        return None
    try:
        with httpx.Client(transport=transport or _transport(), timeout=TIMEOUT_S) as client:
            response = client.get(f"{settings.host}/api/ps")
        response.raise_for_status()
        wanted = _full_name(settings.model)
        for m in response.json().get("models", []):
            if _full_name(m["name"]) == wanted:
                return int(m["context_length"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return None


def context_warning(settings: Settings, actual: int | None) -> str | None:
    """Ollama ให้ context น้อยกว่าที่ NTA คิด → ข้อความเตือน + วิธีแก้ · พอ/ไม่รู้ = None"""
    if actual is None or actual >= settings.context_length:
        return None
    return (
        f"⚠️ Ollama ให้ context จริงแค่ {actual} token แต่ NTA ตั้งไว้ {settings.context_length} "
        f"(NTA_CONTEXT_LENGTH) — แชทยาวๆ ข้อความเก่าจะถูกตัดทิ้งเงียบๆ ก่อน NTA ทันบีบ\n"
        f"   แก้: ปิด Ollama แล้วเปิดใหม่ด้วย OLLAMA_CONTEXT_LENGTH={settings.context_length} "
        f"(เช่น $env:OLLAMA_CONTEXT_LENGTH=\"{settings.context_length}\"; ollama serve) "
        f"· หรือตั้ง NTA_CONTEXT_LENGTH={actual} ให้ตรงกับของจริง"
    )
