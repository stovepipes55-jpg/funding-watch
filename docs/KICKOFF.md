# Kickoff rule: evidence

Rule: "All project code is written in the 72-hour window." Kickoff was 2026-11-27 18:00 UTC (10:00 AM PT).

All times below are Pacific (UTC-8), with UTC in brackets.

| Evidence | Time |
|---|---|
| Kickoff | 10:00 AM PT (18:00 UTC) |
| Planning drafts (prose only, drafted by a local model; helper script not in this repo) | 11:57–12:06 PM PT (19:57–20:06 UTC) |
| First project files written: `LICENSE`, `.env.example` (file modification times) | 11:58 AM PT (19:58 UTC) |
| First audit line from the agent's own test run | 11:58 AM PT (19:58 UTC) |
| First commit `86b2c20` (initial upload of the repo) | 1:00:29 PM PT (21:00:29 UTC) |
| Commit `253f911` (v0.2) | 1:21:23 PM PT (21:21:23 UTC) |
| Demo-video run (`traces/demo.jsonl`, first line) | 1:17 PM PT (21:17 UTC) |
| Official Trap Pack runs (`tests/trap-pack/`) | from 1:45 PM PT (21:45 UTC) |

All of `funding_watch.py`, the tests and the runners were written after kickoff. Nothing in this repo was committed or written before it.

**What is not project code.** The agent calls [cryptofeed402.site](https://cryptofeed402.site), a public market-data API that has been live since October 2026. It is an external service the agent reads from, in the same way another entry would call a public exchange API. None of its code is in this repo, and none of it was written for this hackathon.

The official Trap Pack inputs in `tests/trap-pack/traps/` are third-party test data (CC BY 4.0, *Agentware 2026 Trap Pack, Hackathon Raptors*). They are not our code.
