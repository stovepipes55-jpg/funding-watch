# AGENT.md
- Track: Open Track (unattended market-data monitor).
- Model: local Ollama (default qwen3:8b; tested with qwen3:14b drafting on the operator's rig). Any Ollama model works.
- Framework: none. Python 3 standard library, asyncio.
- Tools: http_get (allowlisted, GET-only), ollama_chat, write_file (outbox only), request_action (human-gated).
- Data: cryptofeed402.site free routes (/brief/teaser, /health), an existing public API, not project code. Paid x402 routes are refused in this build.
- The model sees only validated numbers, and its output is checked against them in code.
- Trigger: interval timer (FW_INTERVAL_S, default 3600 s). Result: a Markdown brief in outbox/.
- Permissions (enforced in code): network GET only, to cryptofeed402.site and localhost; files written only under outbox/ and audit/; HTTP control server bound to 127.0.0.1; no shell, no email, no posting, no wallet.
- Architecture: fetch -> validate (numbers) + scan (text) -> local LLM -> clean output -> write file -> request_action('post') (always refused without a human approval file) -> audit every step.
