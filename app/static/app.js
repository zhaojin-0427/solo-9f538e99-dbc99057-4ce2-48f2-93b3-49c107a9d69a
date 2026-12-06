/* 立体书拉条打样台前端：原生 JS + SVG。
 * 几何公式与 app/engine.py 保持一致（整数毫米）：
 *   图格 c 在位移 d 的纸面区间 = [anchor + c.x + d, anchor + c.x + c.w + d]
 *   档 [d0,d1] 扫掠并集 = [anchor+c.x+d0, anchor+c.x+c.w+d1]
 */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const PALETTE = [
  { fill: "#c1452f", dark: "#8f2d1d" },
  { fill: "#2f6f4f", dark: "#1f4d36" },
  { fill: "#2f5d8a", dark: "#1f4160" },
  { fill: "#b07d12", dark: "#7c580b" },
  { fill: "#7a4fa3", dark: "#563675" },
  { fill: "#0f7b82", dark: "#0a565b" },
  { fill: "#a8436b", dark: "#782d4c" },
  { fill: "#5d7a2a", dark: "#41561d" },
];

const STATUS_TEXT = {
  issued: "待应用",
  applied: "已应用",
  void: "已停用",
  superseded: "已被替代",
};

let S = null;          // 服务器状态
let GATE = null;       // 交样闸门
let draft = null;      // 可编辑录入（数值可能是临时字符串）
const view = { d: 0, activeStopId: null, xray: false, sweep: true };
let dirty = false;
let playing = false;
let rafId = null;
let lastTs = 0;
let playDir = 1;

/* ---------------- 工具 ---------------- */

function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, (m) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[m]));
}

function num(v, fallback = 0) {
  if (typeof v === "number" && Number.isFinite(v)) return Math.trunc(v);
  const n = Number(v);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

function clone(o) { return JSON.parse(JSON.stringify(o)); }

function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (kind ? " " + kind : "");
  t.hidden = false;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => { t.hidden = true; }, 3600);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch (_) { /* 非 JSON */ }
  if (!res.ok || (data && data.ok === false)) {
    const err = new Error((data && data.error) || `请求失败（HTTP ${res.status}）`);
    err.data = data;
    err.status = res.status;
    throw err;
  }
  return data;
}

function applyServerResponse(data) {
  if (data && data.state) {
    S = data.state;
    GATE = data.gate || null;
    draft = clone(S.project);
    dirty = false;
    if (!view.activeStopId || !S.project.stops.some((s) => s.id === view.activeStopId)) {
      view.activeStopId = firstFailedStopId() || S.project.stops[0]?.id || null;
    }
    renderAll();
    updateSaveState();
  }
}

function firstFailedStopId() {
  const a = S?.analysis;
  if (a && !a.overall_pass) return a.stops.find((s) => !s.pass)?.id || null;
  return null;
}

function markDirty() {
  dirty = true;
  updateSaveState();
}

function scrollToEl(el) {
  if (el && typeof el.scrollIntoView === "function") {
    try { el.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (_) { el.scrollIntoView(); }
  }
}

function updateSaveState() {
  const el = $("#saveState");
  if (!S) return;
  if (dirty) {
    el.textContent = "● 有未保存修改";
    el.classList.add("dirty");
  } else {
    el.textContent = `已保存 · 样版 v${S.design_seq} / 实测 v${S.measure_seq}`;
    el.classList.remove("dirty");
  }
}

/** 把可能处于编辑中途的 draft 压成纯数字预览模型（无效值回退到服务器存档）。 */
function previewModel() {
  const old = S?.project || draft;
  const oldCells = Object.fromEntries((old.cells || []).map((c) => [c.id, c]));
  const oldStops = Object.fromEntries((old.stops || []).map((s) => [s.id, s]));
  const d = draft || old;
  return {
    window_left: num(d.window_left, old.window_left ?? 0),
    window_right: num(d.window_right, old.window_right ?? 100),
    expand_left: num(d.expand_left, old.expand_left ?? 0),
    expand_right: num(d.expand_right, old.expand_right ?? 0),
    strip_length: Math.max(1, num(d.strip_length, old.strip_length ?? 100)),
    anchor: num(d.anchor, old.anchor ?? 0),
    cells: (d.cells || []).map((c) => {
      const o = oldCells[c.id] || {};
      return {
        id: c.id, name: c.name || o.name || "图格",
        x: num(c.x, o.x ?? 0), w: Math.max(1, num(c.w, o.w ?? 40)),
      };
    }),
    stops: (d.stops || []).map((s) => {
      const o = oldStops[s.id] || {};
      let lo = num(s.d_lo, o.d_lo ?? 0);
      let hi = num(s.d_hi, o.d_hi ?? lo);
      if (lo > hi) [lo, hi] = [hi, lo];
      return { id: s.id, name: s.name || o.name || "档位", d_lo: lo, d_hi: hi, cell_id: s.cell_id || o.cell_id };
    }),
  };
}

function sliderBounds(m = previewModel()) {
  if (!m.stops.length) return [-50, 50];
  let lo = Math.min(...m.stops.map((s) => s.d_lo));
  let hi = Math.max(...m.stops.map((s) => s.d_hi));
  if (lo === hi) { lo -= 10; hi += 10; }
  return [lo, hi];
}

/* ---------------- 流程条 ---------------- */

function renderStepper() {
  const el = $("#stepper");
  const analysis = S?.analysis;
  const failed = analysis && !analysis.overall_pass;
  const hasOrder = (S?.repair_orders || []).length > 0;
  const applied = (S?.repair_orders || []).some((o) => o.status === "applied");
  const retestedAfterRepair = S && S.measured_against_design_seq === S.design_seq && S.design_seq > 1;
  const submitted = !!S?.submission;

  const steps = [
    { n: 1, label: "录入尺寸", sub: "窗边/扩界/条长/图格/档位", state: "done" },
    { n: 2, label: "试装校核", sub: analysis ? `${analysis.pass_count}/${analysis.stop_count} 档合格` : "待试装", state: analysis ? (analysis.overall_pass ? "done" : "active") : "active" },
    { n: 3, label: "返修单", sub: hasOrder ? `${S.repair_orders.length} 张单` : failed ? "需要返修" : "无需返修", state: applied ? "done" : failed ? "active" : hasOrder ? "done" : "" },
    { n: 4, label: "重测", sub: (S?.retests || []).length ? `${S.retests.length} 轮重测` : applied ? "返修后必须重测" : "最新实测", state: retestedAfterRepair ? "done" : applied ? "active" : "" },
    { n: 5, label: "交样", sub: submitted ? `单号 ${S.submission.id}` : GATE?.can_submit ? "闸门已开" : "合格后交样", state: submitted ? "done" : GATE?.can_submit ? "active" : "" },
  ];
  el.innerHTML = steps.map((st) => `
    <div class="step ${st.state}">
      <span class="num">${st.state === "done" ? "✓" : st.n}</span>
      <span>${esc(st.label)}<span class="step-sub">${esc(st.sub)}</span></span>
    </div>`).join("");
}

/* ---------------- 录入表单 ---------------- */

function syncParamInputs() {
  $$("[data-bind]").forEach((inp) => {
    const key = inp.dataset.bind;
    const v = draft[key];
    inp.value = v === null || v === undefined ? "" : v;
    inp.classList.remove("invalid");
  });
}

function renderCellsTable() {
  const body = $("#cellsBody");
  body.innerHTML = draft.cells.map((c, i) => `
    <tr data-idx="${i}">
      <td class="col-name"><input type="text" data-field="name" value="${esc(c.name)}" maxlength="40" aria-label="图格名称"></td>
      <td class="col-num"><input type="number" step="1" data-field="x" value="${esc(c.x)}" aria-label="图格左缘"></td>
      <td class="col-num"><input type="number" step="1" min="1" data-field="w" value="${esc(c.w)}" aria-label="图格宽度"></td>
      <td><button type="button" class="icon-btn" data-action="remove-cell" title="删除该图格" aria-label="删除图格">✕</button></td>
    </tr>`).join("");
  renderCellHint();
}

function renderStopsTable() {
  const body = $("#stopsBody");
  const opts = draft.cells.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("");
  body.innerHTML = draft.stops.map((s, i) => `
    <tr data-idx="${i}">
      <td class="col-name"><input type="text" data-field="name" value="${esc(s.name)}" maxlength="40" aria-label="档位名称"></td>
      <td class="col-num"><input type="number" step="1" data-field="d_lo" value="${esc(s.d_lo)}" aria-label="位移下限"></td>
      <td class="col-num"><input type="number" step="1" data-field="d_hi" value="${esc(s.d_hi)}" aria-label="位移上限"></td>
      <td class="col-select"><select data-field="cell_id" aria-label="应露图格">${opts}</select></td>
      <td><button type="button" class="icon-btn" data-action="remove-stop" title="删除该档位" aria-label="删除档位">✕</button></td>
    </tr>`).join("");
  $$("#stopsBody select").forEach((sel, i) => { sel.value = draft.stops[i].cell_id; });
}

function renderCellHint() {
  const m = previewModel();
  const hint = $("#cellStripHint");
  const bad = m.cells.filter((c) => c.x < 0 || c.x + c.w > m.strip_length);
  if (bad.length) {
    hint.innerHTML = `<span class="clear-bad">✕ 有图格超出拉条 ${m.strip_length}mm：</span>` +
      bad.map((c) => `「${esc(c.name)}」占 [${c.x}, ${c.x + c.w}]`).join("；") +
      `（保存时会被拦截）。`;
  } else {
    const margins = m.cells.map((c) => ({ name: c.name, l: c.x, r: m.strip_length - c.x - c.w }));
    const minR = Math.min(...margins.map((x) => x.r));
    hint.innerHTML = `图格均在条内；条端最小余量 <b class="${minR >= 0 ? "clear-ok" : "clear-bad"}">${minR}mm</b>。` +
      margins.map((x) => `「${esc(x.name)}」左余 ${x.l} / 右余 ${x.r}`).join("　");
  }
}

function updateSliderBounds() {
  const [lo, hi] = sliderBounds();
  const slider = $("#dSlider");
  slider.min = lo; slider.max = hi;
  if (view.d < lo) view.d = lo;
  if (view.d > hi) view.d = hi;
  slider.value = view.d;
  $("#dValue").textContent = view.d;
}

/* ---------------- SVG 预览 ---------------- */

function renderPreview() {
  const m = previewModel();
  const svg = $("#previewSvg");
  const VW = 1000, VH = 470;
  const M = { l: 74, r: 36, t: 64, b: 70 };
  const plotW = VW - M.l - M.r;

  const wl = m.window_left, wr = m.window_right;
  const bL = wl - m.expand_left, bR = wr + m.expand_right;
  const [gMin, gMax] = sliderBounds(m);

  // 视野域：窗、扩界、全部图格在整个滑杆行程上的扫掠、拉条扫过的并集
  const xs = [wl, wr, bL, bR, m.anchor + gMin, m.anchor + m.strip_length + gMax];
  for (const c of m.cells) {
    xs.push(m.anchor + c.x + gMin, m.anchor + c.x + c.w + gMax);
  }
  let v0 = Math.min(...xs), v1 = Math.max(...xs);
  const pad = Math.max(10, Math.round((v1 - v0) * 0.04));
  v0 -= pad; v1 += pad;
  const X = (mm) => M.l + ((mm - v0) / (v1 - v0)) * plotW;
  const scale = plotW / (v1 - v0);

  const WIN_Y = 150, WIN_H = 160;
  const STRIP_Y = 196, STRIP_H = 108;
  const CELL_Y = 206, CELL_H = 88;

  const parts = [];
  parts.push(`<defs>
    <linearGradient id="paperGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#faf3e1"/><stop offset="1" stop-color="#efe4c8"/>
    </linearGradient>
    <linearGradient id="stripGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#b08968"/><stop offset="1" stop-color="#8a6240"/>
    </linearGradient>
  </defs>`);

  // 坐标网格 + 标尺
  parts.push(`<rect x="0" y="0" width="${VW}" height="${VH}" fill="#fbf6e9"/>`);
  const tick0 = Math.ceil(v0 / 10) * 10;
  for (let mm = tick0; mm <= v1; mm += 10) {
    const x = X(mm);
    const major = mm % 50 === 0;
    parts.push(`<line x1="${x.toFixed(1)}" y1="${major ? 46 : 52}" x2="${x.toFixed(1)}" y2="60" stroke="${major ? "#a9986f" : "#cdbf9c"}" stroke-width="${major ? 1.4 : 1}"/>`);
    if (major) parts.push(`<text x="${x.toFixed(1)}" y="40" text-anchor="middle" font-size="11.5" fill="#6b6252" font-variant-numeric="tabular-nums">${mm}</text>`);
    parts.push(`<line x1="${x.toFixed(1)}" y1="64" x2="${x.toFixed(1)}" y2="${VH - 70}" stroke="#e7dcc2" stroke-width="1" opacity="${major ? 0.9 : 0.5}"/>`);
  }
  parts.push(`<text x="12" y="26" font-size="12.5" fill="#6b6252">纸面坐标 X / mm（向右为正）</text>`);

  // 可扩边界
  if (m.expand_left > 0) {
    const xb = X(bL);
    parts.push(`<line x1="${xb.toFixed(1)}" y1="104" x2="${xb.toFixed(1)}" y2="330" stroke="#b07d12" stroke-width="1.6" stroke-dasharray="7 5"/>`);
    parts.push(`<text x="${xb.toFixed(1)}" y="98" text-anchor="middle" font-size="12" fill="#b07d12" font-weight="700">左扩界 ${bL}</text>`);
  }
  if (m.expand_right > 0) {
    const xb = X(bR);
    parts.push(`<line x1="${xb.toFixed(1)}" y1="104" x2="${xb.toFixed(1)}" y2="330" stroke="#b07d12" stroke-width="1.6" stroke-dasharray="7 5"/>`);
    parts.push(`<text x="${xb.toFixed(1)}" y="98" text-anchor="middle" font-size="12" fill="#b07d12" font-weight="700">右扩界 ${bR}</text>`);
  }

  // 拉条（随 d 移动）
  const stripL = m.anchor + view.d;
  const sx0 = X(stripL);
  const sw = m.strip_length * scale;
  parts.push(`<rect x="${sx0.toFixed(1)}" y="${STRIP_Y}" width="${sw.toFixed(1)}" height="${STRIP_H}" rx="7" fill="url(#stripGrad)" stroke="#6f4520" stroke-width="1.6"/>`);
  // 拉片
  parts.push(`<rect x="${(sx0 + sw).toFixed(1)}" y="${STRIP_Y + 34}" width="16" height="40" rx="3" fill="#6f4520" stroke="#4e3015" stroke-width="1"/>`);
  parts.push(`<text x="${(sx0 + 10).toFixed(1)}" y="${STRIP_Y + 20}" font-size="12.5" fill="#fff3df" font-weight="700">拉条 L=${m.strip_length}mm</text>`);

  // 图格（当前 d 位置）
  const activeStop = m.stops.find((s) => s.id === view.activeStopId);
  const resultStop = S?.analysis?.stops?.find((s) => s.id === view.activeStopId);
  m.cells.forEach((c, i) => {
    const [a, b] = ProofGeo.cellAt(c, m.anchor, view.d);
    const x = X(a), wpx = (b - a) * scale;
    const col = PALETTE[i % PALETTE.length];
    const intersects = b > wl && a < wr;
    const isTarget = activeStop && activeStop.cell_id === c.id;
    const stroke = intersects ? "#7a1f12" : col.dark;
    const sw2 = intersects ? 3 : isTarget ? 2.4 : 1.4;
    parts.push(`<rect x="${x.toFixed(1)}" y="${CELL_Y}" width="${Math.max(2, wpx).toFixed(1)}" height="${CELL_H}" rx="5" fill="${col.fill}" stroke="${stroke}" stroke-width="${sw2}"/>`);
    if (wpx > 44) {
      parts.push(`<text x="${(x + wpx / 2).toFixed(1)}" y="${CELL_Y + 38}" text-anchor="middle" font-size="13.5" font-weight="700" fill="#ffffff">${esc(c.name)}</text>`);
      if (wpx > 78) parts.push(`<text x="${(x + wpx / 2).toFixed(1)}" y="${CELL_Y + 60}" text-anchor="middle" font-size="11" fill="rgba(255,255,255,.85)" font-variant-numeric="tabular-nums">条上 [${c.x}, ${c.x + c.w}]</text>`);
    } else if (wpx > 18) {
      parts.push(`<text x="${(x + wpx / 2).toFixed(1)}" y="${CELL_Y + 50}" text-anchor="middle" font-size="11" fill="#fff">${esc(c.name.slice(0, 2))}</text>`);
    }
  });

  // 纸面（正常模式用 evenodd 挖出窗洞；透视模式半透明整张）
  const xWL = X(wl), xWR = X(wr), winW = xWR - xWL;
  if (view.xray) {
    parts.push(`<rect x="0" y="0" width="${VW}" height="${VH}" fill="#f3e9d2" opacity="0.5"/>`);
    parts.push(`<rect x="${xWL.toFixed(1)}" y="${WIN_Y}" width="${winW.toFixed(1)}" height="${WIN_H}" fill="none" stroke="#8a6d3b" stroke-width="2.2" stroke-dasharray="9 6"/>`);
  } else {
    const paperPath =
      `M0 0 H${VW} V${VH} H0 Z ` +
      `M${xWL.toFixed(1)} ${WIN_Y} H${xWR.toFixed(1)} V${WIN_Y + WIN_H} H${xWL.toFixed(1)} Z`;
    parts.push(`<path d="${paperPath}" fill="url(#paperGrad)" fill-rule="evenodd" stroke="#c2b184" stroke-width="1.6"/>`);
    // 窗洞内切阴影
    parts.push(`<rect x="${xWL.toFixed(1)}" y="${WIN_Y}" width="${winW.toFixed(1)}" height="${WIN_H}" fill="none" stroke="rgba(74,52,20,.35)" stroke-width="5"/>`);
  }

  // 选中档扫掠包络
  if (view.sweep && activeStop) {
    const target = m.cells.find((c) => c.id === activeStop.cell_id);
    const verdictPass = resultStop ? resultStop.pass : true;
    if (target) {
      const [tL, tR] = ProofGeo.sweptSpan(target, m.anchor, activeStop.d_lo, activeStop.d_hi);
      const tx = X(tL), tw = (tR - tL) * scale;
      const col = verdictPass ? "#2e7d4f" : "#c1452f";
      parts.push(`<rect x="${tx.toFixed(1)}" y="${CELL_Y - 10}" width="${Math.max(2, tw).toFixed(1)}" height="${CELL_H + 20}" rx="6" fill="${col}" opacity="0.08" stroke="${col}" stroke-width="2" stroke-dasharray="8 5"/>`);
      parts.push(`<text x="${tx.toFixed(1)}" y="${CELL_Y - 16}" font-size="12" font-weight="700" fill="${col}">目标扫掠 · ${esc(target.name)} [${tL}, ${tR}]</text>`);
      for (const c of m.cells) {
        if (c.id === target.id) continue;
        const [sL, sR] = ProofGeo.sweptSpan(c, m.anchor, activeStop.d_lo, activeStop.d_hi);
        const leak = ProofGeo.intersects(sL, sR, wl, wr);
        const col2 = leak ? "#c1452f" : "#9a8f76";
        const ex = X(sL), ew = (sR - sL) * scale;
        parts.push(`<rect x="${ex.toFixed(1)}" y="${CELL_Y - 4}" width="${Math.max(2, ew).toFixed(1)}" height="${CELL_H + 8}" rx="5" fill="none" stroke="${col2}" stroke-width="${leak ? 2 : 1.3}" stroke-dasharray="${leak ? "6 4" : "3 5"}" opacity="${leak ? 0.95 : 0.7}"/>`);
      }
    }
  }

  // 窗尺寸标注
  const dimY = 352;
  parts.push(`<line x1="${xWL.toFixed(1)}" y1="${WIN_Y + WIN_H}" x2="${xWL.toFixed(1)}" y2="${dimY + 6}" stroke="#8a6d3b" stroke-width="1.4"/>`);
  parts.push(`<line x1="${xWR.toFixed(1)}" y1="${WIN_Y + WIN_H}" x2="${xWR.toFixed(1)}" y2="${dimY + 6}" stroke="#8a6d3b" stroke-width="1.4"/>`);
  parts.push(`<line x1="${xWL.toFixed(1)}" y1="${dimY}" x2="${xWR.toFixed(1)}" y2="${dimY}" stroke="#8a6d3b" stroke-width="1.6"/>`);
  parts.push(`<path d="M${xWL + 7} ${dimY - 4} L${xWL} ${dimY} L${xWL + 7} ${dimY + 4} Z" fill="#8a6d3b"/>`);
  parts.push(`<path d="M${xWR - 7} ${dimY - 4} L${xWR} ${dimY} L${xWR - 7} ${dimY + 4} Z" fill="#8a6d3b"/>`);
  parts.push(`<text x="${((xWL + xWR) / 2).toFixed(1)}" y="${dimY + 22}" text-anchor="middle" font-size="13.5" font-weight="700" fill="#6f4520" font-variant-numeric="tabular-nums">已开窗 [${wl}, ${wr}] · 宽 ${wr - wl}mm</text>`);

  svg.innerHTML = parts.join("");
  updateLiveStatus(m);
}

function updateLiveStatus(m) {
  m = m || previewModel();
  const wl = m.window_left, wr = m.window_right;
  const lines = [];
  let bad = false, anyVisible = false;
  for (const c of m.cells) {
    const [a, b] = ProofGeo.cellAt(c, m.anchor, view.d);
    if (!ProofGeo.intersects(a, b, wl, wr)) continue;
    anyVisible = true;
    const ov = ProofGeo.overlapWidth(a, b, wl, wr);
    if (ProofGeo.fullyInside(a, b, wl, wr)) {
      lines.push(`<span class="clear-ok">「${esc(c.name)}」完整在窗内 [${a}, ${b}]</span>`);
    } else {
      bad = true;
      lines.push(`<span class="clear-bad">「${esc(c.name)}」仅露出 ${ov}mm（区间 [${a}, ${b}]）</span>`);
    }
  }
  const activeStop = m.stops.find((s) => s.id === view.activeStopId);
  let rangeNote = "";
  if (activeStop) {
    const inside = view.d >= activeStop.d_lo && view.d <= activeStop.d_hi;
    rangeNote = `　选中档「${esc(activeStop.name)}」实测段 [${activeStop.d_lo}, ${activeStop.d_hi}]，滑杆${inside ? "在段内" : "在段外"}`;
  }
  const el = $("#liveStatus");
  el.className = "live-status " + (bad ? "bad" : anyVisible ? "ok" : "");
  el.innerHTML = `当前 d=${view.d}mm：${lines.length ? lines.join("；") : "窗内暂无图格"}。${rangeNote}`;
  $("#dValue").textContent = view.d;
  const slider = $("#dSlider");
  if (document.activeElement !== slider) slider.value = view.d;
}

/* ---------------- 档位 chips ---------------- */

function renderChips() {
  const wrap = $("#stopChips");
  const stops = S?.analysis?.stops || draft.stops.map((s) => ({ ...s, pass: null }));
  wrap.innerHTML = stops.map((s) => {
    const cls = s.pass === true ? "pass" : s.pass === false ? "fail" : "";
    const active = s.id === view.activeStopId ? " active" : "";
    return `<button type="button" class="stop-chip ${cls}${active}" data-chip="${esc(s.id)}">
      <span class="dot"></span>${esc(s.name)}
      <span class="range">${s.d_lo}~${s.d_hi}mm · ${esc(s.cell_name || draft.cells.find((c) => c.id === s.cell_id)?.name || "")}</span>
    </button>`;
  }).join("");
}

/* ---------------- 试装结果 ---------------- */

function renderResults() {
  const badge = $("#overallBadge");
  const body = $("#resultBody");
  const a = S?.analysis;
  if (!a) {
    badge.className = "verdict-badge none";
    badge.textContent = "未试装";
    body.innerHTML = `<tr><td colspan="7" class="empty-cell">尚未试装 —— 点「保存录入并试装」。</td></tr>`;
    return;
  }
  badge.className = "verdict-badge " + (a.overall_pass ? "pass" : "fail");
  badge.textContent = a.overall_pass ? `全部合格（${a.pass_count}/${a.stop_count}）` : `未过 ${a.stop_count - a.pass_count} 档（${a.pass_count}/${a.stop_count} 合格）`;
  body.innerHTML = a.stops.map((s) => {
    const cl = s.target.clear_left, cr = s.target.clear_right;
    const marginCls = cl >= 0 && cr >= 0 ? "clear-ok" : "clear-bad";
    const leakHtml = s.leaks.length
      ? s.leaks.map((l) => `<span class="leak-pill">${esc(l.cell_name)} +${l.overlap_mm}mm${l.overlap_d ? ` @d${l.overlap_d[0]}${l.overlap_d[0] === l.overlap_d[1] ? "" : "~" + l.overlap_d[1]}` : ""}</span>`).join("")
      : (s.edge_touches.length ? `<span class="tag warn">邻格贴边 ${s.edge_touches.length}</span>` : `<span class="muted">无</span>`);
    const reasons = s.pass
      ? `<span class="clear-ok">整段位移露全，且无其他图格露出。</span>` +
        (s.edge_touches.length ? `<br><span class="muted">贴边提示：${s.edge_touches.map((t) => esc(t.cell_name)).join("、")}（端点相贴，无重叠）</span>` : "")
      : `<ul class="reason-list">${s.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`;
    return `<tr class="${s.pass ? "row-pass" : "row-fail"}" data-stop-row="${esc(s.id)}">
      <td><b>${esc(s.name)}</b></td>
      <td class="num-cell">[${s.d_lo}, ${s.d_hi}]</td>
      <td>${esc(s.cell_name)}</td>
      <td class="num-cell ${marginCls}">${cl >= 0 ? "+" : ""}${cl} / ${cr >= 0 ? "+" : ""}${cr}</td>
      <td>${leakHtml}</td>
      <td><span class="tag ${s.pass ? "pass" : "fail"}">${s.pass ? "合格" : "未过"}</span></td>
      <td>${reasons}</td>
    </tr>`;
  }).join("");
}

/* ---------------- 返修方案 / 台账 / 无解 ---------------- */

function renderRepairs() {
  const card = $("#repairCard");
  const a = S?.analysis;
  const rep = a?.repairs;
  const needed = !!(rep && rep.needed);
  const hasOrders = (S.repair_orders || []).length > 0;
  // 没有未过档且从未开过返修单时才隐藏整张卡；台账在返修流程中始终保留并刷新
  if (!needed && !hasOrders) { card.hidden = true; return; }
  card.hidden = false;

  const summary = $("#repairSummary");
  const planGrid = $("#planGrid");
  if (needed) {
    summary.style.display = "";
    planGrid.style.display = "";
    summary.textContent = rep.any_feasible
      ? "以下返修尺寸已通过逐档试算，可下发返修单"
      : "两类允许的返修手段均无解，未过档位已标出，实测数据保留";

    planGrid.innerHTML = rep.plans.map((p) => {
      const status = p.feasible
        ? `<span class="plan-status ok">✓ 试算全过</span>`
        : `<span class="plan-status no">✕ 不可行</span>`;
      let dims = "";
      if (p.strategy === "expand") {
        const d = p.dimensions;
        dims = `<ul class="dim-list">
          <li><span>新窗左缘</span><b>${S.project.window_left} → ${d.window_left}（左扩 ${d.expand_left_mm}mm）</b></li>
          <li><span>新窗右缘</span><b>${S.project.window_right} → ${d.window_right}（右扩 ${d.expand_right_mm}mm）</b></li>
          <li><span>允许边界</span><b>[${d.bound_left}, ${d.bound_right}]</b></li>
        </ul>`;
      } else {
        const segTxt = p.feasible_segments.slice(0, 5).map(([x, y]) => x === y ? `${x}` : `[${x}, ${y}]`).join("、");
        dims = `<ul class="dim-list">
          <li><span>整体移图量 δ</span><b>${esc(p.delta_text)}</b></li>
          <li><span>条内允许 δ 区间</span><b>[${p.strip_range[0]}, ${p.strip_range[1]}]</b></li>
          <li><span>可行 δ 段（最近优先）</span><b>${esc(segTxt || "—")}</b></li>
          ${p.strip_margins ? `<li><span>移后条端最小余量</span><b>左 ${p.strip_margins.left_min} / 右 ${p.strip_margins.right_min} mm</b></li>` : ""}
        </ul>
        ${p.new_cells ? `<div class="new-cells-mini">新条上坐标：${p.new_cells.map((c) => `${esc(c.name)} <code>x=${c.x}</code>`).join("　")}</div>` : ""}`;
      }
      const residual = p.residual_stops?.length
        ? `<ul class="plan-reasons">${p.residual_stops.map((r) => `<li>仍未过：${esc(r.name)}（${esc((r.reasons || [])[0] || "见试装表")}）</li>`).join("")}</ul>` : "";
      const reasons = !p.feasible ? `<ul class="plan-reasons">${p.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}${residual}</ul>` : "";
      const btn = p.feasible
        ? `<button class="btn btn-primary" type="button" data-action="issue-plan" data-strategy="${p.strategy}">生成返修单（${p.strategy === "expand" ? "扩窗" : "移图重印"}）</button>`
        : `<button class="btn btn-secondary" type="button" disabled>此方案无解</button>`;
      return `<div class="plan-card ${p.feasible ? "viable" : "dead"}">
        <h3>${esc(p.title)} ${status}</h3>
        ${dims}
        <p class="plan-note">${esc(p.apply_note)}</p>
        ${reasons}
        ${btn}
      </div>`;
    }).join("");
  } else {
    summary.style.display = "none";
    planGrid.style.display = "none";
    planGrid.innerHTML = "";
  }

  const orders = S.repair_orders || [];
  $("#ordersBody").innerHTML = orders.length ? orders.map((o) => `
    <tr>
      <td><b>${esc(o.id)}</b></td>
      <td>${esc(o.title)}</td>
      <td class="num-cell" style="max-width:320px">${orderDimText(o)}</td>
      <td><span class="status-badge st-${o.status}">${STATUS_TEXT[o.status] || o.status}</span></td>
      <td class="num-cell muted">${esc((o.created_at || "").replace("T", " ").slice(0, 16))}</td>
      <td>${o.status === "issued"
        ? `<button class="btn btn-primary" type="button" data-action="apply-order" data-id="${esc(o.id)}">应用返修</button>`
        : o.status === "applied" ? `<span class="muted">已改样，待重测</span>` : `<span class="muted">—</span>`}</td>
    </tr>`).join("")
    : `<tr><td colspan="6" class="empty-cell">还没有返修单。</td></tr>`;

  const box = $("#unsolvedBox");
  if (needed && rep.unsolved_stops?.length) {
    box.hidden = false;
    box.innerHTML = `<h3>⚠ 无解档位（两种返修均不可行，实测已保留）</h3>
      <ul>${rep.unsolved_stops.map((u) => `<li><b>${esc(u.name)}</b>：${u.reasons.map(esc).join("；")}</li>`).join("")}</ul>
      <div class="keep-measure">已保留各档最新实测位移范围，不会被返修建议覆盖；请调整图格间距/窗位/扩界后重新录入试装，或与设计方协商改版。</div>`;
  } else {
    box.hidden = true;
    box.innerHTML = "";
  }
}

function orderDimText(o) {
  if (o.strategy === "expand") {
    const d = o.dimensions;
    return `新窗 [${d.window_left}, ${d.window_right}]` +
      `（左扩 ${d.expand_left_mm} / 右扩 ${d.expand_right_mm}mm）`;
  }
  return esc(o.dimensions.delta_text || `δ=${o.dimensions.delta}mm`);
}

/* ---------------- 闸门 / 重测历史 / 交样单 ---------------- */

function renderGate() {
  const list = $("#gateList");
  const gate = GATE || { checks: [] };
  list.innerHTML = gate.checks.map((c) => `
    <div class="gate-item ${c.ok ? "ok" : "no"}">
      <span class="gate-icon">${c.ok ? "✓" : "!"}</span>
      <span><b>${esc(c.label)}</b><span class="gate-detail">${esc(c.detail)}</span></span>
    </div>`).join("");
  $("#submitBtn").disabled = !gate.can_submit || !!S.submission;
  $("#submitBtn").textContent = S.submission ? `已交样（${S.submission.id}）` : "交样";
  $("#printSheetBtn").hidden = !S.submission;
}

function renderRetestHistory() {
  const el = $("#retestHistory");
  const list = S.retests || [];
  el.innerHTML = list.length ? `<h3 style="font-size:13.5px;color:var(--brand-deep)">重测记录（旧返修单已按轮次停用）</h3>` +
    list.map((r) => `<div class="retest-record"><b>${esc(r.id)}</b> · ${esc(r.at.replace("T", " ").slice(0, 19))} · ` +
      r.ranges.map((x) => `${esc(S.project.stops.find((s) => s.id === x.id)?.name || x.id)} [${x.d_lo}, ${x.d_hi}]`).join("　") +
    `</div>`).join("") : "";
}

function renderDelivery() {
  const sheet = $("#deliverySheet");
  const sub = S.submission;
  if (!sub) { sheet.hidden = true; sheet.innerHTML = ""; return; }
  sheet.hidden = false;
  sheet.innerHTML = `
    <h2>立体书拉条打样 · 交样单</h2>
    <div class="sheet-meta">
      <span>单号：<b>${esc(sub.id)}</b></span>
      <span>交样时间：${esc(sub.at.replace("T", " ").slice(0, 19))}</span>
      <span>样版版本：v${sub.design_seq}</span>
      <span>实测版本：v${sub.measure_seq}</span>
      <span>试装指纹：${esc(sub.fingerprint)}</span>
      <span>重测轮次：${sub.retest_count}</span>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>档位</th><th>实测位移 mm</th><th>应露图格</th><th>目标扫掠区间</th><th>左/右余量</th><th>串窗</th><th>结论</th></tr></thead>
      <tbody>${sub.stop_results.map((r) => `<tr>
        <td>${esc(r.name)}</td>
        <td class="num-cell">[${r.d_lo}, ${r.d_hi}]</td>
        <td>${esc(r.cell_name)}</td>
        <td class="num-cell">[${r.target_sweep[0]}, ${r.target_sweep[1]}]</td>
        <td class="num-cell">${r.clear_left}/${r.clear_right}</td>
        <td>${r.leaks.length ? r.leaks.map((l) => `${esc(l.cell_name)}+${l.overlap_mm}`).join("、") : "无"}</td>
        <td><span class="tag pass">合格</span></td>
      </tr>`).join("")}</tbody>
    </table></div>
    <div class="sheet-meta" style="margin-top:12px">
      <span>开窗：[${sub.project.window_left}, ${sub.project.window_right}] mm</span>
      <span>拉条长度：${sub.project.strip_length} mm</span>
      <span>图格：${sub.project.cells.map((c) => `${esc(c.name)}@[${c.x},${c.x + c.w}]`).join("；")}</span>
    </div>
    ${sub.repair_orders.length ? `<div class="sheet-meta"><span>返修单历史：${sub.repair_orders.map((o) => `${esc(o.id)}(${STATUS_TEXT[o.status] || o.status})`).join("、")}</span></div>` : ""}
    <div class="sheet-sign"><span>打样负责人：____________</span><span>校对：____________</span><span>日期：____________</span></div>`;
}

function renderAll() {
  syncParamInputs();
  renderCellsTable();
  renderStopsTable();
  updateSliderBounds();
  renderChips();
  renderPreview();
  renderResults();
  renderRepairs();
  renderStepper();
  renderGate();
  renderRetestHistory();
  renderDelivery();
  $("#presetSelect").value = S.preset || "demo";
}

/* ---------------- 动作 ---------------- */

async function saveDraftAndAnalyze() {
  const errBox = $("#formError");
  errBox.hidden = true;
  try {
    const saved = await api("/api/project", { method: "POST", body: draft });
    applyServerResponse(saved);
    const analyzed = await api("/api/analyze", { method: "POST" });
    applyServerResponse(analyzed);
    const a = S.analysis;
    toast(a.overall_pass ? `试装完成：${a.pass_count}/${a.stop_count} 档全部合格` : `试装完成：${a.pass_count}/${a.stop_count} 档合格，有未过档位`, a.overall_pass ? "success" : "error");
    scrollToEl($("#resultCard"));
  } catch (e) {
    if (e.data?.errors) {
      errBox.textContent = "录入校验未通过：\n" + e.data.errors.map((x) => "· " + x).join("\n");
      errBox.hidden = false;
    } else {
      errBox.textContent = e.message;
      errBox.hidden = false;
    }
    toast(e.message, "error");
  }
}

async function loadPreset() {
  const preset = $("#presetSelect").value;
  if (!window.confirm(`载入「${$("#presetSelect").selectedOptions[0].textContent}」将覆盖当前工作台数据，确定？`)) return;
  try {
    const data = await api("/api/reset", { method: "POST", body: { preset } });
    view.activeStopId = null;
    view.d = 0;
    applyServerResponse(data);
    toast("已载入示例数据并完成首检", "success");
  } catch (e) { toast(e.message, "error"); }
}

async function issuePlan(strategy, btn) {
  btn.disabled = true;
  try {
    const data = await api("/api/repair/issue", { method: "POST", body: { strategy } });
    applyServerResponse(data);
    toast(`返修单 ${data.order.id} 已下发，核对尺寸后点「应用返修」`, "success");
  } catch (e) {
    btn.disabled = false;
    toast(e.data?.error || e.message, "error");
  }
}

async function applyOrder(orderId) {
  try {
    const data = await api("/api/repair/apply", { method: "POST", body: { order_id: orderId } });
    applyServerResponse(data);
    toast(`返修单 ${orderId} 已应用到样版（v${S.design_seq}）。请录入重测数据。`, "success");
    openRetestModal();
  } catch (e) { toast(e.message, "error"); }
}

function openRetestModal() {
  const body = $("#retestBody");
  body.innerHTML = S.project.stops.map((s) => {
    const cell = S.project.cells.find((c) => c.id === s.cell_id);
    return `<tr>
      <td><b>${esc(s.name)}</b></td>
      <td>${esc(cell?.name || s.cell_id)}</td>
      <td><input type="number" step="1" data-rt-id="${esc(s.id)}" data-rt-field="d_lo" value="${s.d_lo}"></td>
      <td><input type="number" step="1" data-rt-id="${esc(s.id)}" data-rt-field="d_hi" value="${s.d_hi}"></td>
    </tr>`;
  }).join("");
  $("#retestError").hidden = true;
  $("#retestModal").hidden = false;
}

function closeRetestModal() { $("#retestModal").hidden = true; }

async function submitRetest() {
  const errBox = $("#retestError");
  errBox.hidden = true;
  const ranges = [];
  $$("#retestBody input[data-rt-id]").forEach((inp) => {
    const id = inp.dataset.rtId;
    let row = ranges.find((r) => r.id === id);
    if (!row) { row = { id }; ranges.push(row); }
    row[inp.dataset.rtField] = inp.value === "" ? "" : Number(inp.value);
  });
  try {
    const data = await api("/api/retest", { method: "POST", body: { ranges } });
    applyServerResponse(data);
    closeRetestModal();
    const a = S.analysis;
    if (a.overall_pass) {
      toast(`重测已提交，旧返修单已停用；最新实测 ${a.pass_count}/${a.stop_count} 档合格，可以交样`, "success");
      scrollToEl($("#retestCard"));
    } else {
      toast(`重测已提交，旧返修单已停用；仍有 ${a.stop_count - a.pass_count} 档未过，请重新返修`, "error");
      scrollToEl($("#resultCard"));
    }
  } catch (e) {
    errBox.textContent = (e.data?.errors || [e.message]).map((x) => "· " + x).join("\n");
    errBox.hidden = false;
  }
}

async function submitSample() {
  try {
    const data = await api("/api/submit", { method: "POST" });
    applyServerResponse(data);
    toast(`交样单 ${data.submission.id} 已生成`, "success");
    scrollToEl($("#deliverySheet"));
  } catch (e) {
    toast(e.data?.error || e.message, "error");
    if (e.data?.gate) { GATE = e.data.gate; renderGate(); renderStepper(); }
  }
}

/* ---------------- 播放滑杆 ---------------- */

function startPlay() {
  if (playing) return;
  playing = true;
  $("#playBtn").textContent = "⏸ 暂停";
  lastTs = 0;
  const [lo, hi] = sliderBounds();
  if (view.d >= hi) playDir = -1;
  if (view.d <= lo) playDir = 1;
  const frame = (ts) => {
    if (!playing) return;
    if (!lastTs) lastTs = ts;
    const dt = Math.min(0.05, (ts - lastTs) / 1000);
    lastTs = ts;
    const [lo2, hi2] = sliderBounds();
    view.d += playDir * 38 * dt;
    if (view.d >= hi2) { view.d = hi2; playDir = -1; }
    if (view.d <= lo2) { view.d = lo2; playDir = 1; }
    view.d = Math.round(view.d);
    const slider = $("#dSlider");
    slider.value = view.d;
    renderPreview();
    rafId = requestAnimationFrame(frame);
  };
  rafId = requestAnimationFrame(frame);
}

function stopPlay() {
  playing = false;
  $("#playBtn").textContent = "▶ 扫动";
  if (rafId) cancelAnimationFrame(rafId);
  rafId = null;
}

/* ---------------- 事件绑定 ---------------- */

function bindStatic() {
  $$("[data-bind]").forEach((inp) => {
    inp.addEventListener("input", () => {
      const key = inp.dataset.bind;
      const raw = inp.value;
      if (raw.trim() === "") { draft[key] = ""; inp.classList.add("invalid"); }
      else {
        const n = Number(raw);
        if (Number.isInteger(n)) { draft[key] = n; inp.classList.remove("invalid"); }
        else { draft[key] = raw; inp.classList.add("invalid"); }
      }
      markDirty();
      renderCellHint();
      renderPreview();
    });
  });

  $("#cellsBody").addEventListener("input", (e) => {
    const inp = e.target.closest("input[data-field]");
    if (!inp) return;
    const tr = inp.closest("tr");
    const idx = Number(tr.dataset.idx);
    const field = inp.dataset.field;
    const raw = inp.value;
    if (field === "name") draft.cells[idx].name = raw;
    else {
      const n = Number(raw);
      draft.cells[idx][field] = raw === "" ? "" : Number.isInteger(n) ? n : raw;
      inp.classList.toggle("invalid", raw !== "" && !Number.isInteger(n));
    }
    markDirty();
    renderCellHint();
    renderPreview();
  });

  $("#stopsBody").addEventListener("input", (e) => {
    const inp = e.target.closest("input[data-field]");
    if (!inp) return;
    const idx = Number(inp.closest("tr").dataset.idx);
    const field = inp.dataset.field;
    const raw = inp.value;
    if (field === "name") draft.stops[idx].name = raw;
    else {
      const n = Number(raw);
      draft.stops[idx][field] = raw === "" ? "" : Number.isInteger(n) ? n : raw;
      inp.classList.toggle("invalid", raw !== "" && !Number.isInteger(n));
    }
    markDirty();
    updateSliderBounds();
    renderPreview();
  });
  $("#stopsBody").addEventListener("change", (e) => {
    const sel = e.target.closest("select[data-field=cell_id]");
    if (!sel) return;
    const idx = Number(sel.closest("tr").dataset.idx);
    draft.stops[idx].cell_id = sel.value;
    markDirty();
    renderPreview();
  });

  $("#addCellBtn").addEventListener("click", () => {
    const n = draft.cells.length + 1;
    draft.cells.push({ id: `new-c-${Date.now()}`, name: `新图格${n}`, x: 0, w: 30 });
    markDirty(); renderCellsTable(); renderStopsTable(); renderPreview();
  });
  $("#addStopBtn").addEventListener("click", () => {
    const n = draft.stops.length + 1;
    draft.stops.push({ id: `new-s-${Date.now()}`, name: `新档位${n}`, d_lo: 0, d_hi: 0, cell_id: draft.cells[0]?.id || "" });
    markDirty(); renderStopsTable(); updateSliderBounds(); renderChips(); renderPreview();
  });

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    if (action === "remove-cell") {
      const idx = Number(btn.closest("tr").dataset.idx);
      const removed = draft.cells[idx];
      draft.cells.splice(idx, 1);
      if (!draft.cells.length) { draft.cells.push({ id: `new-c-${Date.now()}`, name: "新图格", x: 0, w: 30 }); }
      const fallback = draft.cells[0].id;
      draft.stops.forEach((s) => { if (s.cell_id === removed.id) s.cell_id = fallback; });
      markDirty(); renderCellsTable(); renderStopsTable(); renderPreview();
    } else if (action === "remove-stop") {
      const idx = Number(btn.closest("tr").dataset.idx);
      draft.stops.splice(idx, 1);
      if (!draft.stops.length) draft.stops.push({ id: `new-s-${Date.now()}`, name: "新档位", d_lo: 0, d_hi: 0, cell_id: draft.cells[0]?.id || "" });
      markDirty(); renderStopsTable(); updateSliderBounds(); renderChips(); renderPreview();
    } else if (action === "issue-plan") {
      issuePlan(btn.dataset.strategy, btn);
    } else if (action === "apply-order") {
      applyOrder(btn.dataset.id);
    }
  });

  $("#stopChips").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-chip]");
    if (!chip) return;
    stopPlay();
    view.activeStopId = chip.dataset.chip;
    const s = previewModel().stops.find((x) => x.id === view.activeStopId);
    if (s) view.d = Math.round((s.d_lo + s.d_hi) / 2);
    $("#dSlider").value = view.d;
    renderChips(); renderPreview();
  });

  $("#dSlider").addEventListener("input", (e) => {
    stopPlay();
    view.d = Number(e.target.value);
    renderPreview();
  });
  $("#playBtn").addEventListener("click", () => { playing ? stopPlay() : startPlay(); });
  $("#xrayToggle").addEventListener("change", (e) => { view.xray = e.target.checked; renderPreview(); });
  $("#sweepToggle").addEventListener("change", (e) => { view.sweep = e.target.checked; renderPreview(); });

  $("#saveAnalyzeBtn").addEventListener("click", saveDraftAndAnalyze);
  $("#analyzeBtn").addEventListener("click", saveDraftAndAnalyze);
  $("#loadPresetBtn").addEventListener("click", loadPreset);

  $("#retestOpenBtn").addEventListener("click", openRetestModal);
  $("#retestCloseBtn").addEventListener("click", closeRetestModal);
  $("#retestCancelBtn").addEventListener("click", closeRetestModal);
  $("#retestSubmitBtn").addEventListener("click", submitRetest);
  $("#retestModal").addEventListener("click", (e) => { if (e.target.id === "retestModal") closeRetestModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#retestModal").hidden) closeRetestModal(); });

  $("#submitBtn").addEventListener("click", submitSample);
  $("#printSheetBtn").addEventListener("click", () => window.print());
}

/* ---------------- 启动 ---------------- */

(async function init() {
  try {
    const data = await api("/api/state");
    S = data.state;
    GATE = data.gate;
    draft = clone(S.project);
    view.activeStopId = firstFailedStopId() || S.project.stops[0]?.id || null;
    const ms = previewModel();
    const active = ms.stops.find((s) => s.id === view.activeStopId) || ms.stops[0];
    view.d = active ? Math.round((active.d_lo + active.d_hi) / 2) : 0;
    bindStatic();
    renderAll();
    updateSaveState();
  } catch (e) {
    document.body.insertAdjacentHTML("beforeend",
      `<div class="toast error" style="display:block;position:fixed">启动失败：${esc(e.message)}</div>`);
  }
})();
