"""Registered photonic simulation workflows callable via API jobs."""

from eda_automation.workflows.mode_waveguide import (
    ModeWaveguideParams,
    run_mode_waveguide,
)
from eda_automation.workflows.registry import (
    WORKFLOW_REGISTRY,
    WorkflowDefinition,
    execute_workflow,
    get_workflow,
    list_workflows,
    validate_workflow_params,
)
from eda_automation.workflows.silicon_waveguide import (
    SiliconWaveguideParams,
    run_silicon_waveguide,
)
from eda_automation.workflows.template_script import (
    TemplateScriptParams,
    run_template_script,
)

__all__ = [
    "ModeWaveguideParams",
    "SiliconWaveguideParams",
    "TemplateScriptParams",
    "WORKFLOW_REGISTRY",
    "WorkflowDefinition",
    "execute_workflow",
    "get_workflow",
    "list_workflows",
    "run_mode_waveguide",
    "run_silicon_waveguide",
    "run_template_script",
    "validate_workflow_params",
]
