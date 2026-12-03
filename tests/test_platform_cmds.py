import sys

import pytest

from nta.platform_cmds import CommandError, run_command
from nta.validation import InvalidInput


def test_runs_list_command():
    out = run_command([sys.executable, "-c", "print('hi')"])
    assert out.returncode == 0
    assert out.stdout.strip() == "hi"


def test_string_command_refused():
    # ส่งเป็นข้อความเดียว = เสี่ยงต้องใช้ shell → ห้าม
    with pytest.raises(TypeError):
        run_command("ping 1.1.1.1")


def test_timeout_limit_enforced():
    with pytest.raises(InvalidInput):
        run_command([sys.executable, "-c", "pass"], timeout=999)


def test_missing_command():
    with pytest.raises(CommandError):
        run_command(["nta-no-such-command-xyz"])


def test_slow_command_times_out():
    with pytest.raises(CommandError):
        run_command([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)


def test_timeout_keeps_partial_output():
    # traceroute ที่ช้าเกินเวลา ยังต้องได้ hop แรกๆ ที่พิมพ์ออกมาแล้ว
    script = "import time; print('hop 1', flush=True); time.sleep(5)"
    with pytest.raises(CommandError) as info:
        run_command([sys.executable, "-c", script], timeout=1)
    assert "hop 1" in info.value.partial_output
    assert info.value.timed_out is True
