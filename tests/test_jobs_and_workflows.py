"""Unit and subprocess integration tests for workflows, JobStore, and JobManager."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

from pydantic import ValidationError

from eda_automation.core.config import Settings
from eda_automation.core.exceptions import JobNotFoundError, WorkflowError
from eda_automation.jobs.manager import JobManager
from eda_automation.jobs.models import JobRecord, JobStatus
from eda_automation.jobs.store import JobStore
from eda_automation.workflows.registry import (
    list_workflows,
    validate_workflow_params,
)


def _success_worker_command(job_dir: Path) -> list[str]:
    """Subprocess worker that simulates a successful Lumerical workflow run."""
    script = (
        "import json, pathlib, sys; "
        "job_dir = pathlib.Path(sys.argv[1]); "
        "req = json.loads((job_dir / 'request.json').read_text(encoding='utf-8')); "
        "out_name = req['params'].get('output_filename', 'waveguide.fsp'); "
        "(job_dir / out_name).write_bytes(b'MOCK_FSP_BINARY_DATA'); "
        "result = {'workflow': req['workflow'], 'echo_width_nm': req['params'].get('width_nm'), 'primary_artifact': out_name}; "
        "(job_dir / 'result.json').write_text(json.dumps(result), encoding='utf-8'); "
        "print('worker completed cleanly')"
    )
    return [sys.executable, "-c", script, str(job_dir)]


def _slow_worker_command(job_dir: Path) -> list[str]:
    """Subprocess worker that sleeps indefinitely to verify timeout & cancellation."""
    script = "import time; print('sleeping worker started', flush=True); time.sleep(30)"
    return [sys.executable, "-c", script, str(job_dir)]


def _wait_terminal(manager: JobManager, job_id: str, timeout: float = 10.0) -> JobRecord:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rec = manager.get_job(job_id)
        if rec.status in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED):
            return rec
        time.sleep(0.05)
    raise AssertionError(f"Job '{job_id}' did not reach terminal state within {timeout}s")


class WorkflowAndJobTests(unittest.TestCase):
    """Verify workflow validation, atomic JobStore, subprocess worker, timeout, and cancel."""

    def test_workflow_registry_exposes_json_schemas(self) -> None:
        workflows = list_workflows()
        names = [wf.name for wf in workflows]
        self.assertEqual(
            names,
            [
                "meep_fdtd_waveguide",
                "meep_mmi_2x2",
                "meep_mmi_coupler",
                "meep_mode_waveguide",
                "mode_waveguide",
                "silicon_waveguide",
                "template_script",
            ],
        )
        for wf in workflows:
            schema = wf.to_schema_dict()
            self.assertIn("parameters_schema", schema)
            self.assertIn("properties", schema["parameters_schema"])

    def test_meep_validation_and_wsl_path_conversion(self) -> None:
        from eda_automation.solvers.meep.runtime import windows_to_wsl_path

        # Core index must exceed cladding/substrate index
        with self.assertRaises(ValidationError):
            validate_workflow_params(
                "meep_mode_waveguide",
                {"core_index": 1.3, "substrate_index": 1.444},
            )
        # Wavelength max must exceed min
        with self.assertRaises(ValidationError):
            validate_workflow_params(
                "meep_fdtd_waveguide",
                {"wavelength_min_um": 1.60, "wavelength_max_um": 1.50},
            )
        # MMI output waveguides must fit inside MMI box
        with self.assertRaises(ValidationError):
            validate_workflow_params(
                "meep_mmi_coupler",
                {"mmi_width_um": 2.0, "output_offset_um": 1.5},
            )

        wsl_path = windows_to_wsl_path(Path(r"D:\22DT3\AI-Projects\lumerical-automation"))
        self.assertEqual(wsl_path, "/mnt/d/22DT3/AI-Projects/lumerical-automation")

    def test_workflow_validation_rejects_bad_dimensions_and_traversal(self) -> None:
        with self.assertRaises(WorkflowError):
            validate_workflow_params("unknown_workflow", {})

        with self.assertRaises(ValidationError):
            validate_workflow_params("silicon_waveguide", {"length_um": -5.0})

        with self.assertRaises(ValidationError):
            validate_workflow_params(
                "silicon_waveguide",
                {"output_filename": "../escape.fsp"},
            )

        with self.assertRaises(ValidationError):
            validate_workflow_params(
                "template_script",
                {"template_name": "../../secret.fsp"},
            )

    def test_job_store_crash_recovery_and_artifact_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JobStore(Path(tmp_dir) / "jobs")
            stale = JobRecord(
                job_id="stalejob001",
                workflow="silicon_waveguide",
                status=JobStatus.RUNNING,
            )
            store.create(stale)
            recovered = store.mark_stale_running_jobs_failed()
            self.assertEqual(recovered, 1)
            reloaded = store.get("stalejob001")
            self.assertEqual(reloaded.status, JobStatus.FAILED)
            self.assertEqual(reloaded.error_type, "ServerRestartError")

            # Internal files like status.json must never be downloadable as artifacts.
            with self.assertRaises(JobNotFoundError):
                store.resolve_artifact_path("stalejob001", "status.json")

    def test_job_manager_subprocess_success_and_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            settings = Settings(
                project_root=root,
                lumerical_home=None,
                artifacts_dir=root / "artifacts",
                max_concurrent_jobs=1,
            )
            manager = JobManager(settings=settings, command_builder=_success_worker_command)
            manager.start()
            try:
                queued = manager.submit_job(
                    workflow="silicon_waveguide",
                    params={"width_nm": 480.0, "output_filename": "si_480.fsp"},
                )
                finished = _wait_terminal(manager, queued.job_id)
                self.assertEqual(finished.status, JobStatus.SUCCEEDED)
                self.assertIsNotNone(finished.result)
                assert finished.result is not None
                self.assertEqual(finished.result["echo_width_nm"], 480.0)
                self.assertEqual(len(finished.artifacts), 1)
                self.assertEqual(finished.artifacts[0].filename, "si_480.fsp")
                logs = manager.store.read_logs(queued.job_id)
                self.assertIn("worker completed cleanly", logs)
            finally:
                manager.stop()

    def test_job_manager_enforces_hard_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            settings = Settings(
                project_root=root,
                lumerical_home=None,
                artifacts_dir=root / "artifacts",
                job_timeout_seconds=1,
                max_concurrent_jobs=1,
            )
            manager = JobManager(settings=settings, command_builder=_slow_worker_command)
            manager.start()
            try:
                queued = manager.submit_job(
                    workflow="silicon_waveguide",
                    params={},
                    timeout_seconds=1,
                )
                finished = _wait_terminal(manager, queued.job_id, timeout=10.0)
                self.assertEqual(finished.status, JobStatus.FAILED)
                self.assertEqual(finished.error_type, "JobTimeoutError")
            finally:
                manager.stop()

    def test_job_manager_cancel_running_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            settings = Settings(
                project_root=root,
                lumerical_home=None,
                artifacts_dir=root / "artifacts",
                job_timeout_seconds=60,
                max_concurrent_jobs=1,
            )
            manager = JobManager(settings=settings, command_builder=_slow_worker_command)
            manager.start()
            try:
                queued = manager.submit_job(workflow="silicon_waveguide", params={})
                # Wait briefly until worker enters RUNNING state.
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    if manager.get_job(queued.job_id).status == JobStatus.RUNNING:
                        break
                    time.sleep(0.05)

                cancelled = manager.cancel_job(queued.job_id)
                self.assertEqual(cancelled.status, JobStatus.CANCELLED)
                final = _wait_terminal(manager, queued.job_id, timeout=5.0)
                self.assertEqual(final.status, JobStatus.CANCELLED)
            finally:
                manager.stop()


if __name__ == "__main__":
    unittest.main()
