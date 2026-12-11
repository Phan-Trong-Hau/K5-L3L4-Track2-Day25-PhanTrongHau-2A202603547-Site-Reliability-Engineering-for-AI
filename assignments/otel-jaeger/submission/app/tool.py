"""weather-tool-service: tool thời tiết, một service HTTP riêng."""
import asyncio
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from app.telemetry import setup_tracing

setup_tracing()
app = FastAPI(title="weather-tool-service")
# FastAPIInstrumentor tự extract header W3C `traceparent` -> span SERVER là con của span CLIENT bên agent.
FastAPIInstrumentor.instrument_app(app)

SLOW_S = float(os.getenv("TOOL_SLOW_SECONDS", "4"))  # lớn hơn timeout phía client của agent


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/weather")
async def weather(request: Request):
    body = await request.json()
    fault = body.get("fault")
    if fault == "tool_error":
        return JSONResponse({"error": "tool failure"}, status_code=500)
    if fault == "tool_timeout":
        await asyncio.sleep(SLOW_S)
    return {"location": body.get("location", "Hanoi"), "temperature": "28C", "condition": "Sunny"}
