"""nta check — ชุดตรวจพื้นฐานแบบ bottom-up (Section 2.3) เรียก tools ตามลำดับคงที่ ไม่ใช้ AI

[1] IP → [2] Wi-Fi → [3] gateway → [4] ping router → [5] ping เน็ตนอกบ้าน → [6] captive portal
→ [7] DNS → [8] TCP 443 → [9] HTTPS

ข้ามขั้นที่ไม่มีประโยชน์: ไม่มี IP = ข้ามที่เหลือทั้งหมด (จะรอ timeout เปล่าๆ),
ไม่มี gateway = ข้าม ping router, target เป็น IP = ข้าม DNS
"""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass

from nta.models import ToolResult
from nta.tools import TOOL_REGISTRY

DEFAULT_TARGET = "google.com"
INTERNET_IP = "1.1.1.1"
PING_COUNT = 4


@dataclass
class CheckStep:
    label: str
    tool: str
    result: ToolResult | None = None
    skipped: str | None = None  # เหตุผลที่ข้าม (ถ้าข้าม)

    @property
    def status(self) -> str:
        return self.result.status if self.result else "skipped"


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    return True


def run_check(
    target: str = DEFAULT_TARGET, on_step: Callable[[CheckStep], None] | None = None
) -> list[CheckStep]:
    """รันชุดตรวจทีละขั้น — target ต้องผ่าน validate_target มาแล้ว"""
    tools = TOOL_REGISTRY  # อ่านตอนเรียก (เทสแทน tool ด้วยตัวปลอมได้)
    steps: list[CheckStep] = []
    stop_reason: str | None = None
    gateway_ip: str | None = None

    def step(label: str, tool: str, call: Callable[[], ToolResult], skip: str | None = None):
        s = CheckStep(label, tool)
        reason = stop_reason or skip
        if reason:
            s.skipped = reason
        else:
            s.result = call()
        steps.append(s)
        if on_step:
            on_step(s)
        return s

    s = step("1. IP ของเครื่อง", "get_interfaces", lambda: tools["get_interfaces"]())
    if s.status == "fail":
        stop_reason = "เครื่องยังไม่มี IP ที่ใช้ได้ — แก้ขั้นที่ 1 ก่อน"

    step("2. สัญญาณ Wi-Fi", "wifi_info", lambda: tools["wifi_info"]())
    s = step("3. Gateway (router)", "get_default_gateway", lambda: tools["get_default_gateway"]())
    if s.result:
        gateway_ip = s.result.data.get("gateway")

    step(
        "4. Ping router",
        "ping_host",
        lambda: tools["ping_host"](gateway_ip, count=PING_COUNT),
        skip=None if gateway_ip else "ไม่รู้ IP ของ gateway (ขั้นที่ 3)",
    )
    step(
        f"5. Ping เน็ตนอกบ้าน ({INTERNET_IP})",
        "ping_host",
        lambda: tools["ping_host"](INTERNET_IP, count=PING_COUNT),
    )
    step("6. Captive portal", "captive_portal_check", lambda: tools["captive_portal_check"]())
    step(
        f"7. DNS แปลงชื่อ {target}",
        "dns_lookup",
        lambda: tools["dns_lookup"](target),
        skip="target เป็น IP อยู่แล้ว ไม่ต้องแปลงชื่อ" if _is_ip(target) else None,
    )
    step(f"8. TCP {target}:443", "tcp_port_check", lambda: tools["tcp_port_check"](target, port=443))
    step(f"9. HTTPS {target}", "http_check", lambda: tools["http_check"](target))
    return steps


def tally(steps: list[CheckStep]) -> dict[str, int]:
    counts = dict.fromkeys(("pass", "warn", "fail", "error", "skipped"), 0)
    for s in steps:
        counts[s.status] += 1
    return counts
