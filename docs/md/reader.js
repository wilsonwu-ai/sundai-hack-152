// Second Look MD file reader (browser only). Reads one file in this browser and returns its text.
// Nothing is uploaded: pdf.js and tesseract.js load from a public CDN, and the file itself never leaves the page.
// Adapted from second-look/app.js (pdf.js text layer, OCR for pages with under 40 characters, ONE shared OCR worker).
import { classify } from "../second-look/uploads.js";

const PDFJS = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs";
const PDFJS_WORKER = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";
const TESSERACT = "https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";

const SCAN = /\.(dcm|dicom|nii|nii\.gz)$/i;

let pdfjsLib = null;
let ocrWorker = null; // the creation promise: one worker, made once, reused for every page and photo
let ocrReport = null; // set to the active file's progress reporter while it is being read

function loadScript(src) {
  return new Promise((ok, fail) => {
    if ([...document.scripts].some((s) => s.src === src)) return ok();
    const s = document.createElement("script");
    s.src = src;
    s.onload = ok;
    s.onerror = () => fail(new Error("Could not load " + src));
    document.head.appendChild(s);
  });
}

function getWorker() {
  if (!ocrWorker) {
    ocrWorker = (async () => {
      await loadScript(TESSERACT);
      return window.Tesseract.createWorker("eng", 1, { logger: (m) => ocrReport && ocrReport(m) });
    })().catch(() => { ocrWorker = null; throw new Error("The text reader could not load. Check the connection."); });
  }
  return ocrWorker;
}

async function ocrCanvas(canvas, st) {
  if (!ocrWorker) st.onProgress({ stage: "engine", page: st.page, pages: st.pages, pct: 0 });
  const worker = await getWorker();
  ocrReport = (m) => {
    if (m && m.status === "recognizing text") st.onProgress({ stage: "ocr", page: st.page, pages: st.pages, pct: Math.round((m.progress || 0) * 100) });
  };
  st.onProgress({ stage: "ocr", page: st.page, pages: st.pages, pct: 0 });
  try {
    const { data } = await worker.recognize(canvas);
    return data.text;
  } finally {
    ocrReport = null;
  }
}

async function ocrPage(page, st) {
  const vp = page.getViewport({ scale: 2.2 });
  const c = document.createElement("canvas");
  c.width = vp.width;
  c.height = vp.height;
  await page.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
  return ocrCanvas(c, st);
}

async function pdfText(file, st) {
  if (!pdfjsLib) {
    pdfjsLib = await import(PDFJS);
    pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS_WORKER;
  }
  const doc = await pdfjsLib.getDocument({ data: await file.arrayBuffer() }).promise;
  st.pages = doc.numPages;
  let out = "";
  for (let i = 1; i <= doc.numPages; i++) {
    st.page = i;
    st.onProgress({ stage: "page", page: i, pages: doc.numPages, pct: Math.round(((i - 1) / doc.numPages) * 100) });
    const page = await doc.getPage(i);
    const tc = await page.getTextContent();
    let t = tc.items.map((it) => it.str + (it.hasEOL ? "\n" : " ")).join("");
    if (t.replace(/\s/g, "").length < 40) { t = await ocrPage(page, st); st.ocrPages++; }
    out += t + "\n";
  }
  return out;
}

async function photoText(file, heic, st) {
  let bmp;
  try {
    bmp = await createImageBitmap(file);
  } catch (e) {
    if (heic) throw new Error("heic");
    throw e;
  }
  const c = document.createElement("canvas");
  c.width = bmp.width;
  c.height = bmp.height;
  c.getContext("2d").drawImage(bmp, 0, 0);
  st.pages = 1;
  st.page = 1;
  st.ocrPages = 1;
  return ocrCanvas(c, st);
}

// kind "scan": a scan file is listed, never read. Anything else is read here and returned as text.
export async function readFile(file, { onProgress = () => {} } = {}) {
  if (SCAN.test(String(file?.name || ""))) return { kind: "scan", text: "", pages: 0, ocrPages: 0 };
  const { kind, heic } = classify({ name: file?.name, type: file?.type });
  if (kind === "unsupported") throw new Error("unsupported");
  const st = { onProgress, page: 0, pages: 0, ocrPages: 0 };
  let text = "";
  if (kind === "pdf") text = await pdfText(file, st);
  else if (kind === "photo") text = await photoText(file, heic, st);
  else text = await file.text();
  return { kind, text, pages: st.pages, ocrPages: st.ocrPages };
}
