"""แสดงผล ToolResult ใน terminal (Rich)"""

import json

from rich.console import Console
from rich.table import Table

from nta.check import CheckStep, tally
from nta.models import ToolResult

ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌", "error": "💥", "skipped": "⏭️"}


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


def render_result(result: ToolResult, console: Console, show_raw: bool = False) -> None:
    target = f" [dim]→ {result.target}[/dim]" if result.target else ""
    console.print(f"{ICON[result.status]} [bold]{result.tool}[/bold]{target}  {result.summary}")
    if result.data:
        console.print_json(json.dumps(result.data, ensure_ascii=False))
    if show_raw and result.raw:
        console.rule("raw output")
        console.print(result.raw, markup=False, highlight=False)
    console.print(f"[dim]ใช้เวลา {result.duration_ms} ms[/dim]")
