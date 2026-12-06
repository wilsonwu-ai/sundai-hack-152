// Second Look MD one-pager: pure functions, no DOM, no network.
// analyze() runs the same pipeline as second-look/app.js (extract, evaluate, tests on file, tests not done, ask context).
// compose() turns that bundle into the answer-first one-pager: the answer, the findings behind it, what to consider,
// what the reports did not consider, and the questions to ask. Every number comes from the reports, the evidence rows
// or the engine's own counts. Nothing here reads or prints a patient name.
import { evaluate, questions, FIELDS, PROFILE_ORDER, GRADE_WEIGHT } from "../second-look/engine.js";
import { extractProfile } from "../second-look/extract.js";
import { testsOnFile, notDone, realResults } from "../second-look/pathology.js";
import { askContext, sheetItems, groupTitle } from "../second-look/asks.js";

export const GRADE_LABEL = {
  approved: "FDA approved", "rct-positive": "Randomized trial, positive", "rct-negative": "Randomized trial, negative",
  guideline: "Guideline", "early-phase": "Early-phase trial", "single-arm": "Single-arm trial", observational: "Observational study",
  registry: "Registry", review: "Review",
};

const gradeLabel = (g) => GRADE_LABEL[g] || String(g || "");
const w = (g) => GRADE_WEIGHT[g] ?? 1;
const short = (s, n = 140) => {
  const t = String(s ?? "").replace(/\s+/g, " ").trim();
  return t.length > n ? t.slice(0, n - 3).trimEnd() + "..." : t;
};
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const isUnknown = (v) => v === undefined || v === null || v === "" || v === "unknown";
// A row the one-pager may put forward: not a caution row and not a fringe topic.
const forwardable = (r) => r.realism !== "caution" && r.topic !== "fringe";

// ---------- analyze ----------
export function analyze({ docs, overrides = {}, caseData = null, rows }) {
  const text = (docs || []).map((d) => String(d.text ?? "")).join("\n\n");
  const x = extractProfile(text);
  const profile = { ...x.profile, ...(caseData?.overrides || {}), ...overrides };
  const result = evaluate(profile, rows);
  const onFile = testsOnFile(text, x.found, result.profile);
  const missing = notDone(result);
  const ctx = askContext({
    text, profile: result.profile, onFile, missing, diagnosis: result.diagnosis, caseData,
    changed: Object.keys(overrides), gaps: result.gaps.filter((g) => g.kind === "ask").map((g) => g.test),
  });
  return { text, found: x.found, conflicts: x.conflicts, result, onFile, missing, ctx, overrides };
}

// ---------- diff between two versions ----------
export function diffResults(prev, next) {
  const before = new Map(prev.rows.map((r) => [r.id, r]));
  const out = { dxChanged: false, dxFrom: prev.diagnosis.label, dxTo: next.diagnosis.label, nowApplies: [], noLonger: [], nowUndecided: [], decided: [] };
  out.dxChanged = out.dxFrom !== out.dxTo;
  for (const r of next.rows) {
    const p = before.get(r.id);
    if (!p || p.status === r.status) continue;
    const item = { id: r.id, title: r.title };
    if (r.status === "applies") out.nowApplies.push(item);
    if (p.status === "applies" && r.status !== "applies") out.noLonger.push(item);
    if (r.status === "undecided") out.nowUndecided.push(item);
    if (p.status === "undecided" && r.status !== "undecided") out.decided.push(item);
  }
  return out;
}

export function describeDiff(diff) {
  const a = diff.nowApplies.length, b = diff.noLonger.length;
  const parts = [];
  if (a) parts.push(`${plural(a, "finding", "findings")} now ${a === 1 ? "applies" : "apply"}`);
  if (b) parts.push(`${plural(b, "finding", "findings")} no longer ${b === 1 ? "applies" : "apply"}`);
  const u = diff.nowUndecided.length, d = diff.decided.length;
  const extra = [];
  if (u) extra.push(`${plural(u, "finding", "findings")} now ${u === 1 ? "waits" : "wait"} on a test or a fact`);
  if (d) extra.push(`${plural(d, "finding", "findings")} ${d === 1 ? "was" : "were"} settled`);
  const sentences = [];
  if (parts.length) sentences.push(parts.join(" and ") + ".");
  if (extra.length) sentences.push(extra.join(" and ").replace(/^./, (c) => c.toUpperCase()) + ".");
  if (diff.dxChanged) sentences.push(`The diagnosis changed from ${diff.dxFrom} to ${diff.dxTo}.`);
  else if (sentences.length) sentences.push("The diagnosis is unchanged.");
  if (!sentences.length) return "No finding changed.";
  return sentences.join(" ").replace(/^./, (c) => c.toUpperCase());
}

// ---------- compose ----------
const SYMPTOM = /seizure|headache|tremor|weakness|numbness|speech|vision|memory|confusion|nausea/i;
const NEGATED = /\b(no|not|denies|denied|without|negative|absent)\b/i;

function symptomFindings(bundle, caseData, max = 2) {
  const out = [];
  const tl = Array.isArray(caseData?.timeline) ? caseData.timeline : [];
  for (const e of tl) {
    if (out.length >= max) break;
    if (SYMPTOM.test(String(e.what || ""))) out.push({ text: short(e.what), source: `Case timeline, ${e.when}`, kind: "symptom", line: "" });
  }
  if (!out.length) {
    const seen = new Set();
    for (const line of String(bundle.text || "").split(/\n+/)) {
      for (const sent of line.split(/(?<=\.)\s+/)) {
        const m = sent.match(SYMPTOM);
        if (!m || NEGATED.test(sent) || seen.has(m[0].toLowerCase())) continue;
        seen.add(m[0].toLowerCase());
        out.push({ text: short(sent), source: "Reports", kind: "symptom", line: sent.trim() });
        if (out.length >= max) return out;
      }
    }
  }
  return out;
}

function valueText(f, v) {
  return FIELDS[f]?.number ? String(v) : String(v);
}

function markerFindings(bundle, caseData) {
  const p = bundle.result.profile;
  const over = bundle.overrides || {};
  const caseOver = caseData?.overrides || {};
  const mk = (f) => {
    const src = f in over ? "What-if" : f in caseOver ? "Case note" : bundle.found[f]?.line ? short(bundle.found[f].line) : "Derived from the other results";
    // line: the full report line behind a marker, so the page can open the report at that line. Empty for what-ifs and case notes.
    const line = f in over || f in caseOver ? "" : String(bundle.found[f]?.line || "");
    return { text: `${FIELDS[f].label}: ${valueText(f, p[f])}`, source: src, kind: f in over ? "whatif" : f in caseOver ? "case" : "marker", line };
  };
  const has = (f) => !isUnknown(p[f]);
  // Changed facts that are not in PROFILE_ORDER (where in treatment, age) matter as much as a marker, so they lead.
  const lead = [...new Set([...Object.keys(over), ...Object.keys(caseOver)])].filter((f) => FIELDS[f] && !PROFILE_ORDER.includes(f) && has(f));
  const markers = PROFILE_ORDER.filter(has);
  // A what-if marker goes first among markers.
  markers.sort((a, b) => (b in over) - (a in over));
  return [...lead, ...markers].map(mk);
}

function considerItems(result, max = 5) {
  return result.rows
    .map((r, i) => ({ r, i }))
    .filter(({ r }) => r.status === "applies" && forwardable(r))
    .sort((a, b) => (!!b.r.time_sensitive - !!a.r.time_sensitive) || (w(b.r.grade) - w(a.r.grade)) || (a.i - b.i))
    .slice(0, max)
    .map(({ r }) => ({
      id: r.id, title: r.title, claim: r.claim, grade: r.grade, gradeLabel: gradeLabel(r.grade),
      time_sensitive: r.time_sensitive || "", cite: r.source?.cite || "", url: r.source?.url || "",
    }));
}

function notConsideredItems(bundle, caseData, max = 6) {
  const tests = bundle.missing.filter((m) => m.weight > 0).map((m) => ({ name: m.name, detail: m.detail, kind: "test" }));
  let facts = [];
  if (Array.isArray(caseData?.unknown_notes) && caseData.unknown_notes.length) {
    facts = caseData.unknown_notes.map((n) => ({ name: String(n), detail: "Not in the reports.", kind: "fact" }));
  } else {
    facts = bundle.result.gaps.filter((g) => g.kind === "ask").map((g) => ({
      name: g.name, detail: g.rows.length ? `${plural(g.rows.length, "finding waits", "findings wait")} on this.` : "Not in the reports.", kind: "fact",
    }));
  }
  // Tests lead, but leave room for facts: at most 4 tests when facts exist.
  const keepTests = facts.length ? Math.min(tests.length, Math.max(max - facts.length, Math.min(4, max))) : max;
  const t = tests.slice(0, keepTests);
  return [...t, ...facts.slice(0, max - t.length)];
}

function evidenceItems(consider, bundle, max = 12) {
  const ids = [];
  const add = (id) => { if (id && !ids.includes(id)) ids.push(id); };
  consider.forEach((c) => add(c.id));
  bundle.missing.filter((m) => m.weight > 0).forEach((m) => m.rows.forEach(add));
  const byId = new Map(bundle.result.rows.map((r) => [r.id, r]));
  return ids
    .map((id) => byId.get(id))
    .filter((r) => r && forwardable(r))
    .slice(0, max)
    .map((r) => ({
      id: r.id, title: r.title, quote: r.quote || "", cite: r.source?.cite || "", url: r.source?.url || "",
      grade: r.grade, gradeLabel: gradeLabel(r.grade), status: r.status,
    }));
}

export function compose(bundle, { caseData = null, parent = null, whatifs = [], docCount = 0 } = {}) {
  const res = bundle.result;
  const dx = res.diagnosis;
  const rows = res.rows;
  const counts = {
    applies: rows.filter((r) => r.status === "applies").length,
    undecided: rows.filter((r) => r.status === "undecided").length,
    notApplicable: rows.filter((r) => r.status === "not-applicable").length,
    total: rows.length,
  };

  const consider = considerItems(res, 5);
  const urgent = consider.find((c) => c.time_sensitive);
  const top = bundle.missing.find((m) => m.weight > 0);
  const reasons = dx.reasons || [];
  const whyBase = reasons.length ? `Because: ${reasons.join("; ")}.` : "Because: no result on file decides it yet.";
  const nWait = top ? top.rows.length : 0;
  const results = realResults(bundle.onFile).length;

  const bottom = {
    headline: dx.label,
    why: dx.note ? `${whyBase} ${dx.note}` : whyBase,
    next: urgent ? `Act soon: ${urgent.time_sensitive}` : null,
    gap: top
      ? `Biggest gap: ${top.name}, ${nWait ? `which ${plural(nWait, "finding waits", "findings wait")} on.` : "which the diagnosis waits on."}`
      : null,
    confidence: `Read from ${plural(docCount, "report", "reports")}; ${plural(results, "test result", "test results")} on file; ${plural(counts.undecided, "finding waits", "findings wait")} on a test or a fact.`,
  };

  const findings = [...symptomFindings(bundle, caseData), ...markerFindings(bundle, caseData)].slice(0, 6);

  let qs = sheetItems(res.rows, bundle.ctx, 6).map((a) => ({ q: a.q, from: a.from || "", group: groupTitle(a.group, bundle.ctx), groupKey: a.group }));
  if (!qs.length) qs = questions(res, 6).map((q) => ({ q: q.text, from: "", group: "", groupKey: "" }));

  let changes = null;
  if (parent) {
    const diff = diffResults(parent.result, res);
    changes = { ...diff, sentence: describeDiff(diff), whatifs: (whatifs || []).map((x) => (typeof x === "string" ? x : x.label)) };
  }

  return {
    bottom,
    findings,
    consider,
    notConsidered: notConsideredItems(bundle, caseData, 6),
    questions: qs.slice(0, 6),
    evidence: evidenceItems(consider, bundle, 12),
    changes,
    counts,
  };
}

// ---------- copy as plain text ----------
export function plainText(op, { version = "", time = "" } = {}) {
  const L = [];
  const head = ["One-pager", version, time].filter(Boolean).join(" ");
  L.push(head, "");
  const b = op.bottom;
  L.push(b.headline);
  for (const k of ["why", "next", "gap", "confidence"]) if (b[k]) L.push(b[k]);
  if (op.changes) L.push("", `What changed: ${op.changes.sentence}`);
  const section = (title, items, fmt) => {
    if (!items || !items.length) return;
    L.push("", title);
    items.forEach((it, i) => L.push(...fmt(it, i)));
  };
  section("Symptoms and findings", op.findings, (f) => [`- ${f.text} (source: ${f.source})`]);
  section("Things to consider", op.consider, (c) => [`- ${c.title}. ${c.claim} [${c.gradeLabel}]${c.time_sensitive ? ` Time-sensitive: ${c.time_sensitive}` : ""}${c.cite ? ` Source: ${c.cite}` : ""}${c.url ? ` ${c.url}` : ""}`]);
  section("What the reports did not consider", op.notConsidered, (n) => [`- ${n.name}${n.detail ? `: ${n.detail}` : ""}`]);
  section("Questions for the next visit", op.questions, (q, i) => [`${i + 1}. ${q.q}`, ...(q.from ? [`   Why: ${q.from}`] : [])]);
  L.push("", "Decision support for clinicians, not a diagnosis.");
  return L.join("\n").replace(new RegExp(String.fromCharCode(92) + "u2014", "g"), "-");
}

// ---------- consensus papers ----------
export function consensusFor(profile, data, max = 3) {
  if (!data || !Array.isArray(data.items)) return [];
  const p = profile || {};
  return data.items
    .filter((it) => Object.entries(it.when || {}).every(([f, vals]) => Array.isArray(vals) && !isUnknown(p[f]) && vals.map(String).includes(String(p[f]))))
    .slice(0, max);
}
