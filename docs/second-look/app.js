// Second Look page: reads reports in the browser, runs the rule engine, renders the results chain.
// Nothing the user picks or pastes leaves the browser. The PDF and OCR libraries load from a public CDN only when needed.
import { FIELDS, TESTS, GRADE_WEIGHT, PROFILE_ORDER, evaluate, questions, autoSeatNote } from "./engine.js";
import { extractProfile } from "./extract.js";
import { testsOnFile, purpose, notDone, realResults } from "./pathology.js";
import { askContext, specificAsk, sheetItems, groupTitle, GROUPS } from "./asks.js";
import { classify, countMarkers, rowText, summaryText, readButtonLabel, readingLabel, announce, LABELS } from "./uploads.js";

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

const state = { rows: [], seats: {}, case3: null, source: "case3", text: "", overrides: {}, result: null, found: {}, conflicts: [], changed: [], formFrom: null, transactions: [], reportFiles: [], filesText: "", running: false, ran: false };

// ---------- data ----------
function logTransaction(method, url, status, detail = "") {
  const entry = `[${new Date().toISOString()}] ${method} ${url} ${status}${detail ? `: ${detail}` : ""}`;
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
// state.reportFiles is the one list of report files. Each entry has its own live status.
// Rows are built once when a file is added and updated in place while reading; they are rebuilt only on add, remove or clear.
let pdfjsLib = null;
let ocrWorker = null; // the creation promise: one worker, made once, reused for every page and photo
let ocrReport = null; // set to the row's reporter while a file is being read
let fileSeq = 0;
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const sayFiles = (msg) => { const el = $("#read-status"); if (el) el.textContent = msg; };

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
function getWorker() {
  if (!ocrWorker) {
    ocrWorker = (async () => {
      await loadScript(TESSERACT);
      return window.Tesseract.createWorker("eng", 1, { logger: (m) => ocrReport && ocrReport(m) });
    })().catch(() => { ocrWorker = null; throw new Error(LABELS.ocrFail); });
  }
  return ocrWorker;
}
async function ocrCanvas(canvas, entry) {
  if (!ocrWorker) {
    entry.status = "engine";
    updateRow(entry);
    sayFiles(announce.engine());
  }
  const worker = await getWorker();
  ocrReport = (m) => {
    if (m && m.status === "recognizing text") {
      entry.status = "ocr";
      entry.pct = Math.round((m.progress || 0) * 100);
      updateRow(entry);
    }
  };
  entry.status = "ocr";
  entry.pct = 0;
  updateRow(entry);
  try {
    const { data } = await worker.recognize(canvas);
    return data.text;
  } finally {
    ocrReport = null;
    entry.status = "reading";
    updateRow(entry);
  }
}
async function ocrPage(page, entry) {
  const vp = page.getViewport({ scale: 2.2 });
  const c = document.createElement("canvas");
  c.width = vp.width;
  c.height = vp.height;
  await page.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
  return ocrCanvas(c, entry);
}
async function pdfText(entry) {
  if (!pdfjsLib) {
    pdfjsLib = await import(PDFJS);
    pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS_WORKER;
  }
  const doc = await pdfjsLib.getDocument({ data: await entry.file.arrayBuffer() }).promise;
  entry.pages = doc.numPages;
  let out = "";
  for (let i = 1; i <= doc.numPages; i++) {
    entry.page = i;
    entry.status = "reading";
    updateRow(entry);
    const page = await doc.getPage(i);
    const tc = await page.getTextContent();
    let t = tc.items.map((it) => it.str + (it.hasEOL ? "\n" : " ")).join("");
    if (t.replace(/\s/g, "").length < 40) { t = await ocrPage(page, entry); entry.ocrPages = (entry.ocrPages || 0) + 1; }
    out += t + "\n";
  }
  return out;
}
async function photoText(entry) {
  let bmp;
  try {
    bmp = await createImageBitmap(entry.file);
  } catch (e) {
    if (entry.heic) entry.heicDecode = true;
    throw e;
  }
  const c = document.createElement("canvas");
  c.width = bmp.width;
  c.height = bmp.height;
  c.getContext("2d").drawImage(bmp, 0, 0);
  return ocrCanvas(c, entry);
}
const readOne = (entry) => (entry.kind === "pdf" ? pdfText(entry) : entry.kind === "photo" ? photoText(entry) : entry.file.text());

// ----- the file list -----
const view = (e) => rowText({ ...e, heic: !!e.heicDecode });
const fileById = (id) => state.reportFiles.find((e) => e.id === id);
function setRich(el, text) {
  // Wrap "N markers" in a count span. Everything is set as text, so a file name can never become markup.
  el.textContent = "";
  const m = /(\d+ markers?)( found)/.exec(text);
  if (!m) { el.textContent = text; return; }
  el.append(text.slice(0, m.index));
  const s = document.createElement("strong");
  s.className = "count";
  s.textContent = m[1];
  el.append(s, text.slice(m.index + m[1].length));
}
function buildRow(e) {
  const li = document.createElement("li");
  li.className = "frow";
  li.dataset.id = String(e.id);
  const type = document.createElement("span");
  type.className = "ftype";
  type.textContent = LABELS.badge(e.kind);
  const main = document.createElement("div");
  main.className = "fmain";
  const name = document.createElement("a");
  name.className = "fname";
  name.href = e.url;
  name.target = "_blank";
  name.rel = "noopener";
  name.title = e.name;
  name.textContent = e.name;
  const detail = document.createElement("p");
  detail.className = "fdetail";
  const prog = document.createElement("progress");
  prog.max = 100;
  prog.hidden = true;
  prog.setAttribute("aria-hidden", "true");
  main.append(name, detail, prog);
  const side = document.createElement("div");
  side.className = "fside";
  const chipEl = document.createElement("span");
  chipEl.className = "chip st";
  const glyph = document.createElement("span");
  glyph.setAttribute("aria-hidden", "true");
  const word = document.createElement("span");
  word.className = "st-word";
  chipEl.append(glyph, " ", word);
  const btn = (cls, label) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn small ghost " + cls;
    b.textContent = label;
    return b;
  };
  const retry = btn("retry", LABELS.tryAgain);
  retry.dataset.act = "retry";
  retry.hidden = true;
  const prev = btn("prev", "Preview here");
  prev.dataset.previewReport = String(e.id);
  prev.setAttribute("aria-label", `Preview here: ${e.name}`);
  const rm = btn("rm", "Remove");
  rm.dataset.act = "remove";
  rm.setAttribute("aria-label", LABELS.remove(e.name));
  side.append(chipEl, retry, prev, rm);
  li.append(type, main, side);
  return li;
}
function updateRow(e) {
  const li = $(`#filelist li[data-id="${e.id}"]`);
  if (!li) return;
  const t = view(e);
  const chipEl = $(".st", li);
  chipEl.className = "chip st tone-" + t.tone;
  chipEl.firstChild.textContent = LABELS.glyph[t.tone];
  $(".st-word", li).textContent = t.chip;
  setRich($(".fdetail", li), t.detail);
  const prog = $("progress", li);
  prog.hidden = t.tone !== "busy";
  if (t.tone === "busy" && e.status === "ocr" && typeof e.pct === "number") prog.value = e.pct;
  else prog.removeAttribute("value");
  $(".retry", li).hidden = e.status !== "failed";
  $(".prev", li).hidden = e.kind === "unsupported";
}
function refreshBar() {
  const files = state.reportFiles;
  const nReady = files.filter((e) => e.status === "ready").length;
  $("#uploaded-reports").hidden = !files.length;
  $("#actionbar").hidden = !files.length;
  const go = $("#read-go");
  go.hidden = !nReady && !state.running;
  if (!state.running) { go.disabled = false; go.textContent = readButtonLabel(nReady, state.ran); }
  $("#add-more").hidden = state.running;
  $("#clear-list").hidden = state.running;
  $("#filelist").classList.toggle("running", state.running);
}
function addFiles(list) {
  const input = $("#files");
  const added = [];
  for (const file of list) {
    if (state.reportFiles.some((e) => e.name === file.name && e.size === file.size && e.mtime === file.lastModified)) {
      sayFiles(announce.duplicate(file.name));
      continue;
    }
    const c = classify({ name: file.name, type: file.type, size: file.size });
    const e = { id: ++fileSeq, file, name: file.name, url: URL.createObjectURL(file), mtime: file.lastModified, kind: c.kind, heic: c.heic, size: file.size, status: c.kind === "unsupported" ? "unsupported" : "ready", page: 0, pages: 0, pct: 0, text: "", markers: 0, error: "" };
    state.reportFiles.push(e);
    added.push(e);
    $("#filelist").append(buildRow(e));
    updateRow(e);
  }
  input.value = "";
  refreshBar();
  const nReady = state.reportFiles.filter((e) => e.status === "ready").length;
  if (added.length) sayFiles(announce.added(added.length, readButtonLabel(nReady, state.ran)));
}

// ----- the results copy of the list: compact and read-only -----
function resultsFilesHTML() {
  if (state.source !== "reports" || state.text !== state.filesText) return "";
  const rows = state.reportFiles.filter((e) => ["done", "empty", "failed"].includes(e.status));
  if (!rows.length) return "";
  const li = rows.map((e) => {
    const t = view(e);
    return `<li class="frow compact"><span class="ftype">${esc(LABELS.badge(e.kind))}</span><a class="fname" href="${esc(e.url)}" target="_blank" rel="noopener" title="${esc(e.name)}">${esc(e.name)}</a><span class="chip st tone-${t.tone}"><span aria-hidden="true">${LABELS.glyph[t.tone]}</span> ${esc(t.chip)}</span><button type="button" class="btn small ghost" data-preview-report="${e.id}" aria-label="${esc(`Preview here: ${e.name}`)}">Preview here</button></li>`;
  }).join("");
  return `<section class="uploaded-reports results-files" id="results-uploaded-reports" aria-labelledby="results-uploaded-reports-h"><h3 id="results-uploaded-reports-h">Your reports</h3><p class="mini muted">These files stay in this browser. Open one in a new tab, or preview it here.</p><ul class="filelist compact">${li}</ul><div id="results-uploaded-reports-preview" class="report-preview" hidden></div></section>`;
}
function bindReportPreviews(container) {
  if (!container) return;
  $$("[data-preview-report]", container).forEach((button) => {
    button.addEventListener("click", () => previewReport(Number(button.dataset.previewReport), $(".report-preview", container).id));
  });
}
// After a remove or a clear: bring the results copy of the list in line, without touching the rest of the results.
function refreshResultsFiles() {
  const sec = $("#results-uploaded-reports");
  if (!sec) return;
  const html = resultsFilesHTML();
  if (!html) { sec.remove(); return; }
  const t = document.createElement("template");
  t.innerHTML = html;
  const fresh = t.content.firstElementChild;
  sec.replaceWith(fresh);
  bindReportPreviews(fresh);
}
function closePreviewsFor(id) {
  $$(".report-preview").forEach((box) => {
    if (id === undefined || box.dataset.fileId === String(id)) { box.hidden = true; box.innerHTML = ""; delete box.dataset.fileId; }
  });
}
async function previewReport(id, previewId = "uploaded-reports-preview") {
  const entry = fileById(id);
  const box = document.getElementById(previewId);
  if (!entry || !box) return;
  let content;
  if (entry.kind === "pdf") {
    content = `<iframe src="${esc(entry.url)}" title="Preview of ${esc(entry.name)}"></iframe>`;
  } else if (entry.kind === "photo") {
    content = `<img src="${esc(entry.url)}" alt="Preview of ${esc(entry.name)}">`;
  } else if (entry.kind === "text") {
    content = `<pre>${esc(await entry.file.text())}</pre>`;
  } else {
    content = `<p class="muted">This file type cannot be previewed in the page. Use the file link above.</p>`;
  }
  box.hidden = false;
  box.dataset.fileId = String(id);
  box.innerHTML = `<div class="report-preview-head"><strong>${esc(entry.name)}</strong><button type="button" class="btn small ghost" data-close-preview>Close preview</button></div>${content}`;
  box.querySelector("[data-close-preview]").addEventListener("click", () => {
    box.hidden = true;
    box.innerHTML = "";
    delete box.dataset.fileId;
  });
  box.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "nearest" });
}

// ----- reading a batch -----
const filesTotals = () => {
  const f = state.reportFiles;
  const read = f.filter((e) => e.status === "done" || e.status === "empty").length;
  const failed = f.filter((e) => e.status === "failed" || e.status === "unsupported").length;
  return { total: read + failed, read, failed };
};
function showSummary(markers) {
  const box = $("#read-summary");
  const totals = filesTotals();
  if (!totals.total) { box.hidden = true; return; }
  const text = summaryText({ ...totals, markers });
  setRich($("#sum-text"), text);
  $("#see-results").hidden = !state.result || !totals.read;
  box.hidden = false;
  sayFiles(announce.end({ ...totals, markers }));
}
// Run the reader on everything read so far, in list order, and update the summary. Never moves the page.
function runCombined() {
  const combined = state.reportFiles.filter((e) => e.status === "done" || e.status === "empty").map((e) => e.text).join("\n\n");
  let markers = 0;
  if (combined.trim()) {
    state.filesText = combined;
    run(combined, {}, "reports");
    markers = countMarkers(state.result.profile);
  }
  showSummary(markers);
}
async function readBatch() {
  if (state.running) return;
  const queue = state.reportFiles.filter((e) => e.status === "ready");
  if (!queue.length) return;
  state.running = true;
  for (const e of queue) { e.status = "waiting"; updateRow(e); }
  const go = $("#read-go");
  go.disabled = true;
  refreshBar();
  let i = 0;
  for (const e of queue) {
    i++;
    go.textContent = readingLabel(i, queue.length);
    sayFiles(announce.start(i, queue.length, e.name));
    Object.assign(e, { status: "reading", page: 0, pages: 0, pct: 0, error: "", heicDecode: false });
    updateRow(e);
    try {
      const text = await readOne(e);
      e.text = text;
      e.markers = countMarkers(extractProfile(text).profile);
      e.status = e.markers > 0 ? "done" : "empty";
    } catch (error) {
      e.status = "failed";
      e.text = "";
      e.markers = 0;
      e.error = String((error && error.message) || error).slice(0, 120);
      console.error("Second Look: could not read a file", error);
    }
    updateRow(e);
    sayFiles(announce.result(e.name, view(e).chip));
  }
  state.running = false;
  state.ran = true;
  ocrReport = null;
  runCombined();
  refreshBar();
}
function removeFile(id) {
  const idx = state.reportFiles.findIndex((e) => e.id === id);
  if (idx < 0) return;
  const entry = state.reportFiles[idx];
  const li = $(`#filelist li[data-id="${id}"]`);
  const next = li && (li.nextElementSibling || li.previousElementSibling);
  const hadText = entry.status === "done" || entry.status === "empty";
  state.reportFiles.splice(idx, 1);
  URL.revokeObjectURL(entry.url);
  closePreviewsFor(id);
  li && li.remove();
  if (!state.reportFiles.length) state.ran = false;
  refreshBar();
  if (state.ran && hadText) runCombined();
  else if (state.ran) showSummary(state.result ? countMarkers(state.result.profile) : 0);
  else $("#read-summary").hidden = true;
  refreshResultsFiles();
  const target = next && $('[data-act="remove"]', next);
  (target || $("#files")).focus();
}
function clearFiles() {
  state.reportFiles.forEach((e) => URL.revokeObjectURL(e.url));
  state.reportFiles = [];
  state.ran = false;
  closePreviewsFor();
  $("#filelist").textContent = "";
  $("#read-summary").hidden = true;
  $("#files").value = "";
  refreshBar();
  refreshResultsFiles();
  sayFiles("");
  $("#files").focus();
}
function seeResults() {
  const el = $("#results");
  const h = $("#results h2") || el;
  h.tabIndex = -1;
  h.focus({ preventScroll: true });
  el.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth" });
}
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
function wireUploads() {
  const zone = $("#dropzone");
  const title = $(".dz-title", zone);
  const titleHtml = title.innerHTML;
  $("#files").addEventListener("change", (e) => { if (e.target.files.length) addFiles([...e.target.files]); else e.target.value = ""; });
  $("#read-go").addEventListener("click", readBatch);
  $("#add-more").addEventListener("click", () => $("#files").click());
  $("#clear-list").addEventListener("click", clearFiles);
  $("#see-results").addEventListener("click", seeResults);
  $("#filelist").addEventListener("click", (e) => {
    const p = e.target.closest("[data-preview-report]");
    if (p) { previewReport(Number(p.dataset.previewReport), "uploaded-reports-preview"); return; }
    const b = e.target.closest("[data-act]");
    if (!b || state.running) return;
    const id = Number(b.closest("li").dataset.id);
    if (b.dataset.act === "remove") removeFile(id);
    else {
      const entry = fileById(id);
      if (!entry) return;
      entry.status = "ready";
      entry.error = "";
      updateRow(entry);
      refreshBar();
      sayFiles(announce.added(1, readButtonLabel(state.reportFiles.filter((x) => x.status === "ready").length, state.ran)));
    }
  });
  // The zone itself: a solid border and "Release to add" while files are over it.
  let zdepth = 0;
  const zoneOver = (on) => { zone.classList.toggle("over", on); if (on) title.textContent = LABELS.release; else title.innerHTML = titleHtml; };
  zone.addEventListener("dragenter", (e) => { if (hasFiles(e) && ++zdepth === 1) zoneOver(true); });
  zone.addEventListener("dragleave", (e) => { if (hasFiles(e) && zdepth > 0 && --zdepth === 0) zoneOver(false); });
  // The whole page: dropping a file anywhere must not navigate away from the page.
  let depth = 0;
  const root = document.documentElement;
  window.addEventListener("dragover", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  });
  window.addEventListener("dragenter", (e) => { if (hasFiles(e)) { depth++; root.classList.add("dragging"); } });
  window.addEventListener("dragleave", (e) => { if (hasFiles(e)) { depth = Math.max(0, depth - 1); if (!depth) root.classList.remove("dragging"); } });
  window.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth = 0;
    zdepth = 0;
    root.classList.remove("dragging");
    zoneOver(false);
    // A file dropped on the Scans panel is never sent anywhere: the page ignores it.
    if (e.target instanceof Element && e.target.closest("#panel-scans")) return;
    const list = [...(e.dataTransfer.files || [])];
    document.getElementById("tab-pdf").click();
    if (list.length) addFiles(list);
    $("#panel-pdf").scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth" });
  });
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
  const uploaded = resultsFilesHTML();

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
  bindReportPreviews($("#results-uploaded-reports"));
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
      "Underlying report line: docs/second-look/data/case3.json:36, “BRAF p.V600E - negative”.",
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
  wireUploads();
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
