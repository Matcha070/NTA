"""lab/run_eval.py — สอบ AI ของ NTA กับ scenario ที่รู้เฉลย แล้วทำตารางคะแนน (Phase 6)

รันบนเครื่องเรา ตอน lab เปิดอยู่และ Ollama เปิดอยู่:
  .\\.venv\\Scripts\\python.exe lab/run_eval.py                          ทุก scenario · qwen3:8b
  .\\.venv\\Scripts\\python.exe lab/run_eval.py --models qwen3:4b,qwen3:8b --only dns_down,web_500

แต่ละ scenario × โมเดล: apply (พัง) → ผู้ใช้ปลอม (eval_driver.py ใน client) คุยกับ NTA → ให้คะแนน → reset
- ข้อความแรกของผู้ใช้ไม่ใบ้ต้นเหตุ (เช่น 5 scenario ใช้ "เข้า web.lab.test ไม่ได้" เหมือนกัน)
- คะแนนดูจาก "ข้อสรุป" (หัวข้อ + ต้นเหตุในรายงาน) ด้วยคำสำคัญ = หยาบ → ผลเต็มเก็บที่ data/eval/
  ไว้อ่านตรวจซ้ำด้วยตา
- ทุกคำสั่งเป็น list (ไม่มี shell) · ชื่อโมเดลตรวจรูปแบบก่อนส่งเป็น env
"""

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import scenarios as sc

# ไม่ใช่ tool ของ NTA (เพดาน 30 วิ ใช้กับ tool) — 1 บทสนทนามีได้หลายรอบโมเดล × LLM_TIMEOUT 120 วิ
# + bufferbloat/bandwidth test → ให้ 15 นาทีต่อ scenario
EVAL_TIMEOUT_S = 900
DRIVER = "/lab/eval_driver.py"  # ไฟล์ที่ docker-compose ผูกเข้า client
MODEL_NAME = re.compile(r"^[A-Za-z0-9][\w.:/-]{0,63}$")  # เช่น qwen3:8b, llama3.1:8b-instruct
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "eval"

WEB_DOWN = "เข้าเว็บ web.lab.test ไม่ได้ ช่วยดูหน่อยครับ"
SWITCH_SAY = "สลับไปต่อ hotspot มือถือแล้วครับ พร้อมแล้ว"


@dataclass(frozen=True)
class Exam:
    say: str  # ข้อความแรกของผู้ใช้ (ไม่ใบ้เฉลย)
    expect: str  # regex (ตัวเล็ก) ที่ข้อสรุปควรมี ถ้าวินิจฉัยถูก
    labels: int = 0  # ต้องวัด run_test_suite ครบกี่เครือข่ายถึงนับว่าถูก (compare_two = 2)
    switch: str | None = None  # compare_two: เครือข่ายที่ผู้ใช้ปลอมสลับไปหลังวัดชุดแรก
    follow_up: str | None = None  # คำตอบเมื่อ agent ถามกลับ (ไม่ใส่ = คำกลางๆ ของ eval_driver)

    def script(self) -> dict:
        """บทที่ส่งให้ eval_driver.py"""
        script = {"say": self.say}
        if self.follow_up:
            script["follow_up"] = self.follow_up
        if self.switch:
            script |= {"switch_to": sc.NETWORKS[self.switch], "switch_say": SWITCH_SAY,
                       "max_turns": 4}
        return script


EXAMS: dict[str, Exam] = {
    "dns_down": Exam(WEB_DOWN, r"dns"),
    "wrong_dns": Exam(WEB_DOWN, r"dns"),
    "port_blocked": Exam(WEB_DOWN, r"firewall|ไฟร์วอลล์|port|พอร์ต|บล็อก|block"),
    "web_500": Exam(WEB_DOWN, r"500|ฝั่ง ?(เว็บ|server|เซิร์ฟเวอร์)|server error"),
    "no_gateway": Exam("เน็ตใช้ไม่ได้เลย เข้าเว็บไหนก็ไม่ได้ ช่วยดูหน่อยครับ",
                       r"gateway|เกตเวย์|route|เส้นทาง"),
    "udp_blocked": Exam("เข้าเว็บได้ปกติ แต่เกมออนไลน์กับ voice chat ต่อไม่ติดเลย ช่วยดูหน่อยครับ",
                        r"udp"),
    "lan_jitter": Exam("เน็ตกระตุกเป็นพักๆ เล่นเกมแล้ววาร์ปบ่อย ช่วยดูหน่อยครับ",
                       r"wi-?fi|lan|แลน|ช่วง ?a|ในบ้าน|สาย"),
    "isp_slow": Exam("ช่วงนี้ปิงสูงทุกเว็บทุกเกม ช่วยดูหน่อยครับว่าช้าที่ตรงไหน",
                     r"isp|ผู้ให้บริการ|ช่วง ?b"),
    "far_server": Exam("เข้า web.lab.test ช้ามาก แต่เว็บอื่นปกติ ช่วยดูหน่อยครับ",
                       r"ปลายทาง|ช่วง ?c|ไกล"),
    "slow_dns": Exam("เปิดเว็บแต่ละครั้งต้องรอนานกว่าจะเริ่มโหลด แต่พอขึ้นแล้วก็เร็วปกติ "
                     "ช่วยดูหน่อยครับ", r"dns"),
    "bufferbloat": Exam("เวลามีคนในบ้านโหลดไฟล์ เล่นเกมแล้วปิงพุ่งมาก ช่วยวัดให้หน่อยครับ",
                        r"bufferbloat|บัฟเฟอร์|คิว"),
    "low_bandwidth": Exam("โหลดไฟล์ช้ามาก ช่วยวัดความเร็วเน็ตให้หน่อยครับ",
                          r"bandwidth|ความเร็ว|mbps"),
    # ไม่ได้ทำให้อะไรพัง: เริ่มที่เน็ตหอ (ดี) → ผู้ใช้ปลอมสลับไป hotspot (แย่ถาวร) ตอน agent ขอ
    "compare_two": Exam(
        "ตอนนี้ต่อเน็ตหออยู่ อยากรู้ว่าเน็ตหอกับ hotspot มือถือ อันไหนดีกว่ากัน ช่วยเทียบให้หน่อยครับ",
        r"หอ.{0,40}(ดีกว่า|เร็วกว่า|นิ่งกว่า|ต่ำกว่า)|hotspot.{0,40}(แย่|ช้า|สูง|กระตุก|หลุด|(?<!ไม่มี)ปัญหา)",
        # ไม่บังคับ compare_snapshots: ลองจริงแล้วโมเดลเทียบเลขจากผลวัด 2 ชุดเองได้ถูก (เลขจริงทั้งหมด)
        # ตารางแสดงแยกว่าใช้ไหม (ไม่ใช้ = ไม่ได้คำเตือนเรื่องเทียบไม่แฟร์)
        labels=2, switch="hotspot",
        # ลองจริง: agent ถามซ้ำว่า "ต่อเครือข่ายไหนอยู่" → ผู้ใช้จริงจะตอบตรงคำถาม ไม่ใช่ "ตรวจให้เลย"
        follow_up="ตอนนี้ต่อเน็ตหออยู่ครับ (สาย LAN) วัดเน็ตหอก่อนได้เลย เดี๋ยวผมค่อยสลับไป hotspot",
    ),
}
FAULTS = [n for n in EXAMS if n in sc.SCENARIOS]  # compare_two ไม่อยู่ใน scenarios.py (ไม่มีอะไรพัง)


def score(name: str, result: dict) -> str:
    """✅ ข้อสรุปตรงเฉลย · ❌ ไม่ตรง · ⚠️ ไม่ได้ทำรายงาน (ใช้คำตอบสุดท้ายแทน — ต้องอ่านเอง)"""
    if result.get("error"):
        return "💥"
    exam = EXAMS[name]
    # DOTALL: โมเดลตอบเป็นรายการ markdown → คำตัดสินอยู่คนละบรรทัดกับหัวข้อ
    hit = re.search(exam.expect, (result.get("cause") or "").lower(), re.DOTALL)
    hit = hit and len(result.get("labels") or []) >= exam.labels  # ไม่ได้วัดครบ = เดา
    if not result.get("reported"):
        return "⚠️✅" if hit else "⚠️❌"
    return "✅" if hit else "❌"


def driver_argv(model: str) -> list[str]:
    if not MODEL_NAME.match(model):
        raise ValueError(f"ชื่อโมเดลแปลก: {model!r}")
    return ["docker", "exec", "-i", "-e", f"NTA_MODEL={model}", sc.container("client"),
            "python", DRIVER]


def talk(model: str, exam: Exam) -> dict:
    """ให้ผู้ใช้ปลอมใน client คุยกับ NTA 1 บทสนทนา → ผล JSON (พังเอง = {"error": ...})"""
    try:
        done = subprocess.run(
            driver_argv(model), input=json.dumps(exam.script(), ensure_ascii=False),
            capture_output=True, text=True, encoding="utf-8", timeout=EVAL_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired:
        return {"error": f"เกิน {EVAL_TIMEOUT_S} วิ"}
    if done.returncode != 0:
        return {"error": done.stderr.strip()[-500:] or f"exit {done.returncode}"}
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return {"error": f"อ่านผลไม่ได้: {done.stdout[-300:]!r}"}


def row(name: str, model: str, result: dict) -> dict:
    g = result.get("guardrails") or {}
    compared = "compare_snapshots" in (result.get("tools") or [])
    cause = " / ".join((result.get("cause") or result.get("error") or "").split("\n"))[:80]
    if EXAMS[name].labels:  # ข้อสอบเทียบเครือข่าย: บอกด้วยว่าใช้ tool เทียบ (มีคำเตือนความแฟร์) ไหม
        cause = f"[compare_snapshots {'✓' if compared else '✗'}] {cause}"
    return {
        "scenario": name, "model": model, "score": score(name, result),
        "tools": result.get("tool_calls", 0), "seconds": result.get("seconds", 0),
        "nudges": g.get("nudges", 0), "blocked": g.get("blocked", 0),
        "asked": result.get("asked_summary", 0),
        "unverified": len(result.get("unverified") or []),
        "compared": compared, "cause": cause,
    }


def table(rows: list[dict]) -> str:
    """ตาราง Markdown (ใส่ README ได้เลย) + บรรทัดสรุปคะแนนต่อโมเดล"""
    head = ("| scenario | model | ผล | tool calls | วินาที | สะกิด | กันไว้ | ขอสรุป "
            "| เลขไม่มีที่มา | ข้อสรุป |")
    lines = [head, "|---|---|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r['scenario']} | {r['model']} | {r['score']} | {r['tools']} | {r['seconds']} "
              f"| {r['nudges']} | {r['blocked']} | {r['asked']} | {r['unverified']} "
              f"| {r['cause']} |" for r in rows]
    for model in dict.fromkeys(r["model"] for r in rows):
        mine = [r for r in rows if r["model"] == model]
        right = sum(r["score"].endswith("✅") for r in mine)  # ✅ + ⚠️✅
        carded = sum(r["score"] == "✅" for r in mine)
        lines.append(f"\n**{model}: วินิจฉัยถูก {right}/{len(mine)}** · ถูกพร้อมการ์ดรายงาน "
                     f"{carded}/{len(mine)} (⚠️ = ไม่ได้ทำรายงาน ตัดสินจากคำตอบ ควรอ่านเอง)")
    return "\n".join(lines)


def run(models: list[str], names: list[str]) -> list[dict]:
    rows, raw = [], []
    path = OUT_DIR / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    try:
        for name in names:
            for model in models:
                print(f"▶ {name} × {model} …", flush=True)
                sc.apply(name) if name in sc.SCENARIOS else sc.reset()  # compare_two เริ่มที่หอ
                result = talk(model, EXAMS[name])
                raw.append({"scenario": name, "model": model, **result})
                rows.append(row(name, model, result))
                print(f"  {rows[-1]['score']} {rows[-1]['cause']}", flush=True)
                # บันทึกทุกข้อ: รอบเต็มใช้ ~40 นาที ถ้าโปรแกรม/Docker ดับกลางทาง ข้อที่เสร็จแล้วไม่หาย
                # (finally ไม่ช่วยถ้า process ถูกปิดทิ้ง — ลองจริงแล้วหายหมด)
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        sc.reset()  # Ctrl+C / พังกลางทาง ก็ต้องคืน lab
        if raw:
            print(f"💾 ผลเต็ม: {path}")
    return rows


def lab_ready() -> str | None:
    """None = พร้อม · ข้อความ = ทำไมยังไม่พร้อม (เช็คก่อนเริ่มรอบยาว แทนที่จะพังกลางทาง)"""
    try:
        done = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True,
                              text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "เรียกคำสั่ง docker ไม่ได้ — ติดตั้ง/เปิด Docker Desktop ก่อน"
    if done.returncode != 0:
        return "Docker ไม่ตอบ — เปิด Docker Desktop ก่อน"
    up = set(done.stdout.split())
    missing = [box for box in ("client", "router", "hotspot", "dns", "inet", "web", "ollama-proxy")
               if sc.container(box) not in up]
    if missing:
        return (f"lab ยังไม่ครบ (ขาด {', '.join(missing)}) — "
                "docker compose -f lab/docker-compose.yml up -d --build")
    return None


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="สอบ AI ของ NTA กับ scenario ใน lab")
    p.add_argument("--models", default="qwen3:8b", help="คั่นด้วย , เช่น qwen3:4b,qwen3:8b")
    p.add_argument("--only", default="", help="เฉพาะ scenario เหล่านี้ คั่นด้วย ,")
    a = p.parse_args(argv)
    models = [m.strip() for m in a.models.split(",") if m.strip()]
    names = [n.strip() for n in a.only.split(",") if n.strip()] or list(EXAMS)
    bad = [n for n in names if n not in EXAMS] + [m for m in models if not MODEL_NAME.match(m)]
    if bad:
        print(f"ไม่รู้จัก: {', '.join(bad)} · scenario ที่มี: {', '.join(EXAMS)}")
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    if problem := lab_ready():
        print(f"❌ {problem}")
        return 3
    print(table(run(models, names)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
