"""จุดเข้าใช้งานแบบ command line: `nta ...`

Phase 0 มีแค่โครง — คำสั่ง check / perf / chat / compare / monitor / tool จะเพิ่มใน Phase ถัดไป
"""

import typer
from rich.console import Console

from nta import __version__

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


if __name__ == "__main__":
    app()
