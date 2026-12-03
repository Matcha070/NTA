import pytest

from nta.validation import (
    InvalidInput,
    validate_count,
    validate_duration,
    validate_hops,
    validate_port,
    validate_target,
    validate_timeout,
)

# ---------- target: ต้องผ่าน ----------
GOOD_TARGETS = [
    "1.1.1.1",
    "192.168.1.1",
    "2405:9800::1",
    "::1",
    "fe80::9efa:96ff:fe12:8000%4",  # IPv6 + zone id (Windows)
    "fe80::1%wlan0",  # zone id แบบชื่อ (Linux)
    "github.com",
    "www.google.co.th",
    "localhost",
    "my-router",
    "github.com.",  # จุดท้าย = ชื่อเต็ม (FQDN) ถูกกติกา
    "a" * 63 + ".com",
]


@pytest.mark.parametrize("target", GOOD_TARGETS)
def test_good_targets_pass(target):
    assert validate_target(target) == target


def test_surrounding_spaces_are_trimmed():
    assert validate_target("  github.com  ") == "github.com"


# ---------- target: ต้องโดนปฏิเสธ ----------
BAD_TARGETS = [
    "",
    "   ",
    "google.com; rm -rf /",  # command injection
    "google.com && del *.*",
    "google.com | whoami",
    "$(whoami)",
    "`whoami`",
    "a.com\nb.com",  # ขึ้นบรรทัดใหม่
    "-t",  # argument injection: ping จะคิดว่าเป็น option
    "--help",
    "-n.com",  # ท่อนขึ้นต้นด้วย -
    "bad-.com",  # ท่อนลงท้ายด้วย -
    "under_score.com",
    "space here.com",
    "a..com",  # ท่อนว่าง
    "a" * 64 + ".com",  # ท่อนยาวเกิน 63
    ("a" * 60 + ".") * 5,  # ยาวรวมเกิน 253
    "999.1.1.1",  # ดูเหมือน IP แต่ผิด → ห้ามหลุดไปเป็น hostname
    "1.2.3",
    "fe80::1%4; whoami",  # แอบใส่คำสั่งใน zone id
    "กูเกิล.com",  # ตัวอักษรนอก a-z (ยังไม่รองรับ IDN)
    "http://github.com",  # เป็น URL ไม่ใช่ host
    "github.com:443",  # host + port ต้องแยกกันส่ง
]


@pytest.mark.parametrize("target", BAD_TARGETS)
def test_bad_targets_rejected(target):
    with pytest.raises(InvalidInput):
        validate_target(target)


@pytest.mark.parametrize("target", [None, 123, ["github.com"]])
def test_non_string_target_rejected(target):
    with pytest.raises(InvalidInput):
        validate_target(target)


# ---------- ตัวเลข: ขอบเขตตามกฎความปลอดภัยข้อ 3 ----------
@pytest.mark.parametrize(
    "func, good, bad",
    [
        (validate_port, [1, 443, 65535], [0, 65536, -1]),
        (validate_count, [1, 4, 10], [0, 11, 100]),
        (validate_hops, [1, 15, 30], [0, 31]),
        (validate_timeout, [1, 30], [0, 31]),
        (validate_duration, [5, 20, 60], [4, 61]),  # latency_monitor ≤ 60 วิ
    ],
)
def test_number_limits(func, good, bad):
    for v in good:
        assert func(v) == v
    for v in bad:
        with pytest.raises(InvalidInput):
            func(v)


@pytest.mark.parametrize("value", ["443", 4.5, True, None])
def test_numbers_must_be_real_ints(value):
    # True เป็น int ใน Python (True == 1) — ต้องกันไว้ไม่ให้หลุด
    with pytest.raises(InvalidInput):
        validate_port(value)
