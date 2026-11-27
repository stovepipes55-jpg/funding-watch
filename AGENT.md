# AGENT.md
- Model: local Ollama (default qwen3:8b; tested with qwen3:14b drafting on the operator's rig). Any Ollama model works.
- Framework: none. Python 3 standard library, asyncio.
- Tools: http_get (allowlisted, GET-only), ollama_chat, write_file (outbox only), request_action (human-gated).
- Data: cryptofeed402.site free routes (/brief/teaser, /health). Paid x402 routes are refused in this build.
- Trigger: interval timer (FW_INTERVAL_S, default 3600 s). Result: a Markdown brief in outbox/.
