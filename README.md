# DA1 — Hệ thống nhận diện hoa Iris với 5 mô hình SVM

DA1 là ứng dụng FastAPI có giao diện web, hỗ trợ huấn luyện/đánh giá 5 cấu hình SVM, dự đoán một mẫu hoặc hàng loạt, lưu lịch sử và xuất dữ liệu. Tài khoản được xác thực qua **Shared Auth** dùng chung với các dự án khác. Mục tiêu là tách database nghiệp vụ DA1 khỏi database tài khoản; trạng thái Render thực tế và phần cần di trú được ghi rõ ở mục 11.

## 1. Năm mô hình

| Mã | Cấu hình |
|---|---|
| `SVM` | Linear |
| `SVM_RBF` | RBF |
| `SVM_POLY` | Polynomial |
| `SVM_SIG` | Sigmoid |
| `SVM_OPT` | RBF tối ưu bằng GridSearchCV |

Các mô hình dùng `StandardScaler` trong pipeline. Bộ Iris có 150 mẫu, 4 đặc trưng và 3 lớp. Accuracy/F1 trong `models/<MODEL>/report.json` là kết quả trên lần chia đánh giá được ghi trong báo cáo, không phải cam kết kết quả trên dữ liệu mới.

## 2. Chức năng chính

- Đăng ký/đăng nhập thông qua Shared Auth; thông tin phiên được kiểm tra ở backend.
- Nhập bốn thông số Iris, dùng mẫu nhanh, dự đoán và xem kết quả.
- Chọn mô hình, xem chỉ số đánh giá, confusion matrix và trực quan hóa.
- Dự đoán hàng loạt từ CSV/XLSX/JSON theo giới hạn kiểm tra ở API.
- Xem, lọc, xóa và xuất lịch sử cá nhân; quản trị xem/xóa log toàn hệ thống.
- Health check, kiểm tra từng model, nạp lại model và xem connection-pool metrics.
- Huấn luyện lại một model hoặc toàn bộ model; lưu artifact theo phiên bản.

## 3. Kiến trúc

```text
Browser
  |
  v
DA1 Web Service (FastAPI: app.py)
  |--------------------------|
  |                          |
  v                          v
5 SVM models             Shared Auth
  |                     users / clients
  v                          |
DA1 PostgreSQL                |
history tables                |
  |__________________________|
       Chỉ liên kết bằng user ID
```

- **Shared Auth** giữ tài khoản, thông tin xác thực và OAuth clients.
- **DA1 PostgreSQL** chỉ giữ dữ liệu nghiệp vụ/lịch sử DA1; không dùng chung database URL với Shared Auth.
- DA1 không chứa IdP riêng. Không triển khai `auth_app.py` từ repository này.
- JWT hiện tại được kiểm tra theo HS256, issuer, audience, client ID và scope. Đây là tích hợp token nội bộ của hệ thống, **chưa phải triển khai đầy đủ OAuth 2.1/OIDC Authorization Code + PKCE**.

## 4. Cấu trúc quan trọng

```text
app.py                         FastAPI app và lifespan
common.py                      Cấu hình, JWT validation, helper dùng chung
database.py                    Kết nối DA1 DB và các bảng lịch sử
train.py                       Định nghĩa/huấn luyện/đánh giá 5 SVM
model_modules/registry.py       Nạp và quản lý artifact từng model
model_api.py                   API độc lập cho một model theo MODEL_KEY
routers/auth.py                Proxy đăng ký/đăng nhập sang Shared Auth
routers/admin.py               Admin log DA1 và proxy danh sách users sang Shared Auth
routers/predictions.py         Dự đoán đơn/hàng loạt
routers/models.py              Danh sách model, health, đánh giá, dữ liệu, metrics
routers/history.py             Lịch sử cá nhân
routers/exports.py             Xuất file
static/                        HTML, CSS, JavaScript
models/                        Artifact và báo cáo 5 model
tests/                         Kiểm thử tự động
scripts/benchmark_api.py       Đo latency API theo request tuần tự
render.yaml                    Blueprint chỉ cho DA1 Web Service
```

## 5. Chạy local (Windows PowerShell)

Cài đặt:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Đặt biến môi trường theo `.env.example` (không commit file `.env`). `AUTH_SERVICE_URL` và `IDP_ISSUER` phải trỏ đến Shared Auth; `DATABASE_URL` phải trỏ đến database nghiệp vụ DA1 hoặc SQLite local. Sau đó:

```powershell
python -m uvicorn app:app --reload
```

Mở `http://127.0.0.1:8000`, Swagger tại `/docs`, health tại `/health`.

## 6. Huấn luyện từng model

```powershell
python train.py --model SVM
python train.py --model SVM_RBF
python train.py --model SVM_POLY
python train.py --model SVM_SIG
python train.py --model SVM_OPT
```

Huấn luyện tất cả:

```powershell
python train.py
```

Mỗi model có thư mục artifact riêng dưới `models/<MODEL>/`; bản version cũ được giữ lại để truy vết/rollback.

## 7. Chạy API riêng cho một model

Ví dụ:

```powershell
$env:MODEL_KEY="SVM_RBF"
python -m uvicorn model_api:app --reload --port 8001
```

Endpoints: `GET /health`, `GET /api/model`, `POST /api/predict`, `POST /api/predict-batch`. API độc lập chỉ nạp model được chọn và dùng cùng DA1 database cùng Shared Auth. Gateway của `app.py` hỗ trợ định tuyến dự đoán tới các API này bằng biến `MODEL_API_URLS` (JSON map model → URL); không cấu hình URL thì app dùng chế độ tích hợp. Đây là khả năng của mã nguồn; cần tạo service riêng trên Render và khai báo URL trước khi gọi là đã triển khai độc lập production.

## 8. Render

Blueprint `render.yaml` chỉ định nghĩa DA1 Web Service. Nó **không tạo Shared Auth và không tạo PostgreSQL**. Trước khi dùng:

1. Kiểm tra service DA1 hiện tại trong Render Dashboard.
2. Lấy Internal Database URL của PostgreSQL nghiệp vụ DA1, không lấy URL database Shared Auth.
3. Đối chiếu các biến `JWT_SECRET`, `OAUTH_CLIENT_ID=iris-app`, `OAUTH_CLIENT_SECRET`, `IDP_ISSUER` và `AUTH_SERVICE_URL` với cấu hình Shared Auth đang chạy.
4. Không thay secret đang hoạt động và không xóa/recreate database.
5. Kiểm tra `/health`, `/api/auth/health`, đăng nhập, dự đoán, lịch sử và export.

Hướng dẫn chi tiết: [docs/RENDER_DEPLOYMENT_CHECKLIST.md](docs/RENDER_DEPLOYMENT_CHECKLIST.md).

## 9. Quản trị danh sách tài khoản

`GET /api/admin/users` được DA1 chuyển tiếp sang Shared Auth. Shared Auth cung cấp endpoint `GET /api/admin/users` được bảo vệ đồng thời bằng client credentials và JWT của tài khoản admin. Nếu endpoint chưa có, DA1 trả HTTP 501 với thông báo cấu hình; DA1 không dùng bảng user cũ làm dữ liệu thay thế. Các bảng tài khoản legacy trong DA1 database (nếu có) không bị tự động xóa để tránh mất dữ liệu lịch sử.

## 10. Kiểm thử và đo hiệu năng

Chạy test:

```powershell
python -m pytest -q tests
python -m compileall -q .
```

Đo API tuần tự (cần token hợp lệ, không đưa token vào Git):

```powershell
$env:DA1_API_URL="https://<DA1-DOMAIN>"
$env:DA1_TOKEN="<JWT>"
python scripts/benchmark_api.py --requests 100 --model SVM
```

Script báo p50/p95/mean latency và số request thành công/thất bại. Kết quả đo phụ thuộc máy chạy và môi trường triển khai; không dùng kết quả này thay cho benchmark tải đồng thời.

## 11. Trạng thái Render đã kiểm tra ngày 30/11/2026

Render hiện có một PostgreSQL resource tên `student-shared-database`, database hiện hành `database_kgqe`. Truy vấn metadata cho thấy database này đang chứa đồng thời `iris_users`, `oauth_clients`, `iris_auth_sessions` và các bảng `logs_svm*`. Vì vậy, **tài khoản Shared Auth và lịch sử DA1 hiện vẫn chung một database vật lý/database name**. Mã DA1 mới đã ngừng khai báo/tạo/sửa các bảng tài khoản, nhưng không xóa các bảng cũ và không tự di chuyển dữ liệu. PostgreSQL resource hiện có ngày hết hạn hiển thị là 18/12/2026.

Muốn tách hoàn toàn cần tạo PostgreSQL/database nghiệp vụ DA1 riêng, sao lưu và di chuyển 5 bảng `logs_svm*`, rồi mới đổi `DATABASE_URL` của service `iris-app`. Chưa thực hiện bước này vì có thể ảnh hưởng lịch sử đang có và cần xác nhận lựa chọn lưu trữ/chi phí trước khi tạo resource mới. Không xóa database hiện tại.

## 12. Phạm vi chưa tự động hoàn tất

- Deploy phiên bản Shared Auth mới có endpoint quản trị danh sách người dùng trước khi dùng mục quản trị tài khoản trong DA1.
- Cấu hình Render thật: database URL riêng, secrets, service URL và health checks.
- Tạo các Render Web Service riêng cho từng model nếu cần triển khai tách biệt.
- Chuyển UI/API gateway sang gọi các model service riêng nếu muốn tách hoàn toàn khỏi chế độ tích hợp.
- Hoàn thiện OAuth 2.1/OIDC PKCE/JWKS nếu yêu cầu môn học bắt buộc chuẩn này.

Không ghi các hạng mục trên là đã hoàn tất cho đến khi kiểm thử end-to-end trên môi trường chạy thật.
