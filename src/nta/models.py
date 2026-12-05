"""แบบฟอร์มข้อมูลกลางของ NTA — ทุก tool, rule engine, agent และ store ใช้ร่วมกัน"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Status = Literal["pass", "warn", "fail", "error"]
# pass = ปกติ, warn = ใช้ได้แต่ผิดสังเกต, fail = เจอปัญหา network, error = tool รันไม่ได้เอง

RAW_MAX_CHARS = 2000


class ToolResult(BaseModel):
    tool: str
    target: str | None = None
    status: Status
    summary: str  # 1 บรรทัด อ่านเข้าใจ
    data: dict = Field(default_factory=dict)  # ตัวเลข/ค่าที่ parse แล้ว
    raw: str | None = None  # output ดิบ — ไม่ส่งให้ LLM
    duration_ms: int = Field(ge=0)

    @field_validator("raw")
    @classmethod
    def _truncate_raw(cls, v: str | None) -> str | None:
        if v is not None and len(v) > RAW_MAX_CHARS:
            return v[:RAW_MAX_CHARS] + "…(ตัดออก)"
        return v


class Snapshot(BaseModel):
    """ผล "ชุดวัดมาตรฐาน" 1 ครั้ง บน 1 เครือข่าย"""

    id: int | None = None
    label: str  # เช่น "หอ", "hotspot"
    taken_at: datetime
    network: dict  # SSID, gateway IP, ต่อสาย/Wi-Fi
    target: str | None = None  # เช่น game server ที่ใช้วัดช่วง C
    results: list[ToolResult]


class PlanStep(BaseModel):
    step: int
    action: str  # tool ที่จะใช้ หรือ "ask_user: ..."
    purpose: str  # ทำเพื่ออะไร (ไทย)


PLAN_STEPS_MIN, PLAN_STEPS_MAX = 2, 8


class InvestigationPlan(BaseModel):
    understood_as: str  # agent เข้าใจคำขอว่าอะไร
    steps: list[PlanStep] = Field(min_length=PLAN_STEPS_MIN, max_length=PLAN_STEPS_MAX)


class Report(BaseModel):
    """ใช้เมื่อการตรวจได้ข้อสรุป"""

    title: str
    findings: list[str] = Field(min_length=1)  # อ้างผลจาก tool จริงเท่านั้น
    likely_cause: str | None = None
    confidence: Literal["low", "medium", "high"]
    recommendations: list[str] = Field(min_length=1)
    beginner_explanation: str

    def text(self) -> str:
        """ข้อความทั้งหมดในรายงาน — ให้ lang_check / fact_check ตรวจทีเดียว"""
        parts = [self.title, *self.findings, self.likely_cause or "", *self.recommendations,
                 self.beginner_explanation]
        return "\n".join(parts)
