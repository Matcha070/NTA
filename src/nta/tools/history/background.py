"""start_monitor — เปิด `nta monitor` เป็นโปรแกรมเบื้องหลัง (Phase 4)

แนวคิด:
- เหมือนจ้างยามเฝ้าแทน: ผู้ใช้ปิดแชท/terminal ได้ แต่ยังวัดต่อ (background process)
- กฎข้อ 1: argv เป็น list เสมอ ไม่มี shell · ใช้รูป --label=ค่า กัน label ที่ขึ้นต้นด้วย "-"
- กฎข้อ 3 ตรวจ 2 ชั้น: make_plan ก่อนเปิด + โปรแกรมลูกตรวจซ้ำเอง · ส่งค่าที่แปลงแล้ว (600s) ไม่ส่งข้อความดิบ
- กฎข้อ 7: CONFIRM_TOOLS["start_monitor"] — ถามทุกครั้ง
- ทีละตัว: จด PID ใน data/monitor.json แล้วเช็กว่ายังทำงานอยู่ไหม (2 ตัวแย่ง ping กัน = ตัวเลขเพี้ยน)
- ชื่อไฟล์ log มาจาก label → แทนตัวแปลกด้วย "_" กัน path traversal (../../x)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from nta.models import ToolResult
from nta.validation import InvalidInput

if TYPE_CHECKING:
    from nta.monitor import MonitorPlan

TOOL = "start_monitor"
STATE = Path("data/monitor.json")  # data/ อยู่ใน .gitignore
LOG_DIR = Path("data/monitor-logs")
_UNSAFE = re.compile(r"[^\w-]+")  # \w รวมตัวอักษรไทย


def monitor_argv(plan: MonitorPlan) -> list[str]:
    return [sys.executable, "-m", "nta", "monitor", f"--label={plan.label}",
            f"--target={plan.target}", f"--every={plan.every_s}s", f"--hours={plan.hours:g}",
            f"--duration={plan.round_s}", "--yes"]


def stop_hint(pid: int) -> str:
    return f"Stop-Process -Id {pid}" if sys.platform == "win32" else f"kill {pid}"


def _spawn(argv: list[str], log_path: Path) -> int:
    """เปิดโปรแกรมลูกแบบไม่ผูกกับหน้าต่างนี้ → PID"""
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stderr": subprocess.STDOUT, "shell": False,
                    "cwd": Path.cwd(), "env": {**os.environ, "PYTHONIOENCODING": "utf-8"}}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    with open(log_path, "ab") as log:
        return subprocess.Popen(argv, stdout=log, **kwargs).pid


def _alive(pid: int) -> bool:
    """PID นี้ยังเป็น nta monitor อยู่ไหม (PID ถูกนำกลับมาใช้ใหม่ได้ → ดู cmdline ด้วย)"""
    try:
        cmd = psutil.Process(pid).cmdline()
    except (psutil.Error, OSError):
        return False
    return "monitor" in cmd and any("nta" in part for part in cmd)


def running() -> dict | None:
    """monitor เบื้องหลังที่ยังทำงานอยู่ (อ่านจาก STATE) · ไม่มี = None"""
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) and _alive(state.get("pid", -1)) else None


def launch(plan: MonitorPlan) -> ToolResult:
    """เปิด monitor ตาม plan ที่ตรวจแล้ว (ใช้ทั้ง tool ของ agent และ nta monitor --background)"""
    t0 = time.perf_counter()

    def result(status: str, summary: str, data: dict | None = None) -> ToolResult:
        return ToolResult(tool=TOOL, target=plan.target, status=status, summary=summary,
                          data=data or {}, duration_ms=int((time.perf_counter() - t0) * 1000))

    if busy := running():
        return result("fail", f"มี monitor '{busy['label']}' ทำงานอยู่แล้ว (pid {busy['pid']}, "
                              f"ถึง ~{busy['until_local']}) — ทีละตัวเท่านั้น รอให้จบหรือหยุดด้วย "
                              f"{stop_hint(busy['pid'])}", {"running": busy})

    started = datetime.now(UTC)
    until = started + timedelta(seconds=(plan.rounds - 1) * plan.every_s + plan.round_s)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{_UNSAFE.sub('_', plan.label)}-{started:%Y%m%d-%H%M%S}.log"
    try:
        pid = _spawn(monitor_argv(plan), log_path)
    except OSError as e:
        return result("error", f"เปิด monitor เบื้องหลังไม่ได้: {e}")

    until_local = until.astimezone().strftime("%d/%m %H:%M")
    state = {"pid": pid, "label": plan.label, "target": plan.target, "every_s": plan.every_s,
             "rounds": plan.rounds, "started_at": started.isoformat(),
             "until": until.isoformat(), "until_local": until_local, "log": str(log_path)}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    return result(
        "pass",
        f"เริ่ม monitor '{plan.label}' เบื้องหลังแล้ว (pid {pid}) — วัด {plan.target} ทุก "
        f"{plan.every_s // 60} นาที รวม {plan.rounds} รอบ ถึง ~{until_local} · data ~{plan.data_kb} KB "
        f"· ต้องเปิดเครื่องทิ้งไว้ (ห้าม sleep) · หยุดได้ด้วย {stop_hint(pid)}",
        state | {"data_kb": plan.data_kb},
    )


def start_monitor(label: str, target: str, every: str = "10m", hours: float = 8,
                  duration: int = 20) -> ToolResult:
    """⚠️ วัด latency ทุก N นาทีเป็นเวลา M ชั่วโมงแบบเบื้องหลัง (ผู้เรียกต้องถาม y/N ก่อน)"""
    from nta.monitor import make_plan  # import ตอนเรียก: monitor → tools → ที่นี่ = circular import

    try:
        plan = make_plan(label, target, every, hours, duration)
    except InvalidInput as e:
        return ToolResult(tool=TOOL, target=target if isinstance(target, str) else None,
                          status="error", summary=f"{e} (ยังไม่ได้เริ่ม)", duration_ms=0)
    return launch(plan)
