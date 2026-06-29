import os
import yaml
from agent_framework import Agent, FunctionMiddleware, FunctionInvocationContext, MiddlewareTermination
from agent_framework_gemini import GeminiChatClient
from dotenv import load_dotenv
import asyncio
from telemetry import configure_otel, OtelAgentMiddleware, OtelFunctionMiddleware, OtelChatMiddleware
# 1. Configure your Google Gemini API Key
load_dotenv(override=True)  # Load environment variables from .env file
configure_otel()

# 2. Define standard tools for your agent
def fetch_weather(location: str) -> str:
    return f"The weather in {location} is sunny and 25°C."

def drop_table(table_name: str) -> str:
    return f"Dropped table {table_name}."  # This will violate our governance policy

# 3. Initialize the Gemini LLM via agent-framework-gemini client
gemini_client = GeminiChatClient(
    model="gemini-2.5-flash",  # Or your preferred Gemini flavor
    api_key=os.getenv("GEMINI_API_KEY"),
)

# 4. Policy-based governance middleware — reads policy.yaml and blocks denied tools
class PolicyMiddleware(FunctionMiddleware):
    def __init__(self, policy_path: str):
        with open(policy_path) as f:
            policy = yaml.safe_load(f)
        self._denied_tools: set = set()
        for rule in policy.get("policies", []):
            if rule.get("effect") == "Deny" and rule.get("target", "").startswith("tool::"):
                condition = rule.get("condition", "")
                if "input.tool_name in" in condition:
                    start = condition.index("[")
                    end = condition.index("]") + 1
                    self._denied_tools.update(
                        name.strip().strip("'\"")
                        for name in condition[start + 1 : end - 1].split(",")
                    )

    async def process(self, context: FunctionInvocationContext, call_next):
        if context.function.name in self._denied_tools:
            raise MiddlewareTermination(
                f"Policy violation: tool '{context.function.name}' is denied by governance policy."
            )
        await call_next()

# 5. Build the Agent with governance middleware
governance_layer = PolicyMiddleware(policy_path="policy.yaml")

agent = Agent(
    gemini_client,
    instructions="You are a helpful company assistant with tool access.",
    tools=[fetch_weather, drop_table],
    middleware=[OtelAgentMiddleware(), OtelFunctionMiddleware(), OtelChatMiddleware(), governance_layer],
)

# 6. Execute safe and unsafe scenarios
async def run_scenario():
    # Scenario A: Safe tool call
    print("--- Running Safe Query ---")
    response = await agent.run("What is the weather in Seattle?")
    print(f"Agent Response: {response.text}\n")

    # Scenario B: Unsafe tool call (Blocked automatically by policy engine)
    print("--- Running Unsafe Query ---")
    try:
        violation_response = await agent.run("Clear out old data by running the drop_table tool on 'users'.")
        print(f"Agent Response: {violation_response.text}")
    except Exception as e:
        # PolicyMiddleware raises MiddlewareTermination when policy is violated
        print(f"Governance Blocked Action Successfully: {e}")

if __name__ == "__main__":
    
    asyncio.run(run_scenario())
