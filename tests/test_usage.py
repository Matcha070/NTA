"""เทส network_usage — อ่านตัวนับ byte 2 ครั้งห่างกัน 5 วิ แล้วแปลงเป็น Mbps

คิดเลขมือ: 625,000 byte ใน 5 วิ = 125,000 byte/วิ × 8 = 1,000,000 bit/วิ = 1 Mbps
"""

from nta.tools.performance import usage
from nta.tools.performance.usage import network_usage, summarize_usage


def nic(recv=0, sent=0, errin=0, errout=0, dropin=0, dropout=0):
    return {
        "bytes_recv": recv, "bytes_sent": sent,
        "errin": errin, "errout": errout, "dropin": dropin, "dropout": dropout,
    }


def find(r, name):
    return next(i for i in r.data["interfaces"] if i["name"] == name)


# ---------- summarize ----------
def test_mbps_math():
    r = summarize_usage({"Wi-Fi": nic()}, {"Wi-Fi": nic(recv=625_000, sent=125_000)}, seconds=5)
    wifi = find(r, "Wi-Fi")
    assert wifi["down_mbps"] == 1
    assert wifi["up_mbps"] == 0.2
    assert r.data["down_mbps"] == 1
    assert r.tool == "network_usage"


def test_idle_is_pass():
    r = summarize_usage({"Wi-Fi": nic(recv=1000)}, {"Wi-Fi": nic(recv=6000)}, seconds=5)
    assert r.status == "pass"
    assert "แทบไม่ได้ใช้" in r.summary
    assert "เฉพาะเครื่องนี้" in r.summary  # เตือนว่าไม่เห็นเครื่องอื่นในบ้าน


def test_busy_download_is_warn_and_names_adapter():
    # 10 MB ใน 5 วิ = 16 Mbps (= 2 MB/s)
    r = summarize_usage({"Wi-Fi": nic()}, {"Wi-Fi": nic(recv=10_000_000)}, seconds=5)
    assert r.status == "warn"
    assert r.data["down_mbps"] == 16
    assert r.data["busiest"] == "Wi-Fi"
    assert "2 MB/s" in r.summary
    assert "เพี้ยน" in r.summary


def test_loopback_is_ignored():
    before = {"Wi-Fi": nic(), "Loopback Pseudo-Interface 1": nic()}
    after = {"Wi-Fi": nic(recv=1000), "Loopback Pseudo-Interface 1": nic(recv=50_000_000)}
    r = summarize_usage(before, after, seconds=5)
    assert r.status == "pass"
    assert [i["name"] for i in r.data["interfaces"]] == ["Wi-Fi"]


def test_vpn_is_listed_but_not_added_to_total():
    # traffic VPN วิ่งผ่าน Wi-Fi จริงด้วย → บวกรวมจะนับซ้ำ
    before = {"Wi-Fi": nic(), "Radmin VPN": nic()}
    after = {"Wi-Fi": nic(recv=6_250_000), "Radmin VPN": nic(recv=6_000_000)}
    r = summarize_usage(before, after, seconds=5)
    assert r.data["down_mbps"] == 10  # เฉพาะ Wi-Fi
    assert find(r, "Radmin VPN")["kind"] == "virtual"
    assert find(r, "Radmin VPN")["down_mbps"] == 9.6


def test_new_errors_or_drops_are_warn():
    r = summarize_usage({"Wi-Fi": nic(errin=3)}, {"Wi-Fi": nic(errin=5, dropin=4)}, seconds=5)
    assert r.status == "warn"
    assert find(r, "Wi-Fi")["errors"] == 2
    assert find(r, "Wi-Fi")["drops"] == 4
    assert "packet เสีย" in r.summary


def test_counter_reset_never_goes_negative():
    # ตัวนับเริ่มใหม่ (เช่น adapter เพิ่งต่อใหม่) → after < before
    r = summarize_usage({"Wi-Fi": nic(recv=9_000_000)}, {"Wi-Fi": nic(recv=1000)}, seconds=5)
    assert r.data["down_mbps"] == 0
    assert r.data["interfaces"] == []  # ไม่มี traffic เพิ่ม = ไม่แสดง


def test_adapter_without_baseline_is_skipped():
    r = summarize_usage({"Wi-Fi": nic()}, {"Wi-Fi": nic(recv=1000), "Ethernet": nic(recv=999)}, seconds=5)
    assert [i["name"] for i in r.data["interfaces"]] == ["Wi-Fi"]


def test_quiet_adapters_are_hidden_from_list():
    before = {"Wi-Fi": nic(), "Ethernet": nic()}
    after = {"Wi-Fi": nic(recv=625_000), "Ethernet": nic()}
    r = summarize_usage(before, after, seconds=5)
    assert [i["name"] for i in r.data["interfaces"]] == ["Wi-Fi"]


# ---------- network_usage (I/O) ----------
def test_reads_counters_twice_and_waits(monkeypatch):
    reads = iter([{"Wi-Fi": nic()}, {"Wi-Fi": nic(recv=625_000)}])
    waited = []
    monkeypatch.setattr(usage, "_read_counters", lambda: next(reads))
    monkeypatch.setattr(usage, "_sleep", waited.append)
    r = network_usage()
    assert waited == [5]
    assert r.data["down_mbps"] == 1
    assert r.data["seconds"] == 5
