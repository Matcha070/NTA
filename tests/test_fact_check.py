"""เทส agent/fact_check.py — ตัวเลขในคำตอบต้องหาเจอในหลักฐาน (ผล tool / ข้อความผู้ใช้)"""

from nta.agent.fact_check import unverified_numbers

PING = (
    '{"tool":"ping_host","summary":"1.1.1.1 ตอบ 10/10 · avg 47.6 ms (40–61) · jitter 12.3 ms",'
    '"data":{"avg_ms":47.6,"max_ms":61.0,"jitter_ms":12.3,"loss_pct":0.0}}'
)
WIFI = '{"data":{"rssi_dbm":-64,"signal_pct":78,"rx_mbps":650,"radio":"802.11ac"}}'


def test_numbers_from_tools_pass():
    answer = "เฉลี่ย 47.6 ms (40–61 ms) jitter 12.3 ms สัญญาณ -64 dBm (78%) link 650 Mbps"
    assert unverified_numbers(answer, [PING, WIFI]) == []


def test_invented_number_is_caught():
    assert unverified_numbers("jitter สูง 343.7 ms", [PING]) == ["343.7"]


def test_rounding_is_allowed_but_not_a_different_number():
    assert unverified_numbers("ประมาณ 48 ms", [PING]) == []  # ปัด 47.6
    assert unverified_numbers("ประมาณ 47 ms", [PING]) == ["47"]


def test_small_numbers_and_list_numbering_are_skipped():
    answer = "1. ping ได้ 4/4\n2. loss 0%\n3. ลองอีก 10 ครั้ง"
    assert unverified_numbers(answer, []) == []


def test_ip_addresses_are_not_numbers():
    assert unverified_numbers("ping 1.1.1.1 และ router 192.168.1.1", []) == []


def test_ipv6_is_not_numbers():
    assert unverified_numbers("IPv6 2400:cb00:2049::1 ใช้ได้", []) == []


def test_minus_sign_and_unicode_minus():
    assert unverified_numbers("สัญญาณ −64 dBm", [WIFI]) == []


def test_thousands_separator():
    assert unverified_numbers("ใช้ไป 1,470 token", ['{"tokens": 1470}']) == []


def test_units_glued_to_numbers():
    assert unverified_numbers("link 650Mbps แบบ 802.11ac", [WIFI]) == []


def test_names_with_digits_are_not_numbers():
    assert unverified_numbers("โมเดล qwen3 กับ llama3.1 บน h264", []) == []


def test_numbers_the_user_said_count_as_evidence():
    assert unverified_numbers("ปิง 150 ms ถือว่าสูง", ["เล่นเกมปิง 150"]) == []


def test_each_number_reported_once_in_order():
    assert unverified_numbers("343.7 แล้วก็ 99 แล้วก็ 343.7", []) == ["343.7", "99"]
