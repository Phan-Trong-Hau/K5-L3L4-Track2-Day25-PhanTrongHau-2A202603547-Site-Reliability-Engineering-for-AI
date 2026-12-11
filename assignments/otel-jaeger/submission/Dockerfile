FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
# Agent và tool dùng chung một image, chỉ khác lệnh chạy (xem docker-compose.yml).
