"""MODE Solutions (FDE) workflow for waveguide eigenmode analysis."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

from eda_automation.core.config import Settings
from eda_automation.core.exceptions import WorkflowError
from eda_automation.solvers.lumerical.session import mode_session

logger = logging.getLogger(__name__)


class ModeWaveguideParams(BaseModel):
    """Validated parameters for 2D FDE waveguide cross-section eigenmode analysis."""

    name: str = Field(
        default="silicon_waveguide",
        min_length=1,
        max_length=64,
        description="Name of the waveguide core object.",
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
        description="Waveguide height along Z in nanometers (nm).",
    )
    wavelength_um: float = Field(
        default=1.55,
        gt=0.1,
        le=100.0,
        description="Operating optical wavelength in micrometers (um).",
    )
    material: str = Field(
        default="Si (Silicon) - Palik",
        min_length=1,
        description="Waveguide core material from Lumerical material database.",
    )
    substrate_material: str = Field(
        default="SiO2 (Glass) - Palik",
        min_length=1,
        description="Lower cladding / substrate material.",
    )
    fde_y_span_um: float = Field(
        default=3.0,
        gt=0.2,
        le=200.0,
        description="FDE simulation window span along Y in micrometers.",
    )
    fde_z_span_um: float = Field(
        default=2.0,
        gt=0.2,
        le=200.0,
        description="FDE simulation window span along Z in micrometers.",
    )
    mesh_cells_y: int = Field(
        default=100,
        ge=20,
        le=1000,
        description="Number of FDE mesh cells along Y.",
    )
    mesh_cells_z: int = Field(
        default=100,
        ge=20,
        le=1000,
        description="Number of FDE mesh cells along Z.",
    )
    num_trial_modes: int = Field(
        default=4,
        ge=1,
        le=20,
        description="Number of trial eigenmodes to solve.",
    )
    run_findmodes: bool = Field(
        default=True,
        description="Execute findmodes() and extract effective indices (n_eff) and TE fractions.",
    )
    output_filename: str = Field(
        default="waveguide_mode.lms",
        description="Output Lumerical MODE project filename saved in the job artifact directory.",
    )

    @field_validator("output_filename")
    @classmethod
    def _check_filename(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or Path(cleaned).name != cleaned or "/" in cleaned or "\\" in cleaned:
            raise ValueError("output_filename must be a simple filename without path separators.")
        if not cleaned.lower().endswith(".lms"):
            raise ValueError("output_filename must end with '.lms'.")
        return cleaned


def _extract_scalar_complex(value: Any) -> complex:
    """Convert a Lumerical scalar or 1-element NumPy array to a Python complex number."""
    if hasattr(value, "item") and getattr(value, "size", 0) == 1:
        value = value.item()
    elif hasattr(value, "flat"):
        value = next(iter(value.flat))
    return complex(value)


def run_mode_waveguide(
    params: ModeWaveguideParams,
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Set up a waveguide cross-section in MODE FDE and optionally extract eigenmodes."""
    output_path = (job_dir / params.output_filename).resolve()
    width_m = params.width_nm * 1e-9
    height_m = params.height_nm * 1e-9
    wavelength_m = params.wavelength_um * 1e-6

    logger.info(
        "Running mode_waveguide workflow: W=%.1f nm, H=%.1f nm, lambda=%.3f um",
        params.width_nm,
        params.height_nm,
        params.wavelength_um,
    )

    modes_summary: list[dict[str, float | int]] = []
    with mode_session(hide=hide_gui, settings=settings) as mode:
        mode.newproject()
        solver_version = str(mode.version()).strip()

        mode.addrect(
            name="substrate",
            x=0.0,
            x_span=4.0e-6,
            y=0.0,
            y_span=(params.fde_y_span_um + 2.0) * 1e-6,
            z_max=-height_m / 2.0,
            z_min=-height_m / 2.0 - 2.0e-6,
            material=params.substrate_material,
        )

        mode.addrect(
            name=params.name,
            x=0.0,
            x_span=4.0e-6,
            y=0.0,
            y_span=width_m,
            z=0.0,
            z_span=height_m,
            material=params.material,
        )

        mode.addfde(
            solver_type="2D X normal",
            x=0.0,
            y=0.0,
            y_span=params.fde_y_span_um * 1e-6,
            z=0.0,
            z_span=params.fde_z_span_um * 1e-6,
            wavelength=wavelength_m,
            define_y_mesh_by="number of mesh cells",
            mesh_cells_y=params.mesh_cells_y,
            define_z_mesh_by="number of mesh cells",
            mesh_cells_z=params.mesh_cells_z,
        )
        mode.setanalysis("number of trial modes", params.num_trial_modes)

        saved_path = mode.save(output_path)

        if params.run_findmodes:
            num_found = int(mode.findmodes())
            for mode_idx in range(1, min(num_found, params.num_trial_modes) + 1):
                data_name = f"FDE::data::mode{mode_idx}"
                neff_val = _extract_scalar_complex(mode.getdata(data_name, "neff"))
                te_fraction = float(
                    _extract_scalar_complex(
                        mode.getdata(data_name, "TE polarization fraction")
                    ).real
                )
                modes_summary.append(
                    {
                        "mode_index": mode_idx,
                        "neff_real": round(neff_val.real, 6),
                        "neff_imag": round(neff_val.imag, 8),
                        "te_polarization_fraction": round(te_fraction, 4),
                    }
                )
            saved_path = mode.save(output_path)

    if not saved_path.is_file() or saved_path.stat().st_size == 0:
        raise WorkflowError(f"Expected output file was not written: {saved_path}")

    return {
        "workflow": "mode_waveguide",
        "solver": "mode",
        "solver_version": solver_version,
        "geometry": {
            "width_nm": params.width_nm,
            "height_nm": params.height_nm,
            "wavelength_um": params.wavelength_um,
            "material": params.material,
            "substrate_material": params.substrate_material,
        },
        "findmodes_ran": params.run_findmodes,
        "modes": modes_summary,
        "primary_artifact": saved_path.name,
        "artifact_size_bytes": saved_path.stat().st_size,
    }
