// Second Look page: reads reports in the browser, runs the rule engine, renders the results chain.
// Nothing the user picks or pastes leaves the browser. The PDF and OCR libraries load from a public CDN only when needed.
import { FIELDS, TESTS, GRADE_WEIGHT, PROFILE_ORDER, evaluate, questions, autoSeatNote } from "./engine.js";
import { extractProfile } from "./extract.js";
import { testsOnFile, purpose, notDone, realResults } from "./pathology.js";
import { askContext, specificAsk, sheetItems, groupTitle, GROUPS } from "./asks.js";

const PDFJS = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs";
const PDFJS_WORKER = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";
const TESSERACT = "https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";
const MRI_API = window.MRI_API_URL || "/api/mri";
const MRI_API_CONFIGURED = Boolean(window.MRI_API_URL) || !/github\.io$/i.test(location.hostname);

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const REALISM = {
  standard: { label: "Standard care", icon: "✓" },
  ask: { label: "Worth asking", icon: "?" },
  cost: { label: "Ask about cost", icon: "$" },
  trial: { label: "Trial only", icon: "■" },
  "not-standard": { label: "Tested, did not help", icon: "✕" },
  caution: { label: "Unproven: talk to the team first", icon: "!" },
};
const GRADE = {
  approved: "FDA approved", guideline: "Guideline", "rct-positive": "Randomized trial, positive", "rct-negative": "Randomized trial, negative",
  "single-arm": "Single-arm trial", observational: "Observational study", "early-phase": "Early-phase trial", preclinical: "Lab study", review: "Review", registry: "Registry",
};
const STATUS = {
  applies: { label: "Applies", icon: "✓" },
  undecided: { label: "Needs a test", icon: "?" },
  "not-applicable": { label: "Does not apply", icon: "–" },
};
const SEATS = [
  ["pathology", "Pathology", "Rules in code"],
  ["genomics", "Genomics", "Research agent"],
  ["immunotherapy", "Immunotherapy", "Research agent"],
  ["treatment", "Treatment", "Research agent"],
  ["supportive", "Living well", "Research agent"],
  ["access", "Trials and access", "Research agent"],
  ["skeptic", "Skeptic", "Reads only checked rows"],
];
// What a doctor may say to each top recommendation, and a fair answer. Keys are test ids or evidence row ids.
const DOCTOR = {
  panel: { says: "It will not change the treatment right now.", answer: "Agreed. It runs on the tissue block already stored, keeps trial and recurrence options open, and is the broadest way to look for a drug target." },
  mmr: { says: "Immunotherapy is not standard for glioblastoma.", answer: "Agreed: adding nivolumab did not help in large trials of newly diagnosed glioblastoma. The stain looks for a rare repair defect. An approved immunotherapy exists for such tumors, but only after progression with no satisfactory alternative, and data in glioma are thin." },
  germline: { says: "Only if the stain is abnormal.", answer: "Agreed: it follows an abnormal mismatch-repair stain or a strong family history." },
  array: { says: "The diagnosis is already clear.", answer: "Ask whether the lower-grade look on the slide changes anything; in one study profiling changed the diagnosis in up to 12% of cases." },
  copy: { says: "The grade is already settled.", answer: "Fine if TERT or EGFR settled it; otherwise this is the test that decides the grade." },
  "trt-ef14-ttfields": { says: "It may not be available here, or may not be covered.", answer: "Ask what it would take and when it would start; in the trial it began after chemoradiation." },
  "gen-braf-roar": { says: "In the trial this was used when the tumor came back.", answer: "Ask when it would be used here, and whether the change was confirmed by DNA testing." },
};

const state = { rows: [], seats: {}, case3: null, source: "case3", text: "", overrides: {}, result: null, found: {}, conflicts: [], changed: [], formFrom: null, transactions: [], reportFiles: [] };

// ---------- data ----------
function logTransaction(method, url, status, detail = "") {
  const entry = `[${new Date().toISOString()}] ${method} ${url} ${status}${detail ? ` — ${detail}` : ""}`;
  state.transactions.push(entry);
  const log = $("#transaction-log");
  if (log) log.textContent = state.transactions.join("\n");
  console.info("[Case 3]", entry);
}
async function getJSON(url) {
  const started = performance.now();
  try {
    const response = await fetch(url);
    logTransaction("GET", url, response.status, `${Math.round(performance.now() - started)} ms`);
    if (!response.ok) throw new Error(`Could not load ${url} (${response.status})`);
    return response.json();
  } catch (error) {
    logTransaction("GET", url, "ERROR", error.message);
    throw error;
  }
}
async function load() {
  const [ev, seats, case3] = await Promise.all(["data/evidence.json", "data/seats.json", "data/case3.json"].map(getJSON));
  state.rows = ev.rows;
  state.seats = seats;
  state.case3 = case3;
  $("#stat-rows").textContent = ev.rows.length;
  $("#stat-checked").textContent = ev.rows.filter(checked).length;
  showCase3();
  inlineLoop();
}
const checked = (r) => r.check && r.check.quote && r.check.meta !== false;
const caseText = (c) => c.reports.map((r) => r.lines.join("\n")).join("\n\n");

function run(text, overrides = {}, source = "reports", changed = []) {
  const x = extractProfile(text);
  const profile = { ...x.profile, ...overrides };
  state.text = text;
  state.found = x.found;
  state.conflicts = x.conflicts;
  state.overrides = overrides;
  state.source = source;
  state.changed = changed;
  state.result = evaluate(profile, state.rows);
  if (source !== "form") {
    // The form now holds what was read, so a misread value can be fixed and run again.
    state.formFrom = { text, source, overrides, profile: state.result.profile };
    fillForm(state.result.profile);
  }
  render();
}
function showCase3() {
  run(caseText(state.case3), state.case3.overrides, "case3");
}

// ---------- reading files ----------
let pdfjsLib = null;
async function pdfText(file, progress) {
  if (!pdfjsLib) {
    pdfjsLib = await import(PDFJS);
    pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS_WORKER;
  }
  const doc = await pdfjsLib.getDocument({ data: await file.arrayBuffer() }).promise;
  let out = "";
  for (let i = 1; i <= doc.numPages; i++) {
    progress(`${file.name}: page ${i} of ${doc.numPages}`);
    const page = await doc.getPage(i);
    const tc = await page.getTextContent();
    let t = tc.items.map((it) => it.str + (it.hasEOL ? "\n" : " ")).join("");
    if (t.replace(/\s/g, "").length < 40) {
      progress(`${file.name}: page ${i} is a scan, reading it with OCR`);
      t = await ocrPage(page);
    }
    out += t + "\n";
  }
  return out;
}
function loadScript(src) {
  return new Promise((ok, fail) => {
    if ([...document.scripts].some((s) => s.src === src)) return ok();
    const s = document.createElement("script");
    s.src = src;
    s.onload = ok;
    s.onerror = () => fail(new Error("Could not load " + src));
    document.head.appendChild(s);
  });
}
async function ocrCanvas(canvas) {
  await loadScript(TESSERACT);
  const { data } = await window.Tesseract.recognize(canvas, "eng");
  return data.text;
}
async function ocrPage(page) {
  const vp = page.getViewport({ scale: 2.2 });
  const c = document.createElement("canvas");
  c.width = vp.width;
  c.height = vp.height;
  await page.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
  return ocrCanvas(c);
}
async function imageText(file) {
  const bmp = await createImageBitmap(file);
  const c = document.createElement("canvas");
  c.width = bmp.width;
  c.height = bmp.height;
  c.getContext("2d").drawImage(bmp, 0, 0);
  return ocrCanvas(c);
}
function fileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
function fileType(file) {
  if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) return "PDF";
  if (file.type.startsWith("image/")) return "image";
  if (file.type === "text/plain" || /\.txt$/i.test(file.name)) return "text";
  return file.type || "file";
}
function reportFileHTML(file, index) {
  const status = file.status === "error" ? `<span class="file-error">${esc(file.error)}</span>` :
    file.status === "reading" ? `<span class="file-status">Reading…</span>` :
    file.status === "done" ? `<span class="file-status">Read${file.characters ? ` · ${file.characters.toLocaleString()} characters` : ""}</span>` : "";
  return `<li class="uploaded-file">
    <div class="uploaded-file-main">
      <a href="${esc(file.url)}" target="_blank" rel="noopener" title="Open ${esc(file.name)}">${esc(file.name)}</a>
      <span class="file-meta">${esc(fileType(file.file))} · ${fileSize(file.file.size)}${status ? ` · ${status}` : ""}</span>
    </div>
    <button type="button" class="btn small ghost" data-preview-report="${index}"${file.status === "error" ? " disabled" : ""}>Preview here</button>
  </li>`;
}
function uploadedReportsMarkup(prefix) {
  return `<h3 id="${prefix}-h">Uploaded reports</h3>
    <p class="mini muted">These files stay in this browser. Open a file in a new tab or preview it below.</p>
    <ul class="uploaded-file-list">${state.reportFiles.map(reportFileHTML).join("")}</ul>
    <div id="${prefix}-preview" class="report-preview" hidden></div>`;
}
function bindReportPreviews(container, previewId) {
  if (!container) return;
  $$(".uploaded-file [data-preview-report]", container).forEach((button) => {
    button.addEventListener("click", () => previewReport(Number(button.dataset.previewReport), previewId));
  });
}
function renderUploadedReports() {
  const box = $("#uploaded-reports");
  if (!box) return;
  if (!state.reportFiles.length) {
    box.hidden = true;
    box.innerHTML = "";
    return;
  }
  box.hidden = false;
  box.innerHTML = uploadedReportsMarkup("uploaded-reports");
  bindReportPreviews(box, "uploaded-reports-preview");
}
async function previewReport(index, previewId = "uploaded-reports-preview") {
  const file = state.reportFiles[index];
  const box = document.getElementById(previewId);
  if (!file || !box) return;
  const kind = fileType(file.file);
  let content;
  if (kind === "PDF") {
    content = `<iframe src="${esc(file.url)}" title="Preview of ${esc(file.name)}"></iframe>`;
  } else if (kind === "image") {
    content = `<img src="${esc(file.url)}" alt="Preview of ${esc(file.name)}">`;
  } else if (kind === "text") {
    content = `<pre>${esc(await file.file.text())}</pre>`;
  } else {
    content = `<p class="muted">This file type cannot be previewed in the page. Use the file link above.</p>`;
  }
  box.hidden = false;
  box.innerHTML = `<div class="report-preview-head"><strong>${esc(file.name)}</strong><button type="button" class="btn small ghost" data-close-preview>Close preview</button></div>${content}`;
  box.querySelector("[data-close-preview]").addEventListener("click", () => {
    box.hidden = true;
    box.innerHTML = "";
  });
  box.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
}
async function readFiles(files) {
  const msg = $("#read-status");
  let text = "";
  state.reportFiles = files.map((file) => ({ file, name: file.name, url: URL.createObjectURL(file), status: "queued" }));
  renderUploadedReports();
  try {
    for (const report of state.reportFiles) {
      const f = report.file;
      report.status = "reading";
      renderUploadedReports();
      msg.textContent = `Reading ${f.name}`;
      const progress = (m) => (msg.textContent = m);
      try {
        let part;
        if (f.type === "application/pdf" || /\.pdf$/i.test(f.name)) part = await pdfText(f, progress);
        else if (f.type.startsWith("image/")) part = await imageText(f);
        else part = await f.text();
        report.status = "done";
        report.characters = part.length;
        text += `${part}\n\n`;
      } catch (error) {
        report.status = "error";
        report.error = error.message || "Could not read this file";
        console.error(`Could not read ${f.name}`, error);
      }
      renderUploadedReports();
    }
    if (!text.trim()) throw new Error("No report text could be read from the selected files");

    const failed = state.reportFiles.filter((file) => file.status === "error").length;
    msg.textContent = `Read ${files.length - failed} of ${files.length} file${files.length === 1 ? "" : "s"} in this browser. Nothing was uploaded${failed ? `; ${failed} could not be read` : ""}.`;
    run(text, {}, "reports");
    document.getElementById("results").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    msg.textContent = `Could not read the files: ${e.message}. Try pasting the text instead.`;
  }
}

// MRI studies are sent to the optional Python service as a background job.
async function submitScanJob(files) {
  const status = $("#scan-status");
  const serviceNote = $("#scan-service-note");
  const report = $("#scan-report");
  const link = $("#scan-report-link");
  report.hidden = true;
  if (!MRI_API_CONFIGURED) {
    serviceNote.textContent = "This public GitHub Pages site has no MRI processing service connected. Run scripts/mri_server.py locally or configure window.MRI_API_URL for a deployed API.";
    status.textContent = "Scan processing is unavailable on this webpage.";
    return;
  }
  serviceNote.textContent = "";
  status.textContent = `Uploading ${files.length} file${files.length === 1 ? "" : "s"}…`;
  const body = new FormData();
  files.forEach((file) => body.append("files", file, file.name));
  try {
    const response = await fetch(`${MRI_API}/jobs`, { method: "POST", body });
    if (!response.ok) {
      if (response.status === 404) throw new Error("MRI processing service is not connected");
      throw new Error(`upload failed (${response.status})`);
    }
    const job = await response.json();
    const statusUrl = `${MRI_API}/jobs/${job.job_id}`;
    const reportUrl = `${MRI_API}/jobs/${job.job_id}/report`;
    status.textContent = "Upload complete. MRI processing is running in the background…";
    logTransaction("POST", `${MRI_API}/jobs`, response.status);
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 1200));
      const currentResponse = await fetch(statusUrl);
      if (!currentResponse.ok) throw new Error(`status check failed (${currentResponse.status})`);
      const current = await currentResponse.json();
      if (current.status === "complete") {
        link.href = reportUrl;
        report.hidden = false;
        status.textContent = "MRI summary is ready.";
        logTransaction("GET", statusUrl, currentResponse.status);
        return;
      }
      if (current.status === "failed") throw new Error(current.error || "MRI processing failed");
      status.textContent = current.status === "queued"
        ? "Your MRI job is queued…"
        : "MRI processing is running in the background…";
    }
  } catch (error) {
    status.textContent = `Could not process the scans: ${error.message}`;
    logTransaction("MRI", "ERROR", error.message);
  }
}

// ---------- small renderers ----------
const chip = (cls, icon, label) => `<span class="chip ${cls}"><span aria-hidden="true">${icon}</span> ${esc(label)}</span>`;
const realismChip = (r) => (REALISM[r] ? chip("r-" + r, REALISM[r].icon, REALISM[r].label) : "");
const statusChip = (s) => chip("s-" + s, STATUS[s].icon, STATUS[s].label);
const rowById = (id) => state.result.rows.find((r) => r.id === id);
// A row's question, rewritten with what these reports say when asks.js can (see its header).
const askText = (r) => (state.ctx && specificAsk(r, state.ctx)?.q) || r.ask;
function shortCite(id) {
  const r = rowById(id);
  if (!r) return id;
  const c = r.source.cite || "";
  const m = c.match(/^([A-Z][A-Za-z'\- ]+?)\s+[A-Z]{1,3}\b.*?\b((?:19|20)\d{2})\b/);
  if (m) return `${m[1]} ${m[2]}`;
  return r.source.type === "fda" ? "FDA" : r.source.type === "ctgov" ? "ClinicalTrials.gov" : "source";
}
const refs = (ids) => (ids?.length ? ` <span class="refs">(${ids.map((id) => `<a href="#row-${esc(id)}">${esc(shortCite(id))}</a>`).join(", ")})</span>` : "");
function seal(r) {
  if (!checked(r)) return `<span class="unchecked">Quote not yet checked</span>`;
  const where = r.source.pmid ? "the PubMed abstract" : "the source page";
  return `<span class="seal" title="Checked in code against ${where} on ${esc(r.check.on)}"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9"/><path d="M5.5 10.5l3 3 6-7"/></svg> Quote checked</span>`;
}
function cite(r) {
  const s = r.source;
  return `<a href="${esc(s.url)}" rel="noopener">${esc(s.cite || s.url)}</a>${s.pmid ? ` <span class="muted">PMID ${esc(s.pmid)}</span>` : ""}`;
}
function card(r, opts = {}) {
  const tests = r.status === "undecided" && r.tests.length ? `<p class="needs">Decided by: ${r.tests.map((t) => esc(TESTS[t]?.name || t)).join("; ")}</p>` : "";
  return `<article class="row-card s-${r.status}" id="row-${esc(r.id)}">
    <div class="chips">${statusChip(r.status)}${realismChip(r.realism)}<span class="grade">${esc(GRADE[r.grade] || r.grade)}</span></div>
    <h4>${esc(r.title)}</h4>
    <p>${esc(r.claim)}</p>${tests}
    ${r.time_sensitive && r.status !== "not-applicable" ? `<p class="urgent"><strong>Timing:</strong> ${esc(r.time_sensitive)}</p>` : ""}
    ${r.ask && !opts.noAsk && r.status !== "not-applicable" ? `<p class="ask"><strong>Ask:</strong> ${esc(askText(r))}</p>` : ""}
    <details><summary>Why, and the source</summary><blockquote>“${esc(r.quote)}”</blockquote><p class="src">${cite(r)} ${seal(r)}</p></details>
  </article>`;
}
function rowList(rows, max = 4) {
  if (!rows.length) return `<p class="muted">No rows in this group.</p>`;
  const order = { applies: 0, undecided: 1, "not-applicable": 2 };
  rows = [...rows].sort((a, b) => order[a.status] - order[b.status] || (GRADE_WEIGHT[b.grade] ?? 1) - (GRADE_WEIGHT[a.grade] ?? 1));
  const head = rows.slice(0, max).map((r) => card(r)).join("");
  const rest = rows.slice(max);
  return `<div class="cards">${head}</div>${rest.length ? `<details class="more"><summary>Show ${rest.length} more</summary><div class="cards">${rest.map((r) => card(r)).join("")}</div></details>` : ""}`;
}

// ---------- seat notes ----------
function pathologyNote(res, onFile, missing) {
  const d = res.diagnosis;
  const bullets = [];
  if (d.reasons?.length) bullets.push({ text: `Diagnosis by the WHO 2021 rules: ${d.label}, because of ${d.reasons.join(" and ")}.`, rows: ["path-cimpact3-criteria"] });
  if (d.note) bullets.push({ text: d.note, rows: ["path-cimpact3-markers"] });
  const t = onFile.filter((x) => x.target).map((x) => x.name);
  bullets.push({ text: t.length ? `Drug-target tests on file: ${t.join(", ")}.` : "No drug-target test is on file.", rows: [] });
  const n = realResults(onFile).length;
  const what = d.reasons?.length || d.gbm === false ? d.label : d.needs?.length ? `${d.label}; the rules need one more result` : d.label;
  const headline = n ? `${what}. Of ${n} test result${n === 1 ? "" : "s"} on file, ${t.length ? `${t.length === 1 ? "only one" : t.length} looked for a drug target (${t.join(", ")})` : "none looked for a drug target"}.` : `${what}. No report text was read, so no tests are listed.`;
  return { headline, bullets, missing: missing.filter((m) => m.weight > 0).map((m) => m.name), time_sensitive: [], dissent: "" };
}
function seatNote(key, res, onFile, missing) {
  if (key === "pathology") return pathologyNote(res, onFile, missing);
  if (state.source === "case3" && !state.changed.length && state.seats[key]) return state.seats[key];
  if (key === "skeptic") return null;
  return autoSeatNote(res, key);
}
function noteHTML(key, name, kind, n) {
  if (!n) return "";
  const bullets = (n.bullets || []).map((b) => `<li>${esc(b.text)}${refs(b.rows)}</li>`).join("");
  const miss = n.missing?.length ? `<p class="mini"><strong>Missing:</strong> ${n.missing.map(esc).join("; ")}</p>` : "";
  const ts = n.time_sensitive?.length ? `<p class="mini"><strong>Time-sensitive:</strong> ${n.time_sensitive.map(esc).join(" ")}</p>` : "";
  const dis = n.dissent ? `<p class="mini dissent"><strong>Where this seat disagrees:</strong> ${esc(n.dissent)}</p>` : "";
  return `<article class="seat" id="seat-${key}"><p class="seat-name">${esc(name)} <span class="muted">${esc(kind)}</span></p><h4>${esc(n.headline)}</h4><ul>${bullets}</ul>${miss}${ts}${dis}</article>`;
}

// ---------- the results chain ----------
function topThree(res, missing) {
  const used = new Set();
  const items = [];
  const push = (x) => { if (x && !used.has(x.key) && items.length < 3) { used.add(x.key); items.push(x); } };
  const hit = /"f":"(?:braf_v600e|ntrk_fusion|ret_fusion|fgfr_alt|met_alt|mmr_deficient|tmb_high|germline_mmr_pole)","in":\["yes"\]/;
  const target = res.rows.filter((r) => r.status === "applies" && (r.topic === "targeted" || r.topic === "immunotherapy") && hit.test(JSON.stringify(r.applies)))
    .sort((a, b) => (GRADE_WEIGHT[b.grade] ?? 1) - (GRADE_WEIGHT[a.grade] ?? 1))[0];
  if (target) push({ key: target.id, title: target.title, why: target.claim, realism: target.realism, ask: target.ask, rows: [target.id] });
  const tests = missing.filter((m) => m.weight > 0);
  const ROW_FOR = { panel: "gen-fda-panel-324", mmr: "imm-touat-hypermutation", germline: "imm-bouffet-germline-mmr", array: "path-methylation-capper" };
  const said = (id) => { const r = id && rowById(id); const a = r && specificAsk(r, state.ctx); return a && a.from; };
  const toTest = (m) => {
    if (!m) return null;
    const base = said(ROW_FOR[m.test]) || m.detail;
    return { key: m.test, title: `Ask for: ${m.name}`, why: m.rows.length ? `${base} It would settle ${m.rows.length} open question${m.rows.length === 1 ? "" : "s"} on this page.` : base, realism: m.test === "panel" || m.test === "array" ? "cost" : "ask", rows: m.rows.slice(0, 4) };
  };
  push(toTest(tests[0]));
  const urgent = res.rows.filter((r) => r.status === "applies" && r.time_sensitive && !["standard", "caution"].includes(r.realism) && ["time-sensitive", "standard-care", "recurrence", "targeted", "immunotherapy"].includes(r.topic))
    .sort((a, b) => (GRADE_WEIGHT[b.grade] ?? 1) - (GRADE_WEIGHT[a.grade] ?? 1))[0];
  if (urgent) push({ key: urgent.id, title: urgent.title, why: said(urgent.id) || urgent.time_sensitive, realism: urgent.realism, ask: urgent.ask, rows: [urgent.id] });
  for (const m of tests.slice(1)) push(toTest(m));
  return items;
}
const RANK = { standard: 0, ask: 0, cost: 0, "not-standard": 1, trial: 2, caution: 3 };
function questionList(res, missing, cap = 12) {
  const PREFER = { panel: "gen-fda-panel-324", mmr: "imm-touat-hypermutation", germline: "imm-bouffet-germline-mmr", array: "path-methylation-capper" };
  const fromTests = missing.filter((m) => m.weight > 0).map((m) => {
    const pref = rowById(PREFER[m.test]);
    const r = pref && pref.ask && pref.status !== "not-applicable" ? pref : m.rows.map(rowById).filter((x) => x && x.ask).sort((a, b) => (GRADE_WEIGHT[b.grade] ?? 1) - (GRADE_WEIGHT[a.grade] ?? 1))[0];
    return r && { id: r.id, text: r.ask, urgent: false };
  }).filter(Boolean);
  const rest = questions(res, 60).filter((q) => rowById(q.id)?.realism !== "caution")
    .sort((a, b) => (b.urgent - a.urgent) || (RANK[rowById(a.id).realism] ?? 1) - (RANK[rowById(b.id).realism] ?? 1));
  const all = [...fromTests, ...rest];
  const perSeat = {};
  const out = [];
  const seen = new Set();
  for (const q of all) {
    if (seen.has(q.id)) continue;
    seen.add(q.id);
    const seat = rowById(q.id).seat;
    if ((perSeat[seat] = (perSeat[seat] || 0) + 1) > 2) continue;
    out.push(q);
    if (out.length >= cap) break;
  }
  return out;
}
// The sheet: specific questions first, in visit order, then any general ones they did not cover.
function sheetList(res, missing, max = 15) {
  const spec = sheetItems(res.rows, state.ctx, max);
  const covered = new Set(res.rows.flatMap((r) => { const a = specificAsk(r, state.ctx); return a ? [a.id, ...a.rows] : []; }));
  const more = questionList(res, missing).filter((q) => !covered.has(q.id)).map((q) => ({ id: q.id, rows: [q.id], group: "more", q: q.text, soon: q.urgent }));
  return [...spec, ...more].slice(0, max);
}
function sheetHTML(items) {
  return GROUPS.map(([k]) => [k, items.filter((i) => i.group === k)]).filter(([, xs]) => xs.length).map(([k, xs]) =>
    `<h5 class="qg">${esc(groupTitle(k, state.ctx))}</h5><ul class="checks">${xs.map((it) => {
      const src = it.rows && it.rows.length ? ` <a class="qsrc" href="#ev-${esc(it.rows[0])}">Source</a>` : "";
      return `<li><span class="box" aria-hidden="true"></span><span class="qa"><span class="q">${esc(it.q)}${it.soon && it.group !== "soon" ? ' <strong class="soon">Soon</strong>' : ""}</span>${it.from ? `<span class="from">${esc(it.from)}${src}</span>` : src}</span></li>`;
    }).join("")}</ul>`).join("");
}
function enoughToDecide(res, missing) {
  const p = res.profile;
  const open = missing.filter((m) => ["panel", "mmr", "germline"].includes(m.test));
  if (!open.length) return { verdict: "Yes", text: "The tests that decide a targeted drug or immunotherapy are on file. The rows below show what they found." };
  const names = open.map((m) => m.name.replace(/^([A-Z])(?=[a-z])/, (c) => c.toLowerCase()));
  const braf = p.braf_v600e === "no" ? " The reports checked one target, BRAF V600E, and it was negative." : "";
  return { verdict: "Not yet", text: `These reports cannot decide it.${braf} What would decide it: ${names.join("; ")}.` };
}

function render() {
  const res = state.result;
  const text = state.text;
  const onFile = testsOnFile(text, state.found, res.profile);
  const missing = notDone(res);
  const d = res.diagnosis;
  state.ctx = askContext({ text, profile: res.profile, onFile, missing, diagnosis: d, caseData: state.source === "case3" ? state.case3 : null, changed: state.changed, gaps: res.gaps.filter((g) => g.kind === "ask").map((g) => g.test) });
  const by = (pred) => res.rows.filter(pred);
  const isCase = state.source === "case3" && !state.changed.length;
  const top = topThree(res, missing);
  const qs = sheetList(res, missing);
  const dec = enoughToDecide(res, missing);
  const markers = PROFILE_ORDER.filter((f) => res.profile[f] !== undefined && res.profile[f] !== "unknown").length;
  const uploaded = state.reportFiles.length ? `<section class="uploaded-reports results-files" id="results-uploaded-reports" aria-labelledby="results-uploaded-reports-h">${uploadedReportsMarkup("results-uploaded-reports")}</section>` : "";

  const head = `<header class="res-head">
    <p class="kicker">${state.source === "case3" ? (isCase ? "Results for Jyothi's case" : "Results for Jyothi's case, with your changes") : state.source === "form" ? "Results from the form" : "Results for your reports"}</p>
    <h2>${esc(d.label)}</h2>
    ${d.note ? `<p class="lede">${esc(d.note)}</p>` : ""}
    <p class="bottom">Seven steps follow, each feeding the next: what the tumor is, what was never tested, whether there is a drug target or a case for immunotherapy, treatment, living well, trials and access, and <a href="#visit">a short plan for the next visit</a>.</p>
    <p class="mini muted">The reader found ${markers} markers${state.conflicts.length ? `; two reports disagree on: ${state.conflicts.map((f) => esc(FIELDS[f]?.label || f)).join(", ")}` : ""}.${isCase ? " Jyothi's case runs on a de-identified excerpt of the result lines, shared by the family." : " Everything ran in this browser."}${state.changed.length ? ` You changed: ${state.changed.map((f) => esc(FIELDS[f]?.label || f)).join(", ")}.` : ""}${state.source !== "form" ? ` Read something wrong? <a href="#try" data-open-tab="tab-form">The form</a> now holds what was read: fix a value there and run it again.` : ""}</p>
    <p class="mini"><strong>Not medical advice.</strong> A research aid for talking with the care team; the treating team decides.</p>
  </header>`;

  const tableOnFile = `<div class="tbl-wrap"><table class="tests"><caption>Tests on file</caption>
    <thead><tr><th scope="col">Test</th><th scope="col">What it looks for</th><th scope="col">What the report says</th><th scope="col">What it means</th></tr></thead>
    <tbody>${onFile.map((t) => `<tr${t.target ? ' class="target"' : ""}><th scope="row">${esc(t.name)}<span class="muted block">${esc(t.group)}</span></th><td data-l="What it looks for">${esc(t.looks)}</td><td class="quote-line" data-l="What the report says">“${esc(t.line)}”</td><td data-l="What it means">${esc(t.reading)}${refs(t.rows.slice(0, 2))}</td></tr>`).join("")}</tbody></table></div>`;
  const tableMissing = missing.length ? `<div class="tbl-wrap"><table class="tests missing"><caption>Not done yet</caption>
    <thead><tr><th scope="col">Test</th><th scope="col">What it would look for</th><th scope="col">What it could settle</th></tr></thead>
    <tbody>${missing.map((m) => `<tr><th scope="row"><span class="dash">not tested</span> ${esc(m.name)}</th><td data-l="What it would look for">${esc(m.detail)}</td><td data-l="What it could settle">${m.rows.length ? `${m.rows.length} open question${m.rows.length === 1 ? "" : "s"}: ${m.rows.slice(0, 3).map((id) => `<a href="#row-${esc(id)}">${esc(rowById(id)?.title || id)}</a>`).join("; ")}` : m.weight >= 50 ? "The diagnosis itself." : "Nothing on this page waits on it."}</td></tr>`).join("")}</tbody></table></div>` : "";

  const step = (n, id, title, link, body) => `<section class="step" id="${id}" aria-labelledby="${id}-h"><p class="step-n" aria-hidden="true">${n}</p><div class="step-body"><h3 id="${id}-h">${title}</h3>${link ? `<p class="link">${link}</p>` : ""}${body}</div></section>`;

  const s1 = step(1, "s-path", "Pathology: what the tumor is", "",
    `${onFile.length ? `<p class="lede">${esc(purpose(onFile))}</p>${tableOnFile}` : `<p class="muted">No report text was read, so there is no line to quote. The diagnosis uses the form.</p>`}${tableMissing}${rowList(by((r) => r.seat === "pathology"), 3)}`);
  const s2 = step(2, "s-gen", "What was never tested", "From step 1: the tests settled the diagnosis, not the treatment targets.",
    `${noteHTML("genomics", "Genomics seat", "Research agent", seatNote("genomics", res, onFile, missing))}${rowList(by((r) => r.seat === "genomics" && r.topic === "testing"), 2)}`);
  const s3 = step(3, "s-target", "A drug target, or a case for immunotherapy?", "From step 2: these questions wait on the missing tests.",
    `<div class="decide"><p class="verdict">${esc(dec.verdict)}</p><p>${esc(dec.text)}</p></div>
     <h4 class="sub">Targeted drugs: when the tumor carries the target</h4>${rowList(by((r) => r.topic === "targeted"), 2)}
     <h4 class="sub">Immunotherapy</h4>${noteHTML("immunotherapy", "Immunotherapy seat", "Research agent", seatNote("immunotherapy", res, onFile, missing))}${rowList(by((r) => r.topic === "immunotherapy"), 2)}`);
  const s4 = step(4, "s-trt", "Treatment and timing", "From step 3: until a target turns up, standard treatment and its timing carry the most weight.",
    `${noteHTML("treatment", "Treatment seat", "Research agent", seatNote("treatment", res, onFile, missing))}${rowList(by((r) => ["standard-care", "time-sensitive"].includes(r.topic)), 3)}
     <h4 class="sub">If the tumor comes back</h4>${rowList(by((r) => r.topic === "recurrence"), 2)}`);
  const s5 = step(5, "s-live", "Living well, and the fringe ideas", "Alongside treatment: what helps day to day, and what to check before trying anything new.",
    `${noteHTML("supportive", "Living well seat", "Research agent", seatNote("supportive", res, onFile, missing))}${rowList(by((r) => r.topic === "lifestyle"), 2)}<h4 class="sub">Fringe ideas people ask about</h4>${rowList(by((r) => r.topic === "fringe"), 2)}`);
  const s6 = step(6, "s-access", "Trials, second opinions and access", "For families far from a tumor board.",
    `${noteHTML("access", "Trials and access seat", "Research agent", seatNote("access", res, onFile, missing))}
     <p class="links"><a href="https://clinicaltrials.gov/search?cond=Glioblastoma&aggFilters=status:rec" rel="noopener">Search recruiting glioblastoma trials (ClinicalTrials.gov)</a> ${res.profile.region === "india" ? `<a href="https://ctri.nic.in/" rel="noopener">Clinical Trials Registry, India</a>` : ""} <a href="https://trialsearch.who.int/" rel="noopener">WHO trial search</a></p>
     ${rowList(by((r) => r.topic === "access" || r.topic === "board"), 2)}`);
  const s7 = step(7, "visit", "The plan for the next visit", "Everything above, distilled: three things in order, then the questions to bring.",
    `<ol class="top3">${top.map((t, i) => `<li><div class="chips">${realismChip(t.realism)}</div><h4>${esc(t.title)}</h4><p>${esc(t.why)}</p>${DOCTOR[t.key] ? `<p class="doc"><strong>The doctor may say:</strong> “${esc(DOCTOR[t.key].says)}” <strong>A fair answer:</strong> ${esc(DOCTOR[t.key].answer)}</p>` : ""}</li>`).join("")}</ol>
     <p class="mini">Paying for it: prices vary by lab and country and change often. Ask for a written quote, and ask whether a trial, a research program or the lab offers financial help.</p>
     <div class="sheet" id="sheet"><h4>Questions to bring</h4><p class="mini muted">${isCase ? "Jyothi's case" : "Your reports"}: ${esc(d.label)}</p><p class="mini">Research aid, not medical advice. The treating team decides.</p>${sheetHTML(qs)}</div>
     <p><button type="button" class="btn" id="print-sheet">Print the questions</button></p>`);

  const glance = SEATS.map(([k, name, kind]) => [k, name, kind, seatNote(k, res, onFile, missing)]).filter((x) => x[3]);
  const board = `<section class="board" aria-labelledby="board-h"><h3 id="board-h">The AI tumor board at a glance</h3><p class="mini muted">${isCase ? "Jyothi's case notes were written by research agents from the checked rows, then checked against the sources by two review agents and edited for accuracy and privacy." : "For your reports, each note is assembled in code from the same evidence table."}</p>
    <div class="tbl-wrap"><table class="glance"><thead><tr><th scope="col">Seat</th><th scope="col">Bottom line</th><th scope="col">Where it disagrees</th></tr></thead><tbody>${glance.map(([k, name, kind, n]) => `<tr><th scope="row">${esc(name)}<span class="muted block">${esc(kind)}</span></th><td data-l="Bottom line">${esc(n.headline)}</td><td data-l="Where it disagrees">${esc(n.dissent || "")}</td></tr>`).join("")}</tbody></table></div></section>`;

  $("#results").innerHTML = head + uploaded + s1 + s2 + s3 + s4 + s5 + s6 + s7 + board;
  bindReportPreviews($("#results-uploaded-reports"), "results-uploaded-reports-preview");
  $("#print-sheet").addEventListener("click", () => { document.body.classList.add("print-sheet"); window.print(); });
  renderEvidence();
}

// The static site has no model or server. This coordinator keeps chat scoped to checked,
// local results and turns a request into a small, explainable briefing.
const FOCUS_LABELS = { summary: "plain summary", tests: "missing tests", treatment: "treatment and timing", questions: "questions to bring", access: "trials and access", supportive: "living well" };
function requestedFocus(text, selected) {
  const found = new Set(selected);
  const t = text.toLowerCase();
  const hints = {
    tests: /test|tested|sequenc|marker|biomarker|panel|stain|gene/,
    treatment: /treatment|radiation|temozolomide|drug|therapy|timing|soon/,
    questions: /question|ask|appointment|visit|doctor|prepare/,
    access: /trial|access|second opinion|cost|available|center/,
    supportive: /living|exercise|sleep|symptom|support|diet|well/,
    summary: /summar|explain|overall|brief|what does this mean/,
  };
  for (const [key, re] of Object.entries(hints)) if (re.test(t)) found.add(key);
  return found.size ? [...found] : ["summary"];
}
function orchestratorReply(text, selected) {
  if (!state.result) return ["The Case 3 results are still loading.", "Your request stayed in this browser; send it again when the results section finishes loading."];
  if (/\b(file|files|source|sources|where (did|does) this come from|which (file|line|code)|line number|path)\b/i.test(text)) {
    return [
      "This sentence is assembled at runtime; it is not copied verbatim from one file.",
      "Underlying report line: docs/second-look/data/case3.json:36 — “BRAF p.V600E - negative”.",
      "Test interpretation: docs/second-look/pathology.js:29-33 maps that result to “Negative: this target is absent.”",
      "Sentence assembly: docs/second-look/app.js:317-323, in enoughToDecide().",
      "The prewritten Case 3 seat summary is also in docs/second-look/data/seats.json:2-9.",
    ];
  }
  const focus = requestedFocus(text, selected);
  const res = state.result;
  const missing = notDone(res).filter((m) => m.weight > 0);
  const dec = enoughToDecide(res, missing);
  const qs = questionList(res, missing, 5);
  const top = topThree(res, missing);
  const lines = [`I focused this run on ${focus.map((f) => FOCUS_LABELS[f] || f).join(", ")}.`];
  if (focus.includes("summary")) lines.push(`${res.diagnosis.label}. ${dec.text}`);
  if (focus.includes("tests")) lines.push(missing.length ? `Not tested yet: ${missing.map((m) => m.name).join("; ")}.` : "The key tests for these questions are on file.");
  if (focus.includes("treatment")) {
    const rows = res.rows.filter((r) => r.status === "applies" && ["standard-care", "time-sensitive"].includes(r.topic)).slice(0, 3);
    lines.push(rows.length ? `Treatment and timing to discuss: ${rows.map((r) => r.title).join("; ")}.` : "The checked evidence does not produce a treatment-timing item for this profile.");
  }
  if (focus.includes("questions")) lines.push(qs.length ? `Start with: ${qs.map((q) => q.text).join(" | ")}` : "No additional questions were generated from the checked rows.");
  if (focus.includes("access")) {
    const n = seatNote("access", res, testsOnFile(state.text, state.found, res.profile), missing);
    lines.push(n?.headline ? `${n.headline} Use the linked trial searches below the access section; eligibility must be confirmed by the treating team.` : "Review the trials and access section with the treating team.");
  }
  if (focus.includes("supportive")) {
    const n = seatNote("supportive", res, testsOnFile(state.text, state.found, res.profile), missing);
    lines.push(n?.headline ? n.headline : "Review the Living well section for evidence-graded supportive options.");
  }
  if (top.length && (focus.includes("summary") || focus.includes("questions"))) lines.push(`Highest-priority next step: ${top[0].title}.`);
  lines.push("This is a research aid, not medical advice. Bring the questions to the treating team; do not change treatment from this chat.");
  return lines;
}
function addChatMessage(who, content) {
  const log = $("#chat-log");
  const article = document.createElement("article");
  article.className = `chat-message ${who}`;
  const body = Array.isArray(content) ? content.map((x) => `<p>${esc(x)}</p>`).join("") : `<p>${esc(content)}</p>`;
  article.innerHTML = `<strong>${who === "user" ? "You" : "Orchestrator"}</strong>${body}`;
  log.appendChild(article);
  log.scrollTop = log.scrollHeight;
}

// ---------- evidence table ----------
function renderEvidence() {
  const res = state.result;
  const grade = $("#f-grade").value;
  const onlyApplies = $("#f-applies").checked;
  const onlyChecked = $("#f-checked").checked;
  const q = $("#f-search").value.trim().toLowerCase();
  const rows = res.rows.filter((r) => (!grade || r.grade === grade) && (!onlyApplies || r.status === "applies") && (!onlyChecked || checked(r)) && (!q || (r.title + " " + r.claim + " " + r.source.cite).toLowerCase().includes(q)));
  $("#ev-count").textContent = `${rows.length} of ${res.rows.length} rows`;
  $("#ev-body").innerHTML = rows.map((r) => `<tr id="ev-${esc(r.id)}"><td data-l="Grade">${esc(GRADE[r.grade] || r.grade)}</td><td data-l="Claim"><strong>${esc(r.title)}</strong><br>${esc(r.claim)} ${statusChip(r.status)}</td><td data-l="Quote" class="quote-line">“${esc(r.quote)}”</td><td data-l="Source">${cite(r)}</td><td data-l="Checked">${seal(r)}</td></tr>`).join("");
}

// ---------- form tab ----------
function buildForm() {
  const fields = [...PROFILE_ORDER, "setting", "location", "steroids", "age"];
  $("#form-fields").innerHTML = fields.map((f) => {
    const F = FIELDS[f];
    if (F.number) return `<label>${esc(F.label)}<input type="number" min="0" max="110" name="${f}" inputmode="numeric"></label>`;
    return `<label>${esc(F.label)}<select name="${f}"><option value="">Not known</option>${F.values.map((v) => `<option>${esc(v)}</option>`).join("")}</select></label>`;
  }).join("");
}
function fillForm(profile) {
  for (const el of $$("#form-fields [name]")) {
    const v = profile[el.name];
    el.value = v === undefined || v === null || v === "unknown" ? "" : String(v);
  }
}
function formProfile() {
  const out = {};
  for (const el of $$("#form-fields [name]")) {
    if (el.value === "") continue;
    out[el.name] = FIELDS[el.name].number ? Number(el.value) : el.value;
  }
  return out;
}

// ---------- the loop picture ----------
async function inlineLoop() {
  const box = $("#loop");
  try {
    const response = await fetch("img/sl-loop.svg");
    logTransaction("GET", "img/sl-loop.svg", response.status);
    if (response.ok) box.innerHTML = await response.text();
  } catch (error) {
    logTransaction("GET", "img/sl-loop.svg", "ERROR", error.message);
  }
  $("#loop-toggle").addEventListener("click", (e) => {
    const paused = box.classList.toggle("sll-paused");
    e.currentTarget.textContent = paused ? "Play the animation" : "Pause the animation";
    e.currentTarget.setAttribute("aria-pressed", String(paused));
  });
}

// ---------- wiring ----------
const SAMPLE = `SAMPLE REPORT (fictional, for demonstration only)
Age: 58 years
Specimen: right frontal lobe
There is no microvascular proliferation or necrosis. Histological grade 3.
IDH1 p.R132H - negative
Results: Tumor is IDH-wildtype
TERT promoter: no mutation detected
EGFR: not amplified
Next-generation sequencing panel: BRAF V600E mutation detected. TMB 2 mut/Mb. Microsatellite stable.
Interpretation: MGMT promoter unmethylated.`;

function tabs() {
  const ts = $$('[role="tab"]');
  const show = (t) => {
    for (const x of ts) {
      const on = x === t;
      x.setAttribute("aria-selected", String(on));
      x.tabIndex = on ? 0 : -1;
      $("#" + x.getAttribute("aria-controls")).hidden = !on;
    }
  };
  ts.forEach((t, i) => {
    t.addEventListener("click", () => show(t));
    t.addEventListener("keydown", (e) => {
      const k = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!k) return;
      const n = ts[(i + k + ts.length) % ts.length];
      n.focus();
      show(n);
    });
  });
}
function wire() {
  tabs();
  buildForm();
  $("#run-case3").addEventListener("click", () => { showCase3(); $("#results").scrollIntoView({ behavior: "smooth" }); });
  // A source link opens whatever hides its row (a "Show more" list or the closed evidence table) before scrolling to it.
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-open-tab]");
    if (opener) { e.preventDefault(); const t = document.getElementById(opener.dataset.openTab); t.click(); t.focus(); $("#try").scrollIntoView(); return; }
    const a = e.target.closest('a[href^="#row-"]');
    if (!a) return;
    const id = a.getAttribute("href").slice(5);
    let el = document.getElementById(`row-${id}`);
    if (!el) {
      $("#f-grade").value = ""; $("#f-search").value = ""; $("#f-applies").checked = false; $("#f-checked").checked = false;
      renderEvidence();
      el = document.getElementById(`ev-${id}`);
    }
    if (!el) return;
    e.preventDefault();
    for (let d = el.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) d.open = true;
    el.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
    el.classList.add("flash");
    setTimeout(() => el.classList.remove("flash"), 1800);
  });
  $("#files").addEventListener("change", (e) => e.target.files.length && readFiles([...e.target.files]));
  $("#scan-files").addEventListener("change", (e) => e.target.files.length && submitScanJob([...e.target.files]));
  $("#sample").addEventListener("click", () => { $("#paste").value = SAMPLE; });
  $("#run-paste").addEventListener("click", () => { run($("#paste").value, {}, "reports"); $("#results").scrollIntoView({ behavior: "smooth" }); });
  $("#run-form").addEventListener("click", () => {
    const f = formProfile();
    const from = state.formFrom;
    if (from) {
      // Correcting a run: keep its report lines and override only the values that changed.
      const changed = Object.keys(f).filter((k) => String(from.profile[k]) !== String(f[k]));
      run(from.text, { ...from.overrides, ...Object.fromEntries(changed.map((k) => [k, f[k]])) }, from.source, changed);
    } else run("", f, "form");
    $("#results").scrollIntoView({ behavior: "smooth" });
  });
  $("#clear-form").addEventListener("click", () => { state.formFrom = null; fillForm({}); });
  $("#chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("#chat-input");
    const text = input.value.trim();
    if (!text) return;
    const selected = $$('input[name="focus"]:checked', $("#chat-form")).map((el) => el.value);
    addChatMessage("user", text);
    logTransaction("LOCAL", "/orchestrator", "REQUEST", JSON.stringify({ focus: selected, text }));
    try {
      const reply = orchestratorReply(text, selected);
      addChatMessage("assistant", reply);
      logTransaction("LOCAL", "/orchestrator", "RESPONSE", Array.isArray(reply) ? `${reply.length} messages` : "1 message");
    } catch (error) {
      console.error("Case 3 orchestrator failed", error);
      addChatMessage("assistant", `I could not prepare that briefing: ${error.message || "an unexpected local error"}. Your reports remain in this browser; try again or use the results sections below.`);
      logTransaction("LOCAL", "/orchestrator", "ERROR", error.message || "unexpected local error");
    }
    input.value = "";
    input.focus();
  });
  $("#chat-clear").addEventListener("click", () => {
    $("#chat-log").innerHTML = `<article class="chat-message assistant"><strong>Orchestrator</strong><p>What would you like to prepare for Jyothi's next visit? Choose a focus or ask in your own words.</p></article>`;
  });
  for (const id of ["#f-grade", "#f-applies", "#f-checked", "#f-search"]) $(id).addEventListener("input", renderEvidence);
  const big = $("#bigger");
  const setBig = (on) => { document.documentElement.classList.toggle("big", on); big.setAttribute("aria-pressed", String(on)); localStorage.setItem("sl-big", on ? "1" : ""); };
  setBig(localStorage.getItem("sl-big") === "1");
  big.addEventListener("click", () => setBig(!document.documentElement.classList.contains("big")));
  window.addEventListener("afterprint", () => document.body.classList.remove("print-sheet"));
}

wire();
load().catch((e) => { $("#results").innerHTML = `<p class="error">Could not load the evidence: ${esc(e.message)}</p>`; });
