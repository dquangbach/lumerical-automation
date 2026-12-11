# Hướng dẫn Đồng bộ `rag-system` (MacBook) với `lumerical-automation` (Windows Solver)

Tài liệu này hướng dẫn từng bước cách kết nối trực tiếp kho mã nguồn **[Purple9fall/rag-system](https://github.com/Purple9fall/rag-system)** (chạy trên **MacBook**) với máy chủ mô phỏng **`lumerical-automation`** (chạy **Ansys Lumerical 2024 R1** trên **Windows**) qua **Tailscale**, để bạn có thể tự chạy solver FDTD/MODE từ CLI, từ FastAPI, hoặc để LLM Agent trong `rag-system` tự gọi solver kiểm chứng thiết kế quang tử.

---

## Mục lục

1. [Kiến trúc đồng bộ giữa 2 kho mã nguồn](#1-kiến-trúc-đồng-bộ-giữa-2-kho-mã-nguồn)
2. [Bước 1 — Chuẩn bị máy Windows (`lumerical-automation`) luôn sẵn sàng](#2-bước-1--chuẩn-bị-máy-windows-lumerical-automation-luôn-sẵn-sàng)
3. [Bước 2 — Cấu hình môi trường bên `rag-system` (MacBook)](#3-bước-2--cấu-hình-môi-trường-bên-rag-system-macbook)
4. [Bước 3 — Tích hợp mã nguồn vào `rag-system`](#4-bước-3--tích-hợp-mã-nguồn-vào-rag-system)
   - [3.1. Tạo HTTP Client (`src/rag/integrations/lumerical_client.py`)](#31-tạo-http-client-srcragintegrationslumerical_clientpy)
   - [3.2. Tạo bộ công cụ Agentic RAG + Solver (`src/rag/integrations/lumerical_tools.py`)](#32-tạo-bộ-công-cụ-agentic-rag--solver-srcragintegrationslumerical_toolspy)
   - [3.3. Chạy solver trực tiếp từ CLI (`scripts/run_solver.py`)](#33-chạy-solver-trực-tiếp-từ-cli-scriptsrun_solverpy)
   - [3.4. Tích hợp lệnh gọi solver vào `scripts/chat.py`](#34-tích-hợp-lệnh-gọi-solver-vào-scriptschatpy)
   - [3.5. Tích hợp endpoint solver vào `src/rag/api/main.py`](#35-tích-hợp-endpoint-solver-vào-srcragapimainpy)
5. [Hợp đồng JSON & Quy chuẩn đồng bộ Workflow](#5-hợp-đồng-json--quy-chuẩn-đồng-bộ-workflow)
6. [Quy trình kiểm chứng End-to-End (5 bước)](#6-quy-trình-kiểm-chứng-end-to-end-5-bước)
7. [Xử lý sự cố đồng bộ thường gặp](#7-xử-lý-sự-cố-đồng-bộ-thường-gặp)

---

## 1. Kiến trúc đồng bộ giữa 2 kho mã nguồn

`rag-system` đã có sẵn hệ thống **phễu truy xuất 3 tầng** (`PostgreSQL filter` $\rightarrow$ `Qdrant hybrid bge-m3 + BM25` $\rightarrow$ `CrossEncoder rerank`) và bộ tạo LLM của **LlamaIndex** (`src/rag/generation/answer.py`). Khi nối với `lumerical-automation`, hai repo giao tiếp hoàn toàn qua **HTTP JSON + Bearer Token** trên mạng riêng Tailscale — máy MacBook **không cần cài Ansys Lumerical hay PyLumerical**.

```mermaid
flowchart LR
    subgraph Mac["MacBook — github.com/Purple9fall/rag-system"]
        CLI["scripts/run_solver.py<br/>scripts/chat.py"]
        RAGAPI["src/rag/api/main.py<br/>(FastAPI :8001)"]
        Funnel["src/rag/retrieval/funnel.py<br/>(PostgreSQL + Qdrant + bge-reranker)"]
        Tools["src/rag/integrations/lumerical_tools.py<br/>(LlamaIndex FunctionTool + Agent)"]
        Client["src/rag/integrations/lumerical_client.py<br/>(RemoteEDAClient / httpx)"]

        CLI --> Tools
        RAGAPI --> Tools
        Tools --> Funnel
        Tools --> Client
    end

    Client <-->|"HTTP JSON + Bearer Token<br/>Tailscale (100.x.y.z:8000)"| WinAPI

    subgraph Win["Windows — lumerical-automation"]
        WinAPI["src/eda_automation/api/app.py<br/>(FastAPI :8000)"]
        Jobs["src/eda_automation/jobs/manager.py<br/>(Queue + Isolated Subprocess)"]
        WF["src/eda_automation/workflows/<br/>(silicon_waveguide / mode_waveguide / template_script)"]
        Lum["Ansys Lumerical 2024 R1 (v241)<br/>(FDTD / MODE, hide=True)"]

        WinAPI --> Jobs --> WF --> Lum
    end
```

### Quy ước phân cổng (tránh trùng port)
- **Windows (`lumerical-automation`)**: chạy trên cổng **`8000`** (`http://<WIN_TAILSCALE_IP>:8000`).
- **MacBook (`rag-system`)**: chạy `uvicorn rag.api.main:app --port 8001` (nếu chạy thử 2 máy chung mạng hoặc chạy cả hai trên cùng một máy Windows sẽ không bao giờ đụng cổng `8000`).

---

## 2. Bước 1 — Chuẩn bị máy Windows (`lumerical-automation`) luôn sẵn sàng

Thực hiện trên máy Windows tại `D:\22DT3\AI-Projects\lumerical-automation`:

### 2.1. Bật Ansys License Manager ở chế độ tự khởi động
1. Nhấn `Win + R` $\rightarrow$ gõ `services.msc` $\rightarrow$ tìm **ANSYS, Inc. License Manager** $\rightarrow$ đặt *Startup type* = **Automatic (Delayed Start)** $\rightarrow$ bấm **Start**.
2. Kiểm tra Lumerical chạy headless thành công trên Windows:
   ```powershell
   cd D:\22DT3\AI-Projects\lumerical-automation
   D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\test_waveguide.py --hide
   ```
   *(Phải báo `[PASS]` và tạo ra `artifacts\waveguide.fsp` trước khi mở cho MacBook gọi.)*

### 2.2. Lấy IP Tailscale và đặt token dùng chung trong `.env`
1. Lấy IP Tailscale của máy Windows:
   ```powershell
   tailscale ip -4
   # Ví dụ: 100.88.12.34
   ```
2. Cập nhật file `D:\22DT3\AI-Projects\lumerical-automation\.env`:
   ```ini
   LUMERICAL_HOME="D:\Program Files\Lumerical\v241"
   LUMERICAL_BACKEND=pylumerical
   LUMERICAL_HIDE_GUI=true
   EDA_ARTIFACTS_DIR=artifacts
   EDA_LOG_LEVEL=INFO

   # Bind riêng vào IP Tailscale (tự dò) + bắt buộc có Bearer Token
   EDA_API_HOST=tailscale
   EDA_API_PORT=8000
   EDA_API_TOKEN=thay-bang-chuoi-bi-mat-dai-giong-nhau-tren-2-may
   EDA_JOB_TIMEOUT_SECONDS=1800
   EDA_MAX_CONCURRENT_JOBS=1
   ```
3. Mở Windows Firewall **chỉ cho dải IP Tailscale (`100.64.0.0/10`)** (chạy PowerShell quyền Administrator):
   ```powershell
   New-NetFirewallRule `
     -DisplayName "Lumerical EDA API (Tailscale Only)" `
     -Direction Inbound `
     -Protocol TCP `
     -LocalPort 8000 `
     -RemoteAddress 100.64.0.0/10 `
     -Action Allow
   ```

### 2.3. Đăng ký tự khởi động Always-Ready và kiểm tra
```powershell
cd D:\22DT3\AI-Projects\lumerical-automation
.\scripts\windows\register_autostart.ps1 -BindHost tailscale -Port 8000
Start-ScheduledTask -TaskName LumericalAutomationServer

# Kiểm tra tổng thể: License 1055, Tailscale IP, Scheduled Task và GET /health
.\scripts\windows\check_service_status.ps1
```

---

## 3. Bước 2 — Cấu hình môi trường bên `rag-system` (MacBook)

Thực hiện trong kho **`rag-system`** trên MacBook:

### 3.1. Cài/kiểm tra `httpx` trong `rag-system/pyproject.toml`
Mở `rag-system/pyproject.toml`, thêm `"httpx>=0.27"` vào danh sách `dependencies`, sau đó chạy lại:
```bash
source .venv/bin/activate
pip install -e ".[dev]"
```

### 3.2. Thêm cấu hình EDA vào `rag-system/.env` và `.env.example`
Thêm khối cấu hình sau vào cuối tệp `.env` (và `.env.example`) của `rag-system`:

```ini
# ============ Remote Lumerical EDA Server (Windows via Tailscale) ============
EDA_SERVER_URL=http://100.88.12.34:8000
EDA_API_TOKEN=thay-bang-chuoi-bi-mat-dai-giong-nhau-tren-2-may
EDA_REQUEST_TIMEOUT=30
EDA_JOB_POLL_INTERVAL=2.0
EDA_JOB_WAIT_TIMEOUT=1800
EDA_DOWNLOAD_DIR=data/processed/simulations
```

> **Lưu ý:** `EDA_API_TOKEN` ở `rag-system/.env` phải **trùng khớp tuyệt đối** với `EDA_API_TOKEN` trong `lumerical-automation/.env`. Bạn cũng có thể thay `100.88.12.34` bằng tên MagicDNS của máy Windows (vd. `http://desktop-u6n450n:8000`) nếu đã bật Tailscale MagicDNS.

### 3.3. Mở rộng `rag-system/src/rag/config.py`
Bổ sung 6 trường cấu hình EDA vào `@dataclass(frozen=True) class Settings` và `load_settings()` hiện có trong `src/rag/config.py`:

```python
@dataclass(frozen=True)
class Settings:
    # ... giữ nguyên các trường cũ ...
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
    # --- Thêm cho đồng bộ Lumerical EDA Server ---
    eda_server_url: str | None = None
    eda_api_token: str | None = None
    eda_request_timeout: float = 30.0
    eda_job_poll_interval: float = 2.0
    eda_job_wait_timeout: float = 1800.0
    eda_download_dir: str = "data/processed/simulations"
```

Và trong hàm `load_settings()` của `src/rag/config.py`, thêm tương ứng:

```python
        eda_server_url=os.getenv("EDA_SERVER_URL") or None,
        eda_api_token=os.getenv("EDA_API_TOKEN") or None,
        eda_request_timeout=float(_str("EDA_REQUEST_TIMEOUT", "30")),
        eda_job_poll_interval=float(_str("EDA_JOB_POLL_INTERVAL", "2.0")),
        eda_job_wait_timeout=float(_str("EDA_JOB_WAIT_TIMEOUT", "1800")),
        eda_download_dir=_str("EDA_DOWNLOAD_DIR", "data/processed/simulations"),
```

---

## 4. Bước 3 — Tích hợp mã nguồn vào `rag-system`

Tạo thư mục mới `src/rag/integrations/` trong `rag-system`:

```text
rag-system/
├── src/rag/
│   ├── config.py                         # (đã thêm biến EDA_*)
│   ├── api/main.py                       # (thêm route /eda/* và /agent/query)
│   └── integrations/                     # <--- MỚI
│       ├── __init__.py
│       ├── lumerical_client.py           # Copy 1:1 từ lumerical-automation/src/eda_automation/client/remote.py
│       └── lumerical_tools.py            # Bộ tool chạy solver + Agent kết hợp RetrievalFunnel
└── scripts/
    ├── chat.py                           # (thêm lệnh /sim-health, /sim-wg, /sim-mode)
    └── run_solver.py                     # <--- MỚI: CLI gọi thẳng solver Windows từ MacBook
```

### 3.1. Tạo HTTP Client (`src/rag/integrations/lumerical_client.py`)

Sao chép nguyên nội dung tệp **`src/eda_automation/client/remote.py`** từ repo `lumerical-automation` sang **`rag-system/src/rag/integrations/lumerical_client.py`** (và tạo tệp rỗng `src/rag/integrations/__init__.py`).

Tệp này:
- Chỉ phụ thuộc `httpx` + thư viện chuẩn Python (chạy thuần trên macOS Apple Silicon / Intel).
- Mặc định `trust_env=False` để không bị proxy mạng công ty/trường học chặn lưu lượng nội bộ Tailscale `100.x.y.z`.
- Cung cấp đủ phương thức: `health()`, `list_workflows()`, `submit_job()`, `get_job()`, `wait_for_job()`, `run_workflow()`, `cancel_job()`, `get_logs()`, `download_artifact()`.

---

### 3.2. Tạo bộ công cụ Agentic RAG + Solver (`src/rag/integrations/lumerical_tools.py`)

Tạo tệp `rag-system/src/rag/integrations/lumerical_tools.py` nối `RemoteEDAClient` với `RetrievalFunnel` và `build_llm()` có sẵn của `rag-system`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from rag.config import Settings, load_settings
from rag.integrations.lumerical_client import RemoteEDAClient, RemoteEDAClientError


def build_eda_client(settings: Settings | None = None) -> RemoteEDAClient:
    """Khởi tạo RemoteEDAClient từ biến môi trường của rag-system."""
    s = settings or load_settings()
    if not s.eda_server_url:
        raise RuntimeError(
            "Thiếu EDA_SERVER_URL trong rag-system/.env (ví dụ: http://100.88.12.34:8000)."
        )
    return RemoteEDAClient(
        base_url=s.eda_server_url,
        api_token=s.eda_api_token,
        request_timeout=s.eda_request_timeout,
        trust_env=False,
    )


def check_lumerical_health(settings: Settings | None = None) -> dict[str, Any]:
    """Kiểm tra trạng thái máy chủ Lumerical Windows, bộ cài v241 và cổng license 1055."""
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
    """Gửi yêu cầu dựng/mô phỏng ống dẫn sóng Silicon trên Lumerical FDTD (Windows)."""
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
    """Chạy bộ giải 2D FDE trên Lumerical MODE (Windows) và trả về bảng n_eff + tỉ lệ TE."""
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
    """Chạy file mẫu từ thư mục templates/ trên Windows và/hoặc đoạn mã LSF tùy chỉnh."""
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
    """Đóng gói cả công cụ truy xuất RAG và công cụ chạy Lumerical thành LlamaIndex FunctionTool."""
    from llama_index.core.tools import FunctionTool

    s = settings or load_settings()

    def search_photonics_knowledge(query: str, top_k: int = 5) -> str:
        """Tra cứu lý thuyết quang tử, công thức MMI, thiết kế ống dẫn sóng và Ansys Lumerical từ kho RAG."""
        res = funnel.search(query, final_top_k=top_k)
        if not res.candidates:
            return "Không tìm thấy tài liệu phù hợp trong kho tri thức."
        return "\n\n".join(
            f"[{i}] ({c.file_name})\n{c.text}"
            for i, c in enumerate(res.candidates, start=1)
        )

    return [
        FunctionTool.from_defaults(fn=search_photonics_knowledge),
        FunctionTool.from_defaults(fn=lambda: check_lumerical_health(s), name="check_lumerical_health"),
        FunctionTool.from_defaults(
            fn=lambda length_um=10.0, width_nm=500.0, height_nm=220.0, add_substrate=False: run_silicon_waveguide_fdtd(
                length_um=length_um,
                width_nm=width_nm,
                height_nm=height_nm,
                add_substrate=add_substrate,
                settings=s,
            ),
            name="run_silicon_waveguide_fdtd",
        ),
        FunctionTool.from_defaults(
            fn=lambda width_nm=500.0, height_nm=220.0, wavelength_um=1.55, num_trial_modes=4: run_mode_waveguide_fde(
                width_nm=width_nm,
                height_nm=height_nm,
                wavelength_um=wavelength_um,
                num_trial_modes=num_trial_modes,
                settings=s,
            ),
            name="run_mode_waveguide_fde",
        ),
    ]
```

> **Mẹo chọn Agent trong LlamaIndex (`llama-index-core >= 0.11`) với `build_llm()` của `rag-system`:**
> - Nếu bạn dùng **OpenAI (`gpt-4o-mini`)** hoặc **Gemini/Groq** có hỗ trợ native Tool Calling: dùng `FunctionAgent(tools=tools, llm=llm, system_prompt=...)`.
> - Nếu dùng model open-source qua `OpenAILike` không ổn định native function calling: dùng **`ReActAgent(tools=tools, llm=llm, system_prompt=...)`** — hoạt động ổn định với mọi model tương thích OpenAI!

---

### 3.3. Chạy solver trực tiếp từ CLI (`scripts/run_solver.py`)

Tạo tệp `rag-system/scripts/run_solver.py` để bạn có thể tự kích hoạt solver Lumerical ngay từ terminal của `rag-system` trên MacBook (không cần mở Windows):

```python
"""Gọi trực tiếp Ansys Lumerical trên Windows từ kho rag-system qua Tailscale.

Ví dụ:
    python scripts/run_solver.py health
    python scripts/run_solver.py waveguide --length-um 10 --width-nm 500 --height-nm 220
    python scripts/run_solver.py mode --width-nm 500 --height-nm 220 --wavelength-um 1.55
"""
from __future__ import annotations

import argparse
import json

from rag.config import load_settings
from rag.integrations.lumerical_tools import (
    check_lumerical_health,
    run_mode_waveguide_fde,
    run_silicon_waveguide_fdtd,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run remote Ansys Lumerical workflows from rag-system.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="Kiểm tra kết nối và trạng thái License Manager trên Windows.")

    p_wg = sub.add_parser("waveguide", help="Chạy workflow silicon_waveguide (FDTD).")
    p_wg.add_argument("--length-um", type=float, default=10.0)
    p_wg.add_argument("--width-nm", type=float, default=500.0)
    p_wg.add_argument("--height-nm", type=float, default=220.0)
    p_wg.add_argument("--substrate", action="store_true")
    p_wg.add_argument("--run-fdtd", action="store_true")

    p_mode = sub.add_parser("mode", help="Chạy workflow mode_waveguide (MODE FDE).")
    p_mode.add_argument("--width-nm", type=float, default=500.0)
    p_mode.add_argument("--height-nm", type=float, default=220.0)
    p_mode.add_argument("--wavelength-um", type=float, default=1.55)
    p_mode.add_argument("--modes", type=int, default=4)

    args = parser.parse_args()
    settings = load_settings()

    if args.cmd == "health":
        out = check_lumerical_health(settings)
    elif args.cmd == "waveguide":
        out = run_silicon_waveguide_fdtd(
            length_um=args.length_um,
            width_nm=args.width_nm,
            height_nm=args.height_nm,
            add_substrate=args.substrate,
            add_fdtd_region=args.run_fdtd,
            run_simulation=args.run_fdtd,
            settings=settings,
        )
    else:
        out = run_mode_waveguide_fde(
            width_nm=args.width_nm,
            height_nm=args.height_nm,
            wavelength_um=args.wavelength_um,
            num_trial_modes=args.modes,
            settings=settings,
        )

    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
```

---

### 3.4. Tích hợp lệnh gọi solver vào `scripts/chat.py`

Trong `rag-system/scripts/chat.py`, ngay sau nhánh `if line == "/noanswer":` (dòng 52), bạn chỉ cần thêm 3 lệnh slash để gọi thẳng Lumerical ngay giữa phiên chat RAG:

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

### 3.5. Tích hợp endpoint solver vào `src/rag/api/main.py`

Nếu bạn dùng giao diện web/frontend gọi vào FastAPI của `rag-system`, thêm các route sau vào cuối tệp `rag-system/src/rag/api/main.py`:

```python
from typing import Any
from fastapi import HTTPException
from rag.integrations.lumerical_client import RemoteEDAClientError
from rag.integrations.lumerical_tools import build_eda_client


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

## 5. Hợp đồng JSON & Quy chuẩn đồng bộ Workflow

Để `rag-system` và `lumerical-automation` không bị lệch tham số khi nâng cấp, hai bên tuân thủ hợp đồng chuẩn sau (có thể truy vấn động bất cứ lúc nào qua `GET /api/v1/workflows`):

| Workflow | Solver | Tham số quan trọng & Đơn vị (Bắt buộc chú ý) | Kết quả chính trả về trong `job["result"]` |
| :--- | :---: | :--- | :--- |
| `silicon_waveguide` | `FDTD` | `length_um` ($\mu\text{m}$), `width_nm` ($\text{nm}$), `height_nm` ($\text{nm}$), `material`, `add_substrate`, `add_fdtd_region`, `run_simulation`, `output_filename` (`.fsp`) | `geometry` (đọc ngược từ Lumerical), `simulation_ran`, `primary_artifact`, `artifact_size_bytes` |
| `mode_waveguide` | `MODE` | `width_nm` ($\text{nm}$), `height_nm` ($\text{nm}$), `wavelength_um` ($\mu\text{m}$), `num_trial_modes`, `material`, `substrate_material`, `run_findmodes`, `output_filename` (`.lms`) | `modes`: danh sách `{mode_index, neff_real, neff_imag, te_polarization_fraction}`, `primary_artifact` |
| `template_script` | `FDTD` / `MODE` | `solver` (`"fdtd"` / `"mode"`), `template_name` (tên file trong `templates/`), `variables` (`dict`), `script` (LSF), `run_solver`, `output_variables` (`list[str]`), `output_filename` | `outputs`: giá trị các biến đọc bằng `getv()` đã tự chuyển từ NumPy sang JSON |

### Quy trình mở rộng thêm workflow mới (ví dụ `mmi_coupler` hoặc `sin_waveguide` khớp topic của `rag-system`)
1. Bên **Windows (`lumerical-automation`)**:
   - Thêm file workflow mới trong `src/eda_automation/workflows/` (có Pydantic `BaseModel`).
   - Đăng ký vào `WORKFLOW_REGISTRY` trong `src/eda_automation/workflows/registry.py`.
   - Khởi động lại server Windows (`Restart-ScheduledTask` / `Stop` rồi `Start`).
2. Bên **MacBook (`rag-system`)**:
   - Không cần sửa `lumerical_client.py` hay FastAPI framework — chỉ cần kiểm tra schema mới qua `GET /api/v1/workflows` và gọi `client.run_workflow("mmi_coupler", params={...})` (hoặc thêm 1 hàm bọc trong `lumerical_tools.py`).

---

## 6. Quy trình kiểm chứng End-to-End (5 bước)

Chạy lần lượt trên **Terminal của MacBook** sau khi máy Windows đã bật License Manager và FastAPI Server:

### Bước 1: Kiểm tra mạng Tailscale + `/health`
```bash
curl -s http://<WIN_TAILSCALE_IP>:8000/health | python3 -m json.tool
```
*Kỳ vọng:* `"status": "ready"`, `"ready_for_simulation": true`, `"license_server": {"reachable": true}`.

### Bước 2: Kiểm tra xác thực Bearer Token
```bash
# Không có token -> phải trả HTTP 401
curl -i http://<WIN_TAILSCALE_IP>:8000/api/v1/workflows

# Có đúng token -> phải trả HTTP 200 kèm JSON Schema của 3 workflow
curl -s -H "Authorization: Bearer <EDA_API_TOKEN>" \
  http://<WIN_TAILSCALE_IP>:8000/api/v1/workflows | python3 -m json.tool
```

### Bước 3: Chạy FDTD tạo ống dẫn sóng Silicon từ `rag-system`
```bash
cd /path/to/rag-system
source .venv/bin/activate
python scripts/run_solver.py waveguide --length-um 10 --width-nm 500 --height-nm 220 --substrate
```
*Kỳ vọng:* `"status": "succeeded"`, trả về kích thước đã kiểm chứng từ Lumerical và tự tải tệp `waveguide.fsp` về `data/processed/simulations/<job_id>/waveguide.fsp` trên MacBook.

### Bước 4: Chạy MODE FDE tìm chỉ số khúc xạ hiệu dụng $n_{\text{eff}}$
```bash
python scripts/run_solver.py mode --width-nm 500 --height-nm 220 --wavelength-um 1.55 --modes 4
```
*Kỳ vọng:* Trả về bảng `modes` chứa `neff_real` (với ống dẫn sóng SOI $500 \times 220\ \text{nm}$ ở $1.55\ \mu\text{m}$, mode cơ bản TE0 khoảng $n_{\text{eff}} \approx 2.44$ và `te_polarization_fraction` $\approx 0.98$–$0.99$).

### Bước 5: Chạy thử trong phiên chat RAG (`scripts/chat.py`)
```bash
python scripts/chat.py
# Trong dấu nhắc chat:
> /sim-health
> /sim-mode 500 220 1.55
```

---

## 7. Xử lý sự cố đồng bộ thường gặp

| Triệu chứng trên MacBook | Nguyên nhân | Cách khắc phục |
| :--- | :--- | :--- |
| `Connection error` / timeout khi gọi `http://100.x.y.z:8000` | Windows chưa bật server, khác Tailnet, hoặc Windows Firewall chặn cổng `8000`. | Chạy `.\scripts\windows\check_service_status.ps1` trên Windows và mở Firewall cho dải `100.64.0.0/10` cổng `8000`. |
| `HTTP 401 Unauthorized` | Thiếu hoặc lệch chuỗi `EDA_API_TOKEN` giữa 2 file `.env`. | Đối chiếu lại `EDA_API_TOKEN` ở cả Windows và MacBook, khởi động lại server nếu vừa sửa `.env`. |
| `ready_for_simulation: false` & lỗi `Session not found` | Dịch vụ **ANSYS, Inc. License Manager** trên Windows chưa chạy (`127.0.0.1:1055`). | Bật dịch vụ trong `services.msc` hoặc *Ansys License Management Center*. |
| `HTTP 422 Unprocessable Content` | Tham số JSON truyền sai kiểu hoặc vượt biên vật lý (ví dụ `width_nm <= 0`, hoặc tên file không kết thúc bằng `.fsp`/`.lms`). | Kiểm tra lại đơn vị `um` vs `nm` và schema trả về từ `GET /api/v1/workflows`. |
| Job báo `JobTimeoutError` | Bài mô phỏng 3D FDTD lưới mịn vượt quá `EDA_JOB_TIMEOUT_SECONDS`. | Truyền `timeout_seconds` lớn hơn trong `POST /api/v1/jobs` hoặc tăng `EDA_JOB_TIMEOUT_SECONDS` trong `.env` Windows. |
| Trùng cổng `8000` khi test cả 2 repo trên cùng một máy | Cả `rag.api.main:app` và `eda_automation.api.app:app` mặc định dùng cổng `8000`. | Chạy `rag-system` trên cổng `8001`: `uvicorn rag.api.main:app --port 8001`. |
