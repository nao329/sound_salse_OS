"use client";

import { useEffect, useRef, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
const POLL_INTERVAL_MS = 2000;

type JobResponse = {
  job_id: string;
  status: string;
  audio_url?: string | null;
  audio_base64?: string | null;
  audio_mime?: string | null;
  progress?: number | null;
  error?: string | null;
};

const normalizeProgress = (value?: number | null): number | null => {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return null;
  }
  if (value <= 1) {
    return Math.round(value * 100);
  }
  return Math.min(Math.round(value), 100);
};

const buildAudioSrc = (data: JobResponse): string | null => {
  if (data.audio_url) {
    return data.audio_url;
  }
  if (data.audio_base64) {
    if (data.audio_base64.startsWith("data:")) {
      return data.audio_base64;
    }
    const mime = data.audio_mime || "audio/wav";
    return `data:${mime};base64,${data.audio_base64}`;
  }
  return null;
};

export default function Home() {
  const [purpose, setPurpose] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [audioSrc, setAudioSrc] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const stopPolling = () => {
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  const resetOutput = () => {
    stopPolling();
    setStatus(null);
    setProgress(null);
    setJobId(null);
    setError(null);
    setAudioSrc(null);
  };

  const pollJob = async (id: string) => {
    try {
      const res = await fetch(`${API_BASE}/api/jobs/${id}`);
      if (!res.ok) {
        throw new Error(`Status check failed (${res.status})`);
      }
      const data = (await res.json()) as JobResponse;
      setStatus(data.status);
      setProgress(normalizeProgress(data.progress ?? null));

      if (data.status === "succeeded") {
        const src = buildAudioSrc(data);
        if (src) {
          setAudioSrc(src);
        }
        return;
      }

      if (data.status === "failed") {
        setError(data.error || "Job failed. Please try again.");
        return;
      }

      pollTimerRef.current = setTimeout(() => pollJob(id), POLL_INTERVAL_MS);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Status polling failed.";
      setError(message);
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!file) {
      setError("Please choose an image, PDF, or text file.");
      return;
    }
    if (!purpose.trim()) {
      setError("Please enter a purpose.");
      return;
    }

    resetOutput();
    setSubmitting(true);

    try {
      const formData = new FormData();
      formData.append("purpose", purpose.trim());
      formData.append("file", file);

      const res = await fetch(`${API_BASE}/api/generate`, {
        method: "POST",
        body: formData
      });

      const data = await res.json();
      if (!res.ok) {
        const detail = typeof data?.detail === "string" ? data.detail : "Failed to start job.";
        throw new Error(detail);
      }

      setJobId(data.job_id);
      setStatus(data.status || "queued");
      pollJob(data.job_id);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to start job.";
      setError(message);
    } finally {
      setSubmitting(false);
    }
  };

  useEffect(() => {
    return () => stopPolling();
  }, []);

  return (
    <main className="page">
      <header className="hero">
        <p className="eyebrow">SoundSalesOS MVP</p>
        <h1>Generate BGM from photos or documents.</h1>
        <p className="subtitle">
          Upload an image, PDF, or text file and describe the purpose. The system will create a
          60-second instrumental track and return a playable audio file.
        </p>
      </header>

      <section className="panel-grid">
        <div className="panel">
          <h2>Input</h2>
          <form className="form" onSubmit={handleSubmit}>
            <label className="field">
              <span>Upload (image / PDF / text)</span>
              <input
                type="file"
                accept=".png,.jpg,.jpeg,.webp,.pdf,.txt"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </label>
            <label className="field">
              <span>Purpose</span>
              <input
                type="text"
                value={purpose}
                onChange={(event) => setPurpose(event.target.value)}
                placeholder="e.g. Product launch teaser, calm brand story"
              />
            </label>
            <button type="submit" disabled={submitting}>
              {submitting ? "Starting..." : "Generate BGM"}
            </button>
            <button type="button" className="ghost" onClick={resetOutput}>
              Reset
            </button>
          </form>
        </div>

        <div className="panel">
          <h2>Status</h2>
          <div className="status-card">
            {jobId ? (
              <>
                <div className="status-row">
                  <span className={`badge ${status ?? "idle"}`}>{status ?? "idle"}</span>
                  <span className="job-id">Job: {jobId}</span>
                </div>
                <div className="progress-track">
                  <div
                    className="progress-bar"
                    style={{ width: `${progress ?? 20}%` }}
                  />
                </div>
                <p className="progress-label">
                  {progress !== null ? `${progress}%` : "Waiting for updates..."}
                </p>
              </>
            ) : (
              <p className="empty">Submit a file to start generating music.</p>
            )}
            {error && <p className="error">{error}</p>}
          </div>
        </div>

        <div className="panel">
          <h2>Playback</h2>
          {audioSrc ? (
            <div className="player">
              <audio controls src={audioSrc} />
              <a className="download" href={audioSrc} download="bgm.wav">
                Download audio
              </a>
            </div>
          ) : (
            <p className="empty">Audio will appear here once the job succeeds.</p>
          )}
        </div>
      </section>
    </main>
  );
}
