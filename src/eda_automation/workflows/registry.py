"""Workflow registry mapping JSON workflow identifiers to validated executors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from eda_automation.core.config import Settings
from eda_automation.core.exceptions import WorkflowError
from eda_automation.workflows.meep_waveguide import (
    MeepFDTDWaveguideParams,
    MeepMMI2x2Params,
    MeepMMICouplerParams,
    MeepModeWaveguideParams,
    run_meep_fdtd_workflow,
    run_meep_mmi_2x2_workflow,
    run_meep_mmi_workflow,
    run_meep_mode_workflow,
)
from eda_automation.workflows.mode_waveguide import (
    ModeWaveguideParams,
    run_mode_waveguide,
)
from eda_automation.workflows.silicon_waveguide import (
    SiliconWaveguideParams,
    run_silicon_waveguide,
)
from eda_automation.workflows.template_script import (
    TemplateScriptParams,
    run_template_script,
)


@dataclass(frozen=True)
class WorkflowDefinition:
    """Metadata and execution entrypoint for a registered simulation workflow."""

    name: str
    solver: str
    description: str
    params_model: type[BaseModel]
    executor: Callable[..., dict[str, Any]]

    def to_schema_dict(self) -> dict[str, Any]:
        """Return machine-readable metadata & JSON Schema for Agentic RAG tool discovery."""
        return {
            "name": self.name,
            "solver": self.solver,
            "description": self.description,
            "parameters_schema": self.params_model.model_json_schema(),
        }


WORKFLOW_REGISTRY: dict[str, WorkflowDefinition] = {
    "meep_fdtd_waveguide": WorkflowDefinition(
        name="meep_fdtd_waveguide",
        solver="meep_fdtd",
        description=(
            "Open-source MIT Meep 2D FDTD broadband transmission & |Ez| field propagation "
            "through a Silicon or SiN dielectric waveguide (no commercial license required)."
        ),
        params_model=MeepFDTDWaveguideParams,
        executor=run_meep_fdtd_workflow,
    ),
    "meep_mmi_2x2": WorkflowDefinition(
        name="meep_mmi_2x2",
        solver="meep_fdtd",
        description=(
            "Open-source MIT Meep 2D FDTD simulation of a 2x2 MMI coupler with two independent "
            "single-port excitations (In1 upper-left, In2 lower-left; Out3 upper-right, Out4 lower-right; "
            "no Y-mirror symmetry). Returns T31/T41/T32/T42 spectra, bar/cross excess loss and imbalance, "
            "optional 2x2 forward transmission block [[S31,S32],[S41,S42]], JSON report, and 3-panel PNG."
        ),
        params_model=MeepMMI2x2Params,
        executor=run_meep_mmi_2x2_workflow,
    ),
    "meep_mmi_coupler": WorkflowDefinition(
        name="meep_mmi_coupler",
        solver="meep_fdtd",
        description=(
            "Open-source MIT Meep 2D FDTD simulation of a 1x2 Multimode Interference (MMI) "
            "optical power splitter returning port transmissions T1/T2, excess loss (dB), "
            "splitting imbalance (dB), and |Ez| self-imaging plot."
        ),
        params_model=MeepMMICouplerParams,
        executor=run_meep_mmi_workflow,
    ),
    "meep_mode_waveguide": WorkflowDefinition(
        name="meep_mode_waveguide",
        solver="meep_mpb",
        description=(
            "Open-source MIT MPB 2D waveguide eigenmode solver returning effective refractive "
            "indices (n_eff), group indices (n_g), TE polarization fractions, and mode profile PNG "
            "(no commercial license required)."
        ),
        params_model=MeepModeWaveguideParams,
        executor=run_meep_mode_workflow,
    ),
    "mode_waveguide": WorkflowDefinition(
        name="mode_waveguide",
        solver="lumerical_mode",
        description=(
            "Build a 2D waveguide cross-section in Ansys Lumerical MODE FDE, solve eigenmodes, "
            "extract effective refractive indices (n_eff) and TE polarization fractions, "
            "and save a .lms project."
        ),
        params_model=ModeWaveguideParams,
        executor=run_mode_waveguide,
    ),
    "silicon_waveguide": WorkflowDefinition(
        name="silicon_waveguide",
        solver="lumerical_fdtd",
        description=(
            "Create a rectangular Silicon strip waveguide in Ansys Lumerical FDTD, "
            "optionally add substrate and 3D FDTD region, and save a .fsp project."
        ),
        params_model=SiliconWaveguideParams,
        executor=run_silicon_waveguide,
    ),
    "template_script": WorkflowDefinition(
        name="template_script",
        solver="lumerical_fdtd|lumerical_mode",
        description=(
            "Load an optional template from templates/, inject workspace variables, "
            "evaluate Lumerical Scripting Language (LSF), optionally run the solver, "
            "and return extracted workspace variables as JSON."
        ),
        params_model=TemplateScriptParams,
        executor=run_template_script,
    ),
}


def list_workflows() -> list[WorkflowDefinition]:
    """Return all registered workflows sorted by name."""
    return [WORKFLOW_REGISTRY[key] for key in sorted(WORKFLOW_REGISTRY)]


def get_workflow(name: str) -> WorkflowDefinition:
    """Look up a workflow definition by name or raise :class:`WorkflowError`."""
    workflow = WORKFLOW_REGISTRY.get(name)
    if workflow is None:
        available = ", ".join(sorted(WORKFLOW_REGISTRY))
        raise WorkflowError(
            f"Unknown workflow '{name}'. Available workflows: {available}."
        )
    return workflow


def validate_workflow_params(workflow_name: str, raw_params: dict[str, Any]) -> BaseModel:
    """Validate raw JSON parameters against the workflow's Pydantic schema."""
    workflow = get_workflow(workflow_name)
    return workflow.params_model.model_validate(raw_params)


def execute_workflow(
    workflow_name: str,
    raw_params: dict[str, Any],
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Validate inputs and execute the named simulation workflow."""
    workflow = get_workflow(workflow_name)
    validated = workflow.params_model.model_validate(raw_params)
    return workflow.executor(
        validated,
        job_dir=job_dir,
        settings=settings,
        hide_gui=hide_gui,
    )
