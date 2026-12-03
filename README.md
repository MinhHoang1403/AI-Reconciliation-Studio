# AI Reconciliation Studio

Hệ thống đối soát dữ liệu bán hàng kết hợp AI (bản demo): tải tệp đơn hàng, giao dịch cổng thanh
toán, sao kê ngân hàng → hệ thống tự đọc, ánh xạ cột, làm sạch, đối soát chuỗi ba bên, kiểm chứng
và lập báo cáo; người dùng trò chuyện với AI Assistant để hỏi và xử lý ngoại lệ.

Nguyên tắc chính: **AI gợi ý, code quyết định**. Mọi con số và cặp ghép do code tính, chạy lại ra
đúng kết quả cũ, truy ngược được về dòng gốc; Gemini chỉ đoán nghĩa cột, hiểu câu chat và giải thích.

## Tài liệu

| Tệp | Nội dung |
| --- | --- |
| [RULES.md](RULES.md) | Quy tắc làm việc (bắt buộc đọc trước mỗi việc) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Kiến trúc, luồng dữ liệu, engine đối soát, bản đồ mã nguồn (mục 8b), nguồn tham khảo |
| [docs/PLAN.md](docs/PLAN.md) | Các giai đoạn, trạng thái, việc còn mở |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Nhật ký quyết định (chỉ thêm dòng, không sửa dòng cũ) |
| [config/README.md](config/README.md) | Cấu hình nghiệp vụ: cột chuẩn, từ điển, ngưỡng, vòng khớp, prompt |
| [PRODUCT.md](PRODUCT.md), [DESIGN.md](DESIGN.md) | Bối cảnh sản phẩm và hệ thống giao diện "Tờ tiền polymer" |
| [CLAUDE.md](CLAUDE.md) | Hướng dẫn cho Claude Code: trạng thái, lệnh kiểm, công cụ tra cứu |

## Chạy

Cần Docker Desktop, [uv](https://docs.astral.sh/uv/) và Node.js 24. Sao chép `.env.example` thành
`.env`, điền `POSTGRES_PASSWORD` (và `GEMINI_API_KEY`, khóa Langfuse nếu dùng AI). Rồi:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\start.ps1
```

Script build 3 container (frontend, backend, postgres), chờ đủ 3/3 healthy, giữ bản đang chạy
trước đó làm dự phòng rồi dọn image cũ. Mở <http://127.0.0.1:18180>.

### Quay về bản trước

Mỗi lần chạy `start.ps1`, image đang chạy được gắn nhãn `:fallback` trước khi build (chỉ giữ một
bản). Bản mới lỗi thì quay về:

```powershell
docker tag ai-reconciliation-studio-backend:fallback ai-reconciliation-studio-backend:local
```

```powershell
docker tag ai-reconciliation-studio-frontend:fallback ai-reconciliation-studio-frontend:local
```

```powershell
docker compose up --detach --no-build --wait
```

Bản dự phòng dùng chung cơ sở dữ liệu với bản mới: nếu bản mới đã chạy migration thêm bảng/cột
thì bản cũ có thể không đọc được, khi đó sửa lỗi ở bản mới thay vì quay về.

## Kiểm tra

```powershell
uv run --locked ruff check backend tests tools
uv run --locked mypy backend tests tools
uv run --locked pytest -q
Push-Location frontend; npm run check; npm run lint; npm run build; Pop-Location
Push-Location frontend; npm run test:e2e; Pop-Location
```

E2E chạy trên app đang chạy (127.0.0.1:18180) và gọi Gemini thật ở vài bài. Các công cụ đo khác
(độ chính xác ánh xạ, AI Assistant, tốc độ ở 100.000 đơn) và bộ dữ liệu có đáp án: xem
[CLAUDE.md](CLAUDE.md).

## Cấu trúc thư mục

| Thư mục | Nội dung |
| --- | --- |
| `backend/studio/` | FastAPI + Polars: đọc tệp, ánh xạ, làm sạch, engine đối soát (`matching_rounds/`), kiểm chứng, báo cáo, Assistant |
| `backend/migrations/` | Migration Alembic của PostgreSQL |
| `frontend/` | React + TypeScript + Vite, Nginx; E2E Playwright ở `frontend/e2e/` |
| `config/` | Cấu hình nghiệp vụ (gắn chỉ đọc vào container) |
| `tests/` | pytest; bộ dữ liệu có đáp án ở `tests/fixtures/` |
| `tools/` | Script khởi động, sinh dữ liệu mẫu, đo đạc, dựng graph code |
