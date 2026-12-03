"""get_interfaces — ขั้น [1] ของ bottom-up: เครื่องเรามี adapter ที่ up และได้ IP ปกติไหม

แนวคิด:
- สนใจเฉพาะ adapter ที่ up — Windows ใส่ 169.254.x.x ค้างไว้ใน adapter ที่ไม่ได้เสียบสายด้วย
- แยก adapter จริง (Wi-Fi/LAN) ออกจาก loopback และ adapter เสมือน (VPN, Docker, WSL ...)
- 169.254.x.x (APIPA) บน adapter จริงที่ up = ขอ IP จาก router ผ่าน DHCP ไม่สำเร็จ
"""

import ipaddress
import socket
import time

import psutil

from nta.models import ToolResult

TOOL = "get_interfaces"

# คำในชื่อที่บอกว่าเป็น adapter เสมือน
_VIRTUAL_WORDS = (
    "vpn", "radmin", "virtual", "vethernet", "vmware", "hyper-v", "docker", "wsl",
    "tailscale", "zerotier", "hamachi", "wireguard", "bluetooth", "npcap",
    "local area connection*",  # Windows: Wi-Fi Direct / hotspot
)  # fmt: skip
# ชื่อที่ขึ้นต้นแบบนี้ (Linux/macOS) เป็น adapter เสมือน
_VIRTUAL_PREFIXES = (
    "tun", "tap", "utun", "wg", "veth", "br-", "virbr", "vmnet", "docker", "zt",
    "awdl", "llw", "bridge", "anpi", "gif", "stf",
)  # fmt: skip


def classify(name: str, ipv4: list[str]) -> str:
    """เดาชนิดของ adapter จากชื่อ: "loopback" | "virtual" | "physical" """
    low = name.lower()
    if low in ("lo", "lo0") or "loopback" in low or any(ip.startswith("127.") for ip in ipv4):
        return "loopback"
    if any(w in low for w in _VIRTUAL_WORDS) or low.startswith(_VIRTUAL_PREFIXES):
        return "virtual"
    return "physical"


def _is_apipa(ip: str) -> bool:
    return ipaddress.IPv4Address(ip) in ipaddress.IPv4Network("169.254.0.0/16")


def summarize_interfaces(addrs: dict, stats: dict, duration_ms: int = 0) -> ToolResult:
    """addrs/stats หน้าตาเหมือน psutil.net_if_addrs() / psutil.net_if_stats()"""
    interfaces, primary, apipa, virtual_with_ip = [], [], [], []
    down_count = 0

    for name, addr_list in addrs.items():
        st = stats.get(name)
        if st is None or not st.isup:
            down_count += 1
            continue

        ipv4, ipv6_global = [], []
        for a in addr_list:
            if a.family == socket.AF_INET:
                prefix = ipaddress.IPv4Network(f"{a.address}/{a.netmask}", strict=False).prefixlen
                ipv4.append({"address": a.address, "prefix": prefix})
            elif a.family == socket.AF_INET6:
                ip = a.address.split("%")[0]
                if ipaddress.IPv6Address(ip).is_global:
                    ipv6_global.append(ip)

        kind = classify(name, [x["address"] for x in ipv4])
        if kind == "loopback":
            continue
        usable = [x for x in ipv4 if not _is_apipa(x["address"])]
        if kind == "physical" and usable:
            primary.append(name)
        elif kind == "physical" and ipv4:
            apipa.append(name)
        elif kind == "virtual" and usable:
            virtual_with_ip.append(name)

        item = {"name": name, "kind": kind, "ipv4": ipv4, "ipv6_global": ipv6_global}
        if st.speed:
            item["speed_mbps"] = st.speed
        interfaces.append(item)

    def show(n: str) -> str:
        ips = next(i["ipv4"] for i in interfaces if i["name"] == n)
        return f"{n} " + ", ".join(f"{x['address']}/{x['prefix']}" for x in ips)

    if primary and apipa:
        status = "warn"
        summary = (
            f"ใช้งานได้ผ่าน {', '.join(show(n) for n in primary)} "
            f"แต่ {', '.join(apipa)} ได้ IP 169.254.x.x (DHCP ไม่ตอบที่ adapter นั้น)"
        )
    elif primary:
        status = "pass"
        summary = "ต่อเครือข่ายอยู่: " + "; ".join(show(n) for n in primary)
    elif apipa:
        status = "fail"
        summary = (
            f"{', '.join(apipa)} ได้ IP 169.254.x.x (APIPA) = ขอ IP จาก router ผ่าน DHCP ไม่สำเร็จ"
        )
    elif virtual_with_ip:
        status = "warn"
        summary = (
            f"ไม่มี adapter จริงที่ได้ IP — มีแค่ adapter เสมือน: {', '.join(virtual_with_ip)} "
            "(Wi-Fi/สาย LAN น่าจะหลุด)"
        )
    else:
        status = "fail"
        summary = "ไม่มี adapter ที่ต่อเครือข่ายอยู่เลย (Wi-Fi/สาย LAN หลุด?)"

    return ToolResult(
        tool=TOOL,
        status=status,
        summary=summary,
        data={
            "interfaces": interfaces,
            "primary": primary,
            "apipa": apipa,
            "down_count": down_count,
        },
        duration_ms=duration_ms,
    )


def get_interfaces() -> ToolResult:
    """อ่าน adapter จริงของเครื่องด้วย psutil (read-only)"""
    t0 = time.perf_counter()
    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
    except (psutil.Error, OSError) as e:  # สิทธิ์ไม่พอ / ระบบไม่รองรับ
        return ToolResult(
            tool=TOOL,
            status="error",
            summary=f"อ่านข้อมูล interface ไม่ได้: {e}",
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )
    return summarize_interfaces(addrs, stats, int((time.perf_counter() - t0) * 1000))
