"""list_snapshots / compare_snapshots — ห่อ store.py + compare.py เป็น ToolResult ให้ agent เรียก

แนวคิด:
- agent "จำ" ผลวัดข้ามแชท/ข้ามวันได้ผ่าน store — ไม่ต้องวัดซ้ำถ้าไม่จำเป็น
- compare ให้ Python คิดเลข แล้วคืนประโยคพร้อมตัวเลขให้โมเดลคัดลอก (fact_check ตรวจได้)
- better = ชื่อ label (ไม่ใช่ "a"/"b") → โมเดลเล็กไม่ต้องเดาว่าฝั่งไหนคือฝั่งไหน
- label ที่ไม่มี = fail พร้อมรายชื่อที่มี → โมเดลแก้ชื่อหรือถามผู้ใช้ได้เอง
"""

import time

from nta.compare import compare_snapshots as _compare
from nta.models import ToolResult
from nta.store import Store
from nta.validation import InvalidInput, validate_label

LIST_MAX = 50


def _local(t) -> str:
    return t.astimezone().strftime("%d/%m %H:%M")


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _with_store(store: Store | None, work):
    if store is not None:
        return work(store)
    with Store() as s:
        return work(s)


def list_snapshots(limit: int = 10, store: Store | None = None) -> ToolResult:
    """ผลวัดที่เคยบันทึก ใหม่สุดก่อน"""
    t0 = time.perf_counter()
    tool = "list_snapshots"
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= LIST_MAX:
        return ToolResult(tool=tool, status="error", duration_ms=_ms(t0),
                          summary=f"limit ต้องเป็นจำนวนเต็ม 1–{LIST_MAX} (ได้ {limit!r})")
    rows = _with_store(store, lambda s: s.list_snapshots(limit=limit))
    items = [{"id": r.id, "label": r.label, "taken_at": _local(r.taken_at), "target": r.target,
              "tools": r.tools} for r in rows]
    if items:
        summary = f"มีผลวัด {len(items)} ครั้ง: " + " · ".join(
            f"#{i['id']} {i['label']} ({i['taken_at']}" + (f", {i['target']})" if i["target"] else ")")
            for i in items)
    else:
        summary = "ยังไม่มีผลวัดที่บันทึกไว้ — ใช้ run_test_suite วัดก่อน"
    return ToolResult(tool=tool, status="pass", summary=summary, data={"snapshots": items},
                      duration_ms=_ms(t0))


def compare_snapshots(label_a: str, label_b: str, store: Store | None = None) -> ToolResult:
    """เทียบผลวัดล่าสุดของ 2 label"""
    t0 = time.perf_counter()
    tool = "compare_snapshots"
    try:
        a_name, b_name = validate_label(label_a), validate_label(label_b)
        if a_name == b_name:
            raise InvalidInput("ต้องเป็น 2 label ที่ต่างกัน")
    except InvalidInput as e:
        return ToolResult(tool=tool, status="error", summary=str(e), duration_ms=_ms(t0))

    def load(s: Store):
        known = sorted({x.label for x in s.list_snapshots(limit=200)})
        return s.latest_snapshot(a_name), s.latest_snapshot(b_name), known

    a, b, known = _with_store(store, load)
    missing = [name for name, snap in ((a_name, a), (b_name, b)) if snap is None]
    if missing:
        return ToolResult(tool=tool, status="fail", duration_ms=_ms(t0),
                          summary=f"ยังไม่มีผลวัดชื่อ {', '.join(missing)} — ที่มี: "
                                  f"{', '.join(known) or '(ยังไม่มีเลย)'}",
                          data={"known_labels": known})

    cmp = _compare(a, b)
    label_of = {"a": a.label, "b": b.label, "same": "same", None: None}
    summary = " · ".join(cmp.notable) or "ไม่มีจุดต่างที่สำคัญ (ต่างกันน้อยกว่า noise ของการวัด)"
    if cmp.warnings:
        summary += " ⚠️ เทียบไม่แฟร์: " + " · ".join(cmp.warnings)
    return ToolResult(
        tool=tool,
        status="warn" if cmp.warnings else "pass",
        summary=summary,
        data={
            "a": {"label": a.label, "snapshot_id": a.id, "taken_at": _local(a.taken_at)},
            "b": {"label": b.label, "snapshot_id": b.id, "taken_at": _local(b.taken_at)},
            "rows": [{"name": r.name, "a": r.a, "b": r.b, "unit": r.unit,
                      "better": label_of[r.better]} for r in cmp.rows],
            "notable": cmp.notable,
            "warnings": cmp.warnings,
        },
        duration_ms=_ms(t0),
    )
