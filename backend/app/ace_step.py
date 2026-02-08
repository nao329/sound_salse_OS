import base64
import io
import json
import math
import os
import time
import uuid
import wave
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import httpx

MOCK_JOBS: Dict[str, float] = {}
MOCK_AUDIO_CACHE: Dict[int, str] = {}


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_extra_params() -> Dict[str, Any]:
    raw = os.getenv("ACE_STEP_EXTRA_PARAMS", "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def _normalize_status(data: Dict[str, Any]) -> str:
    for key in ("status", "state"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    nested = data.get("result") if isinstance(data.get("result"), dict) else {}
    value = nested.get("status") if isinstance(nested, dict) else None
    if isinstance(value, str) and value:
        return value
    return "unknown"


def _normalize_audio_url(path: Optional[str], base_url: str) -> Optional[str]:
    if not path:
        return None
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if not base_url:
        return path
    if path.startswith("/"):
        return f"{base_url}{path}"
    return f"{base_url}/{path}"


def _extract_audio_fields(data: Dict[str, Any], base_url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    audio_url = None
    audio_base64 = None
    audio_mime = None

    for key in ("audio_url", "audioUrl", "url"):
        value = data.get(key)
        if isinstance(value, str) and value:
            audio_url = value
            break

    for key in ("audio_base64", "audioBase64", "base64", "audio_b64"):
        value = data.get(key)
        if isinstance(value, str) and value:
            audio_base64 = value
            break

    for key in ("audio_mime", "mime", "mime_type", "content_type"):
        value = data.get(key)
        if isinstance(value, str) and value:
            audio_mime = value
            break

    for container_key in ("result", "output", "data"):
        nested = data.get(container_key)
        if not isinstance(nested, dict):
            continue
        if audio_url is None:
            paths = nested.get("audio_paths")
            if isinstance(paths, list) and paths:
                first = next((p for p in paths if isinstance(p, str) and p), None)
                audio_url = _normalize_audio_url(first, base_url)
        if audio_url is None:
            for key in ("first_audio_path", "second_audio_path"):
                value = nested.get(key)
                if isinstance(value, str) and value:
                    audio_url = _normalize_audio_url(value, base_url)
                    break
        if audio_url is None:
            for key in ("audio_url", "audioUrl", "url"):
                value = nested.get(key)
                if isinstance(value, str) and value:
                    audio_url = _normalize_audio_url(value, base_url)
                    break
        if audio_base64 is None:
            for key in ("audio_base64", "audioBase64", "base64", "audio_b64"):
                value = nested.get(key)
                if isinstance(value, str) and value:
                    audio_base64 = value
                    break
        if audio_mime is None:
            for key in ("audio_mime", "mime", "mime_type", "content_type"):
                value = nested.get(key)
                if isinstance(value, str) and value:
                    audio_mime = value
                    break

    if audio_url:
        audio_url = _normalize_audio_url(audio_url, base_url)

    return audio_url, audio_base64, audio_mime


def _extract_progress(data: Dict[str, Any]) -> Optional[float]:
    for key in ("progress", "progress_percent", "percent", "pct"):
        value = data.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    nested = data.get("result") if isinstance(data.get("result"), dict) else {}
    if isinstance(nested, dict):
        for key in ("progress", "progress_percent", "percent", "pct"):
            value = nested.get(key)
            if isinstance(value, (int, float)):
                return float(value)
    return None


def _extract_error(data: Dict[str, Any]) -> Optional[str]:
    for key in ("error", "message", "detail"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    nested = data.get("result") if isinstance(data.get("result"), dict) else {}
    if isinstance(nested, dict):
        for key in ("error", "message", "detail"):
            value = nested.get(key)
            if isinstance(value, str) and value:
                return value
    return None


def _get_mock_audio_base64(duration_seconds: int) -> str:
    cached = MOCK_AUDIO_CACHE.get(duration_seconds)
    if cached:
        return cached

    sample_rate = 8000
    num_samples = int(duration_seconds * sample_rate)
    amplitude = int(0.22 * 32767)
    frequency = 440.0
    pcm = bytearray()
    for i in range(num_samples):
        sample = int(amplitude * math.sin(2 * math.pi * frequency * i / sample_rate))
        pcm.extend(sample.to_bytes(2, byteorder="little", signed=True))

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    MOCK_AUDIO_CACHE[duration_seconds] = encoded
    return encoded


@dataclass
class AceStepClient:
    base_url: str
    api_key: Optional[str]
    duration_seconds: int
    prompt_field: str
    duration_field: str
    audio_format: str
    thinking: bool
    use_format: bool
    extra_params: Dict[str, Any]
    timeout_seconds: float
    mock: bool

    @classmethod
    def from_env(cls) -> "AceStepClient":
        base_url = os.getenv("ACE_STEP_BASE_URL", "").strip()
        api_key = os.getenv("ACE_STEP_API_KEY")
        duration = int(os.getenv("ACE_STEP_DURATION_SECONDS", "60"))
        prompt_field = os.getenv("ACE_STEP_PROMPT_FIELD", "prompt")
        duration_field = os.getenv("ACE_STEP_DURATION_FIELD", "audio_duration")
        audio_format = os.getenv("ACE_STEP_AUDIO_FORMAT", "mp3").strip() or "mp3"
        thinking = _env_bool("ACE_STEP_THINKING", default=False)
        use_format = _env_bool("ACE_STEP_USE_FORMAT", default=False)
        timeout_seconds = float(os.getenv("ACE_STEP_TIMEOUT_SECONDS", "30"))
        extra_params = _parse_extra_params()
        mock = _env_bool("ACE_STEP_MOCK", default=False)

        if not base_url and not mock:
            raise RuntimeError("ACE_STEP_BASE_URL is required unless ACE_STEP_MOCK=1.")

        return cls(
            base_url=base_url.rstrip("/"),
            api_key=api_key,
            duration_seconds=duration,
            prompt_field=prompt_field,
            duration_field=duration_field,
            audio_format=audio_format,
            thinking=thinking,
            use_format=use_format,
            extra_params=extra_params,
            timeout_seconds=timeout_seconds,
            mock=mock,
        )

    async def create_job(self, prompt: str) -> str:
        if self.mock:
            job_id = f"mock-{uuid.uuid4().hex}"
            MOCK_JOBS[job_id] = time.time()
            return job_id

        payload: Dict[str, Any] = {
            self.prompt_field: prompt,
            self.duration_field: self.duration_seconds,
            "audio_format": self.audio_format,
            "lyrics": "",
        }
        if self.thinking:
            payload["thinking"] = True
        if self.use_format:
            payload["use_format"] = True
        payload.update(self.extra_params)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(f"{self.base_url}/v1/music/generate", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        for key in ("job_id", "id"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value

        nested = data.get("data") if isinstance(data.get("data"), dict) else {}
        value = nested.get("job_id") if isinstance(nested, dict) else None
        if isinstance(value, str) and value:
            return value

        raise RuntimeError("ACE-Step response missing job_id.")

    async def get_job(self, job_id: str) -> Dict[str, Any]:
        if self.mock:
            started_at = MOCK_JOBS.get(job_id, time.time())
            elapsed = time.time() - started_at
            if elapsed < 1:
                status = "queued"
            elif elapsed < 4:
                status = "running"
            else:
                status = "succeeded"

            response: Dict[str, Any] = {
                "job_id": job_id,
                "status": status,
                "progress": min(elapsed / 4, 1.0),
            }
            if status == "succeeded":
                response["audio_base64"] = _get_mock_audio_base64(self.duration_seconds)
                response["audio_mime"] = "audio/wav"
            return response

        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(f"{self.base_url}/v1/jobs/{job_id}", headers=headers)
            response.raise_for_status()
            data = response.json()

        status = _normalize_status(data)
        audio_url, audio_base64, audio_mime = _extract_audio_fields(data, self.base_url)
        progress = _extract_progress(data)
        error = _extract_error(data)

        if progress is None:
            if status == "queued":
                progress = 10
            elif status == "running":
                progress = 60
            elif status == "succeeded":
                progress = 100

        return {
            "job_id": job_id,
            "status": status,
            "audio_url": audio_url,
            "audio_base64": audio_base64,
            "audio_mime": audio_mime,
            "progress": progress,
            "error": error,
            "queue_position": data.get("queue_position"),
            "eta_seconds": data.get("eta_seconds"),
        }
