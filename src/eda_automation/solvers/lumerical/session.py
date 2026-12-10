"""Context-managed session lifecycle for Ansys Lumerical FDTD and MODE solvers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum
import logging
from pathlib import Path
from typing import Any

from eda_automation.core.config import LumericalBackend, Settings, get_settings
from eda_automation.core.exceptions import (
    LumericalInstallationNotFoundError,
    LumericalSessionError,
)
from eda_automation.solvers.lumerical.loader import (
    LoadedLumericalAPI,
    load_lumerical_api,
)

logger = logging.getLogger(__name__)


class SolverType(str, Enum):
    """Supported Ansys Lumerical photonic solvers."""

    FDTD = "fdtd"
    MODE = "mode"


def _classify_session_error(
    solver: SolverType,
    hide: bool,
    exc: Exception,
) -> str:
    """Build an actionable diagnostic message for session startup failures."""
    raw_msg = str(exc).strip() or repr(exc)
    lowered = raw_msg.lower()
    gui_mode = "hidden (headless)" if hide else "GUI-visible"

    hints: list[str] = []
    if (
        "license" in lowered
        or "flexlm" in lowered
        or "ansyslmd" in lowered
        or "session not found" in lowered
        or "appopened" in lowered
    ):
        hints.append(
            "Verify that the Ansys License Manager is reachable, a valid Lumerical "
            f"{solver.value.upper()} GUI/CAD license seat is available, and local TCP "
            "loopback connections for Lumerical interop are permitted."
        )
    if not hide and ("display" in lowered or "qt" in lowered or "xcb" in lowered):
        hints.append(
            "An active desktop display session may be required for GUI-visible mode, "
            "or retry with hide=True."
        )

    base = (
        f"Failed to initialize Lumerical {solver.value.upper()} session "
        f"in {gui_mode} mode: {raw_msg}"
    )
    if hints:
        return f"{base} | Hint: {' '.join(hints)}"
    return base


class LumericalSession:
    """Reusable context-managed wrapper for a Lumerical FDTD or MODE session.

    Guarantees deterministic session closure on context exit so CAD processes are
    never leaked.
    """

    def __init__(
        self,
        solver: SolverType | str = SolverType.FDTD,
        *,
        hide: bool | None = None,
        project: Path | str | None = None,
        server_args: dict[str, Any] | None = None,
        backend: LumericalBackend | str | None = None,
        settings: Settings | None = None,
    ) -> None:
        try:
            self._solver = (
                solver if isinstance(solver, SolverType) else SolverType(solver.lower())
            )
        except ValueError as exc:
            valid = ", ".join(item.value for item in SolverType)
            raise LumericalSessionError(
                f"Unsupported solver '{solver}'. Supported solvers: {valid}."
            ) from exc

        self._settings = settings or get_settings()
        self._hide = self._settings.hide_gui if hide is None else bool(hide)
        self._project = Path(project).expanduser().resolve() if project else None
        self._server_args = dict(server_args) if server_args else {}
        # Never allow keepCADOpened=True to leak orphaned CAD processes after exit.
        self._server_args.pop("keepCADOpened", None)
        self._backend_override = backend

        self._loaded_api: LoadedLumericalAPI | None = None
        self._raw: Any = None

    @property
    def solver(self) -> SolverType:
        """Solver type (``FDTD`` or ``MODE``)."""
        return self._solver

    @property
    def hide(self) -> bool:
        """Whether the session runs with its GUI hidden."""
        return self._hide

    @property
    def backend(self) -> LumericalBackend | None:
        """Active Python API backend once loaded."""
        return self._loaded_api.backend if self._loaded_api else None

    @property
    def loaded_api(self) -> LoadedLumericalAPI | None:
        """Loaded Lumerical API metadata once initialized."""
        return self._loaded_api

    @property
    def is_open(self) -> bool:
        """Return True if an underlying Lumerical session handle is currently active."""
        if self._raw is None:
            return False
        handle_obj = getattr(self._raw, "handle", None)
        return handle_obj is not None and getattr(handle_obj, "handle", None) is not None

    @property
    def raw(self) -> Any:
        """Return the underlying ``lumapi.FDTD`` or ``lumapi.MODE`` instance."""
        if not self.is_open or self._raw is None:
            raise LumericalSessionError(
                f"Lumerical {self._solver.value.upper()} session is not open."
            )
        return self._raw

    def _verify_solver_executable(self, loaded_api: LoadedLumericalAPI) -> None:
        install = loaded_api.installation
        if self._solver == SolverType.FDTD and not install.fdtd_executable.is_file():
            raise LumericalInstallationNotFoundError(
                f"FDTD executable not found at '{install.fdtd_executable}'."
            )
        if self._solver == SolverType.MODE and not install.mode_executable.is_file():
            raise LumericalInstallationNotFoundError(
                f"MODE executable not found at '{install.mode_executable}'."
            )

    def open(self) -> LumericalSession:
        """Load the Lumerical API and launch the solver session."""
        if self.is_open:
            return self

        if self._project is not None and not self._project.is_file():
            raise LumericalSessionError(
                f"Project file to open does not exist: {self._project}"
            )

        # Let LumericalInstallationNotFoundError and LumericalAPIImportError propagate
        # untouched so callers can distinguish API load failures from session errors.
        loaded_api = load_lumerical_api(
            settings=self._settings,
            backend=self._backend_override,
        )
        self._verify_solver_executable(loaded_api)
        self._loaded_api = loaded_api

        constructor_name = "FDTD" if self._solver == SolverType.FDTD else "MODE"
        solver_cls = getattr(loaded_api.module, constructor_name, None)
        if solver_cls is None:
            raise LumericalSessionError(
                f"Loaded API module does not expose solver class '{constructor_name}'."
            )

        kwargs: dict[str, Any] = {
            "hide": self._hide,
            "serverArgs": dict(self._server_args),
        }
        if self._project is not None:
            kwargs["project"] = str(self._project)

        logger.info(
            "Opening Lumerical %s session (hide=%s, backend=%s)",
            self._solver.value.upper(),
            self._hide,
            loaded_api.backend.value,
        )
        try:
            self._raw = solver_cls(**kwargs)
        except Exception as exc:
            self._raw = None
            raise LumericalSessionError(
                _classify_session_error(self._solver, self._hide, exc)
            ) from exc

        logger.info("Lumerical %s session opened successfully", self._solver.value.upper())
        return self

    def close(self) -> None:
        """Close the active Lumerical session idempotently."""
        if self._raw is None:
            return

        raw_instance = self._raw
        self._raw = None
        logger.info("Closing Lumerical %s session", self._solver.value.upper())
        try:
            raw_instance.close()
        except Exception as exc:
            raise LumericalSessionError(
                f"Error while closing Lumerical {self._solver.value.upper()} session: {exc}"
            ) from exc
        logger.info("Lumerical %s session closed", self._solver.value.upper())

    def __enter__(self) -> LumericalSession:
        return self.open()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
    ) -> None:
        try:
            self.close()
        except LumericalSessionError:
            if exc_type is None:
                raise
            logger.exception(
                "Suppressed session close error while handling earlier exception"
            )

    def eval(self, script: str) -> None:
        """Evaluate Lumerical Scripting Language (`.lsf`) code in the active session."""
        try:
            self.raw.eval(script)
        except LumericalSessionError:
            raise
        except Exception as exc:
            raise LumericalSessionError(
                f"Lumerical script evaluation failed: {exc}"
            ) from exc

    def getv(self, name: str) -> Any:
        """Retrieve a variable from the Lumerical script workspace."""
        try:
            return self.raw.getv(name)
        except LumericalSessionError:
            raise
        except Exception as exc:
            raise LumericalSessionError(
                f"Failed to read variable '{name}' from Lumerical workspace: {exc}"
            ) from exc

    def putv(self, name: str, value: Any) -> None:
        """Send a Python variable into the Lumerical script workspace."""
        try:
            self.raw.putv(name, value)
        except LumericalSessionError:
            raise
        except Exception as exc:
            raise LumericalSessionError(
                f"Failed to write variable '{name}' to Lumerical workspace: {exc}"
            ) from exc

    def save(self, filepath: Path | str) -> Path:
        """Save the current Lumerical project to ``filepath`` and return its resolved path."""
        destination = Path(filepath).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.raw.save(str(destination))
        except LumericalSessionError:
            raise
        except Exception as exc:
            raise LumericalSessionError(
                f"Failed to save Lumerical project to '{destination}': {exc}"
            ) from exc
        return destination

    def load(self, filepath: Path | str) -> Path:
        """Load an existing Lumerical project file into the active session."""
        source = Path(filepath).expanduser().resolve()
        if not source.is_file():
            raise LumericalSessionError(f"Project file does not exist: {source}")
        try:
            self.raw.load(str(source))
        except LumericalSessionError:
            raise
        except Exception as exc:
            raise LumericalSessionError(
                f"Failed to load Lumerical project '{source}': {exc}"
            ) from exc
        return source

    def __getattr__(self, name: str) -> Any:
        """Delegate Lumerical script commands (e.g., ``addrect``, ``setnamed``) to ``raw``."""
        target = getattr(self.raw, name)
        if not callable(target):
            return target

        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            try:
                return target(*args, **kwargs)
            except Exception as exc:
                raise LumericalSessionError(
                    f"Lumerical command '{name}' failed: {exc}"
                ) from exc

        return _wrapped


@contextmanager
def open_lumerical_session(
    solver: SolverType | str = SolverType.FDTD,
    *,
    hide: bool | None = None,
    project: Path | str | None = None,
    server_args: dict[str, Any] | None = None,
    backend: LumericalBackend | str | None = None,
    settings: Settings | None = None,
) -> Iterator[LumericalSession]:
    """Context manager that opens and automatically closes a Lumerical solver session."""
    session = LumericalSession(
        solver=solver,
        hide=hide,
        project=project,
        server_args=server_args,
        backend=backend,
        settings=settings,
    )
    with session as active_session:
        yield active_session


@contextmanager
def fdtd_session(
    *,
    hide: bool | None = None,
    project: Path | str | None = None,
    server_args: dict[str, Any] | None = None,
    backend: LumericalBackend | str | None = None,
    settings: Settings | None = None,
) -> Iterator[LumericalSession]:
    """Context manager for an Ansys Lumerical FDTD session."""
    with open_lumerical_session(
        SolverType.FDTD,
        hide=hide,
        project=project,
        server_args=server_args,
        backend=backend,
        settings=settings,
    ) as session:
        yield session


@contextmanager
def mode_session(
    *,
    hide: bool | None = None,
    project: Path | str | None = None,
    server_args: dict[str, Any] | None = None,
    backend: LumericalBackend | str | None = None,
    settings: Settings | None = None,
) -> Iterator[LumericalSession]:
    """Context manager for an Ansys Lumerical MODE session."""
    with open_lumerical_session(
        SolverType.MODE,
        hide=hide,
        project=project,
        server_args=server_args,
        backend=backend,
        settings=settings,
    ) as session:
        yield session
