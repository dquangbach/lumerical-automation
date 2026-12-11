# Báo cáo Triển khai Hệ thống `lumerical-automation` (Giai đoạn 1 + Giai đoạn 2)

- **Ngày lập báo cáo:** 10/12/2026
- **Kho mã nguồn:** `D:\22DT3\AI-Projects\lumerical-automation` (gói Python `eda-automation` phiên bản `0.2.0`)
- **Môi trường thực thi:** Windows 64-bit, Python `3.10.11` (`D:\22DT3\AI-Projects\.venv`), Ansys Lumerical `2024 R1` (`D:\Program Files\Lumerical\v241`), PyLumerical `0.4.0`, FastAPI `0.162.5`, Uvicorn `0.54.0`, Pydantic `2.14.4`
- **Lưu ý Git:** Thư mục `report/` chứa báo cáo này đã được thêm vào `.gitignore` nên **không bị đẩy lên GitHub**.

---

## 1. Tóm tắt Mục tiêu Đã Hoàn thành

Toàn bộ kiến trúc để máy Windows **luôn sẵn sàng chạy solver Ansys Lumerical** mỗi khi hệ thống **Agentic RAG trên MacBook** gửi yêu cầu JSON qua **Tailscale** đã được hoàn thiện, bao gồm:

1. **Tầng lõi tích hợp Ansys Lumerical 2024 R1 (`core/` & `solvers/lumerical/`)**:
   - Đọc cấu hình linh hoạt từ biến môi trường và `.env` (giữ nguyên dấu `\` trên Windows, OS env luôn ghi đè `.env`).
   - Tự xác thực thư mục `v241`, thiết lập `LUMERICAL_HOME`, `PATH`, và `os.add_dll_directory()` trước khi `import ansys.lumerical.core as lumapi` (khắc phục triệt để lỗi ghép `"/bin"` thành `D:/bin` của `ansys-api-lumerical 0.2.0`).
   - Hỗ trợ 3 chế độ backend: `pylumerical` (mặc định), `native` (`lumapi.py` gốc của `v241`), và `auto` (tự dự phòng có log).
   - Context manager `fdtd_session` / `mode_session` / `LumericalSession` đóng tiến trình CAD chắc chắn, không để rò rỉ `fdtd-solutions.exe` / `mode-solutions.exe`.
2. **Tầng kiểm tra sẵn sàng hệ thống (`core/health.py`)**:
   - Kiểm tra nhanh (không tiêu tốn license): phiên bản Python 64-bit, bộ cài `v241`, `PyLumerical`, và mở kết nối TCP nhanh kiểm tra **Ansys License Manager (`127.0.0.1:1055`)**.
3. **Tầng Workflow mô phỏng chuẩn hóa (`workflows/`)**:
   - `silicon_waveguide` (`FDTD`): Dựng thanh ống dẫn sóng Silicon SOI (tùy chọn đế `SiO2`, miền FDTD 3D, chạy `run()`), kiểm tra ngược tham số hình học và lưu `.fsp`.
   - `mode_waveguide` (`MODE`): Dựng mặt cắt ống dẫn sóng 2D FDE, chạy `findmodes()` và trích xuất bảng chỉ số khúc xạ hiệu dụng $n_{\text{eff}}$ (phần thực/ảo) cùng tỉ lệ phân cực TE.
   - `template_script` (`FDTD` / `MODE`): Nạp tệp mẫu trong `templates/` (có chống path traversal `..`), truyền biến `putv()`, thực thi mã `.lsf`, và trả về biến kết quả `getv()` dạng JSON (tự chuyển mảng NumPy sang list/float).
   - Sổ đăng ký `WORKFLOW_REGISTRY` tự xuất **JSON Schema** qua `GET /api/v1/workflows` để LLM Agent trên MacBook tự nhận diện tham số gọi tool.
4. **Tầng Hàng đợi Job & Worker Subprocess cô lập (`jobs/`)**:
   - Lưu trạng thái nguyên tử (*atomic write* `status.json.tmp` $\rightarrow$ `status.json`) tại `artifacts/jobs/<job_id>/` (cô lập tuyệt đối từng lần chạy).
   - Mỗi job chạy trong **1 tiến trình con độc lập (`python -m eda_automation.jobs.worker_entry <job_dir>`)**, giới hạn đồng thời mặc định `EDA_MAX_CONCURRENT_JOBS=1` để khớp số ghế license và tránh rò rỉ RAM của Qt/Lumerical.
   - Có **timeout cứng** (`EDA_JOB_TIMEOUT_SECONDS`) và **hủy job tức thì** (`cancel_job`) bằng `psutil` tiêu diệt toàn bộ cây tiến trình (kể cả tiến trình con `fdtd-solutions.exe` / `fdtd-engine.exe`).
   - Tự phục hồi trạng thái (`ServerRestartError`) cho các job bị gián đoạn nếu máy Windows bất ngờ khởi động lại.
5. **Tầng FastAPI REST API + Xác thực (`api/`)**:
   - Đầy đủ 8 endpoint: `/health`, `/api/v1/workflows`, `POST/GET /api/v1/jobs`, `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/cancel`, `GET /api/v1/jobs/{id}/logs`, `GET /api/v1/jobs/{id}/artifacts/{filename}`.
   - Xác thực constant-time (`hmac.compare_digest`) qua `Authorization: Bearer <token>` hoặc `X-API-Key` khi đặt `EDA_API_TOKEN`.
   - Chặn tải nhầm tệp điều khiển nội bộ (`status.json`, `request.json`, `worker.log`) hoặc path traversal qua endpoint tải artifact.
6. **Tầng Vận hành Always-Ready trên Windows & Client cho MacBook (`scripts/windows/`, `client/`, `scripts/macos/`)**:
   - `scripts/run_server.py`: Hỗ trợ `--host tailscale` tự động dò IP Tailscale (`100.x.y.z`), mặc định ép `LUMERICAL_HIDE_GUI=true` và `workers=1`.
   - `scripts/windows/register_autostart.ps1` / `unregister_autostart.ps1` / `start_server.ps1` / `check_service_status.ps1`: Đăng ký **Windows Scheduled Task** chạy dưới tài khoản user hiện tại (tránh lỗi Session 0 của Qt/Lumerical), tự động khởi chạy khi đăng nhập và tự restart mỗi phút nếu gặp sự cố.
   - `src/eda_automation/client/remote.py` (`RemoteEDAClient`) + `scripts/macos/rag_tool_example.py`: Client HTTP thuần `httpx` (không phụ thuộc Windows/Lumerical) kèm hàm bọc `LlamaIndex FunctionTool` sẵn sàng copy sang `rag-system` trên MacBook.

---

## 2. Danh sách Đầy đủ Các File Trong Kho Mã Nguồn

| Nhóm | Đường dẫn | Vai trò |
| :--- | :--- | :--- |
| **Core** | `src/eda_automation/core/config.py` | Cấu hình `.env` + OS Env (Lumerical, API, Job, License port). |
| **Core** | `src/eda_automation/core/exceptions.py` | Hệ thống phân cấp ngoại lệ đầy đủ. |
| **Core** | `src/eda_automation/core/health.py` | Kiểm tra sức khỏe bộ cài `v241` + TCP cổng license `1055`. |
| **Solver** | `src/eda_automation/solvers/lumerical/loader.py` | Xác thực `v241`, nạp `PATH`/DLL, chọn backend `pylumerical`/`native`/`auto`. |
| **Solver** | `src/eda_automation/solvers/lumerical/session.py` | Context manager cho `FDTD` và `MODE`. |
| **Workflow** | `src/eda_automation/workflows/silicon_waveguide.py` | Workflow FDTD dựng ống dẫn sóng Silicon SOI. |
| **Workflow** | `src/eda_automation/workflows/mode_waveguide.py` | Workflow MODE FDE trích xuất `neff` và tỉ lệ TE. |
| **Workflow** | `src/eda_automation/workflows/template_script.py` | Workflow nạp khuôn mẫu từ `templates/` và chạy LSF. |
| **Workflow** | `src/eda_automation/workflows/registry.py` | Đăng ký workflow, xác thực Pydantic, xuất JSON Schema. |
| **Jobs** | `src/eda_automation/jobs/models.py` | Model `JobStatus`, `JobRecord`, `ArtifactInfo`. |
| **Jobs** | `src/eda_automation/jobs/store.py` | Lưu trữ atomic JSON, quét artifact, phục hồi sau crash. |
| **Jobs** | `src/eda_automation/jobs/worker_entry.py` | Entrypoint chạy subprocess cô lập cho từng job. |
| **Jobs** | `src/eda_automation/jobs/manager.py` | Hàng đợi nền, quản lý subprocess, timeout & kill tree (`psutil`). |
| **API** | `src/eda_automation/api/schemas.py` | Schema Request/Response cho FastAPI. |
| **API** | `src/eda_automation/api/auth.py` | Middleware xác thực Bearer Token / `X-API-Key`. |
| **API** | `src/eda_automation/api/app.py` | Ứng dụng FastAPI & vòng đời `lifespan`. |
| **Client** | `src/eda_automation/client/remote.py` | `RemoteEDAClient` cho MacBook (`httpx` thuần). |
| **Scripts** | `scripts/run_server.py` | Khởi chạy `uvicorn` (hỗ trợ `--host tailscale`). |
| **Scripts** | `scripts/check_environment.py`, `test_connection.py`, `test_waveguide.py` | Bộ script chẩn đoán và smoke test Lumerical. |
| **Windows** | `scripts/windows/start_server.ps1`, `register_autostart.ps1`, `unregister_autostart.ps1`, `check_service_status.ps1` | Bộ script PowerShell chạy nền 24/7 và theo dõi dịch vụ. |
| **macOS** | `scripts/macos/rag_tool_example.py` | Mẫu tích hợp `RemoteEDAClient` & LlamaIndex Tool cho MacBook. |
| **Tests** | `tests/test_config_and_loader.py`, `test_jobs_and_workflows.py`, `test_api.py` | Bộ 12 bài kiểm thử đơn vị và tích hợp tự động. |
| **Repo** | `pyproject.toml`, `.env.example`, `.gitignore`, `README.md` | Đóng gói, mẫu cấu hình, quy tắc Git (loại trừ `report/`, `.env`, `logs/`, `artifacts/*`), tài liệu tiếng Việt. |

---

## 3. Kết quả Kiểm thử Thực tế

| Hạng mục kiểm thử | Kết quả | Chi tiết thực thi |
| :--- | :---: | :--- |
| Editable install (`pip install --no-build-isolation --no-deps -e .`) | **PASS** | Đã cập nhật `eda-automation 0.2.0` trỏ đúng vào `D:\22DT3\AI-Projects\lumerical-automation`. |
| `tests/test_config_and_loader.py` (5 test) | **PASS** | Xác nhận đọc `.env` giữ dấu `\`, độ ưu tiên OS env, tự dò thư mục `v241`, báo lỗi khi thiếu file. |
| `tests/test_jobs_and_workflows.py` (6 test) | **PASS** | Xác nhận JSON Schema 3 workflow, chặn path traversal `../`, phục hồi crash, chạy subprocess thực tạo artifact, ép hard timeout (`JobTimeoutError`), và hủy job đang chạy (`CANCELLED`). |
| `tests/test_api.py` (1 test tích hợp toàn luồng) | **PASS** | Xác nhận `/health`, chặn `401` khi thiếu/sai token, hỗ trợ `Bearer` & `X-API-Key`, trả `400`/`422` khi payload sai, submit $\rightarrow$ poll $\rightarrow$ logs $\rightarrow$ download artifact, chặn tải `status.json`, và chạy vòng khép kín qua `RemoteEDAClient`. |
| Tổng `unittest discover -s tests -v` | **PASS (12/12)** | Toàn bộ 12/12 test hoàn thành trong `2.26s`, không còn cảnh báo deprecation từ mã nguồn dự án. |
| `scripts/check_environment.py` | **PASS** | Xác nhận Python 3.10.11 64-bit, `v241` đủ 4 thành phần (`lumapi.py`, `interopapi.dll`, `fdtd-solutions.exe`, `mode-solutions.exe`), `ansys-lumerical-core 0.4.0` nạp thành công. |
| Chạy thực tế `scripts/run_server.py` + gọi HTTP `GET /health` & `/api/v1/workflows` | **PASS** | Uvicorn khởi động sạch trên `127.0.0.1:8019`, trả `200 OK` đúng JSON sức khỏe và danh sách 3 workflow `['mode_waveguide', 'silicon_waveguide', 'template_script']`. |
| `scripts/test_waveguide.py --hide` (chạy trực tiếp Lumerical 2024 R1 trên host) | **BLOCKED (License)** | Thoát an toàn trong ~1s với lỗi `Session not found` vì dịch vụ **ANSYS, Inc. License Manager** (`lmgrd`/`ansyslmd`) hiện chưa bật trên máy Windows (theo yêu cầu không tự sửa cấu hình license). |

---

## 4. Checklist Vận hành Cho Bạn Trước Khi Gọi Từ MacBook

1. **Bật Ansys License Manager tự chạy cùng Windows:**
   - Mở **Ansys License Management Center** $\rightarrow$ bấm **Start** (hoặc `services.msc` $\rightarrow$ **ANSYS, Inc. License Manager** $\rightarrow$ đặt *Automatic (Delayed Start)* và bấm **Start**).
   - Kiểm chứng lại một lần:
     ```powershell
     D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\test_waveguide.py --hide
     ```
2. **Đặt khóa bảo mật API trong `.env` trên Windows:**
   - Thêm dòng `EDA_API_TOKEN=<chuỗi-bí-mật-dài>` và đặt `EDA_API_HOST=tailscale` trong `.env`.
3. **Đăng ký chạy nền Always-Ready trên Windows:**
   ```powershell
   cd D:\22DT3\AI-Projects\lumerical-automation
   .\scripts\windows\register_autostart.ps1 -BindHost tailscale -Port 8000
   Start-ScheduledTask -TaskName LumericalAutomationServer
   .\scripts\windows\check_service_status.ps1
   ```
4. **Mở Firewall cho Tailscale (nếu MacBook chưa gọi được cổng 8000):**
   - Trong PowerShell quyền Administrator:
     ```powershell
     New-NetFirewallRule -DisplayName "Lumerical EDA API (Tailscale)" -Direction Inbound -Protocol TCP -LocalPort 8000 -RemoteAddress 100.64.0.0/10 -Action Allow
     ```
5. **Kiểm tra từ MacBook:**
   ```bash
   curl http://<tailscale-ip-cua-windows>:8000/health
   ```
   Sau đó dùng `src/eda_automation/client/remote.py` và mẫu trong `scripts/macos/rag_tool_example.py` để gắn vào `rag-system`.
