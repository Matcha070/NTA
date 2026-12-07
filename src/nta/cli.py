"""จุดเข้าใช้งานแบบ command line: `nta ...`

มีแล้ว: check, perf (+ --summary), tool (รันทีละตัว), chat (AI), suite + monitor + compare (Phase 4)
"""

import inspect
import threading
import webbrowser
from dataclasses import replace
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.table import Table

from nta import __version__
from nta.agent.llm_client import FALLBACK, check_llm, context_warning, loaded_context
from nta.agent.session import ChatSession, TurnStats
from nta.check import DEFAULT_TARGET, run_check, tally
from nta.compare import compare_snapshots
from nta.confirm import YES, confirm, needs_confirm
from nta.explain import EXPLAIN
from nta.export import save_chat
from nta.models import ToolResult
from nta.monitor import make_plan, run_monitor
from nta.perf import DEFAULT_PERF_S, run_perf
from nta.report import (
    ICON,
    render_check,
    render_diagnosis,
    render_monitor,
    render_perf,
    render_plan,
    render_report,
    render_result,
)
from nta.rules.engine import Diagnosis, quick_diagnose, slow_diagnose
from nta.settings import Settings, SettingsError, load_settings
from nta.store import MonitorSample, Store
from nta.tools import TOOL_REGISTRY
from nta.tools.history.background import launch
from nta.tools.history.monitor_results import get_monitor_results, recent_samples
from nta.tools.history.suite import run_test_suite
from nta.tools.performance.latency import DEFAULT_DURATION_S
from nta.validation import InvalidInput, validate_label, validate_target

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
    missing = [p for p, v in params.items()  # เช่น label ของ run_test_suite — รับทาง nta tool ไม่ได้
               if v.default is inspect.Parameter.empty and p not in kwargs]
    if missing:
        console.print(f"[red]{name} ต้องใส่ {', '.join(missing)}[/red] — "
                      "ใช้คำสั่งเฉพาะแทน: nta suite / nta compare")
        raise typer.Exit(2)

    info = EXPLAIN.get(name)
    if explain and info:
        console.print(f"🔍 [bold]กำลังทำอะไร:[/bold] {info['what']}")
        console.print(f"🤔 [bold]ทำไม:[/bold] {info['why']}")

    def ask(prompt: str) -> str:
        return console.input(prompt, markup=False)  # ไม่งั้น Rich กิน [y/N] เป็น markup

    if needs_confirm(name, kwargs) and not yes and not confirm(name, kwargs, ask=ask):
        console.print(f"[yellow]ไม่ได้รัน {name}[/yellow] (ไม่ได้ยืนยัน) — ใส่ --yes ถ้าตั้งใจรัน")
        raise typer.Exit(1)

    result = func(**kwargs)

    if as_json:
        console.print_json(result.model_dump_json())
    else:
        render_result(result, console, show_raw=raw)
    if explain and info:
        console.print(f"📊 [bold]อ่านผลยังไง:[/bold] {info['read']}")


# ---------- nta monitor: วัดซ้ำทุก N นาที (ไม่ใช้ AI) ----------
def open_store() -> Store:
    return Store()  # data/nta.sqlite3 (อยู่ใน .gitignore) · เทสแทนด้วยไฟล์ชั่วคราว


def _sample_line(i: int, total: int, s: MonitorSample) -> str:
    when = s.taken_at.astimezone().strftime("%H:%M")  # แสดงเวลาเครื่องเรา (เก็บจริงเป็น UTC)
    if s.median_ms is None:
        numbers = "ไม่ได้คำตอบเลย" + (f" · loss {s.loss_pct:g}%" if s.loss_pct is not None else "")
    else:
        numbers = (f"median {s.median_ms:g} ms · p95 {s.p95_ms:g} · jitter {s.jitter_ms:g} · "
                   f"loss {s.loss_pct:g}%" + (f" · spike {s.spikes}" if s.spikes else ""))
    return f"{ICON.get(s.status, '?')} [{i + 1}/{total}] {when} · {numbers}"


@app.command("monitor")
def monitor_cmd(
    label: str = typer.Option(..., "--label", "-l", help='ชื่อที่ตั้งเอง เช่น "หอ" (ไว้เทียบทีหลัง)'),
    target: str = typer.Option(..., "--target", "-t", help="ปลายทาง เช่น server เกม"),
    every: str = typer.Option("10m", "--every", "-e", help="วัดทุกเท่าไร เช่น 10m, 1h (ถี่สุด 5m)"),
    hours: float = typer.Option(8, "--hours", "-H", help="นานกี่ชั่วโมง (สูงสุด 24)"),
    duration: int = typer.Option(
        DEFAULT_DURATION_S, "--duration", "-d", help="แต่ละรอบวัดกี่วินาที (5–60)"
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="ยืนยันล่วงหน้า (ไม่ถาม y/N)"),
    background: bool = typer.Option(
        False, "--background", "-b", help="วัดเบื้องหลัง (ปิดหน้าต่างนี้ได้ · ทีละตัว)"
    ),
) -> None:
    """วัด latency/jitter/loss ซ้ำทุก N นาที แล้วเก็บลง data/nta.sqlite3 — หาช่วงเวลาที่เน็ตแย่"""
    try:
        plan = make_plan(label, target, every, hours, duration)
    except InvalidInput as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(2) from None

    console.print(
        f"⚠️ nta monitor: วัด latency ไป {plan.target} ทุก {every.strip()} รวม {plan.rounds} รอบ "
        f"(~{plan.hours:g} ชม.) รอบละ {plan.round_s} วิ · data รวม ~{plan.data_kb} KB\n"
        "   ต้องเปิดเครื่องทิ้งไว้ (ห้าม sleep) และอยู่บนเครือข่ายเดิม · "
        "Ctrl+C หยุดได้ รอบที่วัดแล้วยังอยู่",
        markup=False,
    )
    if not yes:
        try:
            reply = console.input("เริ่มเลยไหม? [y/N] ", markup=False)
        except (EOFError, KeyboardInterrupt):
            reply = ""
        if reply.strip().lower() not in YES:
            console.print("[yellow]ไม่ได้เริ่ม monitor[/yellow] (ไม่ได้ยืนยัน)")
            raise typer.Exit(1)

    if background:  # เปิดโปรแกรมแยกวัดต่อ ปิดหน้าต่างนี้ได้
        result = launch(plan)
        console.print(f"{ICON.get(result.status, '?')} {result.summary}", markup=False)
        raise typer.Exit(0 if result.status == "pass" else 1)

    saved: list[MonitorSample] = []

    def show(i: int, s: MonitorSample) -> None:
        saved.append(s)
        console.print(_sample_line(i, plan.rounds, s), markup=False)

    with open_store() as store:
        try:
            run_monitor(plan, store, on_sample=show)
        except KeyboardInterrupt:
            console.print(f"[yellow]หยุดแล้ว — เก็บไว้ {len(saved)} รอบ[/yellow] (label {escape(plan.label)})")
            raise typer.Exit(130) from None
    console.print(f"เสร็จแล้ว — เก็บ {len(saved)} รอบไว้ใน label {escape(plan.label)}")


@app.command("monitor-results")
def monitor_results_cmd(
    label: str = typer.Argument(..., help='label ที่ใช้ตอน monitor เช่น "หอ"'),
    hours: float = typer.Option(24, "--hours", "-H", help="ย้อนหลังกี่ชั่วโมง นับจากรอบล่าสุด"),
) -> None:
    """กราฟผล monitor รายชั่วโมง: ช่วงไหนแย่สุด/ดีสุด (ไม่ใช้ AI)"""
    with open_store() as store:
        result = get_monitor_results(label, hours=hours, store=store)
        samples = recent_samples(store, label.strip(), hours) if result.status != "error" else []
    render_monitor(result, [s.median_ms for s in samples], console)
    if result.status in ("fail", "error"):
        raise typer.Exit(1 if result.status == "fail" else 2)


# ---------- nta suite: วัดชุดมาตรฐานแล้วจำไว้ (ไม่ใช้ AI) ----------
@app.command("suite")
def suite_cmd(
    label: str = typer.Option(..., "--label", "-l", help='ชื่อที่ตั้งเอง เช่น "หอ", "hotspot"'),
    target: str | None = typer.Argument(None, help="ปลายทาง เช่น server เกม (ไม่ใส่ = วัดแค่ช่วง A/B)"),
    bandwidth: bool = typer.Option(False, "--bandwidth", help="วัดความเร็วด้วย ⚠️ (data ~300 MB)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="ยืนยัน --bandwidth ล่วงหน้า"),
) -> None:
    """วัดชุดมาตรฐาน (ชุดเดิม ลำดับเดิมทุกครั้ง) แล้วบันทึกเป็น snapshot — ไว้ใช้กับ nta compare"""
    try:
        validate_label(label)
        if target is not None:
            validate_target(target)
    except InvalidInput as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(2) from None

    def ask(prompt: str) -> str:
        return console.input(prompt, markup=False)

    if bandwidth and not yes and not confirm("bandwidth_test", {}, ask=ask):
        console.print("[yellow]ไม่ได้เริ่มวัด[/yellow] (ไม่ได้ยืนยัน bandwidth) — ตัด --bandwidth ออกถ้าไม่ต้องการ")
        raise typer.Exit(1)

    with open_store() as store, console.status("กำลังวัดชุดมาตรฐาน… (~40 วิ)") as status:

        def show(r: ToolResult) -> None:
            status.update(f"กำลังวัด… เสร็จแล้ว: {r.tool}")
            console.print(f"{ICON.get(r.status, '?')} {r.tool}: {r.summary}", markup=False)

        result = run_test_suite(label, target, include_bandwidth=bandwidth, store=store,
                                on_step=show)
    console.print(result.summary, markup=False, style="bold")
    if result.status == "error":
        raise typer.Exit(2)
    console.print(f"เทียบกับที่อื่น: วัดอีกที่ด้วย nta suite -l <ชื่อ> แล้ว nta compare {label} <ชื่อ>",
                  markup=False)


# ---------- nta compare: เทียบ snapshot ล่าสุดของ 2 label (ไม่ใช้ AI) ----------
WINNER = {"a": "◀ ดีกว่า", "b": "ดีกว่า ▶", "same": "≈ พอๆ กัน", None: ""}


def _cell(value: float | str | None, unit: str) -> str:
    if value is None:
        return "—"  # วัดไม่ได้/ไม่ได้วัด ≠ 0
    return f"{value:g} {unit}".strip() if isinstance(value, float | int) else str(value)


@app.command("compare")
def compare_cmd(
    label_a: str = typer.Argument(..., help='label แรก เช่น "หอ"'),
    label_b: str = typer.Argument(..., help='label ที่สอง เช่น "hotspot"'),
) -> None:
    """เทียบผลวัดล่าสุดของ 2 label: ตาราง + จุดต่างที่สำคัญ + เตือนถ้าเทียบไม่แฟร์"""
    if label_a.strip() == label_b.strip():
        console.print("[red]ใส่ 2 label ที่ต่างกัน[/red] เช่น nta compare หอ hotspot")
        raise typer.Exit(2)
    with open_store() as store:
        a, b = store.latest_snapshot(label_a.strip()), store.latest_snapshot(label_b.strip())
        known = sorted({s.label for s in store.list_snapshots(limit=200)})
    missing = [name for name, s in ((label_a, a), (label_b, b)) if s is None]
    if missing:
        console.print(f"ยังไม่มีผลวัดชื่อ {', '.join(missing)} — ที่มี: {', '.join(known) or '(ยังไม่มีเลย)'}",
                      markup=False)
        raise typer.Exit(1)

    cmp = compare_snapshots(a, b)
    table = Table(title=f"เทียบ {a.label} vs {b.label}")
    table.add_column("รายการ")
    for s in (a, b):
        table.add_column(f"{s.label}\n{s.taken_at.astimezone():%d/%m %H:%M}", justify="right")
    table.add_column("")
    for row in cmp.rows:
        table.add_row(escape(row.name), escape(_cell(row.a, row.unit)),
                      escape(_cell(row.b, row.unit)), WINNER[row.better])
    console.print(table)
    if cmp.notable:
        console.print("[bold]จุดต่างที่สำคัญ[/bold]")
        for line in cmp.notable:
            console.print(f"  • {line}", markup=False)
    else:
        console.print("ไม่มีจุดต่างที่สำคัญ — ต่างกันน้อยกว่า noise ของการวัด")
    if cmp.warnings:
        console.print("[yellow]⚠️ เทียบไม่แฟร์[/yellow]")
        for line in cmp.warnings:
            console.print(f"  • {line}", markup=False, style="yellow")


# ---------- nta chat: หน้าร้านของ agent ----------
CHAT_HELP = (
    "คำสั่ง: /help ดูคำสั่ง · /reset เริ่มบทสนทนาใหม่ · /model <ชื่อ> เปลี่ยนโมเดล · /exit ออก\n"
    "/save บันทึกแชทเป็น Markdown (ฉบับเต็ม) · /save share ฉบับแชร์ได้ (บัง IP / ชื่อ Wi-Fi)\n"
    "/explain on|off โหมดอธิบาย (แต่ละ tool ทำอะไร ทำไม อ่านผลยังไง)\n"
    "Ctrl+C ระหว่าง AI คิด = ยกเลิกคำถามนั้น"
)
CHATS_DIR = Path("data/chats")  # data/ อยู่ใน .gitignore
UNVERIFIED_NOTE = (
    "ℹ️ ตัวเลขที่ไม่พบในผลวัดของแชทนี้: {numbers} — ถ้าเป็นเกณฑ์/ตัวอย่างทั่วไปไม่เป็นไร "
    "แต่ถ้า AI บอกว่าเป็นผลวัด ให้ถือว่ายังไม่ได้ยืนยัน"
)
FOREIGN_NOTE = "ℹ️ คำตอบมีคำภาษาอื่นปนอยู่: {words} — AI ลองเขียนใหม่แล้วแต่ยังเหลือ (ข้อจำกัดของโมเดลเล็ก)"


def stats_line(stats: TurnStats, context_length: int) -> str:
    """--debug: turn นี้เรียก tool กี่ครั้ง รอโมเดลนานแค่ไหน และ context ใกล้เต็มหรือยัง"""
    out = "?" if stats.output_tokens is None else f"{stats.output_tokens:,}"
    return (
        f"🐞 tool {stats.tool_calls} ครั้ง · ถามโมเดล {stats.llm_calls} รอบ รวม {stats.model_s:.1f} วิ "
        f"· context ~{stats.context_tokens:,}/{context_length:,} token "
        f"({stats.context_tokens / context_length:.0%}) · โมเดลเขียน {out} token"
    )


def make_session(settings: Settings) -> ChatSession:
    """สร้าง ChatSession จริง — tool ⚠️ ถามผ่านช่องแชท (เทสแทนที่ด้วย LLM ปลอม)"""
    return ChatSession(settings, ask_confirm=lambda prompt: console.input(prompt, markup=False))


def _show_tool(name: str, args: dict, explain: bool) -> None:
    shown = ", ".join(f"{k}={v}" for k, v in args.items())
    console.print(f"  [dim]⚙️ {name}({escape(shown)})[/dim]")
    if explain and (info := EXPLAIN.get(name)):
        console.print(f"     🔍 [bold]กำลังทำอะไร:[/bold] {escape(info['what'])}")
        console.print(f"     🤔 [bold]ทำไม:[/bold] {escape(info['why'])}")


def _show_tool_done(event: dict, explain: bool) -> None:
    """โหมดอธิบาย: ผลที่ได้ + วิธีอ่านผล (ข้อความคงที่จาก explain.py ไม่ต้องให้ AI แต่ง)"""
    if not explain:
        return
    console.print(f"     ↳ {ICON.get(event['status'], '')} {escape(event['summary'])}")
    measured = event["status"] in ("pass", "warn", "fail")  # error/skipped = ไม่มีผลให้อ่าน
    if measured and (info := EXPLAIN.get(event["name"])):
        console.print(f"     📊 [bold]อ่านผลยังไง:[/bold] [dim]{escape(info['read'])}[/dim]")


def _new_session(settings: Settings, explain: bool = False) -> ChatSession:
    session = make_session(settings)
    session.explain = explain
    session.on_tool = lambda name, args: _show_tool(name, args, session.explain)
    session.on_tool_done = lambda event: _show_tool_done(event, session.explain)
    session.on_plan = lambda plan, revised: render_plan(plan, revised, console)
    session.on_report = lambda report: render_report(report, console)
    return session


def _save(session: ChatSession, share: bool) -> None:
    if not session.transcript:
        console.print("ยังไม่มีบทสนทนาให้บันทึก")
        return
    path = save_chat(session.transcript, session.settings.model, CHATS_DIR, share=share)
    console.print(f"💾 บันทึกแล้ว: {escape(str(path))}")
    if not share:
        console.print("[dim]ฉบับเต็มมี IP / ชื่อ Wi-Fi จริง — จะแชร์ให้คนอื่นใช้ /save share[/dim]")


def _chat_command(text: str, session: ChatSession) -> ChatSession | None:
    """คำสั่ง /... → session ที่ใช้ต่อ (None = ออก)"""
    command, _, arg = text.partition(" ")
    if command in ("/exit", "/quit"):
        return None
    if command == "/help":
        console.print(CHAT_HELP, markup=False)
    elif command == "/reset":
        console.print("🧹 เริ่มใหม่ — ล้างความจำของบทสนทนาแล้ว")
        return _new_session(session.settings, explain=session.explain)
    elif command == "/explain":
        if arg.strip() not in ("on", "off"):
            state = "เปิด" if session.explain else "ปิด"
            console.print(f"โหมดอธิบายตอนนี้: {state} — ใช้ /explain on หรือ /explain off")
        else:
            session.explain = arg.strip() == "on"
            console.print("🔍 เปิดโหมดอธิบาย: ก่อน/หลังแต่ละ tool จะบอกว่าทำอะไร ทำไม อ่านผลยังไง"
                          if session.explain else "ปิดโหมดอธิบายแล้ว")
    elif command == "/model" and arg.strip():
        wanted = replace(session.settings, model=arg.strip())
        health = check_llm(wanted)
        if health.ok:
            session.settings = wanted  # ความจำเดิมยังอยู่ แค่เปลี่ยนคนตอบ
            console.print(f"✅ {escape(health.message)}")
        else:
            console.print(f"[red]❌ {escape(health.message)}[/red]")
    elif command == "/save" and arg.strip() in ("", "share"):
        _save(session, share=arg.strip() == "share")
    else:
        console.print(f"ไม่รู้จักคำสั่ง {escape(text)} — พิมพ์ /help")
    return session


def _check_context(settings: Settings) -> str | None:
    """อ่าน context จริงจาก Ollama · น้อยกว่าที่ NTA คิด = เตือน

    คืนชื่อโมเดลเมื่อตรวจได้แล้ว · None = โมเดลยังไม่ถูกโหลด → ตรวจใหม่หลังคำตอบถัดไป
    """
    actual = loaded_context(settings)
    if actual is None:
        return None
    if note := context_warning(settings, actual):
        console.print(note, style="yellow", markup=False)
    return settings.model


def _ready_settings(model: str | None) -> Settings:
    """โหลด settings + ด่านตรวจ Ollama ก่อนเปิดร้าน (ใช้ทั้ง nta chat และ nta web)"""
    try:
        settings = load_settings()
    except SettingsError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(2) from None
    if model:
        settings = replace(settings, model=model)

    health = check_llm(settings)
    if not health.ok:
        console.print(f"[red]❌ {escape(health.message)}[/red]")
        if "nta check" not in health.message:
            console.print(FALLBACK)
        raise typer.Exit(1)
    console.print(f"✅ {escape(health.message)}")
    return settings


@app.command("chat")
def chat_cmd(
    model: str | None = typer.Option(None, "--model", "-m", help="ชื่อโมเดล (แทน NTA_MODEL)"),
    explain: bool = typer.Option(
        False, "--explain", "-e", help="โหมดอธิบาย: บอกว่าแต่ละ tool ทำอะไร ทำไม อ่านผลยังไง"
    ),
    debug: bool = typer.Option(
        False, "--debug", help="ท้ายแต่ละคำตอบแสดงสถิติ: จำนวน tool, เวลาที่โมเดลใช้, token"
    ),
) -> None:
    """คุยกับ NTA เป็นภาษาไทย — AI บนเครื่อง (Ollama) เลือกเรียก tools เอง"""
    settings = _ready_settings(model)
    console.print(CHAT_HELP, markup=False, style="dim")

    session = _new_session(settings, explain=explain)
    checked = None  # โมเดลที่ตรวจ context แล้ว (ตอนเริ่ม · หลังคำตอบแรก · หลัง /model)
    while True:
        if checked != session.settings.model:
            checked = _check_context(session.settings)
        try:
            text = console.input("\n[bold cyan]คุณ ›[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.startswith("/"):
            session = _chat_command(text, session)
            if session is None:
                break
            continue

        before, seen = len(session.messages), len(session.transcript)
        console.print("[dim]🤔 กำลังคิด… (โมเดลบนเครื่องอาจใช้เวลาหลายสิบวินาที)[/dim]")
        try:
            answer = session.ask(text)
        except KeyboardInterrupt:
            del session.messages[before:]  # ตัดคำถามที่ค้างครึ่งทาง ไม่งั้นรอบหน้า API งง
            del session.transcript[seen:]  # และไม่ให้ไปโผล่ในไฟล์ /save
            console.print("[yellow]ยกเลิกคำถามนี้แล้ว[/yellow]")
            continue
        console.print("[bold green]NTA ›[/bold green]")
        console.print(Markdown(answer))
        if session.unverified:
            console.print(UNVERIFIED_NOTE.format(numbers=", ".join(session.unverified)),
                          style="dim", markup=False)
        if session.foreign:
            console.print(FOREIGN_NOTE.format(words=", ".join(session.foreign)),
                          style="dim", markup=False)
        if debug:
            console.print(stats_line(session.stats, session.settings.context_length),
                          style="dim", markup=False)
    console.print("👋 แล้วพบกันใหม่")


# เว็บแชท (Phase 7) — ผูก 127.0.0.1 เท่านั้น และตั้งใจไม่มีตัวเลือก --host:
# เปิดให้ทุก interface (0.0.0.0) = คนอื่นในหอ/ร้านกาแฟสั่งเครื่องเรา ping/traceroute ไปที่ไหนก็ได้
WEB_HOST = "127.0.0.1"
WEB_PORT = 8765


def _open_later(url: str) -> None:
    """เปิดเบราว์เซอร์หลัง server พร้อม (~1 วิ) — เปิดก่อนจะเจอหน้า "เชื่อมต่อไม่ได้" """
    threading.Timer(1.0, webbrowser.open, args=(url,)).start()


@app.command("web")
def web_cmd(
    model: str | None = typer.Option(None, "--model", "-m", help="ชื่อโมเดล (แทน NTA_MODEL)"),
    port: int = typer.Option(WEB_PORT, "--port", min=1024, max=65535,
                             help="port ของเว็บ (1024–65535 ไม่ต้องใช้สิทธิ์ admin)"),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="เปิดเบราว์เซอร์ให้เลย"),
) -> None:
    """เว็บแชท: คุยกับ NTA ผ่านเบราว์เซอร์ (เปิดได้เฉพาะบนเครื่องนี้)"""
    import uvicorn  # import ตอนใช้: คำสั่งอื่นไม่ต้องโหลด web server

    from nta.web.app import create_app

    settings = _ready_settings(model)
    url = f"http://{WEB_HOST}:{port}"
    console.print(f"🌐 เว็บแชท: {url}   (Ctrl+C = ปิด)")
    console.print(f"[dim]เปิดได้เฉพาะบนเครื่องนี้ ({WEB_HOST}) — เครื่องอื่นในเครือข่ายเข้ามาสั่ง "
                  "ping/traceroute ผ่านเครื่องเราไม่ได้[/dim]")
    if open_browser:
        _open_later(url)
    uvicorn.run(create_app(lambda: make_session(settings)), host=WEB_HOST, port=port,
                log_level="warning")


if __name__ == "__main__":
    app()
