"""แสดงผล ToolResult ใน terminal (Rich)"""

import json

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from nta.check import CheckStep, tally
from nta.models import InvestigationPlan, Report, ToolResult
from nta.perf import perf_verdict, segment_rows
from nta.rules.engine import Diagnosis

ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌", "error": "💥", "skipped": "⏭️", "info": "ℹ️"}


def render_diagnosis(diagnosis: Diagnosis, console: Console) -> None:
    """ผลจาก rule engine (--summary): headline → ทีละ finding: ที่ไหน/อะไร → ทำอะไรต่อ → หลักฐาน"""
    console.print(f"[bold]{escape(diagnosis.headline)}[/bold]")
    for f in diagnosis.findings:
        console.print(f"{ICON[f.severity]} [bold]{escape(f.where)}[/bold]: {escape(f.what)}")
        console.print(f"   👉 {escape(f.advice)}")
        if f.evidence:
            console.print(f"   [dim]หลักฐาน: {', '.join(f.evidence)}[/dim]")


def render_plan(plan: InvestigationPlan, revised: bool, console: Console) -> None:
    """แผนของ agent (report_plan): 📋 ครั้งแรกของข้อความ · 🔄 เมื่อปรับแผนกลางทาง"""
    head = "🔄 ปรับแผน" if revised else "📋 แผน"
    console.print(f"[bold]{head}:[/bold] {escape(plan.understood_as)}")
    for st in plan.steps:
        console.print(f"   {st.step}. [cyan]{escape(st.action)}[/cyan] — {escape(st.purpose)}")


CONFIDENCE = {"low": "ต่ำ", "medium": "ปานกลาง", "high": "สูง"}


def render_report(report: Report, console: Console) -> None:
    """การ์ดสรุปของ agent (show_report): ผลที่พบ → ต้นเหตุ → ควรทำ → อธิบายแบบง่าย"""
    lines = ["[bold]ผลที่พบ[/bold]", *(f"  • {escape(f)}" for f in report.findings)]
    if report.likely_cause:
        lines.append(f"[bold]ต้นเหตุที่น่าจะเป็น:[/bold] {escape(report.likely_cause)}")
    lines.append(f"[bold]ความมั่นใจ:[/bold] {CONFIDENCE[report.confidence]}")
    lines += ["[bold]ควรทำ[/bold]",
              *(f"  {i}. {escape(r)}" for i, r in enumerate(report.recommendations, 1))]
    lines.append(f"[bold]อธิบายแบบง่าย:[/bold] {escape(report.beginner_explanation)}")
    console.print(Panel("\n".join(lines), title=f"🧾 {escape(report.title)}", expand=False))


def render_check(steps: list[CheckStep], target: str, console: Console) -> None:
    """ตารางผล nta check: 1 แถวต่อ 1 ขั้น + บรรทัดนับผล"""
    table = Table(title=f"nta check → {target}", show_lines=True)
    table.add_column("ขั้น", no_wrap=True)
    table.add_column("ผล", justify="center")
    table.add_column("สรุป")
    table.add_column("เวลา", justify="right", no_wrap=True)
    for s in steps:
        if s.result:
            table.add_row(s.label, ICON[s.status], s.result.summary, f"{s.result.duration_ms} ms")
        else:
            table.add_row(s.label, ICON["skipped"], f"[dim]ข้าม: {s.skipped}[/dim]", "")
    console.print(table)

    counts = tally(steps)
    parts = [f"{ICON[k]} {v}" for k, v in counts.items() if v]
    console.print("รวม: " + "  ".join(parts))
    first_bad = next((s for s in steps if s.status in ("fail", "error")), None)
    if first_bad:
        console.print(
            f"👉 เริ่มดูจากขั้นแรกที่พัง: [bold]{first_bad.label}[/bold] "
            f"(รายละเอียด: nta tool {first_bad.tool} --explain)"
        )


def render_perf(steps: list[CheckStep], target: str | None, console: Console) -> None:
    """ตาราง nta perf: segment_latency แตกเป็นแถวช่วง A/B/C + บรรทัดสรุป"""
    table = Table(title=f"nta perf → {target or 'router / 1.1.1.1'}", show_lines=True)
    table.add_column("ขั้น", no_wrap=True)
    table.add_column("ผล", justify="center")
    table.add_column("สรุป")
    table.add_column("เวลา", justify="right", no_wrap=True)
    for s in steps:
        r = s.result
        if s.tool == "segment_latency" and r and r.data.get("segments"):
            table.add_row(s.label, ICON[s.status], "[dim]วัดพร้อมกันทุกจุด แยกเป็นช่วง ↓[/dim]",
                          f"{r.duration_ms} ms")
            for row in segment_rows(r):
                table.add_row(f"   {row['label']}", ICON[row["status"]], row["text"], "")
        elif r:
            table.add_row(s.label, ICON[s.status], r.summary, f"{r.duration_ms} ms")
    console.print(table)
    for line in perf_verdict(steps):
        console.print(line)


def render_result(result: ToolResult, console: Console, show_raw: bool = False) -> None:
    target = f" [dim]→ {result.target}[/dim]" if result.target else ""
    console.print(f"{ICON[result.status]} [bold]{result.tool}[/bold]{target}  {result.summary}")
    if result.data:
        console.print_json(json.dumps(result.data, ensure_ascii=False))
    if show_raw and result.raw:
        console.rule("raw output")
        console.print(result.raw, markup=False, highlight=False)
    console.print(f"[dim]ใช้เวลา {result.duration_ms} ms[/dim]")


# ---------- กราฟ monitor (Phase 4) ----------
SPARK = "▁▂▃▄▅▆▇█"
BAR_WIDTH = 30


def sparkline(values: list[float | None]) -> str:
    """กราฟจิ๋วบรรทัดเดียว: เตี้ย = เร็ว สูง = ช้า · รอบที่ล่ม (None) = × ไม่ใช่ช่องว่าง"""
    real = [v for v in values if v is not None]
    if not real:
        return "×" * len(values)
    lo, hi = min(real), max(real)

    def level(v: float) -> str:
        if hi == lo:
            return SPARK[3]  # เท่ากันหมด = ระดับกลาง (กันหารด้วย 0)
        return SPARK[int((v - lo) / (hi - lo) * (len(SPARK) - 1) + 0.5)]

    return "".join("×" if v is None else level(v) for v in values)


def render_monitor(result: ToolResult, medians: list[float | None], console: Console) -> None:
    """ผล get_monitor_results → กราฟแท่ง median รายชั่วโมง + sparkline ทุกรอบ"""
    from nta.tools.history.monitor_results import hour_problem

    console.print(f"{ICON.get(result.status, '?')} {result.summary}", markup=False)
    hours = result.data.get("hours")
    if not hours:
        return
    scale = max((h["median_ms"] for h in hours if h["median_ms"] is not None), default=1) or 1
    table = Table(title=f"monitor '{result.data['label']}' — median รายชั่วโมง (แท่งยาว = ช้า)")
    for col, justify in (("ชั่วโมง", "left"), ("median", "left"), ("ms", "right"),
                         ("p95", "right"), ("loss", "right"), ("ล่ม", "right"), ("", "left")):
        table.add_column(col, justify=justify)
    for h in hours:
        style = "red" if hour_problem(h) else "green"
        if h["median_ms"] is None:
            bar, ms = "[red]× ไม่ได้คำตอบเลย[/red]", "—"
        else:
            cells = max(1, round(h["median_ms"] / scale * BAR_WIDTH))
            bar, ms = f"[{style}]{'█' * cells}[/{style}]", f"{h['median_ms']:g}"
        mark = ("◀ แย่สุด" if h["hour"] == result.data["worst_hour"]
                else "◀ ดีสุด" if h["hour"] == result.data["best_hour"] else "")
        table.add_row(h["hour"], bar, ms, "—" if h["p95_ms"] is None else f"{h['p95_ms']:g}",
                      f"{h['loss_pct']:g}%", str(h["failed"] or ""), mark)
    console.print(table)
    console.print(f"ทุกรอบ ({len(medians)}): {sparkline(medians)}  (เตี้ย = เร็ว · สูง = ช้า · × = ล่ม)",
                  markup=False)
