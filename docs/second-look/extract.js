// Second Look report reader. Pure functions, no DOM, no network.
// Input: the text of one or more pathology or molecular reports (from a PDF text layer, OCR or a paste).
// Output: marker fields for the rule engine, each with the exact source line it came from, so a person can check it.
// Rules carry a priority: a sequencing or result line beats a staining line, which beats a passing mention.

const RULES = [
  // IDH
  { f: "idh", p: 3, re: /tumou?r is idh[- ]?wild[- ]?type/i, v: () => "wildtype", how: "sequencing result" },
  { f: "idh", p: 3, re: /no mutation is observed in idh1 gene[\s\S]{0,80}?no mutation is observed in idh2 gene/i, v: () => "wildtype", how: "sequencing" },
  { f: "idh", p: 3, re: /(?<!no )mutation (?:is )?(?:observed|detected|present) in idh[12]/i, v: () => "mutant", how: "sequencing" },
  { f: "idh", p: 3, re: /idh1\s*(?:p\.)?\s*r132h\s*[-:–]?\s*positive/i, v: () => "mutant", how: "staining" },
  { f: "idh", p: 2, re: /\bidh[- ]?(?:1\/2\s*)?wild[- ]?type\b/i, v: () => "wildtype", how: "report" },
  { f: "idh", p: 2, re: /\bidh[12]?[- ](?:mutant|mutated)\b/i, v: () => "mutant", how: "report" },
  { f: "idh", p: 2, re: /\bidh[12]?(?:\s*(?:\/|and)\s*(?:idh)?2)?\b(?![^\n]*r132h)[^\n]{0,30}\b(?:no mutation (?:is )?(?:detected|observed|identified)|not mutated)\b/i, v: () => "wildtype", how: "report" },
  { f: "idh", p: 1, re: /idh1\s*(?:p\.)?\s*r132h\s*[-:–]?\s*negative/i, v: () => "wildtype", how: "staining only (sequencing is the confirmatory test)" },
  // Lab phrasing: "IDH1 R132H mutation detected", "IDH2 R172K mutation detected", "IDH1 mutation: detected", "IDH1 R132H mutant",
  // "IDH1 R132H immunohistochemistry: positive", "No IDH1 or IDH2 mutation detected", "IDH1/2 mutation: not detected".
  // "IDH1 R132H mutation not detected" stays unread: one hotspot test does not exclude other IDH mutations.
  { f: "idh", p: 3, re: /\bidh[12](?:\s*\(?\s*(?:p\.)?\s*r\d{3}[a-z]?\s*\)?)?\s*(?:gene\s*)?mutation\s*[:\-–]?\s*(?:is\s*|was\s*)?(?:detected|present|identified|positive)\b/i, v: () => "mutant", how: "sequencing" },
  { f: "idh", p: 2, re: /\bidh1\s*(?:p\.)?\s*r132h\s*(?:mutant|mutated)\b/i, v: () => "mutant", how: "report" },
  { f: "idh", p: 3, re: /\bidh1\s*(?:p\.)?\s*r132h\s*(?:immunohistochemistry|ihc|immunostain(?:ing)?|stain(?:ing)?)\s*[-:–]?\s*(?:is\s*)?positive/i, v: () => "mutant", how: "staining" },
  { f: "idh", p: 1, re: /\bidh1\s*(?:p\.)?\s*r132h\s*(?:immunohistochemistry|ihc|immunostain(?:ing)?|stain(?:ing)?)\s*[-:–]?\s*(?:is\s*)?negative/i, v: () => "wildtype", how: "staining only (sequencing is the confirmatory test)" },
  { f: "idh", p: 3, re: /\bno\s+idh1?\s*(?:(?:or|and|\/)\s*(?:idh)?2\s*)(?:gene\s*)?mutations?\s+(?:was\s+|were\s+)?(?:detected|identified|observed|found)\b/i, v: () => "wildtype", how: "sequencing" },
  { f: "idh", p: 3, re: /\bidh1?\s*(?:\/|and|or)\s*(?:idh)?2\s*(?:gene\s*)?mutations?\s*[:\-–]\s*(?:not detected|negative|absent|none detected)\b/i, v: () => "wildtype", how: "sequencing" },
  { f: "idh", p: 2, re: /\bidh[12]\s*(?:gene\s*)?mutation\s*[:\-–]\s*(?:not detected|negative|absent)\b/i, v: () => "wildtype", how: "report" },
  // TERT promoter
  { f: "tert", p: 3, re: /tumou?r is tert\s*p?(?:romoter)?[- ]?mutant/i, v: () => "mutant", how: "sequencing result" },
  { f: "tert", p: 3, re: /\bc228t?\s*[-:–]?\s*mutation is observed/i, v: () => "mutant", how: "sequencing", extra: { tert_variant: "C228T" } },
  { f: "tert", p: 3, re: /\bc250t?\s*[-:–]?\s*mutation is observed/i, v: () => "mutant", how: "sequencing", extra: { tert_variant: "C250T" } },
  { f: "tert", p: 2, re: /\btert\b[^\n]{0,40}\b(?:c228t|c250t)\b[^\n]{0,20}\b(?:detected|present|mutated)\b/i, v: () => "mutant", how: "report" },
  { f: "tert", p: 2, re: /\btert\b[^\n]{0,40}\b(?:wild[- ]?type|no mutation (?:is )?(?:observed|detected)|not detected)/i, v: () => "wildtype", how: "report" },
  // MGMT
  { f: "mgmt", p: 3, re: /(?:interpretation|impression|result)\s*:?[^\n]{0,60}?\bmgmt\b[^\n]{0,30}?\b(un-?methylated|methylated)\b/i, v: (m) => norm(m[1]), how: "result line" },
  { f: "mgmt", p: 3, re: /(?:interpretation|impression|result)\s*:?\s*(un-?methylated|methylated)\s+mgmt\b/i, v: (m) => norm(m[1]), how: "result line" },
  { f: "mgmt", p: 2, re: /\bmgmt\b(?![^\n]*(?:cut ?off|considered|should not))[^\n]{0,40}?\b(un-?methylated|methylated)\b/i, v: (m) => norm(m[1]), how: "report" },
  { f: "mgmt_pct", p: 3, re: /(\d{1,3}(?:\.\d)?)\s*%\s*methylation of (?:the )?mgmt/i, v: (m) => Number(m[1]), how: "result line" },
  // EGFR
  { f: "egfr_amp", p: 3, re: /no (?:evidence of )?egfr (?:gene )?amplification/i, v: () => "no", how: "FISH or panel" },
  { f: "egfr_amp", p: 3, re: /\begfr\b[^\n]{0,30}\b(?:not amplified|non[- ]?amplified|amplification\s*:?\s*(?:is\s*)?(?:not (?:detected|present|seen|identified)|absent|negative))/i, v: () => "no", how: "FISH or panel" },
  { f: "egfr_amp", p: 3, re: /\begfr\b[^\n]{0,30}(?<!not |no )\b(?:amplification (?:is )?(?:detected|present|observed|seen)|amplified\b)/i, v: () => "yes", how: "FISH or panel" },
  { f: "egfrviii", p: 3, re: /\begfr\s*v\s*iii\b[^\n]{0,30}\b(detected|positive|present|not detected|negative|absent)\b/i, v: (m) => (/not|neg|absent/i.test(m[1]) ? "no" : "yes"), how: "test" },
  // Chromosome 7 gain with 10 loss: only explicit result phrases, never a cut-off definition
  { f: "chr7_10", p: 3, re: /(?:\+7\s*\/\s*-10|gain of (?:whole )?chromosome 7 (?:and|with) loss of (?:whole )?chromosome 10)[^\n]{0,20}\b(detected|present|observed|not detected|absent)\b/i, v: (m) => (/not|absent/i.test(m[1]) ? "no" : "yes"), how: "copy number" },
  // 1p/19q
  { f: "codel_1p19q", p: 3, re: /1p\s*(?:and|\/|&)\s*19q\s*(?:are\s*)?(?:non[- ]?co[- ]?deleted|not co[- ]?deleted|intact|retained)/i, v: () => "no", how: "FISH" },
  { f: "codel_1p19q", p: 3, re: /1p\s*(?:and|\/|&)\s*19q\s*(?:are\s*)?(?<!non[- ]?)co[- ]?deleted|1p\/19q[- ]co[- ]?deletion (?:is )?(?:present|detected)/i, v: () => "yes", how: "FISH or array" },
  // Lab phrasing: "1p/19q codeletion: not detected", "No 1p/19q codeletion", "1p/19q co-deletion: absent", "1p/19q codeletion: detected".
  { f: "codel_1p19q", p: 3, re: /1p\s*(?:and|\/|&)\s*19q\s*(?:co[- ]?deletion|status|result)?\s*[:\-–]?\s*(?:is\s*|was\s*)?(?:not detected|not identified|not present|not seen|absent|negative|none detected)\b/i, v: () => "no", how: "FISH or array" },
  { f: "codel_1p19q", p: 3, re: /\bno\s+(?:evidence\s+of\s+)?(?:a\s+)?1p\s*(?:and|\/|&)\s*19q\s*co[- ]?deletion\b(?!\s+(?:test|testing|analysis|study|assessment|performed|done|available)\b)/i, v: () => "no", how: "FISH or array" },
  { f: "codel_1p19q", p: 3, re: /1p\s*(?:and|\/|&)\s*19q\s*co[- ]?deletion\s*[:\-–]\s*(?:is\s*)?(?:present|detected|positive|identified)\b/i, v: () => "yes", how: "FISH or array" },
  // BRAF V600E
  { f: "braf_v600e", p: 3, re: /\bbraf\b[^\n]{0,10}v600e\b[^\n]{0,30}(?<!not )\b(?:mutation )?(?:detected|present)\b/i, v: () => "yes", how: "DNA" },
  { f: "braf_v600e", p: 3, re: /\bbraf\b[^\n]{0,10}v600e\b[^\n]{0,30}\b(?:not detected|no mutation (?:is )?(?:detected|observed|identified)|wild[- ]?type)\b/i, v: () => "no", how: "DNA" },
  { f: "braf_v600e", p: 2, re: /\bbraf\s*(?:p\.)?\s*v600e\s*[-:–]\s*(negative|positive)/i, v: (m) => (/neg/i.test(m[1]) ? "no" : "yes"), how: "staining only (other BRAF changes need DNA testing)" },
  // H3 K27M
  { f: "h3k27m", p: 3, re: /\bh3\s*(?:p\.)?\s*k27m\s*[-:–]?\s*(negative|positive|detected|not detected)/i, v: (m) => (/neg|not/i.test(m[1]) ? "no" : "yes"), how: "staining or DNA" },
  // CDKN2A/B
  { f: "cdkn2ab_del", p: 3, re: /\bcdkn2a(?:\/b)?\b[^\n]{0,30}\b(?:no (?:homozygous )?(?:deletion|loss)|not (?:homozygously )?deleted|intact|retained)\b/i, v: () => "no", how: "panel or FISH" },
  { f: "cdkn2ab_del", p: 2, re: /\bcdkn2a(?:\/b)?\b[^\n]{0,20}\b(?:homozygous )?(?:deletion|deleted|loss)\b/i, v: () => "yes", how: "panel or FISH" },
  // Lab phrasing: "CDKN2A/B homozygous deletion: not detected", "No homozygous deletion of CDKN2A/B".
  { f: "cdkn2ab_del", p: 3, re: /\bcdkn2a(?:\/b)?\b[^\n:]{0,25}?(?:deletion|loss)\s*[:\-–]?\s*(?:is\s*|was\s*)?(?:not detected|not identified|not present|not seen|absent|negative|none detected)\b/i, v: () => "no", how: "panel or FISH" },
  { f: "cdkn2ab_del", p: 3, re: /\bno\s+(?:evidence\s+of\s+)?(?:homozygous\s+)?(?:deletion|loss)\s+of\s+cdkn2a(?:\/b)?\b/i, v: () => "no", how: "panel or FISH" },
  // Mismatch repair and MSI
  { f: "mmr_deficient", p: 3, re: /mismatch[- ]repair\s*(?:protein\s*)?(?:status\s*:?\s*)?(deficient|proficient|intact)/i, v: (m) => (/defic/i.test(m[1]) ? "yes" : "no"), how: "staining or panel" },
  { f: "mmr_deficient", p: 3, re: /\b(?:msi[- ]?h(?:igh)?|dmmr)\b/i, v: () => "yes", how: "panel or staining" },
  { f: "mmr_deficient", p: 2, re: /\b(?:microsatellite stable|mss|pmmr)\b/i, v: () => "no", how: "panel or staining" },
  { f: "mmr_deficient", p: 3, re: /\b(?:mlh1|msh2|msh6|pms2)\b[^\n]{0,20}\b(?:lost|loss|absent)\b/i, v: () => "yes", how: "staining" },
  { f: "mmr_deficient", p: 2, re: /\b(?:mlh1|msh2|msh6|pms2)\b[^\n]{0,40}\b(?:retained|intact|preserved)\b/i, v: () => "no", how: "staining" },
  // Tumor mutational burden
  { f: "tmb", p: 3, re: /(?:\btmb\b|tumou?r mutational burden)[^\d\n]{0,25}(\d{1,3}(?:\.\d+)?)\s*(?:mut(?:ation)?s?\s*\/\s*mb|muts?\/mb)/i, v: (m) => Number(m[1]), how: "panel" },
  { f: "tmb_high", p: 2, re: /\btmb[- ](high|low|intermediate)\b/i, v: (m) => (/high/i.test(m[1]) ? "yes" : "no"), how: "panel" },
  // Fusions and other targetable changes
  { f: "ntrk_fusion", p: 3, re: /\bntrk[123]?\b[^\n]{0,25}\bfusion\b[^\n]{0,20}\b(detected|positive|present|not detected|negative)\b/i, v: (m) => (/not|neg/i.test(m[1]) ? "no" : "yes"), how: "panel" },
  { f: "fgfr_alt", p: 3, re: /\bfgfr[1-4]\b[^\n]{0,25}\b(fusion|amplification|mutation)\b[^\n]{0,20}\b(detected|present|not detected)\b/i, v: (m) => (/not/i.test(m[2]) ? "no" : "yes"), how: "panel" },
  { f: "met_alt", p: 3, re: /\bmet\b[^\n]{0,25}\b(fusion|amplification|exon 14)\b[^\n]{0,20}\b(detected|present|not detected)\b/i, v: (m) => (/not/i.test(m[2]) ? "no" : "yes"), how: "panel" },
  { f: "ret_fusion", p: 3, re: /\bret\b[^\n]{0,15}\bfusion\b[^\n]{0,20}\b(detected|present|not detected)\b/i, v: (m) => (/not/i.test(m[1]) ? "no" : "yes"), how: "panel" },
  { f: "pten_mut", p: 2, re: /\bpten\b[^\n]{0,12}(?:p\.)?\s*[A-Z]\d{2,4}(?:[A-Z]|\*|fs)/, v: () => "yes", how: "panel" },
  // Tests that were done
  { f: "ngs_panel_done", p: 3, re: /foundation\s*one|tempus\s*x[te]|caris|oncomine|trusight|tso\s*500|msk[- ]impact|next[- ]generation sequencing|ngs panel|comprehensive genomic profiling/i, v: () => "yes", how: "report names a broad panel" },
  { f: "methylation_array_done", p: 3, re: /methylation[- ](?:class(?:ifier)?|profil(?:e|ing)|array)|epic array|dkfz classifier|molecularneuropathology\.org/i, v: () => "yes", how: "report names methylation profiling" },
  // Histology
  { f: "gbm_histology", p: 3, re: /no (?:evidence of )?microvascular proliferation or necrosis|there is no microvascular proliferation or necrosis/i, v: () => "no", how: "histology" },
  { f: "gbm_histology", p: 2, re: /\b(?:necrosis|microvascular proliferation)\b (?:is |are )?(?:present|seen|noted|identified)/i, v: () => "yes", how: "histology" },
  { f: "grade", p: 3, re: /histological grade\s*(\d|iv|iii|ii)\b/i, v: (m) => roman(m[1]), how: "histology" },
  { f: "grade", p: 2, re: /\bwho grade\s*(\d|iv|iii|ii)\b/i, v: (m) => roman(m[1]), how: "report" },
  { f: "ki67", p: 3, re: /ki[- ]?67\s*(?:labell?ing)?\s*index\s*(?:is\s*)?(\d{1,2}(?:\.\d)?)\s*%/i, v: (m) => Number(m[1]), how: "staining" },
  { f: "atrx", p: 3, re: /\batrx\s*[-:–]\s*(retained|lost|loss)/i, v: (m) => (/retain/i.test(m[1]) ? "retained" : "lost"), how: "staining" },
  { f: "location", p: 2, re: /\b(?:frontal|parietal|temporal|occipital|insular|sensory)\s+(?:lobe|cortex|lobule)\b/i, v: () => "hemispheric", how: "specimen site" },
  { f: "location", p: 2, re: /\b(?:thalam\w*|brain ?stem|pons|midline(?!\s*shift)|spinal cord|corpus callosum)\b/i, v: () => "midline", how: "specimen site" },
  { f: "age", p: 2, re: /\bage\b[^\d\n]{0,40}(\d{1,3})\s*(?:years|yrs|y)\b/i, v: (m) => Number(m[1]), how: "report header" },
];

// A presence reading ("yes", "mutant", "methylated", "lost", a location) is dropped when its own clause says
// otherwise: "EGFR: not amplified", "no homozygous CDKN2A deletion", "MSI-H: negative", "no midline shift".
// Dropping it leaves the field unread, so the page asks about that test instead of claiming a result.
const PRESENCE = new Set(["yes", "mutant", "methylated", "lost", "hemispheric", "midline"]);
const NEGATION = /\b(?:no|not|non|negative|without|absent|absence|undetected|excluded)\b/i;
// For "was this test done", a negative result still means it was done ("no variants detected"),
// so only a test that was not done, is pending or is merely suggested counts against it.
const DONE_FIELDS = new Set(["ngs_panel_done", "methylation_array_done"]);
const NOT_DONE = /\b(?:not (?:been )?(?:performed|done|available|sent|requested)|no\b[^.;\n]{0,20}\b(?:performed|done)|pending|recommended|suggested|advised|to follow|consider)\b/i;
const isBound = (t, i) => /[\n;()]/.test(t[i]) || (/[.,]/.test(t[i]) && !/\d/.test(t[i + 1] || ""));
// The clause around a match: back to the last boundary (newline ; ( ) or a . or , that is not inside a number),
// at most 60 characters, and forward to the next one, at most 40.
function clause(t, start, end) {
  let a = start;
  while (a > 0 && start - a < 60 && !isBound(t, a - 1)) a--;
  let b = end;
  while (b < t.length && b - end < 40 && !isBound(t, b)) b++;
  return t.slice(a, b);
}
// PDF text layers and OCR often carry runs of spaces ("not  amplified"); every rule assumes single spaces.
export const cleanText = (text) => String(text || "").replace(/\r/g, "").replace(/[^\S\n]+/g, " ");

const norm = (s) => (/un-?methylated/i.test(s) ? "unmethylated" : "methylated");
const roman = (s) => ({ ii: 2, iii: 3, iv: 4 }[String(s).toLowerCase()] || Number(s));

function lineAt(text, index) {
  const start = text.lastIndexOf("\n", index) + 1;
  let end = text.indexOf("\n", index);
  if (end < 0) end = text.length;
  return text.slice(start, end).replace(/\s{2,}/g, " ").trim();
}

// Read report text. Returns { profile, found, conflicts }.
// found[field] = { value, line, how, priority }; conflicts lists fields where two results of equal priority disagree.
export function extractProfile(text) {
  const t = cleanText(text);
  const found = {};
  const conflicts = [];
  for (const rule of RULES) {
    const re = new RegExp(rule.re.source, rule.re.flags.includes("g") ? rule.re.flags : rule.re.flags + "g");
    for (const m of t.matchAll(re)) {
      const value = rule.v(m);
      if (value === undefined || value === null || Number.isNaN(value)) continue;
      const around = clause(t, m.index, m.index + m[0].length);
      if (DONE_FIELDS.has(rule.f) ? NOT_DONE.test(around) : PRESENCE.has(value) && NEGATION.test(around)) continue;
      const cur = found[rule.f];
      const hit = { value, line: lineAt(t, m.index + m[0].length - 1), how: rule.how, priority: rule.p };
      if (!cur || rule.p > cur.priority) {
        found[rule.f] = hit;
        if (rule.extra) for (const [k, v] of Object.entries(rule.extra)) found[k] = { value: v, line: hit.line, how: rule.how, priority: rule.p };
      } else if (rule.extra && cur.value === value) {
        for (const [k, v] of Object.entries(rule.extra)) if (!found[k]) found[k] = { value: v, line: hit.line, how: rule.how, priority: rule.p };
      } else if (rule.p === cur.priority && cur.value !== value && !conflicts.includes(rule.f)) {
        conflicts.push(rule.f);
      }
    }
  }
  if (found.tmb && !found.tmb_high) found.tmb_high = { value: found.tmb.value >= 10 ? "yes" : "no", line: found.tmb.line, how: "panel (10 or more per megabase counts as high)", priority: 3 };
  if (found.ngs_panel_done === undefined) found.ngs_panel_done = { value: "no", line: "", how: "no broad panel named in these reports", priority: 0 };
  if (found.methylation_array_done === undefined) found.methylation_array_done = { value: "no", line: "", how: "no methylation profiling named in these reports", priority: 0 };
  const profile = {};
  for (const [k, v] of Object.entries(found)) profile[k] = v.value;
  return { profile, found, conflicts };
}

export const READER_FIELDS = [...new Set(RULES.map((r) => r.f))];
