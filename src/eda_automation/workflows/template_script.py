"""Template-driven Lumerical workflow for parameterized .fsp/.lms/.lsf execution."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field, field_validator

from eda_automation.core.config import Settings
from eda_automation.core.exceptions import WorkflowError
from eda_automation.solvers.lumerical.session import open_lumerical_session

logger = logging.getLogger(__name__)


def _to_jsonable(value: Any) -> Any:
    """Recursively convert NumPy arrays, scalars, and complex numbers for JSON output."""
    if isinstance(value, np.ndarray):
        return _to_jsonable(value.tolist())
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, (complex, np.complexfloating)):
        return {"real": float(value.real), "imag": float(value.imag)}
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


class TemplateScriptParams(BaseModel):
    """Parameters for running a template project and/or LSF script in FDTD or MODE."""

    solver: Literal["fdtd", "mode"] = Field(
        default="fdtd",
        description="Target Lumerical solver ('fdtd' or 'mode').",
    )
    template_name: str | None = Field(
        default=None,
        description="Optional relative filename inside the repository's templates/ directory.",
    )
    variables: dict[str, float | int | str | list[float]] = Field(
        default_factory=dict,
        description="Workspace variables injected via putv() before evaluating script.",
    )
    script: str | None = Field(
        default=None,
        max_length=50000,
        description="Optional Lumerical Scripting Language (LSF) code evaluated in the session.",
    )
    run_solver: bool = Field(
        default=False,
        description="Whether to invoke run() after evaluating the script.",
    )
    output_variables: list[str] = Field(
        default_factory=list,
        description="Workspace variable names to read back via getv() into the JSON result.",
    )
    output_filename: str | None = Field(
        default=None,
        description="Optional output project filename saved inside the job workspace.",
    )

    @field_validator("template_name")
    @classmethod
    def _check_template_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or ".." in Path(cleaned).parts or Path(cleaned).is_absolute():
            raise ValueError("template_name must be a safe relative path under templates/.")
        return cleaned

    @field_validator("output_filename")
    @classmethod
    def _check_output_filename(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or Path(cleaned).name != cleaned or "/" in cleaned or "\\" in cleaned:
            raise ValueError("output_filename must be a simple filename without path separators.")
        return cleaned


def run_template_script(
    params: TemplateScriptParams,
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Load an optional template, inject variables, evaluate LSF, and read back outputs."""
    if params.template_name is None and not params.script:
        raise WorkflowError("Provide at least one of 'template_name' or 'script'.")

    template_path: Path | None = None
    if params.template_name is not None:
        templates_root = settings.templates_dir.resolve()
        candidate = (templates_root / params.template_name).resolve()
        if templates_root not in candidate.parents and candidate != templates_root:
            raise WorkflowError("Template path escapes templates/ directory.")
        if not candidate.is_file():
            raise WorkflowError(f"Template file not found: {candidate}")
        template_path = candidate

    logger.info(
        "Running template_script workflow: solver=%s, template=%s, vars=%s",
        params.solver,
        params.template_name,
        list(params.variables.keys()),
    )

    extracted: dict[str, Any] = {}
    saved_artifact: str | None = None

    with open_lumerical_session(
        params.solver,
        hide=hide_gui,
        project=template_path,
        settings=settings,
    ) as session:
        if template_path is None:
            session.newproject()
        solver_version = str(session.version()).strip()

        for var_name, var_value in params.variables.items():
            session.putv(var_name, var_value)

        if params.script:
            session.eval(params.script)

        if params.run_solver:
            session.run()

        for out_name in params.output_variables:
            extracted[out_name] = _to_jsonable(session.getv(out_name))

        if params.output_filename:
            saved_path = session.save(job_dir / params.output_filename)
            saved_artifact = saved_path.name

    return {
        "workflow": "template_script",
        "solver": params.solver,
        "solver_version": solver_version,
        "template_name": params.template_name,
        "outputs": extracted,
        "primary_artifact": saved_artifact,
    }
