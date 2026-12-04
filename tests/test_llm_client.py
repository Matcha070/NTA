"""เทส agent/llm_client.py — health check ของ Ollama (GET /api/tags) ด้วย server ปลอม"""

import httpx
import pytest

from nta.agent.llm_client import check_llm
from nta.settings import Settings

LOCAL = Settings()  # http://localhost:11434/v1, qwen3:8b


def tags_server(*names, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        return httpx.Response(200, json={"models": [{"name": n} for n in names]})

    return httpx.MockTransport(handler)


def failing(exc_type):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc_type("boom", request=request)

    return httpx.MockTransport(handler)


def test_ready_when_model_is_installed():
    seen = []
    h = check_llm(LOCAL, tags_server("llama3.1:latest", "qwen3:8b", seen=seen))
    assert h.ok
    assert "qwen3:8b" in h.message
    assert h.models == ["llama3.1:latest", "qwen3:8b"]
    assert seen == ["http://localhost:11434/api/tags"]  # ใช้ประตู /api ไม่ใช่ /v1


def test_model_without_tag_means_latest():
    h = check_llm(Settings(model="llama3.1"), tags_server("llama3.1:latest"))
    assert h.ok


def test_missing_model_says_how_to_pull():
    h = check_llm(LOCAL, tags_server("llama3.1:latest"))
    assert not h.ok
    assert "ollama pull qwen3:8b" in h.message
    assert "llama3.1:latest" in h.message  # บอกว่ามีโมเดลอะไรให้เลือกแทน


def test_no_models_at_all():
    h = check_llm(LOCAL, tags_server())
    assert not h.ok
    assert "ollama pull" in h.message
    assert h.models == []


@pytest.mark.parametrize("exc", [httpx.ConnectError, httpx.ReadTimeout])
def test_ollama_not_running(exc):
    h = check_llm(LOCAL, failing(exc))
    assert not h.ok
    assert "ollama serve" in h.message
    assert "nta check --summary" in h.message  # ทางเลือกที่ไม่ใช้ AI


def test_http_error_status():
    h = check_llm(LOCAL, httpx.MockTransport(lambda r: httpx.Response(500, text="oops")))
    assert not h.ok
    assert "500" in h.message


def test_not_json():
    h = check_llm(LOCAL, httpx.MockTransport(lambda r: httpx.Response(200, text="<html>")))
    assert not h.ok
    assert "Ollama" in h.message


def test_remote_provider_skips_ollama_check():
    def boom(request):
        raise AssertionError("ต้องไม่ยิง /api/tags ไป provider นอกเครื่อง")

    h = check_llm(Settings(base_url="https://api.example.com/v1"), httpx.MockTransport(boom))
    assert h.ok
    assert "ข้าม" in h.message
