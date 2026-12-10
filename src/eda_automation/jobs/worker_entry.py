"""Isolated subprocess entrypoint executing a single queued simulation job."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sys
import traceback

from eda_automation.core.config import get_settings
from eda_automation.jobs.store import atomic_write_json
from eda_automation.workflows.registry import execute_workflow


def run_job_directory(job_dir: Path) -> int:
    """Execute ``request.json`` inside ``job_dir`` and write ``result.json`` or ``error.json``."""
    settings = get_settings(reload=True)
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
        force=True,
    )
    logger = logging.getLogger(__name__)

    request_file = job_dir / "request.json"
    if not request_file.is_file():
        atomic_write_json(
            job_dir / "error.json",
            {
                "error_type": "FileNotFoundError",
                "error": f"Missing request.json in {job_dir}",
            },
        )
        return 2

    payload = json.loads(request_file.read_text(encoding="utf-8"))
    workflow_name = str(payload["workflow"])
    params = dict(payload.get("params", {}))
    hide_gui = bool(payload.get("hide_gui", True))

    logger.info(
        "Worker started for job '%s' (workflow=%s, hide_gui=%s)",
        payload.get("job_id", job_dir.name),
        workflow_name,
        hide_gui,
    )

    try:
        result = execute_workflow(
            workflow_name,
            params,
            job_dir=job_dir,
            settings=settings,
            hide_gui=hide_gui,
        )
    except Exception as exc:
        logger.exception("Workflow '%s' failed", workflow_name)
        atomic_write_json(
            job_dir / "error.json",
            {
                "error_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc(),
            },
        )
        return 1

    atomic_write_json(job_dir / "result.json", result)
    logger.info("Worker completed workflow '%s' successfully", workflow_name)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(
            "Usage: python -m eda_automation.jobs.worker_entry <job_dir>",
            file=sys.stderr,
        )
        return 2
    return run_job_directory(Path(args[0]).expanduser().resolve())


if __name__ == "__main__":
    raise SystemExit(main())
