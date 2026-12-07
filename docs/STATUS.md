# สถานะโปรเจค NTA — ทำถึงไหนแล้ว

> **อัปเดตล่าสุด:** 2026-12-07 · จบ Phase 8 (CI + README อังกฤษ + resume bullets) · เทส 1149 ผ่าน · ruff ผ่าน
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
| 6 | Network Lab + Eval | ✅ ปิดแล้ว (2026-12-07) | AI ถูก 7 → 9 → 8 → **10**/12 (เป้า ≥ 10) + compare_two ✅ |
| 7 | Web Chat UI (`nta web`) | ✅ ปิดแล้ว (2026-12-07) | ลองบนเน็ตจริงสลับ Wi-Fi เอง (Matcha) |
| 8 | Polish (README, CI, resume) | ✅ ปิดแล้ว (2026-12-07) | CI ยังไม่เคยรันบน GitHub (ยังไม่ push) · GIF demo (Matcha อัด) |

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

- **Conversation eval** (`lab/run_eval.py` บนเครื่องเรา → `lab/eval_driver.py` ใน client): ผู้ใช้ปลอมคุยกับ ChatSession จริง + Ollama · ให้คะแนนจากข้อสรุป · เก็บบทสนทนาเต็มใน `data/eval/` (บันทึกทุกข้อทันที + เช็ค lab ก่อนเริ่ม)
- **compare_two:** gateway ตัวที่ 2 `hotspot` (192.168.50.2, NAT ของตัวเอง, netem delay/jitter/loss ถาวร) · สลับ = เปลี่ยน default gateway ของ client (`lab/scenarios.py switch hotspot|home`, reset = กลับหอ)
- **ผลรอบแรก qwen3:8b (อ่านเองทุกข้อ, ตารางเต็มใน README): AI ถูก 7/12 + compare_two ✅ · show_report 0/13**
  - ✅ dns_down, no_gateway, lan_jitter, isp_slow, far_server, slow_dns, low_bandwidth
  - ❌ wrong_dns, port_blocked, web_500 (ping + DNS แล้วเดา ไม่เรียก tcp_port_check / http_check) · udp_blocked (ไม่วัด NAT แต่ตอบ "Moderate") · bufferbloat (ไม่เรียก bufferbloat_test)
  - ข้อละ 52–121 วิ · regex อัตโนมัติให้ 9/13 (ผ่านผิด 2: คำว่า firewall/UDP อยู่ในคำแนะนำหรือคำถาม · ตกผิด 1: compare_two แก้แล้ว) → ตัวเลข regex ใช้ดูคร่าวๆ ต้องอ่านเองเสมอ

## Phase 6 — รอบ eval และสิ่งที่ยกไปทำทีหลัง
- **รอบ 2 (Matcha เลือก "ปรับ agent แล้วรันใหม่"): 9/12 + compare_two ✅ · การ์ด 9/13** — ตาราง 2 รอบใน README
  - แก้: เปิดกลุ่ม tool ตามคำบอกอาการ (`SYMPTOM_GROUPS`) · prompt ห้ามสรุปจาก ping+DNS อย่างเดียว / bufferbloat_test / ห้ามบอก NAT ที่ไม่ได้วัด · วัด ≥ 2 tool แต่ตอบข้อความเฉยๆ → สะกิดให้ทำการ์ด 1 ครั้ง
  - ✅ ขึ้น: port_blocked, web_500, udp_blocked, bufferbloat · ◐ wrong_dns (เจอ IP ที่ต่อไม่ได้ แต่ไม่ฟันธงว่า DNS ผิด)
  - ❌ ถอย: lan_jitter ("เกม" เปิดกลุ่ม nat → ตรวจ NAT แล้วบอกเน็ตปกติ ไม่ได้แยกช่วง) · low_bandwidth (ข้อความ "ถึงเพดาน data" ของ bandwidth_test ถูกอ่านเป็น data cap ของ ISP)

- **รอบ 3 (Matcha เลือก "แก้ 2 ข้อแล้วรันใหม่"): 8/12 + compare_two ✅ · การ์ด 7/13**
  - แก้: "เกม" อย่างเดียวไม่เปิดกลุ่ม nat (เปิดเฉพาะต่อไม่ติด/voice/UDP) + prompt "เกมแลค = แยกช่วงก่อน NAT ไม่ทำให้แลค" · ข้อความเพดาน data บอกทิศ + "เพดานของ NTA ไม่ใช่ ISP"
  - 2 จุดที่แก้ได้ผล (low_bandwidth ✅, lan_jitter ไม่ไปตรวจ NAT แล้ว แต่ถามชื่อเกมแทนวัด) · แต่ port_blocked / bufferbloat / isp_slow ตกทั้งที่ไม่ได้แตะ → **ผลแกว่ง ±2 ข้อต่อรอบ** · รัน 1 รอบแยก 8 / 9 / 10 ไม่ออก

- **รอบ 4 (Matcha เลือก "ใช้ rule engine เป็น tool"): 10/12 + compare_two ✅ · การ์ด 12/13 → ถึงเป้า**
  - tool `diagnose(kind=connect|slow)` = ชุด nta check / nta perf + rule engine · session รันให้เอง 1 ครั้งต่อแชทเมื่อผู้ใช้เล่าอาการ (ขอวัดเฉยๆ / ถามความรู้ = ไม่รัน) · prompt: ตอบและทำการ์ดตามต้นเหตุ ❌ ของ engine ห้ามเดาค้าน
  - ❌ bufferbloat (ถามยืนยันเป็นข้อความ ไม่เรียก bufferbloat_test) · ❌ low_bandwidth (ไม่วัดความเร็ว) — ทั้งคู่เป็น tool ⚠️ ที่ diagnose ไม่รันให้
  - ตำหนิที่เจอ: slow_dns ตอบภาษาอังกฤษ · dns_down เสนอ "NTA เปลี่ยน DNS ให้อัตโนมัติ" (ทำไม่ได้ และไม่ควร — กฎข้อ 4) · เรียก 1.1.1.1 ว่า Google DNS อีก · lan_jitter ไม่ทำการ์ด
- **เจอระหว่างทาง: context จริงของ Ollama = 4096** (`ollama ps`) แต่ NTA ตั้ง 8192 · prompt + เมนู core ≈ 2,500 token → ผล tool อีกหลายตัวก็เกิน แล้ว Ollama ตัดข้อความเก่าสุด (system prompt) ทิ้งเงียบๆ · ทุกรอบรันที่ 4096 เหมือนกัน (เทียบกันได้) · แก้ตัวประมาณ token ของเมนู tool แล้ว (วัดจริง ~4.5 ตัวอักษร/token)

- **Matcha เลือกปิด Phase 6 ตามผลรอบ 4** (รันรอบเดียว ไม่ได้รันยืนยัน)
1. **ยกไปทำทีหลัง (ไม่บังคับ):**
   - รัน eval ซ้ำหลายรอบดู % ถูกต่อข้อ (~40 นาที/รอบ)
   - ทดลอง context 8192 (`OLLAMA_CONTEXT_LENGTH` เป็นการตั้งค่าเครื่องของ Matcha) แล้วรัน eval เทียบ
   - ให้ AI เรียก tool ⚠️ จริงแทนถามเป็นข้อความ (bufferbloat / low_bandwidth)
2. (ถ้าอยาก) เทียบ qwen3:4b — ต้องดาวน์โหลดโมเดลก่อน (ถาม Matcha)

## Phase 7 — ทำไปแล้ว
- `nta web` → http://127.0.0.1:8765 (ไม่มีตัวเลือก `--host` โดยตั้งใจ) · 1 แท็บ = 1 ห้องแชท = 1 ChatSession
- `web/bridge.py`: ChatSession เดิม (ทำงานแบบรอ) รันใน thread · callback → event JSON ลงคิวของ turn นั้น · ปุ่ม ⚠️ รอคำตอบ 2 นาที ไม่ตอบ = ไม่รัน
- `web/app.py` (FastAPI): ส่งข้อความ = POST แล้วตอบเป็นสตรีม SSE จนถึง "idle" · ด่าน: ผูก 127.0.0.1 → Host ต้องเป็น 127.0.0.1/localhost (DNS rebinding) → POST ต้องมาจาก Origin เดียวกัน (CSRF) · CSP ห้ามสคริปต์ในหน้า + ห้ามใส่ใน iframe (clickjacking) · ข้อความทุกอย่างใส่ด้วย textContent (XSS) · `Cache-Control: no-cache`
- หน้า `/history` (เปิดแท็บใหม่จากหัวแชท): กราฟ monitor (SVG วาดเอง: median, p95, เส้นเกณฑ์ช้า, แถบแดง = รอบที่ล่ม) + ตารางรายชั่วโมง + รายการ snapshot กดดูผลแต่ละ tool · API เป็น GET อย่างเดียว ไม่ส่ง raw
- `lab/web_tunnel.py`: ท่อ 127.0.0.1:8775 → `docker exec client socat` → nta web ใน client (แบบ ssh -L) — เปิดเว็บใน lab ได้โดยไม่ต้องให้ nta web ฟังนอก 127.0.0.1
- **Demo หอ vs hotspot ใน lab ผ่าน:** list_snapshots → ถามว่าต่อเน็ตไหน → วัด `dorm` → โค้ดกันไม่ให้วัด hotspot ก่อนผู้ใช้สลับ (⏭️) → สลับ (`scenarios.py switch hotspot`) → "พร้อม" → วัด hotspot → compare_snapshots → สรุปว่าหอดีกว่า (A 0.06 vs 36.5 ms · B 0.09 vs 67.2 ms — lab ตั้งให้ hotspot แย่) · `/history` เห็น snapshot ทั้งสอง
- ตำหนิใน demo: โมเดลเรียก compare_snapshots ไม่ใส่ argument → 💥 `TypeError` ดิบโผล่ในแชท (แล้วแก้เองได้) — **แก้แล้ว:** เช็คช่อง `required` ของเมนูก่อนเรียก tool ขาด = บอกโมเดลว่าขาดอะไร + แชทโชว์ "โมเดลส่งค่าไม่ครบ: ขาด …" · บอกว่า DNS ของ hotspot "เร็วสุด 0 ms" (ใน lab DNS อยู่ใน LAN ไม่ผ่าน hotspot) · แนะนำเปลี่ยน channel Wi-Fi ให้ hotspot และพูดถึง tcpdump (ไม่ใช่ tool ของ NTA) · ไม่ทำการ์ดรายงาน

## Phase 8 — ทำไปแล้ว
- `.github/workflows/ci.yml`: ruff + pytest บน Ubuntu (Python 3.11, 3.12) + Windows (3.12) · token อ่านอย่างเดียว · ลองก่อนแล้วบน container `python:3.11-slim` เปล่าๆ: ผ่าน 1149
- README.md เป็นภาษาอังกฤษ (หน้าร้านของ portfolio) · ฉบับไทยย้ายไป README.th.md (ตารางผล eval ละเอียดอยู่ที่นั่น)
- resume bullets ใน plan.md Section 12 ใช้ตัวเลขจริง (25 tools, 7→10/12, rule engine 12/12, 1,149 เทส) และแก้ที่ร่างเดิมเขียนเกินจริง (BM25 → keyword search, 13 → 12 scenario)

## งานที่ Matcha ต้องทำเอง (ตั้งค่าเครื่อง / ลองบนเน็ตจริง)
- push ขึ้น GitHub แล้วดูว่า CI เขียวจริง (badge ใน README) · อัด GIF demo ของ `nta web` (เช่น ScreenToGif) แล้วใส่ใน README
- ตั้ง `OLLAMA_CONTEXT_LENGTH=8192` แล้วเปิด Ollama ใหม่ — ตอนลองใน lab NTA เตือนว่า Ollama ให้ context จริงแค่ 4096 (หรือตั้ง `NTA_CONTEXT_LENGTH=4096` ให้ตรง)
- ปิดเงื่อนไข Phase 4: เทียบหอ vs hotspot จริง + monitor ข้ามคืน
- การทดลอง Phase 1B และคุยตอนถอดสาย (Phase 3)
- ตรวจหน้า kb บางหน้า (Phase 5)
- ตอบคำถามทบทวน 2 ข้อล่าสุด (bufferbloat vs ความเร็ว · ทำไมตอนอัปปิงพุ่งด้วย)

## Backlog เล็กๆ (เจอแล้ว ยังไม่แก้)
- จาก Phase 7: run_test_suite ใน lab วัด tcp_latency ที่ port 443 ของ gameserver (ฟัง 7777) → ❌ ทุกครั้ง
- dns_benchmark: ถ้า DNS ตอบ NXDOMAIN ทุกชื่อ จะสรุปว่า "ถาม DNS ไม่ได้เลย / UDP 53 ถูกบล็อก" ทั้งที่ DNS ตอบอยู่
- `nta check --summary` แสดงข้อสรุปแทนตาราง (ตั้งใจออกแบบ ไม่ใช่บั๊ก — จดไว้กันสงสัยซ้ำ)
- ช่วง C วัดด้วย ping → server ที่ไม่ตอบ ping (เช่น gameserver) วัดช่วง C ไม่ได้ ต้องใช้ tcp_latency (ดูว่า AI รู้จักสลับไหมใน run_eval)
- จาก Phase 3: โมเดลบางครั้งข้าม report_plan · กรอบการ์ด Rich เบี้ยวกับภาษาไทย
- จาก eval: AI ไม่เคยเรียก show_report และเว้น likely_cause ว่าง · ถามซ้ำว่า "ต่อเครือข่ายไหน" ทั้งที่บอกแล้ว · เรียก 1.1.1.1 ว่า "DNS ของ Google" (จริงคือ Cloudflare) · บอกว่า DNS อยู่ที่ .1 (จริง .53) — fact-check จับไม่ได้เพราะเลขมีจริงแต่ใส่ผิดที่ · แนะนำเปลี่ยน DNS แม้ต้นเหตุคือ latency
- run_eval ให้คะแนนจากคำตอบทั้งก้อน (รวมคำแนะนำ) → regex หลงคำ · ถ้า AI ทำ show_report สม่ำเสมอ ควรให้คะแนนจาก likely_cause อย่างเดียว

## Git
- branch `main` · remote `origin` (GitHub) · **มี commit ที่ยังไม่ push** (ตั้งแต่ Phase 5 ปิด) — push เฉพาะตอน Matcha สั่ง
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
เว็บแชท (บนเครื่องเรา) / เว็บแชทใน lab ผ่านท่อ:
```powershell
.\.venv\Scripts\nta.exe web
docker exec -d nta-lab-client-1 nta web --no-open
.\.venv\Scripts\python.exe lab/web_tunnel.py
```
(แบบ lab เปิด http://127.0.0.1:8775 · ปิด nta web ใน lab ด้วย `docker restart nta-lab-client-1`)

ลอง scenario:
```powershell
.\.venv\Scripts\python.exe lab/scenarios.py list
.\.venv\Scripts\python.exe lab/scenarios.py apply dns_down
docker exec nta-lab-client-1 nta check web.lab.test --summary
.\.venv\Scripts\python.exe lab/scenarios.py reset
```
