"""diagnose — rule engine ของ NTA ในรูป tool ตัวเดียวให้ agent (Phase 6)

ทำไม: eval ใน lab — rule engine (nta check/perf --summary) ถูก 12/12 ทุกครั้ง แต่ AI ที่เลือก tool เอง
ได้แค่ 7–9/12 และแกว่งทุกรอบ (ไม่เรียก tool ที่ตรงอาการ แล้วเดา) → ให้ engine วินิจฉัย AI อธิบาย
เหมือนหมอส่งเลือดเข้าเครื่องตรวจอัตโนมัติ แล้วอ่านผลให้คนไข้ฟัง

- kind="connect" (เข้าไม่ได้/ต่อไม่ติด) → ชุด nta check 9 ขั้น bottom-up + quick_diagnose
- kind="slow" (ช้า/กระตุก/ปิงสูง/เกมต่อไม่ติด) → ชุด nta perf (Wi-Fi, การใช้เน็ต, ช่วง A/B/C, DNS,
  NAT) + slow_diagnose · tool ⚠️ (bandwidth/bufferbloat) ไม่รันให้ — engine แค่แนะนำ
- ใช้แต่ tool เบา · perf วัด PERF_S วิ · target ผ่าน validate_target ก่อนรันอะไร
- คืนข้อสรุปของ engine (ต้นเหตุก่อน) + summary ของแต่ละขั้นให้ fact_check ใช้เป็นที่มาของตัวเลข
"""

import time
from dataclasses import asdict

from nta.models import ToolResult
from nta.validation import InvalidInput, validate_target

TOOL = "diagnose"
KINDS = ("connect", "slow")
PERF_S = 10  # เท่ากับ nta perf ค่าเริ่มต้น และ run_test_suite
LABEL = {"fail": "❌ ต้นเหตุ", "warn": "⚠️ ควรแก้", "info": "ℹ️ รู้ไว้"}


def _error(kind: object, target: object, message: str, start: float) -> ToolResult:
    return ToolResult(tool=TOOL, target=target if isinstance(target, str) else None,
                      status="error", summary=message,
                      duration_ms=round((time.perf_counter() - start) * 1000))


def diagnose(kind: str, target: str | None = None) -> ToolResult:
    # import ตอนเรียก: check/perf/engine อ่าน TOOL_REGISTRY ที่ import ไฟล์นี้อยู่ (กัน circular import)
    # และให้เทสแทนชุดตรวจ/engine ด้วยตัวปลอมได้
    import nta.check
    import nta.perf
    from nta.rules import engine

    start = time.perf_counter()
    if kind not in KINDS:
        return _error(kind, target, f"kind ต้องเป็น {' หรือ '.join(KINDS)} (ได้ {kind!r})", start)
    if target is not None:
        try:
            target = validate_target(target)
        except InvalidInput as e:
            return _error(kind, target, str(e), start)

    if kind == "connect":
        steps = nta.check.run_check(target or nta.check.DEFAULT_TARGET)
        judge = engine.quick_diagnose
    else:
        steps = nta.perf.run_perf(target, PERF_S)
        judge = engine.slow_diagnose
    results = [s.result for s in steps if s.result]
    diagnosis = judge(results)

    lines = [diagnosis.headline] + [
        f"{LABEL[f.severity]} · {f.where}: {f.what} → {f.advice}" for f in diagnosis.findings
    ]
    root = next((f for f in diagnosis.findings if f.severity == "fail"), None)
    return ToolResult(
        tool=TOOL,
        target=target,
        status=diagnosis.status,
        summary="\n".join(lines),
        data={
            "kind": kind,
            "root_cause": root.what if root else None,
            "findings": [asdict(f) for f in diagnosis.findings],
            "steps": [{"tool": r.tool, "status": r.status, "summary": r.summary} for r in results],
        },
        duration_ms=round((time.perf_counter() - start) * 1000),
    )
