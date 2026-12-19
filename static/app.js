"use strict";
// Plain JavaScript. The analysis runs in a background worker (Python in your browser). Files are never uploaded.
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = v => v == null ? "–" : Number(v).toLocaleString(undefined, {maximumFractionDigits: 2});
const STEPS = ["welcome", "files", "report", "mapping", "quality", "analysis"];
let fields = [];
let lastView = null, hasFiles = false;

function show(id) {
  STEPS.forEach(s => $(s).hidden = s !== id);
  if (["report", "mapping", "quality", "analysis"].includes(id)) lastView = id;
  $("clear").hidden = !hasFiles;
  const stage = {welcome: 0, files: 1}[id] ?? 2;
  document.querySelectorAll("#stepper li").forEach((li, i) => { li.classList.toggle("on", i === stage); li.classList.toggle("done", i < stage); });
  window.scrollTo(0, 0);
}
// Messages appear in a box fixed to the bottom of the screen, so they are seen wherever you have scrolled.
function banner(msg) { $("bannertext").textContent = msg || ""; $("banner").hidden = !msg; }
$("bannerclose").addEventListener("click", () => banner(""));

// "Working..." box with a progress bar. With a percentage it shows real progress; without one it shows a moving bar.
let engineReady = false;
function busy(text, pct) {
  $("busy").hidden = false;
  document.body.classList.add("working");
  $("busytext").textContent = pct == null ? text : `${text} · ${Math.round(pct)}%`;
  $("busybar").classList.toggle("det", pct != null);
  $("busybar").style.width = pct == null ? "" : pct + "%";
}
function idle() { $("busy").hidden = true; document.body.classList.remove("working"); }
const WORKING = {upload: "Checking your files...", report: "Analysing your data...", sales_select: "Preparing the table...", mapping: "Checking data quality...",
  clean: "Applying your cleaning choices...", analysis: "Calculating results...", ask: "Working out the answer...", clear: "Clearing data..."};

// The Python engine (pandas) runs in worker.js inside this browser tab.
const worker = new Worker("static/worker.js");
let nextId = 1;
const waiting = new Map();
worker.onmessage = e => {
  const m = e.data;
  if (m.status) { engineReady = m.status === "ready"; $("engine").textContent = m.text; return; }
  const w = waiting.get(m.id);
  waiting.delete(m.id);
  m.ok ? w.resolve(m.data) : w.reject(new Error(m.error));
};
const callPython = (fn, body, files) => new Promise((resolve, reject) => {
  const id = nextId++;
  waiting.set(id, {resolve, reject});
  worker.postMessage({id, fn, body, files}, (files || []).map(f => f.data));
});

// Calls one analysis function. Returns the data, or null after showing a friendly error.
// quiet = true: the caller shows its own progress.
async function post(url, body, files, quiet) {
  banner("");
  const fn = url.replace("/api/", "").replace("/", "_");
  if (!quiet) busy(engineReady ? WORKING[fn] : "Waiting for the analysis engine to finish loading...");
  try {
    const d = await callPython(fn, body, files);
    if (d.error) throw new Error(d.error);
    return d;
  } catch (e) {
    banner(e.message);
    return null;
  } finally {
    if (!quiet) idle();
  }
}

// ---- Step 1: upload files (CSV files, a folder, or a ZIP) ----
let reportsData = [];
async function upload(list) {
  if (!list.length) return;
  if ([...list].reduce((t, f) => t + f.size, 0) > 150 * 1024 * 1024) return banner("These files are too large for the browser version (limit about 150 MB in total).");
  const files = [];
  for (const f of list) {  // read one file at a time so the progress bar is real
    busy(`Reading file ${files.length + 1} of ${list.length}`, files.length / list.length * 100);
    files.push({name: f.webkitRelativePath || f.name, data: await f.arrayBuffer()});
  }
  idle();
  const d = await post("/api/upload", null, files);
  if (!d) return;
  banner("");
  $("skipped").textContent = d.skipped.length ? "Skipped: " + d.skipped.join("; ") : "";
  $("filelist").innerHTML = d.files.map(f => `<label class="card" style="display:block"><input type="checkbox" value="${esc(f.name)}" checked>
    ${esc(f.name)} <span class="small">(${f.rows} rows, ${f.columns} columns)</span></label>`).join("");
  hasFiles = true;
  show("files");
}
$("sample").addEventListener("click", async () => {
  const r = await fetch("sample_sales.csv");
  upload([new File([await r.blob()], "sample_sales.csv")]);
});
$("file").addEventListener("change", e => upload(e.target.files));
$("folder").addEventListener("change", e => upload(e.target.files));

const picked = () => ({files: [...document.querySelectorAll("#filelist input:checked")].map(i => i.value),
                       combine: document.querySelector("input[name=scope]:checked").value === "combine"});

$("runreport").addEventListener("click", async () => {
  const p = picked();
  if (!p.files.length) return banner("Tick at least one file.");
  banner("");
  $("reports").innerHTML = '<p class="small">Analysing...</p>';
  show("report");
  // Separate files are analysed one by one, so the progress bar shows real progress.
  const jobs = p.combine && p.files.length > 1 ? [p] : p.files.map(f => ({files: [f], combine: false}));
  const results = [];
  for (let i = 0; i < jobs.length; i++) {
    busy(jobs.length > 1 ? `Analysing file ${i + 1} of ${jobs.length}` : "Analysing your data...", jobs.length > 1 ? i / jobs.length * 100 : null);
    const d = await post("/api/report", {...jobs[i], actions: []}, null, true);
    if (!d) { idle(); return show("files"); }
    results.push(...d.reports);
  }
  idle();
  reportsData = results;
  $("reports").innerHTML = results.map((r, i) => `<div class="rep" data-i="${i}">${reportHtml(r)}</div>`).join("");
});

// Back buttons and clickable progress bar (nothing is lost when you go back)
document.querySelectorAll(".back").forEach(b => b.addEventListener("click", () => show(b.dataset.to)));
document.querySelectorAll("#stepper li").forEach((li, i) => li.addEventListener("click", () => {
  if (i === 0) show("welcome"); else if (i === 1 && hasFiles) show("files"); else if (i === 2 && lastView) show(lastView);
}));

$("runsales").addEventListener("click", async () => {
  const p = picked();
  if (!p.files.length) return banner("Tick at least one file.");
  if (p.files.length > 1 && !p.combine) return banner("Sales analysis works on one table. Tick one file, or choose 'Combine the ticked files'.");
  const d = await post("/api/sales/select", p);
  if (d) renderMapping(d);
});

function table(headers, rows) {
  return `<div class="scroll"><table><tr>${headers.map(h => `<th>${esc(h)}</th>`).join("")}</tr>` +
    rows.map(r => `<tr>${r.map(v => `<td>${esc(v)}</td>`).join("")}</tr>`).join("") + "</table></div>";
}
const issuesHtml = list => list.length ? list.map(i => `<div class="issue"><strong>${esc(i.title)}</strong>: ${i.count} row${i.count === 1 ? "" : "s"} affected
  <div class="small">${esc(i.why)}</div><ul>${i.examples.map(x => `<li>${x.row === "column" ? "Column" : "Row " + x.row}: ${esc(x.value)}</li>`).join("")}</ul></div>`).join("")
  : '<div class="issue ok">No problems found in the checks we run.</div>';

const financeHtml = f => `<h4>${esc(f.title)}</h4><div class="card fin">${f.lines.map(l => `<div>${esc(l)}</div>`).join("")}</div>` +
  f.suggestions.map(s => `<div class="card">${esc(s)}</div>`).join("");

function reportHtml(r) {
  const o = r.overview;
  const cards = [["Rows", o.rows.toLocaleString()], ["Columns", o.columns], ["Numeric columns", o.numeric], ["Missing cells", o.missing_pct + "%"], ["Duplicate rows", o.duplicates]]
    .map(([k, v]) => `<div class="card"><div class="small">${k}</div><div class="big">${esc(v)}</div></div>`).join("");
  return `<h3>${esc(r.name)}</h3>${r.notes.map(n => `<p class="small">${esc(n)}</p>`).join("")}
    <div class="card summary"><strong>What this report tells you</strong>${r.summary.map(p => `<p>${esc(p)}</p>`).join("")}</div>
    <div class="cards">${cards}</div>
    <h4>Observations to investigate</h4>${r.suggestions.length ? r.suggestions.map(s => `<div class="card">${esc(s)}</div>`).join("") : '<p class="small">Nothing stood out in the checks we run.</p>'}
    ${r.finance ? financeHtml(r.finance) : ""}
    <h4>Data quality (original data)</h4>${issuesHtml(r.issues)}
    ${r.actions.length ? `<div class="card"><strong>Optional cleaning</strong> <span class="small">(changes this report only, never your file)</span>${r.actions.map(a =>
      `<label style="display:block"><input type="checkbox" value="${esc(a.id)}" ${a.applied ? "checked" : ""}> ${esc(a.label)} <span class="small">(${a.count})</span></label>`).join("")}
      <button class="apply" style="margin-top:8px">Re-run report with selected cleaning</button></div>` : ""}
    <h4>Charts</h4><div class="charts">${r.charts.map(c => c.kind === "line" ? line(c) : bars(c)).join("") || '<p class="small">No charts available for this data.</p>'}</div>
    <h4>Numeric summary</h4>${r.stats.rows.length ? table(r.stats.headers, r.stats.rows) : '<p class="small">No numeric columns found.</p>'}
    <h4>All columns</h4>${table(r.columns.headers, r.columns.rows)}`;
}

$("reports").addEventListener("click", async e => {
  if (!e.target.classList.contains("apply")) return;
  const box = e.target.closest(".rep"), r = reportsData[box.dataset.i];
  const actions = [...box.querySelectorAll(".card input:checked")].map(i => i.value);
  const d = await post("/api/report", {files: r.sources, combine: r.combined, actions});
  if (d) { reportsData[box.dataset.i] = d.reports[0]; box.innerHTML = reportHtml(d.reports[0]); }
});

// ---- Sales analysis: map columns ----
function renderMapping(d) {
  const fields = d.fields;
  $("fileinfo").textContent = `${d.name}: ${d.rows} rows, ${d.columns.length} columns. First rows:`;
  $("preview").innerHTML = "<tr>" + d.columns.map(c => `<th>${esc(c)}</th>`).join("") + "</tr>" +
    d.preview.map(r => "<tr>" + d.columns.map(c => `<td>${esc(r[c])}</td>`).join("") + "</tr>").join("");
  const opts = '<option value="">(not in my file)</option>' + d.columns.map(c => `<option>${esc(c)}</option>`).join("");
  $("mapform").innerHTML = fields.map(f => `<div><label for="m_${f.key}">${esc(f.label)}${f.required ? " *" : ""}
      <span class="small">${esc(f.hint)}</span></label><select id="m_${f.key}" data-key="${f.key}">${opts}</select></div>`).join("") +
    "<button>Check data quality</button>";
  show("mapping");
}

$("mapform").addEventListener("submit", async e => {
  e.preventDefault();
  const mapping = {};
  document.querySelectorAll("#mapform select").forEach(s => { if (s.value) mapping[s.dataset.key] = s.value; });
  const d = await post("/api/mapping", {mapping});
  if (d) { renderQuality(d); show("quality"); }
});

// ---- Step 2: data-quality report ----
function renderQuality(d) {
  $("issues").innerHTML = d.issues.length ? d.issues.map(i => `<div class="issue"><strong>${esc(i.title)}</strong>: ${i.count} row${i.count === 1 ? "" : "s"} affected
      <div class="small">${esc(i.why)}</div><ul>${i.examples.map(x => `<li>Row ${x.row}: ${esc(x.value)}</li>`).join("")}</ul></div>`).join("")
    : '<div class="issue ok">No problems found in the checks we run.</div>';
  $("actions").innerHTML = d.actions.length ? "<h3>Suggested cleaning actions (optional)</h3>" + d.actions.map(a =>
    `<label class="card" style="display:block"><input type="checkbox" value="${esc(a.id)}"> ${esc(a.label)} <span class="small">(${a.count} rows)</span></label>`).join("") : "";
}

$("go").addEventListener("click", async () => {
  const actions = [...document.querySelectorAll("#actions input:checked")].map(i => i.value);
  if (!await post("/api/clean", {actions})) return;
  const d = await post("/api/analysis");
  if (d) { renderAnalysis(d); show("analysis"); }
});

// ---- Step 3: analysis and charts ----
function renderAnalysis(d) {
  $("rowsinfo").textContent = `Analysing ${d.rows} of ${d.rows_total} rows.` + (d.rows < d.rows_total ? " (Rows were left out because of the cleaning actions you ticked.)" : "");
  $("metrics").innerHTML = d.metrics.map(m => `<div class="card"><div class="small">${esc(m.name)}</div>
    ${m.value == null ? `<div class="unavail">${esc(m.note)}</div>` : `<div class="big">${fmt(m.value)}${m.unit === "percent" ? "%" : ""}</div><div class="small">How: ${esc(m.formula)}</div>`}</div>`).join("");
  $("charts").innerHTML = d.charts.map(c => c.unavailable ? `<figure><figcaption>${esc(c.title)}</figcaption><div class="unavail">${esc(c.unavailable)}</div></figure>`
    : c.kind === "line" ? line(c) : bars(c)).join("");
  $("obs").innerHTML = d.observations.length ? d.observations.map(o => `<div class="card">${esc(o)}</div>`).join("")
    : '<p class="small">Observations need Product, Date and cost columns.</p>';
  $("examples").innerHTML = ["Which product had the highest sales?", "Which month had the highest profit?", "How much data is missing?", "Which region had the lowest sales?"]
    .map(q => `<button type="button" class="ghost">${esc(q)}</button>`).join("");
  $("answer").innerHTML = "";
  $("q").value = "";
}

const caption = c => `<figcaption>${esc(c.title)} <small>(${esc(c.unit)})</small></figcaption>`;

function bars(c) {
  const vals = c.series[0].values.map(v => v ?? 0), L = 150, W = 600, row = 26;
  const max = Math.max(...vals.map(Math.abs), 1);
  const body = c.labels.map((l, i) => {
    const w = Math.abs(vals[i]) / max * (W - L - 90), y = i * row + 4;
    return `<text x="${L - 6}" y="${y + 14}" text-anchor="end">${esc(l.slice(0, 22))}</text>
      <rect x="${L}" y="${y}" width="${w}" height="18" class="bar${vals[i] < 0 ? " neg" : ""}"/><text x="${L + w + 4}" y="${y + 14}">${fmt(vals[i])}</text>`;
  }).join("");
  return `<figure>${caption(c)}<svg viewBox="0 0 ${W} ${row * c.labels.length + 8}" role="img" aria-label="${esc(c.title)}">${body}</svg></figure>`;
}

function line(c) {
  const W = 600, H = 260, P = {l: 64, r: 12, t: 12, b: 36}, n = c.labels.length;
  const all = c.series.flatMap(s => s.values.filter(v => v != null));
  const lo = Math.min(0, ...all), hi = Math.max(1, ...all);
  const x = i => P.l + (n < 2 ? (W - P.l - P.r) / 2 : i * (W - P.l - P.r) / (n - 1));
  const y = v => P.t + (hi - v) * (H - P.t - P.b) / (hi - lo);
  let s = "";
  for (let k = 0; k <= 4; k++) {
    const v = lo + (hi - lo) * k / 4;
    s += `<line class="grid" x1="${P.l}" x2="${W - P.r}" y1="${y(v)}" y2="${y(v)}"/><text x="${P.l - 6}" y="${y(v) + 4}" text-anchor="end">${fmt(Math.round(v))}</text>`;
  }
  const step = Math.ceil(n / 6);
  c.labels.forEach((l, i) => { if (i % step === 0) s += `<text x="${x(i)}" y="${H - 14}" text-anchor="middle">${esc(l)}</text>`; });
  c.series.forEach((se, j) => {
    const pts = se.values.map((v, i) => v == null ? null : [x(i), y(v)]).filter(Boolean);
    s += `<polyline class="l${j}" points="${pts.map(p => p.join(",")).join(" ")}"/>` + pts.map(p => `<circle class="d${j}" cx="${p[0]}" cy="${p[1]}" r="3"/>`).join("");
  });
  const legend = c.series.map((se, j) => `<tspan class="d${j}" style="fill:${j ? "#0ea5c6" : "#5b3fd0"}">● ${esc(se.name)}</tspan>`).join("  ");
  return `<figure>${caption(c)}<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.title)}">${s}<text x="${P.l}" y="${H - 1}">${legend}</text></svg></figure>`;
}

// ---- Step 4: questions ----
async function ask(question) {
  const d = await post("/api/ask", {question});
  if (!d) return;
  $("answer").innerHTML = `<div class="card"><strong>${esc(d.answer)}</strong>` +
    (d.fields.length ? `<div class="small">Fields used: ${d.fields.map(esc).join(", ")}</div>` : "") +
    (d.calc ? `<div class="small">Calculation: ${esc(d.calc)}</div>` : "") + "</div>";
}
$("askform").addEventListener("submit", e => { e.preventDefault(); ask($("q").value); });
$("examples").addEventListener("click", e => {
  if (e.target.tagName === "BUTTON") { $("q").value = e.target.textContent; ask(e.target.textContent); }
});

// ---- Clear data ----
$("clear").addEventListener("click", async () => {
  if (!await post("/api/clear")) return;
  ["preview", "mapform", "issues", "actions", "metrics", "charts", "obs", "examples", "answer", "filelist", "reports"].forEach(id => $(id).innerHTML = "");
  $("file").value = ""; $("folder").value = "";
  banner("");
  hasFiles = false; lastView = null;
  show("welcome");
});

// ---- Install as an app (works in Chrome and Edge) and keep working offline ----
let installPrompt = null;
window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); installPrompt = e; $("install").hidden = false; });
$("install").addEventListener("click", async () => { if (installPrompt) { installPrompt.prompt(); installPrompt = null; $("install").hidden = true; } });
window.addEventListener("appinstalled", () => { $("install").hidden = true; });
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
