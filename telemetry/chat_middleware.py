from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from agent_framework import ChatMiddleware, ChatContext

tracer = trace.get_tracer(__name__)


class OtelChatMiddleware(ChatMiddleware):
    async def process(self, context: ChatContext, call_next) -> None:
        with tracer.start_as_current_span("llm.chat") as span:
            span.set_attribute("llm.message_count", len(context.messages or []))
            try:
                await call_next()
                usage = getattr(getattr(context.result, "usage", None), "__dict__", None)
                if usage:
                    span.set_attribute("llm.tokens.input", usage.get("input_tokens", 0) or 0)
                    span.set_attribute("llm.tokens.output", usage.get("output_tokens", 0) or 0)
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
