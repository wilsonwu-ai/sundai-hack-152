#!/usr/bin/env python3
"""Import MRI files from disk or Google Drive and create a review summary.

This is intentionally conservative: it inspects imaging metadata and summarizes
the supplied radiology text. It does not diagnose a patient or infer findings
from pixels.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


DRIVE_API = "https://www.googleapis.com/drive/v3"
REPORT_EXTENSIONS = {".txt", ".text", ".pdf"}
NIFTI_EXTENSIONS = {".nii", ".nii.gz"}


def _json_request(url: str, token: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Google Drive request failed ({exc.code}); check the access token and permissions") from exc


def _download(url: str, target: Path, token: str | None = None) -> None:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req) as response, target.open("wb") as out:
        shutil.copyfileobj(response, out)


def _drive_files(file_id: str, token: str) -> list[dict]:
    meta = _json_request(f"{DRIVE_API}/files/{urllib.parse.quote(file_id)}"
                         "?fields=id,name,mimeType,size,parents,modifiedTime", token)
    if meta["mimeType"] != "application/vnd.google-apps.folder":
        return [meta]
    query = urllib.parse.urlencode({
        "q": f"'{file_id}' in parents and trashed = false",
        "fields": "files(id,name,mimeType,size,parents,modifiedTime),nextPageToken",
        "pageSize": "1000",
    })
    files = _json_request(f"{DRIVE_API}/files?{query}", token).get("files", [])
    return files


def import_drive(file_id: str, token: str, destination: Path) -> list[Path]:
    destination.mkdir(parents=True, exist_ok=True)
    downloaded = []
    for meta in _drive_files(file_id, token):
        if meta["mimeType"] == "application/vnd.google-apps.folder":
            continue
        if meta["mimeType"].startswith("application/vnd.google-apps."):
            continue
        name = Path(meta["name"]).name
        target = destination / name
        _download(f"{DRIVE_API}/files/{urllib.parse.quote(meta['id'])}?alt=media", target, token)
        downloaded.append(target)
    if not downloaded:
        raise ValueError("the Drive selection contained no downloadable medical files")
    return downloaded


def _is_nifti(path: Path) -> bool:
    return path.name.lower().endswith((".nii", ".nii.gz"))


def _read_report(path: Path) -> str:
    if path.suffix.lower() in {".txt", ".text"}:
        return path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".pdf":
        try:
            result = subprocess.run(
                ["pdftotext", "-q", str(path), "-"],
                check=True, capture_output=True, text=True,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("PDF report found, but pdftotext is not installed") from exc
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"could not extract text from report {path.name}") from exc
        return result.stdout
    raise ValueError(f"unsupported report format: {path}")


def inspect_dicom(path: Path) -> dict:
    try:
        import pydicom
    except ImportError as exc:
        raise RuntimeError("DICOM support requires pydicom; install with `pip install pydicom`") from exc
    try:
        ds = pydicom.dcmread(path, stop_before_pixels=True, force=True)
    except Exception as exc:
        raise ValueError(f"{path.name} is not a readable DICOM file") from exc
    return {
        "file": path.name,
        "modality": str(getattr(ds, "Modality", "")),
        "series_description": str(getattr(ds, "SeriesDescription", "")),
        "study_date": str(getattr(ds, "StudyDate", "")),
        "rows": int(ds.Rows) if hasattr(ds, "Rows") else None,
        "columns": int(ds.Columns) if hasattr(ds, "Columns") else None,
        "slice_thickness_mm": _number(getattr(ds, "SliceThickness", None)),
        "pixel_spacing_mm": [_number(x) for x in getattr(ds, "PixelSpacing", [])] or None,
        "patient_fields_omitted": True,
    }


def inspect_nifti(path: Path) -> dict:
    try:
        import nibabel as nib
    except ImportError as exc:
        raise RuntimeError("NIfTI support requires nibabel; install with `pip install nibabel`") from exc
    try:
        image = nib.load(str(path))
    except Exception as exc:
        raise ValueError(f"{path.name} is not a readable NIfTI file") from exc
    return {
        "file": path.name,
        "shape": [int(x) for x in image.shape],
        "voxel_sizes_mm": [float(x) for x in image.header.get_zooms()[:len(image.shape)]],
        "dtype": str(image.header.get_data_dtype()),
        "orientation": "".join(nib.aff2axcodes(image.affine)),
        "patient_fields_omitted": True,
    }


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _summarize_reports(reports: list[dict]) -> dict:
    text = "\n\n".join(r["text"] for r in reports).strip()
    normalized = " ".join(text.split())
    keywords = ("impression", "findings", "enhancement", "edema", "mass effect",
                "resection", "recurrence", "progression", "stable")
    relevant = [sentence.strip() for sentence in text.replace("\n", " ").split(".")
                if any(k in sentence.lower() for k in keywords)]
    return {
        "report_count": len(reports),
        "character_count": len(text),
        "relevant_sentences": relevant[:30],
        "text_excerpt": normalized[:2000],
    }


def build_summary(files: list[Path], imported_from: str | None = None) -> dict:
    dicom = []
    nifti = []
    reports = []
    errors = []
    for path in files:
        try:
            if _is_nifti(path):
                nifti.append(inspect_nifti(path))
            elif path.suffix.lower() in REPORT_EXTENSIONS:
                reports.append({"file": path.name, "text": _read_report(path)})
            else:
                dicom.append(inspect_dicom(path))
        except (RuntimeError, ValueError) as exc:
            errors.append({"file": path.name, "error": str(exc)})

    modalities = Counter(x["modality"] for x in dicom if x.get("modality"))
    series = Counter(x["series_description"] for x in dicom if x.get("series_description"))
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "imported_from": imported_from or "local filesystem",
        "scope": "research aid; not a diagnosis or treatment recommendation",
        "imaging": {
            "dicom_file_count": len(dicom),
            "modalities": dict(modalities),
            "series": dict(series),
            "files": dicom[:500],
        },
        "nifti": {"file_count": len(nifti), "files": nifti[:100]},
        "reports": _summarize_reports(reports),
        "limitations": [
            "No diagnosis was inferred from image pixels.",
            "Measurements and report statements require review by the treating radiologist.",
            "No raw patient-identifying DICOM fields are written to this summary.",
        ],
        "errors": errors,
    }


def write_outputs(summary: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    sections = [
        ("Scope", summary["scope"]),
        ("Imaging", json.dumps(summary["imaging"], indent=2)),
        ("NIfTI", json.dumps(summary["nifti"], indent=2)),
        ("Radiology reports", json.dumps(summary["reports"], indent=2)),
        ("Limitations", "\n".join(f"- {x}" for x in summary["limitations"])),
        ("Import errors", json.dumps(summary["errors"], indent=2)),
    ]
    body = "\n".join(f"<h2>{html.escape(title)}</h2><pre>{html.escape(text)}</pre>"
                     for title, text in sections)
    page = f"""<!doctype html><meta charset="utf-8"><title>MRI review summary</title>
<style>body{{font:16px system-ui;max-width:1000px;margin:2rem auto;padding:0 1rem}}
pre{{white-space:pre-wrap;background:#f4f6f8;padding:1rem;border-radius:6px}}
h1{{color:#0a2942}}</style><h1>MRI review summary</h1>{body}"""
    (out / "summary.html").write_text(page, encoding="utf-8")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", nargs="+", help="local files or directories")
    source.add_argument("--drive-id", help="Google Drive file or folder ID")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--access-token", default=os.environ.get("GOOGLE_DRIVE_ACCESS_TOKEN"),
                   help="Google Drive OAuth token (or GOOGLE_DRIVE_ACCESS_TOKEN)")
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    out = Path(args.out)
    try:
        if args.drive_id:
            if not args.access_token:
                raise ValueError("--drive-id requires --access-token or GOOGLE_DRIVE_ACCESS_TOKEN")
            with tempfile.TemporaryDirectory(prefix="mri-import-") as staging:
                files = import_drive(args.drive_id, args.access_token, Path(staging))
                summary = build_summary(files, f"Google Drive selection {args.drive_id}")
                write_outputs(summary, out)
        else:
            files = []
            for value in args.input:
                path = Path(value)
                if path.is_dir():
                    files.extend(p for p in path.rglob("*") if p.is_file())
                elif path.is_file():
                    files.append(path)
                else:
                    raise FileNotFoundError(path)
            if not files:
                raise ValueError("no input files found")
            write_outputs(build_summary(files), out)
        print(f"Wrote {out / 'summary.json'} and {out / 'summary.html'}")
        return 0
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
