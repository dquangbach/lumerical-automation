"""Smoke test: generate a 10 um x 500 nm x 220 nm silicon waveguide in FDTD."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

_REPO_SRC = Path(__file__).resolve().parents[1] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from eda_automation.core.config import get_settings
from eda_automation.core.exceptions import EDAAutomationError
from eda_automation.solvers.lumerical.session import fdtd_session

WAVEGUIDE_NAME = "silicon_waveguide"
WAVEGUIDE_LENGTH_M = 10.0e-6   # 10 um
WAVEGUIDE_WIDTH_M = 500.0e-9   # 500 nm
WAVEGUIDE_HEIGHT_M = 220.0e-9  # 220 nm
WAVEGUIDE_MATERIAL = "Si (Silicon) - Palik"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a silicon strip waveguide geometry and save artifacts/waveguide.fsp."
    )
    gui_group = parser.add_mutually_exclusive_group()
    gui_group.add_argument(
        "--hide",
        action="store_true",
        help="Force hidden GUI mode.",
    )
    gui_group.add_argument(
        "--show-gui",
        action="store_true",
        help="Force visible GUI mode.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output path (defaults to <EDA_ARTIFACTS_DIR>/waveguide.fsp).",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    settings = get_settings(reload=True)
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )

    if args.hide:
        hide_gui = True
    elif args.show_gui:
        hide_gui = False
    else:
        hide_gui = settings.hide_gui

    output_path = (
        args.output.expanduser().resolve()
        if args.output is not None
        else (settings.ensure_artifacts_dir() / "waveguide.fsp")
    )

    # Remove any stale artifact from previous runs so file creation is genuinely verified.
    if output_path.exists():
        output_path.unlink()

    print("=" * 72)
    print("EDA Automation - Silicon Waveguide Geometry Smoke Test")
    print("=" * 72)
    print(f"Target artifact : {output_path}")
    print(f"GUI mode        : {'hidden' if hide_gui else 'visible'}")

    try:
        with fdtd_session(hide=hide_gui, settings=settings) as fdtd:
            fdtd.newproject()
            fdtd.addrect(
                name=WAVEGUIDE_NAME,
                x=0.0,
                x_span=WAVEGUIDE_LENGTH_M,
                y=0.0,
                y_span=WAVEGUIDE_WIDTH_M,
                z=0.0,
                z_span=WAVEGUIDE_HEIGHT_M,
                material=WAVEGUIDE_MATERIAL,
            )

            actual_x_span = float(fdtd.getnamed(WAVEGUIDE_NAME, "x span"))
            actual_y_span = float(fdtd.getnamed(WAVEGUIDE_NAME, "y span"))
            actual_z_span = float(fdtd.getnamed(WAVEGUIDE_NAME, "z span"))
            actual_material = str(fdtd.getnamed(WAVEGUIDE_NAME, "material"))

            saved_path = fdtd.save(output_path)
    except EDAAutomationError as exc:
        print(f"\n[FAIL] Waveguide generation failed: {exc}")
        return 1

    if not saved_path.is_file():
        print(f"\n[FAIL] Expected project file was not created at: {saved_path}")
        return 1

    file_size = saved_path.stat().st_size
    if file_size == 0:
        print(f"\n[FAIL] Project file at '{saved_path}' is empty (0 bytes).")
        return 1

    print("-" * 72)
    print(f"Object name     : {WAVEGUIDE_NAME}")
    print(f"Length (x span) : {actual_x_span * 1e6:.3f} um")
    print(f"Width  (y span) : {actual_y_span * 1e9:.1f} nm")
    print(f"Height (z span) : {actual_z_span * 1e9:.1f} nm")
    print(f"Material        : {actual_material}")
    print(f"Saved file      : {saved_path} ({file_size:,} bytes)")
    print("[PASS] Silicon waveguide project generated and verified on disk.")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

