// Second Look MD: the version tree of one case. Pure functions, no DOM, no network.
// A version is one node. Nothing is ever deleted: going back adds a new child version.

export const STORAGE_KEY = "second-look-md:v1";

const KINDS = ["start", "files", "whatif", "restore"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const NODE_W = 184;
const NODE_H = 60;

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const copyArr = (a) => (Array.isArray(a) ? a.slice() : []);
// Files a version could not read: { name, chip, tone, detail } each, shown under its answer.
const TONES = ["good", "bad", "warn", "neutral", "busy"];
const cleanSkipped = (a) => (Array.isArray(a) ? a : [])
  .filter((x) => x && typeof x === "object" && ["name", "chip", "detail"].every((k) => typeof x[k] === "string"))
  .map((x) => ({ name: x.name, chip: x.chip, tone: TONES.includes(x.tone) ? x.tone : "neutral", detail: x.detail }));
const copyObj = (o) => (isObj(o) ? { ...o } : {});

export function createStore(caseId) {
  return { caseId, created: new Date().toISOString(), current: null, versions: [], docs: {}, notNeeded: [] };
}

export function getVersion(store, id) {
  return store.versions.find((v) => v.id === id);
}

export function addVersion(store, opts = {}) {
  const {
    parent = store.current,
    kind,
    label,
    change = "",
    docIds,
    overrides,
    whatifs = [],
    summary = null,
    restoredFrom = null,
    lit = null,
    skipped = [],
    at = new Date().toISOString(),
  } = opts;
  const par = parent ? getVersion(store, parent) : undefined;
  const n = store.versions.length + 1;
  const version = {
    id: "v" + n,
    n,
    parent: parent || null,
    kind,
    label,
    change,
    docIds: copyArr(docIds !== undefined ? docIds : par ? par.docIds : []),
    overrides: copyObj(overrides !== undefined ? overrides : par ? par.overrides : {}),
    whatifs: copyArr(whatifs),
    summary,
    restoredFrom,
    lit,
    skipped: cleanSkipped(skipped),
    at,
  };
  store.versions.push(version);
  store.current = version.id;
  return version;
}

export function pathTo(store, id) {
  const out = [];
  const seen = new Set();
  let v = getVersion(store, id);
  while (v && !seen.has(v.id)) {
    seen.add(v.id);
    out.push(v);
    v = v.parent ? getVersion(store, v.parent) : undefined;
  }
  return out.reverse();
}

export function children(store, id) {
  return store.versions.filter((v) => v.parent === id);
}

export function restore(store, id, at = new Date().toISOString()) {
  const target = getVersion(store, id);
  if (!target) throw new Error("no such version: " + id);
  const previous = store.current;
  return addVersion(store, {
    parent: id,
    kind: "restore",
    label: `Back to ${id}`,
    change: `Went back to ${id} (${timeLabel(target.at)}) from ${previous ?? "none"}`,
    docIds: target.docIds,
    overrides: target.overrides,
    restoredFrom: id,
    at,
  });
}

// Tidy left-to-right tree. Leaves take consecutive rows in depth-first order; a parent sits at the midpoint of
// its first and last child. Deterministic: depends only on the parent links and the creation order.
export function layout(store, { colW = 208, rowH = 76 } = {}) {
  const ids = new Set(store.versions.map((v) => v.id));
  const kids = new Map();
  const roots = [];
  for (const v of store.versions) {
    if (v.parent && ids.has(v.parent)) {
      if (!kids.has(v.parent)) kids.set(v.parent, []);
      kids.get(v.parent).push(v.id);
    } else roots.push(v.id);
  }
  const pos = new Map();
  let row = 0;
  const seen = new Set();
  const place = (rootId) => {
    // Iterative depth-first walk: visit children in order, set y on the way back up.
    const stack = [{ id: rootId, depth: 0, i: 0 }];
    seen.add(rootId);
    while (stack.length) {
      const top = stack[stack.length - 1];
      const ks = kids.get(top.id) || [];
      if (top.i < ks.length) {
        const k = ks[top.i++];
        if (!seen.has(k)) {
          seen.add(k);
          stack.push({ id: k, depth: top.depth + 1, i: 0 });
        }
        continue;
      }
      stack.pop();
      const placedKids = ks.filter((k) => pos.has(k));
      let y;
      if (placedKids.length) y = (pos.get(placedKids[0]).y + pos.get(placedKids[placedKids.length - 1]).y) / 2;
      else y = row++ * rowH;
      pos.set(top.id, { x: top.depth * colW, y, depth: top.depth });
    }
  };
  for (const r of roots) place(r);
  const nodes = [];
  const edges = [];
  let maxX = 0;
  let maxY = 0;
  for (const v of store.versions) {
    const p = pos.get(v.id);
    if (!p) continue;
    nodes.push({ id: v.id, x: p.x, y: p.y, depth: p.depth });
    if (p.x > maxX) maxX = p.x;
    if (p.y > maxY) maxY = p.y;
    if (v.parent && pos.has(v.parent)) edges.push({ from: v.parent, to: v.id });
  }
  return { nodes, edges, width: nodes.length ? maxX + NODE_W : 0, height: nodes.length ? maxY + NODE_H : 0 };
}

const pad = (n) => String(n).padStart(2, "0");
const hhmm = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const dayKey = (d) => d.getFullYear() * 10000 + d.getMonth() * 100 + d.getDate();
const dayBefore = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate() - 1);

export function timeLabel(iso, now = new Date()) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  if (dayKey(d) === dayKey(now)) return hhmm(d);
  if (dayKey(d) === dayKey(dayBefore(now))) return `Yesterday ${hhmm(d)}`;
  return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${hhmm(d)}`;
}

export function groupByDay(versions, now = new Date()) {
  const time = (v) => {
    const t = new Date(v.at).getTime();
    return Number.isNaN(t) ? -Infinity : t;
  };
  const sorted = versions.slice().sort((a, b) => time(b) - time(a) || (b.n || 0) - (a.n || 0));
  const groups = [];
  const index = new Map();
  for (const v of sorted) {
    const d = new Date(v.at);
    let key;
    let day;
    if (Number.isNaN(d.getTime())) {
      key = "unknown";
      day = "Earlier";
    } else {
      key = dayKey(d);
      day = key === dayKey(now) ? "Today" : key === dayKey(dayBefore(now)) ? "Yesterday" : `${MONTHS[d.getMonth()]} ${d.getDate()}`;
    }
    if (!index.has(key)) {
      const g = { day, items: [] };
      index.set(key, g);
      groups.push(g);
    }
    index.get(key).items.push(v);
  }
  return groups;
}

export function serialize(store) {
  return JSON.stringify(store);
}

// Validates the shape, returns a fresh copy, or null. Never throws.
export function deserialize(str) {
  try {
    if (typeof str !== "string") return null;
    const s = JSON.parse(str);
    if (!isObj(s)) return null;
    if (typeof s.caseId !== "string" || typeof s.created !== "string") return null;
    if (!Array.isArray(s.versions)) return null;
    if (!isObj(s.docs)) return null;
    const notNeeded = s.notNeeded === undefined ? [] : s.notNeeded;
    if (!Array.isArray(notNeeded) || notNeeded.some((k) => typeof k !== "string")) return null;
    const versions = [];
    const seen = new Set();
    for (let i = 0; i < s.versions.length; i++) {
      const v = s.versions[i];
      if (!isObj(v)) return null;
      if (v.id !== "v" + (i + 1) || v.n !== i + 1) return null;
      if (!KINDS.includes(v.kind)) return null;
      if (typeof v.label !== "string" || typeof v.at !== "string") return null;
      if (v.parent !== null && v.parent !== undefined && !seen.has(v.parent)) return null;
      if (!Array.isArray(v.docIds) || v.docIds.some((d) => typeof d !== "string")) return null;
      if (!isObj(v.overrides)) return null;
      if (v.change !== undefined && typeof v.change !== "string") return null;
      if (v.whatifs !== undefined && !Array.isArray(v.whatifs)) return null;
      if (v.restoredFrom !== undefined && v.restoredFrom !== null && !seen.has(v.restoredFrom)) return null;
      seen.add(v.id);
      versions.push({
        id: v.id,
        n: v.n,
        parent: v.parent || null,
        kind: v.kind,
        label: v.label,
        change: v.change ?? "",
        docIds: v.docIds.slice(),
        overrides: { ...v.overrides },
        whatifs: copyArr(v.whatifs),
        summary: v.summary ?? null,
        restoredFrom: v.restoredFrom ?? null,
        lit: v.lit ?? null,
        skipped: cleanSkipped(v.skipped),
        at: v.at,
      });
    }
    let current = s.current === undefined ? null : s.current;
    if (current !== null && (typeof current !== "string" || !seen.has(current))) return null;
    if (current === null && versions.length) return null;
    return { caseId: s.caseId, created: s.created, current, versions, docs: { ...s.docs }, notNeeded: notNeeded.slice() };
  } catch {
    return null;
  }
}
