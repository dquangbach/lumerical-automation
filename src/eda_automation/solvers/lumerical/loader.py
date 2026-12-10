"""Ansys Lumerical installation validator and Python API backend loader."""

from __future__ import annotations

from dataclasses import dataclass
import importlib.metadata
import importlib.util
import logging
import os
from pathlib import Path
import platform
import re
import sys
from types import ModuleType
from typing import Any

from eda_automation.core.config import LumericalBackend, Settings, get_settings
from eda_automation.core.exceptions import (
    LumericalAPIImportError,
    LumericalInstallationNotFoundError,
)

logger = logging.getLogger(__name__)

_VERSION_DIR_PATTERN = re.compile(r"^v(\d{2})(\d)$", re.IGNORECASE)
_DLL_DIRECTORY_HANDLES: dict[str, Any] = {}


@dataclass(frozen=True)
class LumericalInstallation:
    """Validated filesystem layout for an Ansys Lumerical installation."""

    root_dir: Path
    version_tag: str
    bin_dir: Path
    api_python_dir: Path
    native_lumapi_path: Path
    interop_library_path: Path
    fdtd_executable: Path
    mode_executable: Path


@dataclass(frozen=True)
class LoadedLumericalAPI:
    """Container for a loaded Lumerical Python API module and its metadata."""

    module: ModuleType
    backend: LumericalBackend
    backend_version: str
    installation: LumericalInstallation


def _platform_filenames() -> tuple[str, str, str]:
    """Return ``(interop_lib_name, fdtd_exe_name, mode_exe_name)`` for the host OS."""
    system = platform.system()
    if system == "Windows":
        return ("interopapi.dll", "fdtd-solutions.exe", "mode-solutions.exe")
    if system == "Linux":
        return ("libinterop-api.so.1", "fdtd-solutions", "mode-solutions")
    raise LumericalInstallationNotFoundError(
        f"Unsupported operating system '{system}'. Ansys Lumerical Python integration "
        "is supported on Windows and Linux."
    )


def _is_version_root(directory: Path) -> bool:
    """Return True if ``directory`` directly contains ``bin`` and ``api/python``."""
    return (directory / "bin").is_dir() and (directory / "api" / "python").is_dir()


def resolve_lumerical_home(configured_path: Path | str | None) -> Path:
    """Resolve ``LUMERICAL_HOME`` to a concrete version-specific Lumerical root.

    Accepts either a version-specific path (e.g., ``D:\\Program Files\\Lumerical\\v241``)
    or a parent installation directory containing versioned subdirectories (``v241``).
    """
    raw_path: Path | str | None = configured_path or os.environ.get("LUMERICAL_HOME")
    if raw_path is None or str(raw_path).strip() == "":
        raise LumericalInstallationNotFoundError(
            "LUMERICAL_HOME is not configured. Set LUMERICAL_HOME in your environment "
            "or .env file (for example: LUMERICAL_HOME=\"D:\\Program Files\\Lumerical\\v241\")."
        )

    candidate = Path(raw_path).expanduser().resolve()
    if not candidate.exists():
        raise LumericalInstallationNotFoundError(
            f"Configured LUMERICAL_HOME path does not exist: {candidate}"
        )
    if not candidate.is_dir():
        raise LumericalInstallationNotFoundError(
            f"Configured LUMERICAL_HOME path is not a directory: {candidate}"
        )

    if _is_version_root(candidate):
        return candidate

    # Search immediate subdirectories for versioned installations such as v241.
    versioned_candidates: list[tuple[int, int, Path]] = []
    for child in candidate.iterdir():
        if not child.is_dir():
            continue
        match = _VERSION_DIR_PATTERN.match(child.name)
        if match and _is_version_root(child):
            year = int(match.group(1))
            release = int(match.group(2))
            versioned_candidates.append((year, release, child.resolve()))

    if versioned_candidates:
        versioned_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        selected = versioned_candidates[0][2]
        logger.info(
            "Resolved parent Lumerical directory '%s' to versioned installation '%s'",
            candidate,
            selected,
        )
        return selected

    raise LumericalInstallationNotFoundError(
        f"Could not find a valid Lumerical installation at '{candidate}'. "
        "Expected 'bin/' and 'api/python/' directories either directly under "
        "LUMERICAL_HOME or inside a versioned subdirectory such as 'v241'."
    )


def validate_lumerical_installation(
    configured_path: Path | str | None,
) -> LumericalInstallation:
    """Validate Lumerical directories, Python API files, interop DLL, and solver binaries."""
    root_dir = resolve_lumerical_home(configured_path)
    interop_name, fdtd_name, mode_name = _platform_filenames()

    bin_dir = root_dir / "bin"
    api_python_dir = root_dir / "api" / "python"
    native_lumapi_path = api_python_dir / "lumapi.py"
    interop_library_path = api_python_dir / interop_name
    fdtd_executable = bin_dir / fdtd_name
    mode_executable = bin_dir / mode_name

    missing_items: list[str] = []
    if not bin_dir.is_dir():
        missing_items.append(f"bin directory ({bin_dir})")
    if not api_python_dir.is_dir():
        missing_items.append(f"Python API directory ({api_python_dir})")
    if not native_lumapi_path.is_file():
        missing_items.append(f"bundled lumapi.py ({native_lumapi_path})")
    if not interop_library_path.is_file():
        missing_items.append(f"interop library ({interop_library_path})")
    if not fdtd_executable.is_file():
        missing_items.append(f"FDTD executable ({fdtd_executable})")

    if missing_items:
        joined = "; ".join(missing_items)
        raise LumericalInstallationNotFoundError(
            f"Incomplete Lumerical installation at '{root_dir}'. Missing required components: {joined}"
        )

    return LumericalInstallation(
        root_dir=root_dir,
        version_tag=root_dir.name,
        bin_dir=bin_dir,
        api_python_dir=api_python_dir,
        native_lumapi_path=native_lumapi_path,
        interop_library_path=interop_library_path,
        fdtd_executable=fdtd_executable,
        mode_executable=mode_executable,
    )


def _normalize_path_key(path: Path) -> str:
    resolved = str(path.resolve())
    return resolved.casefold() if os.name == "nt" else resolved


def _prepend_to_process_path(directories: list[Path]) -> None:
    """Prepend directories to ``os.environ['PATH']`` without duplicating entries."""
    raw_current = os.environ.get("PATH", "")
    existing_parts = [part for part in raw_current.split(os.pathsep) if part]
    existing_keys = {
        (part.casefold() if os.name == "nt" else part) for part in existing_parts
    }

    prepend_parts: list[str] = []
    for directory in directories:
        dir_str = str(directory.resolve())
        key = dir_str.casefold() if os.name == "nt" else dir_str
        if key not in existing_keys:
            prepend_parts.append(dir_str)
            existing_keys.add(key)

    if prepend_parts:
        os.environ["PATH"] = os.pathsep.join([*prepend_parts, *existing_parts])


def configure_lumerical_environment(installation: LumericalInstallation) -> None:
    """Configure ``LUMERICAL_HOME``, ``PATH``, and Windows DLL search directories.

    Must be called before importing ``ansys.lumerical.core`` or ``lumapi``.
     Note: ``ansys-api-lumerical`` 0.2.0 joins ``LUMERICALINSTALLDIR`` with ``"/bin"``
    on Windows (which resolves to ``<drive>:/bin`` rather than ``<LUMERICAL_HOME>\\bin``),
    so explicitly prepending ``installation.bin_dir`` to ``PATH`` ensures ``appOpen``
    reliably locates ``fdtd-solutions.exe`` and ``mode-solutions.exe``.
    """
    os.environ["LUMERICAL_HOME"] = str(installation.root_dir)
    _prepend_to_process_path([installation.bin_dir, installation.api_python_dir])

    add_dll_directory = getattr(os, "add_dll_directory", None)
    if callable(add_dll_directory):
        for dll_dir in (installation.bin_dir, installation.api_python_dir):
            key = _normalize_path_key(dll_dir)
            if key not in _DLL_DIRECTORY_HANDLES:
                _DLL_DIRECTORY_HANDLES[key] = add_dll_directory(str(dll_dir))


def _ensure_64bit_python() -> None:
    """Verify the active Python interpreter is 64-bit before importing lumapi."""
    if sys.maxsize <= 2**32:
        raise LumericalAPIImportError(
            "Ansys Lumerical Python API requires 64-bit Python, "
            "but a 32-bit Python interpreter is running."
        )


def get_pylumerical_version() -> str | None:
    """Return installed ``ansys-lumerical-core`` package version if present."""
    try:
        return importlib.metadata.version("ansys-lumerical-core")
    except importlib.metadata.PackageNotFoundError:
        return None


def _load_pylumerical_backend(
    installation: LumericalInstallation,
) -> LoadedLumericalAPI:
    """Import ``ansys.lumerical.core as lumapi`` and verify interop library loading."""
    try:
        import ansys.lumerical.core as lumapi
        import ansys.api.lumerical.lumapi as raw_ansys_lumapi
    except Exception as exc:
        raise LumericalAPIImportError(
            f"Failed to import PyLumerical ('ansys.lumerical.core'): {exc}. "
            "Verify that 'ansys-lumerical-core' is installed in your virtual environment "
            "or set LUMERICAL_BACKEND=native to use the bundled lumapi.py fallback."
        ) from exc

    try:
        lumapi.InteropPaths.setLumericalInstallPath(str(installation.root_dir))
        iapi = raw_ansys_lumapi.initLib({})
        major_ver, minor_ver = raw_ansys_lumapi.getApiVersion(iapi)
        if major_ver < 1 and not (major_ver == -1 and minor_ver == 0):
            raise LumericalAPIImportError(
                f"Incompatible Lumerical interop API version {major_ver}.{minor_ver} "
                f"at '{installation.interop_library_path}'."
            )
    except LumericalAPIImportError:
        raise
    except Exception as exc:
        raise LumericalAPIImportError(
            f"PyLumerical imported, but failed to initialize Lumerical interop library "
            f"from '{installation.interop_library_path}': {exc}"
        ) from exc

    version = get_pylumerical_version() or getattr(lumapi, "__version__", "unknown")
    logger.info(
        "Loaded Lumerical API backend 'pylumerical' (ansys-lumerical-core %s) "
        "for installation '%s'",
        version,
        installation.root_dir,
    )
    return LoadedLumericalAPI(
        module=lumapi,
        backend=LumericalBackend.PYLUMERICAL,
        backend_version=version,
        installation=installation,
    )


def _load_native_backend(
    installation: LumericalInstallation,
) -> LoadedLumericalAPI:
    """Load the bundled ``lumapi.py`` shipped with the Lumerical installation."""
    module_name = "_eda_lumerical_native_lumapi"
    existing = sys.modules.get(module_name)
    if existing is not None:
        existing_file = Path(getattr(existing, "__file__", "")).resolve()
        if existing_file == installation.native_lumapi_path.resolve():
            lumapi_native = existing
        else:
            lumapi_native = None
    else:
        lumapi_native = None

    if lumapi_native is None:
        api_dir_str = str(installation.api_python_dir)
        if api_dir_str not in sys.path:
            sys.path.insert(0, api_dir_str)

        spec = importlib.util.spec_from_file_location(
            module_name,
            str(installation.native_lumapi_path),
        )
        if spec is None or spec.loader is None:
            raise LumericalAPIImportError(
                f"Unable to create module spec for bundled lumapi.py at "
                f"'{installation.native_lumapi_path}'."
            )

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            sys.modules.pop(module_name, None)
            raise LumericalAPIImportError(
                f"Failed to import bundled lumapi.py from "
                f"'{installation.native_lumapi_path}': {exc}"
            ) from exc
        lumapi_native = module

    try:
        lumapi_native.initLib({})
    except Exception as exc:
        raise LumericalAPIImportError(
            f"Bundled lumapi.py loaded, but failed to initialize interop library "
            f"'{installation.interop_library_path}': {exc}"
        ) from exc

    version = f"bundled-{installation.version_tag}"
    logger.info(
        "Loaded Lumerical API backend 'native' (%s) from '%s'",
        version,
        installation.native_lumapi_path,
    )
    return LoadedLumericalAPI(
        module=lumapi_native,
        backend=LumericalBackend.NATIVE,
        backend_version=version,
        installation=installation,
    )


def load_lumerical_api(
    *,
    settings: Settings | None = None,
    backend: LumericalBackend | str | None = None,
) -> LoadedLumericalAPI:
    """Validate installation, configure environment, and load the Lumerical Python API.

    Parameters
    ----------
    settings:
        Optional ``Settings`` instance. Defaults to :func:`get_settings`.
    backend:
        Optional override for backend selection (``pylumerical``, ``native``, or ``auto``).
    """
    _ensure_64bit_python()
    active_settings = settings or get_settings()
    selected_backend = (
        LumericalBackend(backend)
        if isinstance(backend, str)
        else (backend or active_settings.lumerical_backend)
    )

    installation = validate_lumerical_installation(active_settings.lumerical_home)
    configure_lumerical_environment(installation)

    if selected_backend == LumericalBackend.PYLUMERICAL:
        return _load_pylumerical_backend(installation)

    if selected_backend == LumericalBackend.NATIVE:
        return _load_native_backend(installation)

    if selected_backend == LumericalBackend.AUTO:
        try:
            return _load_pylumerical_backend(installation)
        except LumericalAPIImportError as pylumerical_err:
            logger.warning(
                "PyLumerical backend failed (%s); falling back to bundled native lumapi.py",
                pylumerical_err,
            )
            try:
                return _load_native_backend(installation)
            except LumericalAPIImportError as native_err:
                raise LumericalAPIImportError(
                    f"Both PyLumerical and native lumapi backends failed. "
                    f"PyLumerical error: {pylumerical_err} | Native error: {native_err}"
                ) from native_err

    raise LumericalAPIImportError(f"Unsupported backend selection: {selected_backend}")

