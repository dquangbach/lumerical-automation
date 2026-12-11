"""Smoke test verifying MIT Meep + MPB execution (MPB mode, 1x2 MMI, and 2x2 MMI FDTD)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sys

_REPO_SRC = Path(__file__).resolve().parents[1] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from eda_automation.core.config import get_settings
from eda_automation.solvers.meep.runtime import detect_meep_runtime
from eda_automation.workflows.registry import execute_workflow


def main() -> int:
    settings = get_settings(reload=True)
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )

    print("=" * 72)
    print("EDA Automation - MIT Meep + MPB Open-Source Solver Smoke Test")
    print("=" * 72)

    runtime = detect_meep_runtime(settings)
    print(
        f"Detected Meep runtime : available={runtime.available}, mode={runtime.mode}, "
        f"version={runtime.version}, mpb={runtime.mpb_available}"
    )
    print(f"Runtime detail        : {runtime.detail}")
    if not runtime.available:
        print("[FAIL] No usable Meep runtime found.")
        return 1

    out_dir = (settings.ensure_artifacts_dir() / "meep_smoke_test").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n[1/3] Running meep_mode_waveguide (500x220 nm Si SOI @ 1.55 um)...")
    mode_res = execute_workflow(
        "meep_mode_waveguide",
        {
            "width_nm": 500.0,
            "height_nm": 220.0,
            "wavelength_um": 1.55,
            "resolution": 24,
            "num_modes": 2,
            "save_plot": True,
        },
        job_dir=out_dir,
        settings=settings,
    )
    print(json.dumps(mode_res, indent=2))
    assert (out_dir / "mode_profile.png").is_file()

    print("\n[2/3] Running meep_mmi_coupler (1x2 MMI 14.5x3.0 um @ 1.50-1.60 um)...")
    mmi_res = execute_workflow(
        "meep_mmi_coupler",
        {
            "mmi_length_um": 14.5,
            "mmi_width_um": 3.0,
            "wg_width_nm": 500.0,
            "output_offset_um": 0.75,
            "resolution": 16,
            "num_wavelengths": 7,
            "save_plot": True,
        },
        job_dir=out_dir,
        settings=settings,
    )
    print(json.dumps(mmi_res["metrics"], indent=2))
    assert (out_dir / "mmi_results.png").is_file()

    print("\n[3/3] Running meep_mmi_2x2 (2x2 MMI 22.0x4.0 um @ 1.50-1.60 um, 2 independent runs)...")
    mmi_2x2_res = execute_workflow(
        "meep_mmi_2x2",
        {
            "mmi_length_um": 22.0,
            "mmi_width_um": 4.0,
            "wg_width_nm": 500.0,
            "input_offset_um": 0.7,
            "output_offset_um": 0.7,
            "port_length_um": 3.0,
            "resolution": 14,
            "num_wavelengths": 7,
            "pml_um": 1.0,
            "compute_transmission_matrix": True,
            "save_plot": True,
        },
        job_dir=out_dir,
        settings=settings,
    )
    print(json.dumps(mmi_2x2_res["metrics_center"], indent=2))
    assert (out_dir / "mmi_2x2_results.png").is_file()
    assert (out_dir / "mmi_2x2_results.json").is_file()

    print("\n[PASS] MIT Meep + MPB smoke tests succeeded (2D effective-index model; verify convergence before design sign-off):")
    print(f"  - {out_dir / 'mode_profile.png'}")
    print(f"  - {out_dir / 'mmi_results.png'}")
    print(f"  - {out_dir / 'mmi_2x2_results.png'}")
    print(f"  - {out_dir / 'mmi_2x2_results.json'}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
