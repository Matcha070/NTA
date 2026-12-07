// history.js — หน้า "ผลวัดย้อนหลัง" ของ NTA (Phase 7)
// - อ่านอย่างเดียว: GET /api/monitor, /api/monitor/samples, /api/snapshots — ไม่สั่งวัด ไม่ลบ
// - กราฟเป็น SVG ที่สร้างทีละ element (createElementNS) · ข้อความใส่ด้วย textContent เสมอ
//   → ไม่ต้องใช้ไลบรารีกราฟจากเน็ต และ CSP เดิม (script-src 'self') ใช้ได้เลย
"use strict";

const ICON = { pass: "✅", warn: "⚠️", fail: "❌", error: "💥", skipped: "⏭️" };
const SVG = "http://www.w3.org/2000/svg";
const W = 640, H = 220, PAD = { left: 52, right: 12, top: 12, bottom: 28 };

const labelSelect = document.getElementById("label");
const hoursSelect = document.getElementById("hours");
const chart = document.getElementById("chart");

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function svg(tag, attrs, parent) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

// เวลาเก็บเป็น UTC → แสดงเป็นเวลาเครื่องเรา (คนคิดเป็น "สองทุ่ม" ไม่ใช่ UTC)
function when(iso) {
  return new Date(iso).toLocaleString("th-TH", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

function ms(value) {
  return value === null || value === undefined ? "—" : `${value} ms`;
}

async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try { detail = (await response.json()).detail || detail; } catch { /* ไม่ใช่ JSON */ }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return response.json();
}

function showError(where, error) {
  where.replaceChildren(el("p", "error-text", `โหลดไม่ได้: ${error.message}`));
}

// ---------- กราฟ monitor ----------
function drawChart(data) {
  const points = data.samples.map((s) => ({ ...s, t: Date.parse(s.taken_at) }));
  const values = points.flatMap((p) => [p.median_ms, p.p95_ms]).filter((v) => v !== null);
  const top = Math.max(...values, 10) * 1.15; // เผื่อหัวกราฟ · อย่างน้อย 10 ms
  const t0 = points[0].t, t1 = points[points.length - 1].t;
  const x = (t) => (t1 === t0
    ? (PAD.left + W - PAD.right) / 2
    : PAD.left + ((t - t0) / (t1 - t0)) * (W - PAD.left - PAD.right));
  const y = (v) => H - PAD.bottom - (v / top) * (H - PAD.top - PAD.bottom);

  const down = points.filter((p) => p.median_ms === null);
  const root = svg("svg", {
    viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `กราฟ latency ของ ${data.label}: ${points.length} รอบ` +
      (down.length ? ` · ไม่ได้คำตอบ ${down.length} รอบ` : ""),
  });

  // แกน y: 0, ครึ่ง, เต็ม + เส้นตาราง
  for (const v of [0, top / 2, top]) {
    svg("line", { class: "grid", x1: PAD.left, x2: W - PAD.right, y1: y(v), y2: y(v) }, root);
    svg("text", { class: "axis", x: PAD.left - 6, y: y(v) + 4, "text-anchor": "end" }, root)
      .textContent = `${Math.round(v)} ms`;
  }
  // แกน x: เวลาแรก / สุดท้าย
  svg("text", { class: "axis", x: PAD.left, y: H - 8 }, root).textContent = when(points[0].taken_at);
  if (t1 !== t0) {
    svg("text", { class: "axis", x: W - PAD.right, y: H - 8, "text-anchor": "end" }, root)
      .textContent = when(points[points.length - 1].taken_at);
  }

  // เกณฑ์ "ช้า" — ถ้าอยู่เหนือกราฟ แปลว่าทุกรอบต่ำกว่าเกณฑ์
  if (data.slow_ms <= top) {
    svg("line", { class: "slow", x1: PAD.left, x2: W - PAD.right,
      y1: y(data.slow_ms), y2: y(data.slow_ms) }, root);
  } else {
    svg("text", { class: "axis good", x: W - PAD.right, y: PAD.top + 10, "text-anchor": "end" }, root)
      .textContent = `ทุกรอบเร็วกว่าเกณฑ์ "ช้า" (${data.slow_ms} ms)`;
  }

  // รอบที่ล่ม = แถบแดงทั้งความสูง (ล่ม = ข้อมูล ไม่ใช่ช่องว่าง)
  for (const p of down) {
    const band = svg("rect", { class: "down", x: x(p.t) - 2, y: PAD.top, width: 4,
      height: H - PAD.top - PAD.bottom }, root);
    svg("title", {}, band).textContent = `${when(p.taken_at)} ไม่ได้คำตอบ (loss ${p.loss_pct}%)`;
  }

  // เส้น p95 แล้วค่อยเส้น median ทับ · ขาดเส้นตรงรอบที่ไม่มีค่า
  for (const [key, cls] of [["p95_ms", "p95"], ["median_ms", "median"]]) {
    let run = [];
    const flush = () => {
      if (run.length > 1) svg("polyline", { class: cls, points: run.join(" ") }, root);
      run = [];
    };
    for (const p of points) {
      if (p[key] === null) flush();
      else run.push(`${x(p.t).toFixed(1)},${y(p[key]).toFixed(1)}`);
    }
    flush();
  }
  // จุดของ median (ชี้แล้วเห็นตัวเลข) — รอบเดียวก็ยังเห็นเป็นจุด
  for (const p of points.filter((q) => q.median_ms !== null)) {
    const dot = svg("circle", { class: "median-dot", cx: x(p.t), cy: y(p.median_ms), r: 2.5 }, root);
    svg("title", {}, dot).textContent =
      `${when(p.taken_at)} · median ${p.median_ms} ms · p95 ${p.p95_ms} ms · loss ${p.loss_pct}%`;
  }
  chart.replaceChildren(root);
}

function fillHourly(data) {
  const rows = data.hours.map((h) => {
    const tr = el("tr");
    if (h.median_ms === null || h.median_ms > data.slow_ms || h.failed) tr.className = "bad";
    for (const text of [h.hour, h.failed ? `${h.rounds} (ล่ม ${h.failed})` : h.rounds,
      ms(h.median_ms), ms(h.p95_ms), ms(h.jitter_ms), `${h.loss_pct}%`]) {
      tr.appendChild(el("td", null, String(text)));
    }
    return tr;
  });
  document.querySelector("#hourly tbody").replaceChildren(...rows);
}

async function loadChart() {
  const params = new URLSearchParams({ label: labelSelect.value, hours: hoursSelect.value });
  try {
    const data = await getJSON(`/api/monitor/samples?${params}`);
    if (!data.samples.length) {
      chart.replaceChildren(el("p", "muted", "ช่วงนี้ไม่มีผล"));
      fillHourly({ hours: [] });
      return;
    }
    drawChart(data);
    fillHourly(data);
  } catch (error) {
    showError(chart, error);
  }
}

async function loadLabels() {
  try {
    const { labels } = await getJSON("/api/monitor");
    if (!labels.length) {
      document.getElementById("monitor-empty").hidden = false;
      for (const id of ["chart", "hourly"]) document.getElementById(id).hidden = true;
      document.querySelector(".legend").hidden = true;
      document.querySelector(".controls").hidden = true;
      return;
    }
    labelSelect.replaceChildren(...labels.map((m) => {
      const option = el("option", null, `${m.label} (${m.rounds} รอบ · ล่าสุด ${when(m.last)})`);
      option.value = m.label;
      return option;
    }));
    await loadChart();
  } catch (error) {
    showError(chart, error);
  }
}

// ---------- รายการ snapshot ----------
async function toggleSnapshot(item, info) {
  const open = item.querySelector(".detail");
  if (open) { open.remove(); item.classList.remove("open"); return; }
  item.classList.add("open");
  const detail = item.appendChild(el("div", "detail", "กำลังโหลด…"));
  try {
    const snap = await getJSON(`/api/snapshots/${info.id}`);
    const net = snap.network || {};
    const parts = [net.link, net.ssid && `SSID ${net.ssid}`, net.gateway && `gateway ${net.gateway}`]
      .filter(Boolean);
    detail.replaceChildren(el("p", "muted", parts.join(" · ") || "ไม่มีข้อมูลเครือข่าย"));
    for (const r of snap.results) {
      const row = detail.appendChild(el("div", `tool ${r.status}`));
      row.appendChild(el("span", "icon", ICON[r.status] || "•"));
      row.appendChild(el("span", "call", r.target ? `${r.tool}(${r.target})` : r.tool));
      row.appendChild(el("span", "summary", r.summary));
    }
  } catch (error) {
    showError(detail, error);
  }
}

async function loadSnapshots() {
  const list = document.getElementById("snapshots");
  try {
    const { snapshots } = await getJSON("/api/snapshots");
    document.getElementById("snap-empty").hidden = snapshots.length > 0;
    list.replaceChildren(...snapshots.map((s) => {
      const item = el("li");
      const button = item.appendChild(el("button", "snap", null));
      button.type = "button";
      button.appendChild(el("strong", null, s.label));
      button.appendChild(document.createTextNode(
        ` · ${when(s.taken_at)}${s.target ? ` · ไป ${s.target}` : ""} · ${s.tools.length} tool`));
      button.addEventListener("click", () => toggleSnapshot(item, s));
      return item;
    }));
  } catch (error) {
    showError(list, error);
  }
}

labelSelect.addEventListener("change", loadChart);
hoursSelect.addEventListener("change", loadChart);
loadLabels();
loadSnapshots();
