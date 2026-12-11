"""Custom exception hierarchy for EDA automation and Lumerical integration."""

from __future__ import annotations


class EDAAutomationError(Exception):
    """Base exception for all EDA automation errors."""


class ConfigurationError(EDAAutomationError):
    """Raised when environment or application configuration is invalid."""


class LumericalError(EDAAutomationError):
    """Base exception for Ansys Lumerical integration errors."""


class LumericalInstallationNotFoundError(LumericalError):
    """Raised when a valid Ansys Lumerical installation cannot be located."""


class LumericalAPIImportError(LumericalError):
    """Raised when PyLumerical or native lumapi cannot be imported or initialized."""


class LumericalSessionError(LumericalError):
    """Raised when opening, operating, or closing a Lumerical solver session fails."""


class WorkflowError(EDAAutomationError):
    """Raised when a simulation workflow fails validation or execution."""


class JobError(EDAAutomationError):
    """Base exception for simulation job queue and worker errors."""


class JobNotFoundError(JobError):
    """Raised when a requested job ID does not exist."""


class JobTimeoutError(JobError):
    """Raised when a running simulation job exceeds its wall-clock timeout."""


class MeepError(EDAAutomationError):
    """Base exception for MIT Meep / MPB solver errors."""


class MeepNotAvailableError(MeepError):
    """Raised when no usable Meep runtime (native, WSL2, or Docker) is found."""


class MeepSimulationError(MeepError):
    """Raised when a Meep or MPB simulation fails during execution."""
