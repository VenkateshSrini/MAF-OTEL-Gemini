import os
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource, SERVICE_NAME
from telemetry.sinks import SINK_REGISTRY


def configure_otel() -> None:
    sink_name = os.getenv("OTEL_SINK", "console")
    service_name = os.getenv("OTEL_SERVICE_NAME", "maf-agent")

    factory = SINK_REGISTRY.get(sink_name)
    if factory is None:
        raise ValueError(f"Unknown OTEL_SINK='{sink_name}'. Valid: {list(SINK_REGISTRY)}")

    resource = Resource.create({SERVICE_NAME: service_name})
    provider = factory(resource)
    trace.set_tracer_provider(provider)
