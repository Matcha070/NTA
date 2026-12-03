"""จุดเข้าใช้งานแบบ command line: `nta ...`

มีแล้ว: check (ชุดตรวจพื้นฐาน), tool (รันทีละตัว) — perf / chat / compare / monitor มาใน Phase ถัดไป
"""

import inspect

import typer
from rich.console import Console

from nta import __version__
from nta.check import DEFAULT_TARGET, run_check, tally
from nta.confirm import confirm, needs_confirm
from nta.explain import EXPLAIN
from nta.perf import DEFAULT_PERF_S, run_perf
from nta.report import render_check, render_diagnosis, render_perf, render_result
from nta.rules.engine import Diagnosis, quick_diagnose, slow_diagnose
from nta.tools import TOOL_REGISTRY
from nta.validation import InvalidInput, validate_target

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


SUMMARY_HELP = "แสดงแค่ข้อสรุป + ต้นเหตุ + ควรทำอะไรต่อ (จาก rule engine ไม่ใช้ AI)"


def show_diagnosis(diagnosis: Diagnosis) -> None:
    """โหมด --summary: แสดงผล engine แทนตาราง · exit code ยึดตามข้อสรุป (ping ถูกบล็อก ≠ พัง)"""
    render_diagnosis(diagnosis, console)
    raise typer.Exit(1 if diagnosis.status == "fail" else 0)


@app.command("check")
def check_cmd(
    target: str = typer.Argument(DEFAULT_TARGET, help="เว็บที่ใช้ทดสอบขั้น DNS/TCP/HTTPS"),
    summary: bool = typer.Option(False, "--summary", "-s", help=SUMMARY_HELP),
) -> None:
    """ตรวจพื้นฐานแบบไล่จากล่างขึ้นบน (IP → router → เน็ต → DNS → เว็บ) แสดงเป็นตาราง"""
    try:
        target = validate_target(target)
    except InvalidInput as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(2) from None

    with console.status("กำลังตรวจ…") as status:

        def progress(step) -> None:
            status.update(f"กำลังตรวจ… เสร็จแล้ว: {step.label}")

        steps = run_check(target, on_step=progress)

    if summary:
        show_diagnosis(quick_diagnose([s.result for s in steps if s.result]))
    render_check(steps, target, console)
    counts = tally(steps)
    if counts["fail"] or counts["error"]:
        raise typer.Exit(1)  # ให้ script รู้ว่ามีขั้นที่พัง


@app.command("perf")
def perf_cmd(
    target: str | None = typer.Argument(None, help="ปลายทาง เช่น server เกม (ไม่ใส่ = วัดแค่ช่วง A/B)"),
    duration: int = typer.Option(DEFAULT_PERF_S, "--duration", "-d", help="วัดกี่วินาที (5–60)"),
    summary: bool = typer.Option(False, "--summary", "-s", help=SUMMARY_HELP),
) -> None:
    """ช้าเพราะอะไร: Wi-Fi → การใช้เน็ต → แบ่งช่วง A/B/C → DNS → NAT (ไม่ใช้ data เยอะ)"""
    if target is not None:
        try:
            target = validate_target(target)
        except InvalidInput as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(2) from None

    with console.status("กำลังวัด… (~20 วิ)") as status:

        def progress(step) -> None:
            status.update(f"กำลังวัด… เสร็จแล้ว: {step.label}")

        steps = run_perf(target, duration, on_step=progress)

    if summary:
        show_diagnosis(slow_diagnose([s.result for s in steps if s.result]))
    render_perf(steps, target, console)
    counts = tally(steps)
    if counts["fail"] or counts["error"]:
        raise typer.Exit(1)


@app.command("tool")
def tool_cmd(
    name: str = typer.Argument(..., help="ชื่อ tool เช่น get_interfaces"),
    target: str | None = typer.Argument(None, help="ปลายทาง (ถ้า tool ต้องใช้)"),
    explain: bool = typer.Option(False, "--explain", "-e", help="อธิบายแบบมือใหม่"),
    as_json: bool = typer.Option(False, "--json", help="แสดงผลเป็น JSON ดิบ"),
    raw: bool = typer.Option(False, "--raw", help="แสดง output ดิบของคำสั่ง"),
    count: int | None = typer.Option(None, "--count", "-c", help="จำนวนครั้ง (ping, tcp_latency: 1–10)"),
    port: int | None = typer.Option(None, "--port", "-p", help="port ปลายทาง (tcp_port_check, tcp_latency: 1–65535)"),
    scheme: str | None = typer.Option(None, "--scheme", help="http หรือ https (http_check)"),
    hops: int | None = typer.Option(None, "--hops", help="จำนวน hop สูงสุด (traceroute: 1–30)"),
    duration: int | None = typer.Option(
        None, "--duration", "-d", help="วัดกี่วินาที (latency_monitor, segment_latency: 5–60)"
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="ยืนยันล่วงหน้าสำหรับ tool ⚠️ (ใช้ data เยอะ/ส่งข้อมูลออก)"
    ),
) -> None:
    """รัน tool ทีละตัวด้วยมือ"""
    func = TOOL_REGISTRY.get(name)
    if func is None:
        console.print(f"[red]ไม่มี tool ชื่อ {name!r}[/red] — มี: {', '.join(sorted(TOOL_REGISTRY))}")
        raise typer.Exit(2)

    params = inspect.signature(func).parameters
    accepts_target = "target" in params
    if target is not None and not accepts_target:
        console.print(f"[red]{name} ไม่ต้องใส่ target[/red]")
        raise typer.Exit(2)
    target_required = accepts_target and params["target"].default is inspect.Parameter.empty
    if target_required and target is None:
        console.print(f"[red]{name} ต้องใส่ target[/red] เช่น nta tool {name} 1.1.1.1")
        raise typer.Exit(2)
    kwargs: dict = {"target": target} if target is not None else {}
    options = {"count": count, "port": port, "scheme": scheme, "hops": hops, "duration": duration}
    for opt, value in options.items():
        if value is not None and opt not in params:
            console.print(f"[red]{name} ไม่รับ --{opt}[/red]")
            raise typer.Exit(2)
        if value is None and opt in params and params[opt].default is inspect.Parameter.empty:
            console.print(f"[red]{name} ต้องใส่ --{opt}[/red]")
            raise typer.Exit(2)
        if value is not None:
            kwargs[opt] = value

    info = EXPLAIN.get(name)
    if explain and info:
        console.print(f"🔍 [bold]กำลังทำอะไร:[/bold] {info['what']}")
        console.print(f"🤔 [bold]ทำไม:[/bold] {info['why']}")

    def ask(prompt: str) -> str:
        return console.input(prompt, markup=False)  # ไม่งั้น Rich กิน [y/N] เป็น markup

    if needs_confirm(name) and not yes and not confirm(name, kwargs, ask=ask):
        console.print(f"[yellow]ไม่ได้รัน {name}[/yellow] (ไม่ได้ยืนยัน) — ใส่ --yes ถ้าตั้งใจรัน")
        raise typer.Exit(1)

    result = func(**kwargs)

    if as_json:
        console.print_json(result.model_dump_json())
    else:
        render_result(result, console, show_raw=raw)
    if explain and info:
        console.print(f"📊 [bold]อ่านผลยังไง:[/bold] {info['read']}")


if __name__ == "__main__":
    app()
