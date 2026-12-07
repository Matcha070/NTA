"""bridge — ต่อ ChatSession เข้ากับหน้าเว็บ (Phase 7)

ปัญหา: ChatSession ทำงานแบบ "รอทีละขั้น" (เรียก Ollama / tool แล้วรอ) และถามยืนยัน tool ⚠️ ด้วยฟังก์ชัน
ที่หยุดรอคำตอบ (CLI = input) · แต่เว็บต้องส่งความคืบหน้าให้เบราว์เซอร์ทันที และคำตอบ y/n มาจากปุ่ม
ซึ่งเป็นอีก request หนึ่ง

ทางแก้: รัน 1 turn ใน thread แยก → callback ทุกตัวกลายเป็น event (dict ที่เป็น JSON ได้) ใส่คิว
→ หน้าเว็บอ่านคิวผ่าน SSE (เหมือนวิทยุถ่ายทอดสด)
- ถาม ⚠️: ส่ง event "confirm" แล้วรอปุ่มผ่าน answer_confirm() · ไม่มีใครตอบใน CONFIRM_TIMEOUT_S
  = ไม่ยอม (กฎข้อ 7: ถามก่อนทุกครั้ง, ไม่มีคนตอบ = ไม่รัน)
- 1 ห้องแชท = 1 turn ในเวลาเดียว · ส่งซ้อนระหว่างทำงาน = ปฏิเสธ (ไม่ต่อคิว ไม่ให้ 2 turn ชนกัน)
- ผลดิบของ tool (data) ไม่ส่งไปหน้าเว็บ: ยาว และหน้าเว็บใช้แค่ status + summary
"""

import json
import queue
import threading

CONFIRM_TIMEOUT_S = 120


def _jsonable(obj: dict) -> dict:
    """แปลงให้เป็น JSON ได้แน่นอน (ค่าแปลกๆ เช่น datetime → ข้อความ)"""
    return json.loads(json.dumps(obj, ensure_ascii=False, default=str))


class WebChat:
    """1 แท็บเบราว์เซอร์ = 1 WebChat = 1 ChatSession (ประวัติแชทแยกกัน)"""

    def __init__(self, session, confirm_timeout: float = CONFIRM_TIMEOUT_S):
        self.session = session
        self.events: queue.Queue[dict] = queue.Queue()
        self.confirm_timeout = confirm_timeout
        self._turn = threading.Lock()  # ถืออยู่ = กำลังทำ turn
        self._waiting = False  # มีคำถาม ⚠️ ค้างรอปุ่มอยู่
        self._replied = threading.Event()
        self._reply = "n"

        session.ask_confirm = self._ask_confirm
        session.on_tool = lambda name, args: self._emit("tool", name=name, args=args)
        session.on_tool_done = lambda e: self._emit(
            "tool_done", name=e["name"], args=e["args"], status=e["status"], summary=e["summary"])
        session.on_plan = lambda plan, revised: self._emit(
            "plan", plan=plan.model_dump(), revised=revised)
        session.on_report = lambda report: self._emit("report", report=report.model_dump())

    @property
    def busy(self) -> bool:
        return self._turn.locked()

    def send(self, text: str) -> bool:
        """เริ่ม 1 turn ใน thread แยก · กำลังทำ turn อื่นอยู่ = False"""
        if not self._turn.acquire(blocking=False):
            return False
        # คิวใหม่ทุก turn: event ที่ไม่มีใครอ่าน (ปิดแท็บกลางทาง) ไม่ปนมา และ idle ของ turn ก่อน
        # (ส่งหลังปล่อย lock) ลงคิวเก่าของมันเอง ไม่หลุดเข้าคิวนี้
        self.events = queue.Queue()
        threading.Thread(target=self._run, args=(text, self.events), daemon=True).start()
        return True

    def answer_confirm(self, yes: bool) -> bool:
        """คำตอบจากปุ่มในหน้าเว็บ · ไม่มีคำถามค้าง / ตอบไปแล้ว = False (กันกดซ้ำหรือกดย้อนหลัง)"""
        if not self._waiting or self._replied.is_set():
            return False
        self._reply = "y" if yes else "n"
        self._replied.set()
        return True

    def _emit(self, kind: str, **fields) -> None:
        self.events.put(_jsonable({"kind": kind, **fields}))

    def _run(self, text: str, events: queue.Queue) -> None:
        try:
            self._emit("user", text=text)
            self._emit("answer", text=self.session.ask(text))
        except Exception as e:  # noqa: BLE001 — พังแบบไหนก็ต้องจบ turn ให้หน้าเว็บรู้ ไม่ค้าง
            self._emit("error", text=f"{type(e).__name__}: {e}")
        finally:
            self._turn.release()  # ปล่อยก่อนส่ง idle → หน้าเว็บเห็น idle แล้วส่งต่อได้ทันที
            events.put({"kind": "idle"})  # คิวของ turn นี้ (self.events อาจเป็นของ turn ใหม่แล้ว)

    def _ask_confirm(self, prompt: str) -> str:
        """แทน input(): ส่งคำถามไปหน้าเว็บแล้วรอปุ่ม · หมดเวลา = "n" """
        self._replied.clear()
        self._reply = "n"
        self._waiting = True
        self._emit("confirm", text=prompt)
        try:
            answered = self._replied.wait(self.confirm_timeout)
        finally:
            self._waiting = False
        if not answered:
            self._emit("confirm_timeout")
            return "n"
        return self._reply
