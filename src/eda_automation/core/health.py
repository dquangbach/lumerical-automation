"""Non-intrusive readiness diagnostics for both Ansys Lumerical and MIT Meep solvers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import platform
import socket
import struct
from typing import Any

from eda_automation.core.config import Settings, get_settings
from eda_automation.core.exceptions import EDAAutomationError
from eda_automation.solvers.lumerical.loader import (
    get_pylumerical_version,
    validate_lumerical_installation,
)
from eda_automation.solvers.meep.runtime import detect_meep_runtime


@dataclass(frozen=True)
class LicenseCheckResult:
    """Result of a fast TCP reachability check against the Ansys License Manager."""

    host: str
    port: int
    reachable: bool
    detail: str


@dataclass(frozen=True)
class MeepCheckResult:
    """Readiness summary for the open-source MIT Meep + MPB solver backend."""

    available: bool
    mode: str
    version: str | None
    mpb_available: bool
    detail: str


@dataclass(frozen=True)
class SystemHealthReport:
    """Structured readiness report exposed by ``GET /health``."""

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
    license_server: LicenseCheckResult
    meep: MeepCheckResult
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the health report to a JSON-compatible dictionary."""
        return asdict(self)


def check_tcp_port(host: str, port: int, timeout: float = 0.5) -> LicenseCheckResult:
    """Verify whether a TCP port (such as Ansys License Manager ``1055``) accepts connections."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return LicenseCheckResult(
                host=host,
                port=port,
                reachable=True,
                detail=f"TCP connection to {host}:{port} succeeded.",
            )
    except OSError as exc:
        return LicenseCheckResult(
            host=host,
            port=port,
            reachable=False,
            detail=f"Cannot connect to {host}:{port}: {exc}",
        )


def collect_system_health(
    *,
    settings: Settings | None = None,
    license_timeout: float = 0.5,
) -> SystemHealthReport:
    """Evaluate Lumerical and MIT Meep solver readiness without consuming any license."""
    active_settings = settings or get_settings()
    warnings: list[str] = []

    arch_bits = struct.calcsize("P") * 8
    python_arch = f"{arch_bits}-bit ({platform.machine()})"
    pylumerical_ver = get_pylumerical_version()

    lumerical_ok = False
    fdtd_ok = False
    mode_ok = False
    resolved_home: str | None = (
        str(active_settings.lumerical_home) if active_settings.lumerical_home else None
    )

    try:
        install = validate_lumerical_installation(active_settings.lumerical_home)
        lumerical_ok = True
        resolved_home = str(install.root_dir)
        fdtd_ok = install.fdtd_executable.is_file()
        mode_ok = install.mode_executable.is_file()
    except EDAAutomationError as exc:
        warnings.append(f"Lumerical installation check failed: {exc}")

    if active_settings.lumerical_backend.value == "pylumerical" and pylumerical_ver is None:
        warnings.append(
            "LUMERICAL_BACKEND is set to 'pylumerical', but 'ansys-lumerical-core' is not installed."
        )

    license_result = check_tcp_port(
        active_settings.license_check_host,
        active_settings.license_check_port,
        timeout=license_timeout,
    )
    if not license_result.reachable:
        warnings.append(
            f"Ansys License Manager not reachable at {license_result.host}:{license_result.port}."
        )

    api_ok = (
        pylumerical_ver is not None
        or active_settings.lumerical_backend.value in ("native", "auto")
    )
    lumerical_ready = lumerical_ok and api_ok and license_result.reachable

    meep_info = detect_meep_runtime(active_settings)
    meep_check = MeepCheckResult(
        available=meep_info.available,
        mode=meep_info.mode,
        version=meep_info.version,
        mpb_available=meep_info.mpb_available,
        detail=meep_info.detail,
    )
    meep_ready = meep_info.available
    if not meep_ready:
        warnings.append(f"MIT Meep backend unavailable: {meep_info.detail}")

    available_solvers: list[str] = []
    if lumerical_ready and fdtd_ok:
        available_solvers.append("lumerical_fdtd")
    if lumerical_ready and mode_ok:
        available_solvers.append("lumerical_mode")
    if meep_ready:
        available_solvers.append("meep_fdtd")
        if meep_info.mpb_available:
            available_solvers.append("meep_mpb")

    ready = lumerical_ready or meep_ready
    status = "ready" if ready else "degraded"

    return SystemHealthReport(
        status=status,
        ready_for_simulation=ready,
        lumerical_ready=lumerical_ready,
        meep_ready=meep_ready,
        available_solvers=available_solvers,
        python_version=platform.python_version(),
        python_arch=python_arch,
        pylumerical_version=pylumerical_ver,
        configured_backend=active_settings.lumerical_backend.value,
        lumerical_home=resolved_home,
        lumerical_installation_ok=lumerical_ok,
        fdtd_available=fdtd_ok,
        mode_available=mode_ok,
        license_server=license_result,
        meep=meep_check,
        warnings=warnings,
    )
