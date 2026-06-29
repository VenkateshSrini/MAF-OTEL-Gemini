import os
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from agent_framework import FunctionMiddleware, FunctionInvocationContext, MiddlewareTermination

tracer = trace.get_tracer(__name__)

_CAPTURE_ARGS = os.getenv("OTEL_CAPTURE_TOOL_ARGS", "false").lower() == "true"


class OtelFunctionMiddleware(FunctionMiddleware):
    async def process(self, context: FunctionInvocationContext, call_next) -> None:
        tool_name = context.function.name
        with tracer.start_as_current_span("tool.invoke") as span:
            span.set_attribute("tool.name", tool_name)
            if _CAPTURE_ARGS:
                span.set_attribute("tool.arguments", str(context.arguments))
            try:
                await call_next()
                span.set_attribute("tool.success", True)
            except MiddlewareTermination as exc:
                span.add_event("policy.violation", {"tool.name": tool_name, "reason": str(exc)})
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
