"""Background job queue and isolated subprocess runner with process-tree cleanup."""

from __future__ import annotations

from collections.abc import Callable
import json
import logging
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from typing import Any
import uuid

import psutil

from eda_automation.core.config import Settings, get_settings
from eda_automation.jobs.models import JobRecord, JobStatus, utc_now_iso
from eda_automation.jobs.store import JobStore
from eda_automation.workflows.registry import validate_workflow_params

logger = logging.getLogger(__name__)

CommandBuilder = Callable[[Path], list[str]]


def _default_command_builder(job_dir: Path) -> list[str]:
    return [
        sys.executable,
        "-m",
        "eda_automation.jobs.worker_entry",
        str(job_dir),
    ]


def terminate_process_tree(pid: int, grace_seconds: float = 3.0) -> None:
    """Terminate a worker subprocess and all spawned child processes (e.g., fdtd-solutions)."""
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return

    children = parent.children(recursive=True)
    targets = [*children, parent]
    for proc in targets:
        try:
            proc.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    _, alive = psutil.wait_procs(targets, timeout=grace_seconds)
    for proc in alive:
        try:
            proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass


class JobManager:
    """Manages queued simulation jobs executed inside isolated worker subprocesses."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        store: JobStore | None = None,
        command_builder: CommandBuilder | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._store = store or JobStore(self._settings.ensure_jobs_dir())
        self._command_builder = command_builder or _default_command_builder

        self._queue: queue.Queue[str | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._workers: list[threading.Thread] = []

        self._state_lock = threading.RLock()
        self._active_procs: dict[str, subprocess.Popen[bytes]] = {}
        self._cancelled_ids: set[str] = set()
        self._started = False

    @property
    def store(self) -> JobStore:
        return self._store

    @property
    def settings(self) -> Settings:
        return self._settings

    def start(self) -> None:
        """Start background worker threads and mark stale jobs from prior crashes."""
        with self._state_lock:
            if self._started:
                return
            stale_count = self._store.mark_stale_running_jobs_failed()
            if stale_count:
                logger.warning(
                    "Marked %d stale job(s) from prior server session as failed",
                    stale_count,
                )

            self._stop_event.clear()
            for idx in range(self._settings.max_concurrent_jobs):
                worker = threading.Thread(
                    target=self._worker_loop,
                    name=f"eda-job-worker-{idx + 1}",
                    daemon=True,
                )
                worker.start()
                self._workers.append(worker)
            self._started = True
            logger.info(
                "JobManager started with %d worker(s); jobs_dir=%s",
                len(self._workers),
                self._store.jobs_dir,
            )

    def stop(self, timeout: float = 5.0) -> None:
        """Stop accepting work, terminate active solver processes, and join worker threads."""
        with self._state_lock:
            if not self._started:
                return
            self._stop_event.set()
            active_items = list(self._active_procs.items())
            for _ in self._workers:
                self._queue.put(None)

        for job_id, proc in active_items:
            logger.warning("Terminating active job '%s' (pid=%s) during shutdown", job_id, proc.pid)
            terminate_process_tree(proc.pid)

        for worker in self._workers:
            worker.join(timeout=timeout)

        with self._state_lock:
            self._workers.clear()
            self._active_procs.clear()
            self._started = False
            logger.info("JobManager stopped")

    def queue_stats(self) -> dict[str, int]:
        """Return live worker concurrency and queued/running job counts."""
        with self._state_lock:
            running_count = len(self._active_procs)
        queued_count = len(self._store.list_jobs(status=JobStatus.QUEUED, limit=500))
        return {
            "max_concurrent_jobs": self._settings.max_concurrent_jobs,
            "running_jobs": running_count,
            "queued_jobs": queued_count,
        }

    def submit_job(
        self,
        *,
        workflow: str,
        params: dict[str, Any] | None = None,
        hide_gui: bool | None = None,
        timeout_seconds: int | None = None,
    ) -> JobRecord:
        """Validate workflow inputs immediately, persist job record, and enqueue for execution."""
        validated = validate_workflow_params(workflow, params or {})
        effective_hide = True if hide_gui is None else bool(hide_gui)
        effective_timeout = (
            self._settings.job_timeout_seconds
            if timeout_seconds is None
            else int(timeout_seconds)
        )

        job_id = uuid.uuid4().hex[:16]
        record = JobRecord(
            job_id=job_id,
            workflow=workflow,
            status=JobStatus.QUEUED,
            params=validated.model_dump(),
            hide_gui=effective_hide,
            timeout_seconds=effective_timeout,
        )
        self._store.create(record)
        self._queue.put(job_id)
        logger.info("Queued simulation job '%s' (workflow=%s)", job_id, workflow)
        return record

    def get_job(self, job_id: str) -> JobRecord:
        return self._store.get(job_id)

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[JobRecord]:
        return self._store.list_jobs(status=status, limit=limit)

    def cancel_job(self, job_id: str) -> JobRecord:
        """Cancel a queued job or terminate a running job subprocess tree."""
        record = self._store.get(job_id)
        if record.status in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED):
            return record

        with self._state_lock:
            self._cancelled_ids.add(job_id)
            proc = self._active_procs.get(job_id)

        if proc is not None:
            logger.info("Cancelling running job '%s' (pid=%s)", job_id, proc.pid)
            terminate_process_tree(proc.pid)

        record = self._store.get(job_id)
        if record.status in (JobStatus.QUEUED, JobStatus.RUNNING):
            record.status = JobStatus.CANCELLED
            record.finished_at = utc_now_iso()
            record.error_type = "JobCancelled"
            record.error = "Job was cancelled by client request."
            record.worker_pid = None
            record.artifacts = self._store.scan_artifacts(job_id)
            self._store.save(record)

        return self._store.get(job_id)

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                job_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if job_id is None:
                self._queue.task_done()
                break

            try:
                self._execute_single_job(job_id)
            except Exception:
                logger.exception("Unexpected error in worker loop for job '%s'", job_id)
            finally:
                self._queue.task_done()

    def _execute_single_job(self, job_id: str) -> None:
        with self._state_lock:
            if job_id in self._cancelled_ids:
                return

        record = self._store.get(job_id)
        if record.status != JobStatus.QUEUED:
            return

        job_dir = self._store.job_dir(job_id)
        log_path = job_dir / "worker.log"
        cmd = self._command_builder(job_dir)

        env = os.environ.copy()
        if self._settings.lumerical_home is not None:
            env["LUMERICAL_HOME"] = str(self._settings.lumerical_home)
        env["LUMERICAL_BACKEND"] = self._settings.lumerical_backend.value
        env["LUMERICAL_HIDE_GUI"] = "true" if record.hide_gui else "false"
        env["EDA_ARTIFACTS_DIR"] = str(self._settings.artifacts_dir)
        env["EDA_LOG_LEVEL"] = self._settings.log_level
        env["EDA_MEEP_RUNTIME"] = self._settings.meep_runtime_mode
        env["EDA_MEEP_WSL_DISTRO"] = self._settings.meep_wsl_distro
        env["EDA_MEEP_WSL_PYTHON"] = self._settings.meep_wsl_python
        env["EDA_MEEP_DOCKER_IMAGE"] = self._settings.meep_docker_image

        start_monotonic = time.monotonic()
        record.status = JobStatus.RUNNING
        record.started_at = utc_now_iso()

        timed_out = False
        return_code: int = -1

        with log_path.open("wb") as log_file:
            proc = subprocess.Popen(
                cmd,
                cwd=str(self._settings.project_root),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            record.worker_pid = proc.pid
            self._store.save(record)

            with self._state_lock:
                self._active_procs[job_id] = proc

            try:
                deadline = start_monotonic + float(record.timeout_seconds)
                while proc.poll() is None:
                    if self._stop_event.is_set():
                        terminate_process_tree(proc.pid)
                        break
                    if time.monotonic() >= deadline:
                        timed_out = True
                        logger.error(
                            "Job '%s' timed out after %ds; killing process tree pid=%s",
                            job_id,
                            record.timeout_seconds,
                            proc.pid,
                        )
                        terminate_process_tree(proc.pid)
                        break
                    time.sleep(0.1)
                return_code = proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                terminate_process_tree(proc.pid)
                return_code = -9
            finally:
                with self._state_lock:
                    self._active_procs.pop(job_id, None)

        elapsed = round(time.monotonic() - start_monotonic, 3)
        record = self._store.get(job_id)
        record.finished_at = utc_now_iso()
        record.duration_seconds = elapsed
        record.worker_pid = None
        record.artifacts = self._store.scan_artifacts(job_id)

        with self._state_lock:
            was_cancelled = job_id in self._cancelled_ids

        if was_cancelled:
            record.status = JobStatus.CANCELLED
            record.error_type = "JobCancelled"
            record.error = "Job was cancelled by client request."
            self._store.save(record)
            return

        if timed_out:
            record.status = JobStatus.FAILED
            record.error_type = "JobTimeoutError"
            record.error = (
                f"Simulation job exceeded timeout of {record.timeout_seconds} seconds "
                "and was terminated."
            )
            self._store.save(record)
            return

        result_file = job_dir / "result.json"
        error_file = job_dir / "error.json"

        if return_code == 0 and result_file.is_file():
            record.status = JobStatus.SUCCEEDED
            record.result = json.loads(result_file.read_text(encoding="utf-8"))
            record.error = None
            record.error_type = None
        else:
            record.status = JobStatus.FAILED
            if error_file.is_file():
                err_data = json.loads(error_file.read_text(encoding="utf-8"))
                record.error_type = str(err_data.get("error_type", "WorkerError"))
                record.error = str(err_data.get("error", "Worker exited with an error."))
            else:
                record.error_type = "WorkerProcessError"
                record.error = (
                    f"Worker subprocess exited with code {return_code} without result.json. "
                    "Inspect /logs for details."
                )

        self._store.save(record)
        logger.info(
            "Job '%s' finished with status=%s in %.2fs",
            job_id,
            record.status.value,
            elapsed,
        )
