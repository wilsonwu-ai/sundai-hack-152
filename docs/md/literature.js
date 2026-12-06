// Second Look MD literature search: builds a short query from the diagnosis and markers only, then asks
// Europe PMC and ClinicalTrials.gov. Pure functions except search(), which takes the fetch to use.
// The page calls search() only after a click, and it sends only the query words it showed on screen.
import { classify } from "../second-look/engine.js";

const EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search";
const CTGOV = "https://clinicaltrials.gov/api/v2/studies";

// Up to 8 words, built from fixed vocabulary keyed to the profile. No free text from a report ever enters it.
export function buildQuery(profile) {
  const p = profile || {};
  const dx = classify(p);
  const words = [];
  const add = (...ws) => { if (words.length + ws.join(" ").split(" ").length <= 8) words.push(...ws.join(" ").split(" ")); };
  if (dx.gbm) add("glioblastoma");
  else if (p.idh === "mutant") add(p.codel_1p19q === "yes" ? "oligodendroglioma" : "astrocytoma");
  else add("glioma");
  if (p.idh === "wildtype") add("IDH-wildtype");
  else if (p.idh === "mutant") add("IDH-mutant");
  if (p.mgmt === "methylated" || p.mgmt === "unmethylated") add("MGMT", p.mgmt);
  if (p.setting === "recurrent") add("recurrent");
  if (p.egfr_amp === "yes") add("EGFR amplified");
  if (p.braf_v600e === "yes") add("BRAF V600E");
  if (p.h3k27m === "yes") add("H3 K27M");
  if (p.tmb_high === "yes") add("TMB-high");
  if (p.mmr_deficient === "yes") add("mismatch-repair deficient");
  if (p.codel_1p19q === "yes" && p.idh !== "mutant") add("1p/19q codeleted");
  return words.join(" ");
}

export function europePmcUrl(query, n = 5) {
  return `${EPMC}?query=${encodeURIComponent(query)}&format=json&pageSize=${n}&resultType=lite&sort=P_PDATE_D%20desc`;
}

const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };
function cleanTitle(s) {
  const decoded = String(s ?? "").replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => {
    if (e[0] === "#") {
      const code = e[1].toLowerCase() === "x" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      try { return String.fromCodePoint(code); } catch { return m; }
    }
    return ENTITIES[e.toLowerCase()] ?? m;
  });
  // Tags can arrive escaped ("&lt;i&gt;") or raw ("<i>"); decode first, then strip, then repeat once for double escaping.
  const strip = (t) => t.replace(/<\/?[a-z][^>]*>/gi, "");
  return strip(strip(decoded)).replace(/\s+/g, " ").trim();
}

export function parseEuropePmc(json) {
  const list = json?.resultList?.result;
  if (!Array.isArray(list)) return [];
  return list.map((r) => ({
    title: cleanTitle(r.title),
    journal: cleanTitle(r.journalTitle || ""),
    year: r.pubYear ? String(r.pubYear) : "",
    authors: cleanTitle(r.authorString || ""),
    url: `https://europepmc.org/article/${r.source}/${r.id}`,
    pmid: r.pmid ? String(r.pmid) : "",
  })).filter((r) => r.title);
}

export function trialsUrl(query, n = 5) {
  return `${CTGOV}?query.cond=${encodeURIComponent(query)}&filter.overallStatus=RECRUITING&pageSize=${n}&fields=NCTId,BriefTitle,OverallStatus,Phase,LocationCountry`;
}

export function parseTrials(json) {
  const list = json?.studies;
  if (!Array.isArray(list)) return [];
  return list.map((s) => {
    const ps = s.protocolSection || {};
    const nct = ps.identificationModule?.nctId || "";
    const countries = [...new Set((ps.contactsLocationsModule?.locations || []).map((l) => l.country).filter(Boolean))];
    return {
      nct,
      title: String(ps.identificationModule?.briefTitle || "").trim(),
      status: ps.statusModule?.overallStatus || "",
      phases: Array.isArray(ps.designModule?.phases) ? ps.designModule.phases.slice() : [],
      countries,
      url: `https://clinicaltrials.gov/study/${nct}`,
    };
  }).filter((t) => t.nct);
}

async function getJson(fetchImpl, url) {
  const res = await fetchImpl(url);
  if (!res || res.ok === false) throw new Error("bad status");
  return res.json();
}

// Both calls run in parallel, each in its own try/catch. `sent` echoes the exact query that left the browser.
export async function search(query, { fetchImpl = globalThis.fetch, n = 5 } = {}) {
  const out = { sent: query, papers: [], trials: [], errors: [] };
  await Promise.all([
    (async () => {
      try { out.papers = parseEuropePmc(await getJson(fetchImpl, europePmcUrl(query, n))); }
      catch { out.errors.push("Europe PMC could not be reached."); }
    })(),
    (async () => {
      try { out.trials = parseTrials(await getJson(fetchImpl, trialsUrl(query, n))); }
      catch { out.errors.push("ClinicalTrials.gov could not be reached."); }
    })(),
  ]);
  return out;
}
