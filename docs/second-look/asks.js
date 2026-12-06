// Second Look: specific questions to bring, written from the reports themselves.
// Each evidence row carries a general question that fits any patient. A builder here rewrites it with what the
// reports and the case timeline actually say: the values, the dates, the tests that were and were not run.
// Rule: every number in a question comes from the reports, the case timeline, the diagnosis rules, or the
// checked quote of a row the question cites (tests/test_second_look.py checks this). When a detail is missing
// the builder leaves it out; with nothing specific to say it returns null and the page keeps the row's question.

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const MON = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };

function month(s) {
  const m = String(s || "").match(/\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})\b/i);
  return m ? { m: MON[m[1].toLowerCase()], y: Number(m[2]) } : null;
}
const add = (d, k) => { const t = d.y * 12 + d.m + k; return { y: Math.floor(t / 12), m: ((t % 12) + 12) % 12 }; };
const nameOf = (d) => `${MONTHS[d.m]} ${d.y}`;
const ord = (d) => d.y * 12 + d.m;
// A start anywhere in month d plus six weeks ends in month d+1 or early d+2.
function orEarly(d) {
  const n = add(d, 1);
  return d.y === n.y ? `${MONTHS[d.m]} or early ${nameOf(n)}` : `${nameOf(d)} or early ${nameOf(n)}`;
}
const list = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const known = (v) => v !== undefined && v !== null && v !== "" && v !== "unknown";

// ---------- what the reports and the timeline say ----------
export function askContext({ text = "", profile = {}, onFile = [], missing = [], diagnosis = {}, caseData = null, changed = [], gaps = [] } = {}) {
  const t = String(text).replace(/\r/g, "").replace(/[^\S\n]+/g, " ");
  const keep = (f) => !changed.includes(f);
  const p = profile || {};
  const has = (k) => onFile.some((x) => x.key === k);
  const c = { p, dx: diagnosis || {}, keep, missing: new Set(missing.map((m) => m.test)), gaps: gaps.slice(), unknown: [] };

  if (keep("mgmt") && known(p.mgmt)) {
    if (typeof p.mgmt_pct === "number") c.mgmtPct = p.mgmt_pct;
    const cut = t.match(/cut ?off\s*>?\s*(\d{1,2})\s*%[^\n]*methylat/i);
    if (cut) c.mgmtCut = Number(cut[1]);
    c.mgmtMethod = /restriction enzyme|\bMSREs?\b/i.test(t) ? "MSRE-qPCR" : /pyrosequenc/i.test(t) ? "pyrosequencing" : /methylation[- ]specific PCR|\bMSP\b/.test(t) ? "methylation-specific PCR" : null;
  }
  if (keep("tert") && p.tert === "mutant" && p.tert_variant) c.tertVariant = p.tert_variant;
  if (keep("gbm_histology") && p.gbm_histology === "no") {
    c.histLow = true;
    if (typeof p.grade === "number") c.grade = p.grade;
    if (typeof p.ki67 === "number") c.ki67 = p.ki67;
  }
  const imp = t.match(/^\s*impression\s*:\s*([^;\n]+)/im);
  if (imp) c.impression = imp[1].trim().replace(/[.\s]+$/, "");

  const single = [["idh_seq", "IDH1 and IDH2 sequencing"], ["tert", "TERT promoter sequencing"], ["egfr", "EGFR amplification"], ["mgmt", "MGMT promoter methylation"], ["codel", "1p/19q codeletion"]];
  c.single = single.filter(([k]) => has(k)).map(([, n]) => n);
  const braf = onFile.find((x) => x.key === "braf_ihc");
  if (braf) c.single.push(/DNA/.test(braf.name) ? "a BRAF V600E DNA test" : "a BRAF V600E stain");
  const stains = [["idh_ihc", "IDH1 R132H"], ["atrx", "ATRX"], ["p53", "p53"], ["ki67", "Ki-67"]];
  c.stains = stains.filter(([k]) => has(k)).map(([, n]) => n);
  if (braf && !/DNA/.test(braf.name)) c.stains.splice(Math.min(3, c.stains.length), 0, "BRAF V600E");
  const chr7 = onFile.find((x) => x.key === "chr7");
  c.chr7Unstated = !!(chr7 && /no result/i.test(chr7.reading || ""));

  if (caseData && Array.isArray(caseData.timeline)) {
    const tl = caseData.timeline.map((e) => ({ what: String(e.what || ""), d: month(e.when) })).filter((e) => e.d);
    const find = (re) => tl.find((e) => re.test(e.what));
    const first = tl[0];
    const sign = first && first.what.match(/\bafter (?:a |an )?([a-z][^.;,]*)/i);
    if (sign) c.firstSign = { what: sign[1].trim().toLowerCase(), d: first.d };
    const bx = find(/\bbiopsy\b/i);
    if (bx) c.biopsy = { d: bx.d, inconclusive: /inconclusive|non-?diagnostic/i.test(bx.what), lowGrade: /low grade/i.test(bx.what), spectro: /spectroscopy/i.test(bx.what) };
    const sx = find(/\bsurgery\b|\bresection\b/i);
    if (sx) c.surgery = { d: sx.d, where: ((sx.what.match(/\bon (?:the )?([^.;]+)/i) || [])[1] || "").trim() || null };
    const px = find(/\bpatholog/i);
    if (px) c.pathology = px.d;
    const rx = find(/\bradiation\b|\bradiotherapy\b/i);
    if (rx && /\b(began|begun|started|starts?)\b/i.test(rx.what)) c.crt = { d: rx.d, proton: /\bproton\b/i.test(rx.what) };
    const rv = find(/\breview\b|\bvisit\b|\bappointment\b/i);
    if (rv) c.review = rv.d;
    c.unknown = (caseData.unknown_notes || []).map(String);
  }
  if (!(keep("setting") && p.setting === "chemoradiation")) delete c.crt;
  if (c.crt && c.surgery && ord(c.surgery.d) < ord(c.crt.d)) c.blockBeforeTmz = true;
  return c;
}

const block = (c) => (c.surgery ? `the ${nameOf(c.surgery.d)} surgery block` : "the stored tumor block");
const review = (c, fallback) => (c.review ? `the ${nameOf(c.review)} review` : fallback);
const NEWLY = ["pre-rt", "chemoradiation", "maintenance"];

function course(c) {
  if (c.p.setting !== "chemoradiation") return null;
  const began = c.crt ? `${c.crt.proton ? "Proton radiation" : "Radiation"} with daily temozolomide began in ${nameOf(c.crt.d)}. ` : "";
  return {
    group: "soon", rank: 1, soon: true, rows: ["trt-stupp-2005-schedule"],
    q: "What total radiation dose and how many sessions is the patient getting, on what date is the last one, and when does the first maintenance temozolomide cycle start, at what dose?",
    from: `${began}In the trial that set this standard, radiation ran 5 days a week for 6 weeks (60 Gy in total), with temozolomide every day, then six maintenance cycles.`,
  };
}
// Three rows lead to the same question about the first scan after radiation; the sheet keeps the one with the
// lowest pref (the MGMT-specific figure when it applies). "12 weeks" comes from the RANO 2.0 row, so all cite it.
function firstScan(own, pref, from) {
  return (c) => {
    if (!NEWLY.includes(c.p.setting)) return null;
    const win = c.crt ? `, into ${orEarly(add(c.crt.d, 4))}` : "";
    return {
      group: "plan", rank: 2, pref, rows: own === "trt-rano2-pseudoprogression" ? [own] : [own, "trt-rano2-pseudoprogression"],
      q: `If the first MRI after radiation looks bigger, will the team repeat the scan within the 12 weeks after radiation${win}, before changing treatment?`,
      from: from(c),
    };
  };
}

// ---------- one builder per evidence row ----------
const BUILD = {
  "trt-stupp-2005-schedule": course,
  "trt-stupp-2005-standard": course,

  "trt-ef14-ttfields": (c) => {
    if (c.p.setting !== "chemoradiation") return null;
    const end = c.crt ? `Six weeks from a ${nameOf(c.crt.d)} start puts the end of chemoradiation in ${orEarly(add(c.crt.d, 1))}. ` : "";
    return {
      group: "soon", rank: 2, soon: true, rows: ["trt-ef14-ttfields", "trt-stupp-2005-schedule"],
      q: `Can a yes or no on Tumor Treating Fields be made at ${review(c, "the next visit")}, before the first maintenance cycle, and is the device available and covered where the patient is treated?`,
      from: `${end}In the EF-14 trial it began after chemoradiation, alongside maintenance temozolomide (median survival 20.9 vs 16.0 months).`,
    };
  },

  "acc-trial-enrollment": (c) => {
    const p = c.p;
    const prof = [];
    if (p.idh === "wildtype") prof.push("IDH-wildtype"); else if (p.idh === "mutant") prof.push("IDH-mutant");
    if (p.tert === "mutant") prof.push(c.tertVariant ? `TERT promoter ${c.tertVariant}` : "TERT promoter mutant");
    if (p.mgmt === "methylated" || p.mgmt === "unmethylated") prof.push(`MGMT ${p.mgmt}${c.mgmtPct != null ? ` (${c.mgmtPct}%)` : ""}`);
    if (p.egfr_amp === "no") prof.push("EGFR not amplified"); else if (p.egfr_amp === "yes") prof.push("EGFR amplified");
    if (p.codel_1p19q === "no") prof.push("1p/19q intact");
    if (typeof p.age === "number") prof.push(`age ${p.age}`);
    if (prof.length < 2) return null;
    const stage = { "pre-rt": "before radiation", chemoradiation: c.crt ? `in chemoradiation since ${nameOf(c.crt.d)}` : "in chemoradiation", maintenance: "on maintenance temozolomide", recurrent: "at recurrence" }[p.setting];
    const newly = NEWLY.includes(p.setting);
    const what = c.dx.gbm && newly ? "trials for newly diagnosed glioblastoma" : "trials";
    return {
      group: newly ? "soon" : "plan", rank: 3, soon: newly,
      q: `Which ${what} could take the patient at this point${p.setting === "chemoradiation" ? ", during or right after chemoradiation" : ""}, and who will check before ${review(c, "the next visit")}?`,
      from: `Screen with this profile: ${list(prof)}${stage ? `, ${stage}` : ""}. Only about 8% to 11% of patients with newly diagnosed glioblastoma join a trial.`,
    };
  },

  "gen-fda-panel-324": (c) => {
    if (!c.single.length) return null;
    return {
      group: "tests", rank: 1,
      q: `Can ${block(c)} go for one broad DNA and RNA panel, and is enough tumor left in it?`,
      from: `The tests on file each answer one question: ${list(c.single)}. None of them reads gene fusions, tumor mutational burden, or changes in FGFR, MET, NTRK, RET or PTEN.`,
    };
  },

  "imm-touat-hypermutation": (c) => {
    if (!c.missing.has("mmr")) return null;
    const done = c.stains.length ? `The ${c.pathology ? `${nameOf(c.pathology)} ` : ""}pathology stained for ${list(c.stains)}, but not for mismatch repair.` : "No mismatch-repair stain is on file.";
    const why = c.blockBeforeTmz
      ? " That tissue was taken before any temozolomide, which can later leave glioma cells hypermutated, so it shows the tumor as it was before treatment."
      : " Temozolomide can later leave glioma cells hypermutated.";
    return { group: "tests", rank: 2, q: `Can the four mismatch-repair stains (MLH1, MSH2, MSH6, PMS2) be run on ${block(c)}?`, from: done + why };
  },

  "imm-bouffet-germline-mmr": (c) => {
    if (!c.missing.has("mmr")) return null;
    const fam = c.unknown.some((u) => /family history/i.test(u));
    return {
      group: "tests", rank: 3,
      q: "If any mismatch-repair stain comes back lost, will the team refer the patient for germline (inherited) testing and genetic counseling?",
      from: fam ? "Family history of cancer is not in the reports." : null,
    };
  },

  "path-methylation-capper": (c) => {
    const bits = [];
    if (c.histLow) bits.push(`Under the microscope it was ${c.grade ? `grade ${c.grade}` : "lower than grade 4"} (no necrosis or new vessel growth${c.ki67 != null ? `, Ki-67 ${c.ki67}%` : ""}).`);
    const reasons = c.dx.reasons || [];
    if (c.dx.gbm && reasons.length === 1) bits.push(/TERT/.test(reasons[0]) && c.tertVariant ? `The grade 4 call rests on one result, the TERT promoter ${c.tertVariant} mutation.` : `The grade 4 call rests on one result: ${reasons[0]}.`);
    const egfrNo = c.keep("egfr_amp") && c.p.egfr_amp === "no";
    const copy = "the reports give no result for chromosome 7 gain or chromosome 10 loss";
    if (egfrNo && c.chr7Unstated) bits.push(`EGFR is not amplified, and ${copy}.`);
    else if (egfrNo) bits.push("EGFR is not amplified.");
    else if (c.chr7Unstated) bits.push(`${cap(copy)}.`);
    if (!bits.length) return null;
    return {
      group: "tests", rank: 4,
      q: `Would a DNA methylation array on ${block(c)} ${c.dx.gbm ? "confirm glioblastoma, IDH-wildtype" : "settle the diagnosis"}${c.chr7Unstated ? ", and can the lab state the chromosome 7 result" : ""}?`,
      from: bits.join(" "),
    };
  },

  "path-who2021-molecular": (c) => {
    const label = c.dx.label || "";
    if (!c.impression || !c.dx.gbm || !label || c.impression.toLowerCase().includes(label.toLowerCase())) return null;
    return {
      group: "dx", rank: 1,
      q: `Has the pathology report been amended to the integrated WHO 2021 diagnosis, ${label}, and is that the line trial screening will use?`,
      from: `The ${c.pathology ? `${nameOf(c.pathology)} ` : ""}report's impression reads “${c.impression}”.${c.dx.note ? ` ${c.dx.note}` : ""}`,
    };
  },

  "acc-travel-volume": (c) => {
    const bits = [];
    if (c.biopsy && c.biopsy.inconclusive) {
      const scan = c.biopsy.lowGrade ? ` and ${c.biopsy.spectro ? "an MRI with spectroscopy" : "a scan"} read the tumor as likely low grade` : "";
      bits.push(`the ${nameOf(c.biopsy.d)} biopsy was inconclusive${scan}`);
    }
    if (c.histLow && c.dx.gbm) bits.push(`the ${c.surgery ? `${nameOf(c.surgery.d)} ` : ""}surgery tissue is ${c.grade ? `grade ${c.grade}` : "lower grade"} under the microscope and grade 4 by its molecular result`);
    if (!bits.length) return null;
    return { group: "dx", rank: 2, q: "Can the slides and block go to a high-volume brain tumor center for a remote second read, without pausing treatment?", from: `${cap(bits.join("; "))}.` };
  },

  "trt-stupp-2009-mgmt": (c) => {
    if (c.mgmtPct == null || c.p.mgmt !== "methylated") return null;
    const alt = c.mgmtMethod === "pyrosequencing" ? "methylation-specific PCR" : "pyrosequencing";
    return {
      group: "plan", rank: 1,
      q: `How sure is the lab of the methylated MGMT call at ${c.mgmtPct}%${c.mgmtCut != null ? ` against a ${c.mgmtCut}% cut-off` : ""}, and would a second method such as ${alt} agree?`,
      from: `MGMT was read${c.mgmtMethod ? ` by ${c.mgmtMethod}` : ""}: ${c.mgmtPct}% methylation${c.mgmtCut != null ? `, called methylated above a ${c.mgmtCut}% cut-off` : ""}. Methylation was the strongest predictor of benefit from temozolomide in the trial that set the standard.`,
    };
  },

  "trt-pseudoprogression-mgmt": firstScan("trt-pseudoprogression-mgmt", 1, () => "With MGMT methylated, early growth on the first scan after radiation proved to be treatment effect in 21 of 23 patients in one study."),
  "trt-rano2-pseudoprogression": firstScan("trt-rano2-pseudoprogression", 2, () => "Updated response rules (RANO 2.0) say growth in the 12 weeks after radiation needs a repeat MRI or tissue to confirm progression."),
  "trt-pseudoprogression-first-mri": firstScan("trt-pseudoprogression-first-mri", 3, () => "In one study the first scan after radiation showed growth in 50 of 103 patients; 32 of them proved to be treatment effect."),

  "sup-seizure-prophylaxis-guideline": (c) => {
    const unknown = c.unknown.some((u) => /seizure/i.test(u));
    const sign = c.firstSign && /tremor|jerk|twitch|shak|tingl|numb/i.test(c.firstSign.what) ? c.firstSign : null;
    if (!unknown && !sign) return null;
    return {
      group: "life", rank: 1,
      q: `Has the patient had any seizure${sign ? `, and was the ${sign.what} in ${nameOf(sign.d)} ever checked as a possible focal seizure` : ""}? If an antiseizure drug was started without a seizure, can it be reviewed?`,
      from: `${unknown ? "Seizure history is not in the reports. " : ""}The SNO and EANO guideline advises against antiseizure drugs given only to prevent a first seizure.`,
    };
  },

  "sup-exercise-acsm-roundtable": (c) => {
    const where = c.surgery && c.surgery.where;
    if (!c.firstSign && !where) return null;
    const part = c.firstSign && /\b(hand|arm|leg|foot)\b/i.exec(c.firstSign.what);
    const said = [c.firstSign ? `The first sign was a ${c.firstSign.what} (${nameOf(c.firstSign.d)})` : "", where ? `surgery was on the ${where}` : ""].filter(Boolean);
    return {
      group: "life", rank: 2,
      q: `Is there any loss of feeling, position sense or fine control${part ? ` in the ${part[1].toLowerCase()}` : ""} now, and can a physiotherapist or occupational therapist who knows brain tumors set a supervised exercise plan?`,
      from: `${cap(said.join(", and "))}.`,
    };
  },

  "sup-harms-supplement-interactions": (c) => ({
    group: "life", rank: 3,
    q: `Can every herb, tea, powder and vitamin go on one list for ${review(c, "the next visit")}, with a yes or no for each during treatment?`,
    from: "Some, such as St John's wort, speed up liver enzymes and can change how other medicines work.",
  }),
};

export const GROUPS = [
  ["soon", "Decide before chemoradiation ends"],
  ["tests", "Tests to add"],
  ["dx", "The diagnosis"],
  ["plan", "The treatment plan"],
  ["life", "Daily life"],
  ["facts", "Facts the reports leave out"],
  ["more", "More to ask"],
];

export function groupTitle(k, c) {
  if (k === "tests" && c && c.surgery) return `Tests to add on ${block(c)}`;
  if (k === "soon" && c && c.crt) return `Decide before chemoradiation ends (${orEarly(add(c.crt.d, 1))})`;
  if (k === "soon" && !(c && c.p.setting === "chemoradiation")) return "Decide soon";
  return (GROUPS.find(([g]) => g === k) || [k, k])[1];
}

export function specificAsk(row, c) {
  if (!c || !row || row.status === "not-applicable" || !BUILD[row.id]) return null;
  let out = null;
  try { out = BUILD[row.id](c); } catch { out = null; }
  if (!out || !out.q) return null;
  return { id: row.id, rows: [row.id], ...out };
}

function missingFacts(c) {
  const u = c.unknown.join(" | ");
  const items = [];
  if (/surgery removed|resection/i.test(u) || c.gaps.includes("ask-resection")) items.push(`how much of the tumor ${c.surgery ? `the ${nameOf(c.surgery.d)} surgery` : "surgery"} removed (per the scan after surgery)`);
  if (/steroid/i.test(u) || c.gaps.includes("ask-steroids")) items.push("the current steroid dose, and whether it can come down");
  if (/\bKPS\b|performance/i.test(u) || c.gaps.includes("ask-kps")) items.push("the performance status score (KPS)");
  if (!items.length) return null;
  const n = ["", "one fact", "two facts", "three facts"][items.length];
  const joined = items.length < 2 ? items[0] : `${items.slice(0, -1).join("; ")}; and ${items[items.length - 1]}`;
  return { id: "facts", rows: [], group: "facts", rank: 1, q: `Can the team fill in ${n} the reports leave out: ${joined}?`, from: items.length > 1 ? "None of these is in the reports." : "It is not in the reports." };
}

// The questions-to-bring sheet: specific questions in groups, in the order a visit would take them.
export function sheetItems(rows, c, max = 15) {
  const order = GROUPS.map(([k]) => k);
  const byQ = new Map();
  for (const r of rows) {
    if (r.realism === "caution") continue;
    const a = specificAsk(r, c);
    if (!a) continue;
    const key = a.q.toLowerCase();
    const old = byQ.get(key);
    if (!old || (a.pref || 9) < (old.pref || 9)) byQ.set(key, a);
  }
  const items = [...byQ.values()];
  const f = c && missingFacts(c);
  if (f) items.push(f);
  items.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group) || (a.rank || 9) - (b.rank || 9));
  return items.slice(0, max);
}
