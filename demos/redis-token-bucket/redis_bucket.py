"""Token bucket phân tán bằng Redis + Lua (mở rộng của Phần C, không chấm).

Vì sao Lua: đọc trạng thái -> nạp token -> trừ token phải là MỘT thao tác nguyên tử.
Nếu 3 replica gateway làm ba lệnh GET/SET riêng thì chúng đua nhau và cho qua nhiều hơn giới hạn.
Đồng hồ lấy từ Redis (TIME), không dùng đồng hồ của từng máy. `cost` cho phép giới hạn theo TOKEN
(TPM) thay vì theo request.

    docker compose up -d redis && pip install -r requirements.txt && python3 redis_bucket.py
"""
import threading
import time

import redis

LUA = """
local key, rate, burst, cost = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1e6
local s = redis.call('HMGET', key, 'tokens', 'ts')
local tokens, ts = tonumber(s[1]), tonumber(s[2])
if tokens == nil then tokens, ts = burst, now end
tokens = math.min(burst, tokens + (now - ts) * rate)
local ok = 0
if tokens >= cost then tokens = tokens - cost; ok = 1 end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil(burst / rate) + 1)
return ok
"""


class RedisTokenBucket:
    def __init__(self, client: redis.Redis, name: str, rate_per_s: float, burst: int):
        self.r, self.key, self.rate, self.burst = client, f"bucket:{name}", rate_per_s, burst
        self.script = client.register_script(LUA)

    def allow(self, cost: int = 1) -> bool:
        return bool(self.script(keys=[self.key], args=[self.rate, self.burst, cost]))


def demo(replicas: int = 3, seconds: float = 3.0, rate: float = 10.0, burst: int = 10) -> int:
    """`replicas` luồng giả lập gateway, mỗi luồng bắn nhanh nhất có thể vào CÙNG một bucket."""
    client = redis.Redis(decode_responses=True)
    client.delete("bucket:demo")
    allowed, lock = 0, threading.Lock()
    end = time.monotonic() + seconds

    def worker():
        nonlocal allowed
        b = RedisTokenBucket(client, "demo", rate, burst)
        while time.monotonic() < end:
            if b.allow():
                with lock:
                    allowed += 1

    ts = [threading.Thread(target=worker) for _ in range(replicas)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    limit = burst + rate * seconds
    print(f"{replicas} replica, {seconds}s: cho qua {allowed} request; giới hạn lý thuyết ≈ {limit:.0f} "
          f"(burst {burst} + rate {rate}/s × {seconds}s). Bucket cục bộ sẽ cho qua ≈ {replicas}× con số đó.")
    return allowed


if __name__ == "__main__":
    demo()
