# Hướng dẫn Setup & Gọi Solver MIT Meep / MPB Từ MacBook (`rag-system`)

Tài liệu này hướng dẫn bạn cập nhật phía **MacBook (`Purple9fall/rag-system`)** để gọi trực tiếp 3 workflow mô phỏng quang tử mã nguồn mở **MIT Meep 1.36 + MPB 1.12** vừa tích hợp vào **`lumerical-automation`** trên máy Windows (chạy trong **WSL2 Ubuntu**, **không cần license thương mại**, xuất thẳng số liệu JSON và ảnh phân bố trường `.png`).

---

## 1. Tổng quan luồng chạy MacBook $\leftrightarrow$ Windows (MIT Meep + MPB)

```mermaid
flowchart LR
    Mac["MacBook (rag-system)<br/>scripts/run_solver.py & LlamaIndex Agent"]
        -->|"POST /api/v1/jobs + Bearer Token<br/>qua Tailscale"| API["Windows FastAPI Server<br/>(eda_automation.api.app)"]
    API --> JM["JobManager<br/>(Subprocess cô lập + Timeout)"]
    JM --> WSL["WSL2 Ubuntu<br/>/opt/meep-env/bin/python<br/>(MIT Meep 1.36 + MPB 1.12)"]
    WSL -->|"modes_summary.json / spectrum.json<br/>mode_profile.png / mmi_results.png"| API
    API -->|"JSON kết quả + GET /artifacts/*.png"| Mac
```

### 3 Workflow Meep mới đã sẵn sàng trên máy Windows

| Tên Workflow (`workflow`) | Bộ giải | Bài toán quang tử | Kết quả JSON & Ảnh `.png` trả về |
| :--- | :---: | :--- | :--- |
| `meep_mode_waveguide` | **MIT MPB** | Tìm mode mặt cắt ống dẫn sóng 2D (SOI, SiN, ...) | `modes`: `[neff_real, group_index, te_polarization_fraction, guided]` + **`mode_profile.png`** + `modes_summary.json` |
| `meep_fdtd_waveguide` | **MIT Meep FDTD** | Truyền sóng FDTD 2D băng rộng qua ống dẫn sóng thẳng | `metrics`: `[center_transmission, mean_transmission, center_insertion_loss_db]` + `spectrum` + **`fdtd_waveguide.png`** |
| `meep_mmi_coupler` | **MIT Meep FDTD** | Bộ chia công suất **1×2 MMI Coupler** (tự ảnh đa mode) | `metrics`: `[port1_transmission, port2_transmission, total_transmission, excess_loss_db, splitting_imbalance_db]` + **`mmi_results.png`** |

---

## 2. Bước 1 — Khởi động lại FastAPI Server trên Windows để nạp Meep

Trên máy **Windows**, nếu bạn đang chạy bản server cũ trước khi tích hợp Meep, hãy tắt tiến trình cũ (`Ctrl + C` hoặc `Stop-ScheduledTask`) rồi khởi chạy lại để server nạp 3 workflow Meep mới:

```powershell
cd D:\22DT3\AI-Projects\lumerical-automation

# Chạy trực tiếp trên IP Tailscale (dùng đúng cổng bạn đang cấu hình trong .env, ví dụ 8002 hoặc 8000)
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\run_server.py --host tailscale

# Hoặc cập nhật lại Scheduled Task (nếu chạy nền 24/7)
.\scripts\windows\register_autostart.ps1 -BindHost tailscale -Port 8002
Start-ScheduledTask -TaskName LumericalAutomationServer
```

Kiểm tra nhanh từ **Terminal MacBook** (thay `<WIN_TAILSCALE_IP>` và `<PORT>` khớp với Windows `.env`):

```bash
curl -s http://<WIN_TAILSCALE_IP>:<PORT>/health | python3 -m json.tool
```

*Kỳ vọng thấy:*
- `"status": "ready"`
- `"ready_for_simulation": true`
- `"meep_ready": true`
- `"available_solvers"` chứa `"meep_fdtd"` và `"meep_mpb"`
- `"meep": {"available": true, "mode": "wsl", "version": "1.36.0", "mpb_available": true}`

---

## 3. Bước 2 — Cập nhật `rag-system` trên MacBook (không cần cài Meep trên Mac)

Vì MacBook chỉ gọi HTTP JSON sang Windows, bạn **không cần cài đặt thêm thư viện nào** nếu đã cài `httpx` ở bước đồng bộ trước. Chỉ cần thêm 3 hàm gọi Meep vào `rag-system`:

### 3.1. Tạo (hoặc bổ sung vào) `rag-system/src/rag/integrations/meep_tools.py`

```python
"""MacBook client helpers & LlamaIndex tools for MIT Meep + MPB workflows on Windows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rag.config import Settings, load_settings
from rag.integrations.lumerical_tools import build_eda_client


def _download_primary_and_json(client, job: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Download generated PNG plot and JSON summary files into local rag-system folder."""
    if job.get("status") != "succeeded":
        return job

    dest = Path(settings.eda_download_dir) / job["job_id"]
    downloaded: list[str] = []
    for artifact in job.get("artifacts", []):
        filename = artifact.get("filename")
        if filename:
            saved = client.download_artifact(job["job_id"], filename, dest)
            downloaded.append(str(saved))
    if downloaded:
        job["local_artifacts"] = downloaded
    return job


def run_meep_mode_waveguide(
    width_nm: float = 500.0,
    height_nm: float = 220.0,
    wavelength_um: float = 1.55,
    core_index: float = 3.476,
    substrate_index: float = 1.444,
    cladding_index: float = 1.0,
    num_modes: int = 4,
    resolution: int = 24,
    download_artifacts: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Giải eigenmode 2D ống dẫn sóng bằng MIT MPB (trả về n_eff, n_g, TE fraction + PNG)."""
    s = settings or load_settings()
    with build_eda_client(s) as client:
        health = client.health()
        if not health.get("meep_ready"):
            return {
                "status": "unavailable",
                "error": "MIT Meep backend trên Windows chưa sẵn sàng.",
                "meep": health.get("meep"),
            }

        job = client.run_workflow(
            "meep_mode_waveguide",
            params={
                "width_nm": width_nm,
                "height_nm": height_nm,
                "wavelength_um": wavelength_um,
                "core_index": core_index,
                "substrate_index": substrate_index,
                "cladding_index": cladding_index,
                "num_modes": num_modes,
                "resolution": resolution,
                "save_plot": True,
            },
            poll_interval=s.eda_job_poll_interval,
            timeout=s.eda_job_wait_timeout,
        )
        return _download_primary_and_json(client, job, s) if download_artifacts else job


def run_meep_fdtd_waveguide(
    length_um: float = 12.0,
    width_nm: float = 500.0,
    wavelength_min_um: float = 1.50,
    wavelength_max_um: float = 1.60,
    num_wavelengths: int = 21,
    core_index: float = 2.85,
    cladding_index: float = 1.444,
    resolution: int = 20,
    download_artifacts: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Chạy FDTD 2D băng rộng cho ống dẫn sóng thẳng bằng MIT Meep (trả về phổ T(lambda) + PNG)."""
    s = settings or load_settings()
    with build_eda_client(s) as client:
        job = client.run_workflow(
            "meep_fdtd_waveguide",
            params={
                "length_um": length_um,
                "width_nm": width_nm,
                "wavelength_min_um": wavelength_min_um,
                "wavelength_max_um": wavelength_max_um,
                "num_wavelengths": num_wavelengths,
                "core_index": core_index,
                "cladding_index": cladding_index,
                "resolution": resolution,
                "save_plot": True,
            },
            poll_interval=s.eda_job_poll_interval,
            timeout=s.eda_job_wait_timeout,
        )
        return _download_primary_and_json(client, job, s) if download_artifacts else job


def run_meep_mmi_coupler(
    mmi_length_um: float = 14.5,
    mmi_width_um: float = 3.0,
    wg_width_nm: float = 500.0,
    output_offset_um: float = 0.75,
    wavelength_min_um: float = 1.50,
    wavelength_max_um: float = 1.60,
    num_wavelengths: int = 15,
    core_index: float = 2.85,
    cladding_index: float = 1.444,
    resolution: int = 20,
    download_artifacts: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Chạy FDTD 2D cho bộ chia công suất MMI 1x2 bằng MIT Meep (T1, T2, Excess Loss, Imbalance + PNG)."""
    s = settings or load_settings()
    with build_eda_client(s) as client:
        job = client.run_workflow(
            "meep_mmi_coupler",
            params={
                "mmi_length_um": mmi_length_um,
                "mmi_width_um": mmi_width_um,
                "wg_width_nm": wg_width_nm,
                "output_offset_um": output_offset_um,
                "wavelength_min_um": wavelength_min_um,
                "wavelength_max_um": wavelength_max_um,
                "num_wavelengths": num_wavelengths,
                "core_index": core_index,
                "cladding_index": cladding_index,
                "resolution": resolution,
                "save_plot": True,
            },
            poll_interval=s.eda_job_poll_interval,
            timeout=s.eda_job_wait_timeout,
        )
        return _download_primary_and_json(client, job, s) if download_artifacts else job


def build_meep_llamaindex_tools(settings: Settings | None = None) -> list[Any]:
    """Đóng gói 3 workflow Meep thành LlamaIndex FunctionTool cho Agentic RAG."""
    from llama_index.core.tools import FunctionTool

    s = settings or load_settings()
    return [
        FunctionTool.from_defaults(
            fn=lambda width_nm=500.0, height_nm=220.0, wavelength_um=1.55, core_index=3.476, num_modes=4: run_meep_mode_waveguide(
                width_nm=width_nm,
                height_nm=height_nm,
                wavelength_um=wavelength_um,
                core_index=core_index,
                num_modes=num_modes,
                settings=s,
            ),
            name="meep_mode_waveguide",
        ),
        FunctionTool.from_defaults(
            fn=lambda length_um=12.0, width_nm=500.0, wavelength_min_um=1.50, wavelength_max_um=1.60, core_index=2.85: run_meep_fdtd_waveguide(
                length_um=length_um,
                width_nm=width_nm,
                wavelength_min_um=wavelength_min_um,
                wavelength_max_um=wavelength_max_um,
                core_index=core_index,
                settings=s,
            ),
            name="meep_fdtd_waveguide",
        ),
        FunctionTool.from_defaults(
            fn=lambda mmi_length_um=14.5, mmi_width_um=3.0, wg_width_nm=500.0, output_offset_um=0.75, core_index=2.85: run_meep_mmi_coupler(
                mmi_length_um=mmi_length_um,
                mmi_width_um=mmi_width_um,
                wg_width_nm=wg_width_nm,
                output_offset_um=output_offset_um,
                core_index=core_index,
                settings=s,
            ),
            name="meep_mmi_coupler",
        ),
    ]
```

---

### 3.2. Thêm lệnh Meep vào `rag-system/scripts/run_solver.py`

Mở `rag-system/scripts/run_solver.py` và thêm 3 subcommand `meep-mode`, `meep-fdtd`, `meep-mmi` (hoặc tạo script riêng `scripts/run_meep.py` chạy độc lập):

```python
"""Chạy trực tiếp 3 workflow MIT Meep / MPB trên Windows từ MacBook rag-system.

Ví dụ:
    python scripts/run_meep.py mode --width-nm 500 --height-nm 220 --wavelength-um 1.55
    python scripts/run_meep.py fdtd --length-um 12 --width-nm 500
    python scripts/run_meep.py mmi --length-um 14.5 --width-um 3.0 --offset-um 0.75
"""

from __future__ import annotations

import argparse
import json

from rag.config import load_settings
from rag.integrations.meep_tools import (
    run_meep_fdtd_waveguide,
    run_meep_mmi_coupler,
    run_meep_mode_waveguide,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run remote MIT Meep/MPB photonic simulations.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_mode = sub.add_parser("mode", help="MPB 2D waveguide eigenmode solver (n_eff, n_g, TE).")
    p_mode.add_argument("--width-nm", type=float, default=500.0)
    p_mode.add_argument("--height-nm", type=float, default=220.0)
    p_mode.add_argument("--wavelength-um", type=float, default=1.55)
    p_mode.add_argument("--core-index", type=float, default=3.476, help="3.476=Si, 1.996=Si3N4")
    p_mode.add_argument("--substrate-index", type=float, default=1.444)
    p_mode.add_argument("--cladding-index", type=float, default=1.0)
    p_mode.add_argument("--modes", type=int, default=4)
    p_mode.add_argument("--resolution", type=int, default=24)

    p_fdtd = sub.add_parser("fdtd", help="Meep 2D FDTD strip waveguide transmission.")
    p_fdtd.add_argument("--length-um", type=float, default=12.0)
    p_fdtd.add_argument("--width-nm", type=float, default=500.0)
    p_fdtd.add_argument("--wl-min", type=float, default=1.50)
    p_fdtd.add_argument("--wl-max", type=float, default=1.60)
    p_fdtd.add_argument("--core-index", type=float, default=2.85)
    p_fdtd.add_argument("--resolution", type=int, default=20)

    p_mmi = sub.add_parser("mmi", help="Meep 2D FDTD 1x2 MMI optical power splitter.")
    p_mmi.add_argument("--length-um", type=float, default=14.5)
    p_mmi.add_argument("--width-um", type=float, default=3.0)
    p_mmi.add_argument("--wg-width-nm", type=float, default=500.0)
    p_mmi.add_argument("--offset-um", type=float, default=0.75)
    p_mmi.add_argument("--core-index", type=float, default=2.85)
    p_mmi.add_argument("--resolution", type=int, default=20)

    args = parser.parse_args()
    settings = load_settings()

    if args.cmd == "mode":
        out = run_meep_mode_waveguide(
            width_nm=args.width_nm,
            height_nm=args.height_nm,
            wavelength_um=args.wavelength_um,
            core_index=args.core_index,
            substrate_index=args.substrate_index,
            cladding_index=args.cladding_index,
            num_modes=args.modes,
            resolution=args.resolution,
            settings=settings,
        )
    elif args.cmd == "fdtd":
        out = run_meep_fdtd_waveguide(
            length_um=args.length_um,
            width_nm=args.width_nm,
            wavelength_min_um=args.wl_min,
            wavelength_max_um=args.wl_max,
            core_index=args.core_index,
            resolution=args.resolution,
            settings=settings,
        )
    else:
        out = run_meep_mmi_coupler(
            mmi_length_um=args.length_um,
            mmi_width_um=args.width_um,
            wg_width_nm=args.wg_width_nm,
            output_offset_um=args.offset_um,
            core_index=args.core_index,
            resolution=args.resolution,
            settings=settings,
        )

    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
```

---

## 4. Bước 3 — Kiểm thử trực tiếp từ MacBook (3 bài test thực tế)

### Test 1: Test nhanh bằng `curl` (không cần sửa code trước)
```bash
# Thay <IP>, <PORT>, <TOKEN> bằng giá trị thật của bạn
curl -s -X POST "http://<IP>:<PORT>/api/v1/jobs" \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "workflow": "meep_mode_waveguide",
    "params": {
      "width_nm": 500,
      "height_nm": 220,
      "wavelength_um": 1.55,
      "core_index": 3.476,
      "substrate_index": 1.444,
      "cladding_index": 1.0,
      "num_modes": 2,
      "resolution": 24
    }
  }' | python3 -m json.tool
```
Lấy `job_id` trả về và kiểm tra kết quả sau ~2 giây:
```bash
curl -s -H "Authorization: Bearer <TOKEN>" \
  "http://<IP>:<PORT>/api/v1/jobs/<JOB_ID>" | python3 -m json.tool
```

### Test 2: Chạy từ CLI `rag-system` trên MacBook và tự tải ảnh `.png`
```bash
cd /path/to/rag-system
source .venv/bin/activate

# 1. Tìm mode SOI 500x220 nm @ 1.55 um (n_eff ~ 2.37, n_g ~ 4.22, TE ~ 98.4%)
python scripts/run_meep.py mode --width-nm 500 --height-nm 220 --wavelength-um 1.55

# 2. Tìm mode nền tảng Silicon Nitride (Si3N4, n=1.996) 1000x400 nm @ 1.55 um
python scripts/run_meep.py mode --width-nm 1000 --height-nm 400 --core-index 1.996 --cladding-index 1.444

# 3. FDTD 2D ống dẫn sóng thẳng (T ~ 100%, IL ~ 0.00 dB)
python scripts/run_meep.py fdtd --length-um 12 --width-nm 500

# 4. FDTD 2D bộ chia công suất MMI 1x2 (tự ảnh đa mode + phổ 2 cổng T1, T2)
python scripts/run_meep.py mmi --length-um 14.5 --width-um 3.0 --offset-um 0.75
```
Ảnh kết quả (`mode_profile.png`, `fdtd_waveguide.png`, `mmi_results.png`) và file JSON phổ tự động được tải về `data/processed/simulations/<job_id>/` trên MacBook — bạn mở xem trực tiếp bằng `open data/processed/simulations/<job_id>/*.png`!

---

## 5. Tùy chọn: Chạy Meep cục bộ ngay trên MacBook (không cần PC Windows)

Nếu có lúc bạn mang MacBook ra ngoài không kết nối PC Windows, `eda_automation` hỗ trợ sẵn `EDA_MEEP_RUNTIME=native` chạy trực tiếp trên macOS (Apple Silicon / Intel):

```bash
# Cài Miniforge (nếu chưa có): brew install --cask miniforge
conda create -n meep-eda -c conda-forge python=3.11 "pymeep=*=nompi_*" matplotlib numpy scipy h5py
conda activate meep-eda

# Clone lumerical-automation lên MacBook và cài editable
git clone <URL_REPO_LUMERICAL_AUTOMATION>
cd lumerical-automation
pip install --no-deps -e .
pip install fastapi uvicorn pydantic httpx psutil

# Chạy smoke test Meep trực tiếp trên MacBook
EDA_MEEP_RUNTIME=native python scripts/test_meep.py
```

---

## 6. Giá trị chiết suất tham khảo nhanh cho Agentic RAG (bước sóng $\lambda = 1.55\ \mu\text{m}$)

| Nền tảng PIC | Vật liệu lõi (`core_index`) | Lớp đế (`substrate_index`) | Lớp phủ trên (`cladding_index`) | Lưu ý 2D FDTD (EIM) |
| :--- | :---: | :---: | :---: | :--- |
| **SOI (Silicon-on-Insulator)** | `3.476` (Si) | `1.444` (SiO2) | `1.0` (Air) hoặc `1.444` (SiO2) | Dùng `core_index=2.85` (220 nm Si slab EIM) khi chạy 2D FDTD/MMI |
| **SiN (Silicon Nitride)** | `1.996` (Si3N4) | `1.444` (SiO2) | `1.444` (SiO2) | Dùng `core_index=1.78`–`1.85` cho 2D FDTD/MMI |
| **InP / InGaAsP** | `3.17`–`3.35` | `3.17` | `1.0` hoặc `1.444` | Dùng chiết suất hiệu dụng slab tương ứng |
