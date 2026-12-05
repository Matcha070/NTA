"""เทส agent/llm_client.py — health check ของ Ollama (GET /api/tags) ด้วย server ปลอม"""

import httpx
import pytest

from nta.agent.llm_client import check_llm, context_warning, loaded_context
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


# ---------- context ที่ Ollama ใช้จริง (GET /api/ps) ----------
def ps_server(*loaded, seen=None):
    """loaded = (ชื่อ, context_length) ของโมเดลที่โหลดอยู่ — รูปแบบเดียวกับ Ollama 0.40 จริง"""
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        return httpx.Response(200, json={"models": [
            {"name": n, "model": n, "context_length": ctx, "runner": "llamacpp"}
            for n, ctx in loaded]})

    return httpx.MockTransport(handler)


def test_loaded_context_reads_api_ps():
    seen = []
    assert loaded_context(LOCAL, ps_server(("llama3.1:latest", 2048), ("qwen3:8b", 4096),
                                           seen=seen)) == 4096
    assert seen == ["http://localhost:11434/api/ps"]


def test_loaded_context_model_without_tag_means_latest():
    assert loaded_context(Settings(model="llama3.1"), ps_server(("llama3.1:latest", 8192))) == 8192


def test_model_not_loaded_yet_is_unknown():
    assert loaded_context(LOCAL, ps_server()) is None  # ยังไม่โหลด = ยังไม่มีป้ายให้อ่าน


@pytest.mark.parametrize("transport", [
    failing(httpx.ConnectError),
    httpx.MockTransport(lambda r: httpx.Response(500)),
    httpx.MockTransport(lambda r: httpx.Response(200, text="<html>")),
    httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})),
])
def test_cannot_tell_is_unknown_not_a_crash(transport):
    assert loaded_context(LOCAL, transport) is None  # แค่คำแนะนำ — ตรวจไม่ได้ก็เงียบไว้


def test_remote_provider_has_no_api_ps():
    def boom(request):
        raise AssertionError("ต้องไม่ยิง /api/ps ไป provider นอกเครื่อง")

    assert loaded_context(Settings(base_url="https://api.example.com/v1"),
                          httpx.MockTransport(boom)) is None


def test_warning_when_ollama_gives_less_than_nta_expects():
    note = context_warning(Settings(context_length=8192), 4096)
    assert "4096" in note and "8192" in note
    assert "OLLAMA_CONTEXT_LENGTH=8192" in note  # บอกวิธีแก้


@pytest.mark.parametrize("actual", [8192, 32768, None])
def test_no_warning_when_enough_or_unknown(actual):
    assert context_warning(Settings(context_length=8192), actual) is None
