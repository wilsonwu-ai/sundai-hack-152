// Runs the pure upload-panel logic (docs/second-look/uploads.js) under node and prints the results as JSON.
import { classify, formatSize, rowText, summaryText, readButtonLabel, readingLabel, announce, LABELS } from "../../docs/second-look/uploads.js";

const out = {};
out.classify = {
  pdf: classify({ name: "a.pdf", type: "", size: 10 }),
  jpeg: classify({ name: "scan", type: "image/jpeg", size: 10 }),
  heic: classify({ name: "IMG_1.HEIC", type: "", size: 10 }),
  heicType: classify({ name: "x", type: "image/heic", size: 10 }),
  txt: classify({ name: "notes.txt", type: "", size: 10 }),
  docx: classify({ name: "x.docx", type: "", size: 10 }),
};
out.formatSize = { zero: formatSize(0), kb: formatSize(12288), mb: formatSize(2202009), small: formatSize(500) };

const rows = {};
const kinds = ["pdf", "photo", "text"];
const statuses = ["ready", "unsupported", "waiting", "reading", "engine", "ocr", "done", "empty", "failed"];
for (const kind of kinds) {
  for (const status of statuses) {
    for (const heic of [false, true]) {
      rows[`${kind}/${status}/${heic ? "heic" : "plain"}`] = rowText({ kind, heic, size: 12288, status, page: 2, pages: 5, pct: 40, markers: 3, error: "boom" });
    }
  }
}
out.rows = rows;
out.singular = {
  page: rowText({ kind: "pdf", size: 1, status: "done", pages: 1, markers: 1 }).detail,
  marker: rowText({ kind: "text", size: 1, status: "done", markers: 1 }).detail,
};
out.summary = {
  all: summaryText({ total: 3, read: 3, failed: 0, markers: 12 }),
  some: summaryText({ total: 4, read: 3, failed: 1, markers: 12 }),
  none: summaryText({ total: 2, read: 0, failed: 2, markers: 0 }),
  one: summaryText({ total: 1, read: 1, failed: 0, markers: 1 }),
  oneOfTwo: summaryText({ total: 2, read: 1, failed: 1, markers: 1 }),
};
out.button = { one: readButtonLabel(1, false), three: readButtonLabel(3, false), newTwo: readButtonLabel(2, true), newOne: readButtonLabel(1, true) };
out.announce = {
  added: announce.added(3, readButtonLabel(3, false)),
  addedOne: announce.added(1, readButtonLabel(1, false)),
  duplicate: announce.duplicate("a.pdf"),
  start: announce.start(2, 3, "a.pdf"),
  engine: announce.engine(),
  result: announce.result("a.pdf", "Read"),
  end: announce.end({ total: 3, read: 3, failed: 0, markers: 4 }),
  reading: readingLabel(2, 3),
};
out.labels = JSON.parse(JSON.stringify({ ...LABELS, typeLabel: LABELS.typeLabel("pdf"), badge: LABELS.badge("photo"), remove: LABELS.remove("a.pdf") }));
out.extra = {
  ready_heic: rowText({ kind: "photo", heic: true, size: 2048, status: "ready" }),
  done_scan: rowText({ kind: "pdf", heic: false, size: 2048, status: "done", pages: 1, markers: 6, ocrPages: 1 }),
  done_mixed: rowText({ kind: "pdf", heic: false, size: 2048, status: "done", pages: 5, markers: 6, ocrPages: 2 }),
};
console.log(JSON.stringify(out));
