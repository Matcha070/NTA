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

- **รอบ 1** = agent เดิม · **รอบ 2** = เปิดกลุ่ม tool ตามคำบอกอาการ + prompt "ห้ามสรุปจาก ping+DNS อย่างเดียว" + สะกิดให้ทำการ์ดเมื่อวัดแล้ว · **รอบ 3** = + "เกม" อย่างเดียวไม่เปิด NAT + ข้อความเพดาน data ของ bandwidth_test ชัดขึ้น

| scenario | รอบ 1 | รอบ 2 | รอบ 3 | หมายเหตุ |
|---|---|---|---|---|
| dns_down | ✅ | ✅ | ✅ | DNS ของบ้าน timeout แต่ 1.1.1.1 หาเจอ |
| wrong_dns | ❌ | ◐ | ✅ | รอบ 3: DNS ของบ้านให้ .99 (ต่อไม่ได้) · 1.1.1.1 ให้ .80 (ต่อได้) |
| port_blocked | ❌ | ✅ | ❌ | รอบ 2 เรียก tcp_port_check → port 80/443 timeout · รอบ 3 ไม่เรียก แล้วเดา |
| web_500 | ❌ | ✅ | ✅ | http_check: HTTP 500 = ปัญหาที่เซิร์ฟเวอร์ |
| no_gateway | ✅ | ✅ | ✅ | ไม่มี default gateway |
| udp_blocked | ❌ | ✅ | ✅ | stun_nat_check: UDP ถูกบล็อก |
| lan_jitter | ✅ | ❌ | ❌ | รอบ 2 ไปตรวจ NAT · รอบ 3 ไม่ตรวจ NAT แล้ว แต่ถามชื่อเกมแทนการวัด |
| isp_slow | ✅ | ✅ | ❌ | รอบ 3 ไม่ได้วัดปิงเลย แต่เดาว่า "ช่วง router–เน็ต" |
| far_server | ✅ | ✅ | ✅ | ช่วง C ~200 ms |
| slow_dns | ✅ | ✅ | ✅ | DNS ของเครื่อง ~1600 ms vs 1.1.1.1 |
| bufferbloat | ❌ | ✅ | ❌ | รอบ 2 bufferbloat_test +606 ms · รอบ 3 ไม่เรียก |
| low_bandwidth | ✅ | ❌ | ✅ | รอบ 3: 1.8 Mbps ถูก ไม่อ่านเพดาน data เป็นของ ISP แล้ว (แต่เดาว่า Wi-Fi อ่อน) |
| compare_two | ✅ | ✅ | ✅ | หอดีกว่า hotspot ทุกรอบ (ไม่เคยใช้ compare_snapshots) |
| **ถูก (12 ข้อ)** | **7** | **9** (+ ครึ่ง) | **8** | เป้า ≥ 10 |
| ทำการ์ดรายงาน | 0/13 | 9/13 | 7/13 | |

**สรุป:** ทุกรอบ AI ทำได้แค่ 7–9/12 ยังไม่ถึงเป้า ขณะที่ rule engine ทำได้ 12/12 · ผลแกว่งเองระหว่างรอบ ±2 ข้อ (port_blocked, bufferbloat, isp_slow ตกในรอบ 3 ทั้งที่ไม่ได้แก้ส่วนนั้น) → ข้อ "เคยถูก" ไม่ได้แปลว่า "ถูกเสมอ" · ข้อผิดเกือบทั้งหมด = AI ไม่เรียก tool ที่ตรงอาการ แล้วเดาเอา
