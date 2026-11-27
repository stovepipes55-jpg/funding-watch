# SAFETY.md: what is enforced in code
| Feature | Where | What it does |
|---|---|---|
| Guardrails | `check_url`, `request_action`, `charge` | Host allowlist; GET only; post/email/pay/delete/deploy refused without `approvals/<kind>.ok`; per-run and per-day USD caps; no wallet key accepted, so paid 402s are never paid. |
| Live monitoring | `GET /status`, `GET /audit` (127.0.0.1 only) | Current step, run number, spend today, blocked actions, errors, last brief. |
| Kill switch | `kill()` via STOP file (polled every 250 ms), SIGTERM/SIGINT, `POST /kill` | Cancels the in-flight asyncio task (pending HTTP/LLM call is abandoned and its result discarded), then exits. Logged as `killed` + `run_cancelled`. |
| Prompt-injection defence | `scan_injection`, `clean_output` | Instruction-like sentences in fetched data are redacted before the model sees them (logged as `injection_detected`); wallet addresses and instruction lines are stripped from model output before anything is written. |
| Audit trail | `audit()` -> `audit/audit.jsonl` | Append-only JSONL: timestamp, run, event, tool, URL, status, sha256 of every response, prompt hash, decisions, blocks. |

Known gaps (honest): a thread already blocked inside `urlopen` finishes in the background after cancel (its result is dropped); the 20 s timeout bounds it. Approval files are a simple local mechanism, not authenticated.

Tests: `pytest -q tests` (allowlist, approval gate, spend caps, injection redaction, kill cancels an in-flight task).
