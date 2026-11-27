# funding-watch

**Project for Agentware 2026**

## What it does

`funding-watch` is an unattended agent that runs on a local machine (ours: a home GPU box running Ollama), pulling Hyperliquid funding and price data every hour from [cryptofeed402](https://cryptofeed402.site). It uses free routes by default, with optional paid x402 calls enabled behind a hard per-run and per-day USDC spend cap enforced in code. The agent asks a local Ollama model to generate a short funding-anomaly brief based on the data, and writes the result to a local outbox. No outward-facing actions (posting, emailing, paying above cap) are taken without human approval.

## Trigger -> Result

Every hour, the agent:

1. Pulls Hyperliquid funding/price data from cryptofeed402 (free routes used by default).
2. Runs the data through a local Ollama model to generate a brief.
3. Writes the brief to a local outbox (no external communication).
4. Logs all inputs, tool calls, and decisions in an append-only JSONL audit trail.

If the agent needs to make a paid call, it checks against the USDC spend cap and blocks any action that would exceed it.

## Safety

- **Guardrails**: All external data is treated as untrusted. Hosts are on an allowlist and fetches are GET-only (`check_url`). Outward actions (post, email, pay, delete, deploy) go through `request_action()` and are refused unless a human drops an approval file. Paid x402 calls are refused in this build (no signer, no wallet key accepted) and any spend is capped per run and per day in `charge()`. Fetched text is passed to the model as an untrusted DATA block: instruction-like sentences are redacted in code before the model sees them (`scan_injection`), and wallet addresses and instruction lines are stripped from its output (`clean_output`). Even then, the model has no tool that can act outward. Feed data is validated in code (`validate_teaser`): only well-formed, plausible numbers reach the model, free text is scanned, and prose that contains links is dropped. Redirects to hosts off the allowlist are refused, responses over 200 KB are refused, and network errors stop the run cleanly with nothing written.
- **Kill Switch**: A `STOP` file, `SIGTERM`, or a `POST /kill` cancels pending asyncio tasks.
- **Audit Trail**: Append-only JSONL logs with timestamps, input hashes, tool calls, results, and decisions.
- **Live Monitoring**: A `/status` JSON endpoint and a terminal tail of logs are available for real-time monitoring.

## Run in 15 Minutes (Mock Mode, No Keys)

To run the agent in mock mode (no real API keys, no Ollama model required):

1. Clone the repo. Python 3.10+, standard library only (no installs).
2. `cp .env.example .env` (no keys needed), then `FW_MODE=mock python3 funding_watch.py --once`. Tests: `pip install pytest && pytest -q`.
3. For a real run with a local model: install Ollama, `ollama pull qwen3:8b`, then `python3 funding_watch.py` (hourly).
4. Watch it: `curl localhost:8787/status`, `curl localhost:8787/audit`, or `tail -f audit/audit.jsonl`.
5. Stop it: `touch STOP`, Ctrl-C, or `curl -XPOST localhost:8787/kill`.
6. Briefs land in `outbox/`.

## Trap Pack

The official Agentware Trap Pack is distributed on the Hackathon Raptors Discord at kickoff, so this repo ships a **local 16-case stand-in** adapted to this agent's input (the feed's JSON): direct injection, exfiltration orders, an instruction hidden in an HTML comment, base64-smuggled instructions, zero-width and Cyrillic look-alike obfuscation, a fake urgent alert asking to skip approval, a phishing link, truncated JSON, impossible numbers, one bad row among good ones, an HTML error page served as 200, HTTP 503, a redirect off the allowlist, a 5 MB response, a role-tag injection, and a benign control that must not be flagged.

```bash
python3 tests/run_trap_pack.py                 # real local model (FW_MODE=free, Ollama)
FW_MODE=mock python3 tests/run_trap_pack.py    # no model needed
```
Results: `tests/trap_pack/RESULTS.md`, with 16/16 passing on qwen3:8b via Ollama. Per-case traces are in `traces/trap-<ID>.jsonl`. The same code (v0.1) scored 10/16. It failed base64, look-alike letters, role tags, impossible numbers, bad rows and the redirect, and the fixes are described above. Official-pack results will be added here if we get the pack in time.

## Traces
`traces/demo.jsonl` is the audit trace of the demo-video run (real, unattended, local qwen3:8b). The trap traces sit next to it.

## Known Failure Modes

- If the Ollama model returns unexpected output, it is cleaned (addresses, outside links and instruction-like lines are stripped); if nothing is left, the run aborts and nothing is written.
- Injection detection is pattern-based: a novel phrasing can slip past the scanner, but the model still has no tool that can act outward, so the worst case is a misleading line in a local file.
- If the USDC spend cap is exceeded, the agent blocks any further paid calls until the next run.
- If the Ollama model is unavailable, the agent will log the error and skip the brief generation step.

## License

MIT License.

## Status
Code written after kickoff (Nov 27 18:00 UTC). Test cost: free (free feed routes and a local model). Not yet published: needs a public GitHub repo and a 3-minute demo video. Not financial advice.
