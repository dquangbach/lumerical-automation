"""Launch the FastAPI EDA automation server with optional Tailscale IP auto-binding."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys

import uvicorn

_REPO_SRC = Path(__file__).resolve().parents[1] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from eda_automation.core.config import get_settings


def _resolve_tailscale_ipv4() -> str:
    """Query the local Tailscale CLI for the workstation's IPv4 address (100.x.y.z)."""
    tailscale_bin = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    if not Path(tailscale_bin).exists() and shutil.which(tailscale_bin) is None:
        raise RuntimeError(
            "Tailscale CLI was not found. Install Tailscale or specify an explicit --host IP."
        )
    proc = subprocess.run(
        [tailscale_bin, "ip", "-4"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Unable to read Tailscale IPv4 address: {proc.stderr.strip() or proc.stdout.strip()}"
        )
    first_ip = proc.stdout.strip().splitlines()[0].strip()
    if not first_ip:
        raise RuntimeError("Tailscale returned an empty IPv4 address.")
    return first_ip


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the Lumerical EDA Automation FastAPI server."
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Host/IP to bind (default from EDA_API_HOST). Use 'tailscale' to auto-detect Tailscale IPv4.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="TCP port to bind (default from EDA_API_PORT, usually 8000).",
    )
    parser.add_argument(
        "--allow-gui",
        action="store_true",
        help="Keep configured LUMERICAL_HIDE_GUI instead of forcing headless mode.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if not args.allow_gui:
        os.environ["LUMERICAL_HIDE_GUI"] = "true"

    settings = get_settings(reload=True)
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    logger = logging.getLogger("eda_automation.server")

    host = args.host or settings.api_host
    port = args.port or settings.api_port

    if host.strip().lower() == "tailscale":
        try:
            host = _resolve_tailscale_ipv4()
            logger.info("Auto-detected Tailscale IPv4 bind address: %s", host)
        except RuntimeError as exc:
            logger.error("%s", exc)
            return 1

    logger.info(
        "Starting Lumerical EDA Automation server on http://%s:%d (auth=%s, max_concurrent_jobs=%d)",
        host,
        port,
        "enabled" if settings.api_token else "disabled",
        settings.max_concurrent_jobs,
    )
    uvicorn.run(
        "eda_automation.api.app:app",
        host=host,
        port=port,
        log_level=settings.log_level.lower(),
        workers=1,  # Must stay 1 so the single in-process JobManager enforces license concurrency.
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
