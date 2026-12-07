"""เทส web/app — FastAPI ของเว็บแชท: route, สตรีม SSE ต่อ turn, กัน Host/Origin"""

import json
import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nta.web.app
from nta.web.app import MAX_CHATS, MAX_TEXT, create_app

BASE = "http://127.0.0.1:8765"


class FakeSession:
    def __init__(self):
        self.ask_confirm = input
        self.on_tool = self.on_tool_done = self.on_plan = self.on_report = None
        self.release = threading.Event()
        self.release.set()

    def ask(self, text):
        self.release.wait(5)
        if self.on_tool:
            self.on_tool("ping_host", {"target": "1.1.1.1"})
        return f"ตอบ: {text}"


@pytest.fixture
def made():
    return []


@pytest.fixture
def client(made):
    def factory():
        made.append(FakeSession())
        return made[-1]
    app = create_app(factory)
    return TestClient(app, base_url=BASE)


def new_chat(client) -> str:
    r = client.post("/api/chats")
    assert r.status_code == 200
    return r.json()["id"]


def sse_events(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_a_message_streams_the_whole_turn(client):
    chat = new_chat(client)
    r = client.post(f"/api/chats/{chat}/messages", json={"text": "ping 1.1.1.1"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = sse_events(r.text)
    assert [e["kind"] for e in events] == ["user", "tool", "answer", "idle"]
    assert events[2]["text"] == "ตอบ: ping 1.1.1.1"


def test_each_tab_gets_its_own_session(client, made):
    a, b = new_chat(client), new_chat(client)
    assert a != b and len(made) == 2


def test_unknown_chat_is_404(client):
    assert client.post("/api/chats/nope/messages", json={"text": "hi"}).status_code == 404
    assert client.post("/api/chats/nope/confirm", json={"yes": True}).status_code == 404


def test_busy_chat_is_409(client, made):
    chat = new_chat(client)
    session = made[-1]
    session.release.clear()  # turn แรกค้างไว้
    web = client.app.state.chats[chat]
    assert web.send("ข้อความแรก")
    assert client.post(f"/api/chats/{chat}/messages", json={"text": "ซ้อน"}).status_code == 409
    session.release.set()


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "x" * (MAX_TEXT + 1)}, {}])
def test_bad_message_is_422(client, body):
    chat = new_chat(client)
    assert client.post(f"/api/chats/{chat}/messages", json=body).status_code == 422


def test_confirm_without_a_question_is_409(client):
    chat = new_chat(client)
    assert client.post(f"/api/chats/{chat}/confirm", json={"yes": True}).status_code == 409


def test_confirm_answers_a_waiting_question(client):
    chat = new_chat(client)
    web = client.app.state.chats[chat]
    web.session.ask = lambda text: web.session.ask_confirm("⚠️ รันเลยไหม? [y/N] ")
    web.send("วัด bufferbloat")
    assert web.events.get(timeout=5)["kind"] == "user"
    assert web.events.get(timeout=5)["kind"] == "confirm"
    assert client.post(f"/api/chats/{chat}/confirm", json={"yes": True}).status_code == 200
    assert web.events.get(timeout=5) == {"kind": "answer", "text": "y"}


def test_old_chats_are_dropped(client):
    first = new_chat(client)
    for _ in range(MAX_CHATS):
        new_chat(client)
    assert len(client.app.state.chats) == MAX_CHATS
    assert first not in client.app.state.chats


# ---------- ประตูหน้าบ้าน: Host / Origin ----------

@pytest.mark.parametrize("host", ["evil.example", "192.168.50.20", "0.0.0.0"])
def test_other_host_names_are_refused(made, host):
    """DNS rebinding: เว็บร้ายชี้ชื่อตัวเองมาที่ 127.0.0.1 → Host ยังเป็นชื่อเว็บร้าย"""
    c = TestClient(create_app(lambda: FakeSession()), base_url=f"http://{host}:8765")
    assert c.post("/api/chats").status_code == 400
    assert c.get("/").status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_local_host_names_work(host):
    c = TestClient(create_app(lambda: FakeSession()), base_url=f"http://{host}:8765")
    assert c.post("/api/chats").status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "http://127.0.0.1:9999", "null"])
def test_posts_from_other_pages_are_refused(client, origin):
    """CSRF: หน้าเว็บอื่นในเบราว์เซอร์เดียวกันยิง POST มาที่เราไม่ได้"""
    assert client.post("/api/chats", headers={"Origin": origin}).status_code == 403


def test_posts_from_our_own_page_work(client):
    assert client.post("/api/chats", headers={"Origin": BASE}).status_code == 200


# ---------- หน้าเว็บ ----------

STATIC = Path(nta.web.app.__file__).parent / "static"


def test_page_and_its_files_are_served(client):
    page = client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert '<script src="/static/app.js"' in page.text
    for name in ("app.js", "style.css"):
        assert client.get(f"/static/{name}").status_code == 200


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/style.css"])
def test_page_files_are_always_revalidated(client, path):
    """อัปเดต NTA แล้วต้องได้หน้าเว็บใหม่ (เจอจริง: เบราว์เซอร์ใช้ app.js เก่าจาก cache)"""
    assert client.get(path).headers["cache-control"] == "no-cache"


def test_page_forbids_inline_scripts_and_framing(client):
    """CSP: สคริปต์รันได้เฉพาะไฟล์ของเรา · ห้ามเว็บอื่นใส่หน้าเราใน iframe (clickjacking ปุ่ม ⚠️)"""
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert "frame-ancestors 'none'" in csp
    assert client.get("/static/app.js").headers["content-security-policy"] == csp


def test_page_never_renders_text_as_html():
    """ข้อความจาก AI / tool ต้องเป็นตัวอักษรเสมอ (textContent) — ห้ามช่องที่ตีความเป็น HTML/โค้ด"""
    for name in ("index.html", "app.js"):
        code = (STATIC / name).read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert bad not in code, f"{name}: {bad}"
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)  # ไม่มี <script> แบบเขียนโค้ดในหน้า
    assert not re.search(r"\son[a-z]+=", html)  # ไม่มี onclick= ฯลฯ (CSP บล็อกอยู่แล้ว)


def test_no_api_docs_page(client):
    """ไม่เปิดหน้า /docs ให้ใครสำรวจ API"""
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
