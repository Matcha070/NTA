"""app — FastAPI ของเว็บแชท (Phase 7)

route (1 แท็บ = 1 ห้องแชท = 1 ChatSession):
- POST /api/chats                  → เปิดห้องใหม่ {"id": ...}
- POST /api/chats/{id}/messages    → ส่งข้อความ แล้วตอบเป็นสตรีม SSE ของ turn นั้น (จบเองที่ "idle")
- POST /api/chats/{id}/confirm     → ปุ่มยืนยัน tool ⚠️ {"yes": true/false}
- GET  /history + /api/snapshots, /api/monitor… → ผลวัดย้อนหลัง (อ่าน store อย่างเดียว ไม่สั่งวัด/ไม่ลบ)

ประตูหน้าบ้าน 3 ชั้น (เครื่องอื่นหรือเว็บอื่นต้องสั่งเครื่องเรา ping/traceroute ไม่ได้):
1. ผูก 127.0.0.1 (ทำตอนเปิด server ใน cli) — เครื่องอื่นในหอต่อเข้ามาไม่ได้เลย
2. Host ต้องเป็น 127.0.0.1 / localhost — กัน DNS rebinding: เว็บร้ายหลอกให้ชื่อของมันชี้มาที่ 127.0.0.1
   แต่เบราว์เซอร์ยังส่ง Host เป็นชื่อเว็บร้าย
3. POST ที่มี Origin ต้องมาจากหน้าเว็บของเราเอง (http://<Host เดียวกัน>) — กัน CSRF: หน้าเว็บอื่น
   ที่เปิดอยู่ในเบราว์เซอร์เดียวกันแอบยิง POST มา (เบราว์เซอร์แนบ Origin ให้เสมอ แก้ไม่ได้)
"""

import asyncio
import secrets
from collections.abc import AsyncIterable, Callable
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from nta.config import THRESHOLDS
from nta.store import Store
from nta.tools.history.monitor_results import HOURS_MAX, hourly, recent_samples
from nta.validation import LABEL_MAX, InvalidInput, validate_label
from nta.web.bridge import WebChat

LOCAL_HOSTS = ["127.0.0.1", "localhost"]
MAX_TEXT = 2000  # ข้อความเดียวยาวกว่านี้ = ไม่ใช่คำถามเรื่องเน็ต (และกิน context)
MAX_CHATS = 20  # เปิดแท็บใหม่/รีเฟรช = ห้องใหม่ · เก่าสุดที่ว่างอยู่ถูกทิ้ง กันหน่วยความจำโต
POLL_S = 0.05
STATIC = Path(__file__).parent / "static"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# CSP = บอกเบราว์เซอร์ว่าหน้านี้โหลด/รันอะไรได้บ้าง: เฉพาะไฟล์ของเราเอง ไม่มีสคริปต์ในหน้า
# frame-ancestors 'none' = เว็บอื่นเอาหน้าเราไปซ่อนใน iframe แล้วหลอกให้กดปุ่ม ⚠️ ไม่ได้ (clickjacking)
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",  # ไม่ให้เบราว์เซอร์เดาชนิดไฟล์เอง
    "Referrer-Policy": "no-referrer",
}


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class Answer(BaseModel):
    yes: bool


def create_app(make_session: Callable[[], object],
               open_store: Callable[[], Store] = Store) -> FastAPI:
    """make_session = สร้าง ChatSession ใหม่ 1 ห้อง · open_store = เปิด store (เทสส่งไฟล์ชั่วคราว)"""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.chats = {}  # id → WebChat (dict เรียงตามเวลาที่เปิด)
    chats: dict[str, WebChat] = app.state.chats

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if (request.method not in SAFE_METHODS and origin is not None
                and origin != f"http://{request.headers.get('host')}"):
            return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        # ถาม server ทุกครั้งว่าไฟล์เปลี่ยนไหม (บนเครื่องเดียวกัน แทบไม่เสียเวลา)
        # ไม่ใส่ = เบราว์เซอร์ใช้ app.js เก่าจาก cache ต่อหลังอัปเดต NTA (เจอจริงตอนลอง)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    # เพิ่มทีหลัง = ทำงานก่อน: เช็ค Host ก่อน Origin
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def find(chat_id: str) -> WebChat:
        if (chat := chats.get(chat_id)) is None:
            raise HTTPException(404, "ไม่พบห้องแชทนี้ (รีเฟรชหน้าเว็บเพื่อเปิดใหม่)")
        return chat

    def started(chat_id: str, message: Message) -> WebChat:
        """เริ่ม turn ก่อนเปิดสตรีม → ตอบ 404/409 เป็น error ปกติได้"""
        chat = find(chat_id)
        if not chat.send(message.text):
            raise HTTPException(409, "กำลังตอบข้อความก่อนหน้าอยู่")
        return chat

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.post("/api/chats")
    def open_chat() -> dict:
        idle = [cid for cid, c in chats.items() if not c.busy]
        while len(chats) >= MAX_CHATS and idle:
            del chats[idle.pop(0)]
        chat_id = secrets.token_urlsafe(16)  # เดายาก: ห้องของแท็บอื่นสั่งงานแทนกันไม่ได้
        chats[chat_id] = WebChat(make_session())
        return {"id": chat_id}

    @app.post("/api/chats/{chat_id}/messages", response_class=EventSourceResponse)
    async def send_message(chat: Annotated[WebChat, Depends(started)]) -> AsyncIterable[dict]:
        events = chat.events  # คิวของ turn นี้
        while True:
            if events.empty():
                await asyncio.sleep(POLL_S)
                continue
            event = events.get_nowait()
            yield event
            if event["kind"] == "idle":
                return

    @app.post("/api/chats/{chat_id}/confirm")
    def confirm(answer: Answer, chat: Annotated[WebChat, Depends(find)]) -> dict:
        if not chat.answer_confirm(answer.yes):
            raise HTTPException(409, "ไม่มีคำถามที่รอคำตอบอยู่")
        return {"ok": True}

    # ---------- ผลวัดย้อนหลัง (GET อย่างเดียว) ----------
    # เปิด store ใหม่ทุก request: sqlite3 ห้ามใช้ connection เดียวข้าม thread
    # และ FastAPI รัน route แบบ def คนละ thread กัน

    @app.get("/history")
    def history_page():
        return FileResponse(STATIC / "history.html")

    @app.get("/api/snapshots")
    def snapshots() -> dict:
        with open_store() as store:
            return {"snapshots": [s.model_dump() for s in store.list_snapshots(limit=50)]}

    @app.get("/api/snapshots/{snapshot_id}")
    def snapshot(snapshot_id: int) -> dict:
        with open_store() as store:
            snap = store.get_snapshot(snapshot_id)
        if snap is None:
            raise HTTPException(404, "ไม่พบผลวัดนี้")
        # ไม่ส่ง raw (output ดิบยาวๆ) และ data — หน้าเว็บโชว์แค่สรุป
        return snap.model_dump(exclude={"results": {"__all__": {"raw", "data"}}})

    @app.get("/api/monitor")
    def monitor_labels() -> dict:
        with open_store() as store:
            return {"labels": store.monitor_labels()}

    @app.get("/api/monitor/samples")
    def monitor_samples(label: Annotated[str, Query(max_length=LABEL_MAX)],
                        hours: Annotated[float, Query(gt=0, le=HOURS_MAX)] = 24) -> dict:
        try:
            label = validate_label(label)
        except InvalidInput as e:
            raise HTTPException(422, str(e)) from None
        with open_store() as store:
            samples = recent_samples(store, label, hours)
        return {"label": label, "slow_ms": THRESHOLDS.slow_ms, "hours": hourly(samples),
                "samples": [s.model_dump(exclude={"id", "label"}) for s in samples]}

    return app
