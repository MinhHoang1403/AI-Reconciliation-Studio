# CLAUDE.md — AI Reconciliation Studio

Đọc trước mọi nhiệm vụ, theo thứ tự:

@RULES.md
@docs/ARCHITECTURE.md
@docs/PLAN.md
@docs/DECISIONS.md

Trả lời và báo cáo cho Owner bằng tiếng Việt.

## Trạng thái (03/12/2026)

Giai đoạn 0–7 đã xong (khung; đọc dữ liệu; ánh xạ cột có Gemini, Langfuse; chuẩn hóa, làm sạch; đối soát 1:1, kiểm chứng, ngoại lệ, nhật ký kiểm toán; tách mã, khớp nhóm, ca mơ hồ, chuỗi ba bên, chờ tiền về; AI Assistant; báo cáo KPI, biểu đồ, XLSX/CSV, nhận xét AI có kiểm số). Việc làm thêm sau đó và **việc còn mở** ở `docs/PLAN.md`. Kiểm gần nhất 03/12/2026: pytest 236, E2E 36 đạt (2 bỏ qua có chủ đích), 3/3 healthy; AI Assistant 10/10 (30/11/2026). Khóa Gemini gói miễn phí giới hạn 500 yêu cầu/ngày (mỗi lượt đo 10 câu khoảng 50 yêu cầu, chưa kể các lần gợi ý ánh xạ khi tải tệp mẫu), làm mới lúc nửa đêm giờ Thái Bình Dương, tức **15:00 giờ Việt Nam**. Đo lại Assistant: `uv run --locked python tools/evaluate_assistant.py` (10 câu, tốn phí, app phải đang chạy; mốc ≥ 9/10).

**Phiên làm việc** (27/11/2026): mọi API dữ liệu làm việc trong phiên gửi kèm header `X-Workspace-Id` (không gửi thì dùng phiên tạo sớm nhất, nên công cụ dòng lệnh dùng "Phiên làm việc 1"). Các bài E2E tải tệp (`data`, `recon`, `chain`) chạy trong một phiên trống riêng tạo bởi `frontend/e2e/fresh-workspace.ts` và xóa khi xong; bài mới cần dữ liệu riêng thì import `test` từ tệp này. Dữ liệu mới phải gắn `workspace_id`; danh sách mới phải lọc theo `workspaces.current_id`; đối tượng mở theo mã đi qua `workspaces.owned`.

Đáp án đối soát nằm trong `tests/fixtures/sales/dap-an.csv`: 4 quan hệ × 2 kỳ (kỳ 2 có hậu tố ` (kỳ 2)`); `tests/test_reconciliation.py` (cặp 1:1) và `tests/test_phase5.py` (chuỗi, nhóm, mơ hồ, chờ tiền về) đo trên đó. Tệp kỳ 2 có hậu tố `-ky-2`.

Bộ **kiểm mù** đối soát (`tests/fixtures/blind/`, sinh bằng `tools/make_blind_fixtures.py`, đo ở `tests/test_blind.py`): thiết kế độc lập với bộ mẫu; **không chỉnh quy tắc engine theo bộ này**. Lần đo đầu: precision 100%, recall 96,65%; sau bản sửa 03/12/2026 (chuẩn hóa mã, không chỉnh theo bộ này): recall 97,91%; sau bản sửa tách tên người chuyển (03/12/2026): recall 98,33%.

Bộ **thực tế** (`tests/fixtures/thuc-te/`, sinh bằng `uv run --locked python tools/make_realistic_fixtures.py`, đáp án `dap-an.csv`, đo ở `tests/test_realistic.py`): tệp xuất kiểu thật (bảng đơn hai kênh, ví Windows-1258, đối soát sàn theo phiên, sao kê tiêu đề hai tầng, dòng tổng, hoàn tiền, chuyển bù). Hoàn tiền và chuyển bù cố ý **không** tự ghép: hiện ở "Cần xử lý" để người dùng quyết; bài đo chỉ tính recall trên phần engine phải tự ghép. Đo trên biến thể chưa thấy: `--seed N --out <thư mục>` (mặc định ra đúng bộ đã commit, giống hệt từng byte).

Lỗi cài sẵn cho bước làm sạch: `tests/fixtures/sales/loi-cai-san.csv` (dòng 222–230 của tệp đơn hàng cửa hàng). E2E gọi Gemini thật nên mỗi bài trong `data.spec.ts` được tối đa 120 giây.

Đo tốc độ trọn luồng ở 100.000 đơn: `uv run --locked python tools/measure_scale.py` (SQLite tạm, không đụng app, không tốn phí; khoảng 3 phút). Số đo trên PostgreSQL thật ghi ở `docs/DECISIONS.md` 25/11/2026.

**Cấu hình nghiệp vụ** nằm ở `config/` (xem `config/README.md`): cột chuẩn, tên cột thay thế, loại bảng, từ điển (`domains/sales/`), ngưỡng ánh xạ và đối soát, bật/tắt/đổi thứ tự các vòng khớp (`rules/`), prompt (`prompts/*.md`) và khuôn JSON trả lời của Gemini (`schemas/`). Code Python chỉ đọc (`backend/studio/config_files.py`, kiểm bằng pydantic, sai thì backend không khởi động và báo đúng tệp, đúng khóa). Thư mục được gắn chỉ đọc vào container; sửa xong `docker compose restart backend`. Không viết lại hằng số nghiệp vụ trong `.py`. Mỗi vòng khớp là một tệp trong `backend/studio/matching_rounds/`. Nhật ký từng lần gọi Gemini xem trên Langfuse (và bảng `ai_calls`).

Đo độ chính xác ánh xạ: `uv run --locked python tools/evaluate_mapping.py` (chỉ quy tắc, miễn phí); thêm `--with-ai` để gọi Gemini thật (tốn phí, cần nạp khóa từ `.env` vào biến môi trường). Langfuse tự host ở <http://127.0.0.1:3000> là bộ **dùng chung cho mọi dự án** trên máy, đặt ngoài repo ở `C:\Langfuse` (hướng dẫn trong `C:\Langfuse\README.md`; bộ container `langfuse`); khóa API của project nằm trong `.env` của dự án. Máy ảo Docker (WSL) được 10 GB RAM qua `C:\Users\admin\.wslconfig`: mức mặc định 50% RAM từng làm Docker treo khi mọi bộ container cùng tự bật.

Bộ dữ liệu thử lớn cho Owner (7.000–10.000 đơn, có đáp án): `uv run --locked python tools/make_test_sets.py` → `du-lieu-thu/` (Git bỏ qua).

Bộ dữ liệu mẫu có đáp án ở `tests/fixtures/sales/`, sinh lại bằng `uv run --locked python tools/make_sales_fixtures.py` (kết quả luôn giống hệt).

## Tra cứu code và bộ nhớ phiên (trước khi đọc file)

Hai công cụ chạy hoàn toàn trên máy, miễn phí (thay Graphify Cloud):

- **Graph code — Graphify bản mã nguồn mở** (MCP `graphify` trong `.mcp.json`, đọc `graphify-out/graph.json`). Code được đọc bằng tree-sitter, không gọi LLM. Dựng lại sau khi sửa code: `powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\code-graph.ps1`. Xem graph trực quan: <http://127.0.0.1:3114/graph.html>.
- **Bộ nhớ phiên — agentmemory** (plugin Claude Code phạm vi local, máy chủ Docker ở `C:\Work\agentmemory`, bộ container `agentmemory`). Hooks tự ghi lại các phiên làm việc; tìm lại quyết định, lỗi đã sửa của phiên trước bằng công cụ MCP của agentmemory. Trang xem: <http://127.0.0.1:3113> (tự mở khóa qua proxy `viewer-proxy`; tab Graph có graph code do `tools/code-graph.ps1` nhập vào). REST ở 3111 vẫn cần khóa trong `C:\Work\agentmemory\.env`. Chỉ tìm theo từ khóa và embedding local, không gọi LLM trả phí.
- Cấu hình riêng của máy (không thuộc repo): `C:\Work\agentmemory\docker-compose.override.yml` (proxy 3113, trang graph 3114, gắn `graphify-out` chỉ đọc) và `.claude/settings.local.json` (plugin agentmemory, `MCP_TIMEOUT` 60 giây).

**Quy trình agentmemory (bắt buộc, Owner yêu cầu 23/11/2026):**
1. **Đầu mỗi việc:** `memory_smart_search` / `memory_recall` (project `ai-reconciliation-studio`) về chủ đề sắp làm, trước khi đọc file hay tài liệu dài.
2. **Trong khi làm:** chốt một quyết định, sửa xong một lỗi khó, phát hiện một bẫy → `memory_save` ngay (type `architecture`/`bug`/`workflow`/`fact`, kèm `files`).
3. **Bị Owner sửa cách làm:** `memory_lesson_save`.
4. **Làm xong một việc (trước khi báo cáo):** `memory_save` tóm tắt việc đã làm, commit, kết quả kiểm thử và việc còn dở.
Không lưu khóa, mật khẩu hay dữ liệu khách hàng vào agentmemory.

Không đọc cả file hay cả thư mục để "nắm lại dự án"; tra trước, chỉ mở đúng đoạn code cần sửa:

| Cần biết | Công cụ MCP `graphify` |
| --- | --- |
| Hàm/lớp nằm ở đâu, chỗ nào làm việc X | `query_graph` |
| Chi tiết một hàm/lớp | `get_node` |
| Ai gọi / gọi ai, file nào dùng file nào | `get_neighbors` |
| Đường nối giữa hai phần | `shortest_path` |
| Các nút trung tâm, thống kê | `god_nodes`, `graph_stats` |
| Vì sao đã chọn X ở phiên trước, lỗi nào đã sửa | công cụ tìm kiếm của agentmemory |

Lưu ý:
- Graph ứng với lần chạy `tools/code-graph.ps1` gần nhất (kể cả code chưa commit). Vừa sửa nhiều thì chạy lại script hoặc tra bằng Grep/Read.
- Graph chỉ có code; `docs/` vẫn đọc trực tiếp.
- Graph không thấy cạnh nào chưa chắc là không có; kiểm lại bằng Grep trước khi xóa hay đổi tên.

## Lệnh kiểm

```powershell
uv run --locked ruff check backend tests tools
uv run --locked mypy backend tests tools
uv run --locked pytest -q          # gồm kiểm migration trên SQLite tạm và đo đọc 100.000 dòng
Push-Location frontend; npm run check; npm run lint; npm run build; Pop-Location
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\start.ps1   # build + chạy + kiểm 3/3 healthy + giữ 1 image :fallback + dọn image cũ (quay về: README.md)
Push-Location frontend; npm run test:e2e; Pop-Location                 # E2E trên 127.0.0.1:18180
```

## Giao diện

Dùng skill **impeccable** (bối cảnh ở `PRODUCT.md`, `DESIGN.md`, `.impeccable/`) và **ui-ux-pro-max**. Thế giới hình ảnh đã chốt: "Tờ tiền polymer" (`DESIGN.md`).

## Môi trường máy Owner

- Windows, dùng **Windows PowerShell 5.1** (`powershell`):
  - Tham số truyền cho lệnh native bị mất dấu nháy kép bên trong; chuỗi nhiều dòng (ví dụ commit message) nên ghi ra file rồi truyền đường dẫn.
  - File `.ps1` có tiếng Việt phải lưu UTF-8 **có BOM**.
  - Không dùng `2>$null` với lệnh native khi `$ErrorActionPreference = 'Stop'`; kiểm `$LASTEXITCODE`.
- Docker Desktop dùng chung với các dự án khác của Owner: không dùng `docker system prune`/`volume prune`, chỉ đụng tài nguyên của dự án này.
- Khóa Gemini ở `GEMINI_API_KEY` trong `.env` (không commit).
