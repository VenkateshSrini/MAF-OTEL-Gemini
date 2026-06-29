import os
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, BatchSpanProcessor, ConsoleSpanExporter


def console_sink(resource: Resource) -> TracerProvider:
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    return provider


def otlp_sink(resource: Resource) -> TracerProvider:
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    endpoint = os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"].rstrip("/") + "/v1/traces"
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    return provider


def arize_sink(resource: Resource) -> TracerProvider:
    from phoenix.otel import register
    return register(
        project_name=os.environ.get("PHOENIX_PROJECT_NAME", "maf-gemini-agent"),
        api_key=os.environ.get("PHOENIX_API_KEY"),
        endpoint=os.environ.get("PHOENIX_COLLECTOR_ENDPOINT"),
    )


def galileo_sink(resource: Resource) -> TracerProvider:
    from galileo.otel import GalileoSpanProcessor
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(GalileoSpanProcessor())
    return provider


def deepeval_sink(resource: Resource) -> TracerProvider:
    from deepeval.tracing.otel.exporter import ConfidentSpanExporter
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(ConfidentSpanExporter()))
    return provider


SINK_REGISTRY: dict = {
    "console":  console_sink,
    "otlp":     otlp_sink,
    "arize":    arize_sink,
    "galileo":  galileo_sink,
    "deepeval": deepeval_sink,
}
