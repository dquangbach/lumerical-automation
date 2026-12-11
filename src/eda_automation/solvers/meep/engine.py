"""Self-contained MIT Meep + MPB simulation engine executed natively or inside WSL2/Docker.

This module only depends on standard library + ``meep`` + ``numpy`` + ``matplotlib`` so it
can run inside an isolated Linux WSL2 conda environment (``/opt/meep-env/bin/python``),
a Docker container, or natively on macOS/Linux without importing Windows-only packages.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

try:
    import meep as mp
    from meep import mpb
except ImportError:  # Allows importing pure-Python helpers and mock tests on Windows native Python.
    mp = None  # type: ignore[assignment]
    mpb = None  # type: ignore[assignment]


def _safe_db(value: float) -> float:
    return round(float(10.0 * math.log10(max(value, 1e-12))), 4)


def _wrap_phase_rad(angle_rad: float) -> float:
    """Wrap phase angle into (-pi, pi]."""
    wrapped = (angle_rad + math.pi) % (2.0 * math.pi) - math.pi
    if wrapped <= -math.pi:
        wrapped += 2.0 * math.pi
    return wrapped


def compute_mmi_2x2_port_metrics(
    bar_t: float,
    cross_t: float,
    *,
    bar_port: str,
    cross_port: str,
    s_bar: complex | None = None,
    s_cross: complex | None = None,
) -> dict[str, Any]:
    """Compute per-input 2x2 MMI metrics from normalized bar and cross power transmissions."""
    bar_val = max(float(bar_t), 0.0)
    cross_val = max(float(cross_t), 0.0)
    total_val = bar_val + cross_val
    excess_loss_db = round(-_safe_db(total_val), 4)
    bar_to_cross_db = round(
        float(10.0 * math.log10(max(bar_val, 1e-12) / max(cross_val, 1e-12))), 4
    )
    imbalance_db = round(abs(bar_to_cross_db), 4)

    metrics: dict[str, Any] = {
        "bar_port": bar_port,
        "cross_port": cross_port,
        "bar_transmission": round(bar_val, 5),
        "cross_transmission": round(cross_val, 5),
        "total_transmission": round(total_val, 5),
        "excess_loss_db": excess_loss_db,
        "splitting_imbalance_db": imbalance_db,
        "bar_to_cross_ratio_db": bar_to_cross_db,
    }
    if s_bar is not None and s_cross is not None and abs(s_bar) > 1e-12 and abs(s_cross) > 1e-12:
        phase_diff_rad = _wrap_phase_rad(float(np.angle(s_cross / s_bar)))
        metrics["phase_diff_cross_minus_bar_rad"] = round(phase_diff_rad, 6)
        metrics["phase_diff_cross_minus_bar_deg"] = round(math.degrees(phase_diff_rad), 3)
    return metrics


def _serialize_complex_entry(val: complex) -> dict[str, float]:
    phase_rad = _wrap_phase_rad(float(np.angle(val)))
    mag = float(abs(val))
    return {
        "real": round(float(val.real), 6),
        "imag": round(float(val.imag), 6),
        "magnitude": round(mag, 6),
        "power": round(mag * mag, 6),
        "phase_rad": round(phase_rad, 6),
        "phase_deg": round(math.degrees(phase_rad), 3),
    }


def _build_mmi_2x2_geometry(
    *,
    mmi_length_um: float,
    mmi_width_um: float,
    wg_width_um: float,
    input_offset_um: float,
    output_offset_um: float,
    port_length_um: float,
    pml_um: float,
    core_mat: Any,
) -> list[Any]:
    """Build 4-port 2x2 MMI dielectric geometry (In1/In2 left, Out3/Out4 right)."""
    wg_len = port_length_um + pml_um + 0.5
    x_in = -mmi_length_um / 2.0 - wg_len / 2.0 + 0.25
    x_out = mmi_length_um / 2.0 + wg_len / 2.0 - 0.25
    return [
        # Input 1 (upper-left)
        mp.Block(
            size=mp.Vector3(wg_len, wg_width_um, mp.inf),
            center=mp.Vector3(x_in, input_offset_um, 0.0),
            material=core_mat,
        ),
        # Input 2 (lower-left)
        mp.Block(
            size=mp.Vector3(wg_len, wg_width_um, mp.inf),
            center=mp.Vector3(x_in, -input_offset_um, 0.0),
            material=core_mat,
        ),
        # Multimode interference region
        mp.Block(
            size=mp.Vector3(mmi_length_um, mmi_width_um, mp.inf),
            center=mp.Vector3(0.0, 0.0, 0.0),
            material=core_mat,
        ),
        # Output 3 (upper-right)
        mp.Block(
            size=mp.Vector3(wg_len, wg_width_um, mp.inf),
            center=mp.Vector3(x_out, output_offset_um, 0.0),
            material=core_mat,
        ),
        # Output 4 (lower-right)
        mp.Block(
            size=mp.Vector3(wg_len, wg_width_um, mp.inf),
            center=mp.Vector3(x_out, -output_offset_um, 0.0),
            material=core_mat,
        ),
    ]


def _run_single_mmi_2x2_excitation(
    *,
    input_y_um: float,
    cell: Any,
    pml_layers: list[Any],
    mmi_geometry: list[Any],
    core_mat: Any,
    clad_mat: Any,
    wg_width_um: float,
    output_offset_um: float,
    src_x: float,
    mon_out_x: float,
    in_mon_sy: float,
    out_mon_sy: float,
    active_x: float,
    active_y: float,
    fcen: float,
    df: float,
    n_freq: int,
    resolution: int,
    compute_transmission_matrix: bool,
) -> dict[str, Any]:
    """Run separate straight-waveguide reference + 2x2 MMI excitation for a single input port.

    Deliberately uses NO Y-mirror symmetry because exciting a single off-axis input port
    breaks Y-reflection symmetry.
    """
    sources = [
        mp.EigenModeSource(
            src=mp.GaussianSource(frequency=fcen, fwidth=df),
            center=mp.Vector3(src_x, input_y_um, 0.0),
            size=mp.Vector3(0.0, in_mon_sy, 0.0),
            eig_band=1,
            eig_parity=mp.ODD_Z,
            eig_match_freq=True,
        )
    ]

    # 1. Dedicated straight-waveguide reference run centered on this input port's y-axis.
    #    Reference monitor sits on the exact same x = mon_out_x reference plane as outputs 3 & 4.
    ref_sim = mp.Simulation(
        cell_size=cell,
        boundary_layers=pml_layers,
        geometry=[
            mp.Block(
                size=mp.Vector3(mp.inf, wg_width_um, mp.inf),
                center=mp.Vector3(0.0, input_y_um, 0.0),
                material=core_mat,
            )
        ],
        default_material=clad_mat,
        sources=sources,
        resolution=resolution,
        symmetries=[],
    )
    ref_flux = ref_sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(
            center=mp.Vector3(mon_out_x, input_y_um, 0.0),
            size=mp.Vector3(0.0, in_mon_sy, 0.0),
        ),
    )
    ref_sim.run(
        until_after_sources=mp.stop_when_fields_decayed(
            20, mp.Ez, mp.Vector3(mon_out_x, input_y_um, 0.0), 1e-3
        )
    )
    p_ref = np.asarray(mp.get_fluxes(ref_flux), dtype=float)
    freqs = np.asarray(mp.get_flux_freqs(ref_flux), dtype=float)

    a_ref: np.ndarray | None = None
    if compute_transmission_matrix:
        ref_res = ref_sim.get_eigenmode_coefficients(
            ref_flux, [1], eig_parity=mp.ODD_Z
        )
        # alpha[band_idx=0, freq_idx, direction=0 (+x forward)]
        a_ref = np.asarray(ref_res.alpha[0, :, 0], dtype=complex)
    ref_sim.reset_meep()

    # 2. Full 2x2 MMI simulation exciting ONLY this input port (no Y-symmetry).
    sim = mp.Simulation(
        cell_size=cell,
        boundary_layers=pml_layers,
        geometry=mmi_geometry,
        default_material=clad_mat,
        sources=sources,
        resolution=resolution,
        symmetries=[],
    )
    out3_flux = sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(
            center=mp.Vector3(mon_out_x, output_offset_um, 0.0),
            size=mp.Vector3(0.0, out_mon_sy, 0.0),
        ),
    )
    out4_flux = sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(
            center=mp.Vector3(mon_out_x, -output_offset_um, 0.0),
            size=mp.Vector3(0.0, out_mon_sy, 0.0),
        ),
    )
    dft_fields = sim.add_dft_fields(
        [mp.Ez],
        fcen,
        0.0,
        1,
        center=mp.Vector3(),
        size=mp.Vector3(active_x, active_y, 0.0),
    )

    bar_probe_y = output_offset_um if input_y_um >= 0 else -output_offset_um
    sim.run(
        until_after_sources=mp.stop_when_fields_decayed(
            30, mp.Ez, mp.Vector3(mon_out_x, bar_probe_y, 0.0), 1e-4
        )
    )

    p3 = np.asarray(mp.get_fluxes(out3_flux), dtype=float)
    p4 = np.asarray(mp.get_fluxes(out4_flux), dtype=float)
    t3 = np.clip(p3 / np.maximum(p_ref, 1e-12), 0.0, 1.05)
    t4 = np.clip(p4 / np.maximum(p_ref, 1e-12), 0.0, 1.05)

    s3: np.ndarray | None = None
    s4: np.ndarray | None = None
    if compute_transmission_matrix and a_ref is not None:
        out3_res = sim.get_eigenmode_coefficients(out3_flux, [1], eig_parity=mp.ODD_Z)
        out4_res = sim.get_eigenmode_coefficients(out4_flux, [1], eig_parity=mp.ODD_Z)
        a3 = np.asarray(out3_res.alpha[0, :, 0], dtype=complex)
        a4 = np.asarray(out4_res.alpha[0, :, 0], dtype=complex)
        safe_ref = np.where(np.abs(a_ref) > 1e-12, a_ref, 1e-12 + 0j)
        s3 = a3 / safe_ref
        s4 = a4 / safe_ref

    ez_dft = np.asarray(sim.get_dft_array(dft_fields, mp.Ez, 0))
    eps_box = np.asarray(
        sim.get_array(
            center=mp.Vector3(),
            size=mp.Vector3(active_x, active_y, 0.0),
            component=mp.Dielectric,
        )
    )
    sim.reset_meep()

    return {
        "freqs": freqs,
        "t3": t3,
        "t4": t4,
        "s3": s3,
        "s4": s4,
        "ez_dft": ez_dft,
        "eps_box": eps_box,
    }


def run_meep_mmi_2x2(params: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Simulate a 2D 2x2 MMI coupler with two independent single-port excitations (In1, In2).

    Port convention:
        - Input 1: upper-left  (y = +input_offset_um)
        - Input 2: lower-left  (y = -input_offset_um)
        - Output 3: upper-right (y = +output_offset_um)
        - Output 4: lower-right (y = -output_offset_um)
    Bar/Cross mapping:
        - Exciting Input 1: Output 3 is bar (T31), Output 4 is cross (T41).
        - Exciting Input 2: Output 4 is bar (T42), Output 3 is cross (T32).
    """
    mmi_length_um = float(params.get("mmi_length_um", 22.0))
    mmi_width_um = float(params.get("mmi_width_um", 4.0))
    wg_width_um = float(params.get("wg_width_nm", 500.0)) * 1e-3
    input_offset_um = float(params.get("input_offset_um", 0.7))
    output_offset_um = float(params.get("output_offset_um", 0.7))
    port_length_um = float(params.get("port_length_um", 3.5))
    wl_min = float(params.get("wavelength_min_um", 1.50))
    wl_max = float(params.get("wavelength_max_um", 1.60))
    n_freq = int(params.get("num_wavelengths", 15))
    core_index = float(params.get("core_index", 2.85))
    cladding_index = float(params.get("cladding_index", 1.444))
    resolution = int(params.get("resolution", 20))
    pml_um = float(params.get("pml_um", 1.0))
    compute_transmission_matrix = bool(params.get("compute_transmission_matrix", True))
    save_plot = bool(params.get("save_plot", True))
    plot_filename = str(params.get("plot_filename", "mmi_2x2_results.png"))
    json_filename = str(params.get("json_filename", "mmi_2x2_results.json"))

    f_min = 1.0 / wl_max
    f_max = 1.0 / wl_min
    fcen = 0.5 * (f_min + f_max)
    df = max(f_max - f_min, 0.02)

    active_x = mmi_length_um + 2.0 * port_length_um
    active_y = mmi_width_um + 2.6
    sx = active_x + 2.0 * pml_um
    sy = active_y + 2.0 * pml_um
    cell = mp.Vector3(sx, sy, 0.0)
    pml_layers = [mp.PML(pml_um)]

    core_mat = mp.Medium(index=core_index)
    clad_mat = mp.Medium(index=cladding_index)

    src_x = -active_x / 2.0 + 0.6
    mon_out_x = active_x / 2.0 - 0.8

    # Keep input and output monitor windows strictly non-overlapping across y = 0.
    in_mon_sy = min(
        max(wg_width_um * 2.4, 0.9),
        max(2.0 * input_offset_um - 0.1, wg_width_um + 0.05),
    )
    out_mon_sy = min(
        max(wg_width_um * 2.4, 0.9),
        max(2.0 * output_offset_um - 0.1, wg_width_um + 0.05),
    )

    mmi_geometry = _build_mmi_2x2_geometry(
        mmi_length_um=mmi_length_um,
        mmi_width_um=mmi_width_um,
        wg_width_um=wg_width_um,
        input_offset_um=input_offset_um,
        output_offset_um=output_offset_um,
        port_length_um=port_length_um,
        pml_um=pml_um,
        core_mat=core_mat,
    )

    # Run A: Excite Input 1 (upper-left, y = +input_offset_um) ONLY
    run_in1 = _run_single_mmi_2x2_excitation(
        input_y_um=input_offset_um,
        cell=cell,
        pml_layers=pml_layers,
        mmi_geometry=mmi_geometry,
        core_mat=core_mat,
        clad_mat=clad_mat,
        wg_width_um=wg_width_um,
        output_offset_um=output_offset_um,
        src_x=src_x,
        mon_out_x=mon_out_x,
        in_mon_sy=in_mon_sy,
        out_mon_sy=out_mon_sy,
        active_x=active_x,
        active_y=active_y,
        fcen=fcen,
        df=df,
        n_freq=n_freq,
        resolution=resolution,
        compute_transmission_matrix=compute_transmission_matrix,
    )

    # Run B: Excite Input 2 (lower-left, y = -input_offset_um) ONLY
    run_in2 = _run_single_mmi_2x2_excitation(
        input_y_um=-input_offset_um,
        cell=cell,
        pml_layers=pml_layers,
        mmi_geometry=mmi_geometry,
        core_mat=core_mat,
        clad_mat=clad_mat,
        wg_width_um=wg_width_um,
        output_offset_um=output_offset_um,
        src_x=src_x,
        mon_out_x=mon_out_x,
        in_mon_sy=in_mon_sy,
        out_mon_sy=out_mon_sy,
        active_x=active_x,
        active_y=active_y,
        fcen=fcen,
        df=df,
        n_freq=n_freq,
        resolution=resolution,
        compute_transmission_matrix=compute_transmission_matrix,
    )

    wls = 1.0 / run_in1["freqs"]
    order = np.argsort(wls)
    wls = wls[order]

    t31 = run_in1["t3"][order]
    t41 = run_in1["t4"][order]
    t32 = run_in2["t3"][order]
    t42 = run_in2["t4"][order]
    tot_in1 = t31 + t41
    tot_in2 = t32 + t42

    mid_idx = len(wls) // 2
    center_wl = round(float(wls[mid_idx]), 5)

    s31_arr = run_in1["s3"][order] if run_in1["s3"] is not None else None
    s41_arr = run_in1["s4"][order] if run_in1["s4"] is not None else None
    s32_arr = run_in2["s3"][order] if run_in2["s3"] is not None else None
    s42_arr = run_in2["s4"][order] if run_in2["s4"] is not None else None

    has_s_matrix = (
        compute_transmission_matrix
        and s31_arr is not None
        and s41_arr is not None
        and s32_arr is not None
        and s42_arr is not None
    )

    in1_metrics = compute_mmi_2x2_port_metrics(
        float(t31[mid_idx]),
        float(t41[mid_idx]),
        bar_port="output_3",
        cross_port="output_4",
        s_bar=complex(s31_arr[mid_idx]) if has_s_matrix else None,
        s_cross=complex(s41_arr[mid_idx]) if has_s_matrix else None,
    )
    in2_metrics = compute_mmi_2x2_port_metrics(
        float(t42[mid_idx]),
        float(t32[mid_idx]),
        bar_port="output_4",
        cross_port="output_3",
        s_bar=complex(s42_arr[mid_idx]) if has_s_matrix else None,
        s_cross=complex(s32_arr[mid_idx]) if has_s_matrix else None,
    )

    transmission_matrix_payload: dict[str, Any] | None = None
    if has_s_matrix:
        assert s31_arr is not None and s41_arr is not None
        assert s32_arr is not None and s42_arr is not None
        transmission_matrix_payload = {
            "matrix_scope": "2x2_forward_transmission_only_not_full_4port_s_matrix",
            "ordering": "S[out, in] = [[S31, S32], [S41, S42]]",
            "reference_plane_x_um": round(mon_out_x, 4),
            "source_plane_x_um": round(src_x, 4),
            "normalization": (
                "Each column is normalized by the complex forward fundamental-mode (Ez, ODD_Z) "
                "eigenmode coefficient of a dedicated straight-waveguide reference simulation "
                "at the same x = reference_plane_x_um plane."
            ),
            "note": (
                "This block contains ONLY the 2x2 forward transmission coefficients [[S31, S32], [S41, S42]] "
                "for the fundamental Ez mode (band 1), NOT the full 4-port S-matrix (reflections S11/S22/S33/S44 "
                "and input-port coupling S21/S12 are omitted). Note that |Sij|^2 measures fundamental-mode power "
                "only and may be lower than total Poynting flux Tij if higher-order modes or stray fields cross the monitor."
            ),
            "center_wavelength_um": center_wl,
            "center_matrix": [
                [
                    _serialize_complex_entry(complex(s31_arr[mid_idx])),
                    _serialize_complex_entry(complex(s32_arr[mid_idx])),
                ],
                [
                    _serialize_complex_entry(complex(s41_arr[mid_idx])),
                    _serialize_complex_entry(complex(s42_arr[mid_idx])),
                ],
            ],
            "spectra": {
                "S31": [_serialize_complex_entry(complex(v)) for v in s31_arr],
                "S32": [_serialize_complex_entry(complex(v)) for v in s32_arr],
                "S41": [_serialize_complex_entry(complex(v)) for v in s41_arr],
                "S42": [_serialize_complex_entry(complex(v)) for v in s42_arr],
            },
        }

    port_convention = {
        "input_1": {"position": "upper-left", "y_um": input_offset_um},
        "input_2": {"position": "lower-left", "y_um": -input_offset_um},
        "output_3": {"position": "upper-right", "y_um": output_offset_um},
        "output_4": {"position": "lower-right", "y_um": -output_offset_um},
        "bar_cross_mapping": {
            "input_1": {"bar": "output_3 (T31)", "cross": "output_4 (T41)"},
            "input_2": {"bar": "output_4 (T42)", "cross": "output_3 (T32)"},
        },
    }

    spectra_payload = {
        "wavelengths_um": [round(float(x), 5) for x in wls],
        "T31": [round(float(v), 5) for v in t31],
        "T41": [round(float(v), 5) for v in t41],
        "T32": [round(float(v), 5) for v in t32],
        "T42": [round(float(v), 5) for v in t42],
        "total_input_1": [round(float(v), 5) for v in tot_in1],
        "total_input_2": [round(float(v), 5) for v in tot_in2],
    }

    solver_metadata = {
        "solver": "meep_fdtd",
        "solver_version": f"meep-{mp.__version__}",
        "model_dimension": "2D_FDTD_effective_index",
        "polarization": "2D_Ez_ODD_Z",
        "y_symmetry_applied": False,
        "independent_excitations": ["input_1", "input_2"],
        "reference_normalization": "independent_straight_waveguide_reference_per_input",
        "monitor_widths_um": {
            "input_source_and_ref_sy_um": round(in_mon_sy, 4),
            "output_port_sy_um": round(out_mon_sy, 4),
        },
        "limitations": (
            "2D FDTD effective-index approximation only; does not capture full 3D vertical confinement, "
            "sidewall roughness, or fabrication tolerances. Do not claim design sign-off without "
            "resolution/PML convergence checks and 3D cross-verification."
        ),
    }

    result_payload: dict[str, Any] = {
        "workflow": "meep_mmi_2x2",
        "solver": "meep_fdtd",
        "solver_version": f"meep-{mp.__version__}",
        "parameters": {
            "mmi_length_um": mmi_length_um,
            "mmi_width_um": mmi_width_um,
            "wg_width_nm": round(wg_width_um * 1e3, 3),
            "input_offset_um": input_offset_um,
            "output_offset_um": output_offset_um,
            "port_length_um": port_length_um,
            "wavelength_min_um": wl_min,
            "wavelength_max_um": wl_max,
            "num_wavelengths": n_freq,
            "core_index": core_index,
            "cladding_index": cladding_index,
            "resolution": resolution,
            "pml_um": pml_um,
            "compute_transmission_matrix": compute_transmission_matrix,
        },
        "port_convention": port_convention,
        "wavelengths_um": spectra_payload["wavelengths_um"],
        "spectra": spectra_payload,
        "metrics_center": {
            "center_wavelength_um": center_wl,
            "input_1": in1_metrics,
            "input_2": in2_metrics,
        },
        "transmission_matrix_2x2": transmission_matrix_payload,
        "solver_metadata": solver_metadata,
    }

    artifacts: list[str] = []
    if save_plot:
        fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(9.2, 9.6), dpi=140)
        extent = [-active_x / 2.0, active_x / 2.0, -active_y / 2.0, active_y / 2.0]
        contour_level = 0.5 * (core_index**2 + cladding_index**2)

        def _plot_field(ax: Any, run_data: dict[str, Any], active_input: int) -> None:
            field_mag = np.abs(run_data["ez_dft"])
            if field_mag.max() > 0:
                field_mag = field_mag / field_mag.max()
            im = ax.imshow(
                field_mag.T,
                origin="lower",
                extent=extent,
                cmap="inferno",
                aspect="auto",
            )
            eps_arr = run_data["eps_box"]
            if eps_arr.shape == run_data["ez_dft"].shape:
                ax.contour(
                    eps_arr.T,
                    levels=[contour_level],
                    colors="cyan",
                    linewidths=0.9,
                    extent=extent,
                )
            x_left_lbl = -active_x / 2.0 + 0.4
            x_right_lbl = active_x / 2.0 - 0.4
            in1_tag = "In1 (ACTIVE)" if active_input == 1 else "In1"
            in2_tag = "In2 (ACTIVE)" if active_input == 2 else "In2"
            out3_tag = "Out3 (bar)" if active_input == 1 else "Out3 (cross)"
            out4_tag = "Out4 (cross)" if active_input == 1 else "Out4 (bar)"
            ax.text(x_left_lbl, input_offset_um, in1_tag, color="white", fontsize=8.5, va="center", ha="left", fontweight="bold")
            ax.text(x_left_lbl, -input_offset_um, in2_tag, color="white", fontsize=8.5, va="center", ha="left", fontweight="bold")
            ax.text(x_right_lbl, output_offset_um, out3_tag, color="white", fontsize=8.5, va="center", ha="right", fontweight="bold")
            ax.text(x_right_lbl, -output_offset_um, out4_tag, color="white", fontsize=8.5, va="center", ha="right", fontweight="bold")
            ax.set_xlabel("x (um)")
            ax.set_ylabel("y (um)")
            fig.colorbar(im, ax=ax, label="Normalized |Ez|")

        _plot_field(ax1, run_in1, active_input=1)
        ax1.set_title(
            f"2x2 MMI Input 1 (upper-left) @ {1.0/fcen:.3f} um | "
            f"T31(bar)={in1_metrics['bar_transmission']*100:.1f}%, T41(cross)={in1_metrics['cross_transmission']*100:.1f}%, "
            f"EL={in1_metrics['excess_loss_db']:.2f} dB",
            fontsize=10.5,
        )

        _plot_field(ax2, run_in2, active_input=2)
        ax2.set_title(
            f"2x2 MMI Input 2 (lower-left) @ {1.0/fcen:.3f} um | "
            f"T42(bar)={in2_metrics['bar_transmission']*100:.1f}%, T32(cross)={in2_metrics['cross_transmission']*100:.1f}%, "
            f"EL={in2_metrics['excess_loss_db']:.2f} dB",
            fontsize=10.5,
        )

        ax3.plot(wls, t31 * 100.0, "o-", label="T31 (In1 -> Out3, bar)", linewidth=1.8, markersize=4)
        ax3.plot(wls, t41 * 100.0, "s--", label="T41 (In1 -> Out4, cross)", linewidth=1.8, markersize=4)
        ax3.plot(wls, t32 * 100.0, "^-.", label="T32 (In2 -> Out3, cross)", linewidth=1.6, markersize=4)
        ax3.plot(wls, t42 * 100.0, "d:", label="T42 (In2 -> Out4, bar)", linewidth=1.6, markersize=4)
        ax3.set_ylim(0, 105)
        ax3.set_xlabel("Wavelength (um)")
        ax3.set_ylabel("Normalized Power Transmission (%)")
        ax3.set_title(
            f"2x2 MMI Power Spectra (L={mmi_length_um:.2f} um, W={mmi_width_um:.2f} um, "
            f"Imb1={in1_metrics['splitting_imbalance_db']:.2f} dB, Imb2={in2_metrics['splitting_imbalance_db']:.2f} dB)",
            fontsize=10.5,
        )
        ax3.legend(ncol=2, fontsize=8.5)
        ax3.grid(True, alpha=0.35)

        fig.tight_layout()
        plot_path = output_dir / plot_filename
        fig.savefig(plot_path, bbox_inches="tight")
        plt.close(fig)
        artifacts.append(plot_filename)

    json_path = output_dir / json_filename
    json_path.write_text(json.dumps(result_payload, indent=2), encoding="utf-8")
    artifacts.append(json_filename)

    result_payload["primary_artifact"] = artifacts[0] if artifacts else None
    result_payload["json_artifact"] = json_filename
    return result_payload


def run_meep_mode_waveguide(params: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Solve 2D waveguide eigenmodes with MIT MPB and return n_eff, n_g, and TE fraction."""
    width_um = float(params.get("width_nm", 500.0)) * 1e-3
    height_um = float(params.get("height_nm", 220.0)) * 1e-3
    wavelength_um = float(params.get("wavelength_um", 1.55))
    core_index = float(params.get("core_index", 3.476))
    substrate_index = float(params.get("substrate_index", 1.444))
    cladding_index = float(params.get("cladding_index", 1.0))
    cell_y_um = float(params.get("cell_y_um", 3.0))
    cell_z_um = float(params.get("cell_z_um", 2.0))
    resolution = int(params.get("resolution", 32))
    num_modes = int(params.get("num_modes", 4))
    save_plot = bool(params.get("save_plot", True))
    plot_filename = str(params.get("plot_filename", "mode_profile.png"))

    freq = 1.0 / wavelength_um
    k_min = freq * min(substrate_index, cladding_index) * 0.95
    k_max = freq * core_index * 1.02
    k_guess = 0.5 * (k_min + k_max)

    core_mat = mp.Medium(index=core_index)
    sub_mat = mp.Medium(index=substrate_index)
    clad_mat = mp.Medium(index=cladding_index)

    # 2D cross-section in the YZ plane (propagation along X, matching Lumerical 2D X-normal FDE)
    sub_height = max(cell_z_um / 2.0 - height_um / 2.0, 0.2)
    geometry = [
        mp.Block(
            size=mp.Vector3(mp.inf, mp.inf, sub_height),
            center=mp.Vector3(0.0, 0.0, -height_um / 2.0 - sub_height / 2.0),
            material=sub_mat,
        ),
        mp.Block(
            size=mp.Vector3(mp.inf, width_um, height_um),
            center=mp.Vector3(0.0, 0.0, 0.0),
            material=core_mat,
        ),
    ]

    ms = mpb.ModeSolver(
        geometry_lattice=mp.Lattice(size=mp.Vector3(0.0, cell_y_um, cell_z_um)),
        geometry=geometry,
        default_material=clad_mat,
        resolution=resolution,
        num_bands=num_modes,
    )

    k_list = ms.find_k(
        mp.NO_PARITY,
        freq,
        1,
        num_modes,
        mp.Vector3(1.0, 0.0, 0.0),
        1e-4,
        k_guess,
        k_min,
        k_max,
    )

    modes_summary: list[dict[str, float | int | bool]] = []
    mode_profiles: list[tuple[int, float, float, np.ndarray]] = []
    eps_grid = np.asarray(ms.get_epsilon())

    n_clad_max = max(substrate_index, cladding_index)

    for idx, k_val in enumerate(k_list, start=1):
        k_float = float(np.real(k_val))
        neff = k_float / freq

        # Compute field components at solved k to extract exact TE polarization fraction & group index
        ms.k_points = [mp.Vector3(k_float, 0.0, 0.0)]
        ms.run()
        e_field = np.asarray(ms.get_efield(idx, bloch_phase=False))
        # e_field shape: (Ny, Nz, 1, 3) or (Ny, Nz, 3) -> components (Ex, Ey, Ez)
        if e_field.ndim == 4:
            e_field = e_field[:, :, 0, :]
        ey_energy = float(np.sum(np.abs(e_field[..., 1]) ** 2))
        ez_energy = float(np.sum(np.abs(e_field[..., 2]) ** 2))
        transverse_energy = ey_energy + ez_energy
        te_fraction = ey_energy / transverse_energy if transverse_energy > 0 else 0.0

        vg_vec = ms.compute_one_group_velocity(idx)
        vg_x = abs(float(vg_vec[0]))
        ng = (1.0 / vg_x) if vg_x > 1e-6 else float("nan")

        guided = neff > n_clad_max
        modes_summary.append(
            {
                "mode_index": idx,
                "neff_real": round(neff, 6),
                "group_index": round(ng, 4) if math.isfinite(ng) else 0.0,
                "te_polarization_fraction": round(te_fraction, 4),
                "guided": guided,
            }
        )

        intensity = np.sum(np.abs(e_field) ** 2, axis=-1)
        if intensity.max() > 0:
            intensity = intensity / intensity.max()
        mode_profiles.append((idx, neff, te_fraction, intensity))

    # Sort modes by descending n_eff (fundamental mode first, matching Lumerical FDE convention)
    order = sorted(
        range(len(modes_summary)),
        key=lambda i: float(modes_summary[i]["neff_real"]),
        reverse=True,
    )
    modes_summary = [modes_summary[i] for i in order]
    mode_profiles = [mode_profiles[i] for i in order]
    for new_idx, mode_item in enumerate(modes_summary, start=1):
        mode_item["mode_index"] = new_idx

    artifacts: list[str] = []
    if save_plot and mode_profiles:
        n_plot = min(len(mode_profiles), 4)
        fig, axes = plt.subplots(1, n_plot, figsize=(4.2 * n_plot, 3.6), dpi=140)
        if n_plot == 1:
            axes = [axes]
        extent = [-cell_y_um / 2.0, cell_y_um / 2.0, -cell_z_um / 2.0, cell_z_um / 2.0]
        for ax, (new_idx, (_, neff_val, te_val, intensity)) in zip(
            axes, enumerate(mode_profiles[:n_plot], start=1)
        ):
            im = ax.imshow(
                intensity.T,
                origin="lower",
                extent=extent,
                cmap="inferno",
                aspect="equal",
            )
            ax.contour(
                eps_grid.T,
                levels=[0.5 * (core_index**2 + n_clad_max**2)],
                colors="cyan",
                linewidths=1.0,
                extent=extent,
            )
            pol_label = "TE" if te_val >= 0.5 else "TM"
            ax.set_title(f"Mode {new_idx} ({pol_label})\nneff={neff_val:.4f}, TE={te_val:.2f}")
            ax.set_xlabel("y (um)")
            ax.set_ylabel("z (um)")
            fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

        fig.suptitle(
            f"MPB Eigenmodes: {width_um * 1e3:.0f}x{height_um * 1e3:.0f} nm @ {wavelength_um:.3f} um"
        )
        fig.tight_layout()
        plot_path = output_dir / plot_filename
        fig.savefig(plot_path)
        plt.close(fig)
        artifacts.append(plot_filename)

    summary_file = output_dir / "modes_summary.json"
    summary_file.write_text(
        json.dumps(modes_summary, indent=2),
        encoding="utf-8",
    )
    artifacts.append(summary_file.name)

    return {
        "workflow": "meep_mode_waveguide",
        "solver": "meep_mpb",
        "solver_version": f"meep-{mp.__version__}",
        "geometry": {
            "width_nm": round(width_um * 1e3, 3),
            "height_nm": round(height_um * 1e3, 3),
            "wavelength_um": wavelength_um,
            "core_index": core_index,
            "substrate_index": substrate_index,
            "cladding_index": cladding_index,
            "resolution_px_per_um": resolution,
        },
        "modes": modes_summary,
        "primary_artifact": artifacts[0] if artifacts else None,
    }


def run_meep_fdtd_waveguide(params: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Run 2D FDTD broadband transmission & field propagation through a strip waveguide."""
    length_um = float(params.get("length_um", 12.0))
    width_um = float(params.get("width_nm", 500.0)) * 1e-3
    wl_min = float(params.get("wavelength_min_um", 1.50))
    wl_max = float(params.get("wavelength_max_um", 1.60))
    n_freq = int(params.get("num_wavelengths", 21))
    core_index = float(params.get("core_index", 2.85))
    cladding_index = float(params.get("cladding_index", 1.444))
    resolution = int(params.get("resolution", 20))
    pml_um = float(params.get("pml_um", 1.0))
    save_plot = bool(params.get("save_plot", True))
    plot_filename = str(params.get("plot_filename", "fdtd_waveguide.png"))

    f_min = 1.0 / wl_max
    f_max = 1.0 / wl_min
    fcen = 0.5 * (f_min + f_max)
    df = max(f_max - f_min, 0.02)

    sx = length_um + 2.0 * pml_um
    sy = max(width_um * 6.0, 4.0) + 2.0 * pml_um
    cell = mp.Vector3(sx, sy, 0.0)
    pml_layers = [mp.PML(pml_um)]

    core_mat = mp.Medium(index=core_index)
    clad_mat = mp.Medium(index=cladding_index)

    geometry = [
        mp.Block(
            size=mp.Vector3(mp.inf, width_um, mp.inf),
            center=mp.Vector3(0.0, 0.0, 0.0),
            material=core_mat,
        )
    ]

    src_x = -length_um / 2.0 + 0.8
    in_mon_x = src_x + 1.2
    out_mon_x = length_um / 2.0 - 0.8
    mon_sy = max(width_um * 4.0, 2.0)

    sources = [
        mp.EigenModeSource(
            src=mp.GaussianSource(frequency=fcen, fwidth=df),
            center=mp.Vector3(src_x, 0.0, 0.0),
            size=mp.Vector3(0.0, mon_sy, 0.0),
            eig_band=1,
            eig_parity=mp.EVEN_Y + mp.ODD_Z,
            eig_match_freq=True,
        )
    ]

    sim = mp.Simulation(
        cell_size=cell,
        boundary_layers=pml_layers,
        geometry=geometry,
        default_material=clad_mat,
        sources=sources,
        resolution=resolution,
        symmetries=[mp.Mirror(mp.Y)],
    )

    in_flux = sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(center=mp.Vector3(in_mon_x, 0.0, 0.0), size=mp.Vector3(0.0, mon_sy, 0.0)),
    )
    out_flux = sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(center=mp.Vector3(out_mon_x, 0.0, 0.0), size=mp.Vector3(0.0, mon_sy, 0.0)),
    )

    # Also capture CW / single-frequency DFT field at center wavelength for visualization
    dft_fields = sim.add_dft_fields([mp.Ez], fcen, 0.0, 1, center=mp.Vector3(), size=mp.Vector3(length_um, sy - 2.0 * pml_um, 0.0))

    sim.run(
        until_after_sources=mp.stop_when_fields_decayed(
            25, mp.Ez, mp.Vector3(out_mon_x, 0.0, 0.0), 1e-3
        )
    )

    freqs = np.asarray(mp.get_flux_freqs(out_flux), dtype=float)
    wls = 1.0 / freqs
    p_in = np.asarray(mp.get_fluxes(in_flux), dtype=float)
    p_out = np.asarray(mp.get_fluxes(out_flux), dtype=float)
    trans = np.clip(p_out / np.maximum(p_in, 1e-12), 0.0, 1.05)

    # Order ascending by wavelength
    order = np.argsort(wls)
    wls = wls[order]
    trans = trans[order]

    mid_idx = len(wls) // 2
    t_center = float(trans[mid_idx])
    t_mean = float(np.mean(trans))

    ez_dft = np.asarray(sim.get_dft_array(dft_fields, mp.Ez, 0))
    eps_box = np.asarray(
        sim.get_array(
            center=mp.Vector3(),
            size=mp.Vector3(length_um, sy - 2.0 * pml_um, 0.0),
            component=mp.Dielectric,
        )
    )

    spectrum_payload = {
        "wavelengths_um": [round(float(x), 5) for x in wls],
        "transmission": [round(float(t), 5) for t in trans],
        "transmission_db": [_safe_db(float(t)) for t in trans],
    }
    spectrum_file = output_dir / "spectrum.json"
    spectrum_file.write_text(json.dumps(spectrum_payload, indent=2), encoding="utf-8")

    artifacts: list[str] = []
    if save_plot:
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.0, 6.0), dpi=140)
        extent = [-length_um / 2.0, length_um / 2.0, -(sy - 2.0 * pml_um) / 2.0, (sy - 2.0 * pml_um) / 2.0]
        field_mag = np.abs(ez_dft)
        if field_mag.max() > 0:
            field_mag = field_mag / field_mag.max()
        im = ax1.imshow(field_mag.T, origin="lower", extent=extent, cmap="magma", aspect="auto")
        if eps_box.shape == ez_dft.shape:
            ax1.contour(
                eps_box.T,
                levels=[0.5 * (core_index**2 + cladding_index**2)],
                colors="cyan",
                linewidths=0.9,
                extent=extent,
            )
        ax1.set_title(f"2D FDTD |Ez| Field @ {1.0/fcen:.3f} um (W={width_um*1e3:.0f} nm)")
        ax1.set_xlabel("x (um)")
        ax1.set_ylabel("y (um)")
        fig.colorbar(im, ax=ax1, label="Normalized |Ez|")

        ax2.plot(wls, trans * 100.0, "o-", linewidth=1.8, markersize=4)
        ax2.set_ylim(0, 108)
        ax2.set_xlabel("Wavelength (um)")
        ax2.set_ylabel("Transmission (%)")
        ax2.set_title(f"Waveguide Transmission (Center T={t_center*100:.2f}%, IL={-_safe_db(t_center):.3f} dB)")
        ax2.grid(True, alpha=0.35)

        fig.tight_layout()
        plot_path = output_dir / plot_filename
        fig.savefig(plot_path)
        plt.close(fig)
        artifacts.append(plot_filename)

    artifacts.append(spectrum_file.name)

    return {
        "workflow": "meep_fdtd_waveguide",
        "solver": "meep_fdtd",
        "solver_version": f"meep-{mp.__version__}",
        "geometry": {
            "length_um": length_um,
            "width_nm": round(width_um * 1e3, 3),
            "core_index": core_index,
            "cladding_index": cladding_index,
            "resolution_px_per_um": resolution,
        },
        "metrics": {
            "center_wavelength_um": round(float(wls[mid_idx]), 5),
            "center_transmission": round(t_center, 5),
            "mean_transmission": round(t_mean, 5),
            "center_insertion_loss_db": round(-_safe_db(t_center), 4),
        },
        "spectrum": spectrum_payload,
        "primary_artifact": artifacts[0] if artifacts else None,
    }


def run_meep_mmi_coupler(params: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Simulate a 2D 1x2 Multimode Interference (MMI) optical power splitter with Meep FDTD."""
    mmi_length_um = float(params.get("mmi_length_um", 14.5))
    mmi_width_um = float(params.get("mmi_width_um", 3.0))
    wg_width_um = float(params.get("wg_width_nm", 500.0)) * 1e-3
    output_offset_um = float(params.get("output_offset_um", mmi_width_um / 4.0))
    port_length_um = float(params.get("port_length_um", 3.5))
    wl_min = float(params.get("wavelength_min_um", 1.50))
    wl_max = float(params.get("wavelength_max_um", 1.60))
    n_freq = int(params.get("num_wavelengths", 15))
    core_index = float(params.get("core_index", 2.85))
    cladding_index = float(params.get("cladding_index", 1.444))
    resolution = int(params.get("resolution", 20))
    pml_um = float(params.get("pml_um", 1.0))
    save_plot = bool(params.get("save_plot", True))
    plot_filename = str(params.get("plot_filename", "mmi_results.png"))

    f_min = 1.0 / wl_max
    f_max = 1.0 / wl_min
    fcen = 0.5 * (f_min + f_max)
    df = max(f_max - f_min, 0.02)

    active_x = mmi_length_um + 2.0 * port_length_um
    active_y = mmi_width_um + 2.4
    sx = active_x + 2.0 * pml_um
    sy = active_y + 2.0 * pml_um
    cell = mp.Vector3(sx, sy, 0.0)
    pml_layers = [mp.PML(pml_um)]

    core_mat = mp.Medium(index=core_index)
    clad_mat = mp.Medium(index=cladding_index)

    src_x = -active_x / 2.0 + 0.6
    mon_out_x = active_x / 2.0 - 0.8
    in_mon_sy = max(wg_width_um * 3.0, 1.5)
    out_mon_sy = min(max(wg_width_um * 2.2, 1.0), max(output_offset_um * 1.6, 0.8))

    sources = [
        mp.EigenModeSource(
            src=mp.GaussianSource(frequency=fcen, fwidth=df),
            center=mp.Vector3(src_x, 0.0, 0.0),
            size=mp.Vector3(0.0, in_mon_sy, 0.0),
            eig_band=1,
            eig_parity=mp.EVEN_Y + mp.ODD_Z,
            eig_match_freq=True,
        )
    ]

    # Step 1: Straight waveguide reference run for exact incident power normalization
    ref_sim = mp.Simulation(
        cell_size=cell,
        boundary_layers=pml_layers,
        geometry=[
            mp.Block(
                size=mp.Vector3(mp.inf, wg_width_um, mp.inf),
                center=mp.Vector3(0.0, 0.0, 0.0),
                material=core_mat,
            )
        ],
        default_material=clad_mat,
        sources=sources,
        resolution=resolution,
        symmetries=[mp.Mirror(mp.Y)],
    )
    ref_flux = ref_sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(center=mp.Vector3(mon_out_x, 0.0, 0.0), size=mp.Vector3(0.0, in_mon_sy, 0.0)),
    )
    ref_sim.run(
        until_after_sources=mp.stop_when_fields_decayed(
            20, mp.Ez, mp.Vector3(mon_out_x, 0.0, 0.0), 1e-3
        )
    )
    p_ref = np.asarray(mp.get_fluxes(ref_flux), dtype=float)
    freqs = np.asarray(mp.get_flux_freqs(ref_flux), dtype=float)
    ref_sim.reset_meep()

    # Step 2: 1x2 MMI coupler run
    wg_in_len = port_length_um + pml_um + 0.5
    wg_out_len = port_length_um + pml_um + 0.5
    mmi_geometry = [
        # Input access waveguide
        mp.Block(
            size=mp.Vector3(wg_in_len, wg_width_um, mp.inf),
            center=mp.Vector3(-mmi_length_um / 2.0 - wg_in_len / 2.0 + 0.25, 0.0, 0.0),
            material=core_mat,
        ),
        # Multimode interference box
        mp.Block(
            size=mp.Vector3(mmi_length_um, mmi_width_um, mp.inf),
            center=mp.Vector3(0.0, 0.0, 0.0),
            material=core_mat,
        ),
        # Upper output waveguide (Port 1)
        mp.Block(
            size=mp.Vector3(wg_out_len, wg_width_um, mp.inf),
            center=mp.Vector3(mmi_length_um / 2.0 + wg_out_len / 2.0 - 0.25, output_offset_um, 0.0),
            material=core_mat,
        ),
        # Lower output waveguide (Port 2)
        mp.Block(
            size=mp.Vector3(wg_out_len, wg_width_um, mp.inf),
            center=mp.Vector3(mmi_length_um / 2.0 + wg_out_len / 2.0 - 0.25, -output_offset_um, 0.0),
            material=core_mat,
        ),
    ]

    sim = mp.Simulation(
        cell_size=cell,
        boundary_layers=pml_layers,
        geometry=mmi_geometry,
        default_material=clad_mat,
        sources=sources,
        resolution=resolution,
    )
    port1_flux = sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(
            center=mp.Vector3(mon_out_x, output_offset_um, 0.0),
            size=mp.Vector3(0.0, out_mon_sy, 0.0),
        ),
    )
    port2_flux = sim.add_flux(
        fcen,
        df,
        n_freq,
        mp.FluxRegion(
            center=mp.Vector3(mon_out_x, -output_offset_um, 0.0),
            size=mp.Vector3(0.0, out_mon_sy, 0.0),
        ),
    )
    dft_fields = sim.add_dft_fields(
        [mp.Ez],
        fcen,
        0.0,
        1,
        center=mp.Vector3(),
        size=mp.Vector3(active_x, active_y, 0.0),
    )

    bar_probe_y = output_offset_um if input_y_um >= 0 else -output_offset_um
    sim.run(
        until_after_sources=mp.stop_when_fields_decayed(
            30, mp.Ez, mp.Vector3(mon_out_x, bar_probe_y, 0.0), 1e-4
        )
    )

    p1 = np.asarray(mp.get_fluxes(port1_flux), dtype=float)
    p2 = np.asarray(mp.get_fluxes(port2_flux), dtype=float)

    wls = 1.0 / freqs
    t1 = np.clip(p1 / np.maximum(p_ref, 1e-12), 0.0, 1.0)
    t2 = np.clip(p2 / np.maximum(p_ref, 1e-12), 0.0, 1.0)
    t_total = t1 + t2

    order = np.argsort(wls)
    wls = wls[order]
    t1 = t1[order]
    t2 = t2[order]
    t_total = t_total[order]

    mid_idx = len(wls) // 2
    t1_c = float(t1[mid_idx])
    t2_c = float(t2[mid_idx])
    tot_c = float(t_total[mid_idx])
    excess_loss_db = round(-_safe_db(tot_c), 4)
    imbalance_db = round(abs(10.0 * math.log10(max(t1_c, 1e-12) / max(t2_c, 1e-12))), 4)

    ez_dft = np.asarray(sim.get_dft_array(dft_fields, mp.Ez, 0))
    eps_box = np.asarray(
        sim.get_array(
            center=mp.Vector3(),
            size=mp.Vector3(active_x, active_y, 0.0),
            component=mp.Dielectric,
        )
    )

    spectrum_payload = {
        "wavelengths_um": [round(float(x), 5) for x in wls],
        "port1_transmission": [round(float(v), 5) for v in t1],
        "port2_transmission": [round(float(v), 5) for v in t2],
        "total_transmission": [round(float(v), 5) for v in t_total],
    }
    spectrum_file = output_dir / "mmi_spectrum.json"
    spectrum_file.write_text(json.dumps(spectrum_payload, indent=2), encoding="utf-8")

    artifacts: list[str] = []
    if save_plot:
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.5, 6.4), dpi=140)
        extent = [-active_x / 2.0, active_x / 2.0, -active_y / 2.0, active_y / 2.0]
        field_mag = np.abs(ez_dft)
        if field_mag.max() > 0:
            field_mag = field_mag / field_mag.max()
        im = ax1.imshow(field_mag.T, origin="lower", extent=extent, cmap="inferno", aspect="auto")
        if eps_box.shape == ez_dft.shape:
            ax1.contour(
                eps_box.T,
                levels=[0.5 * (core_index**2 + cladding_index**2)],
                colors="cyan",
                linewidths=0.9,
                extent=extent,
            )
        ax1.set_title(
            f"1x2 MMI Coupler |Ez| @ {1.0/fcen:.3f} um (L={mmi_length_um:.2f} um, W={mmi_width_um:.2f} um)"
        )
        ax1.set_xlabel("x (um)")
        ax1.set_ylabel("y (um)")
        fig.colorbar(im, ax=ax1, label="Normalized |Ez|")

        ax2.plot(wls, t1 * 100.0, "o-", label="Port 1 (upper)", linewidth=1.8)
        ax2.plot(wls, t2 * 100.0, "s--", label="Port 2 (lower)", linewidth=1.8)
        ax2.plot(wls, t_total * 100.0, "k:", label="Total (P1+P2)", linewidth=1.6)
        ax2.set_ylim(0, 105)
        ax2.set_xlabel("Wavelength (um)")
        ax2.set_ylabel("Transmission (%)")
        ax2.set_title(
            f"Center: T1={t1_c*100:.1f}%, T2={t2_c*100:.1f}%, Excess Loss={excess_loss_db:.2f} dB, Imbalance={imbalance_db:.3f} dB"
        )
        ax2.legend()
        ax2.grid(True, alpha=0.35)

        fig.tight_layout()
        plot_path = output_dir / plot_filename
        fig.savefig(plot_path)
        plt.close(fig)
        artifacts.append(plot_filename)

    artifacts.append(spectrum_file.name)

    return {
        "workflow": "meep_mmi_coupler",
        "solver": "meep_fdtd",
        "solver_version": f"meep-{mp.__version__}",
        "geometry": {
            "mmi_length_um": mmi_length_um,
            "mmi_width_um": mmi_width_um,
            "wg_width_nm": round(wg_width_um * 1e3, 3),
            "output_offset_um": output_offset_um,
            "core_index": core_index,
            "cladding_index": cladding_index,
            "resolution_px_per_um": resolution,
        },
        "metrics": {
            "center_wavelength_um": round(float(wls[mid_idx]), 5),
            "port1_transmission": round(t1_c, 5),
            "port2_transmission": round(t2_c, 5),
            "total_transmission": round(tot_c, 5),
            "excess_loss_db": excess_loss_db,
            "splitting_imbalance_db": imbalance_db,
        },
        "spectrum": spectrum_payload,
        "primary_artifact": artifacts[0] if artifacts else None,
    }


_DISPATCH = {
    "meep_mode_waveguide": run_meep_mode_waveguide,
    "meep_fdtd_waveguide": run_meep_fdtd_waveguide,
    "meep_mmi_coupler": run_meep_mmi_coupler,
    "meep_mmi_2x2": run_meep_mmi_2x2,
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        print(
            "Usage: python engine.py <workflow_name> <params_json_path> <output_dir>",
            file=sys.stderr,
        )
        return 2

    workflow_name = args[0]
    params_path = Path(args[1]).resolve()
    output_dir = Path(args[2]).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    handler = _DISPATCH.get(workflow_name)
    if handler is None:
        print(f"Unknown Meep workflow: {workflow_name}", file=sys.stderr)
        return 2

    params = json.loads(params_path.read_text(encoding="utf-8"))
    result = handler(params, output_dir)
    (output_dir / "meep_result.json").write_text(
        json.dumps(result, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
