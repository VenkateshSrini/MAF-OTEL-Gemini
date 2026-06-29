from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from agent_framework import AgentMiddleware, AgentContext

tracer = trace.get_tracer(__name__)


class OtelAgentMiddleware(AgentMiddleware):
    async def process(self, context: AgentContext, call_next) -> None:
        agent_name = getattr(context.agent, "name", None) or "agent"
        with tracer.start_as_current_span("agent.run") as span:
            span.set_attribute("agent.name", agent_name)
            span.set_attribute("agent.message_count", len(context.messages or []))
            try:
                await call_next()
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
