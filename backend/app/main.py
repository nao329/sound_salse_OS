import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pypdf import PdfReader

from .ace_step import AceStepClient

MAX_SUMMARY_CHARS = 2000

app = FastAPI(title="SoundSalesOS API")

allowed_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _clean_text(text: str) -> str:
    cleaned = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    if len(cleaned) > MAX_SUMMARY_CHARS:
        return cleaned[:MAX_SUMMARY_CHARS] + "..."
    return cleaned


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "cp932", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def _extract_pdf_text(path: str) -> str:
    reader = PdfReader(path)
    pages = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text:
            pages.append(text)
    return "\n".join(pages)


def _dummy_caption(filename: Optional[str]) -> str:
    name = filename or "uploaded image"
    return f"Image content from {name}."


def _build_music_brief(purpose: str, source_summary: str, duration_seconds: int) -> str:
    lines = [
        "Generate instrumental background music.",
        f"Purpose: {purpose}",
        f"Source summary: {source_summary}",
        f"Duration: {duration_seconds} seconds.",
        "Style: no vocals, smooth transitions, avoid harsh dynamics.",
    ]
    return "\n".join(lines)


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True}


@app.post("/api/generate")
async def generate(
    purpose: str = Form(...),
    file: UploadFile = File(...),
) -> dict:
    purpose = (purpose or "").strip()
    if not purpose:
        raise HTTPException(status_code=400, detail="purpose is required")

    if not file.filename:
        raise HTTPException(status_code=400, detail="file is required")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="file is empty")

    ext = Path(file.filename).suffix.lower()
    content_type = (file.content_type or "").lower()

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(data)
            temp_path = tmp.name

        if ext == ".pdf" or content_type == "application/pdf":
            extracted = _extract_pdf_text(temp_path)
            source_summary = _clean_text(extracted or "No text extracted from PDF.")
        elif ext == ".txt" or content_type.startswith("text/"):
            extracted = _decode_text(data)
            source_summary = _clean_text(extracted or "No text extracted from text file.")
        elif content_type.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp"}:
            source_summary = _dummy_caption(file.filename)
        else:
            raise HTTPException(
                status_code=400,
                detail="Unsupported file type. Use image, PDF, or text.",
            )
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

    client = AceStepClient.from_env()
    brief = _build_music_brief(purpose, source_summary, client.duration_seconds)
    job_id = await client.create_job(brief)

    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict:
    client = AceStepClient.from_env()
    return await client.get_job(job_id)
