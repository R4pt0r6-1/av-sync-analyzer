"""FastAPI web server for A/V Sync Analyzer."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.analyzer import AnalysisError, analyze_video

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "250"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="A/V Sync Analyzer",
    description="Measure audio/video lip-sync offset (ms) from recorded sync test clips.",
    version="1.0.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health")
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
        "max_upload_mb": MAX_UPLOAD_MB,
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/analyze")
async def api_analyze(
    file: UploadFile = File(...),
    audio_threshold: float = Form(0.35),
    visual_threshold: float = Form(0.45),
    max_window_ms: float = Form(500.0),
    roi_fraction: float = Form(0.5),
) -> dict[str, object]:
    suffix = Path(file.filename or "upload.mp4").suffix.lower()
    if not suffix or len(suffix) > 10:
        suffix = ".mp4"

    audio_threshold = max(0.05, min(0.95, audio_threshold))
    visual_threshold = max(0.10, min(0.95, visual_threshold))
    max_window_ms = max(50.0, min(2000.0, max_window_ms))
    roi_fraction = max(0.10, min(1.0, roi_fraction))

    with tempfile.TemporaryDirectory(prefix="avsync_") as tmpdir:
        tmp_path = Path(tmpdir) / f"clip{suffix}"
        written = 0
        try:
            with tmp_path.open("wb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"File exceeds {MAX_UPLOAD_MB} MB limit.",
                        )
                    out.write(chunk)
        finally:
            await file.close()

        if written == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        try:
            result = analyze_video(
                tmp_path,
                audio_threshold=audio_threshold,
                visual_threshold=visual_threshold,
                max_window_ms=max_window_ms,
                roi_fraction=roi_fraction,
            )
            return result
        except AnalysisError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Unexpected analysis error: {exc}") from exc
