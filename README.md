# Lumerical & MIT Meep Automation — Nền tảng Tự động hóa Mô phỏng Quang tử & FastAPI Worker

`lumerical-automation` (gói Python `eda_automation`) là hệ thống backend tự động hóa mô phỏng quang tử đa bộ giải (dual-solver), hỗ trợ song song:
- **MIT Meep 1.36 + MPB 1.12** *(mã nguồn mở, miễn phí 100%, không cần license — chạy qua WSL2 Ubuntu trên Windows, Docker, hoặc native trên macOS/Linux)* cho bài toán **MPB Mode Solver (`meep_mode_waveguide`)**, **2D FDTD Waveguide (`meep_fdtd_waveguide`)**, **1×2 MMI Power Splitter (`meep_mmi_coupler`)**, và **2×2 MMI Coupler (`meep_mmi_2x2`)**.

> **Giới hạn vật lý của các workflow Meep FDTD 2D (`meep_fdtd_waveguide`, `meep_mmi_coupler`, `meep_mmi_2x2`):**
> Đây là mô hình **FDTD 2D dùng chiết suất hiệu dụng**, chưa phải mô phỏng 3D đầy đủ và chưa bao gồm sai số chế tạo. Không tuyên bố thiết kế đạt yêu cầu trước khi kiểm tra hội tụ theo `resolution` / `pml_um` và đối chiếu bằng mô phỏng 3D.
> Riêng với **`meep_mmi_2x2`**:
> - Quy ước 4 cổng: **Input 1** (trên trái, `+input_offset_um`), **Input 2** (dưới trái, `-input_offset_um`), **Output 3** (trên phải, `+output_offset_um`), **Output 4** (dưới phải, `-output_offset_um`).
> - Quy ước **bar / cross**: kích Input 1 $\rightarrow$ Output 3 là **bar (`T31`)**, Output 4 là **cross (`T41`)**; kích Input 2 $\rightarrow$ Output 4 là **bar (`T42`)**, Output 3 là **cross (`T32`)**.
> - Chạy **2 lần kích độc lập** (chỉ Input 1, rồi chỉ Input 2), **không** dùng đối xứng trục Y (`symmetries=[]`), chuẩn hóa công suất bằng phép chạy tham chiếu riêng cho từng input.
> - Khi bật `compute_transmission_matrix=true`, trường `transmission_matrix_2x2` chỉ là **ma trận truyền 2×2** `[[S31, S32], [S41, S42]]` (mode cơ bản `Ez`) theo mặt phẳng tham chiếu thống nhất `x = mon_out_x`, **không phải toàn bộ S-matrix 4 cổng** (không chứa phản xạ $S_{ii}$ và xuyên âm giữa hai cổng vào $S_{21}/S_{12}$). Khi tắt cờ này, kết quả chỉ báo phổ công suất flux `T` và không suy ra pha hay S-parameter.
- **Ansys Lumerical 2024 R1** (`FDTD` và `MODE`) qua **PyLumerical** (`ansys-lumerical-core`) với cơ chế fallback sang `lumapi.py` gốc.

Hệ thống cung cấp **FastAPI REST API + Hàng đợi Job cô lập bằng Subprocess** sẵn sàng nhận yêu cầu JSON từ hệ thống **Agentic RAG trên MacBook** thông qua mạng riêng ảo **Tailscale**.

> **Tài liệu tích hợp MacBook (`Purple9fall/rag-system`):**
> - Hướng dẫn gọi **MIT Meep + MPB** (khuyên dùng, chạy ngay không cần license): **[docs/MEEP_MAC_SETUP_GUIDE.md](docs/MEEP_MAC_SETUP_GUIDE.md)**
> - Hướng dẫn đồng bộ chung với `rag-system`: **[docs/RAG_SYSTEM_SYNC_GUIDE.md](docs/RAG_SYSTEM_SYNC_GUIDE.md)**

---

## Mục lục

1. [Kiến trúc hệ thống](#1-kiến-trúc-hệ-thống)
2. [Yêu cầu hệ thống & Cài đặt](#2-yêu-cầu-hệ-thống--cài-đặt)
3. [Cấu hình biến môi trường (`.env`)](#3-cấu-hình-biến-môi-trường-env)
4. [Vận hành Server luôn sẵn sàng (Always-Ready trên Windows)](#4-vận-hành-server-luôn-sẵn-sàng-always-ready-trên-windows)
5. [Đặc tả REST API cho MacBook RAG Client](#5-đặc-tả-rest-api-cho-macbook-rag-client)
6. [Kết nối từ MacBook (Agentic RAG / LlamaIndex)](#6-kết-nối-từ-macbook-agentic-rag--llamaindex)
7. [Kiểm thử và Chẩn đoán](#7-kiểm-thử-và-chẩn-đoán)
8. [Xử lý sự cố thường gặp (Troubleshooting)](#8-xử-lý-sự-cố-thường-gặp-troubleshooting)

---

## 1. Kiến trúc hệ thống

### 1.1. Sơ đồ luồng tổng thể (MacBook $\leftrightarrow$ Tailscale $\leftrightarrow$ Windows Lumerical)

```mermaid
flowchart LR
    subgraph Mac["MacBook (Agentic RAG)"]
        Agent["LLM Agent + RAG<br/>(LlamaIndex / Qdrant)"] --> Client["eda_automation.client.RemoteEDAClient<br/>(httpx + Bearer Token)"]
    end

    Client <-->|"HTTP JSON qua Tailscale<br/>(100.x.y.z:8000)"| API

    subgraph Win["Windows Workstation (lumerical-automation)"]
        API["FastAPI Server<br/>(api/app.py + auth.py)"]
        Health["core/health.py<br/>(Kiểm tra v241 + License TCP 1055)"]
        Queue["JobManager & JobStore<br/>(artifacts/jobs/<job_id>/)"]
        Worker["Subprocess Worker Cô Lập<br/>(jobs/worker_entry.py + psutil kill tree)"]
        Workflows["workflows/<br/>(silicon_waveguide / mode_waveguide / template_script)"]
        Solver["solvers/lumerical/<br/>(loader.py + session.py, hide=True)"]
        Lum["Ansys Lumerical 2024 R1<br/>(fdtd-solutions.exe / mode-solutions.exe)"]

        API --> Health
        API --> Queue
        Queue --> Worker
        Worker --> Workflows
        Workflows --> Solver
        Solver --> Lum
    end
```

### 1.2. Cấu trúc thư mục

```text
lumerical-automation/
├── src/eda_automation/
│   ├── core/
│   │   ├── config.py                # Đọc cấu hình .env + OS Env (Lumerical + API + Job + License)
│   │   ├── exceptions.py            # Phân cấp ngoại lệ chuẩn (Config, Install, Import, Session, Workflow, Job)
│   │   └── health.py                # Kiểm tra sẵn sàng hệ thống & kết nối TCP cổng license 1055
│   ├── solvers/lumerical/
│   │   ├── loader.py                # Xác thực v241, thiết lập LUMERICAL_HOME/PATH/DLL, nạp PyLumerical/native
│   │   └── session.py               # Context Manager cho phiên FDTD / MODE (tự động đóng, không rò rỉ CAD)
│   ├── workflows/
│   │   ├── silicon_waveguide.py     # Workflow FDTD dựng ống dẫn sóng Silicon SOI (+ tùy chọn chạy FDTD)
│   │   ├── mode_waveguide.py        # Workflow MODE FDE tính mode dẫn sóng (trích xuất n_eff & TE fraction)
│   │   ├── template_script.py       # Workflow nạp file mẫu từ templates/ + bơm biến putv + chạy LSF
│   │   └── registry.py              # Sổ đăng ký workflow & xuất JSON Schema cho LLM Tool Calling
│   ├── jobs/
│   │   ├── models.py                # JobStatus, JobRecord, ArtifactInfo
│   │   ├── store.py                 # Lưu trạng thái nguyên tử (atomic JSON) tại artifacts/jobs/<job_id>/
│   │   ├── worker_entry.py          # Điểm chạy tiến trình con cô lập cho từng job
│   │   └── manager.py               # Hàng đợi giới hạn đồng thời + timeout cứng + dọn cây tiến trình (psutil)
│   ├── api/
│   │   ├── schemas.py               # Pydantic schema Request/Response
│   │   ├── auth.py                  # Xác thực Bearer Token / X-API-Key (constant-time)
│   │   └── app.py                   # Ứng dụng FastAPI & vòng đời tự bật/tắt JobManager
│   └── client/
│       └── remote.py                # HTTP Client độc lập (chỉ cần httpx, chạy mượt trên macOS)
├── scripts/
│   ├── check_environment.py         # Kiểm tra Python, bộ cài v241 và trạng thái nạp API
│   ├── test_connection.py           # Kiểm tra mở phiên FDTD (visible & hidden) + IPC
│   ├── test_waveguide.py            # Smoke test dựng ống dẫn sóng Silicon -> artifacts/waveguide.fsp
│   ├── run_server.py                # Khởi chạy uvicorn (hỗ trợ --host tailscale tự dò IP 100.x.y.z)
│   ├── windows/
│   │   ├── start_server.ps1         # Script khởi động server chạy ngầm và ghi logs/server.log
│   │   ├── register_autostart.ps1   # Đăng ký Windows Scheduled Task tự chạy & tự khôi phục
│   │   ├── unregister_autostart.ps1 # Gỡ bỏ Scheduled Task
│   │   └── check_service_status.ps1 # Bảng kiểm tra nhanh: License 1055, Tailscale, Task, /health
│   └── macos/
│       └── rag_tool_example.py      # Mã mẫu gắn tool vào Agentic RAG / LlamaIndex trên MacBook
├── tests/
│   ├── test_config_and_loader.py    # Unit test cấu hình và phân giải thư mục v241
│   ├── test_jobs_and_workflows.py   # Test JobStore, subprocess worker, timeout kill và workflow schema
│   └── test_api.py                  # Integration test toàn bộ endpoint FastAPI (auth, submit, poll, download, cancel)
├── templates/                       # File mẫu mô phỏng (.fsp, .lms) được Git quản lý
├── artifacts/                       # Kết quả mô phỏng & workspaces của từng job (Git bỏ qua)
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

---

## 2. Yêu cầu hệ thống & Cài đặt

- **Windows Workstation**: Windows 10/11 64-bit, Ansys Lumerical **2024 R1 (`v241`)**, Python 64-bit $\ge 3.10$, **Tailscale**.
- **MacBook Client**: Python $\ge 3.10$ + `httpx` (không cần cài Lumerical trên MacBook).

### Cài đặt trên Windows (dùng `.venv` sẵn có)

```powershell
cd D:\22DT3\AI-Projects\lumerical-automation

# Đăng ký gói ở chế độ editable vào .venv
D:\22DT3\AI-Projects\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

*(Nếu cài trên môi trường mới tinh chưa có thư viện, chạy `python -m pip install -e .`.)*

---

## 3. Cấu hình biến môi trường (`.env`)

Sao chép `.env.example` thành `.env`:

```powershell
Copy-Item .env.example .env
```

| Biến môi trường | Mặc định / Ví dụ | Mô tả |
| :--- | :--- | :--- |
| `LUMERICAL_HOME` | `"D:\Program Files\Lumerical\v241"` | Thư mục phiên bản Lumerical 2024 R1 (hoặc thư mục cha). |
| `LUMERICAL_BACKEND` | `pylumerical` | `pylumerical` (ưu tiên), `native` (`lumapi.py` gốc), hoặc `auto`. |
| `LUMERICAL_HIDE_GUI` | `true` | `true` = chạy ngầm không cửa sổ (khuyên dùng cho server), `false` = hiện GUI. |
| `EDA_ARTIFACTS_DIR` | `artifacts` | Thư mục lưu kết quả và không gian làm việc từng job (`artifacts/jobs/<id>/`). |
| `EDA_API_HOST` | `127.0.0.1` | Địa chỉ bind FastAPI (`tailscale` để tự dò IP `100.x.y.z`, hoặc IP cụ thể). |
| `EDA_API_PORT` | `8000` | Cổng TCP của FastAPI server. |
| `EDA_API_TOKEN` | *(bắt buộc đặt khi mở Tailscale)* | Chuỗi bí mật xác thực `Authorization: Bearer <token>` hoặc `X-API-Key`. |
| `EDA_JOB_TIMEOUT_SECONDS` | `1800` | Giới hạn thời gian cứng mỗi job (giây); quá hạn tự hủy cây tiến trình solver. |
| `EDA_MAX_CONCURRENT_JOBS` | `1` | Số tiến trình Lumerical chạy song song tối đa (khớp số ghế license). |

---

## 4. Vận hành Server luôn sẵn sàng (Always-Ready trên Windows)

### Bước 1: Đảm bảo License Manager và Tailscale tự chạy cùng Windows
1. Mở `services.msc` $\rightarrow$ **ANSYS, Inc. License Manager** $\rightarrow$ đặt *Startup type* = **Automatic (Delayed Start)** và bấm **Start**.
2. Đảm bảo **Tailscale** đang kết nối (`tailscale ip -4` trả về địa chỉ `100.x.y.z`).
3. Đặt chuỗi bí mật `EDA_API_TOKEN` trong `.env`.

### Bước 2: Chạy thử thủ công (Foreground)

```powershell
cd D:\22DT3\AI-Projects\lumerical-automation

# Chạy cục bộ để test trên chính máy Windows
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\run_server.py --host 127.0.0.1 --port 8000

# Hoặc bind trực tiếp vào IP Tailscale cho MacBook kết nối
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\run_server.py --host tailscale --port 8000
```

### Bước 3: Đăng ký tự khởi động 24/7 bằng Windows Scheduled Task

```powershell
# Đăng ký task tự khởi chạy khi đăng nhập Windows và tự restart nếu crash
.\scripts\windows\register_autostart.ps1 -BindHost tailscale -Port 8000

# Khởi động ngay lập tức
Start-ScheduledTask -TaskName LumericalAutomationServer

# Kiểm tra tổng thể (License 1055, Tailscale IP, Scheduled Task, GET /health)
.\scripts\windows\check_service_status.ps1
```

Khi cần gỡ bỏ:
```powershell
.\scripts\windows\unregister_autostart.ps1
```

---

## 5. Đặc tả REST API cho MacBook RAG Client

| Method | Endpoint | Xác thực | Chức năng |
| :--- | :--- | :---: | :--- |
| `GET` | `/health` | Không | Kiểm tra server sống, trạng thái bộ cài `v241`, **kiểm tra TCP cổng license `1055`**, và số job đang chạy/chờ. |
| `GET` | `/api/v1/workflows` | Bearer / API-Key | Liệt kê danh sách workflow và **JSON Schema tham số** để LLM Agent tự hiểu cách gọi. |
| `POST` | `/api/v1/jobs` | Bearer / API-Key | Nhận JSON mô phỏng, kiểm tra hợp lệ bằng Pydantic, tạo `job_id` và đẩy vào hàng đợi (`202 Accepted`). |
| `GET` | `/api/v1/jobs` | Bearer / API-Key | Danh sách các job gần nhất (hỗ trợ lọc `?status=succeeded&limit=20`). |
| `GET` | `/api/v1/jobs/{job_id}` | Bearer / API-Key | Trạng thái (`queued`/`running`/`succeeded`/`failed`/`cancelled`), kết quả JSON và danh sách artifact. |
| `POST` | `/api/v1/jobs/{job_id}/cancel` | Bearer / API-Key | Hủy job đang chờ hoặc tiêu diệt sạch cây tiến trình solver đang chạy. |
| `GET` | `/api/v1/jobs/{job_id}/logs` | Bearer / API-Key | Đọc log thực thi (`worker.log`) của subprocess Lumerical. |
| `GET` | `/api/v1/jobs/{job_id}/artifacts/{filename}` | Bearer / API-Key | Tải tệp kết quả (`.fsp`, `.lms`, ...) về MacBook. |

### Ví dụ payload JSON gửi từ MacBook (`POST /api/v1/jobs`)

```json
{
  "workflow": "silicon_waveguide",
  "hide_gui": true,
  "params": {
    "length_um": 10.0,
    "width_nm": 500.0,
    "height_nm": 220.0,
    "material": "Si (Silicon) - Palik",
    "add_substrate": true,
    "output_filename": "waveguide.fsp"
  }
}
```

---

## 6. Kết nối từ MacBook (Agentic RAG / LlamaIndex)

> Xem hướng dẫn đồng bộ chi tiết từng file với kho **[Purple9fall/rag-system](https://github.com/Purple9fall/rag-system)** (cấu hình `.env`, tích hợp `src/rag/config.py`, `src/rag/integrations/`, `scripts/run_solver.py`, `scripts/chat.py`, và `src/rag/api/main.py`) tại: **[docs/RAG_SYSTEM_SYNC_GUIDE.md](docs/RAG_SYSTEM_SYNC_GUIDE.md)**.

Chỉ cần sao chép `src/eda_automation/client/remote.py` (hoặc cài `pip install httpx`) sang dự án `rag-system` trên MacBook và xem ví dụ đầy đủ tại [scripts/macos/rag_tool_example.py](scripts/macos/rag_tool_example.py):

```python
from eda_automation.client import RemoteEDAClient

with RemoteEDAClient(
    "http://100.x.y.z:8000",
    api_token="chuoi-bi-mat-cua-ban",
) as client:
    print(client.health())
    job = client.run_workflow(
        "silicon_waveguide",
        params={"length_um": 10.0, "width_nm": 500.0, "height_nm": 220.0},
    )
    print(job["status"], job["result"])
    if job["status"] == "succeeded":
        client.download_artifact(job["job_id"], "waveguide.fsp", "./downloads")
```

---

## 7. Kiểm thử và Chẩn đoán

```powershell
cd D:\22DT3\AI-Projects\lumerical-automation

# 1. Toàn bộ bộ kiểm thử tự động (Config, Loader, JobManager subprocess, Timeout, FastAPI endpoints)
D:\22DT3\AI-Projects\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 2. Kiểm tra môi trường Python + Lumerical v241 + nạp PyLumerical (không tốn license)
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\check_environment.py

# 3. Kiểm tra kết nối phiên FDTD thực (yêu cầu Ansys License Manager đang chạy)
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\test_connection.py --mode hidden

# 4. Smoke test tạo ống dẫn sóng Silicon (yêu cầu Ansys License Manager đang chạy)
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\test_waveguide.py --hide
```

---

## 8. Xử lý sự cố thường gặp (Troubleshooting)

- **`GET /health` báo `ready_for_simulation: false` và cảnh báo cổng `127.0.0.1:1055`**: Dịch vụ **ANSYS, Inc. License Manager** đang tắt. Bật lại trong *Ansys License Management Center* hoặc `services.msc`.
- **Lỗi `Session not found` khi chạy `test_connection.py` / job solver**: Tương tự trên — kiểm tra license server tại `ANSYSLMD_LICENSE_FILE=1055@localhost` và xác nhận Windows Firewall không chặn loopback TCP.
- **MacBook không gọi được `http://100.x.y.z:8000/health`**: Kiểm tra hai máy cùng đăng nhập một Tailnet, chạy `scripts\run_server.py --host tailscale`, và mở Windows Defender Firewall Inbound cho TCP port `8000` trên interface Tailscale.
- **Lỗi `ansys-api-lumerical 0.2.0` không tìm thấy `fdtd-solutions.exe` trên Windows**: `loader.py` đã tự động chèn `<LUMERICAL_HOME>\bin` vào `PATH` và `os.add_dll_directory()` trước khi import — luôn khởi tạo phiên qua `eda_automation.solvers.lumerical`.
