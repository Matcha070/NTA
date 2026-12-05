"""compare — เทียบ 2 snapshot ทีละตัวเลข: ตาราง + จุดต่างที่สำคัญ + เตือนถ้าเทียบไม่แฟร์ (Phase 4)

แนวคิด:
- เหมือนวางใบตรวจสุขภาพ 2 ใบคู่กัน: ดูทีละบรรทัด และดูว่า "ตรวจในสภาพเดียวกันไหม"
- Python คำนวณ ไม่ให้ LLM คิดเลขเอง (โมเดลเล็กลบเลขผิดง่าย)
- ต่างจริง ≠ noise: ต้องต่างทั้งตัวเลข (เช่น ≥ 5 ms) และสัดส่วน (≥ 20%) — 48.3 vs 47.9 = เท่ากัน
- แต่ละ metric บอกทิศของ "ดี": latency ยิ่งต่ำยิ่งดี · Mbps/สัญญาณ ยิ่งสูงยิ่งดี
- วัดไม่ได้ = None (แสดง "—") ไม่ใช่ 0 — ไม่งั้น "ไม่ตอบ" จะดูเหมือน "เร็วที่สุด"
- ใช้ร่วมกัน: `nta compare` (ไม่ใช้ AI) และ tool compare_snapshots ของ agent
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from nta.models import Snapshot

RELATIVE = 0.20  # ต่างกันอย่างน้อย 20% ถึงนับว่าต่างจริง
MAX_GAP_H = 2  # วัดห่างกันเกินนี้ = ช่วงเวลาคนใช้เยอะอาจต่างกัน
SIGNAL_GAP_PCT = 20  # Wi-Fi เดียวกันแต่สัญญาณต่างเกินนี้ = อาจนั่งคนละที่


@dataclass(frozen=True)
class Row:
    name: str
    a: float | str | None
    b: float | str | None
    unit: str
    better: Literal["a", "b", "same"] | None  # None = เทียบไม่ได้ (ข้อความ / วัดไม่ได้ฝั่งหนึ่ง)
    important: bool


@dataclass(frozen=True)
class Comparison:
    a_label: str
    b_label: str
    rows: list[Row]
    notable: list[str]  # จุดต่างที่สำคัญ เป็นประโยคพร้อมตัวเลข
    warnings: list[str]  # เทียบไม่แฟร์เพราะอะไร


# ---------- ดึงตัวเลขจาก snapshot ----------
def _data(s: Snapshot, tool: str) -> dict | None:
    return next((r.data for r in s.results if r.tool == tool), None)


def _get(tool: str, key: str) -> Callable[[Snapshot], float | str | None]:
    return lambda s: (_data(s, tool) or {}).get(key)


def _segment(name: str, key: str) -> Callable[[Snapshot], float | None]:
    def pick(s: Snapshot) -> float | None:
        rows = (_data(s, "segment_latency") or {}).get("segments", [])
        return next((x.get(key) for x in rows if x.get("segment") == name), None)
    return pick


def _system_dns(s: Snapshot) -> float | None:
    rows = (_data(s, "dns_benchmark") or {}).get("resolvers", [])
    return next((x.get("median_ms") for x in rows if x.get("key") == "system"), None)


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str
    higher_is_better: bool | None  # None = ข้อความ (เช่น NAT type)
    min_abs: float  # ต่างน้อยกว่านี้ = noise
    pick: Callable[[Snapshot], float | str | None]


METRICS = [
    Metric("สัญญาณ Wi-Fi", "%", True, 10, _get("wifi_info", "signal_pct")),
    Metric("ถึง router (A)", "ms", False, 3, _segment("A", "median_ms")),
    Metric("ถึงเน็ต (B)", "ms", False, 5, _segment("B", "median_ms")),
    Metric("ถึงปลายทาง (C)", "ms", False, 5, _segment("C", "median_ms")),
    Metric("jitter ปลายทาง", "ms", False, 3, _segment("C", "jitter_ms")),
    Metric("loss ถึงเน็ต", "%", False, 1, _segment("B", "loss_pct")),
    Metric("TCP ถึงปลายทาง", "ms", False, 5, _get("tcp_latency", "median_ms")),
    Metric("DNS ของเครื่อง", "ms", False, 10, _system_dns),
    Metric("download", "Mbps", True, 5, _get("bandwidth_test", "down_mbps")),
    Metric("upload", "Mbps", True, 2, _get("bandwidth_test", "up_mbps")),
    Metric("NAT type", "", None, 0, _get("stun_nat_check", "nat_type")),
]


def _row(m: Metric, a, b) -> Row:
    if m.higher_is_better is None:  # ข้อความ: ต่าง = สำคัญ แต่ไม่ตัดสินว่าใครดีกว่า
        return Row(m.name, a, b, m.unit, None, a is not None and b is not None and a != b)
    if a is None or b is None:
        return Row(m.name, a, b, m.unit, None, False)
    diff = abs(a - b)
    real = diff >= m.min_abs and diff >= RELATIVE * max(abs(a), abs(b))
    if not real:
        return Row(m.name, a, b, m.unit, "same", False)
    a_wins = (a > b) == m.higher_is_better
    return Row(m.name, a, b, m.unit, "a" if a_wins else "b", True)


def _sentence(row: Row, a_label: str, b_label: str) -> str:
    if row.better is None:
        return f"{row.name}: {a_label} = {row.a} · {b_label} = {row.b}"
    win, lose = (row.a, row.b) if row.better == "a" else (row.b, row.a)
    who = a_label if row.better == "a" else b_label
    diff = round(abs(row.a - row.b), 1)
    return f"{row.name}: {who} ดีกว่า ({win:g} vs {lose:g} {row.unit} · ต่าง {diff:g} {row.unit})"


def _warnings(a: Snapshot, b: Snapshot) -> list[str]:
    out: list[str] = []
    if a.target != b.target:
        out.append(f"วัดคนละปลายทาง ({a.target or 'ไม่มี'} vs {b.target or 'ไม่มี'}) "
                   "— ตัวเลขช่วง C / TCP เทียบกันตรงๆ ไม่ได้")
    gap_h = abs((b.taken_at - a.taken_at).total_seconds()) / 3600
    if gap_h > MAX_GAP_H:
        out.append(f"วัดห่างกัน {round(gap_h, 1):g} ชม. — ช่วงเวลาคนใช้เยอะอาจต่างกัน "
                   "ควรวัดใกล้กันหรือใช้ nta monitor")
    tools_a, tools_b = {r.tool for r in a.results}, {r.tool for r in b.results}
    for tool, label in sorted([(t, a.label) for t in tools_a - tools_b]
                              + [(t, b.label) for t in tools_b - tools_a]):
        out.append(f"วัดไม่ครบชุดเดียวกัน: {tool} มีแค่ฝั่ง {label}")
    sig_a, sig_b = _get("wifi_info", "signal_pct")(a), _get("wifi_info", "signal_pct")(b)
    same_wifi = a.network.get("ssid") and a.network.get("ssid") == b.network.get("ssid")
    if same_wifi and sig_a is not None and sig_b is not None and abs(sig_a - sig_b) >= SIGNAL_GAP_PCT:
        out.append(f"Wi-Fi เดียวกันแต่สัญญาณต่างกัน {abs(sig_a - sig_b):g}% — อาจนั่งคนละตำแหน่ง")
    return out


def compare_snapshots(a: Snapshot, b: Snapshot) -> Comparison:
    rows = [_row(m, m.pick(a), m.pick(b)) for m in METRICS]
    rows = [x for x in rows if x.a is not None or x.b is not None]  # ไม่ได้วัดทั้งคู่ = ซ่อน
    notable = [_sentence(x, a.label, b.label) for x in rows if x.important]
    return Comparison(a.label, b.label, rows, notable, _warnings(a, b))
