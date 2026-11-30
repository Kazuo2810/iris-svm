# DA1 – Kiến trúc mô-đun hóa và triển khai độc lập

## 1. Nguyên tắc

DA1 giữ một giao diện web chính và một Shared Identity Provider dùng chung với các dự án khác. Năm mô hình SVM được quản lý như năm mô-đun độc lập. Có hai cách vận hành:

- **Chế độ tích hợp:** chạy `uvicorn app:app`; web service nạp các mô hình sẵn có và định tuyến theo `/api/models/{model}/...`.
- **Chế độ service độc lập:** chạy `uvicorn model_api:app` với `MODEL_KEY` chỉ định một mô hình. Service chỉ nạp artifact của mô hình đó, có health check và API dự đoán riêng.
- **Gateway:** cấu hình `MODEL_API_URLS` trên Web Service chính để `/api/models/{model}/predict` và `/predict-batch` chuyển tiếp tới Model API tương ứng. Nếu không có URL cho model, gateway giữ chế độ tích hợp cũ.

Không cần tạo năm service ngay lập tức. Chỉ tách service khi cần mở rộng, cô lập tài nguyên hoặc cập nhật mô hình độc lập.

## 2. Cấu trúc

```text
model_modules/
  __init__.py
  registry.py          # Nạp, kiểm tra, thay thế từng model độc lập
models/
  SVM/
    deployment.joblib
    evaluation.joblib
    report.json
    versions/<version>/
  SVM_RBF/
  SVM_POLY/
  SVM_SIG/
  SVM_OPT/
model_api.py           # API chạy một model theo MODEL_KEY
train.py               # Huấn luyện tất cả hoặc một model
database.py            # Kết nối DB nghiệp vụ riêng của DA1
```

## 3. Huấn luyện từng mô hình

```bash
python train.py --model SVM
python train.py --model SVM_RBF
python train.py --model SVM_POLY
python train.py --model SVM_SIG
python train.py --model SVM_OPT
```

Huấn luyện tất cả:

```bash
python train.py
```

Mỗi lần huấn luyện tạo `deployment.joblib`, `evaluation.joblib`, `report.json` hiện hành và lưu thêm bản artifact theo mã phiên bản tại `models/<MODEL>/versions/<version>/`. Không tự xóa phiên bản cũ.

## 4. Chạy API riêng cho một mô hình

Ví dụ chạy SVM RBF:

```bash
MODEL_KEY=SVM_RBF uvicorn model_api:app --host 0.0.0.0 --port 8000
```

PowerShell:

```powershell
$env:MODEL_KEY="SVM_RBF"
python -m uvicorn model_api:app --reload --port 8000
```

Các endpoint:

| Method | Endpoint | Mục đích |
|---|---|---|
| GET | `/health` | Trạng thái database và model |
| GET | `/api/model` | Phiên bản và báo cáo model |
| POST | `/api/predict` | Dự đoán một mẫu |
| POST | `/api/predict-batch` | Dự đoán file CSV/XLSX/JSON |

Các endpoint dự đoán yêu cầu JWT hợp lệ do Shared Auth cấp, gửi qua header `X-Session-Token`. Service độc lập không tự lưu mật khẩu hay tạo tài khoản.

## 5. Biến môi trường cho một model service

- `MODEL_KEY`: một trong `SVM`, `SVM_RBF`, `SVM_POLY`, `SVM_SIG`, `SVM_OPT`.
- `DATABASE_URL`: PostgreSQL database nghiệp vụ của DA1; không dùng URL database tài khoản của Shared Auth.
- `JWT_SECRET`: khóa xác minh JWT phải khớp cấu hình phát hành token của Shared Auth hiện tại.
- `IDP_ISSUER`: issuer chính xác của Shared Auth.
- `OAUTH_CLIENT_ID`: audience/client ID được Shared Auth cấp token cho DA1 (ví dụ `iris-app`).
- `OAUTH_REQUIRED_SCOPE`: scope bắt buộc, ví dụ `iris:access`.

Không đặt secret trong HTML, JavaScript, Git hoặc log. Không tạo IdP thứ hai trong từng model service.

Trên Web Service chính, `MODEL_API_URLS` là JSON object ánh xạ model sang URL, ví dụ:

```json
{"SVM":"https://iris-model-svm.onrender.com","SVM_RBF":"https://iris-model-rbf.onrender.com"}
```

Chỉ khai báo những service đã deploy. Mỗi Model API phải xác minh được JWT của `iris-app` và dùng cùng `DATABASE_URL` nghiệp vụ DA1 để lịch sử vẫn tập trung. Gateway chuyển tiếp `X-Session-Token`; nếu Model API lỗi, gateway trả lỗi thay vì tự chạy local và vô tình ghi lịch sử trùng.

## 6. Database

DA1 dùng database nghiệp vụ riêng. Shared Auth giữ database tài khoản, mật khẩu đã băm, OAuth clients và phiên đăng nhập. DA1 chỉ lưu ID người dùng do IdP cấp cùng dữ liệu dự đoán. Không sao chép mật khẩu/tài khoản sang database DA1.

Các bảng lịch sử vẫn được chia theo mô hình: `logs_svm`, `logs_svm_rbf`, `logs_svm_poly`, `logs_svm_sig`, `logs_svm_opt`. Cấu hình `DATABASE_URL` của DA1 trỏ đến database DA1; không trỏ nhầm vào database nội bộ của Shared Auth.

## 7. Cập nhật và rollback

1. Huấn luyện riêng mô hình cần cập nhật.
2. Kiểm tra `report.json`, test accuracy, F1 và cross-validation.
3. Kiểm thử API bằng dữ liệu hợp lệ/không hợp lệ.
4. Chỉ sau khi kiểm thử đạt mới triển khai artifact mới.
5. Giữ thư mục `versions/<version>` để truy vết và khôi phục artifact trước đó.

Registry chỉ thay thế model đang chạy sau khi cả file model và report được đọc thành công. Lỗi của một model không ngăn các model khác được nạp ở chế độ tích hợp.

## 8. Kiểm thử hiệu suất

Nên đo riêng từng endpoint với cùng bộ dữ liệu và cùng môi trường:

- p50/p95 latency của API.
- số mẫu/giây cho batch 1, 10, 100 và 1000.
- thời gian ghi lịch sử và truy vấn lịch sử.
- tỷ lệ lỗi khi database tạm thời không khả dụng.
- mức sử dụng RAM khi chạy một model service so với chế độ tích hợp.

Không đưa ra tuyên bố hiệu suất nếu chưa đo trên môi trường triển khai thực tế.
