"""Example MacBook Agentic RAG integration calling the Windows EDA server (Meep + Lumerical).

Supports both open-source MIT Meep/MPB workflows (zero license required) and Ansys Lumerical
workflows over Tailscale using the same ``RemoteEDAClient`` HTTP contract.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any

_REPO_SRC = Path(__file__).resolve().parents[2] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from eda_automation.client import RemoteEDAClient

EDA_SERVER_URL = os.environ.get("EDA_SERVER_URL", "http://100.x.y.z:8000")
EDA_API_TOKEN = os.environ.get("EDA_API_TOKEN")


def analyze_waveguide_modes_meep(
    width_nm: float = 500.0,
    height_nm: float = 220.0,
    wavelength_um: float = 1.55,
    core_index: float = 3.476,
    substrate_index: float = 1.444,
    cladding_index: float = 1.0,
    num_modes: int = 4,
) -> dict[str, Any]:
    """Run open-source MIT MPB 2D waveguide eigenmode analysis (returns n_eff, n_g, TE fraction)."""
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as client:
        return client.run_workflow(
            "meep_mode_waveguide",
            params={
                "width_nm": width_nm,
                "height_nm": height_nm,
                "wavelength_um": wavelength_um,
                "core_index": core_index,
                "substrate_index": substrate_index,
                "cladding_index": cladding_index,
                "num_modes": num_modes,
            },
        )


def simulate_waveguide_fdtd_meep(
    length_um: float = 12.0,
    width_nm: float = 500.0,
    wavelength_min_um: float = 1.50,
    wavelength_max_um: float = 1.60,
    core_index: float = 2.85,
) -> dict[str, Any]:
    """Run open-source MIT Meep 2D FDTD transmission simulation for a strip waveguide."""
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as client:
        return client.run_workflow(
            "meep_fdtd_waveguide",
            params={
                "length_um": length_um,
                "width_nm": width_nm,
                "wavelength_min_um": wavelength_min_um,
                "wavelength_max_um": wavelength_max_um,
                "core_index": core_index,
            },
        )


def simulate_mmi_coupler_meep(
    mmi_length_um: float = 14.5,
    mmi_width_um: float = 3.0,
    wg_width_nm: float = 500.0,
    output_offset_um: float = 0.75,
    wavelength_min_um: float = 1.50,
    wavelength_max_um: float = 1.60,
    core_index: float = 2.85,
) -> dict[str, Any]:
    """Run open-source MIT Meep 2D FDTD simulation of a 1x2 MMI optical power splitter."""
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as client:
        return client.run_workflow(
            "meep_mmi_coupler",
            params={
                "mmi_length_um": mmi_length_um,
                "mmi_width_um": mmi_width_um,
                "wg_width_nm": wg_width_nm,
                "output_offset_um": output_offset_um,
                "wavelength_min_um": wavelength_min_um,
                "wavelength_max_um": wavelength_max_um,
                "core_index": core_index,
            },
        )


def build_llamaindex_tools() -> list[Any]:
    """Wrap Meep simulation helpers as LlamaIndex FunctionTool objects."""
    from llama_index.core.tools import FunctionTool

    return [
        FunctionTool.from_defaults(fn=analyze_waveguide_modes_meep),
        FunctionTool.from_defaults(fn=simulate_waveguide_fdtd_meep),
        FunctionTool.from_defaults(fn=simulate_mmi_coupler_meep),
    ]


if __name__ == "__main__":
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as eda:
        print("=== Remote Windows Server Health ===")
        print(json.dumps(eda.health(), indent=2))
        print("\n=== Available Workflows ===")
        print(json.dumps([w["name"] for w in eda.list_workflows()], indent=2))
