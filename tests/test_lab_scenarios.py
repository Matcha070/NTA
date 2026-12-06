"""เทส lab/scenarios.py — ส่วนที่ไม่ต้องมี Docker (แปลง scenario เป็นคำสั่ง)"""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "lab_scenarios", Path(__file__).parent.parent / "lab" / "scenarios.py"
)
sc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sc)

IP_OUTPUT = (
    "1: lo    inet 127.0.0.1/8 scope host lo\n"
    "2: eth0    inet 198.51.100.1/24 brd 198.51.100.255 scope global eth0\n"
    "3: eth1    inet 192.168.50.1/24 brd 192.168.50.255 scope global eth1\n"
)


def fake_dev(box: str, ip: str) -> str:
    return f"dev-of-{ip}"


def test_dev_for_ip_finds_interface_by_address_not_by_name():
    assert sc.parse_dev(IP_OUTPUT, "192.168.50.1") == "eth1"  # lan อยู่ eth1 ไม่ใช่ eth0
    assert sc.parse_dev(IP_OUTPUT, "198.51.100.1") == "eth0"
    with pytest.raises(LookupError):
        sc.parse_dev(IP_OUTPUT, "192.168.50.10")


def test_dev_for_ip_does_not_match_prefix_of_longer_address():
    out = "2: eth0    inet 192.168.50.10/24 brd x scope global eth0\n"
    with pytest.raises(LookupError):
        sc.parse_dev(out, "192.168.50.1")


@pytest.mark.parametrize("name", sorted(sc.SCENARIOS))
def test_every_scenario_has_answer_and_lab_only_commands(name):
    s = sc.SCENARIOS[name]
    assert s.cause and s.check in ("check", "perf", "bufferbloat_test", "bandwidth_test")
    cmds = sc.commands(s.steps, fake_dev)
    assert cmds
    for argv, _stdin in cmds:
        assert all(isinstance(a, str) for a in argv)
        assert argv[0] == "docker"
        # แตะเฉพาะ container ของ lab
        assert any(a.startswith(sc.PREFIX) for a in argv), argv


@pytest.mark.parametrize("name", sorted(sc.SCENARIOS))
def test_reset_covers_every_box_a_scenario_touches(name):
    touched = {step[1] for step in sc.SCENARIOS[name].steps}
    reset = {step[1] for step in sc.RESET}
    assert touched <= reset


def test_netem_step_uses_interface_found_by_ip():
    [(argv, _)] = sc.commands([sc.netem("router", "198.51.100.1", "delay 150ms")], fake_dev)
    assert argv == [
        "docker", "exec", "nta-lab-router-1",
        "tc", "qdisc", "replace", "dev", "dev-of-198.51.100.1", "root", "netem", "delay", "150ms",
    ]


def test_shape_step_can_use_other_qdiscs_like_tbf():
    [(argv, _)] = sc.commands([sc.shape("router", "192.168.50.1", "tbf rate 2mbit")], fake_dev)
    assert argv[3:] == ["tc", "qdisc", "replace", "dev", "dev-of-192.168.50.1", "root",
                        "tbf", "rate", "2mbit"]


def test_bandwidth_scenarios_shape_the_download_direction_toward_client():
    """download = router → client → ต้องจำกัดที่ขาออกฝั่ง lan ของ router"""
    for name in ("bufferbloat", "low_bandwidth"):
        [step] = sc.SCENARIOS[name].steps
        assert step[1:3] == ("router", sc.LAN_GW)


def test_write_step_sends_content_on_stdin_without_shell():
    [(argv, stdin)] = sc.commands([sc.write("dns", "/etc/lab/hosts", "x y\n")], fake_dev)
    assert argv == ["docker", "exec", "-i", "nta-lab-dns-1", "tee", "/etc/lab/hosts"]
    assert stdin == "x y\n"
    assert "sh" not in argv


def test_reset_clears_every_kind_of_fault():
    flat = [" ".join(argv) for argv, _ in sc.commands(sc.RESET, fake_dev)]
    text = "\n".join(flat)
    assert "docker start nta-lab-dns-1" in text  # dns_down
    assert "tc qdisc del" in text  # netem ทุกแบบ
    assert "iptables -F LABFAULT" in text  # port_blocked / udp_blocked
    assert "rm -f /tmp/fault_500" in text  # web_500
    assert "ip route replace default via 192.168.50.1" in text  # no_gateway
    assert "kill --signal HUP nta-lab-dns-1" in text  # wrong_dns (ให้ dnsmasq อ่านไฟล์ใหม่)


def test_nta_command_per_scenario():
    assert sc.SCENARIOS["dns_down"].command() == ["nta", "check", "web.lab.test", "--summary"]
    assert sc.SCENARIOS["isp_slow"].command() == ["nta", "perf", "--summary"]  # A/B พอ
    assert sc.SCENARIOS["far_server"].command() == ["nta", "perf", "web.lab.test", "--summary"]
    # tool ⚠️: ใน lab data วิ่งแค่ระหว่าง container → ยืนยันล่วงหน้าได้
    assert sc.SCENARIOS["bufferbloat"].command() == ["nta", "tool", "bufferbloat_test", "--yes"]
    assert sc.SCENARIOS["low_bandwidth"].command() == ["nta", "tool", "bandwidth_test", "--yes"]


def test_main_rejects_unknown_scenario(capsys):
    assert sc.main(["apply", "nope"]) == 2
    assert "ไม่รู้จัก" in capsys.readouterr().out


def test_main_list_shows_every_scenario_with_its_answer(capsys):
    assert sc.main(["list"]) == 0
    out = capsys.readouterr().out
    for name, s in sc.SCENARIOS.items():
        assert name in out and s.cause in out


# ---------- compare_two: สลับเครือข่าย หอ ↔ hotspot ----------
def test_switch_changes_only_the_client_default_gateway():
    for network, gw in (("home", sc.LAN_GW), ("hotspot", sc.HOTSPOT_GW)):
        assert sc.commands([sc.switch_step(network)], fake_dev) == [(
            ["docker", "exec", "nta-lab-client-1", "ip", "route", "replace", "default", "via", gw],
            None,
        )]


def test_reset_brings_the_client_back_home():
    assert sc.switch_step("home") in sc.RESET


def test_main_switch_rejects_unknown_network(capsys):
    assert sc.main(["switch", "cafe"]) == 2
    assert "hotspot" in capsys.readouterr().out
