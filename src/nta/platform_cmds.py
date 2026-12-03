"""คำสั่งของระบบแยกตาม OS + ทางเดียวที่ NTA ใช้รันคำสั่ง (run_command)

กฎความปลอดภัย: ไม่ใช้ shell เด็ดขาด (argv เป็น list เท่านั้น), timeout ≤ 30 วิ
"""

import subprocess
import sys
from dataclasses import dataclass

from nta.validation import validate_timeout


def current_os() -> str:
    """ "windows" | "macos" | "linux" """
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


# คำสั่งอ่าน default route ของแต่ละ OS (read-only ทั้งหมด)
GATEWAY_CMD: dict[str, list[str]] = {
    "windows": ["route", "print", "0.0.0.0"],
    "linux": ["ip", "route", "show", "default"],
    "macos": ["route", "-n", "get", "default"],
}


# คำสั่งอ่านสถานะ Wi-Fi ที่ต่ออยู่ (read-only — ไม่สแกนใหม่ ไม่สลับเครือข่าย)
WIFI_CMD: dict[str, list[str]] = {
    "windows": ["netsh", "wlan", "show", "interfaces"],
    "linux": ["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,CHAN,FREQ,RATE", "dev", "wifi"],
    "macos": ["system_profiler", "SPAirPortDataType"],
}


def ping_cmd(os_name: str, ip: str, count: int) -> list[str]:
    """คำสั่ง ping ของแต่ละ OS — รอคำตอบแต่ละครั้งไม่เกิน 2 วินาที

    ip ต้องผ่าน validation มาแล้ว (ไม่ขึ้นต้นด้วย - จึงไม่ถูกตีความเป็น option)
    """
    if os_name == "windows":
        return ["ping", "-n", str(count), "-w", "2000", ip]
    if os_name == "macos":
        if ":" in ip:  # IPv6 บน macOS ใช้ ping6
            return ["ping6", "-n", "-c", str(count), ip]
        return ["ping", "-n", "-c", str(count), "-W", "2000", ip]
    return ["ping", "-n", "-c", str(count), "-W", "2", ip]  # linux: -n = ไม่แปลง IP เป็นชื่อ


# งบเวลา traceroute บน Windows: hops × 3 probe × wait ต้องไม่เกิน ~27 วิ (เผื่อจาก cap 30 วิ)
_TRACERT_BUDGET_MS = 27_000


def traceroute_cmd(os_name: str, ip: str, hops: int) -> list[str]:
    """คำสั่ง traceroute ของแต่ละ OS — ไม่แปลง IP เป็นชื่อ (-n/-d) เพื่อให้เร็ว"""
    if os_name == "windows":
        wait_ms = max(300, min(1000, _TRACERT_BUDGET_MS // (hops * 3)))
        return ["tracert", "-d", "-h", str(hops), "-w", str(wait_ms), ip]
    program = "traceroute6" if os_name == "macos" and ":" in ip else "traceroute"
    # -w 1 = รอแต่ละ probe 1 วิ, -q 2 = ส่ง 2 probe ต่อ hop (ค่าปกติ 3) → เร็วขึ้น
    return [program, "-n", "-m", str(hops), "-w", "1", "-q", "2", ip]


def tracepath_cmd(ip: str, hops: int) -> list[str]:
    """ตัวสำรองบน Linux ที่มักติดตั้งมาแม้ไม่มี traceroute (ไม่ต้องใช้สิทธิ์ root)"""
    return ["tracepath", "-n", "-m", str(hops), ip]


class CommandError(Exception):
    """รันคำสั่งไม่ได้เลย (ไม่มีคำสั่งนี้ในเครื่อง / เกินเวลา)

    partial_output = output ที่ได้มาแล้วก่อนเกินเวลา (เช่น hop แรกๆ ของ traceroute)
    """

    def __init__(self, message: str, partial_output: str = "", timed_out: bool = False):
        super().__init__(message)
        self.partial_output = partial_output
        self.timed_out = timed_out


@dataclass
class CommandOutput:
    returncode: int
    stdout: str
    stderr: str


def _decode(data: bytes) -> str:
    # คำสั่ง console ของ Windows พิมพ์ด้วย OEM codepage (เช่น cp437, cp874 ภาษาไทย)
    encoding = "oem" if current_os() == "windows" else "utf-8"
    return data.decode(encoding, errors="replace")


def run_command(argv: list[str], timeout: int = 10) -> CommandOutput:
    """รันคำสั่งแบบไม่ผ่าน shell แล้วคืน output — raise CommandError ถ้ารันไม่ได้"""
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        raise TypeError("argv ต้องเป็น list ของ str เท่านั้น (ห้ามส่งเป็นข้อความคำสั่งเดียว)")
    validate_timeout(timeout)
    try:
        # check=False: exit code ≠ 0 ไม่ใช่ error เสมอ (เช่น ping ไม่ถึง) ให้ tool อ่านเอง
        proc = subprocess.run(argv, capture_output=True, timeout=timeout, shell=False, check=False)
    except FileNotFoundError:
        raise CommandError(f"ไม่พบคำสั่ง {argv[0]!r} ในเครื่องนี้") from None
    except subprocess.TimeoutExpired as e:
        raise CommandError(
            f"คำสั่ง {argv[0]!r} ทำงานเกิน {timeout} วินาที",
            partial_output=_decode(e.stdout or b""),
            timed_out=True,
        ) from None
    return CommandOutput(proc.returncode, _decode(proc.stdout), _decode(proc.stderr))
