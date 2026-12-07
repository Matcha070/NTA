# plan.md — Network Troubleshooting Agent (NTA)

> เอกสารนี้ใช้ส่งต่อให้ Claude (เช่น Claude Code) สร้างโปรเจคทีละขั้น
> ผู้ใช้ (Matcha) **เป็นมือใหม่ด้าน network** — Claude ต้องทำงานแบบ "สอนไปทำไป" ตามกติกาใน **Section 10**

---

## 0. วิธีเริ่ม (สำหรับ Matcha)

1. สร้างโฟลเดอร์ว่าง `network-troubleshooting-agent/` แล้ววาง `plan.md` ไว้ข้างใน
2. ติดตั้ง **Ollama** จาก ollama.com แล้วโหลดโมเดล (ทำครั้งเดียว ใช้เน็ตตอนโหลดเท่านั้น):
   ```
   ollama pull qwen3:8b      # RAM 16 GB ขึ้นไป (แนะนำ)
   ollama pull qwen3:4b      # ถ้า RAM 8 GB หรือ 8b ช้าเกินไป
   ollama run qwen3:8b "สวัสดี"   # ทดสอบว่าตอบได้ (พิมพ์ /bye เพื่อออก)
   ```
   ไม่มีการ์ดจอก็รันได้ แค่ตอบช้ากว่า
3. เปิด Claude Code **บนเครื่องตัวเอง** (ไม่ใช่ cloud sandbox — เพราะ sandbox มักบล็อก `ping`/`traceroute`, ไม่เห็น network จริงของเรา และต่อ Ollama บนเครื่องเราไม่ได้)
4. พิมพ์ prompt แรก:

```
อ่าน plan.md ทั้งไฟล์ แล้วทำตาม Section 10 (กติกาการทำงาน)
เริ่ม Phase 0 ได้เลย อธิบายเป็นภาษาไทยทุกขั้นว่ากำลังทำอะไรและทำไม
```

---

## 1. โปรเจคนี้คืออะไร

**Network Troubleshooting Agent** คือ **ผู้ช่วยแชทเรื่อง network** ที่รันบนเครื่องเราเอง (CLI แบบแชท และเว็บแชทใน Phase หลัง)
ผู้ใช้คุยได้ทุกเรื่องเกี่ยวกับเน็ตเป็นภาษาคน — **ไม่มีการแบ่งกลุ่มปัญหาตายตัว** agent ตัดสินใจเองว่าจะ:

| Agent ทำได้ | ตัวอย่าง |
|---|---|
| 💬 **ตอบคำถามความรู้** (ไม่ต้องรัน tool) | "NAT คืออะไร", "ทำไม 5GHz เร็วกว่าแต่ทะลุกำแพงแย่กว่า" |
| ❓ **ถามกลับ** เมื่อข้อมูลไม่พอ | "เล่นเกมอะไร server ไหน?", "ตอนนี้ต่อเน็ตหอหรือ hotspot อยู่?" |
| 📋 **วางแผนและตรวจเอง** — เลือก tools ที่เหมาะ ปรับแผนตามผล | "ทำไมเน็ตช้าจัง", "เข้า github ไม่ได้" |
| 🔁 **ทำงานหลายขั้นข้ามข้อความ** — ขอให้ผู้ใช้ทำอะไรแล้วรอ | "วัดเน็ตหอเสร็จแล้ว ช่วยสลับไปต่อ hotspot แล้วพิมพ์ 'พร้อม'" |
| 🗂️ **จำผลการวัด** (ในแชทและข้ามวัน) แล้ว **เทียบ** | "เทียบเน็ตหอกับเน็ตมือถือ", "วันนี้แย่กว่าเมื่อวานไหม" |
| ⏱️ **ติดตามเป็นช่วงเวลา** | "เน็ตหอแย่ตอนไหนบ้าง วัดทั้งคืนให้หน่อย" |
| 🧾 **สรุปรายงาน** | "สรุปผลให้หน่อย จะเอาไปแจ้งนิติหอ" |
| 🧑‍🏫 **อธิบายแบบมือใหม่** ทุกขั้น (`--explain`) | ตรวจอะไร ทำไม ผลแปลว่าอะไร |

### ตัวอย่างบทสนทนา (ตัวเลขสมมติ)
```
คุณ:   ทำไมใช้เน็ตหอเล่นเกมแล้วกากกว่าใช้ hotspot มือถือ
Agent: ขอถาม 2 ข้อก่อนครับ: เล่นเกมอะไร/server ไหน และตอนนี้ต่อเน็ตหออยู่ใช่ไหม?
คุณ:   Valorant server สิงคโปร์ ต่อหออยู่
Agent: 📋 แผน: 1) วัดชุดมาตรฐานบนเน็ตหอ  2) ให้คุณสลับไป hotspot แล้ววัดชุดเดียวกัน  3) เทียบผล
       ⚙️ run_test_suite(label="หอ") ... เสร็จ
       ช่วยสลับไปต่อ hotspot แล้วพิมพ์ "พร้อม" ครับ (นั่งที่เดิมนะ จะได้เทียบกันแฟร์ๆ)
คุณ:   พร้อม
Agent: ⚙️ run_test_suite(label="hotspot") → compare_snapshots("หอ", "hotspot")
       สรุป: ping ตอนว่างใกล้กัน (หอ 38ms / hotspot 52ms) แต่เน็ตหอ
       • jitter 25ms vs 6ms และ packet loss 3% → เกมกระตุก/วาร์ป
       • ping ไป router หอก็กระตุกแล้ว → ปัญหาเริ่มตั้งแต่ Wi-Fi หอ (สัญญาณ -74 dBm, ย่าน 2.4GHz)
       • NAT แบบ Symmetric → จับคู่/voice chat อาจมีปัญหา
       แนะนำ: ใช้สาย LAN ถ้าห้องมีช่อง, เปลี่ยนไป 5GHz ถ้าหอมี, ...
       อยากรู้ไหมว่าเน็ตหอแย่ช่วงไหนของวัน? ผมตั้งวัดทุก 10 นาทีทั้งคืนได้
คุณ:   NAT คืออะไร
Agent: (ค้น knowledge base) NAT คือ ... ของคุณเป็นแบบ Symmetric แปลว่า ...
```

### ทำไมโปรเจคนี้ดีสำหรับ resume (สาย network / security / web)
- โชว์ความเข้าใจพื้นฐาน network จริง (OSI/TCP-IP, DNS, routing, TCP/UDP, NAT, HTTP/TLS, Wi-Fi)
- โชว์ทักษะ **conversational AI agent** (multi-turn, tool use, planning, memory, mini-RAG, guardrails) ด้วย **local LLM (Ollama) — ฟรี, ข้อมูลไม่ออกจากเครื่อง, ใช้ได้แม้เน็ตล่ม**
- โชว์ security mindset (input validation, ไม่ใช้ `shell=True`, read-only tools, ถามก่อนทำสิ่งที่หนัก/ส่งข้อมูลออก, ไม่ scan เครื่องคนอื่น)
- Phase เว็บแชทโชว์ทักษะ web (FastAPI + streaming)
- มี **lab จำลองปัญหาด้วย Docker** + ชุดทดสอบบทสนทนา → วัดผลได้จริง เล่า demo ในสัมภาษณ์ได้

### ขอบเขต (Scope)
| ทำ | ไม่ทำ |
|---|---|
| ตรวจ/วัด/วินิจฉัยแบบ **read-only** | ไม่แก้ config network ของเครื่องให้อัตโนมัติ (แค่แนะนำ) |
| เช็ค host/port ที่ผู้ใช้ระบุ ทีละตัว | ไม่ทำ port scan เป็นช่วง / ไม่ scan network คนอื่น |
| แนะนำสิ่งที่ผู้ใช้ทำได้เอง + รายงานไว้แจ้งผู้ดูแลเครือข่าย | ไม่สอนวิธีหลบ firewall/กฎของเครือข่ายที่ไม่ใช่ของเรา (หอ, ที่ทำงาน) |
| รองรับ Linux, macOS, Windows | ไม่รองรับ SSH เข้า router/switch (stretch goal) |

---

## 2. Network Primer สำหรับมือใหม่ (อ่านก่อนเริ่ม)

### 2.1 ภาพรวม: ข้อมูลเดินทางยังไง
เปรียบเทียบกับ **การส่งพัสดุ**:

| ชั้น (Layer) | เทียบกับพัสดุ | ตัวอย่างในโลกจริง | ถ้าเสียจะเป็นยังไง |
|---|---|---|---|
| Physical / Link | ถนนหน้าบ้าน | สาย LAN, Wi-Fi | ต่อเน็ตไม่ได้เลย, ไม่มี IP |
| Network (IP) | บ้านเลขที่ + ไปรษณีย์ | IP address, gateway (router), routing | ออกนอกบ้านไม่ได้ |
| Transport (TCP/UDP) | เลขห้อง/แผนกในตึก | port 80, 443, 22 | ถึงเครื่องแล้วแต่ "ประตู" ปิด |
| Application | ตัวพัสดุ/จดหมาย | HTTP, HTTPS, DNS | เว็บ error 500, cert หมดอายุ |

**DNS** = สมุดโทรศัพท์ — แปลงชื่อ `github.com` → IP ถ้า DNS พัง "เน็ตใช้ได้ แต่เข้าเว็บด้วยชื่อไม่ได้"

### 2.2 คำศัพท์ที่ต้องรู้
- **IP address** — ที่อยู่ของเครื่อง เช่น `192.168.1.25` (private, ใช้ในบ้าน) หรือ public IP (ที่โลกเห็น)
- **Subnet** — กลุ่ม IP ที่อยู่ "บ้านเดียวกัน" เช่น `192.168.1.0/24`
- **Default gateway** — ประตูออกจากบ้าน ปกติคือ router เช่น `192.168.1.1`
- **DHCP** — ระบบแจก IP อัตโนมัติ ถ้าพัง เครื่องจะได้ IP แปลกๆ `169.254.x.x` (APIPA)
- **Latency** — เวลาไป-กลับ (ms) ยิ่งน้อยยิ่งดี
- **Packet loss** — % ของ packet ที่หาย (>1–2% เริ่มมีปัญหา)
- **ICMP** — โปรโตคอลที่ `ping` ใช้ ⚠️ หลายเซิร์ฟเวอร์ **บล็อก ping** → ping ไม่ผ่าน ≠ เว็บล่มเสมอไป
- **Port** — ช่องทางของบริการ: 53=DNS, 80=HTTP, 443=HTTPS, 22=SSH
- **TCP vs UDP** — TCP ส่งชัวร์ (ตรวจว่าถึง/ส่งซ้ำ) เหมาะกับเว็บ; UDP ส่งเร็วไม่รอ เหมาะกับ **เกมและ voice** — ถ้าเครือข่ายบล็อก/จำกัด UDP เกมจะมีปัญหาแม้เว็บใช้ได้ปกติ
- **NAT** — router แปลง private IP หลายเครื่องให้ใช้ public IP เดียว; **NAT type** (Open/Moderate/Strict หรือ Full-cone/Symmetric) มีผลกับการจับคู่เกมและ voice chat
- **CGNAT / Double NAT** — ถูก NAT ซ้อนหลายชั้น (พบบ่อยในหอ, เน็ตมือถือ) → NAT มักเข้มงวด
- **Captive portal** — หน้า login ของ Wi-Fi หอ/ร้านกาแฟ ต้อง login ก่อนถึงใช้เน็ตได้
- **TLS certificate** — ใบรับรองของ HTTPS มีวันหมดอายุ

### 2.3 วิธีคิด "ไล่จากล่างขึ้นบน" (Bottom-up) — ใช้กับ "เข้าเว็บไม่ได้ / ต่อไม่ติด"
```
[1] เครื่องเรามี IP ไหม / interface up ไหม?          → ไม่มี: สาย/Wi-Fi/DHCP
[2] ping gateway (router) ได้ไหม?                     → ไม่ได้: ปัญหาในวง LAN/router
[3] ping 1.1.1.1 / 8.8.8.8 ได้ไหม?                    → ไม่ได้: router ออกเน็ตไม่ได้ / ISP / ติด captive portal
[4] DNS แปลงชื่อได้ไหม? (DNS เครื่อง vs 1.1.1.1)        → ไม่ได้: DNS server มีปัญหา
[5] เชื่อม TCP port ปลายทางได้ไหม? (เช่น 443)          → ไม่ได้: firewall / บริการปิด
[6] HTTP ตอบอะไร? status / TLS cert                    → 5xx = ฝั่ง server, cert หมดอายุ ฯลฯ
```

### 2.4 Concept เรื่องความเร็ว
เปรียบเทียบกับ **ถนน**:

| คำ | เทียบกับถนน | หน่วย | สำคัญกับอะไร |
|---|---|---|---|
| **Bandwidth** | ความกว้างของถนน (กี่เลน) | Mbps | โหลดไฟล์, ดู 4K |
| **Latency (ping)** | เวลาขับรถไปกลับ | ms | **เกม**, video call |
| **Jitter** | เวลาเดินทางไม่สม่ำเสมอ | ms | เกมกระตุก, เสียงขาดๆ |
| **Packet loss** | รถหายระหว่างทาง | % | เกมวาร์ป |
| **Bufferbloat** | ถนนว่างดี แต่พอมีคนโหลดไฟล์ใหญ่ รถติดยาวที่ด่าน (router) | ms ที่เพิ่มตอนมีโหลด | "มีคนดู YouTube แล้วปิงพุ่ง" |

💡 **เน็ตแรง (bandwidth สูง) ≠ ปิงต่ำ** — เน็ต 1 Gbps ก็ปิงสูงได้ ถ้า server ไกลหรือ Wi-Fi ไม่ดี

### 2.5 วิธีคิด "แบ่งช่วงวัด" (Segment by segment) — ใช้กับ "ช้า / ปิงสูง / กระตุก"
```
 [เครื่องเรา] ──Wi-Fi/LAN──▶ [Router] ──ISP──▶ [อินเทอร์เน็ต 1.1.1.1] ──────▶ [Game server]
              ช่วง A                    ช่วง B                      ช่วง C

 ping router สูง/กระตุก (>10ms หรือ jitter สูง)        → ช่วง A: Wi-Fi / LAN
 ping router ปกติ แต่ 1.1.1.1 สูง                       → ช่วง B: ISP / เครือข่ายของหอ
 1.1.1.1 ปกติ แต่ game server สูง                       → ช่วง C: ระยะทาง / routing / server
 ทุกช่วงปกติตอนว่าง แต่พุ่งตอนมีโหลด                       → bufferbloat / มีคนแย่ง bandwidth
 ping ปกติทั้งหมด แต่โหลดช้า                              → bandwidth ต่ำ
```

### 2.6 เครือข่ายที่ใช้ร่วมกัน (หอ, ที่ทำงาน, ร้านกาแฟ) — ทำไมมักแย่กว่าเน็ตตัวเอง
1. **แชร์ bandwidth กับคนเป็นร้อย** → ช่วงหัวค่ำ/กลางคืนคนใช้เยอะ ช้าและ jitter สูง (ต้อง **วัดหลายช่วงเวลา** ถึงจะเห็น)
2. **Wi-Fi แออัด** — AP หลายตัวชนช่องกัน โดยเฉพาะ 2.4GHz
3. **Traffic shaping / QoS** — ผู้ดูแลจำกัดความเร็วต่อคน หรือจำกัด/บล็อก UDP, P2P, บาง port
4. **NAT ซ้อน / CGNAT** → NAT type เข้มงวด เกมจับคู่ช้า voice chat ไม่ติด
5. **เส้นทางคนละ ISP** — หออาจใช้ ISP ที่เส้นทางไปสิงคโปร์อ้อมกว่าเน็ตมือถือ (ดูด้วย traceroute)
6. **Captive portal / DNS ของหอช้า**

**การเทียบ 2 เครือข่ายให้แฟร์:** วัด server เดียวกัน, ช่วงเวลาใกล้กัน, นั่งตำแหน่งเดิม, วัดหลายรอบ — agent ต้องเตือนผู้ใช้เรื่องนี้

---

## 3. สถาปัตยกรรม

```
 ผู้ใช้ ⇄ Chat UI: CLI แบบแชท `nta chat` (Typer + Rich) / เว็บแชท (FastAPI)
                │
                ▼
   ChatSession (ประวัติแชท + บีบ context)  ◀──▶  Measurement Store (SQLite)
                │                                 - snapshots ต่อเครือข่าย (label)
                ▼                                 - ผล monitor เป็นช่วงเวลา
   Agent Turn Loop (Local LLM ผ่าน Ollama)
   - ตอบเอง / ถามกลับ / เรียก tools / วางแผน
   - เปิด tool groups ตามต้องการ (lazy loading)
                │
     ┌──────────┼──────────────────────────────┐
     ▼          ▼                              ▼
 Tool Layer   Knowledge Base (docs/kb/*.md)   Rule Engine (ไม่ใช้ AI)
 (read-only,  - mini-RAG สำหรับตอบคำถาม       - `nta check`, `nta perf`, `nta compare`
  allowlist)    ความรู้ ลดการมั่วของโมเดลเล็ก  - fallback เมื่อ Ollama ไม่ทำงาน
     │
 validation.py (กรอง input ทุกตัว) + confirm (ถามก่อน tool หนัก/ส่งข้อมูลออก)
```

### 💡 Design insights ที่ควรเล่าในสัมภาษณ์
1. **Agent ที่พึ่ง AI บน cloud ใช้ไม่ได้ตอนเน็ตล่ม — ตอนที่ต้องใช้มันที่สุด** → ใช้ **Local LLM (Ollama)**: offline 100%, ฟรี, ข้อมูล network (IP, ชื่อ Wi-Fi) ไม่ออกนอกเครื่อง
2. **Rule Engine fallback** → ถ้า Ollama ไม่เปิดหรือโมเดลพัง ยังตรวจพื้นฐานได้เสมอ
3. **Tool groups แบบ lazy loading** → แทนที่จะยัดทั้ง 27 tools ให้โมเดลเล็กจนสับสน เปิดแค่ชุด core แล้วให้ agent เรียก `enable_tools("performance")` เมื่อต้องใช้ — ยืดหยุ่นแบบไม่ต้องแบ่งกลุ่มปัญหาตายตัว
4. **Measurement Store** → ทำให้ agent "จำ" ผลวัดได้ จึงเทียบเครือข่าย/เทียบเวลาได้ ซึ่งแชทธรรมดาทำไม่ได้
5. **OpenAI-compatible API** → อยากลองโมเดล cloud (Groq, Claude) แค่เปลี่ยน `NTA_BASE_URL` + `NTA_MODEL`

---

## 4. Tech Stack

| ส่วน | เลือกใช้ | เหตุผล |
|---|---|---|
| ภาษา | Python 3.11+ | ไลบรารี network ครบ |
| CLI | `typer` + `rich` (+ `prompt_toolkit` สำหรับช่องแชท) | สวย อ่านง่าย มีตาราง/progress |
| AI runtime | **Ollama** (local) | ฟรี, offline, ส่วนตัว |
| AI model | `qwen3:8b` (ค่าเริ่ม) / `qwen3:4b` (RAM น้อย) | ตระกูล Qwen3 เรียก tool ได้ดีในกลุ่มโมเดลเล็ก — ตั้งผ่าน env `NTA_MODEL` |
| AI client | `openai` SDK ชี้ไปที่ `http://localhost:11434/v1` | สลับ provider ได้ด้วย config |
| Interfaces | `psutil` | ดู IP/สถานะ interface ข้าม OS |
| DNS | `dnspython` | ถาม DNS server ที่ระบุได้ |
| TCP / UDP | `socket` (built-in) | TCP connect, STUN ผ่าน UDP |
| HTTP/TLS | `httpx` + `ssl` | status, เวลา, วันหมดอายุ cert |
| ping/traceroute | `subprocess` (args list) | คำสั่งของ OS + parser แยกต่อ OS |
| Store | `sqlite3` (built-in) | เก็บ snapshots/monitor ข้ามวัน |
| Schema | `pydantic` v2 | ToolResult / Snapshot / Report |
| Test / Lint | `pytest` / `ruff` | |
| Web (Phase 7) | `fastapi` + HTML/JS (หรือ HTMX) + SSE | |
| Lab (Phase 6) | Docker Compose + `tc netem` + `iptables` | จำลองปัญหาจริง |

---

## 5. โครงสร้างโปรเจค

```
network-troubleshooting-agent/
├── plan.md
├── CLAUDE.md                # สร้างใน Phase 0 (คัด Section 10 + กฎความปลอดภัย Section 7)
├── README.md
├── pyproject.toml
├── .env.example             # NTA_BASE_URL=http://localhost:11434/v1, NTA_MODEL=qwen3:8b, NTA_API_KEY=
├── .gitignore               # .env, data/
├── data/nta.sqlite3         # measurement store (ไม่ commit)
├── docs/
│   ├── learning-log.md      # บันทึกสิ่งที่ Matcha ได้เรียนแต่ละ Phase
│   └── kb/                  # knowledge base ภาษาไทย 1 ไฟล์ต่อ 1 concept (nat.md, jitter.md, ...)
├── src/nta/
│   ├── cli.py               # nta chat | check | perf | compare | monitor | tool <name>
│   ├── config.py            # env + เกณฑ์ตัวเลข (thresholds)
│   ├── models.py            # ToolResult, Snapshot, InvestigationPlan, Report
│   ├── validation.py
│   ├── confirm.py           # ถาม y/n ก่อน tool ที่ needs_confirm
│   ├── platform_cmds.py     # คำสั่ง ping/traceroute/route/wifi แยกตาม OS
│   ├── explain.py           # ข้อความอธิบายมือใหม่ต่อ tool
│   ├── report.py            # render Markdown / JSON / Rich
│   ├── store.py             # SQLite: snapshots, monitor samples
│   ├── kb.py                # ค้น docs/kb (keyword/BM25 ง่ายๆ)
│   ├── tools/
│   │   ├── __init__.py      # TOOL_REGISTRY + TOOL_GROUPS
│   │   ├── connectivity/    # interfaces, gateway, ping, dns_check, tcp_port, http_check, traceroute, captive_portal
│   │   ├── perf/            # wifi_info, latency_monitor(+segment, tcp_latency), bandwidth(+bufferbloat), dns_benchmark, network_usage
│   │   ├── nat/             # stun_nat_check, public_ip_info
│   │   └── history/         # run_test_suite, list_snapshots, compare_snapshots, monitor
│   ├── rules/
│   │   └── engine.py        # quick check + fallback (offline)
│   └── agent/
│       ├── llm_client.py    # OpenAI client จาก config + เช็คว่า Ollama เปิดอยู่
│       ├── session.py       # ChatSession: turn loop, tool groups, guardrails, context compaction
│       ├── prompts.py       # system prompt
│       └── tool_schemas.py  # schema ของ tools (OpenAI function calling)
├── tests/
│   ├── fixtures/            # output ดิบของแต่ละ OS
│   ├── dialogs/             # บทสนทนาตัวอย่างสำหรับทดสอบ agent (YAML)
│   └── test_*.py
├── lab/                     # Phase 6
└── web/                     # Phase 7
```

---

## 6. Data Models

```python
# src/nta/models.py
from datetime import datetime
from typing import Literal
from pydantic import BaseModel

Status = Literal["pass", "warn", "fail", "error"]
# pass = ปกติ, warn = ใช้ได้แต่ผิดสังเกต, fail = เจอปัญหา network, error = tool รันไม่ได้เอง

class ToolResult(BaseModel):
    tool: str
    target: str | None = None
    status: Status
    summary: str              # 1 บรรทัด อ่านเข้าใจ
    data: dict                # ตัวเลข/ค่าที่ parse แล้ว
    raw: str | None = None    # output ดิบ (ตัด ≤ ~2,000 ตัวอักษร) — ไม่ส่งให้ LLM
    duration_ms: int

class Snapshot(BaseModel):      # ผล "ชุดวัดมาตรฐาน" 1 ครั้ง บน 1 เครือข่าย
    id: int | None = None
    label: str                # ชื่อที่ผู้ใช้/agent ตั้ง เช่น "หอ", "hotspot"
    taken_at: datetime
    network: dict             # SSID, gateway IP, ต่อสาย/Wi-Fi, (ISP ถ้าผู้ใช้อนุญาต)
    target: str | None        # เช่น game server ที่ใช้วัดช่วง C
    results: list[ToolResult]

class PlanStep(BaseModel):
    step: int
    action: str               # tool ที่จะใช้ หรือ "ask_user: ..." (ขอให้ผู้ใช้ทำ เช่น สลับเครือข่าย)
    purpose: str              # ทำเพื่ออะไร (ไทย)

class InvestigationPlan(BaseModel):
    understood_as: str        # agent เข้าใจคำขอว่าอะไร
    steps: list[PlanStep]     # 2–8 ขั้น

class Report(BaseModel):        # ใช้เมื่อการตรวจได้ข้อสรุป (ไม่ใช่ทุกข้อความ)
    title: str
    findings: list[str]       # สิ่งที่วัดได้ อ้างผลจาก tool จริงเท่านั้น
    likely_cause: str | None
    confidence: Literal["low", "medium", "high"]
    recommendations: list[str]  # สิ่งที่ผู้ใช้ทำเองได้ / ข้อมูลไว้แจ้งผู้ดูแลเครือข่าย
    beginner_explanation: str
```

---

## 7. Tools

ทุก tool คืน `ToolResult` และเป็น **read-only** · Tools จัดเป็น **groups** — group `core` เปิดเสมอ ที่เหลือ agent เปิดเองด้วย `enable_tools`

### Group `core` (เปิดเสมอ)
| Tool | ทำอะไร | Implementation | สอน concept |
|---|---|---|---|
| `get_interfaces` | interface ไหน up, IP อะไร, เจอ `169.254.x.x` ไหม | `psutil` | IP, subnet, DHCP/APIPA |
| `get_default_gateway` | IP ของ router | Linux `ip route show default` / macOS `route -n get default` / Windows `route print 0.0.0.0` | gateway, routing table |
| `wifi_info` | ต่อ Wi-Fi หรือสาย, SSID, สัญญาณ (dBm/%), ย่าน 2.4/5/6 GHz, channel, link rate | Windows `netsh wlan show interfaces` / Linux `nmcli -t -f ACTIVE,SSID,SIGNAL,CHAN,FREQ,RATE dev wifi` (fallback `iw dev <if> link`) / macOS `system_profiler SPAirPortDataType` | สัญญาณ Wi-Fi, ย่านความถี่ |
| `ping_host` | ไปถึงไหม, latency, loss | `ping -c N` / `ping -n N` + parser | ICMP, latency, loss |
| `dns_lookup` | แปลงชื่อได้ไหม เทียบ resolver เครื่อง vs `1.1.1.1` | `dnspython` | DNS, resolver |
| `lookup_concept` | ค้นคำอธิบายจาก `docs/kb/` ก่อนตอบคำถามความรู้ | `kb.py` | (ฝั่ง AI) RAG ลดการมั่ว |
| `enable_tools` | เปิด group: `connectivity`, `performance`, `nat`, `history` | เปลี่ยนรายการ tools ที่ส่งให้โมเดลรอบถัดไป | (ฝั่ง AI) lazy tool loading |
| `report_plan` | ส่ง `InvestigationPlan` → แสดง "📋 แผน" / "🔄 ปรับแผน" | — | planning |
| `show_report` | ส่ง `Report` → แสดงการ์ดสรุป + บันทึกไฟล์ได้ | — | structured output |

### Group `connectivity`
| Tool | ทำอะไร | Implementation | สอน concept |
|---|---|---|---|
| `tcp_port_check` | เปิด TCP ไป host:port ได้ไหม + เวลา | `socket.create_connection(timeout=3)` | port, handshake, firewall |
| `http_check` | status, เวลาตอบ, redirect, วันหมดอายุ cert | `httpx` + `ssl` | HTTP, TLS |
| `traceroute` | เส้นทางกี่ hop ช้าที่ไหน ผ่าน ISP/ประเทศไหน | `traceroute -n -m 15` / `tracert -d -h 15` (fallback `tracepath`) | routing, hop, TTL |
| `captive_portal_check` | ติดหน้า login Wi-Fi อยู่ไหม | ขอ URL ตรวจ connectivity แบบ HTTP ธรรมดาแล้วดูว่าโดน redirect ไหม | captive portal |

### Group `performance`
| Tool | ทำอะไร | Implementation | สอน concept |
|---|---|---|---|
| `latency_monitor` | ping ต่อเนื่อง N วิ → min/avg/max, **jitter**, loss, spike | ping ถี่ๆ แล้วคำนวณสถิติ (10–60 วิ) | latency/jitter/loss |
| `segment_latency` | วัดพร้อมกัน 3 ช่วง: router, 1.1.1.1, ปลายทาง → ช่วงไหนเพิ่มมากสุด | `latency_monitor` ขนานกัน | แบ่งช่วงวัด (2.5) |
| `tcp_latency` | เวลา TCP handshake — ใช้แทน ping เมื่อ server บล็อก ICMP | จับเวลา `create_connection` หลายรอบ | ICMP ถูกบล็อก |
| `network_usage` | เครื่องเรากำลังใช้เน็ตกี่ Mbps ตอนนี้ | `psutil.net_io_counters()` ต่างกัน 5 วิ | throughput |
| `dns_benchmark` | เวลาตอบของ DNS: ของเครื่อง, 1.1.1.1, 8.8.8.8, 9.9.9.9 | `dnspython` จับเวลา | เลือก DNS |
| `bandwidth_test` ⚠️ | download/upload Mbps | ดาวน์โหลด/อัปโหลดข้อมูลทดสอบจาก speed test server | bandwidth, Mbps vs MB/s |
| `bufferbloat_test` ⚠️ | latency ตอนว่าง vs ตอนมีโหลด → เกรด A–F | `latency_monitor` ระหว่าง `bandwidth_test` | bufferbloat, QoS/SQM |

### Group `nat`
| Tool | ทำอะไร | Implementation | สอน concept |
|---|---|---|---|
| `stun_nat_check` | UDP ออกเน็ตได้ไหม, public IP:port ที่โลกเห็น, NAT type (เทียบผลจาก STUN server 2 ตัว) | ส่ง STUN Binding Request ผ่าน UDP (เขียนเอง ~50 บรรทัดเพื่อเรียนรู้ หรือใช้ `pystun3`) | UDP, NAT type, CGNAT |
| `public_ip_info` ⚠️ | public IP นี้เป็นของ ISP/องค์กรไหน | เรียกบริการข้อมูล IP ภายนอก (ส่ง IP ออกไป → ต้องถามก่อน) | public IP, ASN, ISP |

### Group `history`
| Tool | ทำอะไร | Implementation | สอน concept |
|---|---|---|---|
| `run_test_suite` | วัด **ชุดมาตรฐาน** (wifi_info, gateway, segment_latency, dns_benchmark, stun_nat_check, ถ้ามี target: tcp_latency + traceroute) แล้วบันทึกเป็น `Snapshot(label)`; ใส่ `include_bandwidth=true` ได้ (⚠️) | เรียก tools ตามลำดับคงที่ → ผลเทียบกันได้ | การวัดที่ทำซ้ำได้ |
| `list_snapshots` | รายการ snapshot ที่เคยวัด (label, เวลา, เครือข่าย) | `store.py` | |
| `compare_snapshots` | เทียบ 2 snapshot ทีละตัวเลข → ตาราง + จุดต่างที่สำคัญ + เตือนถ้าเทียบไม่แฟร์ (คนละ target, ห่างกันหลายชั่วโมง, คนละตำแหน่ง/สัญญาณต่างมาก) | คำนวณใน Python ไม่ใช่ให้ LLM คิดเลขเอง | การเทียบที่แฟร์ |
| `start_monitor` ⚠️ | เริ่มวัด latency/jitter/loss ทุก N นาที เป็นเวลา M ชั่วโมง (background process ของ `nta monitor`) | บันทึกลง SQLite | ช่วงเวลาที่คนใช้เยอะ |
| `get_monitor_results` | สรุปผล monitor รายชั่วโมง → ช่วงไหนแย่สุด | query SQLite | |

⚠️ = `needs_confirm` — CLI ถามผู้ใช้ y/n ก่อนรัน ถ้าไม่ยอม tool ตอบกลับ `"user declined"` ให้ agent หาทางอื่น

### Playbooks (ตัวอย่างแนวทาง — ใส่ใน system prompt เป็น "คำแนะนำ" ไม่ใช่กฎตายตัว)
| สถานการณ์ | แนวทาง |
|---|---|
| เข้าเว็บไม่ได้ | bottom-up (2.3): interfaces → gateway → ping → captive_portal → dns → tcp → http |
| ช้า / ปิงสูง | wifi_info → network_usage → segment_latency (ถามปลายทางถ้าเป็นเกม) → tcp_latency ถ้าบล็อก ping → traceroute ถ้าช่วง C สูง → bufferbloat ถ้าเป็นช่วงๆ |
| เทียบ 2 เครือข่าย | ถาม target → run_test_suite บนเครือข่ายแรก → ขอให้ผู้ใช้สลับ (จบ turn รอ) → run_test_suite อีกที่ → compare_snapshots → เสนอ monitor ถ้าสงสัยช่วงเวลา |
| เกมจับคู่ช้า / voice ไม่ติด | stun_nat_check → อธิบาย NAT type |
| ถามความรู้ | lookup_concept → ตอบ + ยกตัวอย่างจากผลวัดของผู้ใช้ถ้ามี |
| ถามต่อจากผลเดิม | ใช้ผลใน history/list_snapshots ก่อน ไม่วัดซ้ำถ้าไม่จำเป็น |

### กฎความปลอดภัย (ห้ามละเมิด)
1. **ห้าม `shell=True`** — ส่งคำสั่งเป็น list เสมอ: `["ping", "-c", "4", target]`
2. ทุก `target` ผ่าน `validation.py`: IPv4/IPv6 (`ipaddress`) หรือ hostname ตาม RFC 1123 (≤ 253 ตัว, ไม่มีช่องว่าง/`;`/`|`/`&`/`$`/backtick) — ไม่ผ่าน = `status="error"`
3. จำกัดค่า: ping count 1–10, hops ≤ 30, port 1–65535 **ทีละ port**, timeout subprocess ≤ 30 วิ, `latency_monitor` ≤ 60 วิ, monitor ≤ 24 ชม. และถี่สุดทุก 5 นาที
4. ไม่มี tool ไหนแก้ระบบ (ไม่ flush DNS, ไม่เปลี่ยน route, ไม่ restart interface, ไม่สลับ Wi-Fi ให้)
5. ต่อ 1 ข้อความของผู้ใช้ agent เรียก tool ได้ **≤ 15 ครั้ง** กัน loop
6. Config อ่านจาก env, `.env` และ `data/` อยู่ใน `.gitignore`; Ollama คงไว้ที่ `127.0.0.1` ห้ามเปิดให้เครื่องอื่นเข้า
7. Tools ⚠️ (ใช้ data เยอะ, ทำงานนาน, หรือส่งข้อมูลออกนอกเครื่อง) **ต้องถามผู้ใช้ก่อนทุกครั้ง**
8. Agent ไม่แนะนำวิธีหลบ firewall/กฎของเครือข่ายที่ผู้ใช้ไม่ได้เป็นเจ้าของ — แนะนำสิ่งที่ทำได้ในกติกา และช่วยทำรายงานไปแจ้งผู้ดูแลแทน

### Explain metadata (ต่อ tool)
```python
EXPLAIN["ping_host"] = {
    "what": "ส่ง packet ICMP เล็กๆ ไปที่ปลายทางแล้วรอให้ตอบกลับ",
    "why":  "เพื่อดูว่าไปถึงไหม ใช้เวลาเท่าไหร่ และมี packet หายระหว่างทางไหม",
    "read": "time=12ms = เร็วดี | >150ms = ช้า | loss>2% = ไม่เสถียร | timeout ทั้งหมด = ไปไม่ถึง หรือปลายทางบล็อก ping",
}
```

---

## 8. แผนงานแบ่ง Phase

> ทุก Phase จบด้วย: เทสผ่าน → Matcha ลองรันเอง → คำถามทบทวน 2 ข้อ → อัปเดต `docs/learning-log.md` → git commit
> **รอ Matcha ยืนยันก่อนขึ้น Phase ถัดไปทุกครั้ง**

### Phase 0 — Setup (½ วัน)
**Concept ที่สอน:** virtual env, โครงโปรเจค Python, ทำไมเก็บ config ใน `.env` และ concept network แรก: **localhost / 127.0.0.1 และ port** — Ollama คือบริการที่รออยู่บน `localhost:11434` (ทดลอง `curl http://localhost:11434/api/tags` แล้วอธิบายผล)
- [ ] `git init`, `pyproject.toml`, venv, dependencies; ตรวจ `ollama list`
- [ ] สร้าง `CLAUDE.md`, `.gitignore`, `.env.example`, `docs/learning-log.md`
- [ ] `nta --help` รันได้
- [ ] ให้ Matcha ลองรัน `ping`, `ipconfig`/`ip addr` ด้วยมือ แล้ว Claude อธิบาย output ทีละบรรทัด
**เสร็จเมื่อ:** `pytest` (เทสว่าง) ผ่าน, `nta --help` ขึ้น

### Phase 1A — Connectivity tools (ไม่มี AI) (2–3 วัน)
**Concept ที่สอน:** IP/subnet/DHCP → gateway → ICMP → DNS → TCP/port → HTTP/TLS → traceroute → captive portal (สอนทีละตัวก่อนเขียน tool นั้น)
- [x] `models.py`, `validation.py` + เทส (input อันตราย เช่น `"google.com; rm -rf /"` ต้องถูกปฏิเสธ)
- [x] เขียน tools ของ `core` (ยกเว้น lookup_concept/enable_tools/report_plan/show_report) และ `connectivity` **ทีละตัว** แต่ละตัวมี: ฟังก์ชันคืน `ToolResult`, parser + เทส fixture 3 OS, คำสั่ง `nta tool <name> <target>`, ข้อความใน `explain.py`
- [x] `nta check` = ชุดพื้นฐาน แสดงตาราง ✅/⚠️/❌
**เสร็จเมื่อ:** ทุก tool มีเทส parser, `nta check` บนเครื่องจริงถูกต้อง

### Phase 1B — Performance + NAT tools (ไม่มี AI) (2–3 วัน)
**Concept ที่สอน:** bandwidth vs latency (2.4), jitter คำนวณยังไง, สัญญาณ Wi-Fi (dBm: -50 ดีมาก, -67 พอเล่นเกม, -75 แย่), 2.4 vs 5 GHz, bufferbloat, TCP vs UDP, NAT/CGNAT และ STUN
- [x] `latency_monitor` ก่อน — jitter = ค่าเฉลี่ยของ |latency ครั้งนี้ − ครั้งก่อน|; เทสด้วยตัวเลขสมมติ (ให้ Matcha คำนวณมือเทียบ)
- [x] `segment_latency`, `tcp_latency`, `network_usage`, `dns_benchmark`, `bandwidth_test`, `bufferbloat_test` (+ `confirm.py`)
- [x] `stun_nat_check` — ดู packet STUN จริงด้วย Wireshark ถ้าสนใจ (ได้เห็น UDP ของจริง); `public_ip_info`
- [x] `nta perf` = ตารางช่วง A/B/C + NAT type
- [ ] ให้ Matcha ทดลอง: วัดใกล้ vs ไกล router, วัดตอนเปิด YouTube 4K ไปด้วย, วัดบน Wi-Fi vs hotspot
**เสร็จเมื่อ:** `nta perf` บอกได้ว่าช่วงไหนแย่ที่สุด และตัวเลขตรงกับที่วัดด้วยมือ

### Phase 2 — Rule Engine: quick check + fallback (1–2 วัน)
**Concept ที่สอน:** วิธีคิด 2.3 และ 2.5 เป็นโค้ด, ทำไม ping fail ≠ เว็บล่ม, "DNS เครื่องพังแต่ 1.1.1.1 ใช้ได้"
- [x] `rules/engine.py`: `quick_diagnose(results) -> Report` จากผล `nta check`/`nta perf` ตาม decision tree 2.3/2.5 (ทำจริง: `quick_diagnose` + `slow_diagnose` → `Diagnosis`)
- [x] เกณฑ์ตัวเลขใน `config.py`: ping router > 10ms หรือ jitter > 5ms = ช่วง A มีปัญหา; loss > 1% = warn; Wi-Fi < -70 dBm = อ่อน; bufferbloat เพิ่ม > 100ms = แย่
- [x] เคสพิเศษ: `169.254.x.x` → DHCP ล้มเหลว; ping ไม่ได้แต่ TCP 443 ได้ → ปลายทางบล็อก ping; ติด captive portal
- [x] เทสด้วย mock ToolResult ครอบทุกกิ่ง
**เสร็จเมื่อ:** `nta check --summary` / `nta perf --summary` สรุปผลได้โดยไม่ใช้ AI

### Phase 3 — Conversational Agent (`nta chat`) (3 วัน) ⭐
**Concept ที่สอน (ฝั่ง AI):** tool use, multi-turn conversation, agent "จบ turn" เมื่อตอบเป็นข้อความ (ตอบ/ถามกลับ) แล้วรอผู้ใช้, plan → act → re-plan, lazy tool loading, context window และการบีบ context, local LLM/quantization, ทำไมโมเดลเล็กต้องมี guardrails
- [x] `agent/llm_client.py`: เช็ค `GET {host}/api/tags` ว่า Ollama เปิดและมีโมเดล — ไม่มี → บอกวิธีแก้ (`ollama serve` / `ollama pull qwen3:8b`) แล้วเสนอ `nta check` แทน
- [x] `agent/session.py`: `ChatSession.ask(text) -> str` (โครงด้านล่าง)
- [x] `nta chat`: ช่องแชท Rich, แสดง ⚙️ ทุก tool call แบบ live, 📋 แผน, การ์ด Report; คำสั่งพิเศษ `/explain on|off`, `/model <name>`, `/reset`, `/save` (บันทึกบทสนทนา + report เป็น Markdown)
- [x] รองรับงานข้ามข้อความ: agent ขอให้ผู้ใช้ทำอะไร (เช่น สลับ Wi-Fi) แล้วจบ turn — ข้อความถัดไปของผู้ใช้ทำงานต่อได้ด้วยประวัติแชท
- [x] **Guardrails สำหรับโมเดลเล็ก:**
  1. **Lazy tool groups** — เริ่มด้วย `core` (~9 tools); agent เรียก `enable_tools` เพื่อเปิดเพิ่ม
  2. **กัน loop** — tool เดิม + argument เดิมครั้งที่ 3 ใน turn เดียว → ตอบว่า "ใช้ผลเดิม"
  3. **JSON พัง** — parse/pydantic ไม่ผ่าน → ส่ง error ให้แก้ (≤ 2 ครั้งต่อ call)
  4. **≤ 15 tool calls ต่อ turn** — เกินแล้วขอให้โมเดลสรุปจากที่มี
  5. **บีบ context** — ส่งให้โมเดลแค่ `status + summary + data` (ไม่ส่ง `raw`); เมื่อประวัติยาวเกิน ~70% ของ context ให้แทนผล tool เก่าด้วยบรรทัดสรุป และใส่ "สรุปผลการวัดในแชทนี้" จาก store แทน; ตั้ง context length ของ Ollama ให้พอ (≥ 8192) — ตรวจวิธีล่าสุดจาก docs ของ Ollama (env `OLLAMA_CONTEXT_LENGTH` หรือ Modelfile)
  6. **ตัวเลขต้องมาจาก tool** — system prompt ห้ามเดาตัวเลข; การเทียบให้ใช้ `compare_snapshots` (Python คำนวณ) ไม่ให้โมเดลคิดเลขเอง
  7. `temperature=0`, ตัด `<think>...</think>` ออกก่อนแสดง (แสดงเมื่อ `--debug`)
- [x] เทส session ด้วย fake client + บทสนทนาใน `tests/dialogs/` (รวมเคส JSON พัง, วน loop, ถามกลับ, งานข้ามข้อความ) (ทำจริง: 6 บทใน `tests/dialogs/*.yaml` + ตัวเล่นบท `test_dialogs.py`)

**โครง ChatSession (OpenAI-compatible → ใช้กับ Ollama ตรงๆ):**
```python
import json
from collections import Counter
from openai import OpenAI
from pydantic import ValidationError

class ChatSession:
    def __init__(self, settings, store, explain=False):
        # Ollama ไม่ต้องใช้ key จริง แต่ SDK บังคับให้มีค่า
        self.client = OpenAI(base_url=settings.base_url, api_key=settings.api_key or "ollama")
        self.settings, self.store, self.explain = settings, store, explain
        self.groups = {"core"}
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    def ask(self, user_text: str) -> str:
        """ประมวลผล 1 ข้อความของผู้ใช้ คืนคำตอบ (หรือคำถามกลับ) ของ agent"""
        self.messages.append({"role": "user", "content": user_text})
        seen, calls = Counter(), 0
        while calls < MAX_CALLS_PER_TURN:                       # 15
            self.compact_if_needed()                            # guardrail 5
            resp = self.client.chat.completions.create(
                model=self.settings.model, messages=self.messages,
                tools=schemas_for(self.groups), temperature=0,
            )
            msg = resp.choices[0].message
            self.messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                return strip_think(msg.content)   # ตอบ/ถามกลับ → จบ turn รอผู้ใช้
            for call in msg.tool_calls:
                calls += 1
                self.handle(call, seen)
        self.messages.append({"role": "user", "content": "Tool limit reached. Summarize what you found so far."})
        return self.final_text_only()

    def handle(self, call, seen: Counter):
        name = call.function.name
        try:
            args = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:                            # guardrail 3
            return self.reply(call.id, "ERROR: arguments are not valid JSON. Fix and retry.")
        if name == "enable_tools":                              # guardrail 1
            self.groups |= set(args.get("groups", []))
            return self.reply(call.id, f"Enabled: {sorted(self.groups)}")
        if name in ("report_plan", "show_report"):
            try:
                render_control(name, args)                      # 📋 แผน / 🧾 การ์ดสรุป
            except ValidationError as e:
                return self.reply(call.id, f"ERROR: {e}. Fix fields and call again.")
            return self.reply(call.id, "Shown to user.")
        key = (name, json.dumps(args, sort_keys=True))
        seen[key] += 1
        if seen[key] >= 3:                                      # guardrail 2
            return self.reply(call.id, "Already ran this. Use the earlier result.")
        if needs_confirm(name) and not confirm(name, args):     # ⚠️ tools
            return self.reply(call.id, "User declined this test.")
        out = run_tool(name, args, store=self.store)            # validation + allowlist เสมอ
        if self.explain:
            show_explanation(name, out)
        self.reply(call.id, out.model_dump_json(exclude={"raw"}))

    def reply(self, call_id, content):
        self.messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
```

**ร่าง system prompt:**
```
You are NTA, a friendly network assistant running locally on the user's computer. The user is a networking beginner.
Talk in Thai; keep technical terms in English and explain them simply.

What you can do in each reply:
- Answer questions directly. For concept questions, call lookup_concept first and base the answer on it.
- Ask the user a short question when you need information (target game/server, which network they are on, when the problem happens). Asking ends your turn.
- Investigate with tools. For anything needing 3+ tool calls, call report_plan first; call it again if results change your plan.
- Ask the user to do something you cannot (switch Wi-Fi, move closer to the router, plug in a cable), then end your turn and continue when they reply.
- Use enable_tools to unlock tool groups: connectivity, performance, nat, history.
- When an investigation reaches a conclusion, call show_report.

Methods (guidance, not fixed rules):
- Can't connect: work bottom-up — interface/IP → gateway → 1.1.1.1 → captive portal → DNS → TCP port → HTTP/TLS.
- Slow / high ping / lag: measure segment by segment — router, 1.1.1.1, destination. The segment where latency, jitter or loss jumps is the likely cause. Check Wi-Fi and current usage early.
- Comparing networks: use run_test_suite on each with the same target, then compare_snapshots. Remind the user to test from the same spot and close in time. Suggest start_monitor if time of day may matter.
- Games: check UDP/NAT with stun_nat_check when matchmaking or voice chat is a problem.

Rules:
- Every number you state must come from a tool result or a saved snapshot. Never invent numbers; never do comparisons in your head — use compare_snapshots.
- Reuse earlier results in this conversation instead of re-running tools unless the user asks or conditions changed.
- A failed ping does not prove a host is down (ICMP is often blocked); confirm with tcp_port_check or tcp_latency.
- Heavy or privacy-sensitive tools will ask the user for confirmation; if declined, continue without them.
- Never suggest destructive commands, scanning networks the user does not own, or bypassing rules of networks the user does not manage (dorm, work). Suggest legitimate options and offer a report for the network admin.
```
**เสร็จเมื่อ:** คุยได้ครบทุกแบบในตาราง Section 1 บนเครื่องจริง (ตอบความรู้, ถามกลับ, ตรวจ, งานข้ามข้อความ), fallback ทำงานเมื่อปิด Ollama, และ **คุยได้ตอนถอดสาย/ปิด Wi-Fi** (ลองจริง!)
ตัวอย่างข้อความทดสอบ: "ทำไมเน็ตช้าจัง", "เล่นเกม server สิงคโปร์ปิง 150", "เข้า github.com ไม่ได้", "jitter คืออะไร", "เมื่อกี้ที่วัดไป ช่วงไหนแย่สุด"

### Phase 4 — Measurement Memory: Snapshot, Compare, Monitor (2–3 วัน)
**Concept ที่สอน:** การวัดที่ทำซ้ำได้ (same suite, same target), ทำไมต้องวัดหลายรอบ/หลายช่วงเวลา, เครือข่ายที่ใช้ร่วมกัน (2.6), ค่าเฉลี่ย vs ค่า p95 (ทำไมเกมสนใจค่า "แย่สุด" มากกว่าค่าเฉลี่ย)
- [x] `store.py`: ตาราง `snapshots`, `tool_results`, `monitor_samples` (SQLite) + เทส
- [x] tools กลุ่ม `history`: `run_test_suite`, `list_snapshots`, `compare_snapshots` (ตาราง + "จุดต่างที่สำคัญ" + เตือนเทียบไม่แฟร์), `start_monitor`, `get_monitor_results` (ทำแล้ว: run_test_suite, list_snapshots, compare_snapshots ลงทะเบียนกลุ่ม `history` ให้ agent แล้ว + dialog 07/08 · start_monitor (เบื้องหลัง, ทีละตัว) · get_monitor_results (รายชั่วโมง + แย่สุด/ดีสุด) + dialog 09)
- [x] `nta monitor --label หอ --target <game-server> --every 10m --hours 8` (ทำงานเบื้องหลัง, ปลอดภัยตามกฎข้อ 3) และ `nta compare <label1> <label2>` ใช้ได้โดยไม่ต้องมี AI (ทำแล้ว: `nta monitor` แบบรันหน้าจอ / `--background` + `monitor.py` · `nta compare` + `compare.py` · `nta suite` = run_test_suite แบบไม่ใช้ AI)
- [x] แสดงผล monitor เป็นกราฟใน terminal (latency/jitter รายชั่วโมง) — เช่น `plotext` หรือ sparkline ของ Rich (ทำจริง: `nta monitor-results <label>` กราฟแท่ง median รายชั่วโมง + sparkline ทุกรอบ เขียนเองไม่ลง library)
- [ ] **Demo หลัก:** บทสนทนา "เน็ตหอ vs hotspot" แบบ Section 1 ทำได้จริงตั้งแต่ต้นจนจบ (ลอง qwen3:8b กับข้อมูลสมมติแล้ว: เทียบตั้งแต่ศูนย์ ✅ หลังแก้ prompt + guardrail "ห้ามวัด 2 เครือข่ายใน turn เดียว" · ช่วงไหนแย่สุด ✅ · ขอ monitor แล้วไม่อนุญาต ✅ · "วัดไว้แล้ว เทียบเลย" ✅ หลังย้าย run_test_suite/list/compare/get_monitor_results เข้า core (history เหลือ start_monitor) · ping/เน็ตช้า ไม่เพี้ยน · Matcha ลองจริงรอบแรก: โมเดลแต่ง target `game-server.example.com` แล้วโทษ DNS → guardrail ไม่รันโดเมนตัวอย่างที่ผู้ใช้ไม่ได้พิมพ์ · Matcha ลองจริงรอบ 2: label เดาผิด (hotspot → home_wifi) · เทียบกับ 'hotspot' เก่าจากแชทก่อน · เปิด speed test เองบน hotspot → แก้: ถามว่าต่อเน็ตอะไรอยู่ · เตือน 1 ครั้งเมื่อเทียบกับ label ที่ไม่ได้วัดในแชทนี้ · ตัด speed test ถ้าผู้ใช้ไม่ได้พูดถึงความเร็ว · **ยังค้าง:** ลองบนเครือข่ายจริง 2 ที่อีกรอบ (ตั้ง OLLAMA_CONTEXT_LENGTH=8192 ก่อน — ตอนนี้ 4096) · download หอ 0.1 Mbps น่าสงสัย (เช็ค fast.com) · โมเดลบางทีพูดชื่อ tool ให้ผู้ใช้ · ชุดที่ 2 ยังไม่เช็คว่า SSID เปลี่ยนจริง (ผู้ใช้ยังไม่สลับก็วัดได้) · กราฟ monitor ชั่วโมงเดียวแท่งเต็มเสมอ)
**เสร็จเมื่อ:** เทียบ 2 เครือข่ายจริงได้ และ monitor ข้ามคืนแล้วถาม agent ว่า "ช่วงไหนแย่สุด" ได้คำตอบที่อ้างตัวเลขจริง
**สถานะ (2026-12-07):** ฝั่งโค้ดปิดแล้ว (เทส 809 ผ่าน · ลอง qwen3:8b กับข้อมูลสมมติ 8 สถานการณ์ผ่าน) · **ยังไม่ผ่านเงื่อนไขข้างบน** — รอ Matcha: ตั้ง OLLAMA_CONTEXT_LENGTH=8192 → เทียบหอ/hotspot จริงอีกรอบ → monitor ข้ามคืน → ถาม "ช่วงไหนแย่สุด" แล้วส่งผลมาตรวจ · ยังไม่มีคำสั่งหยุด monitor (ใช้ `Stop-Process -Id <pid>`)

### Phase 5 — Knowledge Base + Explain Mode + Report (1–2 วัน)
**Concept ที่สอน (ฝั่ง AI):** RAG แบบเล็กสุด — ค้นเอกสารก่อนตอบเพื่อลดการมั่วของโมเดลเล็ก
- [x] `docs/kb/`: ไฟล์ Markdown ภาษาไทย ~20–30 concept (เขียนจาก Section 2 + Glossary) — **Matcha ช่วยเขียน/ตรวจบางไฟล์ = ได้ทบทวนความรู้** (ทำแล้ว 28 หน้า · เทสคำถามจริง 32 ข้อ → หน้าอันดับ 1 · ห้ามชื่อ tool · ≤ 28 บรรทัด · **รอ Matcha ตรวจบางหน้า**)
- [x] `kb.py` + `lookup_concept`: ค้นแบบ keyword/BM25 (ไม่ต้องใช้ embedding ก็พอ) คืน 1–3 ส่วนที่เกี่ยวข้อง — ใช้คำค้นในหน้า (ไทยไม่เว้นวรรค) · คำถามที่มี "คืออะไร/หมายถึง/ต่างกัน/อธิบาย" โค้ดค้นให้ก่อนถามโมเดล (ลองจริง: โมเดลไม่ค้นเอง)
- [x] `--explain` / `/explain on`: ก่อนแต่ละ tool แสดง 🔍 กำลังทำอะไร / 🤔 ทำไม → หลังรัน 📊 ผลแปลว่าอะไร (ทำใน Phase 3 · Phase 5 เติมคำอธิบาย tool กลุ่ม history ที่ขาด + เทสบังคับครบทุก tool)
- [x] `/save` และ `show_report`: export Markdown — ไว้ใส่ portfolio หรือแนบแจ้งผู้ดูแลเครือข่าย (ทำใน Phase 3 · `/save share` บัง IP / ชื่อ Wi-Fi)
- [x] แสดงสถิติท้ายแต่ละ turn (เมื่อ `--debug`): จำนวน tool calls, tokens, เวลาที่โมเดลใช้ (`nta chat --debug` → 🐞 tool · รอบโมเดล · เวลา · context ประมาณ · token ที่โมเดลเขียน)
**เสร็จเมื่อ:** ถามคำถามความรู้แล้ว agent อ้างอิง kb ทุกครั้ง, มือใหม่อ่าน output `--explain` แล้วเข้าใจ (Matcha ตัดสิน)
**สถานะ (2026-12-07):** ฝั่งโค้ดปิดแล้ว (เทส 933 ผ่าน) · ลอง qwen3:8b: "ปิง/NAT/DNS คืออะไร" และ "ทำไมเล่นเกมแล้ววาร์ป" ตอบตาม kb (โค้ดค้นให้ก่อน รวมคำถาม "ทำไม…") · "ทำไมเน็ตหอช้า ช่วยดูหน่อย" ได้หน้า kb แล้วยังถามกลับ/วัดต่อ · **Matcha ตัดสิน: อ่าน `--explain` เข้าใจ ✅** → ปิด Phase 5 · ยังค้าง: Matcha ตรวจหน้า kb บางหน้า (ทำระหว่าง Phase ถัดไปได้)

### Phase 6 — Network Lab + Conversation Eval (2–3 วัน, แนะนำมาก)
**Concept ที่สอน:** Docker network, container = เครื่องแยก, DNS server, firewall (iptables), `tc netem`
- [ ] `lab/docker-compose.yml`: `client` (มี NTA), `dns` (dnsmasq), `web` (nginx), `gameserver` (TCP/UDP echo ที่ **ไม่ตอบ ping**), `router` (container ทำหน้าที่ gateway); `client` เรียก Ollama ผ่าน `host.docker.internal:11434` (Linux เพิ่ม `extra_hosts: ["host.docker.internal:host-gateway"]`)
- [ ] สคริปต์ scenario (ทำให้พัง + reset):

| Scenario | ทำให้พังยังไง | ต้นเหตุที่ถูก |
|---|---|---|
| `dns_down` | หยุด container dns | DNS |
| `wrong_dns` | dnsmasq ตอบ IP ผิด | DNS (ชื่อชี้ IP ผิด) |
| `port_blocked` | iptables DROP port 80 ที่ web | firewall/transport |
| `web_500` | nginx คืน 500 | application |
| `no_gateway` | ลบ default route ใน client | local network |
| `lan_jitter` | `netem delay 20ms 15ms loss 2%` ที่ client (`cap_add: NET_ADMIN`) | Wi-Fi/LAN (ช่วง A) |
| `isp_slow` | delay 150ms ที่ `router` ฝั่งออกนอก | ISP (ช่วง B) |
| `far_server` | delay 200ms เฉพาะเส้นทางไป gameserver | ระยะทาง/routing (ช่วง C) |
| `bufferbloat` | `netem rate 5mbit limit 1000` | bufferbloat |
| `low_bandwidth` | rate 2mbit, latency ปกติ | bandwidth |
| `slow_dns` | delay 800ms ที่ dns | DNS ช้า |
| `udp_blocked` | iptables DROP UDP ขาออก (ยกเว้น DNS) | UDP ถูกบล็อก → เกมมีปัญหาแม้เว็บปกติ |
| `compare_two` | สร้าง network 2 วง (ดี/แย่) ให้ client สลับได้ | ใช้ทดสอบบทสนทนาเทียบเครือข่าย |

**สคริปต์:** `lab/scenarios.py list | apply <ชื่อ> | reset` (12 ตัวพร้อม · far_server ใช้ web.lab.test แทน gameserver เพราะช่วง C วัดด้วย ping) · speed server ของ lab = `https://speed.lab.test` (client ตั้ง env `NTA_SPEED_URL` · ไม่ทำใบรับรองปลอมของ speed.cloudflare.com) · ยังขาด: compare_two
**bufferbloat / low_bandwidth (ดูด้วย tool โดยตรง):** bufferbloat → เกรด F (+440 ms), ↓ 3.9 Mbps ✅ · low_bandwidth → เกรด B (+30 ms), ↓ 1.6 Mbps ✅ — แยกออกจากกันได้ · จุดเล็ก: ข้อความ "ถึงเพดาน data" ไม่บอกว่าทิศไหน (เคสนี้คือ upload)
**ผลรอบแรก — rule engine `--summary` (2026-12-07): 8/10 ถูก** · ❌ `wrong_dns`: dns_lookup เห็น IP ไม่ตรง 1.1.1.1 แต่ถือว่าเป็น CDN → engine โทษ TCP/firewall · ❌ `isp_slow`: ช่วง B +150 ms พอดีเกณฑ์ `slow_ms` (> 150) → ยังเขียว (1.1.1.1 เป็น anycast ปกติ 5–30 ms ควรมีเกณฑ์ช่วง B แยก?) · จุดเล็ก: lan_jitter บนเครื่องสาย LAN ได้คำแนะนำ "สัญญาณแรงแต่ยังแย่" ทั้งที่อ่าน Wi-Fi ไม่ได้
**หลังแก้ (Matcha เลือก "Fix both"): 10/10** · wrong_dns: TCP พัง + IP จาก DNS เครื่องไม่ซ้ำกับ 1.1.1.1 เลย → โทษ DNS พร้อมคำสั่งยืนยัน · isp_slow: เกณฑ์ช่วง B แยก `isp_warn_ms` = 80 · ช่วง A ไม่รู้สัญญาณ → คำแนะนำกลางๆ (สาย/Wi-Fi/เครื่องอื่น)

- [ ] `lab/run_eval.py`: แต่ละ scenario ส่งข้อความผู้ใช้ตามสคริปต์ (รวมตอบคำถามกลับและ "พร้อม" อัตโนมัติ) × (rule engine, `qwen3:4b`, `qwen3:8b`, โมเดลอื่นที่อยากลอง) → ตาราง: ระบุต้นเหตุถูกไหม, จำนวน tool calls, เวลา, guardrail ต้องช่วยกี่ครั้ง, ตัวเลขใน report ตรงกับผล tool ไหม (ตรวจการมั่ว)
**เสร็จเมื่อ:** agent ถูก ≥ 10/12 scenario วินิจฉัย และทำ `compare_two` ได้จบ — เก็บผลใน README

### Phase 7 — Web Chat UI (2 วัน, สำหรับสาย web)
- [ ] FastAPI: `POST /chat` + Server-Sent Events stream: ข้อความ, ⚙️ tool calls, 📋 แผน, 🧾 report; session แยกต่อแท็บ
- [ ] หน้าเว็บเดียว: กล่องแชท, timeline tools (✅/⚠️/❌), ปุ่มยืนยัน tool ⚠️, หน้ารายการ snapshots + กราฟ monitor
- [ ] **ผูกกับ `127.0.0.1` เท่านั้น** (ห้ามให้เครื่องอื่นสั่ง ping/traceroute ผ่านเครื่องเรา) + อธิบายว่าทำไม
**เสร็จเมื่อ:** demo บทสนทนา "หอ vs hotspot" ผ่านเบราว์เซอร์ได้ครบ

### Phase 8 — Polish สำหรับ Portfolio (1 วัน)
- [x] README: บทสนทนา demo (ข้อความจากรันจริงใน lab), architecture diagram, ตารางผล eval, ส่วน "Security design" และ "Why local LLM" — GIF ให้ Matcha อัดหน้าจอเอง
- [x] GitHub Actions: ruff + pytest
- [x] เขียน resume bullets (Section 12)

**Stretch goals:** Wi-Fi channel scan (ดูว่าช่องไหนแออัด), เช็ค MTU, SSH เข้า router แบบ read-only (Netmiko), แจ้งเตือนเมื่อเน็ตหลุดเป็นช่วงๆ, รองรับภาษาอังกฤษ

---

## 9. Testing Strategy
- **Unit:** parser ทุกตัวเทสด้วย fixture 3 OS, validation เทส input อันตราย, สถิติ latency/jitter, `compare_snapshots`
- **Rule engine:** mock ToolResult ครอบทุกกิ่ง
- **Agent session:** fake OpenAI-compatible client ที่คืน tool_calls ตามสคริปต์ + บทสนทนาใน `tests/dialogs/*.yaml` — ไม่เรียก Ollama จริงใน CI
- **Store:** SQLite ใน memory (`:memory:`)
- **Integration:** `nta check` / `nta perf` / `nta chat` บนเครื่องจริง (manual)
- **Eval:** Docker lab Phase 6
- เริ่มเทสกับเคสเล็กก่อนเสมอ (1 tool / 1 scenario / 1 บทสนทนา) แล้วค่อยรันทั้งชุด

---

## 10. กติกาการทำงานสำหรับ Claude (Teach Mode) ⭐

Claude ที่รับงานนี้ต้องทำตามนี้ตลอดโปรเจค:

**ภาษาและการอธิบาย**
1. สื่อสารเป็น **ภาษาไทย** คงศัพท์เทคนิคเป็นภาษาอังกฤษ และอธิบายความหมายเป็นไทยในครั้งแรกที่ใช้
2. **ก่อนเริ่มแต่ละ Phase:** อธิบาย concept ที่จะใช้ (ดู "Concept ที่สอน") 3–8 บรรทัด พร้อมการเปรียบเทียบง่ายๆ
3. **ก่อนรันคำสั่งใดๆ:** บอกว่าคำสั่งนี้ทำอะไร 1 บรรทัด
4. **หลังรันคำสั่ง network (ping, dig, traceroute ฯลฯ):** แปลผล output ทีละส่วนที่สำคัญ
5. **ก่อนเขียนไฟล์ใหม่:** บอกว่าไฟล์นี้มีหน้าที่อะไรในภาพรวม (อ้างอิง diagram Section 3)

**วิธีเขียนโค้ด**
6. ทำทีละส่วนเล็ก — 1 tool / 1 ไฟล์ ต่อรอบ, แก้ไฟล์เดิมด้วย diff เล็กๆ ไม่เขียนใหม่ทั้งไฟล์
7. เทสกับเคสเล็กก่อน แล้วค่อยรันทั้งชุด
8. ทำตาม **กฎความปลอดภัย 8 ข้อใน Section 7** เสมอ
9. ถ้าอยู่ใน sandbox ที่ ping/traceroute/Ollama ใช้ไม่ได้ ให้บอก Matcha ตรงๆ และให้ Matcha รันบนเครื่องตัวเองแล้ววาง output กลับมา
10. ก่อนใช้ฟีเจอร์ของ Ollama/ไลบรารีที่อาจเปลี่ยนเวอร์ชัน (context length, tool calling, STUN library) ให้ตรวจ docs ล่าสุดก่อน

**จังหวะการทำงาน**
11. จบแต่ละ Phase ต้อง:
    - สรุปสั้นๆ ว่าทำอะไรไป
    - ให้คำสั่งที่ Matcha **ลองรันเอง** 1–3 คำสั่ง
    - ถาม **คำถามทบทวน 2 ข้อ** (เช่น "ถ้า ping router กระตุก แต่ ping 1.1.1.1 ก็กระตุกพอๆ กัน ปัญหาน่าจะอยู่ช่วงไหน?")
    - เพิ่มบันทึกใน `docs/learning-log.md` (concept ที่ได้เรียน + คำถามที่ Matcha ถาม)
    - `git commit` ด้วย message ที่บอก Phase
    - **รอ Matcha ตอบ/ยืนยันก่อนเริ่ม Phase ถัดไป**
12. ถ้า Matcha ถามนอกเรื่องเกี่ยวกับ network ให้ตอบให้เข้าใจก่อน แล้วค่อยกลับมาทำงานต่อ

---

## 11. Glossary (อ้างอิงเร็ว — ใช้เป็นต้นฉบับของ `docs/kb/` ด้วย)
| คำ | ความหมายสั้นๆ |
|---|---|
| ARP | วิธีหา MAC address จาก IP ในวง LAN เดียวกัน |
| ASN | หมายเลขเครือข่ายของ ISP/องค์กรบนอินเทอร์เน็ต |
| CGNAT | ISP ทำ NAT ซ้อนอีกชั้น ผู้ใช้หลายคนใช้ public IP เดียว |
| CIDR `/24` | บอกขนาด subnet — `/24` = 256 address |
| Captive portal | หน้า login ก่อนใช้ Wi-Fi สาธารณะ/หอ |
| hop | router 1 ตัวที่ packet ผ่าน |
| MTU | ขนาด packet ใหญ่สุดที่ส่งได้ (ปกติ 1500 bytes) |
| NAT type | ระดับความเข้มงวดของ NAT (Open/Moderate/Strict) มีผลกับเกมออนไลน์ |
| p95 | ค่าที่ 95% ของการวัดต่ำกว่านี้ — ดู "ช่วงแย่" ได้ดีกว่าค่าเฉลี่ย |
| QoS / Traffic shaping | การจัดลำดับ/จำกัดความเร็วของ traffic บางประเภท |
| resolver | DNS server ที่เครื่องเราถาม |
| STUN | โปรโตคอลถาม server ภายนอกว่า "โลกเห็น IP:port ของเราเป็นอะไร" ใช้ตรวจ NAT |
| TTL | จำนวน hop สูงสุดของ packet — traceroute ใช้หลักนี้หาเส้นทาง |
| TCP handshake | SYN → SYN-ACK → ACK การ "จับมือ" ก่อนคุยกัน |
| Timeout | ไม่มีใครตอบเลย — มักโดน firewall DROP หรือไปไม่ถึง |
| Connection refused | เครื่องตอบว่า "ไม่มีบริการที่ port นี้" (ต่างจาก timeout!) |

---

## 12. Resume Bullets (อัปเดตด้วยผลจริง — Phase 8, 2026-12-07)
- Built a fully local, offline-capable conversational AI agent for network troubleshooting (Python, Ollama + Qwen3 8B, OpenAI-compatible function calling) that asks clarifying questions, plans investigations and runs 25 read-only diagnostic tools — Wi-Fi, gateway, DNS, TCP/UDP/NAT, HTTP/TLS, per-segment latency and bufferbloat — with output parsers for Windows, macOS and Linux.
- Added measurement memory (SQLite snapshots and scheduled monitoring) so the agent compares networks — e.g. dorm Wi-Fi vs. mobile hotspot — and finds the worst hour of the night from real data.
- Raised the root-cause accuracy of a local 8B model from 7/12 to 10/12 in a fault-injection lab by letting a deterministic rule engine (12/12) diagnose and the LLM explain, combined with lazy tool groups, loop and call limits, context compaction and a fact-checker that flags numbers not found in tool output.
- Designed a security-first tool layer: argument-list subprocesses (no shell), strict target validation, hard limits, user confirmation for data-heavy or data-sharing tests, and safety rules enforced in code because a full context window silently drops the system prompt.
- Built a Docker fault-injection lab (12 scenarios plus a two-network comparison — DNS failure, wrong DNS answers, blocked ports and UDP, HTTP 500, LAN jitter, slow ISP, bufferbloat, low bandwidth — using tc netem and iptables) with a scripted-user evaluation driver.
- Shipped a 127.0.0.1-only FastAPI web chat that streams plans and tool calls over SSE, hardened against DNS rebinding, CSRF, clickjacking and XSS, with an SVG monitoring graph; 1,149 pytest tests run in GitHub Actions CI on Linux and Windows.
