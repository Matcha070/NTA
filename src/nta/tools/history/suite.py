"""run_test_suite — วัด "ชุดมาตรฐาน" แล้วบันทึกเป็น Snapshot(label) ลง SQLite (Phase 4)

แนวคิด:
- เหมือนแล็บที่ตรวจด้วยขั้นตอนเดิมทุกครั้ง: tool ชุดเดิม · ลำดับเดิม · ค่าตั้งเดิม (segment 10 วิเสมอ)
  → ตัวเลขต่างกัน = เครือข่ายต่างกัน ไม่ใช่วิธีวัดต่างกัน (repeatable measurement)
- ชุด: wifi_info → gateway → segment_latency → dns_benchmark → stun_nat_check
  (+ target: tcp_latency, traceroute · + include_bandwidth: bandwidth_test ⚠️ ผู้เรียกต้องถาม y/N ก่อน)
- ผลเต็มเก็บใน store → คืนแค่สรุปสั้น + summary รายตัว (ประหยัด context ของ agent)
- include_bandwidth ต้องเป็น bool จริง — confirm.py ถามตาม argument นี้ (กฎข้อ 7)
- network = ssid / gateway / wifi หรือไม่ — ใช้เตือน "Wi-Fi เดียวกันแต่สัญญาณต่าง" (อยู่ใน data/ ไม่ commit)
"""

import ipaddress
import time
from collections.abc import Callable
from datetime import UTC, datetime

import nta.tools  # อ่าน TOOL_REGISTRY ตอนเรียก (import ตรงๆ = circular import)
from nta.models import Snapshot, ToolResult
from nta.store import Store
from nta.validation import InvalidInput, validate_label, validate_target

TOOL = "run_test_suite"
SEGMENT_S = 10  # ล็อกไว้ — ห้ามปรับตามใจแต่ละครั้ง ไม่งั้นเทียบกันไม่ได้
ORDER = {"pass": 0, "skipped": 0, "warn": 1, "fail": 2, "error": 2}
ICONS = (("pass", "✅"), ("warn", "⚠️"), ("fail", "❌"), ("error", "❌"))


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    return True


def _plan(target: str | None, include_bandwidth: bool) -> list[tuple[str, dict]]:
    """(ชื่อ tool, keyword args) ตามลำดับคงที่"""
    steps = [
        ("wifi_info", {}),
        ("get_default_gateway", {}),
        ("segment_latency", {"target": target, "duration": SEGMENT_S}),
        ("dns_benchmark", {"target": target} if target and not _is_ip(target) else {}),
        ("stun_nat_check", {}),
    ]
    if target:
        steps += [("tcp_latency", {"target": target}), ("traceroute", {"target": target})]
    if include_bandwidth:
        steps.append(("bandwidth_test", {}))
    return steps


def _network(results: list[ToolResult]) -> dict:
    by_tool = {r.tool: r.data for r in results}
    wifi = by_tool.get("wifi_info", {})
    return {
        "ssid": wifi.get("ssid"),
        "gateway": by_tool.get("get_default_gateway", {}).get("gateway"),
        "link": "wifi" if wifi.get("connected") else "other",
    }


def _counts(results: list[ToolResult]) -> str:
    n: dict[str, int] = {}
    for r in results:
        icon = dict(ICONS).get(r.status, "➖")
        n[icon] = n.get(icon, 0) + 1
    return " ".join(f"{icon} {count}" for icon, count in n.items())


def run_test_suite(
    label: str,
    target: str | None = None,
    include_bandwidth: bool = False,
    store: Store | None = None,
    on_step: Callable[[ToolResult], None] | None = None,
) -> ToolResult:
    t0 = time.perf_counter()
    try:
        label = validate_label(label)
        target = validate_target(target) if target is not None else None
        if not isinstance(include_bandwidth, bool):  # "false" (ข้อความ) ห้ามกลายเป็น "ใช่"
            raise InvalidInput(f"include_bandwidth ต้องเป็น true/false (ได้ {include_bandwidth!r})")
    except InvalidInput as e:
        return ToolResult(tool=TOOL, target=target if isinstance(target, str) else None,
                          status="error", summary=f"{e} (ยังไม่ได้วัด)",
                          duration_ms=int((time.perf_counter() - t0) * 1000))

    taken_at = datetime.now(UTC)
    tools = nta.tools.TOOL_REGISTRY  # อ่านตอนเรียก (เทสแทน tool ด้วยตัวปลอมได้)
    results: list[ToolResult] = []
    for name, kwargs in _plan(target, include_bandwidth):
        result = tools[name](**kwargs)
        results.append(result)
        if on_step:
            on_step(result)

    snap = Snapshot(label=label, taken_at=taken_at, network=_network(results), target=target,
                    results=results)
    if store is None:
        with Store() as s:
            sid = s.save_snapshot(snap)
    else:
        sid = store.save_snapshot(snap)

    status = max((r.status for r in results), key=lambda s: ORDER.get(s, 0))
    status = "fail" if status == "error" else status  # error ของ tool ย่อย ≠ suite พัง
    return ToolResult(
        tool=TOOL,
        target=target,
        status=status,
        summary=f"บันทึกผลวัด '{label}' (#{sid}) — {len(results)} tools: {_counts(results)}",
        data={"snapshot_id": sid, "label": label,
              "tools": [{"tool": r.tool, "status": r.status, "summary": r.summary}
                        for r in results]},
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )
