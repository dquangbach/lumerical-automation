"""FDTD workflow for generating and optionally simulating a Silicon strip waveguide."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

from eda_automation.core.config import Settings
from eda_automation.core.exceptions import WorkflowError
from eda_automation.solvers.lumerical.session import fdtd_session

logger = logging.getLogger(__name__)


def _validate_safe_filename(value: str, expected_suffix: str) -> str:
    cleaned = value.strip()
    if not cleaned or Path(cleaned).name != cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError("output_filename must be a simple filename without directory separators.")
    if not cleaned.lower().endswith(expected_suffix):
        raise ValueError(f"output_filename must end with '{expected_suffix}'.")
    return cleaned


class SiliconWaveguideParams(BaseModel):
    """Validated physical and solver parameters for a Silicon strip waveguide."""

    name: str = Field(
        default="silicon_waveguide",
        min_length=1,
        max_length=64,
        description="Name of the waveguide rectangle object in Lumerical.",
    )
    length_um: float = Field(
        default=10.0,
        gt=0.0,
        le=10000.0,
        description="Waveguide length along X in micrometers (um).",
    )
    width_nm: float = Field(
        default=500.0,
        gt=0.0,
        le=100000.0,
        description="Waveguide width along Y in nanometers (nm).",
    )
    height_nm: float = Field(
        default=220.0,
        gt=0.0,
        le=100000.0,
        description="Waveguide thickness/height along Z in nanometers (nm).",
    )
    material: str = Field(
        default="Si (Silicon) - Palik",
        min_length=1,
        description="Material name from the Lumerical material database.",
    )
    add_substrate: bool = Field(
        default=False,
        description="Whether to add a buried SiO2 substrate beneath the waveguide.",
    )
    substrate_material: str = Field(
        default="SiO2 (Glass) - Palik",
        min_length=1,
        description="Substrate material name when add_substrate=True.",
    )
    substrate_thickness_um: float = Field(
        default=2.0,
        gt=0.0,
        le=500.0,
        description="Substrate thickness in micrometers when add_substrate=True.",
    )
    add_fdtd_region: bool = Field(
        default=False,
        description="Whether to add a 3D FDTD simulation region around the waveguide.",
    )
    mesh_accuracy: int = Field(
        default=2,
        ge=1,
        le=8,
        description="FDTD mesh accuracy (1-8) when add_fdtd_region=True.",
    )
    simulation_time_fs: float = Field(
        default=1000.0,
        gt=0.0,
        le=1e7,
        description="FDTD simulation time in femtoseconds when add_fdtd_region=True.",
    )
    run_simulation: bool = Field(
        default=False,
        description="Run the FDTD solver after geometry generation (requires add_fdtd_region=True).",
    )
    output_filename: str = Field(
        default="waveguide.fsp",
        description="Output Lumerical FDTD project filename saved in the job artifact directory.",
    )

    @field_validator("output_filename")
    @classmethod
    def _check_filename(cls, value: str) -> str:
        return _validate_safe_filename(value, ".fsp")


def run_silicon_waveguide(
    params: SiliconWaveguideParams,
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Build a Silicon strip waveguide in FDTD, save ``.fsp``, and return structured metrics."""
    if params.run_simulation and not params.add_fdtd_region:
        raise WorkflowError("run_simulation=True requires add_fdtd_region=True.")

    output_path = (job_dir / params.output_filename).resolve()
    length_m = params.length_um * 1e-6
    width_m = params.width_nm * 1e-9
    height_m = params.height_nm * 1e-9

    logger.info(
        "Running silicon_waveguide workflow: L=%.3f um, W=%.1f nm, H=%.1f nm, material='%s'",
        params.length_um,
        params.width_nm,
        params.height_nm,
        params.material,
    )

    with fdtd_session(hide=hide_gui, settings=settings) as fdtd:
        fdtd.newproject()
        solver_version = str(fdtd.version()).strip()

        if params.add_substrate:
            sub_thick_m = params.substrate_thickness_um * 1e-6
            fdtd.addrect(
                name="substrate",
                x=0.0,
                x_span=length_m + 2.0e-6,
                y=0.0,
                y_span=max(width_m * 6.0, 4.0e-6),
                z_max=-height_m / 2.0,
                z_min=-height_m / 2.0 - sub_thick_m,
                material=params.substrate_material,
            )

        fdtd.addrect(
            name=params.name,
            x=0.0,
            x_span=length_m,
            y=0.0,
            y_span=width_m,
            z=0.0,
            z_span=height_m,
            material=params.material,
        )

        if params.add_fdtd_region:
            fdtd.addfdtd(
                dimension="3D",
                x=0.0,
                x_span=max(length_m * 0.8, 1.0e-6),
                y=0.0,
                y_span=max(width_m * 4.0, 2.0e-6),
                z=0.0,
                z_span=max(height_m * 6.0, 1.5e-6),
                mesh_accuracy=params.mesh_accuracy,
                simulation_time=params.simulation_time_fs * 1e-15,
            )

        actual_x_span = float(fdtd.getnamed(params.name, "x span"))
        actual_y_span = float(fdtd.getnamed(params.name, "y span"))
        actual_z_span = float(fdtd.getnamed(params.name, "z span"))
        actual_material = str(fdtd.getnamed(params.name, "material"))

        saved_path = fdtd.save(output_path)

        simulation_ran = False
        if params.run_simulation:
            fdtd.run()
            simulation_ran = True
            saved_path = fdtd.save(output_path)

    if not saved_path.is_file() or saved_path.stat().st_size == 0:
        raise WorkflowError(f"Expected output file was not written: {saved_path}")

    return {
        "workflow": "silicon_waveguide",
        "solver": "fdtd",
        "solver_version": solver_version,
        "object_name": params.name,
        "geometry": {
            "length_um": round(actual_x_span * 1e6, 6),
            "width_nm": round(actual_y_span * 1e9, 4),
            "height_nm": round(actual_z_span * 1e9, 4),
            "material": actual_material,
            "has_substrate": params.add_substrate,
            "has_fdtd_region": params.add_fdtd_region,
        },
        "simulation_ran": simulation_ran,
        "primary_artifact": saved_path.name,
        "artifact_size_bytes": saved_path.stat().st_size,
    }
