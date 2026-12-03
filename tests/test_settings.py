"""เทส settings.py — อ่านค่า LLM จาก env / .env (env จริงชนะ .env) + ตรวจค่าผิด"""

import pytest

from nta.settings import DEFAULTS, Settings, SettingsError, load_settings


def write_env(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_when_nothing_is_set(tmp_path):
    s = load_settings(env={}, dotenv_path=tmp_path / "missing.env")
    assert s == Settings()
    assert s.base_url == "http://localhost:11434/v1"
    assert s.model == "qwen3:8b"
    assert s.context_length == DEFAULTS["NTA_CONTEXT_LENGTH"] == 8192


def test_reads_dotenv_file(tmp_path):
    path = write_env(tmp_path, "# comment\nNTA_MODEL=qwen3:4b\nNTA_CONTEXT_LENGTH=16384\n")
    s = load_settings(env={}, dotenv_path=path)
    assert s.model == "qwen3:4b"
    assert s.context_length == 16384


def test_real_env_wins_over_dotenv(tmp_path):
    path = write_env(tmp_path, "NTA_MODEL=qwen3:4b\n")
    s = load_settings(env={"NTA_MODEL": "llama3.1"}, dotenv_path=path)
    assert s.model == "llama3.1"


def test_empty_value_means_default(tmp_path):
    # .env.example มี NTA_API_KEY= (ว่าง) → ต้องไม่กลายเป็น model ว่าง ฯลฯ
    path = write_env(tmp_path, "NTA_MODEL=\nNTA_API_KEY=\n")
    s = load_settings(env={}, dotenv_path=path)
    assert s.model == "qwen3:8b"
    assert s.api_key == ""


def test_host_strips_v1_for_native_api():
    s = Settings(base_url="http://127.0.0.1:11434/v1/")
    assert s.host == "http://127.0.0.1:11434"


@pytest.mark.parametrize("url", ["localhost:11434/v1", "ftp://x/v1", "http://", "http://a b/v1"])
def test_bad_base_url_is_rejected(tmp_path, url):
    with pytest.raises(SettingsError, match="NTA_BASE_URL"):
        load_settings(env={"NTA_BASE_URL": url}, dotenv_path=tmp_path / "none")


@pytest.mark.parametrize("value", ["abc", "1024", "999999999"])
def test_bad_context_length_is_rejected(tmp_path, value):
    with pytest.raises(SettingsError, match="NTA_CONTEXT_LENGTH"):
        load_settings(env={"NTA_CONTEXT_LENGTH": value}, dotenv_path=tmp_path / "none")


def test_api_key_is_hidden_from_repr():
    s = Settings(api_key="sk-secret-123")
    assert "sk-secret-123" not in repr(s)
    assert "sk-secret-123" not in str(s)


def test_is_local():
    assert Settings().is_local
    assert Settings(base_url="http://127.0.0.1:11434/v1").is_local
    assert not Settings(base_url="https://api.example.com/v1").is_local
