"""confirm — ถาม y/n ก่อนรัน tool ⚠️ (ใช้ data เยอะ / ทำงานนาน / ส่งข้อมูลออกนอกเครื่อง)

กฎความปลอดภัยข้อ 7: ต้องถามผู้ใช้ก่อน "ทุกครั้ง"
- ตอบอื่นที่ไม่ใช่ y/yes/ใช่ = ไม่ยอม
- ไม่มีใครตอบ (รันจาก script, ไม่มี terminal) = ไม่ยอม
ใช้ทั้ง CLI ตอนนี้ และ agent loop ใน Phase 3 (ถ้าไม่ยอม → บอก agent ว่า "User declined")
"""

from collections.abc import Callable

# ชื่อ tool → ทำไมต้องถาม (บอกต้นทุนเป็นตัวเลขให้ผู้ใช้ตัดสินใจได้)
CONFIRM_TOOLS: dict[str, str] = {
    "bandwidth_test": (
        "โหลด/ส่งข้อมูลทดสอบกับ speed.cloudflare.com ~20 วินาที "
        "ใช้ data สูงสุด ~300 MB (download ~250 MB + upload ≤ 50 MB) "
        "— ถ้าต่อ hotspot หรือเน็ตจำกัดปริมาณ ควรตอบ n"
    ),
    "bufferbloat_test": (
        "วัด latency ตอนว่าง แล้ววัดซ้ำระหว่างโหลด/ส่งเต็มท่อกับ speed.cloudflare.com ~25 วินาที "
        "ใช้ data สูงสุด ~300 MB (download ~250 MB + upload ≤ 50 MB) "
        "— ระหว่างวัด คนอื่นในบ้านจะรู้สึกเน็ตหน่วง · ถ้าต่อ hotspot ควรตอบ n"
    ),
    "public_ip_info": (
        "ส่งคำขอไป ipinfo.io (บริการภายนอก) — บริการจะเห็น public IP ของเรา "
        "แล้วตอบว่าเป็นของ ISP/องค์กรไหน และอยู่ประเทศ/เมืองไหนโดยประมาณ (ใช้ data < 1 KB)"
    ),
    "start_monitor": (
        "ทำงานเบื้องหลังหลายชั่วโมง: ping ปลายทางวินาทีละครั้ง รอบละ ~20 วิ ทุก N นาที "
        "(data รวมแค่หลักร้อย KB) — ต้องเปิดเครื่องทิ้งไว้ ห้าม sleep · ทีละตัวเท่านั้น"
    ),
}

# tool ที่หนักเฉพาะเมื่อเปิดบาง argument: ชื่อ → (argument, ทำไมต้องถาม)
# ค่าแปลกๆ (เช่น "false" เป็นข้อความ) นับว่าเปิด = ถามไว้ก่อน (ฝั่งปลอดภัย) — ตัว tool ปฏิเสธเองอีกชั้น
CONFIRM_WHEN: dict[str, tuple[str, str]] = {
    "run_test_suite": (
        "include_bandwidth",
        "วัดชุดมาตรฐาน ~40 วินาที + วัดความเร็ว: " + CONFIRM_TOOLS["bandwidth_test"],
    ),
}

YES = {"y", "yes", "ใช่"}


def needs_confirm(name: str, args: dict | None = None) -> bool:
    if name in CONFIRM_TOOLS:
        return True
    when = CONFIRM_WHEN.get(name)
    return bool(when and (args or {}).get(when[0]) not in (None, False))


def confirm_message(name: str, args: dict) -> str:
    shown = ", ".join(f"{k}={v}" for k, v in args.items() if v is not None)
    call = f"{name}({shown})" if shown else name
    reason = CONFIRM_TOOLS.get(name) or CONFIRM_WHEN[name][1]
    return f"⚠️ {call}: {reason}\nรันเลยไหม? [y/N] "


def confirm(name: str, args: dict, ask: Callable[[str], str] = input) -> bool:
    """True = รันได้ · tool ทั่วไปผ่านเลย, tool ⚠️ ต้องได้ y จากผู้ใช้"""
    if not needs_confirm(name, args):
        return True
    try:
        reply = ask(confirm_message(name, args))
    except (EOFError, KeyboardInterrupt):
        return False
    return reply.strip().lower() in YES
