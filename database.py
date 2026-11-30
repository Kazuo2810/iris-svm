"""Quản lý kết nối cơ sở dữ liệu SQLAlchemy và khai báo lược đồ (Schema) các bảng.

Hỗ trợ đa hệ quản trị cơ sở dữ liệu (Database Agnostic):
1. PostgreSQL: Tự động chuẩn hóa prefix 'postgres://' thành 'postgresql+psycopg://' (dùng trên Render).
2. SQL Server: Tự động cấu hình ODBC Driver 18 nếu khai báo biến SQLSERVER_SERVER ở môi trường Windows.
3. SQLite: Mặc định tạo file 'iris.db' cục bộ nếu không có cấu hình server ngoài.
"""
import os
from pathlib import Path
from sqlalchemy.engine import URL
from sqlalchemy import (
    create_engine,
    MetaData,
    Table,
    Column,
    String,
    Unicode,
    Float,
    Index,
)

from train import MODEL_NAMES


ROOT = Path(__file__).resolve().parent

# --- 1. XÁC ĐỊNH CHUỖI KẾT NỐI CƠ SỞ DỮ LIỆU ---
database_url = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{ROOT / 'iris.db'}",
)

# Chuẩn hóa driver psycopg (v3) cho PostgreSQL
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)

engine_options = {"pool_pre_ping": True}  # Tự động kiểm tra kết nối sống trước khi truy vấn

# Pool kết nối có thể tinh chỉnh riêng theo tải của database DA1.
if not database_url.startswith("sqlite"):
    engine_options.update({
        "pool_size": max(1, int(os.getenv("DB_POOL_SIZE", "5"))),
        "max_overflow": max(0, int(os.getenv("DB_MAX_OVERFLOW", "5"))),
        "pool_timeout": max(1, int(os.getenv("DB_POOL_TIMEOUT", "30"))),
        "pool_recycle": max(60, int(os.getenv("DB_POOL_RECYCLE", "1800"))),
    })

if database_url.startswith("sqlite"):
    engine_options["connect_args"] = {"check_same_thread": False}

# Tùy chọn kết nối SQL Server nội bộ (chỉ kích hoạt khi chạy local không qua Render)
sqlserver_server = os.getenv("SQLSERVER_SERVER", "").strip()
if sqlserver_server and not os.getenv("RENDER") and not os.getenv("DATABASE_URL"):
    connection_string = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={sqlserver_server};"
        f"DATABASE={os.getenv('SQLSERVER_DATABASE', 'IrisML')};"
        "Trusted_Connection=yes;"
        "Encrypt=yes;"
        "TrustServerCertificate=yes;"
    )
    database_url = URL.create("mssql+pyodbc", query={"odbc_connect": connection_string})
    engine_options = {"pool_pre_ping": True}  # Bỏ tùy chọn check_same_thread chỉ dành cho SQLite

engine = create_engine(database_url, **engine_options)
metadata = MetaData()


# --- 2. KHAI BÁO CÁC BẢNG NGHIỆP VỤ DA1 ---
# Shared Auth sở hữu các bảng iris_users, iris_auth_sessions và oauth_clients.
# DA1 không khai báo, tạo, cập nhật hoặc xóa các bảng định danh này.
# Nếu database cũ còn các bảng legacy, chúng được giữ nguyên để tránh mất dữ liệu.

# Tạo 5 bảng log riêng biệt cho 5 cấu hình mô hình SVM:
# logs_svm, logs_svm_rbf, logs_svm_poly, logs_svm_sig, logs_svm_opt
logs = {}
for model in MODEL_NAMES:
    logs[model] = Table(
        f"logs_{model.lower()}",
        metadata,
        Column("id", String(36), primary_key=True),            # UUID của bản ghi dự đoán
        Column("owner", String(64), nullable=False, index=True), # UUID người dùng thực hiện
        Column("time", String(40), nullable=False, index=True),  # Thời gian dự đoán (UTC ISO)
        Column("user", Unicode(80), nullable=False),             # Tên người thực hiện tại thời điểm dự đoán
        Column("model", String(8), nullable=False),              # Mã cấu hình SVM (tối đa 8 ký tự)
        Column("version", String(32), nullable=False),           # Mã băm phiên bản file mô hình
        Column("sepal_length", Float, nullable=False),           # Chiều dài đài hoa (cm)
        Column("sepal_width", Float, nullable=False),            # Chiều rộng đài hoa (cm)
        Column("petal_length", Float, nullable=False),           # Chiều dài cánh hoa (cm)
        Column("petal_width", Float, nullable=False),            # Chiều rộng cánh hoa (cm)
        Column("result", String(40), nullable=False),            # Tên loài hoa Iris dự đoán được
        Column("elapsed_ms", Float, nullable=False),             # Thời gian suy luận của mô hình (mili-giây)
    )
    # Tối ưu truy vấn lịch sử theo người dùng và thời gian.
    Index(f"ix_{logs[model].name}_owner_time", logs[model].c.owner, logs[model].c.time)
    Index(f"ix_{logs[model].name}_model_time", logs[model].c.model, logs[model].c.time)


# --- 3. KHỞI TẠO CÁC BẢNG NGHIỆP VỤ DA1 ---
def init_db():
    """Chỉ khởi tạo bảng lịch sử DA1; không chạm vào schema tài khoản Shared Auth."""
    metadata.create_all(engine)

if __name__ == "__main__":
    init_db()
    print(f"Đã tạo các bảng SQL trên {engine.dialect.name}.")
