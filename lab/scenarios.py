"""lab/scenarios.py — ทำให้ lab พังแบบ "รู้เฉลย" แล้ว reset กลับ (Phase 6)

รันบนเครื่องเรา (ไม่ใช่ใน container) ตอน lab เปิดอยู่:
  .\\.venv\\Scripts\\python.exe lab/scenarios.py list            ดูรายการ + เฉลย
  .\\.venv\\Scripts\\python.exe lab/scenarios.py apply dns_down  ทำให้พัง (reset ก่อนเสมอ = พังทีละอย่าง)
  .\\.venv\\Scripts\\python.exe lab/scenarios.py reset           คืนสภาพปกติ (กลับมาใช้เน็ตหอด้วย)
  .\\.venv\\Scripts\\python.exe lab/scenarios.py switch hotspot  สลับ client ไป hotspot (compare_two)

- ทุกคำสั่งเป็น list ส่งให้ docker ตรงๆ (ไม่มี shell) · แตะแค่ container ชื่อ nta-lab-*
- เครื่องมือที่ใช้: tc netem (หน่วง/กระตุก/หลุด) · iptables chain LABFAULT (ทิ้ง packet)
  · ไฟล์ hosts ของ dnsmasq (ตอบ IP ผิด) · ไฟล์ /tmp/fault_500 (nginx ตอบ 500)
"""

import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass

PREFIX = "nta-lab-"
CLIENT_IP, LAN_GW, DNS_IP = "192.168.50.10", "192.168.50.1", "192.168.50.53"
HOTSPOT_GW = "192.168.50.2"  # เครือข่ายที่ 2 (แย่ถาวร) — ดู service hotspot ใน docker-compose.yml
NETWORKS = {"home": LAN_GW, "hotspot": HOTSPOT_GW}  # switch = เปลี่ยน default gateway ของ client
WAN_GW, WEB_IP, GAME_IP = "198.51.100.1", "198.51.100.80", "198.51.100.70"
HOSTS = "/etc/lab/hosts"  # dnsmasq อ่านไฟล์นี้ก่อนถามต่อ (--addn-hosts)
TIMEOUT_S = 30

Step = tuple  # (ชนิด, box, ...) — ดูฟังก์ชันสร้างข้างล่าง
DevFor = Callable[[str, str], str]  # (box, ip) → ชื่อ interface


def container(box: str) -> str:
    return f"{PREFIX}{box}-1"


def ex(box: str, *argv: str) -> Step:
    """รันคำสั่งใน container"""
    return ("exec", box, argv)


def docker(box: str, *argv: str) -> Step:
    """คำสั่งระดับ container: stop / start / kill --signal HUP"""
    return ("docker", box, argv)


def shape(box: str, ip: str, qdisc: str) -> Step:
    """ใส่ qdisc (netem / tbf) ที่ขาออกของ interface ที่ถือเลข ip (หาชื่อตอนรัน เพราะ eth0/eth1 สลับได้)"""
    return ("shape", box, ip, qdisc)


def netem(box: str, ip: str, spec: str) -> Step:
    return shape(box, ip, f"netem {spec}")


def unshape(box: str, ip: str) -> Step:
    return ("unshape", box, ip)


def write(box: str, path: str, content: str) -> Step:
    """เขียนไฟล์ใน container ผ่าน stdin ของ tee (ไม่ต้องใช้ sh -c "echo > ...")"""
    return ("write", box, path, content)


@dataclass(frozen=True)
class Scenario:
    cause: str  # เฉลย: ต้นเหตุที่ NTA ควรบอก
    check: str  # คำสั่ง NTA ที่ใช้ดู: "check" / "perf" / ชื่อ tool ⚠️ (bufferbloat_test, bandwidth_test)
    steps: tuple[Step, ...]
    target: str | None = None  # perf: ปลายทางช่วง C (ไม่ใส่ = วัดแค่ A/B) · check: ไม่ใส่ = web.lab.test

    def command(self) -> list[str]:
        """คำสั่ง NTA ที่ใช้ดู scenario นี้ (รันใน client)"""
        if self.check not in ("check", "perf"):
            # tool ⚠️ ปกติต้องถามก่อน · ใน lab data วิ่งแค่ระหว่าง container ไม่ออกเน็ตจริง
            return ["nta", "tool", self.check, "--yes"]
        target = self.target or ("web.lab.test" if self.check == "check" else None)
        return ["nta", self.check, *([target] if target else []), "--summary"]


SCENARIOS: dict[str, Scenario] = {
    "dns_down": Scenario("DNS ของบ้านล่ม (1.1.1.1 ยังปกติ)", "check", (docker("dns", "stop"),)),
    "wrong_dns": Scenario(
        "DNS ของบ้านชี้ web.lab.test ไป IP ผิด",
        "check",
        (write("dns", HOSTS, "198.51.100.99 web.lab.test\n"), docker("dns", "kill", "--signal", "HUP")),
    ),
    "port_blocked": Scenario(
        "firewall ทิ้ง port 80/443 ของเว็บ (TCP timeout แต่ ping ได้)",
        "check",
        (
            ex("web", "iptables", "-A", "LABFAULT", "-p", "tcp", "--dport", "80", "-j", "DROP"),
            ex("web", "iptables", "-A", "LABFAULT", "-p", "tcp", "--dport", "443", "-j", "DROP"),
        ),
    ),
    "web_500": Scenario("เว็บพังฝั่ง server (HTTP 500)", "check", (ex("web", "touch", "/tmp/fault_500"),)),
    "no_gateway": Scenario(
        "เครื่องไม่มี default gateway (ปัญหาในเครื่อง/วงแลน)", "check",
        (ex("client", "ip", "route", "del", "default"),),
    ),
    "udp_blocked": Scenario(
        "UDP ถูกบล็อก (ยกเว้น DNS) — เว็บปกติแต่เกม/voice มีปัญหา",
        "perf",
        (
            ex("router", "iptables", "-A", "LABFAULT", "-p", "udp", "--dport", "53", "-j", "RETURN"),
            ex("router", "iptables", "-A", "LABFAULT", "-p", "udp", "--sport", "53", "-j", "RETURN"),
            ex("router", "iptables", "-A", "LABFAULT", "-p", "udp", "-j", "DROP"),
        ),
    ),
    "lan_jitter": Scenario(
        "Wi-Fi/LAN ไม่นิ่ง (ช่วง A)", "perf", (netem("client", CLIENT_IP, "delay 20ms 15ms loss 2%"),)
    ),
    "isp_slow": Scenario("ISP ช้า (ช่วง B)", "perf", (netem("router", WAN_GW, "delay 150ms"),)),
    "far_server": Scenario(
        "server ปลายทางไกล (ช่วง C)", "perf", (netem("web", WEB_IP, "delay 200ms"),),
        target="web.lab.test",  # ใช้เว็บแทน gameserver เพราะช่วง C วัดด้วย ping (gameserver ไม่ตอบ ping)
    ),
    "slow_dns": Scenario("DNS ของบ้านช้า", "perf", (netem("dns", DNS_IP, "delay 800ms"),)),
    # ฝั่ง download (router → client) · ต่างกันที่ "ความยาวคิว"
    "bufferbloat": Scenario(  # ท่อแคบ + คิวยาว 1000 packet (~2.4 วิที่ 5 Mbps) → ปิงพุ่งตอนโหลด
        "bufferbloat — ปิงพุ่งตอนมีคนโหลด (คิวที่ router ยาวเกิน)", "bufferbloat_test",
        (netem("router", LAN_GW, "rate 5mbit limit 1000"),),
    ),
    "low_bandwidth": Scenario(  # ท่อแคบ + คิวสั้น (รอได้ไม่เกิน 20 ms) → ช้าแต่ปิงไม่พุ่ง
        "ความเร็วต่ำ (2 Mbps) แต่ปิงตอนโหลดยังปกติ", "bandwidth_test",
        (shape("router", LAN_GW, "tbf rate 2mbit burst 32kbit latency 20ms"),),
    ),
}

# คืนทุกอย่าง ไม่ว่าจะพังด้วย scenario ไหน (ผิดพลาดบางข้อได้ เช่นไม่มี netem ให้ลบ)
RESET: tuple[Step, ...] = (
    docker("dns", "start"),  # ก่อนข้ออื่นของ dns
    *(unshape(box, ip) for box, ip in (
        ("client", CLIENT_IP), ("router", LAN_GW), ("router", WAN_GW),
        ("dns", DNS_IP), ("web", WEB_IP), ("gameserver", GAME_IP),
    )),
    ex("router", "iptables", "-F", "LABFAULT"),
    ex("web", "iptables", "-F", "LABFAULT"),
    ex("web", "rm", "-f", "/tmp/fault_500"),
    write("dns", HOSTS, ""),
    docker("dns", "kill", "--signal", "HUP"),
    ex("client", "ip", "route", "replace", "default", "via", LAN_GW),
)


def parse_dev(ip_output: str, ip: str) -> str:
    """หาชื่อ interface จาก `ip -o -4 addr show` ที่ถือเลข ip พอดี (ไม่ใช่แค่ขึ้นต้นเหมือน)"""
    for line in ip_output.splitlines():
        parts = line.split()
        if "inet" in parts:
            i = parts.index("inet")
            if i + 1 < len(parts) and parts[i + 1].split("/")[0] == ip:
                return parts[1].split("@")[0]
    raise LookupError(f"ไม่มี interface ที่ถือ {ip}")


def commands_for(step: Step, dev_for: DevFor) -> list[tuple[list[str], str | None]]:
    """1 step → คำสั่ง docker (argv, stdin)"""
    kind, box = step[0], step[1]
    name = container(box)
    if kind == "exec":
        return [(["docker", "exec", name, *step[2]], None)]
    if kind == "docker":
        return [(["docker", *step[2], name], None)]
    if kind == "shape":
        dev = dev_for(box, step[2])
        return [(["docker", "exec", name, "tc", "qdisc", "replace", "dev", dev, "root",
                  *step[3].split()], None)]
    if kind == "unshape":
        dev = dev_for(box, step[2])
        return [(["docker", "exec", name, "tc", "qdisc", "del", "dev", dev, "root"], None)]
    if kind == "write":
        return [(["docker", "exec", "-i", name, "tee", step[2]], step[3])]
    raise ValueError(f"ไม่รู้จัก step: {kind}")


def commands(steps, dev_for: DevFor) -> list[tuple[list[str], str | None]]:
    return [c for step in steps for c in commands_for(step, dev_for)]


def _run(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(  # ไม่ check= เอง: reset ยอมให้บางข้อพัง · apply ตรวจ returncode เอง
        argv, check=False, input=stdin, capture_output=True, text=True, encoding="utf-8",
        timeout=TIMEOUT_S,
    )


def live_dev(box: str, ip: str) -> str:
    out = _run(["docker", "exec", container(box), "ip", "-o", "-4", "addr", "show"])
    return parse_dev(out.stdout, ip)


def run_steps(steps, strict: bool) -> None:
    """strict = ต้องสำเร็จทุกข้อ (apply) · ไม่ strict = ข้ามข้อที่ทำไม่ได้ (reset)"""
    for step in steps:
        try:
            cmds = commands_for(step, live_dev)
        except LookupError:
            if strict:
                raise
            continue
        for argv, stdin in cmds:
            done = _run(argv, stdin)
            if strict and done.returncode != 0:
                raise RuntimeError(f"{' '.join(argv)} → {done.stderr.strip()}")


def reset() -> None:
    run_steps(RESET, strict=False)


def apply(name: str) -> Scenario:
    scenario = SCENARIOS[name]
    reset()
    run_steps(scenario.steps, strict=True)
    return scenario


def switch_step(network: str) -> Step:
    """สลับ client ไปเครือข่าย home (หอ) หรือ hotspot — แบบกดเปลี่ยน Wi-Fi"""
    return ex("client", "ip", "route", "replace", "default", "via", NETWORKS[network])


def switch(network: str) -> None:
    run_steps((switch_step(network),), strict=True)


def main(argv: list[str]) -> int:
    if argv[:1] == ["list"]:
        for name, s in SCENARIOS.items():
            print(f"{name:13} nta {s.check:5} → เฉลย: {s.cause}")
        return 0
    if argv[:1] == ["reset"]:
        reset()
        print("✅ lab กลับเป็นปกติ")
        return 0
    if len(argv) == 2 and argv[0] == "switch":
        if argv[1] not in NETWORKS:
            print(f"ไม่รู้จักเครือข่าย: {argv[1]} (มี: {', '.join(NETWORKS)})")
            return 2
        switch(argv[1])
        print(f"🔀 client ใช้ {argv[1]} (gateway {NETWORKS[argv[1]]}) แล้ว")
        return 0
    if len(argv) == 2 and argv[0] == "apply":
        if argv[1] not in SCENARIOS:
            print(f"ไม่รู้จัก scenario: {argv[1]} (ดูรายการ: python lab/scenarios.py list)")
            return 2
        s = apply(argv[1])
        print(f"💥 {argv[1]} แล้ว · ลอง: docker exec {container('client')} {' '.join(s.command())}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
