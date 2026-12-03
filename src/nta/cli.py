"""จุดเข้าใช้งานแบบ command line: `nta ...`

Phase 0 มีแค่โครง — คำสั่ง check / perf / chat / compare / monitor / tool จะเพิ่มใน Phase ถัดไป
"""

import inspect

import typer
from rich.console import Console

from nta import __version__
from nta.explain import EXPLAIN
from nta.report import render_result
from nta.tools import TOOL_REGISTRY

app = typer.Typer(
    help="NTA — ผู้ช่วยแก้ปัญหา network ที่รันบนเครื่องเราเอง (local LLM ผ่าน Ollama)",
    no_args_is_help=True,
)
console = Console()


@app.callback()
def main() -> None:
    """Network Troubleshooting Agent"""


@app.command()
def version() -> None:
    """แสดงเวอร์ชันของ NTA"""
    console.print(f"NTA v{__version__}")


@app.command("tool")
def tool_cmd(
    name: str = typer.Argument(..., help="ชื่อ tool เช่น get_interfaces"),
    target: str | None = typer.Argument(None, help="ปลายทาง (ถ้า tool ต้องใช้)"),
    explain: bool = typer.Option(False, "--explain", "-e", help="อธิบายแบบมือใหม่"),
    as_json: bool = typer.Option(False, "--json", help="แสดงผลเป็น JSON ดิบ"),
    raw: bool = typer.Option(False, "--raw", help="แสดง output ดิบของคำสั่ง"),
) -> None:
    """รัน tool ทีละตัวด้วยมือ"""
    func = TOOL_REGISTRY.get(name)
    if func is None:
        console.print(f"[red]ไม่มี tool ชื่อ {name!r}[/red] — มี: {', '.join(sorted(TOOL_REGISTRY))}")
        raise typer.Exit(2)

    accepts_target = "target" in inspect.signature(func).parameters
    if target is not None and not accepts_target:
        console.print(f"[red]{name} ไม่ต้องใส่ target[/red]")
        raise typer.Exit(2)

    info = EXPLAIN.get(name)
    if explain and info:
        console.print(f"🔍 [bold]กำลังทำอะไร:[/bold] {info['what']}")
        console.print(f"🤔 [bold]ทำไม:[/bold] {info['why']}")

    result = func(target=target) if accepts_target else func()

    if as_json:
        console.print_json(result.model_dump_json())
    else:
        render_result(result, console, show_raw=raw)
    if explain and info:
        console.print(f"📊 [bold]อ่านผลยังไง:[/bold] {info['read']}")


if __name__ == "__main__":
    app()
