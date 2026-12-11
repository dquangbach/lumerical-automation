"""Cross-platform MIT Meep + MPB runtime detector and runner (native / WSL2 / Docker)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import importlib.util
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from typing import Any

from eda_automation.core.config import Settings, get_settings
from eda_automation.core.exceptions import MeepNotAvailableError, MeepSimulationError

logger = logging.getLogger(__name__)

_ENGINE_SCRIPT_PATH = Path(__file__).resolve().with_name("engine.py")


class MeepRuntimeMode(str, Enum):
    """Execution environments supported for running MIT Meep + MPB."""

    AUTO = "auto"
    NATIVE = "native"
    WSL = "wsl"
    DOCKER = "docker"


@dataclass(frozen=True)
class MeepRuntimeInfo:
    """Verified Meep runtime environment metadata."""

    available: bool
    mode: str
    version: str | None
    mpb_available: bool
    python_command: list[str]
    detail: str


def windows_to_wsl_path(path: Path) -> str:
    """Convert a Windows absolute path (``D:\\foo\\bar``) to a WSL2 mount path (``/mnt/d/foo/bar``)."""
    resolved = path.resolve()
    drive = resolved.drive
    if not drive:
        return resolved.as_posix()
    drive_letter = drive.rstrip(":").lower()
    tail = resolved.as_posix()[len(drive) :].lstrip("/")
    return f"/mnt/{drive_letter}/{tail}"


_PROBE_PREFIX = "MEEP_PROBE_JSON:"


def _extract_probe_payload(stdout: str) -> dict[str, Any]:
    """Extract our tagged JSON probe payload even when Meep prints trailing runtime lines."""
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith(_PROBE_PREFIX):
            return json.loads(stripped[len(_PROBE_PREFIX) :])
    raise ValueError(f"Probe tag '{_PROBE_PREFIX}' not found in stdout: {stdout!r}")


def _probe_native_meep() -> MeepRuntimeInfo:
    if importlib.util.find_spec("meep") is None:
        return MeepRuntimeInfo(
            available=False,
            mode="native",
            version=None,
            mpb_available=False,
            python_command=[sys.executable],
            detail="Python package 'meep' is not installed in the active interpreter.",
        )

    probe_code = (
        "import json, meep as mp; "
        "from meep import mpb; "
        f"print('{_PROBE_PREFIX}' + json.dumps({{'version': mp.__version__, 'mpb': hasattr(mpb, 'ModeSolver')}}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if proc.returncode != 0:
        return MeepRuntimeInfo(
            available=False,
            mode="native",
            version=None,
            mpb_available=False,
            python_command=[sys.executable],
            detail=f"Native meep import failed: {proc.stderr.strip() or proc.stdout.strip()}",
        )
    data = _extract_probe_payload(proc.stdout)
    return MeepRuntimeInfo(
        available=True,
        mode="native",
        version=str(data.get("version")),
        mpb_available=bool(data.get("mpb", False)),
        python_command=[sys.executable],
        detail=f"Native Python Meep {data.get('version')} is available.",
    )


def _probe_wsl_meep(distro: str, wsl_python: str) -> MeepRuntimeInfo:
    if platform.system() != "Windows":
        return MeepRuntimeInfo(
            available=False,
            mode="wsl",
            version=None,
            mpb_available=False,
            python_command=[],
            detail="WSL2 backend is only applicable on Windows hosts.",
        )

    wsl_exe = shutil.which("wsl") or r"C:\Windows\System32\wsl.exe"
    if not Path(wsl_exe).exists() and shutil.which(wsl_exe) is None:
        return MeepRuntimeInfo(
            available=False,
            mode="wsl",
            version=None,
            mpb_available=False,
            python_command=[],
            detail="wsl.exe was not found on this Windows host.",
        )

    probe_code = (
        "import json, meep as mp; "
        "from meep import mpb; "
        f"print('{_PROBE_PREFIX}' + json.dumps({{'version': mp.__version__, 'mpb': hasattr(mpb, 'ModeSolver')}}))"
    )
    cmd = [wsl_exe, "-d", distro, "--", wsl_python, "-c", probe_code]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    except Exception as exc:
        return MeepRuntimeInfo(
            available=False,
            mode="wsl",
            version=None,
            mpb_available=False,
            python_command=[],
            detail=f"WSL2 probe failed: {exc}",
        )

    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or "").strip()
        return MeepRuntimeInfo(
            available=False,
            mode="wsl",
            version=None,
            mpb_available=False,
            python_command=[],
            detail=f"WSL2 ({distro}) Meep check failed ({wsl_python}): {err_text}",
        )

    try:
        data = _extract_probe_payload(proc.stdout)
    except Exception as exc:
        return MeepRuntimeInfo(
            available=False,
            mode="wsl",
            version=None,
            mpb_available=False,
            python_command=[],
            detail=f"Unexpected WSL2 probe output: {proc.stdout!r} ({exc})",
        )

    return MeepRuntimeInfo(
        available=True,
        mode="wsl",
        version=str(data.get("version")),
        mpb_available=bool(data.get("mpb", False)),
        python_command=[wsl_exe, "-d", distro, "--", wsl_python],
        detail=f"WSL2 ({distro}) Meep {data.get('version')} via {wsl_python}.",
    )


def _probe_docker_meep(image: str) -> MeepRuntimeInfo:
    docker_exe = shutil.which("docker")
    if not docker_exe:
        return MeepRuntimeInfo(
            available=False,
            mode="docker",
            version=None,
            mpb_available=False,
            python_command=[],
            detail="docker CLI not found in PATH.",
        )

    try:
        proc = subprocess.run(
            [docker_exe, "image", "inspect", image],
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
        )
    except Exception as exc:
        return MeepRuntimeInfo(
            available=False,
            mode="docker",
            version=None,
            mpb_available=False,
            python_command=[],
            detail=f"Docker probe failed: {exc}",
        )

    if proc.returncode != 0:
        return MeepRuntimeInfo(
            available=False,
            mode="docker",
            version=None,
            mpb_available=False,
            python_command=[],
            detail=f"Docker image '{image}' is not available or Docker daemon is stopped.",
        )

    return MeepRuntimeInfo(
        available=True,
        mode="docker",
        version="docker",
        mpb_available=True,
        python_command=[docker_exe, "run", "--rm", image],
        detail=f"Docker Meep image '{image}' is available.",
    )


def detect_meep_runtime(settings: Settings | None = None) -> MeepRuntimeInfo:
    """Detect whether MIT Meep + MPB is usable via native Python, WSL2, or Docker."""
    active = settings or get_settings()
    mode = MeepRuntimeMode(active.meep_runtime_mode)

    if mode == MeepRuntimeMode.NATIVE:
        return _probe_native_meep()
    if mode == MeepRuntimeMode.WSL:
        return _probe_wsl_meep(active.meep_wsl_distro, active.meep_wsl_python)
    if mode == MeepRuntimeMode.DOCKER:
        return _probe_docker_meep(active.meep_docker_image)

    # AUTO mode: prefer native on Linux/macOS; try native then WSL2 then Docker on Windows.
    native_info = _probe_native_meep()
    if native_info.available:
        return native_info

    if platform.system() == "Windows":
        wsl_info = _probe_wsl_meep(active.meep_wsl_distro, active.meep_wsl_python)
        if wsl_info.available:
            return wsl_info
        docker_info = _probe_docker_meep(active.meep_docker_image)
        if docker_info.available:
            return docker_info
        return MeepRuntimeInfo(
            available=False,
            mode="auto",
            version=None,
            mpb_available=False,
            python_command=[],
            detail=(
                f"Meep not available. WSL2: {wsl_info.detail} | Docker: {docker_info.detail}"
            ),
        )

    return native_info


def run_meep_engine(
    workflow_name: str,
    params: dict[str, Any],
    *,
    job_dir: Path,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute a Meep/MPB engine workflow in the configured runtime and return JSON results."""
    active = settings or get_settings()
    runtime = detect_meep_runtime(active)
    if not runtime.available:
        raise MeepNotAvailableError(
            f"MIT Meep runtime is not available ({runtime.detail}). "
            "Install pymeep in WSL2 (/opt/meep-env), native conda-forge, or build docker/meep/Dockerfile."
        )

    job_dir = job_dir.resolve()
    job_dir.mkdir(parents=True, exist_ok=True)
    params_file = job_dir / "_meep_params.json"
    result_file = job_dir / "meep_result.json"
    if result_file.exists():
        result_file.unlink()

    params_file.write_text(json.dumps(params, indent=2), encoding="utf-8")

    if runtime.mode == "native":
        cmd = [
            *runtime.python_command,
            str(_ENGINE_SCRIPT_PATH),
            workflow_name,
            str(params_file),
            str(job_dir),
        ]
    elif runtime.mode == "wsl":
        cmd = [
            *runtime.python_command,
            windows_to_wsl_path(_ENGINE_SCRIPT_PATH),
            workflow_name,
            windows_to_wsl_path(params_file),
            windows_to_wsl_path(job_dir),
        ]
    elif runtime.mode == "docker":
        docker_exe = shutil.which("docker") or "docker"
        cmd = [
            docker_exe,
            "run",
            "--rm",
            "-v",
            f"{_ENGINE_SCRIPT_PATH.parent}:/engine:ro",
            "-v",
            f"{job_dir}:/work",
            active.meep_docker_image,
            "python",
            "/engine/engine.py",
            workflow_name,
            "/work/_meep_params.json",
            "/work",
        ]
    else:
        raise MeepSimulationError(f"Unsupported resolved Meep runtime mode: {runtime.mode}")

    logger.info(
        "Launching Meep workflow '%s' via %s runtime (version=%s)",
        workflow_name,
        runtime.mode,
        runtime.version,
    )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )

    if proc.stdout:
        logger.info("Meep stdout:\n%s", proc.stdout.strip())
    if proc.stderr:
        logger.warning("Meep stderr:\n%s", proc.stderr.strip())

    # Remove internal parameter handoff file so it is not listed as a user artifact.
    if params_file.exists():
        params_file.unlink()

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        raise MeepSimulationError(
            f"Meep workflow '{workflow_name}' failed in '{runtime.mode}' runtime: {detail}"
        )

    if not result_file.is_file():
        raise MeepSimulationError(
            f"Meep workflow '{workflow_name}' exited cleanly but did not write meep_result.json."
        )

    result = json.loads(result_file.read_text(encoding="utf-8"))
    # Clean up internal handoff JSON while keeping modes_summary.json / spectrum.json / PNGs.
    result_file.unlink()
    result["runtime_mode"] = runtime.mode
    return result
