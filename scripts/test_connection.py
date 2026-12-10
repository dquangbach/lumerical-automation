"""Verify Python-to-Lumerical FDTD session initialization and IPC communication."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys
import time

_REPO_SRC = Path(__file__).resolve().parents[1] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from eda_automation.core.config import get_settings
from eda_automation.core.exceptions import (
    ConfigurationError,
    LumericalAPIImportError,
    LumericalInstallationNotFoundError,
    LumericalSessionError,
)
from eda_automation.solvers.lumerical.loader import load_lumerical_api
from eda_automation.solvers.lumerical.session import fdtd_session


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Test Ansys Lumerical FDTD session initialization and API communication."
    )
    parser.add_argument(
        "--mode",
        choices=("both", "visible", "hidden"),
        default="both",
        help="GUI mode(s) to test. 'both' tests GUI-visible mode first, then hidden mode.",
    )
    parser.add_argument(
        "--backend",
        choices=("pylumerical", "native", "auto"),
        default=None,
        help="Optional override for Lumerical Python API backend.",
    )
    return parser.parse_args()


def _run_single_connection_test(*, hide: bool, backend_override: str | None) -> bool:
    """Open FDTD, execute workspace IPC commands, and close cleanly."""
    mode_label = "Hidden GUI (hide=True)" if hide else "GUI-Visible (hide=False)"
    print(f"\n[Step 2] Testing FDTD session in {mode_label} mode...")
    start_time = time.perf_counter()

    session_ref = None
    try:
        with fdtd_session(hide=hide, backend=backend_override) as fdtd:
            session_ref = fdtd
            fdtd.newproject()
            solver_version = str(fdtd.version()).strip()
            fdtd.putv("eda_ping", 24.1)
            fdtd.eval("eda_pong = eda_ping * 2;")
            pong_value = float(fdtd.getv("eda_pong"))

            if abs(pong_value - 48.2) > 1e-9:
                print(
                    f"  [FAIL] Unexpected workspace round-trip value: expected 48.2, got {pong_value}"
                )
                return False

            elapsed = time.perf_counter() - start_time
            print(f"  [PASS] Session initialized in {elapsed:.2f}s")
            print(f"         Lumerical solver version : {solver_version}")
            print(f"         IPC workspace round-trip : eda_ping=24.1 -> eda_pong={pong_value}")
    except LumericalSessionError as exc:
        print(f"  [FAIL] Session initialization or runtime error ({mode_label}):")
        print(f"         {exc}")
        return False

    if session_ref is not None and session_ref.is_open:
        print("  [FAIL] Session reported open after context manager exit.")
        return False

    print("  [PASS] Session closed cleanly.")
    return True


def main() -> int:
    args = _parse_args()
    settings = get_settings(reload=True)
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )

    print("=" * 72)
    print("EDA Automation - Lumerical FDTD Connection Test")
    print("=" * 72)

    # Step 1: Explicitly verify Python API import independently of solver startup.
    print("[Step 1] Verifying Python API import and interop library...")
    try:
        loaded = load_lumerical_api(settings=settings, backend=args.backend)
    except (
        ConfigurationError,
        LumericalInstallationNotFoundError,
        LumericalAPIImportError,
    ) as exc:
        print(f"  [FAIL] Python API import failed (solver session was NOT attempted):")
        print(f"         {exc}")
        return 1

    print(
        f"  [PASS] Python API imported: backend={loaded.backend.value} "
        f"({loaded.backend_version}), root={loaded.installation.root_dir}"
    )

    # Step 2: Test solver session initialization (GUI-visible first, then hidden).
    if args.mode == "visible":
        modes_to_run = [False]
    elif args.mode == "hidden":
        modes_to_run = [True]
    else:
        modes_to_run = [False, True]

    results: dict[str, bool] = {}
    for hide_flag in modes_to_run:
        label = "hidden" if hide_flag else "visible"
        ok = _run_single_connection_test(
            hide=hide_flag,
            backend_override=args.backend,
        )
        results[label] = ok
        if not ok and not hide_flag and args.mode == "both":
            print(
                "\n  [INFO] GUI-visible session failed; proceeding to test hidden mode "
                "to determine whether the issue is GUI-display specific or license/IPC wide."
            )

    print("\n" + "-" * 72)
    print("Connection Test Summary:")
    print(f"  Python API Import   : PASS ({loaded.backend.value} {loaded.backend_version})")
    for mode_name, passed in results.items():
        print(f"  FDTD ({mode_name:7s} mode) : {'PASS' if passed else 'FAIL'}")
    print("=" * 72)

    return 0 if all(results.values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())

