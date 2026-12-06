// Second Look upload panel: the pure logic and every user-facing string of the "Read my reports" panel.
// No DOM, no network. app.js renders what these functions return; tests/js/uploads_harness.mjs checks them under node.
import { PROFILE_ORDER } from "./engine.js";

const PHOTO_EXT = /\.(jpe?g|png|gif|webp|bmp|tiff?|heic|heif)$/i;
const HEIC_EXT = /\.(heic|heif)$/i;

// Which kind of file this is, from its type first and its name second.
export function classify({ name = "", type = "" } = {}) {
  const t = String(type || "").toLowerCase();
  const n = String(name || "");
  const heic = HEIC_EXT.test(n) || t === "image/heic" || t === "image/heif";
  let kind = "unsupported";
  if (t === "application/pdf" || /\.pdf$/i.test(n)) kind = "pdf";
  else if (t.startsWith("image/") || PHOTO_EXT.test(n)) kind = "photo";
  else if (t === "text/plain" || /\.txt$/i.test(n)) kind = "text";
  return { kind, heic };
}

// "1 KB" at least, whole KB under 1 MiB, then MB with one decimal.
export function formatSize(bytes) {
  const b = Number(bytes) || 0;
  if (b < 1024) return "1 KB";
  if (b < 1048576) return `${Math.round(b / 1024)} KB`;
  return `${(b / 1048576).toFixed(1)} MB`;
}

// The same formula the results page uses for "The reader found N markers".
export function countMarkers(profile) {
  return PROFILE_ORDER.filter((f) => profile[f] !== undefined && profile[f] !== "unknown").length;
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const KIND_LABEL = { pdf: "PDF", photo: "Photo", text: "Text file" };
const clean = (s) => String(s ?? "").replace(/\u2014/g, "-").replace(/\s+/g, " ").trim().replace(/[.\s]+$/, "");

// The chip word, its tone and the detail sentence for one file. Pure: a row is a function of its entry.
export function rowText(entry) {
  const { kind, heic, size, status, page, pages, pct, markers, error } = entry;
  const sz = formatSize(size);
  const pc = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
  const mk = plural(markers || 0, "marker", "markers");
  switch (status) {
    case "ready":
      if (kind === "pdf") return { chip: "Ready", tone: "neutral", detail: `PDF, ${sz}. Scanned pages are read with OCR, which is slower.` };
      if (kind === "photo" && heic) return { chip: "Ready", tone: "warn", detail: `HEIC photo, ${sz}. Read with OCR. Some browsers cannot open HEIC; if this one fails, use a JPG or a screenshot.` };
      if (kind === "photo") return { chip: "Ready", tone: "neutral", detail: `Photo, ${sz}. Read with OCR (text recognition), which is slower than a PDF.` };
      return { chip: "Ready", tone: "neutral", detail: `Text file, ${sz}.` };
    case "unsupported":
      return { chip: "Cannot read", tone: "bad", detail: "This type of file cannot be read here. Use a PDF, a photo or a text file." };
    case "waiting":
      return { chip: "Waiting", tone: "neutral", detail: "Waiting for the file before it." };
    case "reading":
      return { chip: "Reading", tone: "busy", detail: kind === "pdf" && page ? `Reading page ${page} of ${pages}` : "Opening the file" };
    case "engine":
      return { chip: "Getting the reader", tone: "busy", detail: "Getting the text reader. One-time download; your file is not sent." };
    case "ocr":
      return kind === "pdf"
        ? { chip: "OCR", tone: "busy", detail: `Page ${page} of ${pages} is a scan. Reading it with OCR, ${pc}%` }
        : { chip: "OCR", tone: "busy", detail: `Reading the photo with OCR, ${pc}%` };
    case "done":
      if (kind === "pdf") {
        const ocr = entry.ocrPages || 0;
        const note = !ocr ? "" : ocr >= (pages || 0) ? ", read with OCR" : `, ${ocr} read with OCR`;
        return { chip: "Done", tone: "good", detail: `Read. ${plural(pages || 0, "page", "pages")}${note}. ${mk} found in this file.` };
      }
      if (kind === "photo") return { chip: "Done", tone: "good", detail: `Read with OCR. ${mk} found in this file.` };
      return { chip: "Done", tone: "good", detail: `Read. ${mk} found in this file.` };
    case "empty":
      return kind === "photo"
        ? { chip: "No markers", tone: "warn", detail: "Read, but no markers found. Try a sharper photo, or paste the text." }
        : { chip: "No markers", tone: "warn", detail: "Read, but no markers found. If it is a report, try pasting its text." };
    case "failed":
      if (heic) return { chip: "Could not read", tone: "bad", detail: "This browser could not open this HEIC photo. Try a JPG or a screenshot of it." };
      return { chip: "Could not read", tone: "bad", detail: `Could not read this file: ${clean(error) || "an unexpected problem"}. The other files are fine. Try pasting its text.` };
    default:
      return { chip: "Ready", tone: "neutral", detail: "" };
  }
}

// One sentence under the keel rule once a batch has run. "markers" is the combined count.
export function summaryText({ total, read, failed, markers }) {
  const files = (n) => plural(n, "file", "files");
  const mk = plural(markers || 0, "marker", "markers");
  if (!read) return "No text could be read from these files. Try the Paste text tab instead. Nothing was uploaded.";
  if (!failed) return `Read ${files(total)} in this browser. ${mk} found. Nothing was uploaded.`;
  return `Read ${read} of ${files(total)} in this browser. ${mk} found. ${failed} could not be read. Nothing was uploaded.`;
}

export function readButtonLabel(nReady, hasRun) {
  return `Read ${nReady} ${hasRun ? "new " : ""}${nReady === 1 ? "file" : "files"}`;
}

export const readingLabel = (i, n) => `Reading file ${i} of ${n}`;

// Strings for the polite live region. None carries a percentage: progress is never announced.
export const announce = {
  added: (n, label) => `${plural(n, "file", "files")} added. Press ${label} to start.`,
  duplicate: (name) => `Already in the list: ${name}.`,
  start: (i, n, name) => `Reading file ${i} of ${n}: ${name}.`,
  engine: () => "Getting the text reader. One-time download.",
  result: (name, chip) => `${name}: ${chip}.`,
  end: (s) => summaryText(s),
};

// Small labels the page uses around the list.
export const LABELS = {
  remove: (name) => `Remove ${name}`,
  tryAgain: "Try again",
  seeResults: "See what it found",
  release: "Release to add",
  typeLabel: (kind) => KIND_LABEL[kind] || "File",
  badge: (kind) => ({ pdf: "PDF", photo: "Photo", text: "Text" })[kind] || "File",
  glyph: { good: "✓", warn: "!", bad: "✕", busy: "↻", neutral: "•" },
  ocrFail: "the text reader could not load. Check the connection",
};
