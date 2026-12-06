// Second Look MD: the doctor portal page. Chat thread, checklist, decision tree and history for one case.
// Files are read in this browser and never sent anywhere. The only network calls: same-origin JSON and sample text,
// the PDF and OCR libraries (loaded by reader.js only when a file needs them), and the literature search, which runs
// only after a click and sends only the query words shown on screen.
import { STORAGE_KEY, createStore, addVersion, getVersion, pathTo, children, restore, layout, timeLabel, groupByDay, serialize, deserialize } from "./versions.js";
import { GROUPS, scanKind, classifyDoc, mentions, checklistState, missingLine } from "./checklist.js";
import { WHATIFS, suggest, parse } from "./whatif.js";
import { analyze, compose, plainText, consensusFor } from "./onepager.js";
import { buildQuery, search } from "./literature.js";
import { readFile } from "./reader.js";
import { extractProfile } from "../second-look/extract.js";
import { classify, formatSize, countMarkers, rowText, summaryText, announce, LABELS } from "../second-look/uploads.js";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const safeUrl = (u) => (/^https?:\/\//i.test(String(u || "")) ? String(u) : "");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const SAMPLE_NAME = "SYNTHETIC MRI brain report.txt";
const PAD = 16;
const NODE_W = 184;
const NODE_H = 60;

// ---------- icons ----------
const ICONS = {
  clip: '<path d="M14.5 7.5l-6 6a2.5 2.5 0 0 1-3.5-3.5l7-7a1.7 1.7 0 0 1 2.4 2.4l-7 7"/>',
  doc: '<path d="M5.5 2.5h6l3 3v12h-9z"/><path d="M11.5 2.5v3h3"/><path d="M8 10h4.5M8 13h4.5"/>',
  lock: '<rect x="4" y="9" width="12" height="9" rx="2"/><path d="M7 9V6a3 3 0 0 1 6 0v3"/>',
  check: '<circle cx="10" cy="10" r="7.5"/><path d="M6.5 10.2l2.4 2.4 4.6-5"/>',
  warn: '<path d="M10 3L18 17H2z"/><path d="M10 8.5v4M10 14.6v.1"/>',
  dash: '<circle cx="10" cy="10" r="7.5"/><path d="M6.5 10h7"/>',
  clock: '<circle cx="10" cy="10" r="7.5"/><path d="M10 5.5V10l3 2"/>',
  dot: '<circle cx="10" cy="10" r="4" fill="currentColor"/>',
  branch: '<circle cx="5.5" cy="4.5" r="1.8"/><circle cx="5.5" cy="15.5" r="1.8"/><circle cx="14.5" cy="8" r="1.8"/><path d="M5.5 6.3v7.4M14.5 9.8c0 3-3 3.2-9 4"/>',
  ret: '<path d="M16 5v5H5M8 7l-3 3 3 3"/>',
  x: '<path d="M5 5l10 10M15 5L5 15"/>',
  copy: '<rect x="7" y="7" width="9" height="9" rx="1.5"/><path d="M13 7V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v6.5A1.5 1.5 0 0 0 5 13h2"/>',
  chev: '<path d="M6 8l4 4 4-4"/>',
  search: '<circle cx="9" cy="9" r="5.5"/><path d="M13.2 13.2L17 17"/>',
  star: '<path d="M10 3l2.2 4.6 5 .7-3.6 3.5.9 5-4.5-2.4-4.5 2.4.9-5L2.8 8.3l5-.7z"/>',
  book: '<path d="M4 4.5h5a2 2 0 0 1 2 2v9a2 2 0 0 0-2-2H4zM16 4.5h-5"/>',
  beaker: '<path d="M8 3h4M9 3v5l-4.5 7.5a1 1 0 0 0 .9 1.5h9.2a1 1 0 0 0 .9-1.5L11 8V3"/>',
  circle: '<circle cx="10" cy="10" r="6"/>',
  half: '<circle cx="10" cy="10" r="6.5"/><path d="M10 3.5v13a6.5 6.5 0 0 0 0-13z" fill="currentColor"/>',
};
const ic = (name, cls = "") => `<svg class="ic ${cls}" viewBox="0 0 20 20" aria-hidden="true">${ICONS[name] || ""}</svg>`;
const KIND_ICON = { start: "dot", files: "clip", whatif: "branch", restore: "ret" };
const GRADE_ICON = { approved: "check", guideline: "book", "rct-positive": "check", "rct-negative": "x", "early-phase": "beaker", "single-arm": "half", observational: "circle", registry: "circle", review: "book" };

// ---------- state ----------
let store = createStore("new");
let rows = [];
let CASE = null;
let consensus = null;
let busy = false;
let loadError = "";

const ui = {
  previewId: null,
  focusBranch: false,
  pending: [], // [{ file, name, size, kind, heic }]
  reading: null, // { items: [{ name, entry }], finished, summary }
  notices: [], // ephemeral replies that are not versions
  opened: new Map(), // version id -> boolean (user's own expand or collapse)
  workOpen: new Set(), // version ids whose "Show the work" is open
  lit: new Map(), // version id -> { stage: "confirm" | "loading" | "error", query }
  treeFocus: null,
  view: { s: 1, tx: PAD, ty: PAD, auto: true },
  seenNodes: new Set(),
  confirmClear: false,
  autoSend: false,
  scroll: null, // "turn" | "bottom" | null
  toastTimer: 0,
};
const cache = new Map(); // version id -> { bundle, op }

const live = (msg) => {
  const el = $("#live");
  el.textContent = "";
  setTimeout(() => { el.textContent = msg; }, 30);
};

function save() {
  try {
    if (store.versions.length) localStorage.setItem(STORAGE_KEY, serialize(store));
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    $("#composer-note").textContent = "This browser would not save the case. It stays on screen until you leave.";
  }
}

// ---------- analysis ----------
const caseDataFor = () => (store.caseId === "demo" ? CASE : null);
const docsOf = (v) => v.docIds.map((id) => store.docs[id]).filter(Boolean);
const normLine = (s) => String(s || "").replace(/\s+/g, " ").trim().toLowerCase();
// The document and line a finding came from, matched on the report text already in this browser.
function sourceDocFor(v, line) {
  const want = normLine(line);
  if (!want || !v) return null;
  for (const doc of docsOf(v)) {
    const lines = String(doc.text || "").split(/\r?\n/);
    const index = lines.findIndex((l) => normLine(l).includes(want));
    if (index >= 0) return { doc, index, lines };
  }
  return null;
}

function analysisFor(id) {
  if (cache.has(id)) return cache.get(id);
  const v = getVersion(store, id);
  const docs = docsOf(v);
  const caseData = caseDataFor();
  const bundle = analyze({ docs: docs.map((d) => ({ text: d.text })), overrides: v.overrides, caseData, rows });
  const parentBundle = v.parent ? analysisFor(v.parent).bundle : null;
  const op = compose(bundle, { caseData, parent: parentBundle, whatifs: v.whatifs, docCount: docs.length });
  const out = { bundle, op };
  cache.set(id, out);
  return out;
}

function checklistFor(id) {
  const v = id ? getVersion(store, id) : null;
  const docs = v ? docsOf(v).map((d) => ({ name: d.name, categories: d.categories })) : [];
  const caseData = caseDataFor();
  const mentioned = caseData ? mentions((caseData.timeline || []).map((t) => t.what).join("\n")) : [];
  return checklistState(docs, store.notNeeded, mentioned);
}

const shownId = () => ui.previewId || store.current;
const labelOfKey = (state, key) => state.rows.find((r) => r.key === key)?.label || key;

function finalizeChange(v) {
  try {
    const { op } = analysisFor(v.id);
    const sentence = op.changes ? op.changes.sentence : "";
    if (v.kind === "files" || v.kind === "start") v.change = [v.change, sentence].filter(Boolean).join(" ");
    else if (v.kind === "whatif") v.change = sentence;
  } catch {
    /* the card shows its own error line */
  }
}

// ---------- adding versions ----------
function newDocId() {
  return "d" + (Object.keys(store.docs).length + 1);
}

function putDoc({ name, kind, size, text }) {
  const id = newDocId();
  store.docs[id] = { id, name, kind, size, text, categories: classifyDoc({ name, text, kind }), addedAt: new Date().toISOString() };
  return id;
}

function afterNewVersion(v, message) {
  ui.previewId = null;
  ui.notices = [];
  ui.reading = null;
  ui.treeFocus = v.id;
  ui.scroll = "turn";
  finalizeChange(v);
  save();
  render();
  live(message || `${v.id} created: ${v.label}`);
}

function loadDemo() {
  if (!CASE || store.versions.length) return;
  store = createStore("demo");
  cache.clear();
  const ids = CASE.reports.map((r) => putDoc({ name: `${r.title} (${r.when}).txt`, kind: "text", size: r.lines.join("\n").length, text: r.lines.join("\n") }));
  const v = addVersion(store, { parent: null, kind: "start", label: "Demo case loaded", change: `Loaded ${plural(ids.length, "report", "reports")} from the demo case.`, docIds: ids, overrides: {} });
  afterNewVersion(v, `Demo case loaded: ${plural(ids.length, "report", "reports")}. v1 created.`);
}

function addDocsVersion(docIds, names, skipped = []) {
  const parent = store.current ? getVersion(store, store.current) : null;
  const label = `Added ${plural(docIds.length, "file", "files")}`;
  const change = `Added ${names.join(", ")}.`;
  const v = addVersion(store, {
    parent: parent ? parent.id : null,
    kind: parent ? "files" : "start",
    label: parent ? label : `Case started: ${plural(docIds.length, "file", "files")}`,
    change,
    docIds: [...(parent ? parent.docIds : []), ...docIds],
    overrides: parent ? { ...parent.overrides } : {},
    skipped,
  });
  return v;
}

function applyWhatifs(list, userText = "") {
  const cur = store.current ? getVersion(store, store.current) : null;
  if (!cur || !list.length) return null;
  const overrides = { ...cur.overrides };
  for (const w of list) Object.assign(overrides, w.set);
  const same = Object.keys(overrides).length === Object.keys(cur.overrides).length && Object.keys(overrides).every((k) => overrides[k] === cur.overrides[k]);
  if (same) {
    ui.notices = [{ user: userText || list.map((w) => w.label).join(" and "), reply: "That change is already applied in this version. Pick another what-if, or go back in the History panel.", chips: false }];
    ui.scroll = "bottom";
    render();
    return null;
  }
  const v = addVersion(store, {
    parent: cur.id,
    kind: "whatif",
    label: `What if: ${list.map((w) => w.label).join(" and ")}`,
    overrides,
    docIds: cur.docIds,
    whatifs: list.map((w) => ({ id: w.id, label: w.label, set: w.set })),
  });
  afterNewVersion(v);
  return v;
}

// ---------- reading files ----------
function fileInfo(file) {
  const c = classify({ name: file.name, type: file.type });
  const scan = scanKind(file.name) === "scan";
  return { file, name: file.name, size: file.size, kind: scan ? "scan" : c.kind, heic: c.heic };
}

function addPending(fileList) {
  const note = [];
  for (const f of fileList) {
    const info = fileInfo(f);
    if (info.kind === "unsupported") { note.push(`${f.name}: ${rowText({ status: "unsupported" }).detail}`); continue; }
    if (ui.pending.some((p) => p.name === info.name && p.size === info.size)) { note.push(announce.duplicate(info.name)); continue; }
    ui.pending.push(info);
  }
  $("#composer-note").textContent = note.join(" ");
  if (note.length) live(note.join(" "));
  else if (fileList.length) live(announce.added(ui.pending.length, "Send"));
  renderComposer();
}

async function ingest(items) {
  const cur = store.current ? getVersion(store, store.current) : null;
  const have = cur ? docsOf(cur) : [];
  const state = items.map((p) => ({ name: p.name, entry: { kind: p.kind, heic: p.heic, size: p.size, status: "waiting" } }));
  ui.reading = { items: state, finished: false, summary: "" };
  ui.scroll = "bottom";
  renderThread();
  const added = [];
  let readCount = 0;
  let failed = 0;
  let markers = 0;
  for (let i = 0; i < items.length; i++) {
    const p = items[i];
    const slot = state[i].entry;
    if (have.some((d) => d.name === p.name && d.size === p.size)) {
      slot.status = "failed"; slot.dup = true;
      failed++; live(announce.duplicate(p.name)); renderThread(); continue;
    }
    if (p.kind === "scan") {
      // Scan images (DICOM, NIfTI, a zip of scans) go on the checklist; they are never opened.
      slot.status = "done"; slot.scan = true;
      added.push(putDoc({ name: p.name, kind: "scan", size: p.size, text: "" }));
      readCount++; live(announce.result(p.name, "Listed")); renderThread(); continue;
    }
    slot.status = "reading";
    live(announce.start(i + 1, items.length, p.name));
    renderThread();
    try {
      const r = await readFile(p.file, {
        onProgress: (pr) => {
          if (pr.stage === "engine") slot.status = "engine";
          else if (pr.stage === "ocr") { slot.status = "ocr"; slot.page = pr.page; slot.pages = pr.pages; slot.pct = pr.pct; }
          else { slot.status = "reading"; slot.page = pr.page; slot.pages = pr.pages; }
          renderReadingOnly();
        },
      });
      const text = r.text || "";
      if (r.kind === "scan") {
        slot.status = "done"; slot.scan = true;
        added.push(putDoc({ name: p.name, kind: "scan", size: p.size, text: "" }));
        readCount++;
      } else {
        const n = countMarkers(extractProfile(text).profile);
        const cats = classifyDoc({ name: p.name, text, kind: r.kind });
        slot.pages = r.pages; slot.ocrPages = r.ocrPages; slot.markers = n; slot.kind = r.kind;
        if (!text.trim() || (!n && !cats.length)) { slot.status = "empty"; failed++; }
        else { slot.status = "done"; readCount++; markers += n; added.push(putDoc({ name: p.name, kind: r.kind, size: p.size, text })); }
      }
    } catch (e) {
      const msg = String(e && e.message ? e.message : "");
      if (msg === "heic") { slot.heic = true; slot.status = "failed"; }
      else if (msg === "unsupported") slot.status = "unsupported";
      else { slot.status = "failed"; slot.error = msg; }
      failed++;
    }
    live(announce.result(p.name, slot.status === "done" ? "Done" : rowText(slot).chip));
    renderThread();
  }
  const summary = summaryText({ total: items.length, read: readCount, failed, markers });
  ui.reading.finished = true;
  ui.reading.summary = summary;
  live(`Read ${readCount} of ${items.length} files`);
  // Files that were not read stay listed under the answer, with the reason, once the new version replaces this list.
  const skipped = state.filter((s) => s.entry.status !== "done").map((s) => ({ name: s.name, ...rowFor(s.entry) }));
  return { ids: added, skipped };
}

async function send() {
  if (busy || ui.previewId) return;
  const input = $("#composer-input");
  const text = input.value.trim();
  const files = ui.pending.slice();
  if (!text && !files.length) return;
  busy = true;
  ui.notices = [];
  input.value = "";
  autosize();
  ui.pending = [];
  $("#composer-note").textContent = "";
  renderComposer();
  try {
    let version = null;
    if (files.length) {
      const { ids, skipped } = await ingest(files);
      if (ids.length) {
        version = addDocsVersion(ids, ids.map((id) => store.docs[id].name), skipped);
        const nr = skipped.length ? ` ${plural(skipped.length, "file", "files")} not read.` : "";
        afterNewVersion(version, `Read ${plural(ids.length, "file", "files")}.${nr} ${version.id} created: ${version.label}`);
      } else {
        renderThread();
      }
    }
    if (text) {
      const parsed = parse(text);
      if (!store.current) {
        ui.notices = [{ user: text, reply: "Attach the case's reports first. Then you can ask what-ifs about them.", chips: false }];
      } else if (parsed.unknown || !parsed.whatifs.length) {
        ui.notices = [{ user: text, reply: "I can test these what-ifs on this case. Pick one, or type it in your own words:", chips: true }];
      } else {
        const v = applyWhatifs(parsed.whatifs, text);
        if (v) version = v;
      }
      ui.scroll = "bottom";
      if (!version || ui.notices.length) render();
    }
  } finally {
    busy = false;
    renderComposer();
  }
}

// ---------- preview, continue, undo ----------
function preview(id) {
  if (!getVersion(store, id)) return;
  if (id === store.current) { if (ui.previewId) exitPreview(); return; }
  ui.previewId = id;
  ui.treeFocus = id;
  ui.notices = [];
  ui.scroll = "turn";
  render();
  live(`Viewing ${id}`);
}

function exitPreview() {
  if (!ui.previewId) return;
  ui.previewId = null;
  ui.scroll = "turn";
  render();
  live(`Back to current (${store.current})`);
}

function continueFrom(id) {
  const prior = store.current;
  if (!getVersion(store, id)) return;
  if (id === prior) { exitPreview(); return; }
  const v = restore(store, id);
  afterNewVersion(v, `Now working from ${id}. ${v.id} created.`);
  showToast(`Now working from ${id}. Later versions stay in History.`, () => {
    const back = restore(store, prior);
    afterNewVersion(back, `Went back to ${prior}. ${back.id} created.`);
    hideToast();
  });
}

function showToast(msg, undo) {
  const t = $("#toast");
  t.innerHTML = `<span>${esc(msg)}</span><button type="button" id="toast-undo" class="toast-btn">Undo</button><button type="button" id="toast-close" class="toast-btn" aria-label="Dismiss">${ic("x")}</button>`;
  t.hidden = false;
  t._undo = undo;
  clearTimeout(ui.toastTimer);
  ui.toastTimer = setTimeout(hideToast, 12000);
}
function hideToast() {
  const t = $("#toast");
  t.hidden = true;
  t._undo = null;
  clearTimeout(ui.toastTimer);
}

// ---------- rendering: top bar, rail ----------
function renderTop() {
  $("#case-name").textContent = store.caseId === "demo" ? "Demo case" : "New case";
  const wrap = $("#new-case-wrap");
  if (ui.confirmClear) {
    wrap.innerHTML = `<span class="confirm-msg">Clear this case from this browser?</span> <button type="button" class="tb-btn danger" data-act="clear-yes" data-fk="clear-yes">Clear</button> <button type="button" class="tb-btn" data-act="clear-no" data-fk="clear-no">Keep</button>`;
  } else {
    wrap.innerHTML = `<button type="button" id="new-case" class="tb-btn" data-fk="new-case">New case</button>`;
  }
}

function renderRail() {
  const id = shownId();
  const state = checklistFor(id);
  const docs = id ? docsOf(getVersion(store, id)) : [];
  const card = $("#case-card");
  const demo = store.caseId === "demo" && CASE;
  card.innerHTML = `<p class="cc-name">${demo ? "Demo case" : "New case"}</p>
    <p class="cc-sum">${demo ? esc(CASE.summary) : docs.length ? "Reports and scans attached by you." : "No documents yet."}</p>
    <p class="cc-docs">${plural(docs.length, "document", "documents")}</p>`;
  $("#checklist-meter").innerHTML = `<span class="meter-n">${state.onFile} of ${state.needed} on file</span><span class="meter-bar" aria-hidden="true"><i style="width:${state.needed ? Math.round((100 * state.onFile) / state.needed) : 0}%"></i></span>`;
  const ro = Boolean(ui.previewId);
  $("#checklist").innerHTML = GROUPS.map(([gk, gl]) => {
    const items = state.rows.filter((r) => r.group === gk);
    return `<section class="cl-group"><h3>${esc(gl)}</h3><ul>${items.map((r) => clRow(r, ro)).join("")}</ul></section>`;
  }).join("");
  $("#missing-line").textContent = missingLine(state);
  $("#missing-line").hidden = state.missingKeys && state.missingKeys.length === 0;
}

function clRow(r, ro) {
  const sub = r.status === "on-file" ? (r.files.length > 2 ? `${r.files.slice(0, 2).join(", ")} and ${r.files.length - 2} more` : r.files.join(", "))
    : r.status === "not-needed" ? "Marked as not needed for this case."
    : r.mentioned ? `Mentioned in the timeline: ${r.mentioned}` : "";
  const icon = r.status === "on-file" ? ic("check", "st-ok") : r.status === "missing" ? ic("warn", "st-miss") : ic("dash", "st-nn");
  const word = r.status === "on-file" ? "On file" : r.status === "missing" ? "Missing" : "Not needed";
  const dis = ro ? " disabled" : "";
  let actions = "";
  if (r.status === "missing") actions = `<button type="button" class="mini-btn" data-act="cl-add" data-key="${esc(r.key)}" data-fk="add:${esc(r.key)}"${dis}>Add</button><button type="button" class="mini-btn ghost" data-act="cl-nn" data-key="${esc(r.key)}" data-fk="nn:${esc(r.key)}" aria-pressed="false"${dis}>Not needed</button>`;
  else if (r.status === "not-needed") actions = `<button type="button" class="mini-btn ghost" data-act="cl-nn" data-key="${esc(r.key)}" data-fk="nn:${esc(r.key)}" aria-pressed="true"${dis}>Needed again</button>`;
  return `<li class="cl-row" data-key="${esc(r.key)}" data-status="${r.status}"><span class="cl-st st-${r.status}">${icon}<span class="cl-word">${word}</span></span><span class="cl-main"><span class="cl-label">${esc(r.label)}</span>${sub ? `<span class="cl-sub" title="${esc(r.why || "")}">${esc(sub)}</span>` : ""}</span><span class="cl-act">${actions}</span></li>`;
}

// ---------- rendering: thread ----------
function chipHtml(name, extra = "") {
  return `<span class="fchip"${extra}>${ic("clip")}<span class="fchip-name">${esc(name)}</span></span>`;
}

function docChips(v) {
  const parent = v.parent ? getVersion(store, v.parent) : null;
  const before = new Set(parent ? parent.docIds : []);
  const fresh = v.docIds.filter((d) => !before.has(d)).map((d) => store.docs[d]).filter(Boolean);
  const shown = fresh.slice(0, 3).map((d) => chipHtml(d.name)).join("");
  return shown + (fresh.length > 3 ? `<span class="fchip more">+${fresh.length - 3} more</span>` : "");
}

function deltaLine(v) {
  const now = checklistFor(v.id);
  const prev = v.parent ? checklistFor(v.parent) : null;
  const before = new Set((prev ? prev.rows : []).filter((r) => r.status === "on-file").map((r) => r.key));
  const fresh = now.rows.filter((r) => r.status === "on-file" && !before.has(r.key)).map((r) => r.label);
  return fresh.length ? `Now on file: ${fresh.join(", ")}.` : "";
}

function turnsFor(v, last, readOnly) {
  const parts = [];
  let say = "";
  if (v.kind === "start" && store.caseId === "demo") {
    parts.push(`<div class="turn user"><div class="bubble"><p>Load the demo case</p><div class="bchips">${docChips(v)}</div></div></div>`);
    say = `Loaded the demo case: ${plural(v.docIds.length, "report", "reports")}, read in this browser.`;
  } else if (v.kind === "start" || v.kind === "files") {
    parts.push(`<div class="turn user"><div class="bubble"><div class="bchips">${docChips(v)}</div></div></div>`);
    const fresh = v.docIds.slice(v.parent ? getVersion(store, v.parent).docIds.length : 0);
    const scans = fresh.filter((id) => store.docs[id] && store.docs[id].kind === "scan").length;
    const read = fresh.length - scans;
    // Scan images are listed, never opened, so they are not counted as read.
    const what = [read ? `Read ${plural(read, "new file", "new files")}` : "", scans ? `${read ? "listed" : "Listed"} ${plural(scans, "scan", "scans")}` : ""].filter(Boolean).join(" and ");
    say = `${what || "Read 0 new files"} in this browser. Nothing was uploaded.`;
  } else if (v.kind === "whatif") {
    parts.push(`<div class="turn user"><div class="bubble"><p>${esc(v.label)}</p></div></div>`);
    say = "Re-ran the analysis with that one change.";
  } else if (v.kind === "restore") {
    parts.push(`<p class="sysnote">${ic("ret")}<span>${esc(v.change || v.label)}</span></p>`);
    say = `This is the case as it stood in ${v.restoredFrom}.`;
  }
  const delta = v.kind === "files" || v.kind === "start" ? deltaLine(v) : "";
  const sk = (v.kind === "files" || v.kind === "start") && Array.isArray(v.skipped) ? v.skipped : [];
  const notRead = sk.length ? `<p class="say">Not read: ${esc(plural(sk.length, "file", "files"))}.</p><ul class="rd-list">${sk.map((s) => rdRow(s.name, s)).join("")}</ul>` : "";
  let card = "";
  try {
    const { op } = analysisFor(v.id);
    card = renderCard(v, op, last, readOnly);
  } catch {
    card = `<p class="op-error">This one-pager could not be built from the reports in ${esc(v.id)}.</p>`;
  }
  let chips = "";
  if (last && !readOnly) chips = chipsBlock(v);
  parts.push(`<div class="turn assistant" data-version="${esc(v.id)}"><p class="kicker">Second Look</p>${say ? `<p class="say">${esc(say)}</p>` : ""}${delta ? `<p class="delta">${esc(delta)}</p>` : ""}${notRead}${card}${chips}</div>`);
  return parts.join("");
}

function chipsBlock(v) {
  let list = [];
  try { list = suggest(analysisFor(v.id).bundle.result.profile, rows, 4); } catch { list = []; }
  const has = docsOf(v).some((d) => d.name === SAMPLE_NAME);
  const wi = list.length ? `<p class="chips-label" id="wi-label">Explore a what-if:</p><div class="chip-row" role="group" aria-labelledby="wi-label">${list.map((w) => `<button type="button" class="whatif-chip" data-whatif="${esc(w.id)}" data-fk="w:${esc(w.id)}">${ic("branch")}<span>${esc(w.label)}</span></button>`).join("")}</div>` : "";
  const sm = has ? "" : `<div class="chip-row"><button type="button" id="sample-mri" class="sample-chip" data-fk="sample-mri">${ic("clip")}<span>Add a sample MRI report (synthetic)</span></button></div>`;
  return `<div class="followups">${wi}${sm}</div>`;
}

function rowFor(entry) {
  if (entry.scan) return { chip: "Listed", tone: "good", detail: "Scan images are listed on the checklist, not read." };
  if (entry.dup) return { chip: "Already added", tone: "neutral", detail: "This file is already in this case, so it was not read again." };
  return rowText(entry);
}

function rdRow(name, t) {
  const g = LABELS.glyph[t.tone] || "";
  return `<li class="rd rd-${esc(t.tone)}"><span class="rd-g" aria-hidden="true">${esc(g)}</span><span class="rd-name">${esc(name)}</span><span class="rd-chip">${esc(t.chip)}</span><span class="rd-detail">${esc(t.detail)}</span></li>`;
}

function readingTurn() {
  const r = ui.reading;
  if (!r) return "";
  const lines = r.items.map(({ name, entry }) => rdRow(name, rowFor(entry))).join("");
  const bubble = `<div class="turn user"><div class="bubble"><div class="bchips">${r.items.slice(0, 3).map((i) => chipHtml(i.name)).join("")}${r.items.length > 3 ? `<span class="fchip more">+${r.items.length - 3} more</span>` : ""}</div></div></div>`;
  return `${bubble}<div class="turn assistant reading"><p class="kicker">Second Look</p><ul class="rd-list">${lines}</ul>${r.finished ? `<p class="say">${esc(r.summary)}</p>` : ""}</div>`;
}

function noticeTurns() {
  return ui.notices.map((n) => {
    const chips = n.chips ? `<div class="chip-row">${WHATIFS.map((w) => `<button type="button" class="whatif-chip" data-whatif="${esc(w.id)}">${ic("branch")}<span>${esc(w.label)}</span></button>`).join("")}</div>` : "";
    return `<div class="turn user"><div class="bubble"><p>${esc(n.user)}</p></div></div><div class="turn assistant"><p class="kicker">Second Look</p><p class="say">${esc(n.reply)}</p>${chips}</div>`;
  }).join("");
}

function renderThread() {
  const thread = $("#thread");
  const empty = !store.versions.length && !ui.reading && !ui.notices.length;
  $("#empty").hidden = !empty;
  const fk = document.activeElement?.dataset?.fk;
  const keep = thread.scrollTop;
  let html = "";
  if (loadError) html += `<p class="op-error">${esc(loadError)}</p>`;
  if (store.versions.length) {
    const id = shownId();
    const path = pathTo(store, id);
    const ro = Boolean(ui.previewId);
    html += path.map((v, i) => turnsFor(v, i === path.length - 1, ro)).join("");
  }
  if (!ui.previewId) html += readingTurn() + noticeTurns();
  $("#turns").innerHTML = html;
  if (fk) { const el = document.querySelector(`[data-fk="${CSS.escape(fk)}"]`); if (el) el.focus({ preventScroll: true }); }
  if (ui.scroll === "turn") {
    const t = $$("#turns .turn.assistant[data-version] .onepager:not(.collapsed)").pop() || $$("#turns .turn.assistant[data-version]").pop();
    thread.scrollTop = t ? Math.max(0, thread.scrollTop + t.getBoundingClientRect().top - thread.getBoundingClientRect().top - 6) : 0;
    ui.scroll = null;
  } else if (ui.scroll === "bottom") {
    thread.scrollTop = thread.scrollHeight;
    ui.scroll = null;
  } else thread.scrollTop = keep;
}

function renderReadingOnly() {
  const el = $("#turns .turn.assistant.reading");
  if (!el || !ui.reading) return;
  const tmp = document.createElement("div");
  tmp.innerHTML = readingTurn();
  const fresh = tmp.querySelector(".turn.assistant.reading");
  if (fresh) el.replaceWith(fresh);
}

// ---------- the one-pager card ----------
function gradeChip(grade, label) {
  return `<span class="chip grade g-${esc(grade)}">${ic(GRADE_ICON[grade] || "circle")}<span>${esc(label || grade)}</span></span>`;
}
const leadSplit = (s) => {
  const m = String(s || "").match(/^([A-Za-z ]{3,22}:)\s*(.*)$/s);
  return m ? `<strong>${esc(m[1])}</strong> ${esc(m[2])}` : esc(s);
};

function isExpanded(id, last) {
  return ui.opened.has(id) ? ui.opened.get(id) : last;
}

function renderCard(v, op, last, readOnly) {
  const when = timeLabel(v.at);
  const expanded = isExpanded(v.id, last);
  if (!expanded) {
    return `<article class="onepager collapsed" data-version="${esc(v.id)}"><p class="op-line"><span class="op-vid">${esc(v.id)}</span><span class="op-lh">${esc(op.bottom.headline)}</span><button type="button" class="op-open" data-act="op-open" data-version="${esc(v.id)}" data-fk="open:${esc(v.id)}">Open</button></p></article>`;
  }
  const b = op.bottom;
  const bottom = `<section class="op-bottom" aria-label="Bottom line"><p class="op-headline">${esc(b.headline)}</p><p>${leadSplit(b.why)}</p>${b.next ? `<p class="op-next">${ic("clock")}<span>${leadSplit(b.next)}</span></p>` : ""}${b.gap ? `<p>${leadSplit(b.gap)}</p>` : ""}<p class="op-conf">${esc(b.confidence)}</p></section>`;
  let changes = "";
  if (op.changes) {
    const c = op.changes;
    const list = (label, arr) => (arr && arr.length ? `<p><strong>${label}</strong> ${arr.map((x) => esc(x.title)).join("; ")}</p>` : "");
    const wi = c.whatifs && c.whatifs.length ? ` Tested: ${esc(c.whatifs.join(", "))}.` : "";
    const detail = list("Now applies:", c.nowApplies) + list("No longer applies:", c.noLonger) + list("Now waits on a test or fact:", c.nowUndecided) + list("Now decided:", c.decided)
      + (c.dxChanged ? `<p><strong>Diagnosis:</strong> ${esc(c.dxFrom)} to ${esc(c.dxTo)}</p>` : "");
    changes = `<div class="op-changes"><p><strong>What changed from ${esc(v.parent)}:</strong> ${esc(c.sentence)}${wi}</p>${detail ? `<details><summary>Which findings</summary>${detail}</details>` : ""}</div>`;
  }
  const findings = `<section class="op-sec op-findings" aria-labelledby="f-${v.id}"><h3 id="f-${v.id}" class="op-h">Symptoms and findings</h3>${op.findings.length ? `<ul>${op.findings.map((f, i) => findingRow(v, f, i)).join("")}</ul>` : `<p class="muted">Nothing in the reports names a symptom or a marker yet.</p>`}</section>`;
  const consider = `<section class="op-sec op-consider" aria-labelledby="c-${v.id}"><h3 id="c-${v.id}" class="op-h">Things to consider</h3>${op.consider.length ? `<ul>${op.consider.map((c) => `<li>${considerTitle(c)}<span class="c-claim" title="${esc(c.claim)}">${esc(c.claim)}</span><span class="c-tags">${gradeChip(c.grade, c.gradeLabel)}${c.time_sensitive ? `<span class="chip warn" title="${esc(c.time_sensitive)}">${ic("clock")}<span>Time-sensitive</span></span>` : ""}</span></li>`).join("")}</ul>` : `<p class="muted">No finding applies yet.</p>`}</section>`;
  const gaps = `<section class="op-sec op-gaps" aria-labelledby="g-${v.id}"><h3 id="g-${v.id}" class="op-h">What the reports did not consider</h3>${op.notConsidered.length ? `<ul>${op.notConsidered.map((g) => `<li><span class="g-head"><strong>${esc(g.name)}</strong><span class="tag">${g.kind === "test" ? "Test not done" : "Fact not known"}</span></span>${g.detail ? `<span class="g-detail" title="${esc(g.detail)}">${esc(g.detail)}</span>` : ""}</li>`).join("")}</ul>` : `<p class="muted">Nothing outstanding.</p>`}</section>`;
  const qs = `<section class="op-sec op-questions" aria-labelledby="q-${v.id}"><h3 id="q-${v.id}" class="op-h">Questions for the next visit</h3>${op.questions.length ? `<ol>${op.questions.map((q) => `<li>${esc(q.q)}</li>`).join("")}</ol>` : `<p class="muted">No questions yet.</p>`}</section>`;
  return `<article class="onepager" data-version="${esc(v.id)}">
    <header class="op-head"><p class="op-kicker">One-pager &middot; ${esc(v.id)} &middot; ${esc(when)}</p><div class="op-actions"><button type="button" class="op-btn" data-act="op-copy" data-version="${esc(v.id)}" data-fk="copy:${esc(v.id)}">${ic("copy")}<span>Copy</span></button><button type="button" class="op-btn" data-act="op-collapse" data-version="${esc(v.id)}" data-fk="collapse:${esc(v.id)}" aria-expanded="true"><span>Collapse</span></button></div></header>
    ${bottom}${changes}
    <div class="op-grid"><div class="op-col">${findings}${consider}</div><div class="op-col">${gaps}${qs}</div></div>
    ${workBlock(v, op)}
    ${litFooter(v, readOnly)}
  </article>`;
}

function findingRow(v, f, i) {
  const src = f.line ? sourceDocFor(v, f.line) : null;
  if (!src) return `<li title="${esc(f.text + " (" + f.source + ")")}">${esc(f.text)}<span class="src">${esc(f.source)}</span></li>`;
  return `<li class="f-row"><button type="button" class="f-open" data-act="src-open" data-version="${esc(v.id)}" data-idx="${i}" data-fk="src:${esc(v.id)}:${i}" title="${esc("Open " + src.doc.name + " at this line")}"><span class="f-text">${esc(f.text)}<span class="src">${esc(f.source)}</span></span>${ic("doc")}<span class="sr-only">, open the report at this line</span></button></li>`;
}

function considerTitle(c) {
  const u = safeUrl(c.url);
  if (!u) return `<span class="c-title" title="${esc(c.title)}">${esc(c.title)}</span>`;
  return `<a class="c-title" href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="${esc(c.title + ". Source: " + (c.cite || u))}">${esc(c.title)}<span class="sr-only"> (opens the source in a new tab)</span></a>`;
}

function openSource(btn) {
  const v = getVersion(store, btn.dataset.version);
  if (!v) return;
  const f = analysisFor(v.id).op.findings[Number(btn.dataset.idx)];
  const src = f && f.line ? sourceDocFor(v, f.line) : null;
  if (!src) return;
  $("#src-title").textContent = src.doc.name;
  $("#src-sub").textContent = `${f.text}. The highlighted line is where this finding came from. The report stays in this browser.`;
  $("#src-body").innerHTML = src.lines.map((l, i) => `<p class="src-line">${i === src.index ? `<mark id="src-hit">${esc(l)}</mark>` : esc(l) || "&nbsp;"}</p>`).join("");
  ui.srcOpener = btn.dataset.fk || null;
  $("#src-dialog").showModal();
  $("#src-hit")?.scrollIntoView({ block: "center" });
}

function workBlock(v, op) {
  const ev = op.evidence.map((e) => `<li class="ev"><p class="ev-t"><strong>${esc(e.title)}</strong> ${gradeChip(e.grade, e.gradeLabel)}</p>${e.quote ? `<blockquote>${esc(e.quote)}</blockquote>` : ""}<p class="ev-c">${safeUrl(e.url) ? `<a href="${esc(safeUrl(e.url))}" target="_blank" rel="noopener noreferrer">${esc(e.cite || e.url)}</a>` : esc(e.cite)}</p></li>`).join("");
  const c = op.counts;
  const counts = `<p class="muted">${plural(c.applies, "finding applies", "findings apply")}, ${plural(c.undecided, "waits", "wait")} on a test or a fact, and ${c.notApplicable} do not apply, out of ${c.total} in the evidence table.</p>`;
  let cons = "";
  if (consensus) {
    let items = [];
    try { items = consensusFor(analysisFor(v.id).bundle.result.profile, consensus, 6); } catch { items = []; }
    if (items.length) {
      cons = `<h4>Consensus on the open questions</h4>${items.map((it) => `<div class="cons"><p><strong>${esc(it.question)}</strong></p><ul>${(it.papers || []).map((p) => `<li>${safeUrl(p.url) ? `<a href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>` : esc(p.title)} <span class="muted">${esc([p.journal, p.year].filter(Boolean).join(", "))}</span>${p.takeaway ? `<br><span class="take">${esc(p.takeaway)}</span>` : ""}</li>`).join("")}</ul></div>`).join("")}<p class="muted">${esc(consensus.source || "")}${consensus.retrieved ? `, retrieved ${esc(consensus.retrieved)}` : ""}.</p>`;
    }
  }
  return `<details class="op-work" data-version="${esc(v.id)}"${ui.workOpen.has(v.id) ? " open" : ""}><summary>Show the work</summary><div class="work-body">${counts}<h4>Evidence behind this page</h4>${ev ? `<ul class="ev-list">${ev}</ul>` : `<p class="muted">No evidence rows apply yet.</p>`}${cons}${litResults(v)}</div></details>`;
}

function litResults(v) {
  const l = v.lit;
  if (!l) return "";
  const link = (u, t) => (safeUrl(u) ? `<a href="${esc(safeUrl(u))}" target="_blank" rel="noopener noreferrer">${esc(t)}</a>` : esc(t));
  const papers = (l.papers || []).slice(0, 5).map((p) => `<li>${link(p.url, p.title)} <span class="muted">${esc([p.journal, p.year].filter(Boolean).join(", "))}</span></li>`).join("");
  const trials = (l.trials || []).slice(0, 5).map((t) => `<li>${link(t.url, t.title)} <span class="muted">${esc([t.nct, (t.phases || []).join("/"), (t.countries || []).slice(0, 3).join(", ")].filter(Boolean).join(" | "))}</span></li>`).join("");
  const errs = (l.errors || []).length ? `<p class="op-error">Part of the search failed: ${esc((l.errors || []).map(String).join("; "))}</p>` : "";
  return `<h4>Literature search</h4><p class="muted">Searched for: <code>${esc(l.sent)}</code></p>${errs}<p><strong>Recent papers (Europe PMC)</strong></p>${papers ? `<ul>${papers}</ul>` : `<p class="muted">None returned.</p>`}<p><strong>Recruiting trials (ClinicalTrials.gov)</strong></p>${trials ? `<ul>${trials}</ul>` : `<p class="muted">None returned.</p>`}`;
}

function litFooter(v, readOnly) {
  if (readOnly) return "";
  if (v.lit) return `<footer class="op-foot"><p class="muted">${ic("search")}<span>Literature searched for this version. See Show the work.</span></p></footer>`;
  const st = ui.lit.get(v.id);
  let body;
  if (!st) body = `<button type="button" class="lit-btn" data-version="${esc(v.id)}" data-fk="lit:${esc(v.id)}">${ic("search")}<span>Search the literature for this version</span></button>`;
  else if (st.stage === "confirm") body = `<div class="lit-confirm"><p>Query: <code>${esc(st.query)}</code></p><p class="muted">Sends only these words to Europe PMC and ClinicalTrials.gov.</p><p><button type="button" class="lit-go btn-primary" data-version="${esc(v.id)}" data-fk="litgo:${esc(v.id)}">Search</button> <button type="button" class="lit-cancel btn-ghost" data-version="${esc(v.id)}" data-fk="litno:${esc(v.id)}">Cancel</button></p></div>`;
  else if (st.stage === "loading") body = `<p class="muted">${ic("search")}<span>Searching</span></p>`;
  else body = `<p class="op-error">The search could not run. Check the connection and try again.</p><button type="button" class="lit-btn" data-version="${esc(v.id)}" data-fk="lit:${esc(v.id)}">${ic("search")}<span>Search the literature for this version</span></button>`;
  return `<footer class="op-foot">${body}</footer>`;
}

async function runLiterature(id) {
  const st = ui.lit.get(id);
  const v = getVersion(store, id);
  if (!st || !v) return;
  ui.lit.set(id, { stage: "loading", query: st.query });
  renderThread();
  live("Searching the literature");
  try {
    const res = await search(st.query);
    v.lit = { sent: res.sent, papers: res.papers || [], trials: res.trials || [], errors: (res.errors || []).map(String) };
    ui.lit.delete(id);
    ui.workOpen.add(id);
    save();
    live(`Literature results added to ${id}`);
  } catch {
    ui.lit.set(id, { stage: "error", query: st.query });
  }
  renderThread();
}

// ---------- history and breadcrumb ----------
function renderHistory() {
  const groups = groupByDay(store.versions);
  const cur = store.current;
  const sel = shownId();
  $("#history-count").textContent = plural(store.versions.length, "version", "versions");
  const fk = document.activeElement?.dataset?.fk;
  $("#history").innerHTML = store.versions.length
    ? groups.map((g) => `<section class="h-day"><h3>${esc(g.day)}</h3><ul>${g.items.map((v) => `<li><button type="button" class="hrow${v.id === sel ? " sel" : ""}" data-id="${esc(v.id)}" data-fk="h:${esc(v.id)}"${v.id === cur ? ' aria-current="true"' : ""}><span class="h-time">${esc(timeLabel(v.at))}</span><span class="h-id">${esc(v.id)}</span><span class="h-main"><span class="h-label">${ic(KIND_ICON[v.kind] || "dot")}<span>${esc(v.label)}</span></span>${v.change ? `<span class="h-change">${esc(v.change)}</span>` : ""}</span>${v.id === cur ? '<span class="pill">Current</span>' : ""}</button></li>`).join("")}</ul></section>`).join("")
    : `<p class="muted pad">Every version of this case will be listed here. Nothing is ever deleted.</p>`;
  if (fk) { const el = document.querySelector(`[data-fk="${CSS.escape(fk)}"]`); if (el) el.focus({ preventScroll: true }); }
}

function renderCrumbs() {
  const id = shownId();
  if (!id) { $("#crumbs").innerHTML = ""; return; }
  $("#crumbs").innerHTML = pathTo(store, id).map((v, i, a) => `<button type="button" class="crumb${v.id === id ? " here" : ""}" data-id="${esc(v.id)}" ${v.id === id ? 'aria-current="location"' : ""}>${esc(v.id)}</button>${i < a.length - 1 ? '<span class="crumb-sep" aria-hidden="true">/</span>' : ""}`).join("");
}

// ---------- the tree ----------
let L = null; // last layout

function renderTree() {
  const tree = $("#tree");
  const stage = $("#stage");
  const hadFocus = tree.contains(document.activeElement);
  if (!store.versions.length) {
    stage.innerHTML = "";
    stage.style.width = "0px";
    stage.style.height = "0px";
    tree.setAttribute("data-empty", "true");
    $("#tree").dataset.hint = "The tree starts with your first files.";
    return;
  }
  tree.removeAttribute("data-empty");
  L = layout(store);
  const sel = shownId();
  const onPath = new Set(pathTo(store, sel).map((v) => v.id));
  const sub = new Set();
  (function walk(id) { sub.add(id); children(store, id).forEach((c) => walk(c.id)); })(sel);
  const W = L.width + PAD * 2;
  const H = L.height + PAD * 2;
  stage.style.width = W + "px";
  stage.style.height = H + "px";
  const pos = new Map(L.nodes.map((n) => [n.id, n]));
  const edges = L.edges.map((e) => {
    const a = pos.get(e.from), b = pos.get(e.to);
    const x1 = a.x + NODE_W + PAD, y1 = a.y + NODE_H / 2 + PAD, x2 = b.x + PAD, y2 = b.y + NODE_H / 2 + PAD;
    const mx = (x1 + x2) / 2;
    const on = onPath.has(e.from) && onPath.has(e.to);
    const dim = ui.focusBranch && !(on || (sub.has(e.from) && sub.has(e.to)));
    return `<path class="edge${on ? " on" : ""}${dim ? " dim" : ""}" d="M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}"/>`;
  }).join("");
  const focusId = ui.treeFocus && pos.has(ui.treeFocus) ? ui.treeFocus : sel;
  const nodes = L.nodes.map((n) => {
    const v = getVersion(store, n.id);
    const isCur = n.id === store.current;
    const isNew = !ui.seenNodes.has(n.id);
    const dim = ui.focusBranch && !(onPath.has(n.id) || sub.has(n.id));
    const cls = ["tnode", isCur ? "cur" : "", onPath.has(n.id) ? "path" : "", n.id === sel ? "sel" : "", dim ? "dim" : "", isNew ? "new" : ""].filter(Boolean).join(" ");
    return `<button type="button" role="treeitem" class="${cls}" data-id="${esc(n.id)}" data-fk="t:${esc(n.id)}" aria-level="${n.depth + 1}" aria-selected="${n.id === sel}"${isCur ? ' aria-current="true"' : ""} tabindex="${n.id === focusId ? 0 : -1}" style="left:${n.x + PAD}px;top:${n.y + PAD}px" aria-label="${esc(`${v.id}, ${timeLabel(v.at)}, ${v.label}${isCur ? ", current version" : ""}`)}"><span class="tn-meta">${ic(KIND_ICON[v.kind] || "dot")}<span>${esc(v.id)} &middot; ${esc(timeLabel(v.at))}</span></span><span class="tn-label">${esc(v.label)}</span></button>`;
  }).join("");
  stage.innerHTML = `<svg class="edges" width="${W}" height="${H}" aria-hidden="true">${edges}</svg>${nodes}`;
  L.nodes.forEach((n) => ui.seenNodes.add(n.id));
  if (ui.view.auto) fitTree(); else applyView();
  ensureVisible(sel === store.current ? store.current : sel);
  if (hadFocus) $(`.tnode[data-id="${CSS.escape(focusId)}"]`)?.focus({ preventScroll: true });
  $("#tree-focus").setAttribute("aria-pressed", String(ui.focusBranch));
}

function applyView() {
  const { s, tx, ty } = ui.view;
  const stage = $("#stage");
  stage.style.transform = `translate(${tx}px, ${ty}px) scale(${s})`;
  stage.classList.toggle("compact", s < 0.6);
}

function fitTree() {
  const tree = $("#tree");
  const W = tree.clientWidth, H = tree.clientHeight;
  const sw = parseFloat($("#stage").style.width) || 0, sh = parseFloat($("#stage").style.height) || 0;
  if (W < 60 || H < 60 || !sw) { applyView(); return; }
  const s = Math.max(0.4, Math.min(1, (W - 8) / sw, (H - 8) / sh));
  ui.view.s = s;
  ui.view.tx = Math.max(4, (W - sw * s) / 2);
  ui.view.ty = Math.max(4, (H - sh * s) / 2);
  applyView();
}

function ensureVisible(id) {
  if (!L) return;
  const n = L.nodes.find((x) => x.id === id);
  const tree = $("#tree");
  if (!n || tree.clientWidth < 60) return;
  const { s } = ui.view;
  const W = tree.clientWidth, H = tree.clientHeight;
  const x0 = (n.x + PAD) * s + ui.view.tx, y0 = (n.y + PAD) * s + ui.view.ty;
  const w = NODE_W * s, h = NODE_H * s;
  let { tx, ty } = ui.view;
  if (x0 < 8) tx += 8 - x0; else if (x0 + w > W - 8) tx -= x0 + w - (W - 8);
  if (y0 < 8) ty += 8 - y0; else if (y0 + h > H - 8) ty -= y0 + h - (H - 8);
  if (tx !== ui.view.tx || ty !== ui.view.ty) { ui.view.tx = tx; ui.view.ty = ty; applyView(); }
}

function zoomAt(factor, cx, cy) {
  const tree = $("#tree");
  const v = ui.view;
  const ns = Math.max(0.4, Math.min(2, v.s * factor));
  if (cx == null) { cx = tree.clientWidth / 2; cy = tree.clientHeight / 2; }
  const k = ns / v.s;
  v.tx = cx - (cx - v.tx) * k;
  v.ty = cy - (cy - v.ty) * k;
  v.s = ns;
  v.auto = false;
  applyView();
}

function treeNav(key, fromId) {
  if (!L) return null;
  const pos = new Map(L.nodes.map((n) => [n.id, n]));
  const cur = pos.get(fromId);
  if (!cur) return null;
  const v = getVersion(store, fromId);
  if (key === "ArrowRight") return children(store, fromId)[0]?.id || null;
  if (key === "ArrowLeft") return v.parent || null;
  if (key === "Home") return store.versions[0].id;
  if (key === "End") return store.current;
  if (key === "ArrowDown" || key === "ArrowUp") {
    const same = L.nodes.filter((n) => n.depth === cur.depth).sort((a, b) => a.y - b.y);
    const i = same.findIndex((n) => n.id === fromId);
    const j = key === "ArrowDown" ? i + 1 : i - 1;
    return same[j]?.id || null;
  }
  return null;
}

// ---------- banner, composer, tabs ----------
function renderBanner() {
  const b = $("#preview-banner");
  const id = ui.previewId;
  b.hidden = !id;
  if (!id) return;
  const v = getVersion(store, id);
  $("#preview-text").textContent = `Viewing ${id} from ${timeLabel(v.at)}. Read only: nothing has changed.`;
  $("#preview-exit").textContent = `Back to current (${store.current})`;
}

function renderComposer() {
  const ro = Boolean(ui.previewId);
  const input = $("#composer-input");
  input.disabled = ro;
  $("#composer-attach").disabled = ro;
  $("#composer-send").disabled = ro || busy || (!input.value.trim() && !ui.pending.length);
  $("#composer-hint").hidden = !ro;
  $("#composer").classList.toggle("ro", ro);
  $("#composer-chips").innerHTML = ui.pending.map((p, i) => `<span class="fchip">${ic("clip")}<span class="fchip-name">${esc(p.name)}</span><span class="fchip-size">${esc(p.kind === "scan" ? "scan" : formatSize(p.size))}</span><button type="button" class="fchip-x" data-act="rm-pending" data-i="${i}" aria-label="${esc(LABELS.remove(p.name))}">${ic("x")}</button></span>`).join("");
}

function autosize() {
  const t = $("#composer-input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 140) + "px";
}

function renderTabs() {
  $$("#tabbar [role=tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.pane === document.body.dataset.pane)));
}

function render() {
  const fk = document.activeElement?.dataset?.fk;
  renderTop();
  renderRail();
  renderBanner();
  renderThread();
  renderComposer();
  renderCrumbs();
  renderTree();
  renderHistory();
  if (fk && !document.activeElement?.dataset?.fk) { const el = document.querySelector(`[data-fk="${CSS.escape(fk)}"]`); if (el) el.focus({ preventScroll: true }); }
}

// ---------- events ----------
function openPicker(auto) {
  ui.autoSend = Boolean(auto);
  $("#composer-files").click();
}

document.addEventListener("click", (ev) => {
  const t = ev.target instanceof Element ? ev.target : null;
  if (!t) return;
  const hit = (sel) => t.closest(sel);
  let el;
  if ((el = hit("#start-demo"))) return loadDemo();
  if ((el = hit("[data-act=src-open]"))) return openSource(el);
  if ((el = hit("#src-close"))) return $("#src-dialog").close();
  if ((el = hit("#start-attach")) || (el = hit("#composer-attach"))) return openPicker(false);
  if ((el = hit("#new-case"))) { ui.confirmClear = true; renderTop(); $("[data-act=clear-no]")?.focus(); return; }
  if ((el = hit("[data-act=clear-no]"))) { ui.confirmClear = false; renderTop(); $("#new-case")?.focus(); return; }
  if ((el = hit("[data-act=clear-yes]"))) { clearCase(); return; }
  if ((el = hit("#preview-continue"))) return continueFrom(ui.previewId);
  if ((el = hit("#preview-exit"))) return exitPreview();
  if ((el = hit("#toast-undo"))) { const f = $("#toast")._undo; if (f) f(); return; }
  if ((el = hit("#toast-close"))) return hideToast();
  if ((el = hit("#tree-zoom-in"))) return zoomAt(1.25);
  if ((el = hit("#tree-zoom-out"))) return zoomAt(0.8);
  if ((el = hit("#tree-fit"))) { ui.view.auto = true; fitTree(); return; }
  if ((el = hit("#tree-focus"))) { ui.focusBranch = !ui.focusBranch; renderTree(); return; }
  if ((el = hit("#drawer-toggle"))) { toggleDrawer(); return; }
  if ((el = hit("#tabbar [data-pane]"))) { setPane(el.dataset.pane); return; }
  if ((el = hit(".whatif-chip"))) { const w = WHATIFS.find((x) => x.id === el.dataset.whatif); if (w && !ui.previewId) applyWhatifs([w]); return; }
  if ((el = hit("#sample-mri"))) return addSample();
  if ((el = hit(".tnode"))) { ui.treeFocus = el.dataset.id; return preview(el.dataset.id); }
  if ((el = hit(".hrow"))) { ui.treeFocus = el.dataset.id; return preview(el.dataset.id); }
  if ((el = hit(".crumb"))) return preview(el.dataset.id);
  if ((el = hit("[data-act=cl-add]"))) return openPicker(true);
  if ((el = hit("[data-act=cl-nn]"))) {
    const k = el.dataset.key;
    const i = store.notNeeded.indexOf(k);
    if (i >= 0) store.notNeeded.splice(i, 1); else store.notNeeded.push(k);
    save();
    renderRail();
    return;
  }
  if ((el = hit("[data-act=rm-pending]"))) { ui.pending.splice(Number(el.dataset.i), 1); renderComposer(); $("#composer-input").focus(); return; }
  if ((el = hit("[data-act=op-open]"))) { ui.opened.set(el.dataset.version, true); renderThread(); return; }
  if ((el = hit("[data-act=op-collapse]"))) { ui.opened.set(el.dataset.version, false); renderThread(); return; }
  if ((el = hit("[data-act=op-copy]"))) return copyOnePager(el);
  if ((el = hit(".lit-btn"))) {
    const id = el.dataset.version;
    const profile = analysisFor(id).bundle.result.profile;
    ui.lit.set(id, { stage: "confirm", query: buildQuery(profile) });
    renderThread();
    document.querySelector(`[data-fk="litgo:${id}"]`)?.focus({ preventScroll: true });
    return;
  }
  if ((el = hit(".lit-cancel"))) { ui.lit.delete(el.dataset.version); renderThread(); return; }
  if ((el = hit(".lit-go"))) return runLiterature(el.dataset.version);
});

function copyOnePager(btn) {
  const id = btn.dataset.version;
  const v = getVersion(store, id);
  const label = btn.querySelector("span");
  try {
    const text = plainText(analysisFor(id).op, { version: id, time: timeLabel(v.at) });
    navigator.clipboard.writeText(text).then(() => {
      label.textContent = "Copied";
      live("One-pager copied");
      setTimeout(() => { label.textContent = "Copy"; }, 2000);
    }, () => live("Could not copy. Select the text and copy it by hand."));
  } catch {
    live("Could not copy. Select the text and copy it by hand.");
  }
}

async function addSample() {
  if (busy || ui.previewId) return;
  const cur = store.current ? getVersion(store, store.current) : null;
  if (!cur || docsOf(cur).some((d) => d.name === SAMPLE_NAME)) return;
  busy = true;
  try {
    const res = await fetch("samples/SYNTHETIC-mri-brain-report.txt");
    if (!res.ok) throw new Error("sample");
    const text = await res.text();
    const id = putDoc({ name: SAMPLE_NAME, kind: "text", size: text.length, text });
    const v = addDocsVersion([id], [SAMPLE_NAME]);
    afterNewVersion(v, `Added the sample MRI report. ${v.id} created.`);
  } catch {
    live("The sample report could not be loaded.");
  } finally {
    busy = false;
  }
}

function clearCase() {
  try { localStorage.removeItem(STORAGE_KEY); } catch { /* nothing to clear */ }
  store = createStore("new");
  cache.clear();
  Object.assign(ui, { previewId: null, pending: [], reading: null, notices: [], treeFocus: null, confirmClear: false, scroll: null, focusBranch: false });
  ui.opened.clear(); ui.workOpen.clear(); ui.lit.clear(); ui.seenNodes.clear();
  ui.view = { s: 1, tx: PAD, ty: PAD, auto: true };
  hideToast();
  render();
  live("Case cleared from this browser.");
  $("#start-demo")?.focus();
}

// composer
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
$("#composer-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
$("#composer-input").addEventListener("input", () => { autosize(); renderComposer(); });
$("#composer-files").addEventListener("change", (e) => {
  const files = [...e.target.files];
  e.target.value = "";
  if (!files.length || ui.previewId) return;
  addPending(files);
  if (ui.autoSend) { ui.autoSend = false; send(); }
});

// drag and drop
let dragDepth = 0;
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
window.addEventListener("dragenter", (e) => { if (!hasFiles(e) || ui.previewId) return; e.preventDefault(); dragDepth++; $("#drop-overlay").hidden = false; });
window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("dragleave", (e) => { if (!hasFiles(e)) return; dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("#drop-overlay").hidden = true; });
window.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  dragDepth = 0;
  $("#drop-overlay").hidden = true;
  if (!ui.previewId) addPending([...e.dataTransfer.files]);
});

// details toggles remember themselves
$("#turns").addEventListener("toggle", (e) => {
  const d = e.target;
  if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("op-work")) return;
  if (d.open) ui.workOpen.add(d.dataset.version); else ui.workOpen.delete(d.dataset.version);
}, true);

// history hover highlights the node
function hl(e, on) {
  const row = e.target instanceof Element ? e.target.closest(".hrow") : null;
  if (!row) return;
  $(`.tnode[data-id="${CSS.escape(row.dataset.id)}"]`)?.classList.toggle("hl", on);
}
$("#history").addEventListener("mouseover", (e) => hl(e, true));
$("#history").addEventListener("mouseout", (e) => hl(e, false));
$("#history").addEventListener("focusin", (e) => hl(e, true));
$("#history").addEventListener("focusout", (e) => hl(e, false));

// tree keys, wheel and drag
$("#tree").addEventListener("keydown", (e) => {
  const node = e.target instanceof Element ? e.target.closest(".tnode") : null;
  if (e.key === "+" || e.key === "=") { e.preventDefault(); return zoomAt(1.25); }
  if (e.key === "-" || e.key === "_") { e.preventDefault(); return zoomAt(0.8); }
  if (e.key === "0") { e.preventDefault(); ui.view.auto = true; return fitTree(); }
  if (!node) return;
  const id = node.dataset.id;
  if (e.key === "Enter") { e.preventDefault(); return continueFrom(id); }
  const next = treeNav(e.key, id);
  if (["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
    e.preventDefault();
    if (next) {
      ui.treeFocus = next;
      $$("#tree .tnode").forEach((n) => { n.tabIndex = n.dataset.id === next ? 0 : -1; });
      const target = $(`#tree .tnode[data-id="${CSS.escape(next)}"]`);
      target?.focus();
      ensureVisible(next);
    }
  }
});
$("#tree").addEventListener("wheel", (e) => {
  e.preventDefault();
  if (e.ctrlKey || e.metaKey) {
    const r = $("#tree").getBoundingClientRect();
    zoomAt(e.deltaY < 0 ? 1.1 : 1 / 1.1, e.clientX - r.left, e.clientY - r.top);
  } else {
    ui.view.tx -= e.deltaX; ui.view.ty -= e.deltaY; ui.view.auto = false; applyView();
  }
}, { passive: false });
{
  let drag = null;
  const tree = $("#tree");
  tree.addEventListener("pointerdown", (e) => {
    if (e.target instanceof Element && e.target.closest(".tnode")) return;
    drag = { x: e.clientX, y: e.clientY, tx: ui.view.tx, ty: ui.view.ty };
    tree.setPointerCapture(e.pointerId);
    tree.classList.add("panning");
  });
  tree.addEventListener("pointermove", (e) => {
    if (!drag) return;
    ui.view.tx = drag.tx + e.clientX - drag.x;
    ui.view.ty = drag.ty + e.clientY - drag.y;
    ui.view.auto = false;
    applyView();
  });
  const end = (e) => { if (!drag) return; drag = null; tree.classList.remove("panning"); try { tree.releasePointerCapture(e.pointerId); } catch { /* already released */ } };
  tree.addEventListener("pointerup", end);
  tree.addEventListener("pointercancel", end);
  if ("ResizeObserver" in window) new ResizeObserver(() => { if (ui.view.auto) fitTree(); }).observe(tree);
}

// panes, drawer, escape
function setPane(p) {
  document.body.dataset.pane = p;
  renderTabs();
  if (p === "tree") requestAnimationFrame(() => { if (ui.view.auto) fitTree(); });
}
function toggleDrawer(force) {
  const open = force === undefined ? !document.body.classList.contains("drawer-open") : force;
  document.body.classList.toggle("drawer-open", open);
  $("#drawer-toggle").setAttribute("aria-expanded", String(open));
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (document.querySelector("dialog[open]")) return; // the popup closes itself; Esc must not also leave preview
  if (ui.confirmClear) { ui.confirmClear = false; renderTop(); return; }
  if (ui.previewId) { exitPreview(); return; }
  if (document.body.classList.contains("drawer-open")) toggleDrawer(false);
});

const srcDlg = $("#src-dialog");
srcDlg.addEventListener("click", (e) => { if (e.target === srcDlg) srcDlg.close(); });
srcDlg.addEventListener("close", () => {
  const k = ui.srcOpener;
  ui.srcOpener = null;
  if (k) document.querySelector(`[data-fk="${CSS.escape(k)}"]`)?.focus();
});
$("#tabbar").addEventListener("keydown", (e) => {
  if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
  const tabs = $$("#tabbar [role=tab]");
  const i = tabs.findIndex((t) => t.dataset.pane === document.body.dataset.pane);
  const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  setPane(n.dataset.pane);
  n.focus();
});

// ---------- start up ----------
async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url);
  return r.json();
}

async function init() {
  try {
    const [ev, c3] = await Promise.all([getJson("../second-look/data/evidence.json"), getJson("../second-look/data/case3.json")]);
    rows = ev.rows;
    delete c3.label; // never shown: the case is "Demo case"
    CASE = c3;
  } catch {
    loadError = "The evidence table could not be loaded, so nothing can be analyzed. Reload the page.";
  }
  let saved = null;
  try { saved = deserialize(localStorage.getItem(STORAGE_KEY)); } catch { saved = null; }
  if (saved && saved.versions.length && (saved.caseId !== "demo" || CASE)) {
    store = saved;
    ui.treeFocus = store.current;
    render();
    live(`Restored your case from this browser (${store.current})`);
  } else {
    render();
  }
  $("#start-demo").disabled = !CASE;
  getJson("data/consensus.json").then((j) => { consensus = j; if (store.versions.length) renderThread(); }, () => { consensus = null; });
}
init();
