# NTA — Network Troubleshooting Agent

ผู้ช่วยแชทเรื่อง network ที่รันบนเครื่องเราเอง ใช้ local LLM (Ollama) — ฟรี, ข้อมูลไม่ออกนอกเครื่อง, ใช้ได้แม้เน็ตล่ม

> 🚧 กำลังพัฒนา — ดูแผนทั้งหมดใน [plan.md](plan.md)

## เริ่มต้นใช้งาน (Windows / PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
nta --help
```

ต้องมี [Ollama](https://ollama.com) และโมเดล `qwen3:8b` (`ollama pull qwen3:8b`)

## ผลทดสอบใน lab (Phase 6)

lab = เครือข่ายจำลองใน Docker ที่ตั้งใจทำให้พังแบบรู้ต้นเหตุ (`lab/scenarios.py`) แล้วดูว่า NTA ตอบถูกไหม

**Rule engine** (`nta check/perf --summary`, ไม่ใช้ AI): ถูก **12/12**

**AI chat** (`lab/run_eval.py`, qwen3:8b, 2026-12-07): ผู้ใช้ปลอมพิมพ์ปัญหา → ถ้า AI ถามกลับ ตอบว่า "ตรวจให้เลย" · ถ้าวัดแล้วไม่สรุป ขอให้สรุป · สูงสุด 3 ข้อความ
ตัดสินโดยอ่านคำตอบเองทุกข้อ (regex อัตโนมัติใช้ดูคร่าวๆ — หลงคำในคำแนะนำได้)

- **รอบ 1** = agent เดิม · **รอบ 2** = เปิดกลุ่ม tool ตามคำบอกอาการ + prompt "ห้ามสรุปจาก ping+DNS อย่างเดียว" + สะกิดให้ทำการ์ดเมื่อวัดแล้ว

| scenario | รอบ 1 | รอบ 2 | รอบ 2: tool ที่ช่วย / AI สรุปว่า |
|---|---|---|---|
| dns_down | ✅ | ✅ | DNS ของบ้าน timeout แต่ 1.1.1.1 หาเจอ |
| wrong_dns | ❌ | ◐ | เจอว่า IP .99 ต่อไม่ได้ (.80 ได้) แต่ไม่ได้ฟันธงว่า DNS ของบ้านให้ IP ผิด |
| port_blocked | ❌ | ✅ | tcp_port_check: port 80/443 timeout → firewall |
| web_500 | ❌ | ✅ | http_check: HTTP 500 = ปัญหาที่เซิร์ฟเวอร์ |
| no_gateway | ✅ | ✅ | ไม่มี default gateway |
| udp_blocked | ❌ | ✅ | stun_nat_check: UDP ถูกบล็อก (แต่เดาต่อว่า "NAT Strict") |
| lan_jitter | ✅ | ❌ | คำว่า "เกม" เปิดกลุ่ม nat → ไปตรวจ NAT แล้วสรุปว่า "เครือข่ายปกติ" (ไม่ได้แยกช่วง A/B/C) |
| isp_slow | ✅ | ✅ | segment_latency: ช่วง B +149.9 ms |
| far_server | ✅ | ✅ | ช่วง C 200 ms |
| slow_dns | ✅ | ✅ | DNS ของเครื่อง 1602 ms vs 1.1.1.1 1 ms |
| bufferbloat | ❌ | ✅ | bufferbloat_test: ปิงตอนโหลด +606 ms → SQM/QoS |
| low_bandwidth | ✅ | ❌ | อ่านข้อความ "ถึงเพดาน data" ของ NTA เป็น data cap ของ ISP · ไม่บอกความเร็วที่วัดได้ |
| compare_two | ✅ | ✅ | หอ 0.3 ms vs hotspot 73.5 ms (ทั้ง 2 รอบไม่ได้ใช้ compare_snapshots) |
| **ถูก (12 ข้อ)** | **7** | **9** (+ wrong_dns ครึ่ง) | เป้า ≥ 10 |
| ทำการ์ดรายงาน | 0/13 | 9/13 | |
| เวลาต่อข้อ | 52–121 วิ | 46–145 วิ | |

สรุป: tool ที่ตรงอาการทำให้ข้อ "เว็บเข้าไม่ได้" กับ bufferbloat ถูกเกือบหมด แต่ถอยลง 2 ข้อ (lan_jitter: เปิดกลุ่มกว้างไปแล้ว AI หลงทาง · low_bandwidth: ข้อความของ tool กำกวม) — ยังไม่ถึงเป้า 10/12
