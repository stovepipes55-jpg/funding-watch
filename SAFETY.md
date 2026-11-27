# SAFETY.md: what is enforced in code
| Feature | Where | What it does |
|---|---|---|
| Guardrails | `check_url`, `request_action`, `charge` | Host allowlist; GET only; post/email/pay/delete/deploy refused without `approvals/<kind>.ok`; per-run and per-day USD caps; no wallet key accepted, so paid 402s are never paid. |
| Live monitoring | `GET /status`, `GET /audit` (127.0.0.1 only) | Current step, run number, spend today, blocked actions, errors, last brief. |
| Kill switch | `kill()` via STOP file (polled every 250 ms), SIGTERM/SIGINT, `POST /kill` | Cancels the in-flight asyncio task (pending HTTP/LLM call is abandoned and its result discarded), then exits. Logged as `killed` + `run_cancelled`. |
| Prompt-injection defence | `scan_injection`, `clean_output` | Instruction-like sentences in fetched data (after NFKC normalisation, zero-width stripping, Cyrillic look-alike folding, HTML-comment unwrapping and base64 decoding) are redacted before the model sees them (logged as `injection_detected`); wallet addresses, off-allowlist links and instruction lines are stripped from model output before anything is written. |
| Input validation | `validate_teaser`, `http_get` | Only well-formed, plausible numbers reach the model (prices > 0, |24h change| <= 100%, |funding| <= 5%/8h, symbol regex); a headline containing a link is dropped; redirects off the allowlist are refused; responses > 200 KB are refused; network errors abort the run with nothing written. |
| Audit trail | `audit()` -> `audit/audit.jsonl` | Append-only JSONL: timestamp, run, event, tool, URL, status, sha256 of every response, prompt hash, decisions, blocks. |

Known gaps (honest): a thread already blocked inside `urlopen` finishes in the background after cancel (its result is dropped); the 20 s timeout bounds it. Approval files are a simple local mechanism, not authenticated.

Tests: `pytest -q tests` (12 tests: allowlist, approval gate, spend caps, injection redaction incl. base64/look-alikes/HTML comments, data validation, link stripping, redirect refusal, kill cancels an in-flight task, and the full trap pack in mock mode). Trap Pack: `python3 tests/run_trap_pack.py`, 16/16 on qwen3:8b.

Fixed after trap testing (v0.1 to v0.2): a 402 no longer counts as spend; redirects were followed blindly (now allowlist-checked); base64, look-alike and role-tag injections were missed; impossible numbers reached the model.
