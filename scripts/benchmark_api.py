"""Benchmark đơn giản cho API dự đoán DA1 (không cần thư viện ngoài).

PowerShell:
  $env:DA1_API_URL="https://<DA1-DOMAIN>"
  $env:DA1_TOKEN="<JWT>"
  python scripts/benchmark_api.py --requests 100

Không ghi token vào file hoặc commit. Kết quả là phép đo tại máy chạy script,
không phải benchmark chuẩn tải nhiều người dùng đồng thời.
"""
import argparse
import json
import os
import statistics
import time
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--model", default="SVM")
    args = parser.parse_args()
    if not 1 <= args.requests <= 1000:
        parser.error("--requests phải trong khoảng 1..1000")

    base = os.getenv("DA1_API_URL", "").rstrip("/")
    token = os.getenv("DA1_TOKEN", "")
    if not base or not token:
        parser.error("Cần đặt DA1_API_URL và DA1_TOKEN trong biến môi trường.")

    payload = json.dumps({
        "sepal_length": 5.1,
        "sepal_width": 3.5,
        "petal_length": 1.4,
        "petal_width": 0.2,
    }).encode()
    url = f"{base}/api/models/{args.model}/predict"
    latencies = []
    failures = 0

    for _ in range(args.requests):
        request = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "X-Session-Token": token,
            },
            method="POST",
        )
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                response.read()
                if response.status >= 400:
                    failures += 1
                else:
                    latencies.append((time.perf_counter() - started) * 1000)
        except (urllib.error.URLError, TimeoutError):
            failures += 1

    if not latencies:
        print(json.dumps({"success": 0, "failed": failures}, indent=2))
        raise SystemExit(1)

    ordered = sorted(latencies)
    p95_index = min(len(ordered) - 1, int(0.95 * len(ordered)))
    print(json.dumps({
        "model": args.model,
        "success": len(latencies),
        "failed": failures,
        "p50_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[p95_index], 2),
        "mean_ms": round(statistics.mean(ordered), 2),
    }, indent=2))


if __name__ == "__main__":
    main()
