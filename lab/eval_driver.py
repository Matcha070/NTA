"""lab/eval_driver.py — ผู้ใช้ปลอม: คุยกับ NTA อัตโนมัติ 1 บทสนทนา แล้วพิมพ์ผลเป็น JSON (Phase 6)

รัน "ใน client ของ lab" (tool ต้องวัดจากในวง lab) — lab/run_eval.py บนเครื่องเราเป็นคนสั่ง:
  docker exec -i -e NTA_MODEL=qwen3:8b nta-lab-client-1 python /lab/eval_driver.py < บท.json

บท (JSON ทาง stdin):
  {"say": "ข้อความแรกของผู้ใช้",
   "follow_up": "ข้อความเมื่อ agent ถามกลับโดยยังไม่วัด",   (ไม่ใส่ = ใช้ FOLLOW_UP)
                                     (วัดแล้วแต่ไม่ทำรายงาน → ASK_SUMMARY เสมอ)
   "max_turns": 3,                                          (ไม่ใส่ = MAX_TURNS)
   "switch_to": "192.168.50.2", "switch_say": "สลับแล้วครับ พร้อม"}   (compare_two เท่านั้น)

compare_two: หลัง agent วัดชุดแรก (run_test_suite) แล้วจบ turn → เปลี่ยน default gateway ของ
client เป็น switch_to (= กดเปลี่ยน Wi-Fi) แล้วพิมพ์ switch_say · สลับครั้งเดียว

- tool ⚠️ ตอบ y ให้เอง: ใน lab data วิ่งแค่ระหว่าง container ไม่ออกเน็ตจริง
- จบเมื่อ agent แสดงรายงาน (show_report) หรือครบ max_turns
- ไม่แก้ ChatSession: นับ guardrail จากประวัติข้อความ (ดู guardrail_counts)
"""

import ipaddress
import json
import subprocess
import sys
import time

from nta.agent.session import ChatSession
from nta.settings import load_settings

FOLLOW_UP = "ตรวจให้เลยครับ ผมไม่รู้รายละเอียดมากกว่านี้ ใช้เครื่องนี้เครื่องเดียว"
# วัดแล้วแต่ยังไม่ทำรายงาน → ขอข้อสรุป (ช่วย agent นิดหนึ่ง จึงนับไว้ใน asked_summary)
ASK_SUMMARY = "สรุปให้หน่อยครับว่าต้นเหตุคืออะไร แล้วผมควรทำอะไรต่อ"
MAX_TURNS = 3  # ข้อความของผู้ใช้สูงสุดต่อ 1 scenario (กัน agent ถามกลับไม่จบ)
TURNS_CAP = 5  # เพดานที่บทขอได้ (เผื่อพิมพ์ max_turns ผิดเป็นเลขใหญ่)
# ผล tool ที่ไม่ใช่ผลวัดจริง = guardrail ของ session กันไว้ (ERROR: แบบฟอร์มผิด/ไม่รู้จัก tool,
# Skipped: แต่งชื่อ/เกินเพดาน/ยังไม่สลับเน็ต, Already ran: เรียกซ้ำ, Note: ตัด bandwidth ออก)
GUARD_PREFIXES = ("ERROR", "Skipped", "Already ran", "Note:")


def guardrail_counts(session: ChatSession) -> dict[str, int]:
    """guardrail ช่วยกี่ครั้ง (ทั้งบทสนทนา)

    nudges  = ข้อความสะกิดภายใน (role user ที่ผู้ใช้ไม่ได้พิมพ์): ขอให้ตอบ/เขียนใหม่/สรุปเมื่อครบเพดาน
    blocked = ผล tool ที่ session ส่งกลับแทนการรัน หรือแก้ argument ให้
    """
    typed = sum(1 for e in session.transcript if e["kind"] == "user")
    users = sum(1 for m in session.messages if m["role"] == "user")
    blocked = sum(1 for m in session.messages
                  if m["role"] == "tool" and m["content"].startswith(GUARD_PREFIXES))
    return {"nudges": users - typed, "blocked": blocked}


def set_gateway(ip: str) -> None:
    """เปลี่ยน default gateway ของเครื่องนี้ (client ของ lab) — ต้องเป็นเลข IPv4 จริงเท่านั้น"""
    gw = str(ipaddress.IPv4Address(ip))  # ไม่ใช่ IP = ValueError ก่อนรันอะไร
    subprocess.run(["ip", "route", "replace", "default", "via", gw], check=True, timeout=10)


def run_dialog(session: ChatSession, script: dict, clock=time.perf_counter,
               switcher=set_gateway) -> dict:
    """เล่นบทกับ session → ผลแบบ JSON ได้ (ให้ run_eval.py ให้คะแนน)"""
    follow_up = script.get("follow_up") or FOLLOW_UP
    max_turns = min(int(script.get("max_turns") or MAX_TURNS), TURNS_CAP)
    switch_to, switched_after = script.get("switch_to"), None
    turns = []
    text = script["say"]
    for _ in range(max_turns):
        start = clock()
        answer = session.ask(text)
        s = session.stats
        turns.append({
            "user": text, "answer": answer, "seconds": round(clock() - start, 1),
            "tool_calls": s.tool_calls, "llm_calls": s.llm_calls,
            "unverified": session.unverified, "foreign": session.foreign,
        })
        if session.reported_this_turn:
            break
        if switch_to and switched_after is None and session.measured:
            switcher(switch_to)  # วัดเครือข่ายแรกแล้ว → สลับจริงก่อนตอบ "พร้อม"
            switched_after = len(turns)
            text = script.get("switch_say") or "สลับแล้วครับ พร้อม"
            continue
        # ยังไม่ได้วัดอะไรเลยทั้งแชท (ถามกลับ) → บอกให้ตรวจ · เคยวัดแล้ว → ขอข้อสรุป
        # ยกเว้นบทที่รอสลับเครือข่าย: ยังไม่ได้วัดชุดแรก = ยังไม่มีอะไรให้สรุป → ตอบคำถามต่อ
        measured = any(e["kind"] == "tool" for e in session.transcript)
        waiting_switch = switch_to and switched_after is None
        text = ASK_SUMMARY if measured and not waiting_switch else follow_up
    ran = [e for e in session.transcript if e["kind"] == "tool"]
    report = session.report
    return {
        "model": session.settings.model,
        "turns": turns,
        "reported": report is not None,
        "report": report.text() if report else None,
        # ข้อสรุปจริงๆ = หัวข้อ + ต้นเหตุในรายงาน + คำตอบสุดท้าย — ให้คะแนนจากตรงนี้
        # ไม่ใช้ findings (ไล่ทุกอย่างที่วัด เช่น "DNS ปกติ" จะทำให้ทุกเคสมีคำว่า DNS)
        # คำตอบสุดท้ายต้องนับด้วย: ลองจริงแล้วโมเดลเว้น likely_cause ว่าง แต่เขียนต้นเหตุในคำตอบ
        "cause": "\n".join(x for x in (report and report.title, report and report.likely_cause,
                                       turns[-1]["answer"]) if x),
        "tools": [e["name"] for e in ran if e["status"] != "skipped"],
        "tool_calls": sum(t["tool_calls"] for t in turns),
        "seconds": round(sum(t["seconds"] for t in turns), 1),
        "guardrails": guardrail_counts(session),
        "asked_summary": sum(t["user"] == ASK_SUMMARY for t in turns),
        "switched_after_turn": switched_after,  # None = ไม่ได้สลับ (หรือบทไม่ขอ)
        "labels": list(session.measured),  # label ที่ run_test_suite วัดได้ในแชทนี้
        "unverified": sorted({n for t in turns for n in t["unverified"]}),
    }


def main() -> int:
    script = json.loads(sys.stdin.read())
    session = ChatSession(load_settings(), ask_confirm=lambda prompt: "y")
    result = run_dialog(session, script)
    # ensure_ascii=False = เก็บภาษาไทยอ่านออก · stdout ของ docker exec เป็น UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
