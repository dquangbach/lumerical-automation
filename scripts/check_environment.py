"""Inspect Python environment, Lumerical installation, and API backend import status."""

from __future__ import annotations

import importlib.metadata
import logging
from pathlib import Path
import platform
import struct
import sys

# Allow direct execution from repository root even before editable install.
_REPO_SRC = Path(__file__).resolve().parents[1] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from eda_automation.core.config import get_settings
from eda_automation.core.exceptions import EDAAutomationError
from eda_automation.solvers.lumerical.loader import (
    get_pylumerical_version,
    load_lumerical_api,
    validate_lumerical_installation,
)


def _package_version(dist_name: str) -> str:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def main() -> int:
    """Run environment and API import diagnostics without opening a solver license."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )

    print("=" * 72)
    print("EDA Automation - Lumerical Environment Check")
    print("=" * 72)

    arch_bits = struct.calcsize("P") * 8
    arch_tuple = platform.architecture()
    pylumerical_ver = get_pylumerical_version() or "not installed"
    ansys_api_ver = _package_version("ansys-api-lumerical")

    print(f"Python executable          : {sys.executable}")
    print(f"Python version             : {platform.python_version()} ({sys.version.splitlines()[0]})")
    print(f"Python architecture        : {arch_bits}-bit ({arch_tuple[0]}, {arch_tuple[1]}, {platform.machine()})")
    print(f"PyLumerical version        : {pylumerical_ver} (ansys-api-lumerical: {ansys_api_ver})")

    try:
        settings = get_settings(reload=True)
    except EDAAutomationError as exc:
        print(f"\n[FAIL] Configuration error: {exc}")
        return 1

    print(f"Active .env file           : {settings.dotenv_file or 'none (using environment/defaults)'}")
    print(f"Configured LUMERICAL_HOME  : {settings.lumerical_home or 'not set'}")
    print(f"Configured API backend     : {settings.lumerical_backend.value}")
    print(f"Default GUI visibility     : {'visible' if settings.gui_visible else 'hidden'} (LUMERICAL_HIDE_GUI={settings.hide_gui})")
    print(f"Artifacts directory        : {settings.artifacts_dir}")

    try:
        installation = validate_lumerical_installation(settings.lumerical_home)
    except EDAAutomationError as exc:
        print(f"\n[FAIL] Lumerical installation validation failed: {exc}")
        return 1

    print("-" * 72)
    print(f"Verified Lumerical root    : {installation.root_dir}")
    print(f"Detected version tag       : {installation.version_tag}")
    print(f"Native lumapi.py           : {'FOUND' if installation.native_lumapi_path.is_file() else 'MISSING'} ({installation.native_lumapi_path})")
    print(f"Interop library            : {'FOUND' if installation.interop_library_path.is_file() else 'MISSING'} ({installation.interop_library_path})")
    print(f"FDTD executable            : {'FOUND' if installation.fdtd_executable.is_file() else 'MISSING'} ({installation.fdtd_executable})")
    print(f"MODE executable            : {'FOUND' if installation.mode_executable.is_file() else 'MISSING'} ({installation.mode_executable})")

    print("-" * 72)
    try:
        loaded = load_lumerical_api(settings=settings)
    except EDAAutomationError as exc:
        print(f"API import status          : FAILED ({exc})")
        return 1

    module_path = getattr(loaded.module, "__file__", "<unknown>")
    print(f"API import status          : SUCCESS")
    print(f"Active API backend         : {loaded.backend.value} ({loaded.backend_version})")
    print(f"Loaded API module path     : {module_path}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

