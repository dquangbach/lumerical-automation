"""Example MacBook Agentic RAG integration calling the Windows Lumerical server over Tailscale.

Copy this script (and ``src/eda_automation/client/remote.py``) into your macOS ``rag-system``
repository, set ``EDA_SERVER_URL`` and ``EDA_API_TOKEN``, and register the tool functions
with LlamaIndex / OpenAI Function Calling.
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


def simulate_silicon_waveguide(
    length_um: float = 10.0,
    width_nm: float = 500.0,
    height_nm: float = 220.0,
    material: str = "Si (Silicon) - Palik",
    add_substrate: bool = False,
) -> dict[str, Any]:
    """Tool function for an LLM Agent: build a Silicon waveguide on Windows Lumerical FDTD."""
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as client:
        health = client.health()
        if not health.get("ready_for_simulation"):
            return {
                "status": "unavailable",
                "warnings": health.get("warnings", []),
            }
        return client.run_workflow(
            "silicon_waveguide",
            params={
                "length_um": length_um,
                "width_nm": width_nm,
                "height_nm": height_nm,
                "material": material,
                "add_substrate": add_substrate,
            },
        )


def analyze_waveguide_modes(
    width_nm: float = 500.0,
    height_nm: float = 220.0,
    wavelength_um: float = 1.55,
    num_trial_modes: int = 4,
) -> dict[str, Any]:
    """Tool function for an LLM Agent: run 2D FDE mode analysis on Windows Lumerical MODE."""
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as client:
        return client.run_workflow(
            "mode_waveguide",
            params={
                "width_nm": width_nm,
                "height_nm": height_nm,
                "wavelength_um": wavelength_um,
                "num_trial_modes": num_trial_modes,
                "run_findmodes": True,
            },
        )


def build_llamaindex_tools() -> list[Any]:
    """Wrap simulation helpers as LlamaIndex FunctionTool objects when llama-index-core is installed."""
    from llama_index.core.tools import FunctionTool

    return [
        FunctionTool.from_defaults(fn=simulate_silicon_waveguide),
        FunctionTool.from_defaults(fn=analyze_waveguide_modes),
    ]


if __name__ == "__main__":
    with RemoteEDAClient(EDA_SERVER_URL, api_token=EDA_API_TOKEN) as eda:
        print("=== Remote Windows Server Health ===")
        print(json.dumps(eda.health(), indent=2))
        print("\n=== Available Workflows ===")
        print(json.dumps([w["name"] for w in eda.list_workflows()], indent=2))
