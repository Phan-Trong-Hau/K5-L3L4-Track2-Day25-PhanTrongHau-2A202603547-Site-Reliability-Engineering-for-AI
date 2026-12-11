"""ai-agent-service: gọi weather-tool-service qua HTTP rồi gọi mock LLM."""
import contextvars
import os
import random
import re
import time

import requests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.trace import Status, StatusCode

from app.telemetry import setup_tracing

setup_tracing()
tracer = trace.get_tracer("ai.agent")

TOOL_URL = os.getenv("TOOL_URL", "http://weather-tool:8001/weather")
TOOL_TIMEOUT_S = float(os.getenv("TOOL_TIMEOUT_SECONDS", "2"))
MAX_ATTEMPTS = 3          # 1 lần đầu + 2 lần retry
BACKOFF_BASE_S = 0.2
BACKOFF_CAP_S = 1.0       # trần thời gian chờ

attempt_no = contextvars.ContextVar("attempt_no", default=0)


def _mark_retry(span, _request):
    """Gắn http.request.resend_count cho span CLIENT của các lần gọi lại (lần đầu không có)."""
    if attempt_no.get() > 0:
        span.set_attribute("http.request.resend_count", attempt_no.get())


app = FastAPI(title="ai-agent-service")
FastAPIInstrumentor.instrument_app(app)
# Instrumentation chính thức: tạo span CLIENT và tự inject header `traceparent`.
RequestsInstrumentor().instrument(request_hook=_mark_retry)


class ToolError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def backoff_delay(retry_no: int) -> float:
    """Exponential backoff + full jitter, có trần."""
    return random.uniform(0, min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (retry_no - 1)))


def call_weather_tool(location: str, fault: str | None) -> dict:
    with tracer.start_as_current_span("execute_tool get_weather") as span:
        span.set_attribute("gen_ai.operation.name", "execute_tool")
        span.set_attribute("gen_ai.tool.name", "get_weather")
        last = None
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                time.sleep(backoff_delay(attempt))
            token = attempt_no.set(attempt)
            try:
                resp = requests.post(TOOL_URL, json={"location": location, "fault": fault},
                                     timeout=TOOL_TIMEOUT_S)
            except requests.Timeout as exc:   # không retry timeout: tránh vượt 10 s
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, "tool timeout"))
                raise ToolError(504, "tool timeout") from exc
            except requests.RequestException as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, "tool unreachable"))
                raise ToolError(503, "tool unreachable") from exc
            finally:
                attempt_no.reset(token)
            if resp.status_code < 500:
                return resp.json()
            last = resp.status_code          # chỉ retry lỗi tạm thời (5xx)
        span.set_status(Status(StatusCode.ERROR, f"tool returned {last}"))
        span.set_attribute("app.tool.attempts", MAX_ATTEMPTS)
        raise ToolError(503, f"tool failed with {last}")


def call_llm(question_len: int, context: dict, fault: str | None) -> str:
    # Tên span và thuộc tính theo GenAI semantic conventions. KHÔNG ghi nội dung câu hỏi (PII).
    with tracer.start_as_current_span("chat mock-llm", kind=trace.SpanKind.CLIENT) as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.provider.name", "mock")
        span.set_attribute("gen_ai.request.model", "mock-llm-1")
        if fault == "llm_error":
            raise RuntimeError("mock LLM failure")   # span tự ghi exception + status ERROR
        time.sleep(0.2)
        answer = f"Trời {context['condition'].lower()}, {context['temperature']} tại {context['location']}."
        span.set_attribute("gen_ai.usage.input_tokens", max(1, question_len // 4) + 20)
        span.set_attribute("gen_ai.usage.output_tokens", len(answer.split()))
        return answer


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/chat")
async def chat(request: Request):
    body = await request.json()
    query = str(body.get("query", ""))
    fault = body.get("fault")
    trace.get_current_span().set_attribute("app.query.length", len(query))  # chỉ độ dài, không nội dung
    try:
        context = call_weather_tool("Hanoi", fault)
        answer = call_llm(len(query), context, fault)
    except ToolError as exc:
        return JSONResponse({"error": str(exc)}, status_code=exc.status)
    except RuntimeError:
        return JSONResponse({"error": "llm failure"}, status_code=502)
    return {"status": "success", "response": answer}
