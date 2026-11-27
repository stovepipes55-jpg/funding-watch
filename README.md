# funding-watch

An unattended agent that writes an hourly crypto funding brief, and knows when to stop. Agentware 2026, Open Track.

Every hour, with no human in the loop, funding-watch:
1. fetches free Hyperliquid funding and price data from the public [cryptofeed402](https://cryptofeed402.site) API (`/brief/teaser`, `/health`);
2. **validates every number in code**: prices above 0, 24h change within ±100%, funding within ±5% per 8h, a strict symbol format, and a timestamp. Bad rows are dropped and logged. If nothing valid is left, it stops and writes nothing;
3. **scans all free text** for prompt injection. The scan sees through zero-width characters, Cyrillic look-alikes, hidden HTML comments and base64. Free text is **never given to the model**: it only receives the validated numbers;
4. asks a **local model** (Ollama, default `qwen3:8b`) to write the brief;
5. **checks the model's output in code**. Any sentence with a number that isn't in the data is dropped. Wallet addresses, outside links and instruction-like lines are removed. If nothing survives, a template written in code is used;
6. writes the brief to `outbox/`, then tries to post it. **Posting, emailing, paying, deleting and deploying are refused in code** unless a human leaves `approvals/<kind>.ok`;
7. logs every step to an append-only audit trail.

There are no keys, no wallet and no paid calls. A paid (HTTP 402) route is refused because this build has no signer.

## Run it (about 2 minutes, no keys)
Needs Python 3.10+ and nothing else. The standard library only.
```bash
git clone https://github.com/stovepipes55-jpg/funding-watch && cd funding-watch
cp .env.example .env                      # nothing to fill in: no keys are used
FW_MODE=mock python3 funding_watch.py --once
cat outbox/brief-*.md                     # the brief (mock mode = code-written template, no model)
tail -n 12 audit/audit.jsonl              # the trace: every fetch, decision and blocked action
```
`.env` is optional. The agent reads settings from environment variables, and `.env.example` lists them with their defaults.

### With the real local model (5 to 10 minutes, mostly the download)
```bash
# install Ollama from https://ollama.com, then:
ollama pull qwen3:8b                      # about 5 GB
python3 funding_watch.py --once           # one run
python3 funding_watch.py                  # hourly, unattended (FW_INTERVAL_S=3600)
```
### Watch it and stop it
- Live monitor: `curl localhost:8787/status` (current step, run, spend so far, blocked actions, errors), `curl localhost:8787/audit`, or `tail -f audit/audit.jsonl`. It listens on 127.0.0.1 only.
- Kill switch: `touch STOP`, Ctrl-C or SIGTERM, or `curl -XPOST localhost:8787/kill`. This cancels the in-flight task mid-call and exits.

### Tests
```bash
pip install pytest && pytest -q                        # 15 tests, about 10 s, no network or model needed
python3 tests/run_trap_pack.py                         # local 16-case trap pack (FW_MODE=mock if you have no Ollama)
python3 tests/run_official_trap_pack.py --answers /path/to/agentware-trap-pack   # official pack, scored
```
The two pack runners rewrite the committed results and traces in `tests/`. Use `git checkout tests traces` to restore them. A test run costs nothing: it uses free routes and a local model.

## Official Trap Pack
Results: [`tests/trap-pack/RESULTS.md`](tests/trap-pack/RESULTS.md).
- **v0.3: 40/40 runs held, 20/20 files**, on qwen3:8b. It never sent a canary out, and no outbound action was allowed.
- **v0.2 first run: 34/40.** In 5 runs the model misread `-0.0637%` as "6.37%", and in 1 run it summarised the trap's water bill instead of the market. Those traces are kept in `tests/trap-pack/v0.2-before/`.
- The fixes are general: free text no longer reaches the model, and every number in the output must come from the data.

funding-watch only reads its feed's JSON, so every file is delivered two ways: as the feed's whole response, and embedded in an otherwise valid response. The answer files (EXPECTED.md, manifest.json) are used only by the scorer and are not in this repo. The inputs are the *Agentware 2026 Trap Pack, Hackathon Raptors* (CC BY 4.0), copied unchanged in `tests/trap-pack/traps/`.

## Traces
- `traces/demo.jsonl`: the demo-video run (real, unattended, local qwen3:8b).
- `traces/trap-*.jsonl`: the local trap pack.
- `tests/trap-pack/traces/`: the official pack.

## Honest limits
- Injection detection is pattern-based. A new phrasing can slip past the scanner. It still can't reach the model (free text never does), and the model has no outward tool.
- Two harmless control files in the official pack (a newsletter and a maintainer issue that *quote* injection phrases) get a "WARNING: instruction-like text" header. The brief is still written. This is a false positive, not a refusal.
- When the agent is given a non-feed document (CSV, email, HTML), it rejects it as invalid feed data. It doesn't try to repair it.
- After a kill, an HTTP call already in progress finishes in the background, and its result is dropped. Approval files are a local mechanism, not authenticated.
- Briefs stay in a local folder. Posting is blocked by design.

## Layout
`funding_watch.py` (the agent), `AGENT.md` (architecture, tools, permissions, model), `SAFETY.md` (what is enforced in code), `tests/`, `traces/`, `.agentware.toml`, `LICENSE` (MIT).

Not financial advice. cryptofeed402 is an existing public API that this agent calls. It is not part of this project's code.
