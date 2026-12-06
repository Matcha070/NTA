# สถานะโปรเจค NTA — ทำถึงไหนแล้ว

> **อัปเดตล่าสุด:** 2026-12-07 · commit ล่าสุด `69f6bf8` · เทส 982 ผ่าน · ruff ผ่าน
> ไฟล์นี้ = ภาพรวมสั้นๆ ไว้กลับมาทำต่อ · แผนเต็มอยู่ที่ [plan.md](../plan.md) · ที่เรียนไปอยู่ที่ [learning-log.md](learning-log.md)
> ควรอัปเดตไฟล์นี้ทุกครั้งที่จบ Phase หรือหยุดพักนานๆ

## NTA คืออะไร (1 บรรทัด)
ผู้ช่วยแก้ปัญหาเน็ตที่คุยภาษาไทยได้ — วัดด้วย tool จริง (ping, DNS, traceroute, ช่วง A/B/C, NAT, bufferbloat ฯลฯ) แล้วให้ LLM บนเครื่อง (Ollama, qwen3:8b) อธิบายผล · มี rule engine วินิจฉัยได้โดยไม่ต้องใช้ AI

## ภาพรวมทุก Phase

| Phase | เรื่อง | สถานะ | ที่ยังค้าง |
|---|---|---|---|
| 0 | Setup | ✅ เสร็จ | — |
| 1A | Connectivity tools (`nta check`) | ✅ เสร็จ | — |
| 1B | Performance + NAT tools (`nta perf`) | ✅ เสร็จ | การทดลองของ Matcha: ใกล้/ไกล router, เปิด YouTube 4K ไปด้วย, Wi-Fi vs hotspot |
| 2 | Rule engine (`--summary`) | ✅ เสร็จ | `perf_verdict` ยังมีตรรกะซ้ำกับ `slow_diagnose` |
| 3 | AI chat (`nta chat`) | ✅ เสร็จ | ลองคุยตอนถอดสาย/ปิด Wi-Fi จริง (Matcha) |
| 4 | Snapshot / Compare / Monitor | 🟡 โค้ดเสร็จ | **เงื่อนไขเสร็จยังไม่ผ่าน:** เทียบหอ vs hotspot บนเน็ตจริง · monitor ข้ามคืนแล้วถาม "ช่วงไหนแย่สุด" · คำสั่งหยุด monitor · เช็คว่า SSID เปลี่ยนจริงก่อนวัดชุดที่ 2 |
| 5 | Knowledge base 28 หน้า + `--explain` + `--debug` | ✅ ปิดแล้ว | Matcha ตรวจหน้า kb บางหน้า |
| 6 | Network Lab + Eval | 🔵 **กำลังทำ** | ดูหัวข้อถัดไป |
| 7 | Web Chat UI | ⬜ ยังไม่เริ่ม | — |
| 8 | Polish (README, CI, resume) | ⬜ ยังไม่เริ่ม | — |

## Phase 6 — ทำไปแล้ว
- **Lab ปิดตาย** (`lab/docker-compose.yml`): ไม่ออกเน็ตจริงเพราะ route ที่จัดเอง (router ไม่มี default route)
  - `lan 192.168.50.0/24`: client (.10, มี NTA จริง) · dns ของบ้าน (.53) · ollama-proxy (.5)
  - `wan 198.51.100.0/24` (TEST-NET-2): inet (สวม 1.1.1.1 / 8.8.8.8 / 9.9.9.9 + DNS สาธารณะ + STUN + รับ TCP 443) · web (.80: web.lab.test http/https, หน้าเช็ค captive portal, speed server `speed.lab.test`) · gameserver (.70: echo TCP/UDP 7777, ไม่ตอบ ping)
  - CA ของ lab เอง (`lab/pki/make-certs.sh`) ออกใบเฉพาะชื่อ `*.lab.test` · ทางไป Ollama ผ่าน proxy เฉพาะ port 11434 (Ollama ยังฟังแค่ 127.0.0.1)
- **Scenario 12 ตัว** (`lab/scenarios.py list | apply <ชื่อ> | reset`) — **ตอบถูก 12/12**

  | ถูกด้วย rule engine `--summary` (10) | ถูกด้วย verdict ของ tool (2) |
  |---|---|
  | dns_down · wrong_dns · port_blocked · web_500 · no_gateway · udp_blocked · lan_jitter · isp_slow · far_server · slow_dns | bufferbloat (เกรด F) · low_bandwidth (1.6 Mbps, เกรด B) |

- **บั๊กของ NTA ที่ lab จับได้แล้วแก้แล้ว:**
  - เครื่องสาย LAN อ่าน Wi-Fi ไม่ได้ → เคยแนะนำ "ขยับใกล้ router" (ตอนนี้ = ℹ️ ตรวจไม่ได้)
  - DNS ชี้ IP ผิด → เคยโทษ firewall (ตอนนี้โทษ DNS + ให้คำสั่งยืนยัน)
  - ISP ช้า +150 ms → เคยบอกปกติ (ตอนนี้ช่วง B มีเกณฑ์ของตัวเอง `isp_warn_ms` = 80)
- NTA อ่าน env `NTA_SPEED_URL` (https เท่านั้น ไม่ตั้ง = speed.cloudflare.com) — lab ใช้ speed server ของตัวเอง

## Phase 6 — ยังเหลือ
1. **`lab/run_eval.py`** ← ถัดไป: ให้ AI (qwen3:4b / qwen3:8b) ตอบทีละ scenario ตามสคริปต์บทสนทนา แล้วนับ: ระบุต้นเหตุถูกไหม · จำนวน tool calls · เวลา · guardrail ช่วยกี่ครั้ง · ตัวเลขใน report ตรงผล tool ไหม
   - สิ่งที่เห็นแล้วจากการลอง 1 ครั้ง: ถาม "เข้า web.lab.test ไม่ได้" → AI เรียกแค่ ping + DNS แล้วบอกให้ผู้ใช้รัน tcp_port_check เอง (ควรเรียกเอง)
2. **`compare_two`**: network 2 วง (ดี/แย่) ให้ client สลับได้ เพื่อทดสอบบทสนทนาเทียบเครือข่าย
3. **เงื่อนไขเสร็จ Phase 6:** agent ถูก ≥ 10/12 scenario และทำ compare_two จบ → บันทึกผลใน README

## งานที่ Matcha ต้องทำเอง (ตั้งค่าเครื่อง / ลองบนเน็ตจริง)
- ตั้ง `OLLAMA_CONTEXT_LENGTH=8192` แล้วเปิด Ollama ใหม่ — ตอนลองใน lab NTA เตือนว่า Ollama ให้ context จริงแค่ 4096 (หรือตั้ง `NTA_CONTEXT_LENGTH=4096` ให้ตรง)
- ปิดเงื่อนไข Phase 4: เทียบหอ vs hotspot จริง + monitor ข้ามคืน
- การทดลอง Phase 1B และคุยตอนถอดสาย (Phase 3)
- ตรวจหน้า kb บางหน้า (Phase 5)
- ตอบคำถามทบทวน 2 ข้อล่าสุด (bufferbloat vs ความเร็ว · ทำไมตอนอัปปิงพุ่งด้วย)

## Backlog เล็กๆ (เจอแล้ว ยังไม่แก้)
- ข้อความ "ถึงเพดาน data ก่อนครบเวลา" ของ bandwidth_test ไม่บอกว่าทิศไหน (download / upload)
- dns_benchmark: ถ้า DNS ตอบ NXDOMAIN ทุกชื่อ จะสรุปว่า "ถาม DNS ไม่ได้เลย / UDP 53 ถูกบล็อก" ทั้งที่ DNS ตอบอยู่
- `nta check --summary` แสดงข้อสรุปแทนตาราง (ตั้งใจออกแบบ ไม่ใช่บั๊ก — จดไว้กันสงสัยซ้ำ)
- ช่วง C วัดด้วย ping → server ที่ไม่ตอบ ping (เช่น gameserver) วัดช่วง C ไม่ได้ ต้องใช้ tcp_latency (ดูว่า AI รู้จักสลับไหมใน run_eval)
- จาก Phase 3: โมเดลบางครั้งข้าม report_plan · กรอบการ์ด Rich เบี้ยวกับภาษาไทย

## Git
- branch `main` · remote `origin` (GitHub) · **ยังไม่ push 7 commit** (ตั้งแต่ Phase 5 ปิด ถึง speed server) — push เฉพาะตอน Matcha สั่ง
- ก่อน commit ทุกครั้ง: เทส + ruff + leak check (หา IP/ชื่อเครือข่ายจริงใน diff)

## กลับมาทำต่อ — คำสั่งที่ใช้บ่อย
เทส / lint:
```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
```
เปิด lab (ต้องเปิด Docker Desktop ก่อน) / ปิด lab:
```powershell
docker compose -f lab/docker-compose.yml up -d --build
docker compose -f lab/docker-compose.yml down
```
ลอง scenario:
```powershell
.\.venv\Scripts\python.exe lab/scenarios.py list
.\.venv\Scripts\python.exe lab/scenarios.py apply dns_down
docker exec nta-lab-client-1 nta check web.lab.test --summary
.\.venv\Scripts\python.exe lab/scenarios.py reset
```
