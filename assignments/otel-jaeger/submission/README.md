# Observability cho AI Agent với OpenTelemetry + Jaeger

Hệ thống gồm hai service Python (`ai-agent-service`, `weather-tool-service`), OTel Collector, Prometheus và Jaeger v2. Mọi image đều pin version.

## Chạy

```bash
cd assignments/otel-jaeger/submission
docker compose up -d --build        # đợi ~30 s
curl -s localhost:8000/health
curl -s -XPOST localhost:8000/chat -H 'content-type: application/json' \
  -d '{"query": "Thời tiết Hà Nội?", "fault": null}'     # fault: null | tool_error | tool_timeout | llm_error
cd .. && python3 check_assignment.py                        # tự chấm
docker compose -f submission/docker-compose.yml down -v     # dọn
```

Jaeger UI: http://localhost:16686 (tab **Monitor** cần thêm 30–60 s sau khi có tải) · Prometheus: http://localhost:9090

## Kiến trúc

```
                      LUỒNG REQUEST
  client ──POST /chat──▶ ai-agent-service :8000 ──HTTP (traceparent)──▶ weather-tool-service :8001
                              │  (retry 5xx: 3 lần, backoff mũ + full jitter, trần 1 s)
                              └──▶ mock LLM (span `chat mock-llm`, GenAI semconv)

                      LUỒNG TELEMETRY
  agent ──OTLP gRPC──┐
                     ├──▶ otel-collector ──OTLP──▶ Jaeger v2 (lưu trace, UI :16686)
  tool  ──OTLP gRPC──┘          │ connector span_metrics (RED)
                                └──▶ exporter prometheus :8889 ◀──scrape── Prometheus :9090
                                                                              ▲
                                       Jaeger tab Monitor ──PromQL────────────┘
```

## Quyết định chính

- **Một trace xuyên hai service:** `RequestsInstrumentor` (agent) tạo span CLIENT và tự inject `traceparent`; `FastAPIInstrumentor` (tool) extract header đó nên span SERVER của tool là con của span CLIENT. Không có header tự chế.
- **Retry (agent/app/agent.py):** chỉ retry 5xx, tối đa 3 lần gọi, `random.uniform(0, min(cap, base·2^n))` (full jitter, trần 1 s). Span CLIENT của lần retry có `http.request.resend_count` = 1, 2 (gắn qua `request_hook`). Timeout (client 2 s) không retry để request luôn < 10 s và trả 504.
- **Lỗi hiện rõ:** span 5xx có status ERROR; timeout và lỗi LLM ghi exception event (`exception.type`). Request bình thường không có span ERROR.
- **Cấu hình:** chỉ `OTEL_SERVICE_NAME`, `OTEL_EXPORTER_OTLP_ENDPOINT` (trỏ `otel-collector`), `OTEL_TRACES_SAMPLER=parentbased_always_on` trong compose; code ở `app/telemetry.py` không ghi cứng gì.
- **GenAI semconv:** span `chat mock-llm` có `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens/output_tokens`. Không dùng `gen_ai.prompt`/`gen_ai.completion`.
- **PII:** nội dung câu hỏi không bao giờ được ghi vào span, event hay attribute; chỉ ghi `app.query.length`.
- **Monitor:** Collector sinh `traces_span_metrics_calls_total` và `..._duration_milliseconds_bucket`; Prometheus scrape; Jaeger đọc qua `metric_backends.prometheus`.

## Ảnh chụp (`screenshots/`)

| Trace bình thường (2 service) | Trace lỗi `tool_error` (span ERROR) | Tab Monitor (error rate > 0) |
|---|---|---|
| ![](screenshots/1-trace-binh-thuong.png) | ![](screenshots/2-trace-loi.png) | ![](screenshots/3-monitor.png) |

## Kết quả tự chấm

`python3 check_assignment.py`: tự động 67/67, gợi ý 10/10; các mục chấm tay do người chấm quyết định.
