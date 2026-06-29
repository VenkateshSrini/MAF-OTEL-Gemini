# MAF-OTEL-Gemini

A Python reference implementation combining Google Gemini LLM inference, YAML-driven governance middleware, and pluggable OpenTelemetry observability — built on the `agent-framework` middleware pipeline.

## Documentation

Full technical documentation is available here: **[docs/documentation.md](docs/documentation.md)**

It covers architecture, all components, span reference, environment variables, setup instructions, and extension guides.

## Quick Start

```bash
uv sync
cp .env.example .env   # add GEMINI_API_KEY at minimum
uv run python main.py
```
