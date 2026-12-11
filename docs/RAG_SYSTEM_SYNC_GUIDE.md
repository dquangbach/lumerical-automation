# Hướng dẫn Chi tiết Cách Sửa `rag-system` Để Gọi Solver Ansys Lumerical

Tài liệu này là **hướng dẫn tự đầy đủ (self-contained)** liệt kê chính xác từng file cần **sửa** và **tạo mới** bên kho **[Purple9fall/rag-system](https://github.com/Purple9fall/rag-system)** (chạy trên MacBook) để gọi trực tiếp máy chủ solver **`lumerical-automation`** (chạy Ansys Lumerical 2024 R1 trên Windows) qua **Tailscale**.

Bạn (hoặc agent trên MacBook) chỉ cần mở duy nhất file này và làm đúng thứ tự từ **Mục 1 $\rightarrow$ Mục 5** là chạy được ngay.

---

## 1. Bảng tổng hợp các file cần tác động bên `rag-system`

| Thứ tự | Đường dẫn trong `rag-system` | Thao tác | Mức độ | Mục đích |
| :---: | :--- | :---: | :---: | :--- |
| 1 | `pyproject.toml` | **Sửa** | Bắt buộc | Khai báo thư viện `httpx>=0.27` để gọi HTTP sang Windows. |
| 2 | `.env.example` & `.env` | **Sửa** | Bắt buộc | Thêm `EDA_SERVER_URL`, `EDA_API_TOKEN` và các tham số timeout/poll. |
| 3 | `src/rag/config.py` | **Sửa** | Bắt buộc | Đọc các biến `EDA_*` vào `Settings` thông qua `load_settings()`. |
| 4 | `src/rag/integrations/__init__.py` | **Tạo mới** | Bắt buộc | Khai báo package tích hợp ngoài của `rag-system`. |
| 5 | `src/rag/integrations/lumerical_client.py` | **Tạo mới** | Bắt buộc | HTTP Client thuần `httpx` (không phụ thuộc Windows/Lumerical). |
| 6 | `src/rag/integrations/lumerical_tools.py` | **Tạo mới** | Bắt buộc | Hàm gọi workflow FDTD/MODE/Template + bộ `FunctionTool` cho LlamaIndex Agent. |
| 7 | `scripts/run_solver.py` | **Tạo mới** | Bắt buộc | CLI chạy trực tiếp solver từ terminal của `rag-system` và tự tải file `.fsp`/`.lms`. |
| 8 | `scripts/chat.py` | **Sửa** | Tùy chọn | Thêm 3 lệnh `/sim-health`, `/sim-wg`, `/sim-mode` ngay trong giao diện chat CLI. |
| 9 | `src/rag/api/main.py` | **Sửa** | Tùy chọn | Thêm 3 API route `/eda/health`, `/eda/simulate`, `/eda/jobs/{job_id}` vào FastAPI của `rag-system`. |

---

## 2. Các file CÓ SẴN cần SỬA trong `rag-system`

### 2.1. Sửa `pyproject.toml`

Trong danh sách `dependencies = [...]` của `rag-system/pyproject.toml`, thêm dòng `"httpx>=0.27"`:

```toml
dependencies = [
  "python-dotenv>=1.0",
  "PyYAML>=6.0",
  "beautifulsoup4>=4.12",
  "pypdf>=6.0",
  "protego>=0.7.0",
  "psycopg[binary]>=3.1",
  "qdrant-client>=1.10",
  "fastembed>=0.3",
  "sentence-transformers>=3.0",
  "llama-index-core>=0.11",
  "llama-index-llms-openai>=0.2",
  "llama-index-llms-openai-like>=0.3",
  "docling>=2.0",
  "unstructured[all-docs]>=0.15",
  "tika>=2.6",
  "fastapi>=0.110",
  "uvicorn[standard]>=0.29",
  "httpx>=0.27",
]
```

---

### 2.2. Sửa `.env.example` và `.env`

Thêm khối cấu hình sau vào cuối tệp `.env.example` và tệp `.env` của `rag-system` trên MacBook:

```ini
# ============ Remote Lumerical EDA Server (Windows via Tailscale) ============
# Thay 100.x.y.z bằng kết quả lệnh `tailscale ip -4` trên máy Windows
EDA_SERVER_URL=http://100.x.y.z:8000
# Phải trùng khớp 100% với EDA_API_TOKEN trong file .env của lumerical-automation (Windows)
EDA_API_TOKEN=thay-bang-chuoi-bi-mat-dung-chung
EDA_REQUEST_TIMEOUT=30
EDA_JOB_POLL_INTERVAL=2.0
EDA_JOB_WAIT_TIMEOUT=1800
EDA_DOWNLOAD_DIR=data/processed/simulations
```

---

### 2.3. Sửa `src/rag/config.py`

Thay thế (hoặc bổ sung) `src/rag/config.py` của `rag-system` bằng phiên bản mở rộng dưới đây — giữ nguyên 100% các trường cũ và thêm 6 trường `eda_*`:

```python
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _str(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


@dataclass(frozen=True)
class Settings:
    database_url: str
    qdrant_url: str
    qdrant_api_key: str | None
    qdrant_collection: str
    dense_model: str
    dense_dim: int
    sparse_model: str
    rerank_model: str
    enable_rerank: bool
    device: str | None
    embed_batch_size: int
    chunk_size: int
    chunk_overlap: int
    hybrid_top_k: int
    final_top_k: int
    llm_model: str
    default_language: str
    # --- Remote Lumerical EDA Server ---
    eda_server_url: str | None = None
    eda_api_token: str | None = None
    eda_request_timeout: float = 30.0
    eda_job_poll_interval: float = 2.0
    eda_job_wait_timeout: float = 1800.0
    eda_download_dir: str = "data/processed/simulations"


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        database_url=_str("DATABASE_URL", "postgresql://rag:rag@localhost:5432/rag"),
        qdrant_url=_str("QDRANT_URL", "http://localhost:6333"),
        qdrant_api_key=os.getenv("QDRANT_API_KEY") or None,
        qdrant_collection=_str("QDRANT_COLLECTION", "rag_chunks"),
        dense_model=_str("DENSE_MODEL", "BAAI/bge-m3"),
        dense_dim=int(_str("DENSE_DIM", "1024")),
        sparse_model=_str("SPARSE_MODEL", "Qdrant/bm25"),
        rerank_model=_str("RERANK_MODEL", "BAAI/bge-reranker-v2-m3"),
        enable_rerank=_bool("ENABLE_RERANK", True),
        device=os.getenv("DEVICE") or None,
        embed_batch_size=int(_str("EMBED_BATCH_SIZE", "16")),
        chunk_size=int(_str("CHUNK_SIZE", "512")),
        chunk_overlap=int(_str("CHUNK_OVERLAP", "64")),
        hybrid_top_k=int(_str("HYBRID_TOP_K", "50")),
        final_top_k=int(_str("FINAL_TOP_K", "5")),
        llm_model=_str("LLM_MODEL", "gpt-4o-mini"),
        default_language=_str("DEFAULT_LANGUAGE", "vi"),
        eda_server_url=os.getenv("EDA_SERVER_URL") or None,
        eda_api_token=os.getenv("EDA_API_TOKEN") or None,
        eda_request_timeout=float(_str("EDA_REQUEST_TIMEOUT", "30")),
        eda_job_poll_interval=float(_str("EDA_JOB_POLL_INTERVAL", "2.0")),
        eda_job_wait_timeout=float(_str("EDA_JOB_WAIT_TIMEOUT", "1800")),
        eda_download_dir=_str("EDA_DOWNLOAD_DIR", "data/processed/simulations"),
    )
```

---

### 2.4. *(Tùy chọn)* Sửa `scripts/chat.py`

Mở `rag-system/scripts/chat.py`, tìm đoạn `if line == "/noanswer":` (khoảng dòng 52) và chèn thêm 3 lệnh slash ngay bên dưới để gọi solver ngay trong lúc chat:

```python
        if line == "/sim-health":
            from rag.integrations.lumerical_tools import check_lumerical_health
            print(check_lumerical_health(settings))
            continue
        if line.startswith("/sim-wg"):
            # Cú pháp: /sim-wg [width_nm] [height_nm] [length_um]
            from rag.integrations.lumerical_tools import run_silicon_waveguide_fdtd
            parts = line.split()[1:]
            w = float(parts[0]) if len(parts) > 0 else 500.0
            h = float(parts[1]) if len(parts) > 1 else 220.0
            l = float(parts[2]) if len(parts) > 2 else 10.0
            print(run_silicon_waveguide_fdtd(length_um=l, width_nm=w, height_nm=h, settings=settings))
            continue
        if line.startswith("/sim-mode"):
            # Cú pháp: /sim-mode [width_nm] [height_nm] [wavelength_um]
            from rag.integrations.lumerical_tools import run_mode_waveguide_fde
            parts = line.split()[1:]
            w = float(parts[0]) if len(parts) > 0 else 500.0
            h = float(parts[1]) if len(parts) > 1 else 220.0
            wl = float(parts[2]) if len(parts) > 2 else 1.55
            print(run_mode_waveguide_fde(width_nm=w, height_nm=h, wavelength_um=wl, settings=settings))
            continue
```

---

### 2.5. *(Tùy chọn)* Sửa `src/rag/api/main.py`

Thêm đoạn sau vào cuối tệp `rag-system/src/rag/api/main.py` nếu muốn gọi solver thông qua FastAPI của `rag-system`:

```python
from typing import Any
from fastapi import HTTPException
from ..integrations.lumerical_client import RemoteEDAClientError
from ..integrations.lumerical_tools import build_eda_client


class SimulateIn(BaseModel):
    workflow: str
    params: dict[str, Any] = {}
    wait: bool = False


@app.get("/eda/health")
def eda_health() -> dict:
    try:
        with build_eda_client(_settings()) as client:
            return client.health()
    except (RuntimeError, RemoteEDAClientError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/eda/simulate")
def eda_simulate(body: SimulateIn) -> dict:
    s = _settings()
    try:
        with build_eda_client(s) as client:
            if body.wait:
                return client.run_workflow(
                    body.workflow,
                    params=body.params,
                    poll_interval=s.eda_job_poll_interval,
                    timeout=s.eda_job_wait_timeout,
                )
            return client.submit_job(body.workflow, params=body.params)
    except (RuntimeError, RemoteEDAClientError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/eda/jobs/{job_id}")
def eda_job_status(job_id: str) -> dict:
    try:
        with build_eda_client(_settings()) as client:
            return client.get_job(job_id)
    except (RuntimeError, RemoteEDAClientError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
```

---

## 3. Các file CẦN TẠO MỚI trong `rag-system` (Full Code)

### 3.1. Tạo `src/rag/integrations/__init__.py`

```python
"""External solver integrations for rag-system."""

from rag.integrations.lumerical_client import RemoteEDAClient, RemoteEDAClientError
from rag.integrations.lumerical_tools import (
    build_eda_client,
    build_rag_and_eda_tools,
    check_lumerical_health,
    run_lumerical_template_script,
    run_mode_waveguide_fde,
    run_silicon_waveguide_fdtd,
)

__all__ = [
    "RemoteEDAClient",
    "RemoteEDAClientError",
    "build_eda_client",
    "build_rag_and_eda_tools",
    "check_lumerical_health",
    "run_lumerical_template_script",
    "run_mode_waveguide_fde",
    "run_silicon_waveguide_fdtd",
]
```

---

### 3.2. Tạo `src/rag/integrations/lumerical_client.py`

```python
"""Lightweight HTTP client for calling the Windows Lumerical server from macOS RAG agents."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

import httpx


class RemoteEDAClientError(RuntimeError):
    """Raised when communication with the remote EDA automation server fails."""


class RemoteEDAClient:
    """Synchronous HTTP client compatible with macOS / Linux / Windows Agentic RAG systems.

    Requires only ``httpx`` and has zero dependency on Ansys Lumerical or Windows APIs.
    """

    def __init__(
        self,
        base_url: str,
        *,
        api_token: str | None = None,
        request_timeout: float = 30.0,
        trust_env: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        headers: dict[str, str] = {"Accept": "application/json"}
        if api_token:
            headers["Authorization"] = f"Bearer {api_token}"
        self._client = httpx.Client(
            base_url=self._base_url,
            headers=headers,
            timeout=request_timeout,
            trust_env=trust_env,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> RemoteEDAClient:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _request_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self._client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text
            raise RemoteEDAClientError(
                f"HTTP {exc.response.status_code} from {method} {path}: {detail}"
            ) from exc
        except httpx.HTTPError as exc:
            raise RemoteEDAClientError(
                f"Connection error calling {method} {self._base_url}{path}: {exc}"
            ) from exc

    def health(self) -> dict[str, Any]:
        """Fetch server health, Lumerical readiness, and license port reachability."""
        return self._request_json("GET", "/health")

    def list_workflows(self) -> list[dict[str, Any]]:
        """Return available workflows and their JSON Schemas."""
        data = self._request_json("GET", "/api/v1/workflows")
        return list(data.get("workflows", []))

    def submit_job(
        self,
        workflow: str,
        params: dict[str, Any] | None = None,
        *,
        hide_gui: bool = True,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Submit a simulation job JSON payload and return the initial job record."""
        body: dict[str, Any] = {
            "workflow": workflow,
            "params": params or {},
            "hide_gui": hide_gui,
        }
        if timeout_seconds is not None:
            body["timeout_seconds"] = timeout_seconds
        return self._request_json("POST", "/api/v1/jobs", json=body)

    def get_job(self, job_id: str) -> dict[str, Any]:
        """Fetch current status, structured result, error, and artifacts of ``job_id``."""
        return self._request_json("GET", f"/api/v1/jobs/{job_id}")

    def list_jobs(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List recent jobs on the remote server."""
        query: dict[str, Any] = {"limit": limit}
        if status is not None:
            query["status"] = status
        data = self._request_json("GET", "/api/v1/jobs", params=query)
        return list(data.get("jobs", []))

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Request cancellation of a queued or running simulation job."""
        return self._request_json("POST", f"/api/v1/jobs/{job_id}/cancel")

    def get_logs(self, job_id: str) -> str:
        """Retrieve worker stdout/stderr log text for ``job_id``."""
        data = self._request_json("GET", f"/api/v1/jobs/{job_id}/logs")
        return str(data.get("logs", ""))

    def download_artifact(
        self,
        job_id: str,
        filename: str,
        destination_dir: Path | str,
    ) -> Path:
        """Download a generated artifact (e.g., ``waveguide.fsp``) into ``destination_dir``."""
        dest_root = Path(destination_dir).expanduser().resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
        dest_path = dest_root / Path(filename).name
        try:
            with self._client.stream(
                "GET", f"/api/v1/jobs/{job_id}/artifacts/{filename}"
            ) as response:
                response.raise_for_status()
                with dest_path.open("wb") as handle:
                    for chunk in response.iter_bytes():
                        handle.write(chunk)
        except httpx.HTTPError as exc:
            raise RemoteEDAClientError(
                f"Failed to download artifact '{filename}' for job '{job_id}': {exc}"
            ) from exc
        return dest_path

    def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval: float = 2.0,
        timeout: float = 1800.0,
    ) -> dict[str, Any]:
        """Poll ``GET /api/v1/jobs/{job_id}`` until the job reaches a terminal state."""
        deadline = time.monotonic() + timeout
        while True:
            record = self.get_job(job_id)
            if record.get("status") in ("succeeded", "failed", "cancelled"):
                return record
            if time.monotonic() >= deadline:
                raise RemoteEDAClientError(
                    f"Timed out waiting for job '{job_id}' after {timeout:.1f}s."
                )
            time.sleep(poll_interval)

    def run_workflow(
        self,
        workflow: str,
        params: dict[str, Any] | None = None,
        *,
        hide_gui: bool = True,
        poll_interval: float = 2.0,
        timeout: float = 1800.0,
    ) -> dict[str, Any]:
        """Submit a workflow job and wait until completion (convenience wrapper for RAG tools)."""
        submitted = self.submit_job(
            workflow=workflow,
            params=params,
            hide_gui=hide_gui,
            timeout_seconds=int(timeout),
        )
        return self.wait_for_job(
            submitted["job_id"],
            poll_interval=poll_interval,
            timeout=timeout,
        )
```

---

### 3.3. Tạo `src/rag/integrations/lumerical_tools.py`

```python
"""High-level solver helpers and LlamaIndex FunctionTools for rag-system."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rag.config import Settings, load_settings
from rag.integrations.lumerical_client import RemoteEDAClient


def build_eda_client(settings: Settings | None = None) -> RemoteEDAClient:
    """Create a RemoteEDAClient from rag-system .env configuration."""
    s = settings or load_settings()
    if not s.eda_server_url:
        raise RuntimeError(
            "Thiếu EDA_SERVER_URL trong .env (ví dụ: EDA_SERVER_URL=http://100.x.y.z:8000)."
        )
    return RemoteEDAClient(
        base_url=s.eda_server_url,
        api_token=s.eda_api_token,
        request_timeout=s.eda_request_timeout,
        trust_env=False,
    )


def check_lumerical_health(settings: Settings | None = None) -> dict[str, Any]:
    """Check remote Windows server liveness, v241 installation, and license port 1055."""
    with build_eda_client(settings) as client:
        return client.health()


def run_silicon_waveguide_fdtd(
    length_um: float = 10.0,
    width_nm: float = 500.0,
    height_nm: float = 220.0,
    material: str = "Si (Silicon) - Palik",
    add_substrate: bool = False,
    add_fdtd_region: bool = False,
    run_simulation: bool = False,
    output_filename: str = "waveguide.fsp",
    download_artifact: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run the silicon_waveguide workflow on Windows Lumerical FDTD and optionally download .fsp."""
    s = settings or load_settings()
    with build_eda_client(s) as client:
        health = client.health()
        if not health.get("ready_for_simulation"):
            return {
                "status": "unavailable",
                "error": "Windows Lumerical server chưa sẵn sàng (kiểm tra License Manager).",
                "warnings": health.get("warnings", []),
            }

        job = client.run_workflow(
            "silicon_waveguide",
            params={
                "length_um": length_um,
                "width_nm": width_nm,
                "height_nm": height_nm,
                "material": material,
                "add_substrate": add_substrate,
                "add_fdtd_region": add_fdtd_region,
                "run_simulation": run_simulation,
                "output_filename": output_filename,
            },
            hide_gui=True,
            poll_interval=s.eda_job_poll_interval,
            timeout=s.eda_job_wait_timeout,
        )

        if download_artifact and job.get("status") == "succeeded":
            primary = (job.get("result") or {}).get("primary_artifact")
            if primary:
                dest = Path(s.eda_download_dir) / job["job_id"]
                saved = client.download_artifact(job["job_id"], primary, dest)
                job["local_artifact_path"] = str(saved)
        return job


def run_mode_waveguide_fde(
    width_nm: float = 500.0,
    height_nm: float = 220.0,
    wavelength_um: float = 1.55,
    num_trial_modes: int = 4,
    material: str = "Si (Silicon) - Palik",
    substrate_material: str = "SiO2 (Glass) - Palik",
    run_findmodes: bool = True,
    output_filename: str = "waveguide_mode.lms",
    download_artifact: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run 2D FDE eigenmode analysis on Windows Lumerical MODE and return n_eff + TE fractions."""
    s = settings or load_settings()
    with build_eda_client(s) as client:
        health = client.health()
        if not health.get("ready_for_simulation"):
            return {
                "status": "unavailable",
                "error": "Windows Lumerical server chưa sẵn sàng.",
                "warnings": health.get("warnings", []),
            }

        job = client.run_workflow(
            "mode_waveguide",
            params={
                "width_nm": width_nm,
                "height_nm": height_nm,
                "wavelength_um": wavelength_um,
                "num_trial_modes": num_trial_modes,
                "material": material,
                "substrate_material": substrate_material,
                "run_findmodes": run_findmodes,
                "output_filename": output_filename,
            },
            hide_gui=True,
            poll_interval=s.eda_job_poll_interval,
            timeout=s.eda_job_wait_timeout,
        )

        if download_artifact and job.get("status") == "succeeded":
            primary = (job.get("result") or {}).get("primary_artifact")
            if primary:
                dest = Path(s.eda_download_dir) / job["job_id"]
                saved = client.download_artifact(job["job_id"], primary, dest)
                job["local_artifact_path"] = str(saved)
        return job


def run_lumerical_template_script(
    solver: str = "fdtd",
    template_name: str | None = None,
    variables: dict[str, Any] | None = None,
    script: str | None = None,
    run_solver: bool = False,
    output_variables: list[str] | None = None,
    output_filename: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute a template from templates/ on Windows and/or custom LSF script."""
    s = settings or load_settings()
    with build_eda_client(s) as client:
        return client.run_workflow(
            "template_script",
            params={
                "solver": solver,
                "template_name": template_name,
                "variables": variables or {},
                "script": script,
                "run_solver": run_solver,
                "output_variables": output_variables or [],
                "output_filename": output_filename,
            },
            hide_gui=True,
            poll_interval=s.eda_job_poll_interval,
            timeout=s.eda_job_wait_timeout,
        )


def build_rag_and_eda_tools(funnel, settings: Settings | None = None) -> list[Any]:
    """Expose both RAG retrieval and Windows Lumerical solvers as LlamaIndex FunctionTools."""
    from llama_index.core.tools import FunctionTool

    s = settings or load_settings()

    def search_photonics_knowledge(query: str, top_k: int = 5) -> str:
        """Tra cứu tài liệu quang tử (PIC, MMI, waveguide, Ansys Lumerical) từ kho RAG."""
        res = funnel.search(query, final_top_k=top_k)
        if not res.candidates:
            return "Không tìm thấy tài liệu phù hợp trong kho tri thức."
        return "\n\n".join(
            f"[{i}] ({c.file_name})\n{c.text}"
            for i, c in enumerate(res.candidates, start=1)
        )

    def tool_health() -> dict[str, Any]:
        """Kiểm tra máy chủ Lumerical Windows và trạng thái bản quyền."""
        return check_lumerical_health(s)

    def tool_silicon_waveguide(
        length_um: float = 10.0,
        width_nm: float = 500.0,
        height_nm: float = 220.0,
        add_substrate: bool = False,
    ) -> dict[str, Any]:
        """Dựng ống dẫn sóng Silicon trên Lumerical FDTD (đơn vị: length_um=um, width_nm/height_nm=nm)."""
        return run_silicon_waveguide_fdtd(
            length_um=length_um,
            width_nm=width_nm,
            height_nm=height_nm,
            add_substrate=add_substrate,
            settings=s,
        )

    def tool_mode_waveguide(
        width_nm: float = 500.0,
        height_nm: float = 220.0,
        wavelength_um: float = 1.55,
        num_trial_modes: int = 4,
    ) -> dict[str, Any]:
        """Tính mode dẫn sóng 2D FDE trên Lumerical MODE và trả về n_eff cùng tỉ lệ phân cực TE."""
        return run_mode_waveguide_fde(
            width_nm=width_nm,
            height_nm=height_nm,
            wavelength_um=wavelength_um,
            num_trial_modes=num_trial_modes,
            settings=s,
        )

    return [
        FunctionTool.from_defaults(fn=search_photonics_knowledge),
        FunctionTool.from_defaults(fn=tool_health, name="check_lumerical_health"),
        FunctionTool.from_defaults(fn=tool_silicon_waveguide, name="run_silicon_waveguide_fdtd"),
        FunctionTool.from_defaults(fn=tool_mode_waveguide, name="run_mode_waveguide_fde"),
    ]
```

---

### 3.4. Tạo `scripts/run_solver.py`

```python
"""Chạy trực tiếp solver Ansys Lumerical (Windows) từ CLI của rag-system (MacBook).

Ví dụ:
    python scripts/run_solver.py health
    python scripts/run_solver.py workflows
    python scripts/run_solver.py waveguide --length-um 10 --width-nm 500 --height-nm 220 --substrate
    python scripts/run_solver.py mode --width-nm 500 --height-nm 220 --wavelength-um 1.55 --modes 4
"""

from __future__ import annotations

import argparse
import json

from rag.config import load_settings
from rag.integrations.lumerical_tools import (
    build_eda_client,
    check_lumerical_health,
    run_mode_waveguide_fde,
    run_silicon_waveguide_fdtd,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run remote Ansys Lumerical workflows from rag-system."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="Kiểm tra kết nối và trạng thái License Manager trên Windows.")
    sub.add_parser("workflows", help="Liệt kê các workflow và JSON Schema đang có trên Windows.")

    p_wg = sub.add_parser("waveguide", help="Chạy workflow silicon_waveguide (FDTD).")
    p_wg.add_argument("--length-um", type=float, default=10.0)
    p_wg.add_argument("--width-nm", type=float, default=500.0)
    p_wg.add_argument("--height-nm", type=float, default=220.0)
    p_wg.add_argument("--material", type=str, default="Si (Silicon) - Palik")
    p_wg.add_argument("--substrate", action="store_true")
    p_wg.add_argument("--run-fdtd", action="store_true")
    p_wg.add_argument("--no-download", action="store_true")

    p_mode = sub.add_parser("mode", help="Chạy workflow mode_waveguide (MODE FDE).")
    p_mode.add_argument("--width-nm", type=float, default=500.0)
    p_mode.add_argument("--height-nm", type=float, default=220.0)
    p_mode.add_argument("--wavelength-um", type=float, default=1.55)
    p_mode.add_argument("--modes", type=int, default=4)
    p_mode.add_argument("--no-download", action="store_true")

    args = parser.parse_args()
    settings = load_settings()

    if args.cmd == "health":
        out = check_lumerical_health(settings)
    elif args.cmd == "workflows":
        with build_eda_client(settings) as client:
            out = client.list_workflows()
    elif args.cmd == "waveguide":
        out = run_silicon_waveguide_fdtd(
            length_um=args.length_um,
            width_nm=args.width_nm,
            height_nm=args.height_nm,
            material=args.material,
            add_substrate=args.substrate,
            add_fdtd_region=args.run_fdtd,
            run_simulation=args.run_fdtd,
            download_artifact=not args.no_download,
            settings=settings,
        )
    else:
        out = run_mode_waveguide_fde(
            width_nm=args.width_nm,
            height_nm=args.height_nm,
            wavelength_um=args.wavelength_um,
            num_trial_modes=args.modes,
            download_artifact=not args.no_download,
            settings=settings,
        )

    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
```

---

## 4. Cài đặt lại và chạy kiểm thử bên `rag-system` (MacBook)

Sau khi sửa/tạo xong các file ở Mục 2 và Mục 3 trên MacBook:

```bash
cd /path/to/rag-system
source .venv/bin/activate
pip install -e ".[dev]"

# 1. Kiểm tra kết nối tới Windows server & trạng thái Ansys License Manager (cổng 1055)
python scripts/run_solver.py health

# 2. Xem danh sách workflow + JSON Schema từ Windows
python scripts/run_solver.py workflows

# 3. Chạy FDTD tạo ống dẫn sóng Silicon (tự tải file .fsp về data/processed/simulations/<job_id>/)
python scripts/run_solver.py waveguide --length-um 10 --width-nm 500 --height-nm 220 --substrate

# 4. Chạy MODE FDE tính mode dẫn sóng (trả về n_eff và tỉ lệ phân cực TE)
python scripts/run_solver.py mode --width-nm 500 --height-nm 220 --wavelength-um 1.55 --modes 4
```

Nếu đã thêm phần tùy chọn (Mục 2.4 và 2.5):

```bash
# Chạy từ phiên chat tương tác:
python scripts/chat.py
# Gõ: /sim-health  hoặc  /sim-mode 500 220 1.55

# Chạy FastAPI của rag-system (dùng cổng 8001 để không trùng cổng 8000 của Windows):
uvicorn rag.api.main:app --port 8001
curl -s http://localhost:8001/eda/health
```

---

## 5. Checklist phía Windows (`lumerical-automation`) & Xử lý lỗi nhanh

Trước khi chạy các lệnh ở Mục 4 trên MacBook, đảm bảo 4 điểm trên Windows:
1. Dịch vụ **ANSYS, Inc. License Manager** đang ở trạng thái **Running** (`services.msc` $\rightarrow$ đặt *Automatic (Delayed Start)*).
2. Trong `lumerical-automation/.env`, đặt `EDA_API_HOST=tailscale`, `EDA_API_PORT=8000`, `LUMERICAL_HIDE_GUI=true`, và `EDA_API_TOKEN` trùng với `rag-system/.env`.
3. Mở Windows Firewall cho dải IP Tailscale `100.64.0.0/10` vào TCP port `8000`:
   ```powershell
   New-NetFirewallRule -DisplayName "Lumerical EDA API (Tailscale Only)" -Direction Inbound -Protocol TCP -LocalPort 8000 -RemoteAddress 100.64.0.0/10 -Action Allow
   ```
4. Đăng ký & khởi chạy server nền trên Windows:
   ```powershell
   cd D:\22DT3\AI-Projects\lumerical-automation
   .\scripts\windows\register_autostart.ps1 -BindHost tailscale -Port 8000
   Start-ScheduledTask -TaskName LumericalAutomationServer
   .\scripts\windows\check_service_status.ps1
   ```

### Bảng xử lý lỗi nhanh

| Lỗi thấy bên `rag-system` | Nguyên nhân & Cách xử lý |
| :--- | :--- |
| `Connection error` / timeout | Windows chưa chạy server, chưa nối cùng Tailnet, hoặc bị Windows Firewall chặn cổng `8000`. Chạy `check_service_status.ps1` trên Windows. |
| `HTTP 401 Unauthorized` | Chuỗi `EDA_API_TOKEN` ở 2 file `.env` không khớp. Sửa lại rồi khởi động lại server Windows. |
| `ready_for_simulation: false` / `Session not found` | Dịch vụ **ANSYS, Inc. License Manager** trên Windows đang tắt (`127.0.0.1:1055`). Bật lại trong `services.msc`. |
| `HTTP 422 Unprocessable Content` | Tham số sai kiểu hoặc nhầm đơn vị (`length_um` / `wavelength_um` là $\mu\text{m}$; `width_nm` / `height_nm` là $\text{nm}$). |
| `JobTimeoutError` | Bài mô phỏng 3D vượt quá `EDA_JOB_TIMEOUT_SECONDS`. Tăng giá trị này trong `.env` Windows hoặc truyền `timeout_seconds` lớn hơn. |
