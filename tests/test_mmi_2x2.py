"""Unit and mock-engine tests for the 2x2 MMI Meep FDTD workflow."""

from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from pydantic import ValidationError

from eda_automation.core.config import Settings
from eda_automation.core.exceptions import MeepSimulationError
from eda_automation.solvers.meep import engine as meep_engine
from eda_automation.solvers.meep import runtime as meep_runtime
from eda_automation.workflows.registry import validate_workflow_params


class _FakeVector3:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)


class _FakeBlock:
    def __init__(self, *, size: _FakeVector3, center: _FakeVector3, material: object) -> None:
        self.size = size
        self.center = center
        self.material = material


class _FakeFluxRegion:
    def __init__(self, *, center: _FakeVector3, size: _FakeVector3) -> None:
        self.center = center
        self.size = size


class _FakeEigenModeSource:
    def __init__(self, *, src: object, center: _FakeVector3, size: _FakeVector3, **kwargs) -> None:
        self.src = src
        self.center = center
        self.size = size
        self.kwargs = kwargs


class _FakeMeepModule:
    """Deterministic fake Meep module to verify 4-port geometry, 2 independent runs, and math."""

    __version__ = "1.36.0-mock"
    inf = 1e20
    ODD_Z = 1
    Ez = "Ez"
    Dielectric = "Dielectric"
    Y = "Y"

    def __init__(self) -> None:
        self.simulations: list[_FakeSimulation] = []

    Vector3 = _FakeVector3
    Block = _FakeBlock
    FluxRegion = _FakeFluxRegion
    EigenModeSource = _FakeEigenModeSource

    @staticmethod
    def Medium(*, index: float) -> SimpleNamespace:
        return SimpleNamespace(index=index)

    @staticmethod
    def PML(thickness: float) -> SimpleNamespace:
        return SimpleNamespace(thickness=thickness)

    @staticmethod
    def GaussianSource(*, frequency: float, fwidth: float) -> SimpleNamespace:
        return SimpleNamespace(frequency=frequency, fwidth=fwidth)

    @staticmethod
    def stop_when_fields_decayed(*args, **kwargs) -> SimpleNamespace:
        return SimpleNamespace(args=args, kwargs=kwargs)

    @staticmethod
    def Mirror(*args, **kwargs) -> SimpleNamespace:
        raise AssertionError("Y-mirror symmetry must NOT be used for 2x2 MMI single-port runs!")

    def Simulation(self, **kwargs):
        sim = _FakeSimulation(**kwargs)
        self.simulations.append(sim)
        return sim

    @staticmethod
    def get_flux_freqs(monitor: SimpleNamespace) -> list[float]:
        return list(monitor.freqs)

    @staticmethod
    def get_fluxes(monitor: SimpleNamespace) -> list[float]:
        return list(monitor.fluxes)


class _FakeSimulation:
    def __init__(
        self,
        *,
        cell_size: _FakeVector3,
        boundary_layers: list,
        geometry: list,
        default_material: object,
        sources: list,
        resolution: int,
        symmetries: list | None = None,
    ) -> None:
        self.cell_size = cell_size
        self.boundary_layers = boundary_layers
        self.geometry = geometry
        self.default_material = default_material
        self.sources = sources
        self.resolution = resolution
        self.symmetries = list(symmetries or [])
        self.monitors: list[SimpleNamespace] = []
        self.reset_called = False

        # Distinguish straight-waveguide reference runs (1 block) from 2x2 MMI runs (5 blocks)
        self.is_reference = len(geometry) == 1
        assert len(sources) == 1, "Each run must excite exactly ONE input port!"
        self.source_y = sources[0].center.y

    def add_flux(self, fcen: float, df: float, n_freq: int, region: _FakeFluxRegion) -> SimpleNamespace:
        freqs = np.linspace(fcen - df / 2.0, fcen + df / 2.0, n_freq)
        if self.is_reference:
            # Distinct reference powers per input to verify independent normalization!
            p_ref = 2.0 if self.source_y > 0 else 4.0
            fluxes = np.full(n_freq, p_ref, dtype=float)
            # Forward complex amplitude a_ref with |a_ref|^2 = p_ref and non-zero phase
            phase = 0.2 if self.source_y > 0 else -0.3
            alpha = np.full(n_freq, math.sqrt(p_ref) * np.exp(1j * phase), dtype=complex)
        else:
            # Asymmetric synthetic responses to verify exact port mapping (T31, T41, T32, T42):
            # Input 1 (y>0): ref=2.0 -> Out3 (y>0, bar) T31=0.45, Out4 (y<0, cross) T41=0.40, phase_diff=+90 deg
            # Input 2 (y<0): ref=4.0 -> Out3 (y>0, cross) T32=0.38, Out4 (y<0, bar) T42=0.47, phase_diff=-90 deg
            if self.source_y > 0:
                p_ref = 2.0
                ref_phase = 0.2
                if region.center.y > 0:  # Out3 (bar)
                    t_val, rel_phase = 0.45, 0.0
                else:  # Out4 (cross)
                    t_val, rel_phase = 0.40, math.pi / 2.0
            else:
                p_ref = 4.0
                ref_phase = -0.3
                if region.center.y > 0:  # Out3 (cross)
                    t_val, rel_phase = 0.38, -math.pi / 2.0
                else:  # Out4 (bar)
                    t_val, rel_phase = 0.47, 0.0
            fluxes = np.full(n_freq, p_ref * t_val, dtype=float)
            alpha = np.full(
                n_freq,
                math.sqrt(p_ref * t_val) * np.exp(1j * (ref_phase + rel_phase)),
                dtype=complex,
            )

        mon = SimpleNamespace(
            region=region,
            freqs=freqs,
            fluxes=fluxes,
            alpha=alpha,
        )
        self.monitors.append(mon)
        return mon

    def add_dft_fields(self, *args, **kwargs) -> SimpleNamespace:
        return SimpleNamespace(args=args, kwargs=kwargs)

    def run(self, **kwargs) -> None:
        return None

    def get_eigenmode_coefficients(self, monitor: SimpleNamespace, bands: list[int], eig_parity: int) -> SimpleNamespace:
        assert bands == [1]
        assert eig_parity == _FakeMeepModule.ODD_Z
        # Shape: (num_bands=1, num_freqs, 2 directions)
        arr = np.zeros((1, len(monitor.alpha), 2), dtype=complex)
        arr[0, :, 0] = monitor.alpha
        return SimpleNamespace(alpha=arr)

    def get_dft_array(self, dft_obj: SimpleNamespace, component: str, idx: int) -> np.ndarray:
        return np.ones((24, 16), dtype=complex) * (1.0 if self.source_y > 0 else 0.8)

    def get_array(self, **kwargs) -> np.ndarray:
        arr = np.full((24, 16), 1.444**2, dtype=float)
        arr[4:20, 4:12] = 2.85**2
        return arr

    def reset_meep(self) -> None:
        self.reset_called = True


class MeepMMI2x2Tests(unittest.TestCase):
    """Comprehensive tests for meep_mmi_2x2 validation, 4-port mapping, metrics, and errors."""

    def test_geometry_and_physics_validation(self) -> None:
        valid = validate_workflow_params("meep_mmi_2x2", {})
        self.assertEqual(valid.mmi_width_um, 4.0)
        self.assertEqual(valid.input_offset_um, 0.7)
        self.assertEqual(valid.output_offset_um, 0.7)

        # Bad index contrast
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"core_index": 1.4, "cladding_index": 1.444})

        # Bad wavelength range
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"wavelength_min_um": 1.6, "wavelength_max_um": 1.5})

        # Overlapping input ports (2 * 0.25 - 0.5 = 0.0 < 0.1 um gap)
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"wg_width_nm": 500.0, "input_offset_um": 0.25})

        # Overlapping output ports
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"wg_width_nm": 500.0, "output_offset_um": 0.28})

        # Input ports exceeding MMI width (1.9 + 0.25 = 2.15 > 2.0)
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"mmi_width_um": 4.0, "input_offset_um": 1.9})

        # Output ports exceeding MMI width
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"mmi_width_um": 4.0, "output_offset_um": 1.9})

        # Port length too short for source/monitor clearance
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"port_length_um": 1.0})

        # Non-finite value rejected
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"mmi_length_um": float("nan")})

        # Unsafe artifact filename rejected
        with self.assertRaises(ValidationError):
            validate_workflow_params("meep_mmi_2x2", {"json_filename": "../evil.json"})

    def test_two_independent_excitations_port_mapping_metrics_and_s_matrix(self) -> None:
        fake_mp = _FakeMeepModule()
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir)
            with patch.object(meep_engine, "mp", fake_mp):
                res = meep_engine.run_meep_mmi_2x2(
                    {
                        "mmi_length_um": 22.0,
                        "mmi_width_um": 4.0,
                        "wg_width_nm": 500.0,
                        "input_offset_um": 0.7,
                        "output_offset_um": 0.7,
                        "port_length_um": 3.5,
                        "num_wavelengths": 5,
                        "compute_transmission_matrix": True,
                        "save_plot": True,
                    },
                    out_dir,
                )

            # Exactly 4 simulations: Ref1, MMI(In1), Ref2, MMI(In2) — ZERO Y-symmetry!
            self.assertEqual(len(fake_mp.simulations), 4)
            ref1, sim1, ref2, sim2 = fake_mp.simulations
            self.assertTrue(ref1.is_reference and not sim1.is_reference)
            self.assertTrue(ref2.is_reference and not sim2.is_reference)
            self.assertGreater(ref1.source_y, 0.0)
            self.assertGreater(sim1.source_y, 0.0)
            self.assertLess(ref2.source_y, 0.0)
            self.assertLess(sim2.source_y, 0.0)
            for sim in fake_mp.simulations:
                self.assertEqual(sim.symmetries, [])
                self.assertEqual(len(sim.sources), 1)
                self.assertTrue(sim.reset_called)

            # Verify 4-port geometry placement (In1 +y left, In2 -y left, Out3 +y right, Out4 -y right)
            self.assertEqual(len(sim1.geometry), 5)
            in1_blk, in2_blk, mmi_blk, out3_blk, out4_blk = sim1.geometry
            self.assertTrue(in1_blk.center.x < 0 and in1_blk.center.y > 0)
            self.assertTrue(in2_blk.center.x < 0 and in2_blk.center.y < 0)
            self.assertEqual((mmi_blk.center.x, mmi_blk.center.y), (0.0, 0.0))
            self.assertTrue(out3_blk.center.x > 0 and out3_blk.center.y > 0)
            self.assertTrue(out4_blk.center.x > 0 and out4_blk.center.y < 0)

            # Verify independent normalization & exact T31, T41, T32, T42 port mapping
            self.assertAlmostEqual(res["spectra"]["T31"][2], 0.45, places=4)
            self.assertAlmostEqual(res["spectra"]["T41"][2], 0.40, places=4)
            self.assertAlmostEqual(res["spectra"]["T32"][2], 0.38, places=4)
            self.assertAlmostEqual(res["spectra"]["T42"][2], 0.47, places=4)

            # Verify Bar/Cross convention & metrics
            m1 = res["metrics_center"]["input_1"]
            m2 = res["metrics_center"]["input_2"]
            self.assertEqual(m1["bar_port"], "output_3")
            self.assertEqual(m1["cross_port"], "output_4")
            self.assertAlmostEqual(m1["total_transmission"], 0.85, places=4)
            self.assertAlmostEqual(m1["excess_loss_db"], -10.0 * math.log10(0.85), places=3)
            self.assertAlmostEqual(m1["splitting_imbalance_db"], abs(10.0 * math.log10(0.45 / 0.40)), places=3)
            self.assertAlmostEqual(m1["phase_diff_cross_minus_bar_deg"], 90.0, places=2)

            self.assertEqual(m2["bar_port"], "output_4")
            self.assertEqual(m2["cross_port"], "output_3")
            self.assertAlmostEqual(m2["bar_transmission"], 0.47, places=4)
            self.assertAlmostEqual(m2["cross_transmission"], 0.38, places=4)
            self.assertAlmostEqual(m2["total_transmission"], 0.85, places=4)
            self.assertAlmostEqual(m2["phase_diff_cross_minus_bar_deg"], -90.0, places=2)

            # Verify 2x2 transmission matrix disclaimer & entries [[S31, S32], [S41, S42]]
            tm = res["transmission_matrix_2x2"]
            self.assertIsNotNone(tm)
            self.assertEqual(tm["matrix_scope"], "2x2_forward_transmission_only_not_full_4port_s_matrix")
            self.assertAlmostEqual(tm["center_matrix"][0][0]["power"], 0.45, places=4)  # S31
            self.assertAlmostEqual(tm["center_matrix"][0][1]["power"], 0.38, places=4)  # S32
            self.assertAlmostEqual(tm["center_matrix"][1][0]["power"], 0.40, places=4)  # S41
            self.assertAlmostEqual(tm["center_matrix"][1][1]["power"], 0.47, places=4)  # S42

            # Verify JSON & PNG artifacts written cleanly
            json_file = out_dir / "mmi_2x2_results.json"
            png_file = out_dir / "mmi_2x2_results.png"
            self.assertTrue(json_file.is_file() and json_file.stat().st_size > 0)
            self.assertTrue(png_file.is_file() and png_file.stat().st_size > 0)
            disk_json = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertFalse(disk_json["solver_metadata"]["y_symmetry_applied"])

    def test_flux_only_mode_does_not_emit_s_matrix_or_phase(self) -> None:
        fake_mp = _FakeMeepModule()
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(meep_engine, "mp", fake_mp):
                res = meep_engine.run_meep_mmi_2x2(
                    {
                        "num_wavelengths": 5,
                        "compute_transmission_matrix": False,
                        "save_plot": False,
                    },
                    Path(tmp_dir),
                )
            self.assertIsNone(res["transmission_matrix_2x2"])
            self.assertNotIn("phase_diff_cross_minus_bar_deg", res["metrics_center"]["input_1"])
            self.assertNotIn("phase_diff_cross_minus_bar_deg", res["metrics_center"]["input_2"])

    def test_solver_subprocess_error_raises_meep_simulation_error(self) -> None:
        fake_runtime = meep_runtime.MeepRuntimeInfo(
            available=True,
            mode="native",
            version="1.36.0-mock",
            mpb_available=True,
            python_command=["python"],
            detail="mock",
        )
        fake_proc = SimpleNamespace(returncode=1, stdout="", stderr="Meep FDTD exploded on NaN field")
        with tempfile.TemporaryDirectory() as tmp_dir:
            settings = Settings(project_root=Path(tmp_dir), lumerical_home=None)
            with (
                patch.object(meep_runtime, "detect_meep_runtime", return_value=fake_runtime),
                patch.object(meep_runtime.subprocess, "run", return_value=fake_proc),
            ):
                with self.assertRaises(MeepSimulationError) as ctx:
                    meep_runtime.run_meep_engine(
                        "meep_mmi_2x2",
                        {"mmi_length_um": 22.0},
                        job_dir=Path(tmp_dir),
                        settings=settings,
                    )
            self.assertIn("Meep FDTD exploded", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
