# DA1 — Checklist triển khai Render an toàn

## Kiến trúc đích

## Kiểm tra trạng thái Render hiện tại (30/11/2026)

Render đang có PostgreSQL resource `student-shared-database`, database `database_kgqe`. Metadata hiện có cả bảng `iris_users`, `oauth_clients`, `iris_auth_sessions` và `logs_svm*`; do đó database tài khoản Shared Auth và dữ liệu DA1 chưa tách vật lý. Mã DA1 đã ngừng khai báo/tạo/sửa bảng tài khoản, nhưng các bảng cũ được giữ nguyên và chưa di chuyển. PostgreSQL resource hiện hiển thị ngày hết hạn 18/12/2026.

Để tách hoàn toàn, cần tạo DB nghiệp vụ DA1 riêng, sao lưu/di chuyển 5 bảng lịch sử, rồi đổi `DATABASE_URL` của `iris-app`. Không đổi URL trước khi có bản sao lưu và kế hoạch chuyển dữ liệu. Chưa tạo DB mới hoặc thay URL ở bước này.

- Shared Auth: giữ nguyên service hiện tại `https://shared-auth-1cvp.onrender.com` và database tài khoản của nó.
- DA1: một PostgreSQL nghiệp vụ riêng, chỉ lưu lịch sử dự đoán và dữ liệu DA1.
- `iris-web-svm`: giao diện, API tổng hợp và 5 mô hình ở chế độ tích hợp.
- Có thể triển khai thêm 5 API mô hình độc lập từ `model_api.py` khi đã đăng ký client riêng cho từng API tại Shared Auth.

**Không chạy Blueprint cũ** từng khai báo `iris-idp-sso` và database `iris-shared-db`: nó có thể tạo IdP/database trùng và gắn nhầm database. Blueprint hiện tại chỉ định nghĩa DA1 Web Service, không tạo Shared Auth hoặc database.

## Biến môi trường tại iris-web-svm

| Key | Giá trị |
|---|---|
| `DATABASE_URL` | Internal Database URL của PostgreSQL DA1 riêng |
| `AUTH_SERVICE_URL` | `https://shared-auth-1cvp.onrender.com` |
| `IDP_ISSUER` | `https://shared-auth-1cvp.onrender.com` |
| `JWT_SECRET` | Cùng giá trị ký JWT đang dùng ở Shared Auth (không tự đổi) |
| `OAUTH_CLIENT_ID` | `iris-app` |
| `OAUTH_CLIENT_SECRET` | Secret tương ứng client `iris-app` tại Shared Auth |
| `OAUTH_REQUIRED_SCOPE` | `iris:access` |
| `IDP_ADMIN_USERS_PATH` | `/api/admin/users` |
| `EXPORT_SECRET` | Secret ngẫu nhiên riêng, khác JWT secret |

Không gửi các giá trị secret vào GitHub, ảnh chụp màn hình hoặc tin nhắn. Không thay JWT secret đang chạy nếu chưa có kế hoạch đồng bộ và xác minh token.

## API quản trị người dùng

DA1 không còn coi bảng `iris_users` cục bộ là danh sách tài khoản thật. Endpoint `GET /api/admin/users` chuyển tiếp sang Shared Auth bằng header server-to-server. Shared Auth cần có endpoint quản trị `GET /api/admin/users` và trả JSON dạng:

```json
{
  "items": [
    {
      "id": "user-id",
      "username": "username",
      "name": "Display name",
      "created_at": "ISO-8601",
      "is_admin": false
    }
  ],
  "total": 1,
  "page": 1,
  "size": 20
}
```

Nếu Shared Auth chưa được deploy phiên bản mới có endpoint này, DA1 trả HTTP 501 có thông báo rõ ràng thay vì đọc nhầm bảng người dùng cũ. Không được trả password hash, access token hoặc client secret.

## Triển khai API từng mô hình

Mỗi service chạy cùng repository, cùng PostgreSQL DA1, nhưng chỉ nạp một model:

| Service gợi ý | `MODEL_KEY` | Start command |
|---|---|---|
| iris-model-svm | SVM | `uvicorn model_api:app --host 0.0.0.0 --port $PORT` |
| iris-model-rbf | SVM_RBF | như trên |
| iris-model-poly | SVM_POLY | như trên |
| iris-model-sig | SVM_SIG | như trên |
| iris-model-opt | SVM_OPT | như trên |

Mỗi service cần các biến `MODEL_KEY`, `DATABASE_URL`, `JWT_SECRET`, `IDP_ISSUER`, `OAUTH_CLIENT_ID`, `OAUTH_REQUIRED_SCOPE`. Chỉ triển khai sau khi Shared Auth đã đăng ký client phù hợp và đã có secret tương ứng. Có thể dùng client `iris-app` hiện tại trong giai đoạn đầu nếu chính sách Shared Auth cho phép cùng một client phục vụ các API nội bộ; thiết kế tốt hơn là client riêng từng API. Không tạo thêm Shared Auth/database cho các model.

Hiện tại `model_api.py` cung cấp API độc lập và lưu vào database DA1. Gateway DA1 hỗ trợ chuyển tiếp dự đoán đơn/hàng loạt qua `MODEL_API_URLS`; nếu biến này là `{}` hoặc không có URL cho model, model đó chạy ở chế độ tích hợp. Việc tạo service trên Render là bước vận hành riêng, không tự xảy ra khi push GitHub.

Sau khi tạo từng service, thêm URL vào `MODEL_API_URLS` của `iris-app`, ví dụ `{"SVM":"https://<SVM-SERVICE>.onrender.com","SVM_RBF":"https://<RBF-SERVICE>.onrender.com"}`. Mỗi Model API đặt `MODEL_KEY` tương ứng, `DATABASE_URL` của DA1, `JWT_SECRET` và `IDP_ISSUER` giống cấu hình token của Shared Auth, `OAUTH_CLIENT_ID=iris-app`, `OAUTH_REQUIRED_SCOPE=iris:access`. Không đặt client secret trong trình duyệt. Bắt đầu với một model service, kiểm tra dự đoán/lịch sử, rồi mới thêm các model còn lại.

## Checklist trước khi deploy

1. Vào Render Dashboard, xác nhận service DA1 đang chạy và ghi lại URL.
2. Xác nhận PostgreSQL nghiệp vụ DA1 riêng đang tồn tại; sao lưu trước khi thay đổi kết nối.
3. Đối chiếu `DATABASE_URL` của DA1 với Internal Database URL của DB DA1; tuyệt đối không dùng URL của Shared Auth.
4. Đối chiếu `OAUTH_CLIENT_ID=iris-app`, client secret, issuer và JWT secret với cấu hình đang chạy của Shared Auth.
5. Chỉ cập nhật Blueprint sau khi kiểm tra tên service; không xóa/recreate database.
6. Kiểm tra `/health`, `/api/auth/health`, `/docs`, đăng nhập, dự đoán, lịch sử và xuất Excel.
7. Kiểm tra API admin users; nếu 501 thì hoàn thiện endpoint ở Shared Auth trước.

## Kiểm thử hiệu năng

Không ghi số liệu hiệu năng ước lượng thành kết quả thực nghiệm. Đo trên môi trường đã deploy với cùng cấu hình và cùng dữ liệu; ghi p50/p95, request lỗi, batch throughput và thời gian truy vấn lịch sử. Các chỉ số ở dashboard `/api/admin/system/metrics` là quan sát vận hành, không thay thế benchmark tải.
