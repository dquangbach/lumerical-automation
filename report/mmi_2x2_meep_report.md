# Báo cáo Chi tiết Tích hợp Mô phỏng MMI 2×2 Bằng MIT Meep (`meep_mmi_2x2`)

- **Ngày lập báo cáo:** 11/12/2026
- **Phạm vi cập nhật:**
  - Backend PC Windows/WSL2: `D:\22DT3\AI-Projects\lumerical-automation` (nhánh `main`)
  - Client MacBook Agentic RAG: `D:\22DT3\AI-Projects\rag-system` (nhánh `collection-improvement`)
- **Runtime thực tế đã kiểm chứng:** MIT Meep `1.36.0` + MPB `1.12.0` trong WSL2 Ubuntu (`/opt/meep-env/bin/python`), Python `3.10.11` 64-bit trên Windows.
- **Trạng thái Git:** Thư mục `report/` đã được **bỏ khỏi `.gitignore`** của `lumerical-automation` để theo dõi báo cáo trong Git. Workflow MMI 1×2 (`meep_mmi_coupler`) và toàn bộ dữ liệu mô phỏng trước đó được **giữ nguyên hoàn toàn**. Chưa thực hiện `git commit` hay `git push` ở cả hai kho.

---

## 1. Kiến trúc & Quy ước Vật lý của `meep_mmi_2x2`

### 1.1. Quy ước cổng và ánh xạ Bar / Cross
- **Input 1**: góc trên trái (`y = +input_offset_um`)
- **Input 2**: góc dưới trái (`y = -input_offset_um`)
- **Output 3**: góc trên phải (`y = +output_offset_um`)
- **Output 4**: góc dưới phải (`y = -output_offset_um`)
- **Ánh xạ Bar / Cross tường minh**:
  - Khi kích **Input 1** → **Output 3** là cổng **bar** (`T31`), **Output 4** là cổng **cross** (`T41`).
  - Khi kích **Input 2** → **Output 4** là cổng **bar** (`T42`), **Output 3** là cổng **cross** (`T32`).

### 1.2. Nguyên tắc chạy FDTD 2D
- Thực thi **hai phép kích độc lập**: chỉ kích Input 1 (sau khi chạy tham chiếu ống dẫn sóng thẳng tại `y = +input_offset_um`), rồi chỉ kích Input 2 (sau khi chạy tham chiếu ống dẫn sóng thẳng tại `y = -input_offset_um`).
- **Không** kích đồng thời hai input và **không** áp dụng đối xứng gương qua trục Y (`symmetries=[]`, dùng `eig_parity=mp.ODD_Z` cho phân cực `Ez` 2D).
- Mặt phẳng đo chuẩn hóa thống nhất tại `x = reference_plane_x_um` (`mmi_length_um / 2 + 0.45 * port_length_um` cho vùng đầu ra, khớp với vị trí đo tham chiếu ống dẫn sóng thẳng), bề rộng monitor đầu ra được giới hạn sao cho không chồng lấn qua trục `y = 0`.
- Điểm dò tắt trường `stop_when_fields_decayed` đặt đối xứng tại cổng bar tương ứng (`+output_offset_um` cho Input 1, `-output_offset_um` cho Input 2) với ngưỡng `1e-4` nhằm tránh sai lệch dừng sớm giữa hai lần chạy.

### 1.3. Ràng buộc Validation (Pydantic v2 — `MeepMMI2x2Params`)
- Chặn toàn bộ giá trị `NaN` / `Inf` (`ConfigDict(allow_inf_nan=False)`).
- Kiểm tra giới hạn vật lý/hình học:
  - `mmi_length_um` $\in [2.0, 300.0]$, `mmi_width_um` $\in [1.5, 40.0]$, `wg_width_nm` $\in [150.0, 4000.0]$.
  - `input_offset_um`, `output_offset_um` $\in [0.1, 18.0]$ và `port_length_um` $\in [2.0, 20.0]$.
  - Khoảng hở mép-tới-mép giữa Input 1 và Input 2 $\ge 0.1\ \mu\text{m}$ (`2 * input_offset_um - wg_width_um >= 0.1`), tương tự cho Output 3 và Output 4.
  - Toàn bộ bốn ống dẫn sóng vào/ra nằm gọn trong bề rộng vùng MMI (`offset + wg_width_um / 2 <= mmi_width_um / 2`).
  - Tương phản chiết suất `core_index > cladding_index`.
  - Dải bước sóng hợp lệ `wavelength_max_um > wavelength_min_um`, số điểm phổ `num_wavelengths` $\in [3, 101]$.
  - `resolution` $\in [8, 60]$ (px/µm), `pml_um` $\in [0.5, 3.0]$.
  - Tên file `plot_filename` (`.png`) và `json_filename` (`.json`) chống path traversal (cấm `/`, `\`, `..`).

### 1.4. Kết quả đầu ra (JSON & PNG)
- **`mmi_2x2_results.json`**:
  - `parameters`, `port_convention` (gồm `bar_cross_mapping`), `wavelengths_um`.
  - `spectra`: 4 phổ công suất chuẩn hóa `T31`, `T41`, `T32`, `T42`, kèm `total_input_1` và `total_input_2`.
  - `metrics_center`: tại bước sóng trung tâm cho cả `input_1` và `input_2` gồm `bar_port`, `cross_port`, `bar_transmission`, `cross_transmission`, `total_transmission`, `excess_loss_db`, `splitting_imbalance_db`, `bar_to_cross_ratio_db` (và `phase_diff_cross_minus_bar_rad`/`deg` chỉ khi bật `compute_transmission_matrix=True`).
  - `transmission_matrix_2x2` *(chỉ xuất khi `compute_transmission_matrix=True`)*: biên độ phức từ `get_eigenmode_coefficients` trên cùng mặt phẳng tham chiếu, sắp xếp theo `S[out, in] = [[S31, S32], [S41, S42]]`, ghi rõ `matrix_scope: "2x2_forward_transmission_only_not_full_4port_s_matrix"`. Khi `compute_transmission_matrix=False`, toàn bộ trường `transmission_matrix_2x2` và chênh lệch pha bị loại bỏ để chỉ báo cáo flux công suất `T`.
  - `solver_metadata`: phiên bản Meep, `model_dimension: "2D_FDTD_effective_index"`, `y_symmetry_applied: false`, `independent_excitations: ["input_1", "input_2"]`, bề rộng monitor và ghi chú `limitations`.
- **`mmi_2x2_results.png`** (3 khung):
  - Khung 1: hình học (đường viền chiết suất cyan) + phân bố trường `|Ez|` khi kích Input 1 (`In1 (ACTIVE)`, `Out3 (bar)`, `Out4 (cross)`).
  - Khung 2: hình học + phân bố trường `|Ez|` khi kích Input 2 (`In2 (ACTIVE)`, `Out4 (bar)`, `Out3 (cross)`).
  - Khung 3: đồ thị 4 phổ công suất chuẩn hóa `T31`, `T41`, `T32`, `T42` theo bước sóng.

---

## 2. Danh sách Đầy đủ Các Tệp Đã Sửa & Tạo Mới

### 2.1. Repository `lumerical-automation` (PC Windows/WSL2)

| Tệp | Trạng thái | Chi tiết thay đổi |
| :--- | :---: | :--- |
| `src/eda_automation/solvers/meep/engine.py` | Sửa (`+640 / -18`) | Guard `import meep`/`mpb` để hỗ trợ import test unit trên Windows `.venv`; bổ sung `_wrap_phase_rad`, `compute_mmi_2x2_port_metrics`, `_serialize_complex_entry`, `_build_mmi_2x2_geometry`, `_run_single_mmi_2x2_excitation`, `run_meep_mmi_2x2`; đăng ký `_DISPATCH["meep_mmi_2x2"]`; chỉnh `fontsize=10.5` và `bbox_inches="tight"` để không cắt tiêu đề PNG; giữ nguyên `run_meep_mmi_coupler` (1×2). |
| `src/eda_automation/workflows/meep_waveguide.py` | Sửa (`+207 / -4`) | Thêm `_validate_safe_filename`, schema Pydantic `MeepMMI2x2Params` với kiểm tra hình học/chiết suất/bước sóng/tên file, và hàm `run_meep_mmi_2x2_workflow`. |
| `src/eda_automation/workflows/registry.py` | Sửa (`+14`) | Đăng ký `"meep_mmi_2x2"` trong `WORKFLOW_REGISTRY` (tổng 7 workflow) để xuất hiện ở `GET /api/v1/workflows`. |
| `src/eda_automation/workflows/__init__.py` | Sửa (`+4`) | Export `MeepMMI2x2Params` và `run_meep_mmi_2x2_workflow`. |
| `src/eda_automation/api/app.py` | Sửa (`+3 / -1`) | Sửa lỗi serialize `ValidationError` của Pydantic v2: đổi `detail=exc.errors()` thành `detail=json.loads(exc.json())` để lỗi `@model_validator` trả HTTP `422` thay vì HTTP `500`. |
| `scripts/test_meep.py` | Sửa (`+38 / -8`) | Mở rộng smoke test thành 3 bước: `[1/3] meep_mode_waveguide`, `[2/3] meep_mmi_coupler` (1×2), `[3/3] meep_mmi_2x2` (kiểm tra cả `mmi_2x2_results.png` và `mmi_2x2_results.json`). |
| `tests/test_mmi_2x2.py` | **Tạo mới** | Bộ test chuyên biệt cho `meep_mmi_2x2`: validation hình học/vật lý, kiểm chứng 4 lần chạy độc lập (`Ref1`, `MMI-In1`, `Ref2`, `MMI-In2`) với `symmetries=[]`, mapping 4 cổng bất đối xứng + metric + chênh lệch pha `±90°`, chế độ chỉ đo flux (`compute_transmission_matrix=False`), và lan truyền lỗi `MeepSimulationError`. |
| `tests/test_api.py` | Sửa (`+68`) | Bổ sung `test_meep_mmi_2x2_api_artifact_download_and_solver_error`: xác nhận `meep_mmi_2x2` có trong `/api/v1/workflows`, HTTP `422` khi hình học không hợp lệ, submit → tải `mmi_2x2_results.json` & `.png`, và `status="failed"` khi solver lỗi. |
| `tests/test_jobs_and_workflows.py` | Sửa (`+1`) | Cập nhật danh sách workflow mong đợi lên 7 workflow (thêm `"meep_mmi_2x2"`). |
| `README.md` | Sửa (`+10 / -2`) | Bổ sung mô tả workflow `meep_mmi_2x2`, quy ước 4 cổng bar/cross, phạm vi ma trận truyền dẫn thuận 2×2 và giới hạn FDTD 2D chiết suất hiệu dụng. |
| `.gitignore` | Sửa (`-3`) | Bỏ dòng `report/` khỏi `.gitignore` để Git theo dõi thư mục báo cáo. |
| `report/mmi_2x2_meep_report.md` | **Tạo mới** | Báo cáo tổng hợp toàn bộ thay đổi, kết quả kiểm thử thực tế vs mock, và giới hạn mô hình (chính tệp này). |

### 2.2. Repository `rag-system` (Client phía MacBook)

| Tệp | Trạng thái | Chi tiết thay đổi |
| :--- | :---: | :--- |
| `src/rag/integrations/artifact_paths.py` | Sửa (`+1`) | Thêm `"meep_mmi_2x2": "meep-mmi-2x2"` vào `_WORKFLOW_LABELS` để lưu kết quả vào `YYYYMMDD-HHMMSS_meep-mmi-2x2_<short_id>/`. |
| `src/rag/integrations/meep_tools.py` | Sửa (`+87 / -4`) | Thêm hàm `run_meep_mmi_2x2(...)` hỗ trợ đầy đủ tham số hình học, chiết suất, phổ, resolution, PML, `compute_transmission_matrix`, tự tải JSON/PNG về thư mục local và ghi `job.json`; đăng ký tool `"meep_mmi_2x2"` trong `build_meep_llamaindex_tools()`. |
| `src/rag/integrations/__init__.py` | Sửa (`+2`) | Export `run_meep_mmi_2x2`. |
| `scripts/run_solver.py` | Sửa (`+44 / -1`) | Bổ sung lệnh con `meep-mmi-2x2` cùng toàn bộ cờ dòng lệnh (`--length-um`, `--width-um`, `--wg-width-nm`, `--input-offset-um`, `--output-offset-um`, `--port-length-um`, `--wl-min`, `--wl-max`, `--num-wavelengths`, `--core-index`, `--cladding-index`, `--resolution`, `--pml-um`, `--no-s-matrix`, `--no-download`). |
| `scripts/chat.py` | Sửa (`+21 / -2`) | Bổ sung lệnh chat `/sim-mmi-2x2` song song với `/sim-mmi` (1×2). |
| `src/rag/api/main.py` | Sửa (`+1`) | Thêm `"meep_mmi_2x2"` vào kiểu `Literal[...]` của `SimulateIn.workflow`. |
| `tests/test_artifact_paths.py` | Sửa (`+14`) | Bổ sung `test_local_artifact_dir_uses_meep_mmi_2x2_label`. |
| `tests/test_meep_tools.py` | Sửa (`+139 / -7`) | Mở rộng parametrize thêm `run_meep_mmi_2x2`; thêm test truyền đủ tham số + tải JSON/PNG, test solver fail không tải artifact, và test CLI `scripts/run_solver.py meep-mmi-2x2` (parse tham số và thoát mã lỗi `1` khi thất bại). |
| `README.md` | Sửa (`+11 / -3`) | Cập nhật hướng dẫn chạy `meep-mmi-2x2`, `/sim-mmi-2x2`, quy ước cổng bar/cross, phạm vi ma trận 2×2 và giới hạn FDTD 2D. |

---

## 3. Kết quả Kiểm thử: Thực tế (Live) vs. Mock

### 3.1. Kiểm thử thực tế trên MIT Meep (`meep-1.36.0`, WSL2 Ubuntu)

Đã chạy thành công **hai lần mô phỏng thực tế** với cấu hình:
`mmi_length_um=22.0`, `mmi_width_um=4.0`, `wg_width_nm=500.0`, `input_offset_um=0.7`, `output_offset_um=0.7`, `port_length_um=3.0`, `wavelength=1.50..1.60 um` (`7` điểm phổ), `core_index=2.85`, `cladding_index=1.444`, `resolution=20`, `pml_um=1.0`, `compute_transmission_matrix=True`:

1. **Chạy end-to-end qua HTTP API** (`rag-system`'s `run_meep_mmi_2x2()` $\rightarrow$ FastAPI server trên PC có Bearer Auth $\rightarrow$ `JobManager` subprocess $\rightarrow$ WSL2 MIT Meep `1.36.0`):
   - **Job ID:** `d80fa70f116a4989`, thời gian `42.61s`, trạng thái **`succeeded`**.
   - **Artifact tải về phía client:** thư mục `20261211-142749_meep-mmi-2x2_d80fa70f/` gồm `mmi_2x2_results.json` (`11,218 bytes`) và `mmi_2x2_results.png` (`895,265 bytes`).
2. **Chạy trực tiếp lại workflow sau khi tinh chỉnh layout đồ thị PNG** (`run_meep_mmi_2x2_workflow`):
   - Thời gian `53s`, `exit code 0`, kiểm tra trực quan PNG 3 khung xác nhận tiêu đề, nhãn cổng, viền chiết suất và 4 đường phổ hiển thị đầy đủ, không bị cắt chữ.

**Số liệu đo tại bước sóng trung tâm $\lambda_c = 1.54839\ \mu\text{m}$:**

| Lần kích độc lập | Cổng Bar (`T_bar`) | Cổng Cross (`T_cross`) | Tổng truyền qua (`T_tot`) | Excess Loss (dB) | Imbalance (dB) | $\Delta\phi_{\text{cross}-\text{bar}}$ (độ) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Input 1** (trên trái) | Output 3 (`T31 = 0.30791`) | Output 4 (`T41 = 0.17217`) | `0.48009` | `3.1868` | `2.5246` | `96.032°` |
| **Input 2** (dưới trái) | Output 4 (`T42 = 0.30791`) | Output 3 (`T32 = 0.17217`) | `0.48009` | `3.1868` | `2.5246` | `96.032°` |

**Khối truyền dẫn thuận 2×2 tại $\lambda_c = 1.54839\ \mu\text{m}$ (`reference_plane_x_um = 13.2`):**

- $S_{31} = S_{42} = 0.449198 + 0.004552j$ ($|S| = 0.449221$, $|S|^2 = 0.2018$, pha $= 0.581^\circ$)
- $S_{41} = S_{32} = -0.043159 + 0.372322j$ ($|S| = 0.374815$, $|S|^2 = 0.140486$, pha $= 96.612^\circ$)
- *Giải thích vật lý:* Ở mô hình 2D với `wg_width = 500 nm`, `n_core = 2.85`, `n_clad = 1.444`, ống dẫn sóng có tham số $V \approx 2.49 > \pi/2$ nên tồn tại mode dẫn bậc 2. Do đó công suất chiếu lên mode cơ bản `Ez` ($|S_{ij}|^2$) nhỏ hơn tổng flux Poynting ($T_{ij}$).

### 3.2. Kiểm thử tự động bằng Unit Test / Mock

| Bộ kiểm thử | Lệnh chạy | Kết quả | Thành phần kiểm thử bằng Mock / Fake |
| :--- | :--- | :---: | :--- |
| `lumerical-automation` (`unittest`) | `python -m unittest discover -s tests -v` | **PASS (`18/18`, `3.80s`)** | `test_mmi_2x2.py` dùng fake `meep` để kiểm chứng 4 lần chạy độc lập, `symmetries=[]`, mapping 4 cổng bất đối xứng, chế độ flux-only (`compute_transmission_matrix=False`), và lỗi `MeepSimulationError`. `test_api.py` dùng mock worker để kiểm chứng HTTP `422`, tải artifact và `status="failed"`. |
| `rag-system` (`pytest`) | `pytest tests/test_artifact_paths.py tests/test_meep_tools.py -v` | **PASS (`11/11`, `0.64s`)** | `test_meep_tools.py` dùng `FakeEDAClient` để kiểm chứng truyền đủ tham số `run_meep_mmi_2x2`, tải JSON/PNG, bỏ qua tải khi solver lỗi, và CLI `scripts/run_solver.py meep-mmi-2x2` trả mã thoát `1` khi thất bại. |

---

## 4. Giới hạn Mô hình & Khuyến cáo

1. **Mô hình FDTD 2D dùng chiết suất hiệu dụng**: chưa mô phỏng giới hạn trường theo phương Z trong 3D, không bao gồm độ nhám vách hay dung sai chế tạo.
2. **Chưa chứng nhận thiết kế đạt chuẩn**: tham số mặc định (`L = 22.0 um, W = 4.0 um`) chỉ nhằm minh họa và kiểm chứng pipeline (kết quả mẫu có `EL = 3.19 dB`, `Imb = 2.52 dB`). Không tuyên bố thiết kế đạt yêu cầu trước khi khảo sát hội tụ theo `resolution`/`pml_um`, tối ưu hình học và đối chiếu bằng mô phỏng 3D.
3. **Phạm vi `transmission_matrix_2x2`**: chỉ là ma trận truyền dẫn thuận 2×2 `[[S31, S32], [S41, S42]]` của mode cơ bản `Ez`, **không phải** toàn bộ ma trận S 4 cổng (không chứa hệ số phản xạ `S11..S44` hay ghép ngược `S12/S21`).

---

## 5. Lệnh Chạy Thủ công

### Trên PC Windows (`lumerical-automation`)
```powershell
# Chạy toàn bộ unit test
D:\22DT3\AI-Projects\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Chạy smoke test thực tế (MPB + MMI 1x2 + MMI 2x2)
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\test_meep.py

# Khởi động lại server FastAPI để nhận workflow meep_mmi_2x2
D:\22DT3\AI-Projects\.venv\Scripts\python.exe scripts\run_server.py --host tailscale
```

### Trên MacBook (`rag-system`)
```bash
# Chạy unit test client & artifact paths
pytest tests/test_artifact_paths.py tests/test_meep_tools.py -v

# Gọi mô phỏng MMI 2x2 qua Tailscale và tải JSON/PNG về thư mục local
python scripts/run_solver.py meep-mmi-2x2 \
  --length-um 22.0 --width-um 4.0 --wg-width-nm 500 \
  --input-offset-um 0.7 --output-offset-um 0.7 \
  --port-length-um 3.0 --wl-min 1.50 --wl-max 1.60 \
  --num-wavelengths 7 --resolution 20 --pml-um 1.0
```
