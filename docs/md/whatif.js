// Second Look MD: what-ifs. A what-if sets marker fields on top of the case profile and re-runs the rule engine.
// Pure functions, no DOM, no network. Imports only the engine.
import { evaluate } from "../second-look/engine.js";

export const WHATIFS = [
  { id: "progression", label: "True progression", set: { setting: "recurrent" } },
  { id: "maintenance", label: "Chemoradiation done", set: { setting: "maintenance" } },
  { id: "mgmt-unmeth", label: "MGMT unmethylated", set: { mgmt: "unmethylated" } },
  { id: "mgmt-meth", label: "MGMT methylated", set: { mgmt: "methylated" } },
  { id: "idh-mut", label: "IDH mutant", set: { idh: "mutant" } },
  { id: "idh-wt", label: "IDH wildtype", set: { idh: "wildtype" } },
  { id: "braf", label: "Panel finds BRAF V600E", set: { braf_v600e: "yes" } },
  { id: "tmb", label: "Panel finds high mutation burden", set: { tmb_high: "yes" } },
  { id: "mmr", label: "Mismatch-repair deficient", set: { mmr_deficient: "yes" } },
  { id: "codel", label: "1p/19q codeleted", set: { codel_1p19q: "yes" } },
  { id: "egfr", label: "EGFR amplified", set: { egfr_amp: "yes" } },
];

const matches = (profile, w) => Object.entries(w.set).every(([k, v]) => profile?.[k] === v);

// How many evidence rows change status if this what-if is applied to the profile.
export function changedCount(profile, rows, w, base = evaluate(profile || {}, rows)) {
  const next = evaluate({ ...(profile || {}), ...w.set }, rows);
  const was = new Map(base.rows.map((r) => [r.id, r.status]));
  let n = 0;
  for (const r of next.rows) if (was.get(r.id) !== r.status) n++;
  return n;
}

export function suggest(profile, rows, max = 4) {
  const base = evaluate(profile || {}, rows);
  const scored = [];
  WHATIFS.forEach((w, i) => {
    if (matches(profile, w) || matches(base.profile, w)) return;
    const n = changedCount(profile, rows, w, base);
    if (n > 0) scored.push({ w, n, i });
  });
  scored.sort((a, b) => b.n - a.n || a.i - b.i);
  return scored.slice(0, max).map((s) => s.w);
}

// Reads a typed what-if. "unmethylated" is checked before "methylated"; "pseudoprogression" is not progression.
export function parse(text) {
  const t = String(text || "").toLowerCase();
  const out = [];
  const add = (id) => {
    const w = WHATIFS.find((x) => x.id === id);
    if (w && !out.some((o) => o.id === id)) out.push(w);
  };
  if (/un-?methylated|not methylated/.test(t)) add("mgmt-unmeth");
  else if (/methylated/.test(t)) add("mgmt-meth");
  if (/(?<!pseudo)(?<!pseudo-)progress|recur|true progression/.test(t)) add("progression");
  if (/maintenance|(chemo)?radiation (is |was |has )?(been )?(done|finished|complete|completed|over)|(finished|completed|done with) (chemo)?radiation/.test(t)) add("maintenance");
  if (/idh[\s-]*mut/.test(t)) add("idh-mut");
  if (/idh[\s-]*wild/.test(t)) add("idh-wt");
  if (/braf/.test(t)) add("braf");
  if (/mutation burden|\btmb\b|hypermut/.test(t)) add("tmb");
  if (/mismatch|\bmmr\b|\bmsi\b/.test(t)) add("mmr");
  if (/(?<!non-)(?<!non)(?<!not )codel|1p\/19q/.test(t)) add("codel");
  if (/egfr/.test(t)) add("egfr");
  const order = new Map(WHATIFS.map((w, i) => [w.id, i]));
  out.sort((a, b) => order.get(a.id) - order.get(b.id));
  const age = t.match(/\bage\b\s*(?:is|of|to|=|:)?\s*(\d{1,3})\b/);
  if (age) {
    const n = Number(age[1]);
    if (n >= 1 && n <= 120) out.push({ id: `age-${n}`, label: `Age ${n}`, set: { age: n } });
  }
  const kps = t.match(/\bkps\b\s*(?:is|of|to|=|:)?\s*(\d{1,3})\b/);
  if (kps) {
    const n = Number(kps[1]);
    if (n >= 10 && n <= 100) out.push({ id: `kps-${n}`, label: `KPS ${n}`, set: { kps: n } });
  }
  return { whatifs: out, unknown: out.length === 0 };
}
