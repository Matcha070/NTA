# Learning Log — NTA

บันทึกสิ่งที่ได้เรียนในแต่ละ Phase (concept + คำถามที่ถาม + คำตอบทบทวน)

---

## Phase 0 — Setup (2026-12-03)

### Concept ที่ได้เรียน
- **virtual env (`.venv`)** — กล่องแยกไลบรารีของแต่ละโปรเจค ไม่ปนกัน
- **`pyproject.toml`** — บัตรประจำตัวโปรเจค: ชื่อ, dependencies, คำสั่ง `nta`
- **`.env` / `.gitignore`** — เก็บค่าตั้งค่าแยกจากโค้ด และไม่เอาความลับ/ผลวัด network ขึ้น git
- **localhost / 127.0.0.1** — "เครื่องเราเอง" ข้อมูลไม่ออกนอกเครื่อง
- **port** — เลขห้องของบริการ เช่น Ollama รอที่ `11434`; `curl http://localhost:11434/api/tags` = เคาะห้อง 11434 ขอรายชื่อโมเดล
- **ipconfig** — IPv4 `192.168.1.181/24` (private), gateway `192.168.1.1`, IPv6 global + temporary + link-local (`fe80::`), adapter ที่ `Media disconnected`
- **ping** — `time` = latency, `TTL` ลดทีละ hop (router ตอบ TTL=64 = ติดกับเรา, 1.1.1.1 ตอบ TTL=55 ≈ 9 hop), loss
- **jitter** = ค่าเฉลี่ยของ |ครั้งนี้ − ครั้งก่อน| → เห็นปัญหาที่ค่าเฉลี่ยซ่อนไว้

### ผลวัดจริงครั้งแรก (Wi-Fi บ้าน, ping 10 ครั้ง วัดทีละอัน)
| ปลายทาง | min / avg / max | jitter | loss |
|---|---|---|---|
| router `192.168.1.1` (ช่วง A) | 9 / 12 / 20 ms | ~4 ms | 0% |
| `1.1.1.1` (ช่วง A+B) | 19 / 56 / 129 ms | ~36 ms | 0% |

→ ช่วง A ใช้ได้ (แต่ช้ากว่าสายเล็กน้อย), **jitter ก้อนใหญ่เกิดหลัง router** = ช่วง B (ISP / ขาออกของ router / มีคนในบ้านแย่ง bandwidth) — ยังสรุปไม่ได้เพราะวัดไม่พร้อมกันและแค่ 10 ครั้ง

### ข้อสังเกตสำหรับโค้ด
- เครื่องมี **Radmin VPN** ที่มี default gateway ของตัวเอง (`26.0.0.1`) → `get_default_gateway` (Phase 1A) ต้องรองรับหลาย gateway และเลือกตาม metric / ตัวที่เป็น Wi-Fi/LAN จริง
- `segment_latency` (Phase 1B) ต้องวัดทุกช่วง **พร้อมกัน** ถึงจะเทียบกันแฟร์

### คำถามที่ Matcha ถาม
- "ไหนอธิบายสิ" → อธิบาย ipconfig/ping ทีละบรรทัด

### คำถามทบทวน
1. ถ้า ping router กระตุก แต่ ping 1.1.1.1 ก็กระตุกพอๆ กัน ปัญหาน่าจะอยู่ช่วงไหน?
   - Matcha: "router — มีการใช้ traffic เยอะในบ้าน" → ถูกครึ่งหนึ่ง ✅ ฝั่งในบ้านถูก
   - เฉลย: **ช่วง A (เครื่อง ↔ router = Wi-Fi/LAN)** เพราะกระตุกตั้งแต่ hop แรก แล้ว 1.1.1.1 แค่ "ติด" อาการมาด้วย ต้นเหตุที่พบบ่อย: สัญญาณอ่อน, คลื่นกวน/ช่องชน, อุปกรณ์อื่นแย่งเวลาออกอากาศ Wi-Fi
   - ถ้าคนในบ้านโหลดหนักจนคิวขาออกล้น (bufferbloat) มักเห็นที่ **ช่วง B** แทน (router นิ่ง แต่ 1.1.1.1 พุ่ง) — ซึ่งตรงกับผลวัดจริงของเราวันนี้
2. ถ้า `curl http://localhost:11434/api/tags` ได้ "connection refused" แปลว่าอะไร และทำไมทำงานได้แม้ถอด Wi-Fi?
   - Matcha: "ไม่รู้" → เรียนจาก demo
   - **refused** = เครื่องปลายทางตอบกลับทันทีว่า "ไม่มีใครรอที่ port นี้" → Ollama ไม่ได้เปิด (ต่างจาก **timeout** = ไม่มีใครตอบเลย มักโดน firewall ทิ้ง)
   - demo: `curl localhost:11435` → `(7) Failed to connect ... after 21 ms` (ปฏิเสธเร็ว)
   - `netstat -ano` เห็น `127.0.0.1:11434 LISTENING` → Ollama รอเฉพาะ **loopback** = เครื่องอื่นต่อเข้ามาไม่ได้ (ตรงกฎความปลอดภัยข้อ 6)
   - **localhost = loopback** adapter เสมือนในระบบปฏิบัติการ ข้อมูลไม่ผ่านการ์ด Wi-Fi เลย → ใช้ได้แม้เน็ตล่ม = เหตุผลที่ NTA ใช้ local LLM

---

## Phase 1A — Connectivity tools (เริ่ม 2026-12-03)

### validation.py
- **command injection** (`google.com; rm -rf /`) กัน 2 ชั้น: ไม่ใช้ shell (ส่งคำสั่งเป็น list) + ตรวจรูปแบบ target
- **argument injection** (`-t`) — แม้ไม่ใช้ shell ถ้า target ขึ้นต้นด้วย `-` โปรแกรมจะคิดว่าเป็น option
- **allowlist ดีกว่า denylist** — รับเฉพาะรูปแบบที่ถูก (IP / hostname RFC 1123) แทนการไล่ห้ามตัวอักษร
- `999.1.1.1` หน้าตาเหมือน hostname ที่ถูก → ต้องกฎเพิ่ม "ท่อนสุดท้ายห้ามเป็นตัวเลขล้วน"
- **TDD**: เขียนเทสก่อน → เห็นมันพัง → เขียนโค้ดให้ผ่าน

### get_interfaces
- **adapter** up/down, จริง (physical) vs เสมือน (VPN, loopback)
- **IP + subnet mask** `/24` = 24 bit แรกเป็น "ชื่อซอย"; **DHCP** = router แจก IP; **APIPA** `169.254.x.x` = DHCP ไม่ตอบ
- 🪤 กับดักที่เจอจากเครื่องจริง: Windows ใส่ `169.254.x.x` ค้างไว้ใน adapter ที่ **down** ด้วย → ต้องดู APIPA เฉพาะ adapter ที่ up ไม่งั้นเตือนผิดตลอด
- `speed_mbps: 1201` ของ Wi-Fi = **link rate** (ความเร็วคุยระหว่างเครื่องกับ router) ≠ ความเร็วเน็ตจริง

### get_default_gateway
- **routing table** = ป้ายบอกทาง; **default route `0.0.0.0/0`** = ป้าย "ที่อื่นทั้งหมด" → ชี้ไปที่ **default gateway**
- **metric** = ค่าเหนื่อย มีหลาย default route → ใช้อันที่ต่ำสุด (เครื่องเรา: Wi-Fi 30 ชนะ Radmin VPN 9257)
- **longest prefix match** — ป้ายที่เจาะจงกว่าชนะ (`26.0.0.0/8` ชนะ `/0` สำหรับปลายทาง 26.x)
- **on-link** = ปลายทางอยู่วงเดียวกัน ส่งตรงไม่ต้องผ่าน router
- parser จับ "รูปแบบแถว" แทนหัวตาราง → ใช้ได้กับ Windows ภาษาไทย
- `run_command()` = ทางเดียวที่รันคำสั่งระบบ: list เท่านั้น, timeout ≤ 30, decode ด้วย OEM codepage บน Windows
- 🔒 fixture ต้องปิดบังข้อมูลส่วนตัว (MAC, public IPv6, IP ของ VPN) ก่อน commit

### ping_host
- **ICMP** = ข้อความแจ้งเตือนของ network (ไม่มี port); ping = Echo Request → Echo Reply
- **TTL เริ่มต้นต่างกันตาม OS**: 64 (Linux/router), 128 (Windows), 255 → github.com ตอบ TTL=111 ≈ 17 hop
- เดาผิดว่า github บล็อก ping — **การบล็อกขึ้นกับ server ที่เจอ** ต้องวัดจริง ห้ามสมมติ
- 🪤 Windows: ping IP ที่ไม่มีในวง → `Reply from <เครื่องเรา>: Destination host unreachable` แต่สรุปว่า **Received=2, 0% loss, exit 0**! (เครื่องถาม **ARP** "ใครคือ .250" แล้วไม่มีใครตอบ)
  → parser นับเองเฉพาะบรรทัดที่มี TTL + ms, ไม่เชื่อสรุปของ OS, ไม่ผูกภาษา (ใช้ได้กับ Windows ไทย)
- ทำ DNS เองก่อน ping → แยก "ปัญหา DNS" ออกจาก "ไปไม่ถึง" ได้ชัด
- เทส jitter ด้วยตัวเลขการบ้าน Phase 0: 27, 93, 124, 42 → **59.7 ms** ✅

### วัดซ้ำ (บ่ายวันเดียวกัน, 10 ครั้ง)
| ปลายทาง | ครั้งแรก (Phase 0) | ครั้งนี้ |
|---|---|---|
| router | avg 12 · jitter ~4 | avg 3 · jitter 0 |
| 1.1.1.1 | avg 56 · jitter ~36 | avg 20 · jitter 2 |
→ เน็ตเดียวกัน คนละช่วงเวลา ผลต่างกันมาก = เหตุผลที่ต้องมี **monitor หลายช่วงเวลา** (Phase 4) ก่อนสรุปว่าเน็ตแย่

### dns_lookup
- **DNS** = สมุดโทรศัพท์ ชื่อ → IP; **resolver** = พนักงานรับสายที่เครื่องถาม (router / ISP / 1.1.1.1)
- record **A** = IPv4, **AAAA** = IPv6, **CNAME** = ชื่อเล่น; **NXDOMAIN** = ไม่มีชื่อนี้ ≠ **timeout** = ไม่มีใครตอบ
- DNS ใช้ **UDP port 53**; `Non-authoritative answer` = ตอบจากคนกลาง ไม่ใช่เจ้าของชื่อ (ปกติ)
- **CDN**: github.com ได้คนละ IP ทุกครั้งที่ถาม → ไม่ใช่ความผิดปกติ; ที่ผิดปกติคือได้ **IP ภายใน** (captive portal / DNS กรองเว็บ)
- 🪤 dnspython อ่าน DNS ของ adapter ที่ down มาด้วย (`192.168.32.1` ค้างจาก Ethernet) → บันทึก `answered_by` ไว้ดูว่าใครตอบจริง
- ⚠️ ข้อจำกัด: tool ทดสอบ DNS ของ router (IPv4) แต่ Windows เครื่องนี้ใช้ DNS ของ ISP ผ่าน IPv6 เป็นหลัก (เห็นจาก nslookup)

### 🔍 การสืบสวน: "DNS ของ router timeout"
1. tool รายงาน router timeout 2 ครั้ง → **ก่อนเชื่อ ต้องตรวจว่า tool มีบั๊กไหม**
2. ทดลองแยกตัวแปร: dnspython โหมด system vs ระบุ server เอง (5 รอบ) และ tool ที่ถามพร้อมกัน (3 รอบ) → ✅ หมด = โค้ดไม่มีบั๊ก
3. เจอบั๊กจริงอีกจุดระหว่างทาง: ข้อความ "ถามไม่ได้ทั้งสองที่" ผิดเมื่อ 1.1.1.1 ตอบ NXDOMAIN → เขียนเทสก่อนแล้วแก้
4. ค้นพบ: **router ตัวนี้ไม่ตอบเมื่อคำตอบเป็น "ไม่มี"** (NXDOMAIN และ AAAA ว่าง) แต่ 1.1.1.1 ตอบทันที → พิมพ์ชื่อผิด = รอ timeout หลายวิ
5. github.com timeout ครั้งแรกอธิบายด้วยข้อ 4 ไม่ได้ → น่าจะ router สะดุดชั่วขณะ (ยืนยันไม่ได้ อาการหายแล้ว)

### tcp_port_check
- **TCP handshake** 3 จังหวะ: SYN → SYN-ACK → ACK (เหมือนโทรศัพท์ "ฮัลโหล" / "ได้ยิน" / "เริ่มคุย")
- **open** (SYN-ACK) / **refused** (RST = ไม่มีบริการ) / **timeout** (เงียบ = firewall DROP) / **unreachable** (ไม่มีเส้นทาง)
- เวลาจับมือ ≈ 1 RTT → วัด latency ได้แม้ server บล็อก ping (ใช้ใน `tcp_latency` Phase 1B)
- 🪤 Windows: connect ไป port ที่ปิดบน localhost ใช้ ~2 วินาที (Windows ลองใหม่หลังโดน RST) → refused ไม่ได้เร็วเสมอไป
- เทสใช้ **socket จริงบน 127.0.0.1** (เปิด server จิ๋ว / port ที่ปิดแน่นอน) — ไม่ต้องพึ่งเน็ต
- refactor: ย้าย resolver ไป `resolve.py` ใช้ร่วมกัน → รันเทส ping ซ้ำยืนยันว่าไม่พัง

| ทดสอบจริง | ผล |
|---|---|
| github.com:443 | open, จับมือ 64.8 ms |
| localhost:11434 | open (Ollama), 0.6 ms |
| localhost:11435 | refused |
| github.com:81 | timeout (firewall ของ GitHub ทิ้งเงียบ) |

### http_check
- **HTTP** request/response; status **2xx** สำเร็จ / **3xx** redirect / **4xx** ฝั่งผู้ขอ / **5xx** ฝั่ง server
- `http://github.com` → **301** `Location: https://github.com/` = บังคับไปใช้ HTTPS
- **TLS** = ซองปิดผนึก; **certificate** = บัตรประชาชนของเว็บ ตรวจ 3 อย่าง: CA ที่เชื่อถือได้ / ชื่อตรง / ไม่หมดอายุ
- ทดสอบกับ **badssl.com** (เว็บที่ตั้งใจทำบัตรเสีย): `certificate has expired`, `Hostname mismatch`, `self-signed certificate` ✅
- `httpx.MockTransport` = server ปลอมในหน่วยความจำ → เทส redirect / 503 / timeout / redirect วน ได้โดยไม่ออกเน็ต
- 🐛 บั๊กที่เจอ: timeout ตอนต่อ TCP ถูกรายงานว่า "certificate ใช้ไม่ได้" → แยก **stage** `connect` (ยังไม่เห็นบัตร) กับ `tls` (เห็นบัตรแล้วไม่ผ่าน)
- 🔎 สืบ: server ของ badssl ตอบบ้างไม่ตอบบ้าง (เคาะ 443 ติดกัน: open / timeout / timeout) → ไม่ใช่บั๊กของเรา
- 💡 TCP ส่ง SYN ซ้ำหลังรอ ~3 วิ → timeout 3 วิพอดีจะตัดก่อน SYN รอบสอง (ปรับค่าเริ่มต้น tcp_port_check ใน Phase 2)

### traceroute
- **TTL trick**: ส่ง packet ที่ TTL = 1, 2, 3, … → router ตัวที่ TTL หมดตอบ "Time Exceeded" กลับมา → รู้ว่า hop ที่ n คือใคร (เหมือนส่งจดหมายที่บอกบุรุษไปรษณีย์คนที่ n ให้ส่งกลับมาบอกชื่อ)
- `* * *` = router ตัวนั้นไม่ตอบ ≠ ทางขาด ถ้า hop ถัดไปยังตอบได้ (บ้าน Matcha: hop 2 เงียบเสมอ แต่ไปถึง 1.1.1.1 ได้)
- **hop ที่ช้าแต่ hop ถัดไปเร็ว** = router ตอบช้าเอง (ให้ความสำคัญกับการตอบ traceroute ต่ำ) ไม่ใช่คอขวด
  → ใช้ "เวลาต่ำสุดจาก hop นี้ไปจนสุดทาง" (suffix min) หาจุดที่เวลา **เพิ่มแล้วไม่ลดลงอีก** = จุดที่ช้าจริง
- เส้นทางขาไปกับขากลับอาจคนละทาง (**asymmetric routing**) → เวลาแต่ละ hop เป็นแค่ตัวบ่งชี้ ไม่ใช่ค่าที่แม่นยำ
- **CGNAT** (100.64.0.0/10) = ISP ให้ลูกค้าหลายบ้านแชร์ IP สาธารณะเดียว
- Windows `tracert` อาจนานเกิน 30 วิ → ปรับเวลารอต่อ probe ตามจำนวน hop (15 hop → 600 ms) และเมื่อเกินเวลา **ยังเก็บ hop ที่ได้มาแล้ว** (`partial_output`)
- Linux ไม่มี `traceroute` → ใช้ `tracepath` แทน (parser อ่านได้ทั้งคู่ เพราะดูแค่ เลข hop / IP / ms / `*`)
- 🐛 บั๊กที่เจอตอนรันจริง: ใส่ `--hops 6` แล้ว hop 6 ยังตอบอยู่ แต่ tool บอกว่า "เงียบ" → แยกกรณี **ครบโควตา hop** (แนะนำเพิ่ม `--hops`) ออกจาก **เงียบจริง**

| ทดสอบจริง | ผล |
|---|---|
| `nta tool traceroute 1.1.1.1` | ✅ ถึงใน 11 hop · 18 ms · hop 2 ไม่ตอบ |
| `nta tool traceroute 192.0.2.10 --hops 6` | ⚠️ ครบ 6 hop แล้วยังไม่ถึง (hop สุดท้ายยังตอบ) · 7.8 วิ |
### captive_portal_check
- **Captive portal** = หน้า login ของ Wi-Fi (หอ / ร้านกาแฟ / โรงแรม) — เหมือน รปภ. หน้าหมู่บ้านที่พาทุกคนไปแลกบัตรที่ป้อมก่อน
- ตรวจด้วย **URL ตรวจเน็ตที่รู้คำตอบล่วงหน้า** (แบบที่ Windows/Android ทำเองตอนต่อ Wi-Fi):
  Google `generate_204` → **204 ว่าง** · Microsoft `connecttest.txt` → **200 "Microsoft Connect Test"**
- ผล: **ok** (ตรง) / **redirect** (ถูกพาไปหน้า login) / **modified** (ได้หน้าอื่นมาแทน) / **error** (ติดต่อไม่ได้ ≠ captive portal)
- ต้องใช้ **HTTP ธรรมดา** — HTTPS ดักแก้ไม่ได้โดยไม่ทำ cert เสีย (เชื่อมกับ http_check ที่ใบ้ว่า cert เสียอาจเพราะ captive portal)
- **ไม่ตาม redirect** — อยากรู้แค่ "ถูกพาไปไหน" และอ่านเนื้อหาแค่ 4 KB แรก
- ถามทั้ง 2 ที่ **พร้อมกัน** (thread) → ใช้เวลาเท่าตัวที่ช้าที่สุด ไม่ใช่ผลรวม
- ถ้าที่หนึ่งปกติแต่อีกที่ถูกแก้ → ไม่ใช่ captive portal แต่อาจเป็น proxy/ตัวกรองเว็บ (warn)

| ทดสอบจริง | ผล |
|---|---|
| `nta tool captive_portal_check` (บ้าน) | ✅ ไม่ติด · Google 204 / Microsoft 200 · รวม 335 ms |
| จำลองด้วย `http://github.com/` | redirect 301 → github.com (ไม่ตามไป) = หน้าตาผลเมื่อเจอ captive portal |
### nta check
- รวม tools เป็น **ชุดตรวจแบบ bottom-up** (Section 2.3): IP → gateway → ping router → ping 1.1.1.1 → captive portal → DNS → TCP 443 → HTTPS
  (เหมือนตรวจรถสตาร์ทไม่ติด: ดูแบตก่อน ถ้าแบตหมดก็ไม่ต้องไปดูหัวเทียน)
- **ข้ามขั้นที่ไม่มีประโยชน์**: ไม่มี IP → ข้ามทั้งหมด (ไม่รอ timeout เปล่า) · ไม่มี gateway → ข้าม ping router · target เป็น IP → ข้าม DNS
- exit code 1 เมื่อมี ❌ → เอาไปใช้ใน script ได้
- traceroute ไม่อยู่ในชุด (นานสูงสุด 30 วิ) → รันแยกเมื่อสงสัยเส้นทาง

| ผลจริง (google.com) | |
|---|---|
| ✅ 7 ⚠️ 1 · ~8.5 วิ | ⚠️ ping 1.1.1.1 jitter 85 ms (19–167 ms) ทั้งที่ ping router นิ่ง (9–11 ms) → ความแกว่งเกิด **หลัง router** (ฝั่ง ISP / ช่วงที่มีคนในบ้านใช้เน็ตหนัก) ไม่ใช่ Wi-Fi ในบ้าน |
### wifi_info
- Wi-Fi = คุยกับ router ทางคลื่นวิทยุ เหมือนตะโกนข้ามห้อง: ไกล/มีกำแพง = เสียงเบา
- **dBm** (ติดลบ ยิ่งใกล้ 0 ยิ่งแรง): -50 ดีมาก · -67 พอ video call · < -70 เริ่มแย่ · < -80 หลุดบ่อย
  Windows รุ่นเก่าบอกแค่ % → ประมาณ dBm = % / 2 - 100
- **ย่าน**: 2.4 GHz ไปไกล ทะลุกำแพงดี แต่ช้าและแออัด (เพื่อนบ้าน, Bluetooth, ไมโครเวฟ) · 5/6 GHz เร็วแต่ระยะสั้น
- **channel** = เลนย่อยในย่าน · **link rate** = ความเร็วสูงสุดทางทฤษฎีระหว่างเครื่องกับ router (สัญญาณอ่อน → ตก)
- parser Windows **ไม่ผูกภาษา**: จับจากรูปแบบค่า (`87%`, `-50`, `5 GHz`, `802.11ax`, หัวข้อที่มี `(Mbps)`) — เทสด้วย fixture ภาษาไทยจำลอง
- 🔒 output มีชื่อ Wi-Fi (SSID), MAC ของ router (BSSID) และ MAC เครื่อง → fixtures ใช้ค่าสมมุติทั้งหมด
- เพิ่มเป็นขั้นที่ 2 ของ `nta check` (สายช่วงแรกจากเครื่องถึง router)

| ผลจริง | |
|---|---|
| Wi-Fi บ้าน | ✅ 5 GHz ch 100 · Wi-Fi 6 (802.11ax) · -50 dBm (87%) = ดีมาก · link 1201 Mbps |
| `nta check` รอบสอง | ✅ 9/9 · ping 1.1.1.1 รอบนี้นิ่ง 14–20 ms (รอบก่อน 19–167 ms) → ความแกว่งเป็น **บางช่วงเวลา** เกิดหลัง router ไม่ใช่ Wi-Fi |

## ✅ สรุป Phase 1A
- tools 9 ตัว: get_interfaces, wifi_info, get_default_gateway, ping_host, dns_lookup, tcp_port_check, http_check, traceroute, captive_portal_check
- `nta tool <name>` รันทีละตัว (`--explain` แบบมือใหม่) · `nta check` = ชุดตรวจ bottom-up 9 ขั้นเป็นตาราง
- ความปลอดภัย: ไม่ใช้ shell, ตรวจ target ทุกครั้ง, จำกัดค่า (count/hops/port/timeout), tools อ่านอย่างเดียว
- เทส 220 ข้อ (parser ทุก OS ใช้ fixture, network ใช้ของปลอม/MockTransport)
- บทเรียนการทำงาน: รันบนเครื่องจริงเจอบั๊กที่เทสไม่จับ 3 ครั้ง (DNS NXDOMAIN, TLS stage, traceroute hop limit) → เขียนเทสก่อนแก้ทุกครั้ง

### คำถามทบทวน Phase 1A (รอ Matcha ตอบ)
1. `nta check` ได้ ✅ ping router (2 ms) และ Wi-Fi -50 dBm แต่ ⚠️ ping 1.1.1.1 jitter สูง — ปัญหาน่าจะอยู่ช่วงไหน และทำไมการย้ายเข้าใกล้ router ถึงไม่น่าช่วย?
2. ต่อ Wi-Fi ร้านกาแฟ: ping 1.1.1.1 ✅ แต่ captive portal ❌ และ HTTPS ❌ "certificate ใช้ไม่ได้" — เกิดอะไรขึ้น และทำไม ping ถึงผ่านทั้งที่เข้าเว็บไม่ได้?
### คำตอบของ Matcha (Phase 1A)
1. "เพราะปัญหาอยู่ที่ตัว server ข้างนอก" → **ถูกครึ่งหนึ่ง**: ใช่ ปัญหาอยู่ **หลัง router** (ช่วงเครื่อง→router นิ่ง, Wi-Fi -50 dBm) จึงย้ายเข้าใกล้ router ไม่ช่วย
   แต่ไม่จำเป็นต้องเป็นตัว server — ช่วง "หลัง router" รวม **สายเน็ตบ้านขาออก → ISP → อินเทอร์เน็ต → server**
   ยืนยันได้โดย ping หลายปลายทางพร้อมกัน (1.1.1.1 + 8.8.8.8): แกว่งพร้อมกัน = ปัญหาฝั่งเรา/ISP, แกว่งที่เดียว = ปลายทางนั้น
2. "ไม่รู้" → เฉลย: captive portal ตั้งกฎแยกตาม protocol — ปล่อย **ICMP (ping)** ผ่าน แต่ดัก **HTTP** ไปหน้า login
   และ HTTPS ไปเว็บไหนก็เจอ router ของร้านแทน → ยื่น cert ของ google.com ที่ถูกต้องไม่ได้ → "certificate ใช้ไม่ได้"
   บทเรียน: **ping ผ่าน ≠ เน็ตใช้ได้** ต้องตรวจหลายชั้น (เหตุผลที่ `nta check` มี 9 ขั้น)

### คำถามของ Matcha: "เปลี่ยน router ที่เชื่อม Wi-Fi แล้ว gateway จะเปลี่ยนไหม?"
- **gateway = IP ฝั่งในบ้าน (LAN) ของ router ที่เครื่องเราต่ออยู่** → ขึ้นกับว่า router ตัวนั้นตั้ง IP ไว้เท่าไหร่
- **ต่อ Wi-Fi คนละเครือข่าย** (เช่น hotspot มือถือ) → เปลี่ยนแน่นอน (Android มัก 192.168.43.1 หรือแบบสุ่ม, iPhone 172.20.10.1)
- **เปลี่ยนตัว router ใหม่** → เปลี่ยนก็ต่อเมื่อค่าเริ่มต้นต่างกัน (192.168.1.1 / 192.168.0.1 / 192.168.50.1 / 10.0.0.1 …)
  ถ้าเปลี่ยน IP ของเครื่องเราก็เปลี่ยนตาม (DHCP แจกให้ใหม่อัตโนมัติ ไม่ต้องตั้งเอง) และ MAC ของ gateway เปลี่ยนเสมอ (เครื่องใหม่)
- **เพิ่ม router ต่อจากตัวเดิมเป็นชั้นที่สอง** → gateway = ตัวใหม่ และเกิด **double NAT** · **ตั้งเป็น access point/mesh** → gateway ยังเป็นตัวเดิม
- ทดลอง: `nta tool get_default_gateway` ตอนต่อ Wi-Fi บ้าน เทียบกับตอนต่อ hotspot มือถือ
## Phase 1B — Performance + NAT
**ภาพรวม (เทียบกับถนน):** bandwidth = กว้างกี่เลน · latency = ไปกลับกี่นาที · jitter = บางเที่ยวเร็วบางเที่ยวช้า ·
bufferbloat = ถนนโล่ง แต่พอมีรถบรรทุก (คนโหลดไฟล์) ก็ต่อคิวยาวที่ด่าน (router)

### latency_monitor
- ping 4 ครั้ง = ถ่ายรูป 4 ภาพ · monitor 5–60 วิ = ถ่ายวิดีโอ → เห็น **spike** (กระตุกชั่วขณะ) ที่ 4 ภาพอาจพลาด
- **median** (เรียงแล้วหยิบตัวกลาง) — spike ดึงไม่ได้ · **p95** = 95% ของครั้งเร็วกว่านี้ (ช่วงแย่ๆ แย่แค่ไหน)
- **spike** = ช้ากว่าค่ากลาง ≥ 50 ms · กระตุกเกิน 5% ของครั้งที่วัด = เตือน, นานๆ ที = แจ้งไว้เฉยๆ
- กฎ subprocess ≤ 30 วิ แต่ monitor ได้ 60 วิ → **แบ่งเป็นก้อนละ ≤ 10 ping** รันต่อกัน (ถ้าก้อนหลังพัง เก็บผลก้อนก่อนไว้)
- การบ้านคำนวณมือ: `20, 22, 21, 180, 23, 20` → avg 47.7 · median 21.5 · jitter 64.4 (เทสใช้ชุดเดียวกัน — รอ Matcha ส่งคำตอบมาเทียบ)

| ผลจริง | |
|---|---|
| `latency_monitor 1.1.1.1 -d 30` | ✅ 30/30 · median 15 · avg 15.4 · p95 17 · jitter 0.8 · loss 0% (27 วิ) — median ≈ avg = ไม่มี spike |
## Phase 1B — segment_latency (แบ่งช่วงวัด A/B/C)
- **Concept:** ping router, 1.1.1.1 และปลายทาง *พร้อมกัน* แล้วลบ median กัน → A = Wi-Fi/LAN, B = ISP, C = ระยะทาง/server
- วัดพร้อมกัน (thread) = ทุกจุดเจอสภาพเน็ตเดียวกัน เทียบแฟร์ และเร็วขึ้น (3 จุด 10 วิ ใช้ ~9 วิ ไม่ใช่ 27)
- ไล่จากใกล้ไปไกล: **ช่วงแรกที่แย่ = ต้นเหตุ** (Wi-Fi กระตุก → ทุกจุดหลังจากนั้นกระตุกตาม)
- router ใช้เกณฑ์เข้มกว่า: > 10 ms หรือ jitter > 5 ms = ช่วง A มีปัญหา
- router ไม่ตอบ ping ≠ Wi-Fi พัง (บาง router ปิดไว้) → ดู wifi_info แทน; ปลายทางไม่ตอบ ping → ใช้ tcp_latency
- ช่วง C เป็นค่าประมาณ — google.com ได้ −0.5 ms เพราะมี server (CDN) ใกล้พอๆ กับ 1.1.1.1
- **ผลจริงที่บ้าน:** A +2 ms · B +14.5 ms · C +0 → ทุกช่วงปกติ เวลาส่วนใหญ่อยู่ที่ช่วง ISP (ธรรมชาติของการออกเน็ต)
### คำตอบของ Matcha (segment_latency + การบ้านคำนวณมือ)
- **ข้อ 1** (`A +25 ms jitter 30 · B +40 · C +60`): Matcha ตอบ "แก้ช่วง C เพราะค่ามากสุด"
  → เฉลย: แก้ **ช่วง A ก่อน** — เป็นช่วงแรกที่เกินเกณฑ์ (> 10 ms, jitter > 5 ms), แก้เองได้ในบ้าน และ jitter ของ A ไหลไปทุกจุดถัดไป
  → "ค่ามากสุด" ≠ "ต้นเหตุ": C +60 อาจเป็นแค่ระยะทางไป server (ธรรมชาติ แก้ไม่ได้นอกจากเลือก server ใกล้กว่า)
- **ข้อ 2** การบ้าน `20, 22, 21, 180, 23, 20`: avg 47.67 ✅ · median 21.5 ✅ · jitter 53.67 ❌ (เฉลย 64.4)
  → ผลรวมผลต่าง 322 ถูกแล้ว แต่หารด้วย 6 — ข้อมูล 6 ตัวมีผลต่างแค่ **5 คู่** (n − 1) → 322 / 5 = 64.4
  → spike 180 ดึง avg (47.7 vs median 21.5) และ jitter (สร้างผลต่างใหญ่ 2 คู่: 159, 157) ส่วน median แทบไม่สะเทือน
## Phase 1B — tcp_latency (วัดเวลาด้วยการจับมือ TCP)
- **Concept:** SYN → SYN-ACK ≈ 1 รอบไป-กลับ (RTT) เท่ากับ ping → ใช้แทน ping เมื่อปลายทางบล็อก ICMP (เกม, ธนาคาร, เครือข่ายหอ)
- เปรียบเทียบ: ping = กดกริ่ง (บางบ้านถอดกริ่ง) · TCP = เคาะประตูร้านที่เปิดรับลูกค้าอยู่แล้ว
- จับมือแล้ววางสายทันที ไม่ส่งข้อมูล, ทีละ 1 port, 1–10 ครั้ง, refused ครั้งแรก = หยุด (ประตูปิดแน่นอน)
- CDN: เวลาที่ได้คือถึง "ด่านหน้า" ที่ใกล้เรา ไม่ใช่ server ต้นทาง
- **เจอของจริง:** Windows ใช้ ~2.05 วิ กว่าจะรายงาน refused (ส่ง SYN ซ้ำ 2 รอบหลังได้ RST) — Linux/macOS แทบทันที
  → timeout ต้อง > 2 วิ ไม่งั้นรายงานเป็น timeout (เหมือนโดน firewall) ผิดๆ จึงตั้ง 2.5 วิ
- refactor: ดึง `connect_once` ออกจาก tcp_port_check ให้ 2 tool ใช้กฎแยก refused/timeout/unreachable ชุดเดียวกัน
- **ผลจริง google.com:** TCP median 20.3 ms vs ping avg 19.4 ms → ใกล้กันมาก; TCP ละเอียดถึงทศนิยมและวัดเร็วกว่า (0.9 vs 4.1 วิ)
## Phase 1B — network_usage (เครื่องนี้กำลังใช้เน็ตเท่าไหร่)
- **Concept:** การ์ดเครือข่ายมีตัวนับ byte สะสม (เหมือนมิเตอร์น้ำ) → อ่าน 2 ครั้งห่าง 5 วิ ลบกัน = ความเร็วตอนนี้
- **Mbps vs MB/s:** 1 byte = 8 bit → เน็ต 1000 Mbps โหลดจริง ≈ 125 MB/s (ISP ขายเป็น Mbps, Steam/Chrome แสดง MB/s)
  - คิดมือ: 625,000 byte ใน 5 วิ = 125,000 byte/วิ × 8 = 1 Mbps
- ดูก่อนวัด latency: ถ้าเครื่องโหลดอะไรอยู่ (Update, เกม, cloud sync) ping สูงเอง → อย่าเพิ่งโทษ ISP
- ยอดรวมนับเฉพาะ adapter จริง — traffic ผ่าน VPN ถูกนับที่ Wi-Fi ด้วย บวกรวมจะนับซ้ำ
- ข้อจำกัด: เห็นเฉพาะเครื่องนี้ ไม่เห็นมือถือ/ทีวีในบ้าน (ต้องดูหน้า admin ของ router)
- **ผลจริง:** ↓ 0 ↑ 0 Mbps, ไม่มี packet เสีย → เครื่องว่าง เหมาะกับการวัด
## Phase 1B — dns_benchmark (เทียบความเร็ว DNS 4 เจ้า)
- **Concept:** ถามชื่อยอดนิยม 5 ชื่อกับ DNS เครื่อง / 1.1.1.1 / 8.8.8.8 / 9.9.9.9 พร้อมกัน แล้วจัดอันดับตาม median
- ชื่อยอดนิยมอยู่ใน cache ของ resolver อยู่แล้ว → เวลาที่วัด ≈ ระยะทางไปถึง resolver
- DNS มีผลแค่ "ครั้งแรก" ที่เปิดเว็บ → ต่าง < 30 ms ไม่คุ้มเปลี่ยน; เปลี่ยน DNS ไม่ทำให้โหลดเร็วขึ้น/ปิงเกมลดลง
- **anycast:** IP เดียวมี server หลายที่ทั่วโลก — "ใกล้" ตามเส้นทางของ ISP ไม่ใช่ตามแผนที่
- tool แค่แนะนำ ไม่เปลี่ยน DNS ให้ (กฎข้อ 4)
- **ผลจริง:** DNS เครื่อง 15 ms · 1.1.1.1 17 · 9.9.9.9 21 · 8.8.8.8 45 → ไม่ต้องเปลี่ยน
  - DNS ของเครื่องเป็น IP สาธารณะของ ISP (router แจกผ่าน DHCP ตรงๆ ไม่ได้เป็นคนกลาง) — ไม่ใช่ 192.168.1.1 อย่างที่เดา
  - "Google DNS เร็วสุด" ไม่จริงเสมอ → วัดก่อนเปลี่ยน
## Phase 1B — confirm.py + bandwidth_test ⚠️
- **bandwidth vs latency:** bandwidth = ความกว้างท่อ (Mbps), latency = เวลาน้ำไหลถึงปลายท่อ — คนละเรื่อง (plan 2.4)
- **วิธีวัด:** โหลด/ส่งข้อมูลขยะกับ speed.cloudflare.com ให้เร็วที่สุด นับ byte ÷ เวลา × 8 → Mbps
- **4 การเชื่อมต่อพร้อมกัน:** TCP เส้นเดียวต้องรอ ACK เป็นช่วงๆ เติมท่อกว้างไม่เต็ม — speed test ทุกเจ้าเปิดหลายเส้น
- **⚠️ confirm.py:** tool ที่ใช้ data เยอะ/ส่งข้อมูลออก ต้องถาม y/n ทุกครั้ง; ไม่ตอบ/รันจาก script = ไม่ยอม; `--yes` = ผู้ใช้ยืนยันล่วงหน้าเอง
- เพดาน: ≤ 10 วิ/ทิศ, ↓ ≤ 250 MB, ↑ ≤ 50 MB (รวม ~300 MB)
- **ความเป็นส่วนตัว:** server ส่ง public IP ของเรากลับมาใน header `cf-meta-ip` → ไม่เก็บ (มีเทสกันไว้) เก็บแค่รหัสศูนย์ข้อมูลท้าย `cf-ray` (เช่น BKK)
- **บั๊กที่เทสจับได้:**
  - ปัดเวลาเป็น 2 ตำแหน่ง "ก่อน" หาร → server เร็วมากได้ 0.0 วิ → รายงานว่าต่อไม่ได้ (ปัดตอนแสดงผลเท่านั้น)
  - Rich กิน `[y/N]` เป็น markup → ต้องใช้ `markup=False` ตอนถาม
- ยังไม่ได้วัดจริง (รอ Matcha ตัดสินใจเรื่อง data)- **ผลจริงที่ Matcha รันเอง:** ↓ 492.6 Mbps (≈ 61.6 MB/s) · ↑ 258.3 Mbps · server BKK · ชนเพดาน data ใน 4 วิ
  - Wi-Fi link rate 1201 Mbps > 492 → คอขวดคือแพ็กเกจ ISP ไม่ใช่ Wi-Fi
  - วัดสั้น (4 วิ) รวมช่วง TCP slow start (ค่อยๆ เร่ง) → ค่าจริงอาจสูงกว่านิดหน่อย
- **บั๊กจากผลจริง:** บอก upload ≤ 50 MB แต่ใช้ 56 MB — 4 เส้นเห็นว่ายังไม่เต็มแล้วเริ่มส่งพร้อมกัน (เหมือน 4 คนเดินเข้าลิฟต์พร้อมกัน)
  → แก้ด้วย "จองโควตาก่อนส่ง" (lock + reserve) · download เกินได้แค่ ~0.26 MB จึงแก้ข้อความเป็น ~250 MB ให้ตรงความจริง
## Phase 1B — bufferbloat_test ⚠️ (ปิงตอนว่าง vs ตอนเน็ตเต็ม)
- **Concept:** router มีคิว (buffer) ใหญ่เกิน → ตอนมีคนโหลดเต็มท่อ packet เกมต้องต่อท้ายคิว ปิงพุ่ง
  - เปรียบเทียบ: คนถือของชิ้นเดียวต่อแถวหลังรถเข็นเต็มคันที่แคชเชียร์
  - คำตอบของ "เน็ต 1000 Mbps แต่ปิง 150": bandwidth สูงไม่ได้กันคิวยาว
- **วิธีวัด:** latency ตอนว่าง 3 วิ → ระหว่าง download เต็มท่อ → ระหว่าง upload เต็มท่อ → เกรดจาก "ที่เพิ่มขึ้น" ของทิศที่แย่กว่า
  - A ≤ 30 · B ≤ 60 · C ≤ 100 · D ≤ 200 · F > 200 ms
- ใช้จับมือ TCP กับ 1.1.1.1:443 ทุก 0.2 วิ แทน ping — โหลดจบใน ~4 วิ (ชนเพดาน data) ping วินาทีละครั้งได้ตัวอย่างน้อยเกิน
- **ทางแก้:** เปิด SQM (Smart Queue Management) หรือ QoS ใน router ของตัวเอง
- reuse: `measure()` จาก bandwidth + `connect_once()` จาก tcp — tool ใหม่เป็นแค่ "คนประสานจังหวะ"
- ยังไม่ได้วัดจริง (⚠️ ~300 MB รอ Matcha รันเอง)
## Phase 1B — stun_nat_check (UDP + NAT type)
- **UDP vs TCP:** TCP = โทรศัพท์ (จับมือ, รับประกันถึงครบ) · UDP = โยนโปสการ์ด (ไม่จับมือ ไม่รับประกัน แต่เร็ว) → เกม/voice ใช้ UDP
- **NAT:** router แปลง private IP ทุกเครื่องเป็น public IP เดียว แล้วจดตาราง "port ขาออกนี้ = เครื่องไหน"
- **STUN:** โยน UDP ไปถาม server ว่า "เห็นเรามาจาก IP:port อะไร" — เขียนเองตาม RFC 5389 (~50 บรรทัด, ใช้ socket ล้วน)
  - header 20 byte: type 0x0001 · magic cookie 0x2112A442 · transaction ID 12 byte (กันเชื่อคำตอบปลอม/เก่า)
  - คำตอบ XOR-MAPPED-ADDRESS: IP/port ถูก XOR กับ cookie — กัน router บางตัว "ช่วย" แก้เลข IP ใน packet
- **NAT type:** socket เดียวถาม 2 server → port เหมือนกัน = cone (P2P ง่าย) · ต่างกัน = symmetric (P2P ยาก, ต้องผ่าน relay)
- STUN ดู CGNAT ไม่ได้ → ดู traceroute ว่ามี hop 100.64.x.x
- ความเป็นส่วนตัว: เก็บ public IP แบบปิดบางส่วน (a.b.x.x) เท่านั้น — IP เต็มเป็นงานของ public_ip_info ⚠️
- **ผลจริง:** UDP ได้ ✓ · cone NAT · router คงเลข port เดิม (≈ NAT Open/Moderate บนคอนโซล)
## Phase 1B — public_ip_info ⚠️ (IP นี้เป็นของใคร)
- **public IP** = บ้านเลขที่ที่โลกเห็นเรา · **ASN** = เลขทะเบียนเครือข่ายของ ISP/องค์กร (router ทั่วโลกใช้อ้างอิงใน BGP)
- ใช้บอกว่าออกเน็ตผ่านเน็ตบ้าน / เน็ตมือถือ (hotspot) / VPN — เปิด VPN แล้วยังเห็น ISP เดิม = VPN ไม่ทำงาน
- ตำแหน่งจาก IP = โดยประมาณ (ศูนย์ข้อมูล ISP) → ไม่เก็บพิกัดและรหัสไปรษณีย์ (มีเทสกัน)
- ⚠️ เพราะส่ง IP ออกไปบริการภายนอก (ipinfo.io) — ใช้ https เสมอ
- ไม่ได้ลองเรียกจริงตอนพัฒนา (การลองก็คือการส่ง IP ออกไปแล้ว) → เทสด้วย server ปลอม แล้วให้ Matcha รันเอง
- ได้คำตอบที่ไม่ใช่ JSON/IP → น่าจะติด captive portal
## Phase 1B — nta perf + สรุป Phase 1B
- **nta check vs nta perf:** check ตอบ "ต่อได้ไหม" (ไล่ล่างขึ้นบน) · perf ตอบ "ช้าเพราะอะไร" (แบ่งช่วงวัด plan 2.5)
- ลำดับ perf: Wi-Fi → เครื่องกำลังใช้เน็ตไหม → ช่วง A/B/C (แตกเป็นแถว) → DNS → NAT/UDP — ใช้แต่ tool เบา (~20 วิ)
- tool ⚠️ (bandwidth/bufferbloat/public_ip) ไม่รันเอง แค่แนะนำคำสั่งท้ายตาราง
- บรรทัดสรุปเชื่อมผลหลายตัว: ช่วง A แย่ + Wi-Fi อ่อน → ชี้ว่า Wi-Fi เป็นต้นเหตุ; เครื่องกำลังโหลด → เตือนว่าผลเพี้ยน
- **ผลจริง:** A +2 · B +13 · C +1 ms → ทุกช่วงปกติ เวลาส่วนใหญ่อยู่ช่วง ISP; DNS ไม่ต้องเปลี่ยน; cone NAT
  - ตรงกับที่วัดด้วยมือ (latency_monitor 1.1.1.1 median 15, ping router ~2 ms) ✓
- **ไขข้อสงสัย public IP เปลี่ยน:** ต่อ Wi-Fi บ้านแน่ๆ แต่ public IP ไม่ใช่ตัวเดิม → ISP บ้านแจก IP แบบ dynamic (เปลี่ยนได้เป็นปกติ)

### สรุป Phase 1B (Performance + NAT)
- tools ใหม่ 10 ตัว: latency_monitor, segment_latency, tcp_latency, network_usage, dns_benchmark, bandwidth_test ⚠️, bufferbloat_test ⚠️, stun_nat_check, public_ip_info ⚠️ + confirm.py + `nta perf`
- concept: median/p95/spike, แบ่งช่วงวัด, TCP handshake = RTT, Mbps vs MB/s, DNS/anycast, bandwidth vs latency, slow start, bufferbloat/SQM, UDP vs TCP, NAT cone/symmetric, STUN, ASN, dynamic IP
- บั๊กที่ผลจริงเปิดเผย: Windows refused ช้า ~2 วิ, upload เกินเพดาน (race ระหว่าง 4 เส้น), Rich กิน [y/N]
- ยังค้าง: การทดลองของ Matcha (ใกล้/ไกล router, YouTube 4K, Wi-Fi vs hotspot), bufferbloat_test/public_ip_info กับเน็ตจริง

**คำถามทบทวน Phase 1B**
1. `nta perf` ได้ A +35 ms (jitter 25) แต่ wifi_info บอก -48 dBm ดีมาก และ network_usage บอกเครื่องว่าง — สัญญาณดีแต่ช่วง A แย่ น่าจะเกิดจากอะไรได้บ้าง?
2. ทำไม bufferbloat_test ถึงต้องวัด latency "ระหว่าง" โหลด ไม่ใช่วัด bandwidth_test ก่อนแล้วค่อย ping ทีหลัง?