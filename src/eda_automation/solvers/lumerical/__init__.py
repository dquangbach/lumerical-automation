"""Ansys Lumerical API loader and reusable session management."""

from eda_automation.solvers.lumerical.loader import (
    LoadedLumericalAPI,
    LumericalInstallation,
    configure_lumerical_environment,
    get_pylumerical_version,
    load_lumerical_api,
    resolve_lumerical_home,
    validate_lumerical_installation,
)
from eda_automation.solvers.lumerical.session import (
    LumericalSession,
    SolverType,
    fdtd_session,
    mode_session,
    open_lumerical_session,
)

__all__ = [
    "LoadedLumericalAPI",
    "LumericalInstallation",
    "LumericalSession",
    "SolverType",
    "configure_lumerical_environment",
    "fdtd_session",
    "get_pylumerical_version",
    "load_lumerical_api",
    "mode_session",
    "open_lumerical_session",
    "resolve_lumerical_home",
    "validate_lumerical_installation",
]

