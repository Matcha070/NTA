"""monitor — วัด latency ซ้ำทุก N นาทีเป็นเวลา M ชั่วโมง แล้วจดลง monitor_samples (Phase 4)

แนวคิด:
- เหมือนนาฬิกาปลุกทุก 10 นาที: ดัง → latency_monitor 20 วิ → จดลงสมุด → รอดังครั้งถัดไป
- ตารางเวลายึด "เวลาเริ่ม" (start + i×every) ไม่ใช่ "วัดเสร็จแล้วรอ every" → ไม่ drift
- บันทึกทีละรอบ (แต่ละรอบ = 1 transaction) → Ctrl+C กลางทางแล้วของที่วัดไปยังอยู่
- กฎความปลอดภัยข้อ 3: ถี่สุดทุก 5 นาที · นานสุด 24 ชม. · รอบละ 5–60 วิ · target ผ่าน validate_target
- กฎข้อ 7: ทำงานนาน → ผู้เรียก (CLI / start_monitor) ต้องถาม y/N ก่อนเสมอ
- นาฬิกา/การรอ/การวัด ส่งเข้ามาได้ → เทสใช้นาฬิกาปลอม ไม่ต้องรอจริง 8 ชม.
"""

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from nta.models import ToolResult
from nta.store import MonitorSample, Store
from nta.tools.performance.latency import DEFAULT_DURATION_S, latency_monitor
from nta.validation import InvalidInput, validate_duration, validate_target

EVERY_MIN_S = 5 * 60
HOURS_MAX = 24
LABEL_MAX = 40
PING_BYTES = 150  # ping 1 ครั้ง ไป+กลับ บนสาย ≈ 2 × 74 byte (payload 32 + header)

_EVERY = re.compile(r"(\d+)\s*([smh])")
_UNIT_S = {"s": 1, "m": 60, "h": 3600}


def parse_every(text: str) -> int:
    """"10m" / "1h" / "300s" → วินาที · ต้องมีหน่วย และอยู่ระหว่าง 5 นาที – 24 ชม."""
    m = _EVERY.fullmatch(str(text).strip().lower())
    if not m:
        raise InvalidInput(f"--every ต้องเป็นตัวเลข+หน่วย เช่น 10m, 1h, 300s (ได้ {text!r})")
    seconds = int(m[1]) * _UNIT_S[m[2]]
    if not EVERY_MIN_S <= seconds <= HOURS_MAX * 3600:
        raise InvalidInput(f"--every ต้องอยู่ระหว่าง 5m–{HOURS_MAX}h (ได้ {text.strip()})")
    return seconds


def validate_hours(hours: object) -> float:
    if isinstance(hours, bool) or not isinstance(hours, int | float) or not math.isfinite(hours):
        raise InvalidInput(f"--hours ต้องเป็นตัวเลข (ได้ {hours!r})")
    if not 0 < hours <= HOURS_MAX:
        raise InvalidInput(f"--hours ต้องมากกว่า 0 และไม่เกิน {HOURS_MAX} (ได้ {hours})")
    return hours


def validate_label(label: object) -> str:
    """ชื่อที่ผู้ใช้ตั้งเอง เช่น "หอ" — เก็บผ่านช่อง ? อยู่แล้ว แต่จำกัดให้อ่านง่ายในตาราง/กราฟ"""
    text = label.strip() if isinstance(label, str) else ""
    if not text or len(text) > LABEL_MAX or not text.isprintable():
        raise InvalidInput(f"--label ต้องเป็นข้อความ 1–{LABEL_MAX} ตัว บรรทัดเดียว (ได้ {label!r})")
    return text


@dataclass(frozen=True)
class MonitorPlan:
    label: str
    target: str
    every_s: int
    hours: float
    round_s: int  # แต่ละรอบวัดนานกี่วินาที

    @property
    def rounds(self) -> int:
        """8 ชม. ทุก 10 นาที = 48 รอบ (นาทีที่ 0, 10, …, 470) · สั้นกว่า 1 รอบ = วัดครั้งเดียว"""
        return max(1, int(self.hours * 3600 // self.every_s))

    @property
    def data_kb(self) -> int:
        """data โดยประมาณทั้งหมด (ping วินาทีละครั้ง)"""
        return math.ceil(self.rounds * self.round_s * PING_BYTES / 1000)


def make_plan(label: str, target: str, every: str, hours: float,
              round_s: int = DEFAULT_DURATION_S) -> MonitorPlan:
    """ตรวจทุกค่าก่อนเริ่ม — ไม่ผ่าน = InvalidInput (ยังไม่ได้วัดอะไร)"""
    return MonitorPlan(label=validate_label(label), target=validate_target(target),
                       every_s=parse_every(every), hours=validate_hours(hours),
                       round_s=validate_duration(round_s))


def run_monitor(
    plan: MonitorPlan,
    store: Store,
    measure: Callable[[str, int], ToolResult] | None = None,
    clock: Callable[[], float] | None = None,
    now: Callable[[], datetime] | None = None,
    sleep: Callable[[float], None] | None = None,
    on_sample: Callable[[int, MonitorSample], None] | None = None,
) -> list[MonitorSample]:
    """วัดครบทุกรอบแล้วคืน sample ทั้งหมด · Ctrl+C = KeyboardInterrupt (รอบที่บันทึกแล้วยังอยู่)"""
    measure = measure or latency_monitor
    clock = clock or time.monotonic
    now = now or (lambda: datetime.now(UTC))
    sleep = sleep or time.sleep

    start = clock()
    samples: list[MonitorSample] = []
    for i in range(plan.rounds):
        if i:
            wait = start + i * plan.every_s - clock()  # รอถึงเวลานัด ไม่ใช่รอ every เต็มๆ
            if wait > 0:
                sleep(wait)
        taken_at = now()
        sample = MonitorSample.from_result(plan.label, taken_at, measure(plan.target, plan.round_s))
        sample = sample.model_copy(update={"id": store.add_sample(sample)})
        samples.append(sample)
        if on_sample:
            on_sample(i, sample)
    return samples
