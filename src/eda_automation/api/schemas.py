"""Pydantic request and response schemas for the EDA automation FastAPI server."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from eda_automation.jobs.models import JobRecord


class JobSubmitRequest(BaseModel):
    """JSON payload sent by the MacBook Agentic RAG client to start a simulation job."""

    workflow: str = Field(
        ...,
        min_length=1,
        description="Registered workflow name (e.g., 'silicon_waveguide', 'mode_waveguide', 'template_script').",
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Workflow-specific parameters validated against the workflow's JSON Schema.",
    )
    hide_gui: bool = Field(
        default=True,
        description="Run Lumerical CAD headless without GUI pop-ups (recommended: true).",
    )
    timeout_seconds: int | None = Field(
        default=None,
        ge=5,
        le=86400,
        description="Optional per-job wall-clock timeout override in seconds.",
    )


class JobLogsResponse(BaseModel):
    """Worker stdout/stderr logs for a simulation job."""

    job_id: str
    logs: str


class WorkflowSummary(BaseModel):
    """Machine-readable workflow description and JSON Schema for LLM Agent tools."""

    name: str
    solver: str
    description: str
    parameters_schema: dict[str, Any]


class WorkflowListResponse(BaseModel):
    """Collection of available photonic simulation workflows."""

    workflows: list[WorkflowSummary]


class JobListResponse(BaseModel):
    """Collection of recent simulation job records."""

    jobs: list[JobRecord]


class QueueStatsResponse(BaseModel):
    """Live worker queue counters."""

    max_concurrent_jobs: int
    running_jobs: int
    queued_jobs: int


class HealthResponse(BaseModel):
    """Deep readiness payload returned by ``GET /health``."""

    status: str
    ready_for_simulation: bool
    lumerical_ready: bool
    meep_ready: bool
    available_solvers: list[str]
    python_version: str
    python_arch: str
    pylumerical_version: str | None
    configured_backend: str
    lumerical_home: str | None
    lumerical_installation_ok: bool
    fdtd_available: bool
    mode_available: bool
    license_server: dict[str, Any]
    meep: dict[str, Any]
    queue: QueueStatsResponse
    auth_enabled: bool
    warnings: list[str]
