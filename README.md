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
ตัดสินโดยอ่านคำตอบเองทุกข้อ (regex อัตโนมัติให้ 9/13 แต่หลงคำในคำแนะนำ 2 ข้อ และพลาดสำนวน 1 ข้อ — แก้แล้ว)

| scenario | ถูกไหม | tool ที่ AI เรียก | วินาที | AI สรุปว่า |
|---|---|---|---|---|
| dns_down | ✅ | ping, dns | 64 | DNS ของบ้านหาชื่อไม่เจอ แต่ 1.1.1.1 หาเจอ |
| wrong_dns | ❌ | ping | 52 | ping ไม่ได้ → เดาว่า server ล่ม/firewall (ไม่ได้เทียบ IP จาก DNS) |
| port_blocked | ❌ | ping, dns | 69 | "ปัญหาที่เครื่อง/เบราว์เซอร์ของคุณ" (ไม่ได้ลอง tcp_port_check) |
| web_500 | ❌ | ping, dns | 65 | เดากว้างๆ (ไม่ได้เรียก http_check จึงไม่เห็น 500) |
| no_gateway | ✅ | interfaces, gateway | 78 | ไม่มี default gateway |
| udp_blocked | ❌ | — | 59 | "NAT แบบ Moderate" ทั้งที่ไม่ได้วัด NAT (แต่งผล) |
| lan_jitter | ✅ | test suite | 121 | ช่วง A (ในบ้าน) 24 ms + jitter |
| isp_slow | ✅ | ping, dns ฯลฯ | 108 | ISP ช้า (ปิง 150 ms) |
| far_server | ✅ | dns, ping, test suite | 89 | ช่วง C (ปลายทาง) 200 ms |
| slow_dns | ✅ | ping, dns ฯลฯ | 77 | DNS ช้า 1601 ms |
| bufferbloat | ❌ | test suite | 108 | "LAN แย่งแบนด์วิธ" (ไม่ได้เรียก bufferbloat_test) |
| low_bandwidth | ✅ | test suite | 105 | ความเร็ว 1.8 Mbps |
| compare_two | ✅ | test suite ×2 | 107 | เน็ตหอดีกว่า hotspot (0.1 vs 29.8 ms) — แต่ไม่ได้ใช้ compare_snapshots |

**สรุป: AI ถูก 7/12 + compare_two ✅** — ยังไม่ถึงเป้า 10/12 · ทำการ์ดรายงาน (show_report) **0/13**
จุดอ่อนหลัก: ข้อที่ผิด 4 จาก 5 ข้อ = AI หยุดวัดเร็วเกินไป (ping + DNS แล้วเดา) ไม่เรียก tool ที่ตรงอาการ ทั้งที่ rule engine ตอบถูกหมด
