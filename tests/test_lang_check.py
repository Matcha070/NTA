"""เทส agent/lang_check.py — หาคำภาษาอื่น (จีน/ญี่ปุ่น/เกาหลี) ที่หลุดมาในคำตอบ"""

import pytest

from nta.agent.lang_check import foreign_words


def test_finds_chinese_word():
    assert foreign_words("ตอนนี้มี 丢包 อยู่ 2%") == ["丢包"]


def test_finds_japanese_and_korean():
    assert foreign_words("ปิง ネット ดี 인터넷") == ["ネット", "인터넷"]


def test_each_word_once_in_order():
    assert foreign_words("延迟 สูง 丢包 และ 延迟") == ["延迟", "丢包"]


@pytest.mark.parametrize("text", [
    "ping 47.6 ms ถือว่าดี ✅",
    "packet loss 0% · jitter → ต่ำ ℹ️ 5°C",
    "**ต่อเน็ตได้** (Wi-Fi 5 GHz, -55 dBm)",
    "",
])
def test_thai_english_and_symbols_are_fine(text):
    assert foreign_words(text) == []
