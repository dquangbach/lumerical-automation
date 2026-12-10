"""Lightweight HTTP client for calling the Windows Lumerical server from macOS RAG agents."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

import httpx


class RemoteEDAClientError(RuntimeError):
    """Raised when communication with the remote EDA automation server fails."""


class RemoteEDAClient:
    """Synchronous HTTP client compatible with macOS / Linux / Windows Agentic RAG systems.

    Requires only ``httpx`` and has zero dependency on Ansys Lumerical or Windows APIs.
    """

    def __init__(
        self,
        base_url: str,
        *,
        api_token: str | None = None,
        request_timeout: float = 30.0,
        trust_env: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        headers: dict[str, str] = {"Accept": "application/json"}
        if api_token:
            headers["Authorization"] = f"Bearer {api_token}"
        self._client = httpx.Client(
            base_url=self._base_url,
            headers=headers,
            timeout=request_timeout,
            trust_env=trust_env,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> RemoteEDAClient:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _request_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self._client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text
            raise RemoteEDAClientError(
                f"HTTP {exc.response.status_code} from {method} {path}: {detail}"
            ) from exc
        except httpx.HTTPError as exc:
            raise RemoteEDAClientError(
                f"Connection error calling {method} {self._base_url}{path}: {exc}"
            ) from exc

    def health(self) -> dict[str, Any]:
        """Fetch server health, Lumerical readiness, and license port reachability."""
        return self._request_json("GET", "/health")

    def list_workflows(self) -> list[dict[str, Any]]:
        """Return available workflows and their JSON Schemas."""
        data = self._request_json("GET", "/api/v1/workflows")
        return list(data.get("workflows", []))

    def submit_job(
        self,
        workflow: str,
        params: dict[str, Any] | None = None,
        *,
        hide_gui: bool = True,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Submit a simulation job JSON payload and return the initial job record."""
        body: dict[str, Any] = {
            "workflow": workflow,
            "params": params or {},
            "hide_gui": hide_gui,
        }
        if timeout_seconds is not None:
            body["timeout_seconds"] = timeout_seconds
        return self._request_json("POST", "/api/v1/jobs", json=body)

    def get_job(self, job_id: str) -> dict[str, Any]:
        """Fetch current status, structured result, error, and artifacts of ``job_id``."""
        return self._request_json("GET", f"/api/v1/jobs/{job_id}")

    def list_jobs(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List recent jobs on the remote server."""
        query: dict[str, Any] = {"limit": limit}
        if status is not None:
            query["status"] = status
        data = self._request_json("GET", "/api/v1/jobs", params=query)
        return list(data.get("jobs", []))

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Request cancellation of a queued or running simulation job."""
        return self._request_json("POST", f"/api/v1/jobs/{job_id}/cancel")

    def get_logs(self, job_id: str) -> str:
        """Retrieve worker stdout/stderr log text for ``job_id``."""
        data = self._request_json("GET", f"/api/v1/jobs/{job_id}/logs")
        return str(data.get("logs", ""))

    def download_artifact(
        self,
        job_id: str,
        filename: str,
        destination_dir: Path | str,
    ) -> Path:
        """Download a generated artifact (e.g., ``waveguide.fsp``) into ``destination_dir``."""
        dest_root = Path(destination_dir).expanduser().resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
        dest_path = dest_root / Path(filename).name
        try:
            with self._client.stream(
                "GET", f"/api/v1/jobs/{job_id}/artifacts/{filename}"
            ) as response:
                response.raise_for_status()
                with dest_path.open("wb") as handle:
                    for chunk in response.iter_bytes():
                        handle.write(chunk)
        except httpx.HTTPError as exc:
            raise RemoteEDAClientError(
                f"Failed to download artifact '{filename}' for job '{job_id}': {exc}"
            ) from exc
        return dest_path

    def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval: float = 2.0,
        timeout: float = 1800.0,
    ) -> dict[str, Any]:
        """Poll ``GET /api/v1/jobs/{job_id}`` until the job reaches a terminal state."""
        deadline = time.monotonic() + timeout
        while True:
            record = self.get_job(job_id)
            if record.get("status") in ("succeeded", "failed", "cancelled"):
                return record
            if time.monotonic() >= deadline:
                raise RemoteEDAClientError(
                    f"Timed out waiting for job '{job_id}' after {timeout:.1f}s."
                )
            time.sleep(poll_interval)

    def run_workflow(
        self,
        workflow: str,
        params: dict[str, Any] | None = None,
        *,
        hide_gui: bool = True,
        poll_interval: float = 2.0,
        timeout: float = 1800.0,
    ) -> dict[str, Any]:
        """Submit a workflow job and wait until completion (convenience wrapper for RAG tools)."""
        submitted = self.submit_job(
            workflow=workflow,
            params=params,
            hide_gui=hide_gui,
            timeout_seconds=int(timeout),
        )
        return self.wait_for_job(
            submitted["job_id"],
            poll_interval=poll_interval,
            timeout=timeout,
        )
