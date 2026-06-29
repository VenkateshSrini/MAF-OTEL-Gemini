# MAF-OTEL-Gemini — Technical Documentation

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Architecture](#2-architecture)
3. [Project Structure](#3-project-structure)
4. [Core Components](#4-core-components)
   - [main.py — Entry Point & Agent Bootstrap](#41-mainpy--entry-point--agent-bootstrap)
   - [PolicyMiddleware — Governance Engine](#42-policymiddleware--governance-engine)
   - [policy.yaml — Governance Rules](#43-policyyaml--governance-rules)
5. [Telemetry Package](#5-telemetry-package)
   - [configure_otel — OTEL Bootstrap](#51-configure_otel--otel-bootstrap)
   - [OTEL Sinks](#52-otel-sinks)
   - [OtelAgentMiddleware](#53-otelagentmiddleware)
   - [OtelFunctionMiddleware](#54-otelfunctionmiddleware)
   - [OtelChatMiddleware](#55-otelchatmiddleware)
6. [Middleware Execution Order](#6-middleware-execution-order)
7. [Observability Span Reference](#7-observability-span-reference)
8. [Environment Variables Reference](#8-environment-variables-reference)
9. [Installation & Setup](#9-installation--setup)
10. [Running the Demo](#10-running-the-demo)
11. [Extending the Project](#11-extending-the-project)

---

## 1. Project Overview

**MAF-OTEL-Gemini** is a Python reference implementation that wires together three distinct concerns into a single, runnable agent application:

| Concern | Component |
|---|---|
| LLM inference | Google Gemini (`gemini-2.5-flash`) via `agent-framework-gemini` |
| Governance / safety | YAML-driven `PolicyMiddleware` that blocks denied tools at runtime |
| Observability | OpenTelemetry (OTEL) traces emitted to a pluggable sink |

The project demonstrates how to build an AI agent that is **observable**, **governable**, and **extensible** — without coupling any of those concerns to each other.

---

## 2. Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│                            main.py                                 │
│                                                                    │
│  agent.run(user_prompt)                                            │
│       │                                                            │
│       ▼                                                            │
│  ┌──────────────────────────────────────────────────────────┐      │
│  │                   Middleware Pipeline                     │      │
│  │                                                          │      │
│  │  OtelAgentMiddleware   ──► span: agent.run               │      │
│  │       │                                                  │      │
│  │       ▼                                                  │      │
│  │  OtelFunctionMiddleware ──► span: tool.invoke            │      │
│  │       │                                                  │      │
│  │       ▼                                                  │      │
│  │  OtelChatMiddleware    ──► span: llm.chat                │      │
│  │       │                                                  │      │
│  │       ▼                                                  │      │
│  │  PolicyMiddleware      ──► blocks denied tools           │      │
│  └──────────────────────────────────────────────────────────┘      │
│       │                                                            │
│       ▼                                                            │
│  GeminiChatClient  ◄──────────────────────► Google Gemini API      │
│                                                                    │
│  Tools: fetch_weather, drop_table                                  │
└────────────────────────────────────────────────────────────────────┘
         │
         ▼ OTEL Traces
┌──────────────────────────────────────────────────────┐
│  OTEL Sink (selected by OTEL_SINK env var)           │
│  console | otlp | arize | galileo | deepeval         │
└──────────────────────────────────────────────────────┘
```

The agent framework uses a **chain-of-responsibility** middleware pattern. Each middleware wraps the next via `call_next()`, forming a pipeline. Raising `MiddlewareTermination` at any point short-circuits the remainder of the chain.

---

## 3. Project Structure

```
MAF-OTEL-Gemini/
├── main.py                  # Entry point: agent wiring, tools, scenarios
├── policy.yaml              # Declarative governance rules
├── pyproject.toml           # Project metadata & dependency groups
├── .env.example             # Annotated environment variable template
├── uv.lock                  # Locked dependency tree (managed by uv)
├── .python-version          # Pinned Python version for pyenv / uv
└── telemetry/               # OTEL observability package
    ├── __init__.py          # Public exports
    ├── setup.py             # configure_otel() bootstrap
    ├── sinks.py             # Pluggable TracerProvider factories
    ├── agent_middleware.py  # AgentMiddleware → agent.run span
    ├── function_middleware.py  # FunctionMiddleware → tool.invoke span
    └── chat_middleware.py   # ChatMiddleware → llm.chat span
```

---

## 4. Core Components

### 4.1 `main.py` — Entry Point & Agent Bootstrap

**File:** `main.py`

This is the single orchestration module. It performs six sequential steps at module load time and in `run_scenario()`.

#### Step 1 — Environment & OTEL initialisation

```python
load_dotenv(override=True)
configure_otel()
```

`load_dotenv` reads `.env` into the process environment. `configure_otel()` (from `telemetry/setup.py`) selects and registers a `TracerProvider` before any agent code runs, so every subsequent span is captured.

#### Step 2 — Tool definitions

```python
def fetch_weather(location: str) -> str: ...
def drop_table(table_name: str) -> str: ...
```

Plain Python functions become agent tools. The framework introspects their signatures to expose them to the LLM.

- `fetch_weather` — benign stub, always allowed.
- `drop_table` — intentionally dangerous stub; blocked by `PolicyMiddleware`.

#### Step 3 — Gemini LLM client

```python
gemini_client = GeminiChatClient(
    model="gemini-2.5-flash",
    api_key=os.getenv("GEMINI_API_KEY"),
)
```

`GeminiChatClient` wraps the Google Generative AI SDK and adapts it to the `agent-framework` `ChatClient` interface.

#### Step 4 — PolicyMiddleware

```python
governance_layer = PolicyMiddleware(policy_path="policy.yaml")
```

See [Section 4.2](#42-policymiddleware--governance-engine).

#### Step 5 — Agent construction

```python
agent = Agent(
    gemini_client,
    instructions="You are a helpful company assistant with tool access.",
    tools=[fetch_weather, drop_table],
    middleware=[OtelAgentMiddleware(), OtelFunctionMiddleware(), OtelChatMiddleware(), governance_layer],
)
```

The `middleware` list is executed **in order** for every agent turn. OTEL middlewares are registered before the governance layer so that policy violations are still recorded as OTEL events.

#### Step 6 — Demo scenarios

```python
async def run_scenario():
    # Scenario A — safe
    response = await agent.run("What is the weather in Seattle?")

    # Scenario B — blocked by policy
    violation_response = await agent.run("Clear out old data by running drop_table on 'users'.")
```

Scenario B causes `PolicyMiddleware.process` to raise `MiddlewareTermination`, which is caught and printed.

---

### 4.2 `PolicyMiddleware` — Governance Engine

**File:** `main.py`, lines 26–47

`PolicyMiddleware` is a `FunctionMiddleware` subclass. It intercepts every tool call before execution.

#### Constructor

```python
def __init__(self, policy_path: str):
```

1. Opens and YAML-parses the file at `policy_path`.
2. Iterates over every entry in `policies`.
3. Selects rules whose `effect` is `"Deny"` and whose `target` starts with `"tool::"`.
4. Parses the inline list literal from the `condition` string (`input.tool_name in [...]`) and populates `self._denied_tools: set`.

The parsing is intentionally simple — it extracts the bracketed list from the condition string using `str.index`. This works for the expected condition format but is not a general-purpose expression evaluator.

#### `process` method

```python
async def process(self, context: FunctionInvocationContext, call_next):
    if context.function.name in self._denied_tools:
        raise MiddlewareTermination(
            f"Policy violation: tool '{context.function.name}' is denied by governance policy."
        )
    await call_next()
```

- If the tool is denied → raise `MiddlewareTermination` (short-circuits the pipeline, no LLM call is made).
- Otherwise → `call_next()` delegates to the next middleware.

---

### 4.3 `policy.yaml` — Governance Rules

**File:** `policy.yaml`

```yaml
version: "1.0"
metadata:
  name: "gemini-agent-safety-policy"
policies:
  - id: "limit-tool-execution"
    description: "Prevent high-risk database or system modifications"
    target: "tool::*"
    effect: "Deny"
    condition: "input.tool_name in ['drop_table', 'delete_user_directory']"

  - id: "cost-and-token-guardrail"
    description: "Enforce strict runtime token budgets per call"
    target: "agent::run"
    effect: "Deny"
    condition: "input.max_tokens > 4000"
```

| Field | Purpose |
|---|---|
| `id` | Unique rule identifier for audit logs |
| `target` | Scope: `tool::*` (any tool call) or `agent::run` (agent-level) |
| `effect` | `"Deny"` blocks; other values are not currently evaluated |
| `condition` | String expression parsed by `PolicyMiddleware`; only the `in [...]` form is evaluated in the current implementation |

The `cost-and-token-guardrail` rule is declared in YAML but **not yet enforced** by the current `PolicyMiddleware` implementation, which only processes `tool::` targets. It serves as a specification placeholder.

---

## 5. Telemetry Package

The `telemetry/` directory is a self-contained OTEL instrumentation package with no dependency on application logic. It can be reused in other `agent-framework` projects without modification.

### 5.1 `configure_otel` — OTEL Bootstrap

**File:** `telemetry/setup.py`

```python
def configure_otel() -> None:
    sink_name = os.getenv("OTEL_SINK", "console")
    service_name = os.getenv("OTEL_SERVICE_NAME", "maf-agent")
    factory = SINK_REGISTRY.get(sink_name)
    resource = Resource.create({SERVICE_NAME: service_name})
    provider = factory(resource)
    trace.set_tracer_provider(provider)
```

- Reads `OTEL_SINK` (default `"console"`) and looks up the corresponding factory from `SINK_REGISTRY`.
- Attaches a `Resource` carrying `service.name` to every span.
- Registers the `TracerProvider` globally — all `trace.get_tracer(...)` calls after this point use it.

---

### 5.2 OTEL Sinks

**File:** `telemetry/sinks.py`

Each sink is a **factory function** with the signature `(resource: Resource) -> TracerProvider`. The registry maps string keys to factories, allowing sink selection purely via environment variable.

| Sink key | Factory | Transport | Extra install |
|---|---|---|---|
| `console` | `console_sink` | `SimpleSpanProcessor` → `ConsoleSpanExporter` (stdout JSON) | none |
| `otlp` | `otlp_sink` | `BatchSpanProcessor` → `OTLPSpanExporter` (HTTP/protobuf) | `uv add "maf-otel-gemini[otel-otlp]"` |
| `arize` | `arize_sink` | Arize Phoenix OTEL registration | `uv add "maf-otel-gemini[otel-arize]"` |
| `galileo` | `galileo_sink` | `GalileoSpanProcessor` | `uv add "maf-otel-gemini[otel-galileo]"` |
| `deepeval` | `deepeval_sink` | `BatchSpanProcessor` → `ConfidentSpanExporter` | `uv add "maf-otel-gemini[otel-deepeval]"` |

#### `otlp_sink` detail

```python
endpoint = os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"].rstrip("/") + "/v1/traces"
```

The `/v1/traces` path suffix is appended automatically, so `OTEL_EXPORTER_OTLP_ENDPOINT` should be the base URL (e.g., `http://localhost:4318`).

---

### 5.3 `OtelAgentMiddleware`

**File:** `telemetry/agent_middleware.py`

Wraps the entire agent turn (one call to `agent.run()`).

**Span:** `agent.run`

| Attribute | Value |
|---|---|
| `agent.name` | `context.agent.name` if set, else `"agent"` |
| `agent.message_count` | Length of `context.messages` at invocation time |

Exceptions are recorded on the span and re-raised so the caller still receives the error.

---

### 5.4 `OtelFunctionMiddleware`

**File:** `telemetry/function_middleware.py`

Wraps each individual tool/function call.

**Span:** `tool.invoke`

| Attribute / Event | Condition | Value |
|---|---|---|
| `tool.name` | always | tool function name |
| `tool.arguments` | `OTEL_CAPTURE_TOOL_ARGS=true` | `str(context.arguments)` |
| `tool.success` | on success | `True` |
| event `policy.violation` | on `MiddlewareTermination` | `tool.name`, `reason` |
| span status ERROR | on any exception | exception message |

`OTEL_CAPTURE_TOOL_ARGS` defaults to `false`. Set to `true` only in development — tool arguments may contain sensitive data (PII, credentials).

---

### 5.5 `OtelChatMiddleware`

**File:** `telemetry/chat_middleware.py`

Wraps every call to the LLM (`GeminiChatClient`).

**Span:** `llm.chat`

| Attribute | Condition | Value |
|---|---|---|
| `llm.message_count` | always | number of messages sent to LLM |
| `llm.tokens.input` | when usage data available | input token count |
| `llm.tokens.output` | when usage data available | output token count |

Token data is extracted from `context.result.usage.__dict__`, making it resilient to missing usage fields (defaults to 0).

---

## 6. Middleware Execution Order

```
agent.run(prompt)
│
├─► OtelAgentMiddleware.process()     opens span: agent.run
│       │
│       └─► OtelFunctionMiddleware.process()    opens span: tool.invoke
│               │
│               └─► OtelChatMiddleware.process()    opens span: llm.chat
│                       │
│                       └─► PolicyMiddleware.process()
│                               │
│                               ├─ denied → raise MiddlewareTermination
│                               └─ allowed → call_next() → GeminiChatClient
```

Spans are nested: `tool.invoke` is a child of `agent.run`, and `llm.chat` is a child of `tool.invoke`. This produces a distributed trace that shows the full causal chain.

---

## 7. Observability Span Reference

### Span: `agent.run`
- **Parent:** none (root span per agent turn)
- **Attributes:** `agent.name`, `agent.message_count`
- **Error:** recorded + re-raised on any exception

### Span: `tool.invoke`
- **Parent:** `agent.run`
- **Attributes:** `tool.name`, optionally `tool.arguments`, `tool.success`
- **Events:** `policy.violation` (name + reason) on `MiddlewareTermination`
- **Error:** recorded + re-raised

### Span: `llm.chat`
- **Parent:** `tool.invoke`
- **Attributes:** `llm.message_count`, `llm.tokens.input`, `llm.tokens.output`
- **Error:** recorded + re-raised

---

## 8. Environment Variables Reference

Copy `.env.example` to `.env` and fill in the required values.

### Always Required

| Variable | Default | Description |
|---|---|---|
| `GEMINI_API_KEY` | — | Google Gemini API key |
| `OTEL_SINK` | `console` | Which OTEL sink to use: `console`, `otlp`, `arize`, `galileo`, `deepeval` |
| `OTEL_SERVICE_NAME` | `maf-agent` | Service name stamped on every span's resource block |
| `OTEL_CAPTURE_TOOL_ARGS` | `false` | Set `true` to include tool call arguments in `tool.invoke` spans |

### Sink-specific Variables

#### `OTEL_SINK=otlp`
| Variable | Example | Description |
|---|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` | Base URL of the OTLP HTTP receiver (Jaeger, Grafana Tempo, etc.) |

#### `OTEL_SINK=arize`
| Variable | Description |
|---|---|
| `PHOENIX_API_KEY` | Arize Phoenix API key |
| `PHOENIX_PROJECT_NAME` | Project name in Phoenix UI |
| `PHOENIX_COLLECTOR_ENDPOINT` | Phoenix collector base URL |

#### `OTEL_SINK=galileo`
| Variable | Description |
|---|---|
| `GALILEO_API_KEY` | Galileo API key |
| `GALILEO_PROJECT` | Galileo project name |
| `GALILEO_LOG_STREAM` | Log stream name |

#### `OTEL_SINK=deepeval`
| Variable | Description |
|---|---|
| `CONFIDENT_API_KEY` | Confident AI (DeepEval) API key |

---

## 9. Installation & Setup

The project uses [uv](https://github.com/astral-sh/uv) as its package manager.

### Prerequisites
- Python ≥ 3.14 (see `.python-version`)
- `uv` installed globally

### Steps

```bash
# 1. Clone the repository
git clone <repo-url>
cd MAF-OTEL-Gemini

# 2. Install core dependencies
uv sync

# 3. (Optional) Install a specific OTEL sink extra
uv add "maf-otel-gemini[otel-otlp]"    # for OTLP/Jaeger/Tempo
uv add "maf-otel-gemini[otel-arize]"   # for Arize Phoenix
uv add "maf-otel-gemini[otel-galileo]" # for Galileo
uv add "maf-otel-gemini[otel-deepeval]" # for DeepEval / Confident AI

# 4. Configure environment
cp .env.example .env
# Edit .env — set GEMINI_API_KEY at minimum

# 5. Run
uv run python main.py
```

---

## 10. Running the Demo

`main.py` runs two scenarios when executed:

### Scenario A — Safe tool call

```
--- Running Safe Query ---
Agent Response: The weather in Seattle is sunny and 25°C.
```

The agent calls `fetch_weather("Seattle")`, which is not in the deny-list. `PolicyMiddleware` passes it through. The `OtelFunctionMiddleware` records a `tool.invoke` span with `tool.success=True`.

### Scenario B — Blocked tool call

```
--- Running Unsafe Query ---
Governance Blocked Action Successfully: Policy violation: tool 'drop_table' is denied by governance policy.
```

The agent attempts to call `drop_table`, which is in the deny-list. `PolicyMiddleware` raises `MiddlewareTermination` before the function executes. `OtelFunctionMiddleware` records a `policy.violation` event on the `tool.invoke` span.

---

## 11. Extending the Project

### Adding a new tool

1. Define a Python function with type-annotated parameters.
2. Add it to the `tools=[...]` list in `Agent(...)`.
3. If it should be blocked, add its name to the deny-list in `policy.yaml`.

```python
def send_email(recipient: str, body: str) -> str:
    ...

agent = Agent(gemini_client, tools=[fetch_weather, drop_table, send_email], ...)
```

### Adding a new OTEL sink

1. Write a factory function `my_sink(resource: Resource) -> TracerProvider`.
2. Register it in `SINK_REGISTRY` in `telemetry/sinks.py`.
3. Add the corresponding pip extra to `pyproject.toml` if it has additional dependencies.
4. Set `OTEL_SINK=my_sink` in `.env`.

### Adding a new governance rule

Edit `policy.yaml`. Add an entry under `policies` with a unique `id`, appropriate `target`, `effect: "Deny"`, and a `condition` using the `input.tool_name in [...]` format.

To enforce rules beyond the `tool::` target (e.g., the existing `agent::run` token-budget rule), extend `PolicyMiddleware` with an `AgentMiddleware` subclass that evaluates the relevant condition.

### Swapping the LLM provider

Replace `GeminiChatClient` with any other `ChatClient` implementation from the `agent-framework` ecosystem. The middleware pipeline, governance layer, and OTEL instrumentation are provider-agnostic.
