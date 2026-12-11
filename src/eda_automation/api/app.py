"""FastAPI application exposing asynchronous Lumerical simulation endpoints."""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import logging
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import ValidationError

from eda_automation import __version__
from eda_automation.api.auth import verify_api_token
from eda_automation.api.schemas import (
    HealthResponse,
    JobListResponse,
    JobLogsResponse,
    JobSubmitRequest,
    QueueStatsResponse,
    WorkflowListResponse,
    WorkflowSummary,
)
from eda_automation.core.config import Settings, get_settings
from eda_automation.core.exceptions import JobNotFoundError, WorkflowError
from eda_automation.core.health import collect_system_health
from eda_automation.jobs.manager import JobManager
from eda_automation.jobs.models import JobRecord, JobStatus
from eda_automation.workflows.registry import list_workflows

logger = logging.getLogger(__name__)


def create_app(
    *,
    settings: Settings | None = None,
    job_manager: JobManager | None = None,
) -> FastAPI:
    """Construct the FastAPI server with an isolated background :class:`JobManager`."""
    active_settings = settings or get_settings(reload=True)
    manager = job_manager or JobManager(settings=active_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not active_settings.api_token:
            logger.warning(
                "EDA_API_TOKEN is not set. API routes are unauthenticated; "
                "set EDA_API_TOKEN in .env before exposing over Tailscale."
            )
        manager.start()
        try:
            yield
        finally:
            manager.stop()

    app = FastAPI(
        title="Lumerical EDA Automation API",
        version=__version__,
        description=(
            "Asynchronous Ansys Lumerical (FDTD/MODE) simulation backend designed "
            "for remote Agentic RAG clients over Tailscale."
        ),
        lifespan=lifespan,
    )
    app.state.settings = active_settings
    app.state.job_manager = manager

    def _get_manager(request: Request) -> JobManager:
        return request.app.state.job_manager

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health_check(request: Request) -> HealthResponse:
        """Report server liveness, Lumerical install status, license port 1055, and queue depth."""
        current_settings: Settings = request.app.state.settings
        current_manager: JobManager = _get_manager(request)
        report = collect_system_health(settings=current_settings)
        payload: dict[str, Any] = report.to_dict()
        payload["queue"] = QueueStatsResponse(**current_manager.queue_stats())
        payload["auth_enabled"] = bool(current_settings.api_token)
        return HealthResponse(**payload)

    @app.get(
        "/api/v1/workflows",
        response_model=WorkflowListResponse,
        dependencies=[Depends(verify_api_token)],
        tags=["workflows"],
    )
    def get_workflows() -> WorkflowListResponse:
        """List available simulation workflows and their JSON Schemas for LLM Agent tools."""
        items = [WorkflowSummary(**wf.to_schema_dict()) for wf in list_workflows()]
        return WorkflowListResponse(workflows=items)

    @app.post(
        "/api/v1/jobs",
        response_model=JobRecord,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=[Depends(verify_api_token)],
        tags=["jobs"],
    )
    def submit_job(
        payload: JobSubmitRequest,
        request: Request,
    ) -> JobRecord:
        """Validate simulation JSON payload and enqueue an asynchronous solver job."""
        current_manager = _get_manager(request)
        try:
            return current_manager.submit_job(
                workflow=payload.workflow,
                params=payload.params,
                hide_gui=payload.hide_gui,
                timeout_seconds=payload.timeout_seconds,
            )
        except WorkflowError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except ValidationError as exc:
            raise HTTPException(
                status_code=getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
                detail=json.loads(exc.json()),
            ) from exc

    @app.get(
        "/api/v1/jobs",
        response_model=JobListResponse,
        dependencies=[Depends(verify_api_token)],
        tags=["jobs"],
    )
    def get_jobs(
        request: Request,
        status_filter: JobStatus | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> JobListResponse:
        """List recent simulation jobs newest-first."""
        current_manager = _get_manager(request)
        return JobListResponse(
            jobs=current_manager.list_jobs(status=status_filter, limit=limit)
        )

    @app.get(
        "/api/v1/jobs/{job_id}",
        response_model=JobRecord,
        dependencies=[Depends(verify_api_token)],
        tags=["jobs"],
    )
    def get_job(job_id: str, request: Request) -> JobRecord:
        """Fetch status, results, error details, and generated artifacts for a job."""
        current_manager = _get_manager(request)
        try:
            return current_manager.get_job(job_id)
        except JobNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

    @app.post(
        "/api/v1/jobs/{job_id}/cancel",
        response_model=JobRecord,
        dependencies=[Depends(verify_api_token)],
        tags=["jobs"],
    )
    def cancel_job(job_id: str, request: Request) -> JobRecord:
        """Cancel a queued job or terminate a running solver process tree."""
        current_manager = _get_manager(request)
        try:
            return current_manager.cancel_job(job_id)
        except JobNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

    @app.get(
        "/api/v1/jobs/{job_id}/logs",
        response_model=JobLogsResponse,
        dependencies=[Depends(verify_api_token)],
        tags=["jobs"],
    )
    def get_job_logs(job_id: str, request: Request) -> JobLogsResponse:
        """Fetch captured stdout/stderr worker logs for a job."""
        current_manager = _get_manager(request)
        try:
            logs = current_manager.store.read_logs(job_id)
            return JobLogsResponse(job_id=job_id, logs=logs)
        except JobNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

    @app.get(
        "/api/v1/jobs/{job_id}/artifacts/{filename}",
        dependencies=[Depends(verify_api_token)],
        tags=["jobs"],
    )
    def download_artifact(job_id: str, filename: str, request: Request) -> FileResponse:
        """Download a generated simulation artifact (e.g., ``waveguide.fsp``)."""
        current_manager = _get_manager(request)
        try:
            artifact_path = current_manager.store.resolve_artifact_path(job_id, filename)
        except JobNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        return FileResponse(
            path=artifact_path,
            filename=artifact_path.name,
            media_type="application/octet-stream",
        )

    return app


app = create_app()
