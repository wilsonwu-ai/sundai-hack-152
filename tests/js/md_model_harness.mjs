// Runs the Second Look MD model modules (versions.js, checklist.js, whatif.js) under node and prints one JSON object.
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const imp = (rel) => import(pathToFileURL(join(ROOT, rel)).href);
const V = await imp("docs/md/versions.js");
const C = await imp("docs/md/checklist.js");
const W = await imp("docs/md/whatif.js");
const { extractProfile } = await imp("docs/second-look/extract.js");
const ev = JSON.parse(readFileSync(join(ROOT, "docs/second-look/data/evidence.json"), "utf8"));
const c3 = JSON.parse(readFileSync(join(ROOT, "docs/second-look/data/case3.json"), "utf8"));
const sample = readFileSync(join(ROOT, "docs/md/samples/SYNTHETIC-mri-brain-report.txt"), "utf8");

const keys = (cats) => cats.map((c) => c.key);
const out = {};

// ---- checklist -------------------------------------------------------------------------------------------------
const demoDocs = c3.reports.map((r) => ({ name: `${r.title} (${r.when}).txt`, text: r.lines.join("\n") }));
out.demoClassify = demoDocs.map((d) => ({ name: d.name, keys: keys(C.classifyDoc({ name: d.name, text: d.text })) }));
out.demoTitleOnly = c3.reports.map((r) => keys(C.classifyDoc({ name: r.title, text: r.lines.join("\n") })));
out.sample = C.classifyDoc({ name: "SYNTHETIC MRI brain report.txt", text: sample });
out.sampleTextOnly = keys(C.classifyDoc({ name: "report.txt", text: sample }));
out.dcm = C.classifyDoc({ name: "brain_mri_t1.dcm", kind: "scan" });
out.dcmNoKind = keys(C.classifyDoc({ name: "brain_mri_t1.dcm" }));
out.scanKinds = {
  dcm: C.scanKind("a.DCM"), dicom: C.scanKind("a.dicom"), nii: C.scanKind("a.nii"), niigz: C.scanKind("a.nii.gz"),
  zipMri: C.scanKind("brain_mri.zip"), zipPlain: C.scanKind("taxes.zip"), pdf: C.scanKind("mri.pdf"), zipAct: C.scanKind("act.zip"),
};
out.ctScan = keys(C.classifyDoc({ name: "chest_ct.nii.gz" }));
out.cbc = keys(C.classifyDoc({ name: "cbc.txt", text: "CBC\nWBC 5.2\nHemoglobin 13.1\nPlatelets 210" }));
out.cbcTextOnly = keys(C.classifyDoc({ name: "x.txt", text: "Complete blood count\nWBC 5.2 x10^9/L\nPlatelets 210" }));
out.tmz = C.classifyDoc({ name: "x.txt", text: "Temozolomide 75 mg/m2 daily" });
out.dex = C.classifyDoc({ name: "x.txt", text: "Dexamethasone 4 mg twice daily" });
out.xray = keys(C.classifyDoc({ name: "x.txt", text: "Chest X-ray: clear" }));
const pathMri = "Surgical pathology report\nSpecimen: brain, left parietal\nDiagnosis: diffuse glioma\nMRI showed a lesion in the left parietal lobe.\nMicroscopic description: moderately cellular.";
out.pathMri = keys(C.classifyDoc({ name: "report.txt", text: pathMri }));
out.pathMriOneLine = keys(C.classifyDoc({ name: "report.txt", text: "Pathology report. MRI showed a lesion in the left parietal lobe." }));
out.actNotCt = keys(C.classifyDoc({ name: "act.txt", text: "ACT trial of the radius\nAct now" }));
out.ctHeader = keys(C.classifyDoc({ name: "x.txt", text: "CT HEAD WITHOUT CONTRAST\nNo bleed." }));
out.ctLower = keys(C.classifyDoc({ name: "x.txt", text: "Ct value 32\nNothing else" }));
out.petHeader = keys(C.classifyDoc({ name: "x.txt", text: "Amino acid PET brain\nUptake at the margin." }));
out.capsStudy = keys(C.classifyDoc({ name: "x.txt", text: "Patient seen today.\nFollow up planned.\nSee below.\nMRI BRAIN WITH AND WITHOUT CONTRAST\nUnchanged." }));
out.surgeryHeader = keys(C.classifyDoc({ name: "x.txt", text: "Operative note\nCraniotomy for resection of left parietal tumor." }));
out.radiationHeader = keys(C.classifyDoc({ name: "x.txt", text: "Radiation treatment summary\nProton, 60 Gy in 30 fractions." }));
out.notesHeader = keys(C.classifyDoc({ name: "x.txt", text: "Discharge summary\nAdmitted for seizure." }));
out.garbage = [C.classifyDoc({}), C.classifyDoc({ name: "", text: "" }), C.classifyDoc()];
out.whyLen = Math.max(...C.classifyDoc({ name: "x.txt", text: "Temozolomide 75 mg/m2 daily " + "x".repeat(400) }).map((c) => c.why.length));

const timeline = c3.timeline.map((t) => t.what).join("\n");
out.mentions = keys(C.mentions(timeline));
out.mentionsRows = C.mentions(timeline);
out.mentionsEmpty = C.mentions("");

const docsFor = (list) => list.map((d) => ({ name: d.name, categories: C.classifyDoc({ name: d.name, text: d.text }) }));
const st0 = C.checklistState(docsFor(demoDocs), [], C.mentions(timeline));
out.demoState = { onFile: st0.onFile, needed: st0.needed, missingKeys: st0.missingKeys, status: Object.fromEntries(st0.rows.map((r) => [r.key, r.status])), rows: st0.rows.length };
out.demoMentioned = Object.fromEntries(st0.rows.filter((r) => r.mentioned).map((r) => [r.key, r.mentioned]));
out.demoMissingLine = C.missingLine(st0);
const st1 = C.checklistState(docsFor([...demoDocs, { name: "SYNTHETIC MRI brain report.txt", text: sample }]), [], C.mentions(timeline));
out.afterSample = { onFile: st1.onFile, status: st1.rows.find((r) => r.key === "mri").status, files: st1.rows.find((r) => r.key === "mri").files };
const st2 = C.checklistState(docsFor(demoDocs), ["ct", "pet", "xray"], []);
out.notNeeded = { needed: st2.needed, onFile: st2.onFile, status: Object.fromEntries(st2.rows.map((r) => [r.key, r.status])), missing: st2.missingKeys };
const stEmpty = C.checklistState([], [], []);
out.emptyState = { onFile: stEmpty.onFile, needed: stEmpty.needed, missing: stEmpty.missingKeys.length, line: C.missingLine(stEmpty) };
const mk = (keysOn) => C.checklistState(keysOn.map((k) => ({ name: k + ".txt", categories: [{ key: k, why: "w" }] })), [], []);
out.lines = {
  three: C.missingLine(C.checklistState(C.CATEGORIES.filter((c) => !["mri", "radiation", "labs"].includes(c.key)).map((c) => ({ name: c.key, categories: [{ key: c.key, why: "w" }] })))),
  two: C.missingLine(C.checklistState(C.CATEGORIES.filter((c) => !["ct", "labs"].includes(c.key)).map((c) => ({ name: c.key, categories: [{ key: c.key, why: "w" }] })))),
  one: C.missingLine(C.checklistState(C.CATEGORIES.filter((c) => c.key !== "xray").map((c) => ({ name: c.key, categories: [{ key: c.key, why: "w" }] })))),
  four: C.missingLine(mk(C.CATEGORIES.slice(4).map((c) => c.key))),
  five: C.missingLine(mk(C.CATEGORIES.slice(5).map((c) => c.key))),
  all: C.missingLine(mk(C.CATEGORIES.map((c) => c.key))),
  none: C.missingLine(stEmpty),
};
out.groups = { groups: C.GROUPS.map((g) => g[0]), categories: C.CATEGORIES.map((c) => [c.key, c.group, c.label]) };

// ---- whatif ----------------------------------------------------------------------------------------------------
const caseText = c3.reports.map((r) => r.lines.join("\n")).join("\n\n");
const x = extractProfile(caseText);
const profile = { ...x.profile, ...c3.overrides };
const sug = W.suggest(profile, ev.rows, 20);
out.suggest = sug.map((w) => ({ id: w.id, n: W.changedCount(profile, ev.rows, w) }));
out.suggestMax = W.suggest(profile, ev.rows).length;
out.suggestNoRows = W.suggest(profile, []);
out.suggestAlreadySet = W.suggest({ ...profile, setting: "recurrent" }, ev.rows, 20).map((w) => w.id);
out.suggestEmptyProfile = W.suggest({}, ev.rows).length;
out.whatifs = W.WHATIFS.map((w) => [w.id, w.label, w.set]);
const P = (t) => { const r = W.parse(t); return { ids: r.whatifs.map((w) => w.id), unknown: r.unknown }; };
out.parse = {
  unmeth: P("What if MGMT is unmethylated?"),
  unmethHyphen: P("mgmt un-methylated"),
  meth: P("what if MGMT methylated"),
  progress: P("What if it is true progression?"),
  pseudo: P("pseudoprogression"),
  recur: P("recurrence"),
  maint: P("chemoradiation done"),
  maintFinished: P("What if radiation is finished?"),
  maintCompleted: P("what if she has completed chemoradiation"),
  pseudoAfterRt: P("pseudoprogression after radiation"),
  idhMut: P("IDH-mutant"),
  idhMut2: P("idh mutant"),
  idhWild: P("IDH wild type"),
  braf: P("BRAF"),
  tmb: P("high TMB"),
  tmb2: P("hypermutated"),
  mmr: P("MSI-high"),
  codel: P("1p/19q"),
  nonCodel: P("non-codeleted"),
  egfr: P("EGFR"),
  age: P("What if age 70"),
  kps: P("kps 60"),
  multi: P("MGMT unmethylated and age 70, kps 60"),
  nothing: P("how are you"),
  empty: P(""),
  nul: P(undefined),
  upper: P("MGMT UNMETHYLATED"),
};
out.parseAgeObj = W.parse("age 70").whatifs[0];
out.parseKpsObj = W.parse("kps 60").whatifs[0];

// ---- versions --------------------------------------------------------------------------------------------------
const T = (h, m, d = 6) => new Date(2026, 11, d, h, m, 0).toISOString();
const now = new Date(2026, 11, 6, 15, 0, 0);
const build = () => {
  const s = V.createStore("case-1");
  V.addVersion(s, { kind: "start", label: "Demo case loaded", docIds: ["d1", "d2"], overrides: { age: 64 }, at: T(9, 0) });
  V.addVersion(s, { kind: "files", label: "Added 1 file", docIds: ["d1", "d2", "d3"], at: T(9, 5) }); // v2 child of v1
  V.addVersion(s, { kind: "whatif", label: "What if MGMT unmethylated", overrides: { mgmt: "unmethylated", age: 64 }, whatifs: [{ id: "mgmt-unmeth", label: "MGMT unmethylated", set: { mgmt: "unmethylated" } }], at: T(9, 10) }); // v3 child of v2
  V.addVersion(s, { parent: "v1", kind: "whatif", label: "What if true progression", at: T(9, 15) }); // v4 branch off v1
  V.addVersion(s, { parent: "v3", kind: "whatif", label: "What if IDH mutant", at: T(9, 20) }); // v5 child of v3
  V.addVersion(s, { parent: "v3", kind: "whatif", label: "What if EGFR", at: T(9, 25) }); // v6 child of v3
  return s;
};
const s = build();
out.store = JSON.parse(JSON.stringify(V.createStore("abc")));
out.storeKey = V.STORAGE_KEY;
out.created = { caseId: V.createStore("abc").caseId, hasCreated: typeof V.createStore("abc").created === "string" };
out.ids = s.versions.map((v) => [v.id, v.n, v.parent, v.kind]);
out.current = s.current;
out.cumulative = { v2Docs: s.versions[1].docIds, v2Over: s.versions[1].overrides, v4Docs: s.versions[3].docIds, v4Over: s.versions[3].overrides, v5Over: s.versions[4].overrides };
// copies, not aliases
s.versions[1].docIds.push("zz");
out.noAlias = { v1: s.versions[0].docIds, v4: s.versions[3].docIds };
s.versions[1].docIds.pop();
out.pathTo = V.pathTo(s, "v5").map((v) => v.id);
out.pathToRoot = V.pathTo(s, "v1").map((v) => v.id);
out.pathToMissing = V.pathTo(s, "v99");
out.children = { v1: V.children(s, "v1").map((v) => v.id), v3: V.children(s, "v3").map((v) => v.id), v6: V.children(s, "v6").map((v) => v.id) };
out.getVersion = [V.getVersion(s, "v2")?.label, V.getVersion(s, "nope") === undefined];

const L = V.layout(s);
out.layout = L;
out.layoutAgain = V.layout(build());
out.layoutCustom = V.layout(s, { colW: 100, rowH: 50 });
out.layoutEmpty = V.layout(V.createStore("e"));
const single = V.createStore("one");
V.addVersion(single, { kind: "start", label: "x", at: T(8, 0) });
out.layoutSingle = V.layout(single);

// restore never deletes
const before = JSON.stringify(s.versions);
const r = V.restore(s, "v2", T(10, 0));
out.restore = {
  id: r.id, kind: r.kind, parent: r.parent, label: r.label, change: r.change, restoredFrom: r.restoredFrom,
  docIds: r.docIds, overrides: r.overrides, current: s.current, count: s.versions.length,
  prefixIntact: JSON.stringify(s.versions.slice(0, 6)) === before,
  noAlias: r.docIds !== s.versions[1].docIds && r.overrides !== s.versions[1].overrides,
};
const r2 = V.restore(s, "v6", T(10, 5));
out.restore2 = { id: r2.id, change: r2.change, count: s.versions.length, current: s.current };
let threw = false;
try { V.restore(s, "v404"); } catch { threw = true; }
out.restoreMissingThrows = threw;
out.restoreMissingKept = s.versions.length;

// time labels
out.timeLabel = {
  today: V.timeLabel(T(14, 5), now),
  todayPad: V.timeLabel(T(7, 3), now),
  yesterday: V.timeLabel(T(23, 52, 5), now),
  older: V.timeLabel(T(23, 52, 4), now),
  bad: V.timeLabel("not a date", now),
  midnight: V.timeLabel(T(0, 0), now),
};
const g = V.groupByDay(
  [
    { id: "v1", n: 1, at: T(9, 0, 4) }, { id: "v2", n: 2, at: T(23, 52, 5) }, { id: "v3", n: 3, at: T(9, 0) },
    { id: "v4", n: 4, at: T(14, 5) }, { id: "v5", n: 5, at: T(23, 59, 5) },
  ],
  now,
);
out.groups_by_day = g.map((x2) => ({ day: x2.day, ids: x2.items.map((v) => v.id) }));
out.groupsEmpty = V.groupByDay([], now);

// serialize round trip
const text = V.serialize(s);
const back = V.deserialize(text);
out.roundTrip = { equal: JSON.stringify(back) === JSON.stringify(s), isString: typeof text === "string", sameObject: back === s, currentKept: back?.current === s.current };
const emptyBack = V.deserialize(V.serialize(V.createStore("zero")));
out.roundTripEmpty = emptyBack && { current: emptyBack.current, versions: emptyBack.versions.length, caseId: emptyBack.caseId };
const withDocs = V.createStore("d");
withDocs.docs.d1 = { id: "d1", name: "a.txt", text: "hello", categories: [{ key: "mri", why: "w" }] };
withDocs.notNeeded = ["ct"];
V.addVersion(withDocs, { kind: "start", label: "x", docIds: ["d1"], summary: { headline: "H" }, lit: { sent: "q" }, at: T(8, 0) });
const wd = V.deserialize(V.serialize(withDocs));
out.roundTripDocs = { equal: JSON.stringify(wd) === JSON.stringify(withDocs), docs: wd.docs, notNeeded: wd.notNeeded, summary: wd.versions[0].summary, lit: wd.versions[0].lit };

const good = JSON.parse(text);
const mut = (fn) => { const c = JSON.parse(text); fn(c); return JSON.stringify(c); };
out.garbage_deserialize = {
  undef: V.deserialize(undefined),
  nul: V.deserialize(null),
  num: V.deserialize(5),
  empty: V.deserialize(""),
  notJson: V.deserialize("{not json"),
  jsonNull: V.deserialize("null"),
  arr: V.deserialize("[]"),
  str: V.deserialize('"hello"'),
  obj: V.deserialize("{}"),
  noVersions: V.deserialize(JSON.stringify({ caseId: "a", created: "x", current: null, docs: {}, notNeeded: [] })),
  badKind: V.deserialize(mut((c) => { c.versions[0].kind = "bogus"; })),
  badId: V.deserialize(mut((c) => { c.versions[1].id = "v9"; })),
  badParent: V.deserialize(mut((c) => { c.versions[1].parent = "v77"; })),
  forwardParent: V.deserialize(mut((c) => { c.versions[0].parent = "v3"; })),
  badCurrent: V.deserialize(mut((c) => { c.current = "v77"; })),
  nullCurrent: V.deserialize(mut((c) => { c.current = null; })),
  badDocIds: V.deserialize(mut((c) => { c.versions[0].docIds = "d1"; })),
  badOverrides: V.deserialize(mut((c) => { c.versions[0].overrides = []; })),
  badDocs: V.deserialize(mut((c) => { c.docs = []; })),
  badNotNeeded: V.deserialize(mut((c) => { c.notNeeded = [1]; })),
  versionNotObj: V.deserialize(mut((c) => { c.versions[0] = 5; })),
  throwingToString: V.deserialize({ toString() { throw new Error("x"); } }),
  goodStillOk: V.deserialize(JSON.stringify(good)) !== null,
};

{
  const s2 = V.createStore ? V.createStore() : { versions: [], current: null, docs: {} };
  const kept = V.addVersion(s2, { kind: "start", label: "Case started: 1 file", docIds: ["d1"], skipped: [{ name: "a.heic", chip: "Could not read", tone: "bad", detail: "x" }] });
  const plain = V.addVersion(s2, { kind: "files", label: "Added 1 file", docIds: ["d1", "d2"] });
  out.skipped = { kept: kept.skipped, plain: plain.skipped };
}
console.log(JSON.stringify(out));
