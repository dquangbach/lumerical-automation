"""Environment-driven configuration management for EDA automation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import logging
import os
from pathlib import Path

from eda_automation.core.exceptions import ConfigurationError

logger = logging.getLogger(__name__)

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


class LumericalBackend(str, Enum):
    """Supported Python API backends for Ansys Lumerical."""

    PYLUMERICAL = "pylumerical"
    NATIVE = "native"
    AUTO = "auto"


def _discover_project_root() -> Path:
    """Locate the repository root relative to this module or current working directory."""
    module_candidate = Path(__file__).resolve().parents[3]
    if (module_candidate / "pyproject.toml").is_file():
        return module_candidate
    return Path.cwd().resolve()


def parse_dotenv_file(dotenv_path: Path) -> dict[str, str]:
    """Parse key-value pairs from a ``.env`` file without external dependencies.

    Preserves Windows backslashes inside quoted and unquoted paths.
    """
    values: dict[str, str] = {}
    if not dotenv_path.is_file():
        return values

    for line_number, raw_line in enumerate(
        dotenv_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            logger.warning("Skipping malformed line %d in %s", line_number, dotenv_path)
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()

        if key:
            values[key] = value

    return values


def _resolve_dotenv_path(dotenv_path: Path | None, project_root: Path) -> Path | None:
    """Find the active ``.env`` file if one exists."""
    if dotenv_path is not None:
        resolved = dotenv_path.expanduser().resolve()
        if not resolved.is_file():
            raise ConfigurationError(f"Specified .env file does not exist: {resolved}")
        return resolved

    env_override = os.environ.get("EDA_ENV_FILE")
    if env_override:
        resolved = Path(env_override).expanduser().resolve()
        if not resolved.is_file():
            raise ConfigurationError(f"EDA_ENV_FILE points to a missing file: {resolved}")
        return resolved

    for candidate in (Path.cwd() / ".env", project_root / ".env"):
        resolved = candidate.resolve()
        if resolved.is_file():
            return resolved

    return None


def _parse_bool(raw_value: str, var_name: str) -> bool:
    normalized = raw_value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigurationError(
        f"Invalid boolean value '{raw_value}' for {var_name}. "
        "Expected one of: true, false, 1, 0, yes, no, on, off."
    )


def _parse_positive_int(raw_value: str, var_name: str) -> int:
    try:
        parsed = int(raw_value.strip())
    except ValueError as exc:
        raise ConfigurationError(
            f"Invalid integer value '{raw_value}' for {var_name}."
        ) from exc
    if parsed <= 0:
        raise ConfigurationError(f"{var_name} must be a positive integer, got {parsed}.")
    return parsed


def _parse_backend(raw_value: str) -> LumericalBackend:
    normalized = raw_value.strip().lower()
    try:
        return LumericalBackend(normalized)
    except ValueError as exc:
        valid = ", ".join(item.value for item in LumericalBackend)
        raise ConfigurationError(
            f"Invalid LUMERICAL_BACKEND='{raw_value}'. Expected one of: {valid}."
        ) from exc


def _parse_ansys_license_endpoint(raw_license_spec: str | None) -> tuple[str, int]:
    """Extract ``(host, port)`` from ``ANSYSLMD_LICENSE_FILE`` such as ``1055@localhost``."""
    default_host, default_port = "127.0.0.1", 1055
    if not raw_license_spec:
        return default_host, default_port

    # Take the first entry if multiple servers are delimited by ';' or ':'.
    first_entry = raw_license_spec.split(";")[0].strip()
    if "@" not in first_entry:
        return default_host, default_port

    port_part, host_part = first_entry.split("@", 1)
    host = host_part.strip() or default_host
    if host.lower() == "localhost":
        host = "127.0.0.1"
    try:
        port = int(port_part.strip())
        if 1 <= port <= 65535:
            return host, port
    except ValueError:
        pass
    return host, default_port


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for EDA automation and FastAPI worker server."""

    project_root: Path
    lumerical_home: Path | None
    lumerical_backend: LumericalBackend = LumericalBackend.PYLUMERICAL
    hide_gui: bool = False
    artifacts_dir: Path = Path("artifacts")
    log_level: str = "INFO"
    dotenv_file: Path | None = None
    # Remote FastAPI server & job execution settings
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_token: str | None = None
    job_timeout_seconds: int = 1800
    max_concurrent_jobs: int = 1
    license_check_host: str = "127.0.0.1"
    license_check_port: int = 1055
    # Open-source MIT Meep + MPB runtime settings
    meep_runtime_mode: str = "auto"
    meep_wsl_distro: str = "Ubuntu"
    meep_wsl_python: str = "/opt/meep-env/bin/python"
    meep_docker_image: str = "eda-automation-meep:latest"

    @property
    def gui_visible(self) -> bool:
        """Return True when CAD/GUI windows should be visible by default."""
        return not self.hide_gui

    @property
    def jobs_dir(self) -> Path:
        """Directory storing per-job isolated workspaces and status metadata."""
        return self.artifacts_dir / "jobs"

    @property
    def templates_dir(self) -> Path:
        """Directory storing version-controlled Lumerical simulation templates."""
        return self.project_root / "templates"

    def ensure_artifacts_dir(self) -> Path:
        """Create the configured artifacts directory if needed and return it."""
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        return self.artifacts_dir

    def ensure_jobs_dir(self) -> Path:
        """Create the isolated jobs directory if needed and return it."""
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        return self.jobs_dir


_CACHED_SETTINGS: Settings | None = None


def load_settings(dotenv_path: Path | None = None) -> Settings:
    """Load settings from process environment variables and optional ``.env`` file.

    Process environment variables always take precedence over ``.env`` entries.
    """
    project_root = _discover_project_root()
    resolved_dotenv = _resolve_dotenv_path(dotenv_path, project_root)
    dotenv_values = parse_dotenv_file(resolved_dotenv) if resolved_dotenv else {}

    def _get(name: str, default: str | None = None) -> str | None:
        if name in os.environ and os.environ[name].strip() != "":
            return os.environ[name].strip()
        if name in dotenv_values and dotenv_values[name].strip() != "":
            return dotenv_values[name].strip()
        return default

    raw_lumerical_home = _get("LUMERICAL_HOME")
    lumerical_home = Path(raw_lumerical_home).expanduser() if raw_lumerical_home else None

    raw_backend = _get("LUMERICAL_BACKEND", LumericalBackend.PYLUMERICAL.value)
    assert raw_backend is not None
    backend = _parse_backend(raw_backend)

    raw_hide_gui = _get("LUMERICAL_HIDE_GUI", "false")
    assert raw_hide_gui is not None
    hide_gui = _parse_bool(raw_hide_gui, "LUMERICAL_HIDE_GUI")

    raw_artifacts_dir = _get("EDA_ARTIFACTS_DIR", "artifacts")
    assert raw_artifacts_dir is not None
    artifacts_candidate = Path(raw_artifacts_dir).expanduser()
    artifacts_dir = (
        artifacts_candidate.resolve()
        if artifacts_candidate.is_absolute()
        else (project_root / artifacts_candidate).resolve()
    )

    log_level = (_get("EDA_LOG_LEVEL", "INFO") or "INFO").upper()

    api_host = _get("EDA_API_HOST", "127.0.0.1") or "127.0.0.1"
    raw_api_port = _get("EDA_API_PORT", "8000")
    assert raw_api_port is not None
    api_port = _parse_positive_int(raw_api_port, "EDA_API_PORT")
    if api_port > 65535:
        raise ConfigurationError(f"EDA_API_PORT must be <= 65535, got {api_port}.")

    api_token = _get("EDA_API_TOKEN")

    raw_timeout = _get("EDA_JOB_TIMEOUT_SECONDS", "1800")
    assert raw_timeout is not None
    job_timeout_seconds = _parse_positive_int(raw_timeout, "EDA_JOB_TIMEOUT_SECONDS")

    raw_max_jobs = _get("EDA_MAX_CONCURRENT_JOBS", "1")
    assert raw_max_jobs is not None
    max_concurrent_jobs = _parse_positive_int(raw_max_jobs, "EDA_MAX_CONCURRENT_JOBS")

    inferred_lic_host, inferred_lic_port = _parse_ansys_license_endpoint(
        _get("ANSYSLMD_LICENSE_FILE")
    )
    license_check_host = _get("EDA_LICENSE_HOST", inferred_lic_host) or inferred_lic_host
    raw_lic_port = _get("EDA_LICENSE_PORT", str(inferred_lic_port))
    assert raw_lic_port is not None
    license_check_port = _parse_positive_int(raw_lic_port, "EDA_LICENSE_PORT")

    meep_runtime_mode = (_get("EDA_MEEP_RUNTIME", "auto") or "auto").lower()
    if meep_runtime_mode not in {"auto", "native", "wsl", "docker"}:
        raise ConfigurationError(
            f"Invalid EDA_MEEP_RUNTIME='{meep_runtime_mode}'. Expected one of: auto, native, wsl, docker."
        )
    meep_wsl_distro = _get("EDA_MEEP_WSL_DISTRO", "Ubuntu") or "Ubuntu"
    meep_wsl_python = _get("EDA_MEEP_WSL_PYTHON", "/opt/meep-env/bin/python") or "/opt/meep-env/bin/python"
    meep_docker_image = (
        _get("EDA_MEEP_DOCKER_IMAGE", "eda-automation-meep:latest")
        or "eda-automation-meep:latest"
    )

    return Settings(
        project_root=project_root,
        lumerical_home=lumerical_home,
        lumerical_backend=backend,
        hide_gui=hide_gui,
        artifacts_dir=artifacts_dir,
        log_level=log_level,
        dotenv_file=resolved_dotenv,
        api_host=api_host,
        api_port=api_port,
        api_token=api_token,
        job_timeout_seconds=job_timeout_seconds,
        max_concurrent_jobs=max_concurrent_jobs,
        license_check_host=license_check_host,
        license_check_port=license_check_port,
        meep_runtime_mode=meep_runtime_mode,
        meep_wsl_distro=meep_wsl_distro,
        meep_wsl_python=meep_wsl_python,
        meep_docker_image=meep_docker_image,
    )


def get_settings(*, dotenv_path: Path | None = None, reload: bool = False) -> Settings:
    """Return cached application settings, reloading if requested."""
    global _CACHED_SETTINGS
    if dotenv_path is not None:
        return load_settings(dotenv_path=dotenv_path)
    if _CACHED_SETTINGS is None or reload:
        _CACHED_SETTINGS = load_settings()
    return _CACHED_SETTINGS
