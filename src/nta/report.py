"""แสดงผล ToolResult ใน terminal (Rich)"""

import json

from rich.console import Console

from nta.models import ToolResult

ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌", "error": "💥"}


def render_result(result: ToolResult, console: Console, show_raw: bool = False) -> None:
    target = f" [dim]→ {result.target}[/dim]" if result.target else ""
    console.print(f"{ICON[result.status]} [bold]{result.tool}[/bold]{target}  {result.summary}")
    if result.data:
        console.print_json(json.dumps(result.data, ensure_ascii=False))
    if show_raw and result.raw:
        console.rule("raw output")
        console.print(result.raw, markup=False, highlight=False)
    console.print(f"[dim]ใช้เวลา {result.duration_ms} ms[/dim]")
