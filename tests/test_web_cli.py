"""เทสคำสั่ง nta web — เปิดเว็บแชทที่ 127.0.0.1 เท่านั้น (ไม่รัน server จริง)"""

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from nta import cli
from nta.agent.llm_client import Health
from nta.cli import app

runner = CliRunner()


@pytest.fixture
def web(monkeypatch):
    """Ollama พร้อม · แทน uvicorn.run / เปิดเบราว์เซอร์ / make_session ด้วยตัวจด"""
    state = {"run": [], "opened": [], "sessions": []}

    def fake_make(settings):
        state["sessions"].append(settings)
        return cli.ChatSession(settings, client=object())

    monkeypatch.setattr(cli, "check_llm", lambda s, transport=None: Health(True, f"พร้อม {s.model}"))
    monkeypatch.setattr(cli, "make_session", fake_make)
    monkeypatch.setattr(cli, "_open_later", lambda url: state["opened"].append(url))
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: state["run"].append((app, kw)))
    return state


def test_serves_on_localhost_only(web):
    out = runner.invoke(app, ["web"])
    assert out.exit_code == 0, out.output
    [(_, kw)] = web["run"]
    assert kw["host"] == "127.0.0.1" and kw["port"] == cli.WEB_PORT
    assert "http://127.0.0.1:8765" in out.output
    assert "127.0.0.1" in out.output and "เครื่องอื่น" in out.output  # บอกเหตุผลด้วย


def test_there_is_no_host_option(web):
    """ไม่มีช่องให้พิมพ์ --host 0.0.0.0 (เปิดให้ทั้งหอสั่ง ping ผ่านเครื่องเรา)"""
    out = runner.invoke(app, ["web", "--host", "0.0.0.0"])
    assert out.exit_code == 2 and web["run"] == []


@pytest.mark.parametrize("port", ["80", "0", "70000"])
def test_port_must_be_unprivileged(web, port):
    assert runner.invoke(app, ["web", "--port", port]).exit_code == 2
    assert web["run"] == []


def test_custom_port(web):
    out = runner.invoke(app, ["web", "--port", "9000", "--no-open"])
    assert out.exit_code == 0
    assert web["run"][0][1]["port"] == 9000 and web["opened"] == []


def test_opens_the_browser_by_default(web):
    runner.invoke(app, ["web"])
    assert web["opened"] == ["http://127.0.0.1:8765"]


def test_stops_when_ollama_is_not_ready(web, monkeypatch):
    monkeypatch.setattr(cli, "check_llm", lambda s, transport=None: Health(False, "เปิด ollama serve"))
    out = runner.invoke(app, ["web"])
    assert out.exit_code == 1 and "ollama serve" in out.output
    assert web["run"] == []


def test_each_tab_gets_a_real_session_with_the_chosen_model(web):
    runner.invoke(app, ["web", "--model", "qwen3:4b", "--no-open"])
    served = web["run"][0][0]
    client = TestClient(served, base_url="http://127.0.0.1:8765")
    assert client.post("/api/chats").status_code == 200
    assert [s.model for s in web["sessions"]] == ["qwen3:4b"]
