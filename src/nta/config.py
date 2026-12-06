"""config — "สมุดกฎ" ตัวเลขที่ใช้ตัดสินว่าดี/แย่ อยู่ที่เดียว (tools + rule engine ใช้ร่วมกัน)

แก้เกณฑ์ที่นี่ที่เดียว → ทุก tool และ rules/engine.py เปลี่ยนตามกัน ไม่มีตัวเลขขัดกันเอง
frozen = แก้ค่ากลางทางโดยไม่ตั้งใจไม่ได้ (ค่า Ollama ที่อ่านจาก .env มาใน Phase 3)
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Thresholds:
    # latency ทั่วไป (ping, latency_monitor, tcp_latency)
    loss_warn_pct: float = 1  # packet หายเกินนี้ = ไม่เสถียร (plan Phase 2)
    slow_ms: float = 150  # median/avg เกินนี้ = ช้าตลอด (เกมเริ่มเล่นยาก)
    jitter_warn_ms: float = 30  # แกว่งเกินนี้ = เกม/call กระตุก
    spike_ms: float = 50  # ช้ากว่าค่ากลางตั้งแต่เท่านี้ = spike
    spike_warn_pct: float = 5  # spike บ่อยกว่านี้ (% ของครั้งที่ตอบ) = เตือน

    # ช่วง A: router อยู่ในบ้าน ใช้เกณฑ์เข้มกว่า (plan 2.5)
    router_warn_ms: float = 10
    router_jitter_warn_ms: float = 5
    # ช่วง B: 1.1.1.1 เป็น anycast (มีศูนย์ในไทย) — เน็ตบ้าน ~5–30 ms, 4G ~30–60 ms
    # เพิ่มจาก router เกินนี้ = ทางไป ISP ช้าผิดปกติ (แม้ยังไม่ถึง slow_ms ของ server เกมไกลๆ)
    isp_warn_ms: float = 80

    # Wi-Fi
    wifi_weak_dbm: int = -70  # ต่ำกว่านี้ = สัญญาณเริ่มแย่
    wifi_low_rate_mbps: float = 50  # link rate ต่ำกว่านี้ = ช้าตั้งแต่ Wi-Fi

    # traceroute / DNS / HTTP
    traceroute_jump_ms: float = 50  # เวลาเพิ่มถาวรตั้งแต่เท่านี้ระหว่าง hop = จุดน่าสงสัย
    dns_slow_ms: float = 500  # DNS ของเครื่องตอบช้ากว่านี้ = เปิดเว็บแรกๆ หน่วง
    dns_switch_gain_ms: float = 30  # DNS อื่นเร็วกว่าเกินนี้ถึงคุ้มแนะนำให้เปลี่ยน
    http_slow_ms: float = 3000

    # การใช้เน็ต / ความเร็ว
    busy_mbps: float = 5  # เครื่องใช้เน็ตเกินนี้ = ผลวัด latency/ความเร็วอาจเพี้ยน
    idle_mbps: float = 0.5
    slow_down_mbps: float = 10  # ต่ำกว่านี้ video call/HD เริ่มกระตุก
    slow_up_mbps: float = 3

    # bufferbloat: latency ที่เพิ่มตอนโหลด (ms) → เกรด A/B/C/D (เกินช่องสุดท้าย = F)
    bufferbloat_grade_ms: tuple[float, ...] = (30, 60, 100, 200)
    bufferbloat_bad_ms: float = 100  # เพิ่มเกินนี้ = แย่ (plan Phase 2) = เกรด D ลงไป


THRESHOLDS = Thresholds()
