// app.js — หน้าเว็บแชทของ NTA (Phase 7)
// - 1 แท็บ = 1 ห้องแชท (เปิดตอนโหลดหน้า · รีเฟรช/กด "แชทใหม่" = เริ่มใหม่)
// - ส่งข้อความ = POST แล้วอ่านคำตอบเป็นสตรีม SSE ทีละ event จนเจอ "idle"
// - ความปลอดภัย: ข้อความจาก AI / tool ใส่ด้วย textContent เสมอ (เป็นตัวอักษร ไม่ถูกตีความเป็น HTML)
"use strict";

const ICON = { pass: "✅", warn: "⚠️", fail: "❌", error: "💥", skipped: "⏭️" };
const CONFIDENCE = { low: "ต่ำ", medium: "กลาง", high: "สูง" };

const log = document.getElementById("log");
const form = document.getElementById("ask");
const input = document.getElementById("text");
const sendButton = document.getElementById("send");

let chatId = null;
let busy = false;
let pendingTools = []; // แถว tool ที่เริ่มแล้วแต่ยังไม่มีผล (จับคู่ tool → tool_done)
// อยู่ท้ายแชทตลอดระหว่างทำ turn — โมเดลบนเครื่องคิดนานหลายสิบวินาที ต้องรู้ว่ายังทำงานอยู่
const thinking = el("div", "thinking", "🤔 กำลังคิด… (โมเดลบนเครื่องอาจใช้เวลาหลายสิบวินาที)");

// ---------- สร้าง element (ข้อความ = textContent เท่านั้น) ----------
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function add(node) {
  if (thinking.parentNode === log) log.insertBefore(node, thinking);
  else log.appendChild(node);
  scrollDown();
  return node;
}

// เรียกหลังวาด event เสร็จด้วย: add() ใส่กล่องเปล่าก่อนแล้วค่อยเติมข้อความ — ถ้าเลื่อนตอนกล่องยังว่าง
// แล้วข้อความยาวมาทีหลัง จอจะค้างอยู่บนสุด (เจอจริงกับคำตอบแรกของแชท)
function scrollDown() {
  log.scrollTop = log.scrollHeight; // ทันที ไม่ใช้ smooth (หลายครั้งติดกันจะไปไม่ถึง)
}

// markdown แบบจำกัด: **ตัวหนา** และ `โค้ด` · ที่เหลือเป็นตัวอักษรตามจริง (ขึ้นบรรทัดด้วย CSS)
function richText(container, text) {
  const parts = text.replace(/^#{1,6}\s+/gm, "").split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/);
  for (const part of parts) {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      container.appendChild(el("strong", null, part.slice(2, -2)));
    } else if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      container.appendChild(el("code", null, part.slice(1, -1)));
    } else if (part) {
      container.appendChild(document.createTextNode(part));
    }
  }
  return container;
}

function callText(name, args) {
  const shown = Object.entries(args || {})
    .filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`);
  return shown.length ? `${name}(${shown.join(", ")})` : name;
}

// ---------- วาด event แต่ละชนิด ----------
function showTool(event) {
  const row = add(el("div", "tool running"));
  row.appendChild(el("span", "icon", "⚙️"));
  row.appendChild(el("span", "call", callText(event.name, event.args)));
  row.appendChild(el("span", "summary", "กำลังวัด…"));
  row.dataset.name = event.name;
  pendingTools.push(row);
}

function showToolDone(event) {
  // tool ที่ถูกข้าม (เช่นผู้ใช้ไม่อนุญาต) ไม่มีแถวเริ่ม → สร้างใหม่
  const index = pendingTools.findIndex((row) => row.dataset.name === event.name);
  const row = index >= 0 ? pendingTools.splice(index, 1)[0] : add(el("div", "tool"));
  if (index < 0) {
    row.appendChild(el("span", "icon"));
    row.appendChild(el("span", "call", callText(event.name, event.args)));
    row.appendChild(el("span", "summary"));
  }
  row.classList.remove("running");
  row.classList.add(event.status);
  row.querySelector(".icon").textContent = ICON[event.status] || "•";
  row.querySelector(".summary").textContent = event.summary;
}

function showPlan(event) {
  const card = add(el("section", "card plan"));
  card.appendChild(el("h2", null, event.revised ? "🔄 ปรับแผน" : "📋 แผนการตรวจ"));
  card.appendChild(el("p", "understood", event.plan.understood_as));
  const steps = card.appendChild(el("ol"));
  for (const step of event.plan.steps) {
    const item = steps.appendChild(el("li", null, step.purpose));
    item.appendChild(el("span", "action", step.action));
  }
}

function list(card, title, items, ordered) {
  card.appendChild(el("h3", null, title));
  const box = card.appendChild(el(ordered ? "ol" : "ul"));
  for (const item of items) box.appendChild(el("li", null, item));
}

function showReport(event) {
  const r = event.report;
  const card = add(el("section", "card report"));
  card.appendChild(el("h2", null, `🧾 ${r.title}`));
  if (r.likely_cause) {
    const cause = card.appendChild(el("p", "cause"));
    cause.appendChild(el("strong", null, "ต้นเหตุที่น่าจะเป็น: "));
    cause.appendChild(document.createTextNode(r.likely_cause));
  }
  card.appendChild(el("p", `confidence ${r.confidence}`,
    `ความมั่นใจ: ${CONFIDENCE[r.confidence] || r.confidence}`));
  list(card, "สิ่งที่วัดได้", r.findings, false);
  list(card, "ควรทำอะไรต่อ", r.recommendations, true);
  card.appendChild(el("p", "explain", r.beginner_explanation));
}

function showConfirm(event) {
  const box = document.getElementById("confirm-box").content.firstElementChild.cloneNode(true);
  box.querySelector(".question").textContent = event.text.replace(/\s*\[y\/N\]\s*$/, "");
  const buttons = box.querySelectorAll("button");
  const answer = async (yes) => {
    buttons.forEach((b) => { b.disabled = true; });
    const r = await post(`/api/chats/${chatId}/confirm`, { yes });
    box.querySelector(".note").textContent = r.ok
      ? (yes ? "✔ อนุญาตแล้ว กำลังวัด…" : "✖ ไม่รัน")
      : "คำถามนี้หมดเวลาหรือถูกตอบไปแล้ว";
    box.classList.add("answered");
  };
  box.querySelector(".yes").addEventListener("click", () => answer(true));
  box.querySelector(".no").addEventListener("click", () => answer(false));
  add(box);
  box.querySelector(".no").focus(); // ค่าเริ่มที่ปลอดภัย: Enter = ไม่รัน
}

function showConfirmTimeout() {
  const boxes = log.querySelectorAll(".confirm:not(.answered)");
  for (const box of boxes) {
    box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    box.querySelector(".note").textContent = "⏱ หมดเวลา = ไม่รัน";
    box.classList.add("answered");
  }
}

function showMessage(kind, text) {
  const bubble = add(el("div", `bubble ${kind}`));
  if (kind === "nta") richText(bubble, text);
  else bubble.textContent = text;
}

const RENDER = {
  user: (e) => showMessage("user", e.text),
  tool: showTool,
  tool_done: showToolDone,
  plan: showPlan,
  report: showReport,
  confirm: showConfirm,
  confirm_timeout: showConfirmTimeout,
  answer: (e) => showMessage("nta", e.text),
  error: (e) => showMessage("error", `เกิดข้อผิดพลาด: ${e.text}`),
};

// ---------- คุยกับ server ----------
async function post(url, body) {
  return fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

async function detail(response) {
  try {
    const body = await response.json();
    return typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    return `HTTP ${response.status}`;
  }
}

// อ่านสตรีม SSE: event คั่นด้วยบรรทัดว่าง · บรรทัด "data:" = JSON · บรรทัด ":" = ping (ข้าม)
async function* sseEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value.replace(/\r\n/g, "\n");
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = block.split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).replace(/^ /, ""))
        .join("\n");
      if (data) yield JSON.parse(data);
    }
  }
}

async function openChat() {
  const response = await post("/api/chats");
  if (!response.ok) throw new Error(await detail(response));
  chatId = (await response.json()).id;
  pendingTools = [];
}

function setBusy(value) {
  busy = value;
  sendButton.disabled = value;
  sendButton.textContent = value ? "กำลังตรวจ…" : "ส่ง";
  if (value) add(thinking);
  else thinking.remove();
}

async function send(text) {
  setBusy(true);
  let finished = false;
  try {
    let response = await post(`/api/chats/${chatId}/messages`, { text });
    if (response.status === 404) { // server เปิดใหม่ → ห้องเก่าหาย
      showMessage("error", "ห้องแชทเดิมหายไป (server เพิ่งเปิดใหม่) — เริ่มห้องใหม่ให้แล้ว");
      await openChat();
      response = await post(`/api/chats/${chatId}/messages`, { text });
    }
    if (!response.ok) {
      showMessage("error", await detail(response));
      return;
    }
    for await (const event of sseEvents(response)) {
      if (event.kind === "idle") { finished = true; break; }
      (RENDER[event.kind] || (() => {}))(event);
      scrollDown();
    }
    if (!finished) showMessage("error", "การเชื่อมต่อกับ NTA หลุดกลางทาง ลองส่งใหม่อีกครั้ง");
  } catch (error) {
    showMessage("error", `ติดต่อ NTA ไม่ได้: ${error.message}`);
  } finally {
    setBusy(false);
    input.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || busy) return;
  input.value = "";
  send(text);
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});

document.getElementById("new-chat").addEventListener("click", async () => {
  if (busy) return;
  log.replaceChildren();
  await openChat();
  showMessage("nta", "เริ่มแชทใหม่แล้ว — เล่าปัญหาเน็ตได้เลยครับ");
});

openChat().catch((error) => showMessage("error", `เปิดห้องแชทไม่ได้: ${error.message}`));
