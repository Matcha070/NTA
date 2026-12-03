"""get_default_gateway — ขั้น [2] ของ bottom-up: "ประตูออกจากบ้าน" (router) คือ IP อะไร

แนวคิด:
- อ่าน default route (0.0.0.0/0) ทุกอันจาก routing table
- เครื่องใช้อันที่ metric ต่ำสุด → นั่นคือ gateway ตัวจริง
- ถ้าตัวที่ชนะเป็น adapter เสมือน (VPN) → เตือน เพราะ traffic ทั้งหมดวิ่งผ่าน VPN
"""

import ipaddress
import re
import socket
import time

import psutil

from nta.models import ToolResult
from nta.platform_cmds import GATEWAY_CMD, CommandError, current_os, run_command
from nta.tools.connectivity.interfaces import classify

TOOL = "get_default_gateway"

Route = dict  # {"gateway": str, "interface": str, "metric": int}

# Windows `route print`: แถว 5 คอลัมน์ที่ปลายทางและ netmask เป็น 0.0.0.0
# จับรูปแบบแถวแทนหัวตาราง → ใช้ได้แม้ Windows ภาษาไทย
_WIN_ROW = re.compile(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\S+)\s+(\S+)\s+(\d+)\s*$")
_LINUX_VIA = re.compile(r"\bvia\s+(\S+)")
_LINUX_DEV = re.compile(r"\bdev\s+(\S+)")
_LINUX_METRIC = re.compile(r"\bmetric\s+(\d+)")


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def parse_windows(text: str) -> list[Route]:
    routes = []
    for line in text.splitlines():
        m = _WIN_ROW.match(line)
        if m and _is_ip(m.group(1)):  # ข้าม "On-link" ฯลฯ
            routes.append(
                {"gateway": m.group(1), "interface": m.group(2), "metric": int(m.group(3))}
            )
    return routes


def parse_linux(text: str) -> list[Route]:
    routes = []
    for line in text.splitlines():
        if not line.startswith("default"):
            continue
        via, dev = _LINUX_VIA.search(line), _LINUX_DEV.search(line)
        if not via or not dev or not _is_ip(via.group(1)):
            continue  # เช่น "default dev wg0" ไม่มี gateway เป็น IP
        metric = _LINUX_METRIC.search(line)
        routes.append(
            {
                "gateway": via.group(1),
                "interface": dev.group(1),
                "metric": int(metric.group(1)) if metric else 0,
            }
        )
    return routes


def parse_macos(text: str) -> list[Route]:
    fields = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    gw, iface = fields.get("gateway"), fields.get("interface")
    if gw and iface and _is_ip(gw):
        return [{"gateway": gw, "interface": iface, "metric": 0}]
    return []


PARSERS = {"windows": parse_windows, "linux": parse_linux, "macos": parse_macos}


def summarize_gateway(
    routes: list[Route], duration_ms: int = 0, raw: str | None = None
) -> ToolResult:
    """routes ต้องแปลง interface เป็นชื่อ adapter แล้ว (ถ้าทำได้)"""
    if not routes:
        return ToolResult(
            tool=TOOL,
            status="fail",
            summary="ไม่มี default gateway = ออกนอกวง LAN ไม่ได้ (ยังไม่ได้ต่อเน็ต หรือ DHCP ไม่ได้ให้ gateway)",
            data={"gateway": None, "interface": None, "metric": None, "routes": []},
            raw=raw,
            duration_ms=duration_ms,
        )

    ordered = sorted(routes, key=lambda r: r["metric"])
    best = ordered[0]
    spare = len(ordered) - 1
    spare_text = f" (มีเส้นทางสำรองอีก {spare} อัน metric สูงกว่า ไม่ได้ใช้)" if spare else ""

    if classify(best["interface"], []) == "virtual":
        status = "warn"
        summary = (
            f"ออกเน็ตผ่าน adapter เสมือน {best['interface']} (VPN?) gateway {best['gateway']} "
            f"— traffic ทั้งหมดวิ่งผ่าน VPN{spare_text}"
        )
    else:
        status = "pass"
        summary = f"gateway (router) = {best['gateway']} ผ่าน {best['interface']}{spare_text}"

    return ToolResult(
        tool=TOOL,
        status=status,
        summary=summary,
        data={
            "gateway": best["gateway"],
            "interface": best["interface"],
            "metric": best["metric"],
            "routes": ordered,
        },
        raw=raw,
        duration_ms=duration_ms,
    )


def _ip_to_adapter_name() -> dict[str, str]:
    """Windows บอก interface เป็น IP → แปลงเป็นชื่อ adapter ด้วย psutil"""
    try:
        return {
            a.address: name
            for name, addrs in psutil.net_if_addrs().items()
            for a in addrs
            if a.family == socket.AF_INET
        }
    except (psutil.Error, OSError):
        return {}


def get_default_gateway() -> ToolResult:
    """อ่าน default route จาก routing table ของเครื่อง (read-only)"""
    t0 = time.perf_counter()
    os_name = current_os()
    try:
        out = run_command(GATEWAY_CMD[os_name], timeout=10)
    except CommandError as e:
        return ToolResult(
            tool=TOOL,
            status="error",
            summary=str(e),
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    # macOS ตอบ exit code ≠ 0 เมื่อไม่มี default route — ถือว่า "ไม่มี" ไม่ใช่ error
    if out.returncode != 0 and os_name != "macos":
        return ToolResult(
            tool=TOOL,
            status="error",
            summary=f"คำสั่งอ่าน routing table ล้มเหลว (exit {out.returncode})",
            raw=out.stdout + out.stderr,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    routes = PARSERS[os_name](out.stdout)
    if os_name == "windows":
        names = _ip_to_adapter_name()
        for r in routes:
            r["interface"] = names.get(r["interface"], r["interface"])

    return summarize_gateway(routes, int((time.perf_counter() - t0) * 1000), raw=out.stdout)
