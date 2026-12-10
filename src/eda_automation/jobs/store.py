"""Thread-safe atomic filesystem store for simulation job metadata and artifacts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from typing import Any

from eda_automation.core.exceptions import JobNotFoundError
from eda_automation.jobs.models import ArtifactInfo, JobRecord, JobStatus, utc_now_iso

INTERNAL_JOB_FILES = frozenset(
    {
        "request.json",
        "status.json",
        "status.json.tmp",
        "result.json",
        "result.json.tmp",
        "error.json",
        "error.json.tmp",
        "worker.log",
    }
)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically so concurrent readers never observe partial content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp")
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


class JobStore:
    """Persists each job inside ``<jobs_dir>/<job_id>/`` with atomic JSON updates."""

    def __init__(self, jobs_dir: Path) -> None:
        self._jobs_dir = jobs_dir.resolve()
        self._jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @property
    def jobs_dir(self) -> Path:
        return self._jobs_dir

    def job_dir(self, job_id: str) -> Path:
        if not job_id or Path(job_id).name != job_id or "/" in job_id or "\\" in job_id:
            raise JobNotFoundError(f"Invalid job_id '{job_id}'.")
        return self._jobs_dir / job_id

    def create(self, record: JobRecord) -> Path:
        """Create job workspace directory and persist initial request & status files."""
        with self._lock:
            directory = self.job_dir(record.job_id)
            directory.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                directory / "request.json",
                {
                    "job_id": record.job_id,
                    "workflow": record.workflow,
                    "params": record.params,
                    "hide_gui": record.hide_gui,
                    "timeout_seconds": record.timeout_seconds,
                },
            )
            atomic_write_json(directory / "status.json", record.model_dump())
            return directory

    def save(self, record: JobRecord) -> JobRecord:
        """Persist updated job record atomically."""
        with self._lock:
            directory = self.job_dir(record.job_id)
            directory.mkdir(parents=True, exist_ok=True)
            atomic_write_json(directory / "status.json", record.model_dump())
            return record

    def get(self, job_id: str) -> JobRecord:
        """Load a job record by ID or raise :class:`JobNotFoundError`."""
        with self._lock:
            status_path = self.job_dir(job_id) / "status.json"
            if not status_path.is_file():
                raise JobNotFoundError(f"Job '{job_id}' not found.")
            raw = json.loads(status_path.read_text(encoding="utf-8"))
            return JobRecord.model_validate(raw)

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[JobRecord]:
        """Return recent jobs sorted newest-first."""
        with self._lock:
            records: list[JobRecord] = []
            if not self._jobs_dir.is_dir():
                return records
            for entry in self._jobs_dir.iterdir():
                status_file = entry / "status.json"
                if not entry.is_dir() or not status_file.is_file():
                    continue
                try:
                    record = JobRecord.model_validate(
                        json.loads(status_file.read_text(encoding="utf-8"))
                    )
                except Exception:
                    continue
                if status is not None and record.status != status:
                    continue
                records.append(record)

            records.sort(key=lambda r: r.created_at, reverse=True)
            return records[:limit]

    def scan_artifacts(self, job_id: str) -> list[ArtifactInfo]:
        """List all generated downloadable artifact files inside a job directory."""
        directory = self.job_dir(job_id)
        if not directory.is_dir():
            return []
        artifacts: list[ArtifactInfo] = []
        for child in sorted(directory.iterdir(), key=lambda p: p.name):
            if not child.is_file() or child.name in INTERNAL_JOB_FILES:
                continue
            artifacts.append(
                ArtifactInfo(
                    filename=child.name,
                    size_bytes=child.stat().st_size,
                    download_path=f"/api/v1/jobs/{job_id}/artifacts/{child.name}",
                )
            )
        return artifacts

    def resolve_artifact_path(self, job_id: str, filename: str) -> Path:
        """Resolve a safe downloadable artifact path inside a job directory."""
        if (
            not filename
            or Path(filename).name != filename
            or filename in INTERNAL_JOB_FILES
            or "/" in filename
            or "\\" in filename
        ):
            raise JobNotFoundError(f"Artifact '{filename}' is invalid or unavailable.")

        directory = self.job_dir(job_id).resolve()
        if not directory.is_dir():
            raise JobNotFoundError(f"Job '{job_id}' not found.")

        candidate = (directory / filename).resolve()
        if candidate.parent != directory or not candidate.is_file():
            raise JobNotFoundError(f"Artifact '{filename}' not found for job '{job_id}'.")
        return candidate

    def read_logs(self, job_id: str, max_bytes: int = 200_000) -> str:
        """Read worker stdout/stderr log for ``job_id``."""
        directory = self.job_dir(job_id)
        if not (directory / "status.json").is_file():
            raise JobNotFoundError(f"Job '{job_id}' not found.")
        log_file = directory / "worker.log"
        if not log_file.is_file():
            return ""
        data = log_file.read_bytes()
        if len(data) > max_bytes:
            return "... [truncated] ...\n" + data[-max_bytes:].decode(
                "utf-8", errors="replace"
            )
        return data.decode("utf-8", errors="replace")

    def mark_stale_running_jobs_failed(self) -> int:
        """Mark any leftover ``running``/``queued`` jobs as failed after a server restart."""
        updated = 0
        with self._lock:
            for record in self.list_jobs(limit=1000):
                if record.status in (JobStatus.RUNNING, JobStatus.QUEUED):
                    record.status = JobStatus.FAILED
                    record.finished_at = utc_now_iso()
                    record.error_type = "ServerRestartError"
                    record.error = (
                        "Job was interrupted because the server restarted before completion."
                    )
                    record.worker_pid = None
                    self.save(record)
                    updated += 1
        return updated
