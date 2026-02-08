import base64
import io
import json
import math
import os
import time
import uuid
import wave
from dataclasses import dataclass
from typing import Any, Dict, Optional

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

def _join_url(base_url: str, path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if not base_url:
        return path
    if path.startswith("/"):
        return f"{base_url}{path}"
    return f"{base_url}/{path}"


def _normalize_audio_url(path: Optional[str], base_url: str) -> Optional[str]:
    if not path:
        return None
    return _join_url(base_url, path)


def _unwrap_response(data: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise RuntimeError("ACE-Step response is not a JSON object.")
    code = data.get("code")
    error = data.get("error")
    if code is not None and code != 200:
        raise RuntimeError(error or f"ACE-Step returned code {code}.")
    if error:
        raise RuntimeError(error)
    payload = data.get("data")
    if payload is None:
        return data
    if isinstance(payload, dict):
        return payload
    return {"data": payload}


def _map_status(value: Any) -> str:
    if isinstance(value, (int, float)):
        if int(value) == 1:
            return "succeeded"
        if int(value) == 2:
            return "failed"
        if int(value) == 0:
            return "running"
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "succeeded", "success", "done", "completed"}:
            return "succeeded"
        if normalized in {"2", "failed", "error"}:
            return "failed"
        if normalized in {"0", "queued", "running", "processing"}:
            return "running"
    return "unknown"


def _parse_result_payload(value: Any) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict):
            return first
    return None


def _audio_mime_from_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    lowered = url.split("?")[0].lower()
    if lowered.endswith(".mp3"):
        return "audio/mpeg"
    if lowered.endswith(".wav"):
        return "audio/wav"
    if lowered.endswith(".flac"):
        return "audio/flac"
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
    create_endpoint: str
    status_endpoint: str
    api_key_in_body: bool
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
        create_endpoint = os.getenv("ACE_STEP_CREATE_ENDPOINT", "/release_task").strip() or "/release_task"
        status_endpoint = os.getenv("ACE_STEP_STATUS_ENDPOINT", "/query_result").strip() or "/query_result"
        api_key_in_body = _env_bool("ACE_STEP_API_KEY_IN_BODY", default=False)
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
            create_endpoint=create_endpoint,
            status_endpoint=status_endpoint,
            api_key_in_body=api_key_in_body,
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
        if self.api_key and self.api_key_in_body:
            payload["ai_token"] = self.api_key
        payload.update(self.extra_params)

        headers = {"Content-Type": "application/json"}
        if self.api_key and not self.api_key_in_body:
            headers["Authorization"] = f"Bearer {self.api_key}"

        url = _join_url(self.base_url, self.create_endpoint)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        payload = _unwrap_response(data)
        if isinstance(payload, dict) and "data" in payload and isinstance(payload["data"], dict):
            payload = payload["data"]

        for key in ("task_id", "job_id", "id"):
            value = payload.get(key) if isinstance(payload, dict) else None
            if isinstance(value, str) and value:
                return value

        raise RuntimeError("ACE-Step response missing task_id.")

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

        headers: Dict[str, str] = {}
        if self.api_key and not self.api_key_in_body:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: Dict[str, Any] = {"task_id_list": [job_id]}
        if self.api_key and self.api_key_in_body:
            payload["ai_token"] = self.api_key

        url = _join_url(self.base_url, self.status_endpoint)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        payload = _unwrap_response(data)
        results = None
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            results = payload.get("data")
        elif isinstance(payload, list):
            results = payload

        entry: Dict[str, Any] = {}
        if isinstance(results, list) and results:
            matched = next(
                (
                    item
                    for item in results
                    if isinstance(item, dict)
                    and item.get("task_id") == job_id
                ),
                None,
            )
            if isinstance(matched, dict):
                entry = matched
            else:
                entry = results[0] if isinstance(results[0], dict) else {}

        status = _map_status(entry.get("status"))
        progress = None
        if status == "running":
            progress = 30
        elif status == "succeeded":
            progress = 100
        elif status == "failed":
            progress = 0

        audio_url = None
        audio_base64 = None
        audio_mime = None
        error = None

        if status == "succeeded":
            result_payload = _parse_result_payload(entry.get("result"))
            if result_payload:
                for key in ("file", "url", "audio_url", "path"):
                    value = result_payload.get(key)
                    if isinstance(value, str) and value:
                        audio_url = _normalize_audio_url(value, self.base_url)
                        break
                audio_mime = _audio_mime_from_url(audio_url)
        elif status == "failed":
            for key in ("error", "message", "detail"):
                value = entry.get(key)
                if isinstance(value, str) and value:
                    error = value
                    break
            if error is None:
                error = "Generation failed."

        return {
            "job_id": job_id,
            "status": status,
            "audio_url": audio_url,
            "audio_base64": audio_base64,
            "audio_mime": audio_mime,
            "progress": progress,
            "error": error,
            "queue_position": entry.get("queue_position"),
            "eta_seconds": entry.get("eta_seconds"),
        }
