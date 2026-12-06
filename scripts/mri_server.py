#!/usr/bin/env python3
"""Small upload service for the browser MRI review tab."""
from __future__ import annotations

import argparse
import os
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from scripts.mri_pipeline import build_summary, write_outputs
except ModuleNotFoundError:  # Running as `python3 scripts/mri_server.py`.
    from mri_pipeline import build_summary, write_outputs

try:
    from fastapi import FastAPI, File, HTTPException, UploadFile
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
except ImportError as exc:  # pragma: no cover - exercised when the optional extra is absent
    raise SystemExit("Install the web extra first: pip install -e '.[imaging,web]'") from exc


ROOT = Path(__file__).resolve().parents[1]
JOBS = ROOT / "out" / "mri-jobs"
MAX_FILES = 200
MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024
executor = ThreadPoolExecutor(max_workers=2)
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
app = FastAPI(title="Second Look MRI review")
allowed_origins = [
    origin.strip()
    for origin in os.environ.get(
        "MRI_ALLOWED_ORIGINS",
        "https://wilsonwu-ai.github.io",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "service": "second-look-mri"}


def _set_job(job_id: str, **values) -> None:
    with jobs_lock:
        jobs[job_id].update(values)


def _run_job(job_id: str, input_dir: Path, report_dir: Path) -> None:
    try:
        files = [p for p in input_dir.rglob("*") if p.is_file()]
        summary = build_summary(files, "browser upload")
        write_outputs(summary, report_dir)
        shutil.rmtree(input_dir, ignore_errors=True)
        _set_job(job_id, status="complete", report_url=f"/api/mri/jobs/{job_id}/report")
    except Exception as exc:
        shutil.rmtree(input_dir, ignore_errors=True)
        _set_job(job_id, status="failed", error=str(exc))


@app.post("/api/mri/jobs", status_code=202)
async def create_job(files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "select at least one scan or report")
    if len(files) > MAX_FILES:
        raise HTTPException(413, f"too many files; maximum is {MAX_FILES}")
    job_id = uuid.uuid4().hex
    input_dir = JOBS / job_id / "input"
    report_dir = JOBS / job_id / "report"
    input_dir.mkdir(parents=True, exist_ok=False)
    report_dir.mkdir(parents=True, exist_ok=False)
    total = 0
    try:
        for upload in files:
            name = Path(upload.filename or "scan").name
            if not name or name in {".", ".."}:
                raise HTTPException(400, "an uploaded file has no usable filename")
            target = input_dir / name
            if target.exists():
                target = input_dir / f"{target.stem}-{uuid.uuid4().hex[:8]}{target.suffix}"
            with target.open("wb") as stream:
                while chunk := await upload.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_FILE_BYTES:
                        raise HTTPException(413, "upload is larger than the 2 GB limit")
                    stream.write(chunk)
            await upload.close()
    except Exception:
        shutil.rmtree(JOBS / job_id, ignore_errors=True)
        raise
    with jobs_lock:
        jobs[job_id] = {"status": "queued"}
    executor.submit(_run_job, job_id, input_dir, report_dir)
    return {
        "job_id": job_id,
        "status_url": f"/api/mri/jobs/{job_id}",
        "report_url": f"/api/mri/jobs/{job_id}/report",
    }


@app.get("/api/mri/jobs/{job_id}")
def job_status(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "MRI job not found")
    return {"job_id": job_id, **job}


@app.get("/api/mri/jobs/{job_id}/report")
def job_report(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
    report = JOBS / job_id / "report" / "summary.html"
    if job is None or job.get("status") != "complete" or not report.is_file():
        raise HTTPException(404, "MRI summary is not ready")
    return FileResponse(report, media_type="text/html")


# The same origin serves the existing static project page and the upload API.
app.mount("/", StaticFiles(directory=ROOT / "docs", html=True), name="site")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    try:
        import uvicorn
    except ImportError as exc:
        raise SystemExit("Install the web extra first: pip install -e '.[imaging,web]'") from exc
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
