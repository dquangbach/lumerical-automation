"""Pydantic-validated open-source MIT Meep + MPB photonic simulation workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from eda_automation.core.config import Settings
from eda_automation.solvers.meep.runtime import run_meep_engine


def _validate_png_name(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or Path(cleaned).name != cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError("plot_filename must be a simple filename without path separators.")
    if not cleaned.lower().endswith(".png"):
        raise ValueError("plot_filename must end with '.png'.")
    return cleaned


class MeepModeWaveguideParams(BaseModel):
    """Parameters for 2D dielectric waveguide eigenmode analysis using MIT MPB."""

    width_nm: float = Field(
        default=500.0,
        gt=50.0,
        le=50000.0,
        description="Waveguide core width along Y in nanometers (nm).",
    )
    height_nm: float = Field(
        default=220.0,
        gt=20.0,
        le=50000.0,
        description="Waveguide core height along Z in nanometers (nm).",
    )
    wavelength_um: float = Field(
        default=1.55,
        gt=0.2,
        le=20.0,
        description="Free-space optical wavelength in micrometers (um).",
    )
    core_index: float = Field(
        default=3.476,
        gt=1.0,
        le=10.0,
        description="Core refractive index (e.g., 3.476 for Si, 1.996 for Si3N4 at 1.55 um).",
    )
    substrate_index: float = Field(
        default=1.444,
        ge=1.0,
        le=5.0,
        description="Lower substrate refractive index (e.g., 1.444 for SiO2).",
    )
    cladding_index: float = Field(
        default=1.0,
        ge=1.0,
        le=5.0,
        description="Upper cladding refractive index (1.0 for air, 1.444 for SiO2).",
    )
    cell_y_um: float = Field(
        default=3.0,
        gt=0.5,
        le=30.0,
        description="Cross-section simulation window width along Y in micrometers.",
    )
    cell_z_um: float = Field(
        default=2.0,
        gt=0.5,
        le=30.0,
        description="Cross-section simulation window height along Z in micrometers.",
    )
    resolution: int = Field(
        default=32,
        ge=12,
        le=128,
        description="Spatial grid resolution in pixels per micrometer.",
    )
    num_modes: int = Field(
        default=4,
        ge=1,
        le=12,
        description="Number of guided eigenmodes to solve.",
    )
    save_plot: bool = Field(
        default=True,
        description="Save mode intensity profile figure (.png) in the job artifact directory.",
    )
    plot_filename: str = Field(
        default="mode_profile.png",
        description="Output PNG filename for eigenmode profiles.",
    )

    @field_validator("plot_filename")
    @classmethod
    def _check_plot_name(cls, value: str) -> str:
        return _validate_png_name(value)

    @model_validator(mode="after")
    def _check_index_contrast(self) -> MeepModeWaveguideParams:
        if self.core_index <= max(self.substrate_index, self.cladding_index):
            raise ValueError(
                "core_index must be strictly greater than substrate_index and cladding_index for waveguiding."
            )
        return self


class MeepFDTDWaveguideParams(BaseModel):
    """Parameters for 2D FDTD broadband transmission & field propagation in a waveguide."""

    length_um: float = Field(
        default=12.0,
        ge=4.0,
        le=200.0,
        description="Waveguide propagation length along X in micrometers (um).",
    )
    width_nm: float = Field(
        default=500.0,
        gt=50.0,
        le=20000.0,
        description="Waveguide width along Y in nanometers (nm).",
    )
    wavelength_min_um: float = Field(
        default=1.50,
        gt=0.2,
        le=20.0,
        description="Shortest wavelength of broadband source sweep in micrometers (um).",
    )
    wavelength_max_um: float = Field(
        default=1.60,
        gt=0.2,
        le=20.0,
        description="Longest wavelength of broadband source sweep in micrometers (um).",
    )
    num_wavelengths: int = Field(
        default=21,
        ge=3,
        le=201,
        description="Number of frequency/wavelength monitor points.",
    )
    core_index: float = Field(
        default=2.85,
        gt=1.0,
        le=10.0,
        description="Effective 2D core refractive index (e.g., 2.85 for 220 nm SOI slab EIM, 3.476 bulk Si).",
    )
    cladding_index: float = Field(
        default=1.444,
        ge=1.0,
        le=5.0,
        description="Surrounding cladding refractive index.",
    )
    resolution: int = Field(
        default=20,
        ge=10,
        le=60,
        description="FDTD spatial resolution in pixels per micrometer.",
    )
    pml_um: float = Field(
        default=1.0,
        ge=0.5,
        le=4.0,
        description="PML absorbing boundary thickness in micrometers.",
    )
    save_plot: bool = Field(
        default=True,
        description="Save |Ez| field map and transmission spectrum plot (.png).",
    )
    plot_filename: str = Field(
        default="fdtd_waveguide.png",
        description="Output PNG filename.",
    )

    @field_validator("plot_filename")
    @classmethod
    def _check_plot_name(cls, value: str) -> str:
        return _validate_png_name(value)

    @model_validator(mode="after")
    def _check_wavelength_range(self) -> MeepFDTDWaveguideParams:
        if self.wavelength_max_um <= self.wavelength_min_um:
            raise ValueError("wavelength_max_um must be greater than wavelength_min_um.")
        if self.core_index <= self.cladding_index:
            raise ValueError("core_index must be greater than cladding_index.")
        return self


class MeepMMICouplerParams(BaseModel):
    """Parameters for 2D FDTD simulation of a 1x2 Multimode Interference (MMI) splitter."""

    mmi_length_um: float = Field(
        default=14.5,
        ge=2.0,
        le=300.0,
        description="Multimode interference region length along X in micrometers (um).",
    )
    mmi_width_um: float = Field(
        default=3.0,
        ge=1.0,
        le=40.0,
        description="Multimode interference region width along Y in micrometers (um).",
    )
    wg_width_nm: float = Field(
        default=500.0,
        gt=100.0,
        le=5000.0,
        description="Input and output access waveguide width in nanometers (nm).",
    )
    output_offset_um: float = Field(
        default=0.75,
        gt=0.1,
        le=15.0,
        description="Center Y-offset of upper/lower output ports from axis (typically W_mmi / 4).",
    )
    port_length_um: float = Field(
        default=3.5,
        ge=1.5,
        le=20.0,
        description="Length of input and output access waveguides in micrometers.",
    )
    wavelength_min_um: float = Field(
        default=1.50,
        gt=0.2,
        le=20.0,
        description="Shortest wavelength in micrometers (um).",
    )
    wavelength_max_um: float = Field(
        default=1.60,
        gt=0.2,
        le=20.0,
        description="Longest wavelength in micrometers (um).",
    )
    num_wavelengths: int = Field(
        default=15,
        ge=3,
        le=101,
        description="Number of wavelength sample points.",
    )
    core_index: float = Field(
        default=2.85,
        gt=1.0,
        le=10.0,
        description="Effective 2D slab index for core (e.g., 2.85 for 220 nm SOI, ~1.80 for SiN).",
    )
    cladding_index: float = Field(
        default=1.444,
        ge=1.0,
        le=5.0,
        description="Cladding refractive index (1.444 for SiO2).",
    )
    resolution: int = Field(
        default=20,
        ge=10,
        le=50,
        description="FDTD spatial resolution in pixels per micrometer.",
    )
    pml_um: float = Field(
        default=1.0,
        ge=0.5,
        le=4.0,
        description="PML thickness in micrometers.",
    )
    save_plot: bool = Field(
        default=True,
        description="Save MMI |Ez| self-imaging field map and port spectra (.png).",
    )
    plot_filename: str = Field(
        default="mmi_results.png",
        description="Output PNG filename.",
    )

    @field_validator("plot_filename")
    @classmethod
    def _check_plot_name(cls, value: str) -> str:
        return _validate_png_name(value)

    @model_validator(mode="after")
    def _check_mmi_geometry(self) -> MeepMMICouplerParams:
        if self.wavelength_max_um <= self.wavelength_min_um:
            raise ValueError("wavelength_max_um must be greater than wavelength_min_um.")
        if self.core_index <= self.cladding_index:
            raise ValueError("core_index must be greater than cladding_index.")
        if self.output_offset_um + (self.wg_width_nm * 1e-3) / 2.0 > self.mmi_width_um / 2.0 + 0.05:
            raise ValueError(
                "Output waveguides exceed mmi_width_um bounds; decrease output_offset_um or increase mmi_width_um."
            )
        return self


def run_meep_mode_workflow(
    params: MeepModeWaveguideParams,
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Execute the MPB 2D waveguide eigenmode workflow."""
    _ = hide_gui
    return run_meep_engine(
        "meep_mode_waveguide",
        params.model_dump(),
        job_dir=job_dir,
        settings=settings,
    )


def run_meep_fdtd_workflow(
    params: MeepFDTDWaveguideParams,
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Execute the Meep 2D FDTD waveguide transmission workflow."""
    _ = hide_gui
    return run_meep_engine(
        "meep_fdtd_waveguide",
        params.model_dump(),
        job_dir=job_dir,
        settings=settings,
    )


def run_meep_mmi_workflow(
    params: MeepMMICouplerParams,
    *,
    job_dir: Path,
    settings: Settings,
    hide_gui: bool = True,
) -> dict[str, Any]:
    """Execute the Meep 2D FDTD 1x2 MMI coupler workflow."""
    _ = hide_gui
    return run_meep_engine(
        "meep_mmi_coupler",
        params.model_dump(),
        job_dir=job_dir,
        settings=settings,
    )
