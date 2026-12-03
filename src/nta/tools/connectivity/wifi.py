"""wifi_info — ต่อ Wi-Fi อยู่ไหม สัญญาณแรงแค่ไหน ย่านไหน channel อะไร link rate เท่าไหร่

แนวคิด:
- สัญญาณวัดเป็น dBm (ค่าติดลบ ยิ่งใกล้ 0 ยิ่งแรง): -50 ดีมาก, -67 พอ video call, < -70 เริ่มแย่
- Windows รุ่นเก่าบอกแค่ % → ประมาณ dBm = % / 2 - 100 (100% ≈ -50, 50% ≈ -75)
- 2.4 GHz ไปไกลแต่ช้า/แออัด · 5/6 GHz เร็วแต่ระยะสั้น
- parser Windows ไม่ผูกภาษา: จับจาก "รูปแบบค่า" (87% / -50 / 5 GHz / 802.11ax / หัวข้อที่มี Mbps)
"""

import re
import time

from nta.config import THRESHOLDS as T
from nta.models import ToolResult
from nta.platform_cmds import WIFI_CMD, CommandError, current_os, run_command

TOOL = "wifi_info"
WEAK_DBM = T.wifi_weak_dbm  # เกณฑ์อยู่ใน config.py
LOW_RATE_MBPS = T.wifi_low_rate_mbps  # เกณฑ์อยู่ใน config.py
QUALITY = ((-60, "ดีมาก"), (-67, "ดี"), (-70, "พอใช้"), (-80, "อ่อน"))

_KV = re.compile(r"^\s*([^:]+?)\s*:\s*(.*?)\s*$")
_PCT = re.compile(r"^(\d{1,3})%$")
_RSSI = re.compile(r"^-\d{2,3}$")
_BAND = re.compile(r"^(\d(?:\.\d)?)\s*GHz$", re.IGNORECASE)
_RADIO = re.compile(r"^(802\.11\w+)$")
_INT = re.compile(r"^\d{1,3}$")


def _band_from_ghz(ghz: str) -> str:
    return "2.4 GHz" if ghz.startswith("2") else f"{ghz} GHz"


def _band_from_mhz(mhz: int) -> str:
    if mhz < 3000:
        return "2.4 GHz"
    return "5 GHz" if mhz < 5925 else "6 GHz"


def _blocks(text: str) -> list[list[tuple[str, str]]]:
    """แบ่ง output ของ netsh เป็นก้อนต่อ interface (เริ่มก้อนใหม่เมื่อหัวข้อซ้ำ)"""
    blocks: list[list[tuple[str, str]]] = []
    seen: set[str] = set()
    for line in text.splitlines():
        m = _KV.match(line)
        if not m:
            continue
        key, value = m.groups()
        if not blocks or key in seen:
            blocks.append([])
            seen = set()
        blocks[-1].append((key, value))
        seen.add(key)
    return blocks


def parse_windows(text: str) -> dict:
    for block in _blocks(text):
        pct = next((int(m.group(1)) for _, v in block if (m := _PCT.match(v))), None)
        if pct is None:
            continue  # ไม่มีค่าสัญญาณ = interface นี้ไม่ได้ต่ออยู่
        rates = [int(v) for k, v in block if "mbps" in k.lower() and v.isdigit()]
        return {
            "connected": True,
            "ssid": next((v for k, v in block if k == "SSID"), None),
            "band": next((_band_from_ghz(m.group(1)) for _, v in block if (m := _BAND.match(v))),
                         None),
            "channel": next(
                (int(v) for k, v in block
                 if _INT.match(v) and int(v) > 0 and "mbps" not in k.lower()),
                None,
            ),
            "radio": next((v for _, v in block if _RADIO.match(v)), None),
            "signal_pct": pct,
            "rssi_dbm": next((int(v) for _, v in block if _RSSI.match(v)), None),
            "rx_mbps": rates[0] if rates else None,
            "tx_mbps": rates[1] if len(rates) > 1 else None,
        }
    return {"connected": False}


def parse_linux(text: str) -> dict:
    """nmcli -t: ACTIVE:SSID:SIGNAL:CHAN:FREQ:RATE (":" ในชื่อถูก escape เป็น "\\:")"""
    for line in text.splitlines():
        fields = [f.replace("\\:", ":") for f in re.split(r"(?<!\\):", line)]
        if len(fields) != 6 or fields[0] != "yes":
            continue
        _, ssid, signal, chan, freq, rate = fields
        mhz = re.match(r"\d+", freq)
        mbps = re.match(r"\d+", rate)
        return {
            "connected": True,
            "ssid": ssid or None,
            "band": _band_from_mhz(int(mhz.group())) if mhz else None,
            "channel": int(chan) if chan.isdigit() else None,
            "signal_pct": int(signal) if signal.isdigit() else None,
            "rx_mbps": int(mbps.group()) if mbps else None,
        }
    return {"connected": False}


def parse_macos(text: str) -> dict:
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if "Current Network Information:" in ln), None)
    if start is None:
        return {"connected": False}
    name_line = next((ln for ln in lines[start + 1:] if ln.strip()), "")
    indent = len(name_line) - len(name_line.lstrip())
    info: dict = {"connected": True, "ssid": name_line.strip().rstrip(":") or None}
    for line in lines[start + 2:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break  # จบส่วนของเครือข่ายที่ต่ออยู่ (เช่น "Other Local Wi-Fi Networks:")
        if m := re.search(r"PHY Mode:\s*(\S+)", line):
            info["radio"] = m.group(1)
        elif m := re.search(r"Channel:\s*(\d+)\s*\((\d+(?:\.\d+)?)GHz", line):
            info["channel"] = int(m.group(1))
            info["band"] = _band_from_ghz(m.group(2))
        elif m := re.search(r"(-\d+) dBm / (-\d+) dBm", line):
            info["rssi_dbm"], info["noise_dbm"] = int(m.group(1)), int(m.group(2))
        elif m := re.search(r"Transmit Rate:\s*(\d+)", line):
            info["tx_mbps"] = int(m.group(1))
    return info


PARSERS = {"windows": parse_windows, "linux": parse_linux, "macos": parse_macos}


def _quality(dbm: int) -> str:
    return next((label for floor, label in QUALITY if dbm >= floor), "อ่อนมาก")


def summarize_wifi(
    wifi: dict, duration_ms: int = 0, raw: str | None = None, unreadable: str | None = None
) -> ToolResult:
    def result(status: str, summary: str, data: dict) -> ToolResult:
        return ToolResult(
            tool=TOOL, status=status, summary=summary, data=data, raw=raw, duration_ms=duration_ms
        )

    if unreadable:
        return result(
            "warn",
            f"อ่านข้อมูล Wi-Fi ไม่ได้: {unreadable} (ถ้าใช้สาย LAN ข้อนี้ไม่ต้องสนใจ)",
            {"connected": None},
        )
    if not wifi.get("connected"):
        return result(
            "pass",
            "ไม่ได้ต่อ Wi-Fi อยู่ (ใช้สาย LAN หรือปิด Wi-Fi) — ข้ามการตรวจสัญญาณ",
            {"connected": False},
        )

    pct = wifi.get("signal_pct")
    dbm = wifi.get("rssi_dbm")
    estimated = dbm is None and pct is not None
    if estimated:
        dbm = round(pct / 2 - 100)
    quality = _quality(dbm) if dbm is not None else None

    parts = [f"Wi-Fi {wifi.get('ssid') or '(ไม่ทราบชื่อ)'}"]
    if wifi.get("band"):
        parts.append(f"{wifi['band']} ch {wifi.get('channel')}")
    if wifi.get("radio"):
        parts.append(wifi["radio"])
    if dbm is not None:
        signal = f"สัญญาณ {dbm} dBm" + (f" ({pct}%)" if pct is not None else "")
        parts.append(f"{signal} = {quality}")
    rates = [r for r in (wifi.get("rx_mbps"), wifi.get("tx_mbps")) if r is not None]
    if rates:
        parts.append("link " + "/".join(map(str, rates)) + " Mbps")
    summary = " · ".join(parts)

    problems, notes = [], []
    if dbm is not None and dbm < WEAK_DBM:
        problems.append("สัญญาณอ่อน — ลองเข้าใกล้ router หรือลดสิ่งกีดขวาง")
    if rates and min(rates) < LOW_RATE_MBPS:
        problems.append(f"link rate ต่ำ ({min(rates)} Mbps)")
    if wifi.get("band") == "2.4 GHz":
        notes.append("ย่าน 2.4 GHz ไปไกลแต่ช้าและแออัด ถ้า router มี 5 GHz ลองต่อดู")
    if estimated:
        notes.append("dBm ประมาณจาก %")

    if problems:
        summary += " ⚠️ " + ", ".join(problems)
    if notes:
        summary += " · " + " · ".join(notes)
    return result(
        "warn" if problems else "pass",
        summary,
        {**wifi, "dbm": dbm, "dbm_estimated": estimated, "quality": quality},
    )


def wifi_info() -> ToolResult:
    """อ่านสถานะ Wi-Fi ที่ต่ออยู่ (read-only)"""
    t0 = time.perf_counter()
    os_name = current_os()
    try:
        out = run_command(WIFI_CMD[os_name], timeout=20)  # system_profiler บน macOS ช้า
    except CommandError as e:
        return summarize_wifi({}, int((time.perf_counter() - t0) * 1000), unreadable=str(e))

    wifi = PARSERS[os_name](out.stdout)
    unreadable = None
    if not wifi["connected"] and out.returncode != 0:
        # เช่น บริการ Wi-Fi ปิด / Windows 11 ที่ปิด Location → ส่งข้อความของ OS ต่อให้ผู้ใช้
        lines = [ln.strip() for ln in (out.stdout + "\n" + out.stderr).splitlines() if ln.strip()]
        unreadable = lines[0] if lines else f"exit code {out.returncode}"
    duration = int((time.perf_counter() - t0) * 1000)
    return summarize_wifi(wifi, duration, raw=out.stdout, unreadable=unreadable)
