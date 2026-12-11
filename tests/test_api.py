"""End-to-end FastAPI REST API and RemoteEDAClient integration tests."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from eda_automation.api.app import create_app
from eda_automation.client.remote import RemoteEDAClient
from eda_automation.core.config import Settings
from eda_automation.jobs.manager import JobManager


def _api_test_worker(job_dir: Path) -> list[str]:
    script = (
        "import json, pathlib, sys; "
        "job_dir = pathlib.Path(sys.argv[1]); "
        "req = json.loads((job_dir / 'request.json').read_text(encoding='utf-8')); "
        "fname = req['params'].get('output_filename', 'waveguide.fsp'); "
        "(job_dir / fname).write_bytes(b'LUMERICAL_TEST_ARTIFACT_BYTES'); "
        "(job_dir / 'result.json').write_text(json.dumps({"
        "'workflow': req['workflow'], "
        "'geometry': {'length_um': req['params'].get('length_um', 10.0), 'width_nm': req['params'].get('width_nm', 500.0)}, "
        "'primary_artifact': fname"
        "}), encoding='utf-8'); "
        "print('simulated lumerical ok')"
    )
    return [sys.executable, "-c", script, str(job_dir)]


class FastAPIServerTests(unittest.TestCase):
    """Verify authentication, health diagnostics, workflow discovery, and job lifecycle."""

    def test_auth_health_workflows_and_job_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            secret = "test-secret-token-2026"
            settings = Settings(
                project_root=root,
                lumerical_home=None,
                artifacts_dir=root / "artifacts",
                api_token=secret,
                max_concurrent_jobs=1,
            )
            manager = JobManager(settings=settings, command_builder=_api_test_worker)
            app = create_app(settings=settings, job_manager=manager)

            with TestClient(app) as client:
                # 1. /health is accessible without token and reports auth_enabled=True
                health = client.get("/health")
                self.assertEqual(health.status_code, 200)
                health_body = health.json()
                self.assertTrue(health_body["auth_enabled"])
                self.assertIn("license_server", health_body)
                self.assertIn("queue", health_body)

                # 2. Protected routes reject missing or wrong tokens
                self.assertEqual(client.get("/api/v1/workflows").status_code, 401)
                self.assertEqual(
                    client.get(
                        "/api/v1/workflows",
                        headers={"Authorization": "Bearer wrong-token"},
                    ).status_code,
                    401,
                )

                # 3. X-API-Key and Bearer auth both work
                auth_headers = {"Authorization": f"Bearer {secret}"}
                wf_resp = client.get("/api/v1/workflows", headers={"X-API-Key": secret})
                self.assertEqual(wf_resp.status_code, 200)
                wf_names = [item["name"] for item in wf_resp.json()["workflows"]]
                self.assertIn("silicon_waveguide", wf_names)
                self.assertIn("mode_waveguide", wf_names)
                self.assertIn("meep_mmi_coupler", wf_names)
                self.assertIn("meep_mmi_2x2", wf_names)

                # 4. Invalid workflow returns 400; invalid params return 422
                bad_wf = client.post(
                    "/api/v1/jobs",
                    headers=auth_headers,
                    json={"workflow": "does_not_exist", "params": {}},
                )
                self.assertEqual(bad_wf.status_code, 400)

                bad_params = client.post(
                    "/api/v1/jobs",
                    headers=auth_headers,
                    json={"workflow": "silicon_waveguide", "params": {"width_nm": -10}},
                )
                self.assertEqual(bad_params.status_code, 422)

                bad_mmi_2x2 = client.post(
                    "/api/v1/jobs",
                    headers=auth_headers,
                    json={
                        "workflow": "meep_mmi_2x2",
                        "params": {"mmi_width_um": 4.0, "input_offset_um": 1.9},
                    },
                )
                self.assertEqual(bad_mmi_2x2.status_code, 422)

                # 5. Valid JSON job submission -> poll -> logs -> download artifact
                submit = client.post(
                    "/api/v1/jobs",
                    headers=auth_headers,
                    json={
                        "workflow": "silicon_waveguide",
                        "hide_gui": True,
                        "params": {
                            "length_um": 12.5,
                            "width_nm": 450.0,
                            "height_nm": 220.0,
                            "output_filename": "mac_wg.fsp",
                        },
                    },
                )
                self.assertEqual(submit.status_code, 202)
                job_id = submit.json()["job_id"]

                deadline = time.monotonic() + 10.0
                final_body = None
                while time.monotonic() < deadline:
                    poll = client.get(f"/api/v1/jobs/{job_id}", headers=auth_headers)
                    self.assertEqual(poll.status_code, 200)
                    final_body = poll.json()
                    if final_body["status"] in ("succeeded", "failed", "cancelled"):
                        break
                    time.sleep(0.05)

                self.assertIsNotNone(final_body)
                assert final_body is not None
                self.assertEqual(final_body["status"], "succeeded")
                self.assertEqual(final_body["result"]["geometry"]["length_um"], 12.5)
                self.assertEqual(final_body["artifacts"][0]["filename"], "mac_wg.fsp")

                logs_resp = client.get(f"/api/v1/jobs/{job_id}/logs", headers=auth_headers)
                self.assertEqual(logs_resp.status_code, 200)
                self.assertIn("simulated lumerical ok", logs_resp.json()["logs"])

                dl_resp = client.get(
                    f"/api/v1/jobs/{job_id}/artifacts/mac_wg.fsp",
                    headers=auth_headers,
                )
                self.assertEqual(dl_resp.status_code, 200)
                self.assertEqual(dl_resp.content, b"LUMERICAL_TEST_ARTIFACT_BYTES")

                # Internal control files remain blocked from download
                blocked = client.get(
                    f"/api/v1/jobs/{job_id}/artifacts/status.json",
                    headers=auth_headers,
                )
                self.assertEqual(blocked.status_code, 404)

                # 6. Verify MacBook RemoteEDAClient against the exact same FastAPI transport
                with RemoteEDAClient(
                    "http://testserver",
                    api_token=secret,
                    transport=client._transport,
                ) as remote:
                    remote_job = remote.run_workflow(
                        "silicon_waveguide",
                        params={"length_um": 8.0, "output_filename": "remote_client.fsp"},
                        poll_interval=0.05,
                        timeout=10.0,
                    )
                    self.assertEqual(remote_job["status"], "succeeded")
                    downloaded = remote.download_artifact(
                        remote_job["job_id"],
                        "remote_client.fsp",
                        root / "mac_downloads",
                    )
                    self.assertTrue(downloaded.is_file())
                    self.assertEqual(downloaded.read_bytes(), b"LUMERICAL_TEST_ARTIFACT_BYTES")

    def test_meep_mmi_2x2_api_artifact_download_and_solver_error(self) -> None:
        def _mmi_2x2_worker(job_dir: Path) -> list[str]:
            script = "\n".join(
                [
                    "import json, pathlib, sys",
                    "job_dir = pathlib.Path(sys.argv[1])",
                    "req = json.loads((job_dir / 'request.json').read_text(encoding='utf-8'))",
                    "if req['params'].get('mmi_length_um') == 99.0:",
                    "    (job_dir / 'error.json').write_text(json.dumps({'error_type': 'MeepSimulationError', 'error': 'simulated solver failure'}), encoding='utf-8')",
                    "    sys.exit(1)",
                    "(job_dir / 'mmi_2x2_results.json').write_text(json.dumps({'workflow': 'meep_mmi_2x2', 'spectra': {'T31': [0.45]}}), encoding='utf-8')",
                    "(job_dir / 'mmi_2x2_results.png').write_bytes(b'PNG_MMI_2X2_BYTES')",
                    "(job_dir / 'result.json').write_text(json.dumps({'workflow': 'meep_mmi_2x2', 'primary_artifact': 'mmi_2x2_results.png'}), encoding='utf-8')",
                ]
            )
            return [sys.executable, "-c", script, str(job_dir)]

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            settings = Settings(
                project_root=root,
                lumerical_home=None,
                artifacts_dir=root / "artifacts",
                max_concurrent_jobs=1,
            )
            manager = JobManager(settings=settings, command_builder=_mmi_2x2_worker)
            app = create_app(settings=settings, job_manager=manager)

            with TestClient(app) as client:
                with RemoteEDAClient("http://testserver", transport=client._transport) as remote:
                    # 1. Successful 2x2 MMI job downloads both JSON and PNG artifacts
                    ok_job = remote.run_workflow(
                        "meep_mmi_2x2",
                        params={"mmi_length_um": 22.0, "mmi_width_um": 4.0},
                        poll_interval=0.05,
                        timeout=10.0,
                    )
                    self.assertEqual(ok_job["status"], "succeeded")
                    names = sorted(a["filename"] for a in ok_job["artifacts"])
                    self.assertEqual(names, ["mmi_2x2_results.json", "mmi_2x2_results.png"])
                    dl_png = remote.download_artifact(ok_job["job_id"], "mmi_2x2_results.png", root / "dl")
                    dl_json = remote.download_artifact(ok_job["job_id"], "mmi_2x2_results.json", root / "dl")
                    self.assertEqual(dl_png.read_bytes(), b"PNG_MMI_2X2_BYTES")
                    self.assertEqual(dl_json.name, "mmi_2x2_results.json")

                    # 2. Failed solver job returns status=failed with structured error_type
                    err_job = remote.run_workflow(
                        "meep_mmi_2x2",
                        params={"mmi_length_um": 99.0, "mmi_width_um": 4.0},
                        poll_interval=0.05,
                        timeout=10.0,
                    )
                    self.assertEqual(err_job["status"], "failed")
                    self.assertEqual(err_job["error_type"], "MeepSimulationError")
                    self.assertIn("simulated solver failure", err_job["error"])


if __name__ == "__main__":
    unittest.main()
