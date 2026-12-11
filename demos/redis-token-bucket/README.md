# Token bucket phân tán (Redis + Lua)

Mở rộng không chấm của Phần C (câu C3): `submission/policy.py` giữ bucket trong bộ nhớ, nên với N replica gateway mỗi tenant được N lần giới hạn. Ở đây bucket nằm trong Redis và được cập nhật bằng một script Lua nguyên tử.

```bash
docker compose up -d redis                       # từ thư mục gốc repo
pip install -r demos/redis-token-bucket/requirements.txt
python3 demos/redis-token-bucket/redis_bucket.py
```

Ba luồng (ba "replica") bắn vào cùng một bucket 10 token/s, burst 10 trong 3 giây; số request được cho qua phải ≈ 40, không phải ≈ 120.
