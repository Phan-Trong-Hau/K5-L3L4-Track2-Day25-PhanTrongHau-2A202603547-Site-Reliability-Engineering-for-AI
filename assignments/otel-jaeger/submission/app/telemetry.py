"""Khởi tạo OpenTelemetry hoàn toàn từ biến môi trường chuẩn OTEL_*.

Dùng: OTEL_SERVICE_NAME, OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_TRACES_SAMPLER,
OTEL_TRACES_SAMPLER_ARG. Không có tên service hay endpoint nào ghi cứng trong code.
"""
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def setup_tracing() -> None:
    # Resource đọc OTEL_SERVICE_NAME; TracerProvider đọc OTEL_TRACES_SAMPLER(_ARG);
    # OTLPSpanExporter đọc OTEL_EXPORTER_OTLP_ENDPOINT.
    provider = TracerProvider(resource=Resource.create())
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)
