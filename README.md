# SoundSalesOS MVP

This repository implements an MVP web app that generates 60-second background music from an image or document using the ACE-Step API (POST `/release_task` and POST `/query_result`).

## Requirements

- Docker + Docker Compose

## Quick Start

```bash
cp .env.example .env
docker compose up --build
```

Open `http://localhost:3000` in your browser.

## Environment Variables

Backend:

- `ACE_STEP_BASE_URL` (required unless `ACE_STEP_MOCK=1`)
- `ACE_STEP_API_KEY` (optional)
- `ACE_STEP_API_KEY_IN_BODY` (default: `0`, set `1` to send `ai_token` in request body)
- `ACE_STEP_DURATION_SECONDS` (default: `60`)
- `ACE_STEP_PROMPT_FIELD` (default: `prompt`)
- `ACE_STEP_DURATION_FIELD` (default: `audio_duration`)
- `ACE_STEP_AUDIO_FORMAT` (default: `mp3`)
- `ACE_STEP_THINKING` (default: `0`)
- `ACE_STEP_USE_FORMAT` (default: `0`)
- `ACE_STEP_CREATE_ENDPOINT` (default: `/release_task`)
- `ACE_STEP_STATUS_ENDPOINT` (default: `/query_result`)
- `ACE_STEP_EXTRA_PARAMS` (optional JSON string appended to request payload)
- `ACE_STEP_TIMEOUT_SECONDS` (default: `30`)
- `ACE_STEP_MOCK` (default: `1`, returns a silent WAV for local smoke tests)
- `CORS_ALLOW_ORIGINS` (default: `http://localhost:3000`)

Frontend:

- `NEXT_PUBLIC_API_BASE_URL` (default: `http://localhost:8000`)

## API

- `POST /api/generate` (multipart form with `file` and `purpose`)
- `GET /api/jobs/{job_id}` (returns status + audio URL or base64 when ready)

## Notes

- Supported uploads: `png`, `jpg`, `jpeg`, `webp`, `pdf`, `txt`
- PDF text extraction uses `pypdf`.
- Image captions are currently dummy text placeholders (MVP scope).
