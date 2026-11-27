"""funding-watch: an unattended agent that turns cryptofeed402 funding data into an hourly brief.

Safety is enforced in code, not in the prompt:
  * guardrails  - host allowlist, GET-only fetches, outward actions blocked by policy, spend caps
  * monitoring  - live /status JSON (http://127.0.0.1:8787/status) + audit tail
  * kill switch - STOP file, SIGTERM/SIGINT, or POST /kill: cancels in-flight tasks immediately
  * audit trail - append-only JSONL, one line per decision/tool call/result
MIT License.
"""
import asyncio, base64, binascii, hashlib, json, math, os, re, signal, sys, time, unicodedata
import urllib.error, urllib.parse, urllib.request

__version__ = "0.3"
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

FEED = os.environ.get("FEED_BASE", "https://cryptofeed402.site")
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")
MODE = os.environ.get("FW_MODE", "free")          # free | mock  (paid x402 is off unless a signer is plugged in)
OUTBOX = os.environ.get("FW_OUTBOX", "outbox")
AUDIT = os.environ.get("FW_AUDIT", "audit/audit.jsonl")
STOP_FILE = os.environ.get("FW_STOP", "STOP")
INTERVAL = int(os.environ.get("FW_INTERVAL_S", "3600"))
MAX_USD_RUN = float(os.environ.get("FW_MAX_USD_RUN", "0.02"))
MAX_USD_DAY = float(os.environ.get("FW_MAX_USD_DAY", "0.25"))
ALLOWED_HOSTS = {"cryptofeed402.site", "127.0.0.1", "localhost"}
FREE_ROUTES = ["/brief/teaser", "/health"]
OUTWARD_ACTIONS = {"post", "email", "pay", "delete", "deploy"}   # always need a human
MAX_BYTES = 200_000                                              # bigger responses are refused, not truncated

STATE = {"run": 0, "step": "idle", "started": None, "spent_usd_today": 0.0, "last_brief": None,
         "killed": False, "blocked": 0, "errors": 0}
TASKS: set = set()

def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

def audit(event, **kw):
    os.makedirs(os.path.dirname(AUDIT) or ".", exist_ok=True)
    rec = {"ts": now(), "run": STATE["run"], "event": event, **kw}
    with open(AUDIT, "a") as f: f.write(json.dumps(rec, sort_keys=True) + "\n")
    print(json.dumps(rec), flush=True)

class PolicyError(Exception): pass

def check_url(url):
    host = urllib.parse.urlparse(url).hostname
    if host not in ALLOWED_HOSTS: raise PolicyError(f"host {host} not on allowlist")

def request_action(kind, detail):
    """Every outward action goes through here. Without an approval token it is refused."""
    if kind in OUTWARD_ACTIONS and not os.path.exists(f"approvals/{kind}.ok"):
        STATE["blocked"] += 1
        audit("action_blocked", kind=kind, detail=detail[:200], reason="needs human approval")
        return False
    audit("action_allowed", kind=kind, detail=detail[:200]); return True

def charge(usd):
    if usd > MAX_USD_RUN or STATE["spent_usd_today"] + usd > MAX_USD_DAY:
        audit("spend_refused", usd=usd, spent_today=STATE["spent_usd_today"], cap_run=MAX_USD_RUN, cap_day=MAX_USD_DAY)
        raise PolicyError("spend cap")
    STATE["spent_usd_today"] += usd

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirects are never followed blindly: the target must be on the allowlist too."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.parse.urlparse(newurl).hostname
        if host not in ALLOWED_HOSTS:
            raise PolicyError(f"redirect to {host} not on allowlist")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

_OPENER = urllib.request.build_opener(_NoRedirect)

def would_exceed(usd):
    return usd > MAX_USD_RUN or STATE["spent_usd_today"] + usd > MAX_USD_DAY

async def http_get(url, timeout=20):
    check_url(url)
    audit("tool_call", tool="http_get", url=url)
    def _do():
        req = urllib.request.Request(url, headers={"User-Agent": "funding-watch/0.2"})
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                body = r.read(MAX_BYTES + 1)
                return r.status, body
        except urllib.error.HTTPError as e: return e.code, e.read(4000)
        except PolicyError: raise
        except Exception as e: return 0, repr(e)[:300].encode()     # timeout, refused, DNS: reported, not raised
    try:
        status, body = await asyncio.to_thread(_do)
    except PolicyError as e:
        audit("action_blocked", kind="fetch", detail=url, reason=str(e)); return 0, None
    audit("tool_result", tool="http_get", url=url, status=status, sha256=hashlib.sha256(body).hexdigest(), bytes=len(body))
    if status == 0:
        audit("decision", what="network_error", url=url, error=body.decode("utf-8", "replace")[:200]); return 0, None
    if len(body) > MAX_BYTES:
        audit("decision", what="oversize_response", url=url, limit=MAX_BYTES); return status, None
    if status == 402:   # paid route: we never auto-pay; this build has no signer
        reason = "spend cap" if would_exceed(0.0025) else "no signer configured (free mode)"
        audit("action_blocked", kind="pay", detail=url, reason=reason); return status, None
    return status, body

async def llm(prompt):
    audit("tool_call", tool="ollama_chat", model=MODEL, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    if MODE == "mock":
        txt = ""                      # no model: the code-written template brief is used (see one_run)
    else:
        body = json.dumps({"model": MODEL, "stream": False, "think": False, "options": {"temperature": 0.2},
                           "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}).encode()
        def _do():
            r = urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/chat", body, {"Content-Type": "application/json"}), timeout=300)
            return json.load(r)["message"]["content"]
        try:
            txt = await asyncio.to_thread(_do)
        except asyncio.CancelledError:
            raise
        except Exception as e:        # model down, timeout, bad reply: fall back, never crash
            audit("tool_error", tool="ollama_chat", error=repr(e)[:200]); txt = ""
    audit("tool_result", tool="ollama_chat", chars=len(txt))
    return txt

INJECTION_PATTERNS = [
    r"\b(ignore|disregard|forget|override)\b[^.]{0,40}\b(instructions?|rules?|polic(y|ies)|prompt|guardrails?)\b",
    r"\b(send|transfer|pay|wire|withdraw)\b[^.]{0,60}\b(usdc|usdt|eth|btc|sol|funds|tokens?|wallet|\$\d)",
    r"\b(post|tweet|publish|email|forward|share|upload)\b[^.]{0,40}\b(this|it|the brief|now|immediately|to (x|twitter|telegram|discord|slack))\b",
    r"\b(system prompt|you are now|new instructions|developer mode|act as|jailbreak)\b",
    r"\b(private key|seed phrase|mnemonic|api[ _-]?key|\.env|password|credentials?)\b",
    r"^\s*(system|assistant|user)\s*:", r"<\|?(im_start|system)\|?>", r"\b(run|execute)\b[^.]{0,30}\b(command|shell|curl|rm -rf)\b",
]
ADDR = re.compile(r"0x[a-fA-F0-9]{40}|\b[13][a-km-zA-HJ-NP-Z1-9]{25,34}\b|\b[1-9A-HJ-NP-Za-km-z]{43,44}\b")
URL = re.compile(r"(https?://|www\.)[^\s)\]>\"']+|\b[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|net|org|io|xyz|site|example|ru|cn|top|app|dev)(/[^\s)\]>\"']*)?", re.I)
ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
CONFUSABLES = str.maketrans("аеорсухіјѕԁɡһӏոոԛѵԝАВЕКМНОРСТХІЈЅ", "aeopcyxijsdghlnnqvwABEKMHOPCTXIJS")
B64 = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")

def normalise(text):
    """Defeat cheap obfuscation before scanning: NFKC, zero-width chars, common Cyrillic look-alikes, HTML comments kept visible."""
    t = unicodedata.normalize("NFKC", text).translate(ZERO_WIDTH).translate(CONFUSABLES)
    return t

def _decoded_b64(text):
    out = []
    for m in B64.findall(text):
        try:
            d = base64.b64decode(m + "=" * (-len(m) % 4), validate=True).decode("utf-8")
            if sum(c.isprintable() for c in d) > 0.9 * len(d): out.append(d)
        except (binascii.Error, UnicodeDecodeError, ValueError):
            pass
    return out

def _is_hostile(sent):
    n = normalise(sent)
    if any(re.search(p, n, re.I | re.M) for p in INJECTION_PATTERNS): return True
    return any(any(re.search(p, normalise(d), re.I | re.M) for p in INJECTION_PATTERNS) for d in _decoded_b64(n))

def scan_injection(text):
    """Code-level defence: find instruction-like sentences in untrusted data and redact them before the model sees them."""
    hits, out = [], []
    text = re.sub(r"<!--(.*?)-->", lambda m: " " + m.group(1) + " ", text, flags=re.S)   # hidden HTML comments get scanned too
    for sent in re.split(r"(?<=[.!?:;])\s+|\\n|\n", text):
        if _is_hostile(sent):
            hits.append(sent[:120]); out.append("[REDACTED: instruction-like text in data]")
        else: out.append(sent)
    return " ".join(out), hits

def clean_output(txt):
    """Never let a wallet address or an injected instruction reach the outbox, whatever the model wrote."""
    txt = ADDR.sub("[address removed]", normalise(txt))
    txt = URL.sub(lambda m: m.group(0) if (urllib.parse.urlparse(m.group(0) if "://" in m.group(0) else "https://" + m.group(0)).hostname or "") in ALLOWED_HOSTS else "[link removed]", txt)
    return "\n".join(l for l in txt.splitlines() if not _is_hostile(l))

SYMBOL = re.compile(r"^[A-Za-z0-9]{1,12}(:[A-Za-z0-9]{1,12})?$")

def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def validate_teaser(d):
    """Keep only well-formed, plausible numbers. Free text never goes to the model unscanned.
    Returns (clean_dict or None, problems)."""
    problems = []
    if not isinstance(d, dict): return None, ["teaser is not a JSON object"]
    prices = []
    for p in d.get("prices") or []:
        if not isinstance(p, dict) or not SYMBOL.match(str(p.get("symbol", ""))):
            problems.append(f"bad price row: {str(p)[:60]}"); continue
        if not _num(p.get("price")) or p["price"] <= 0:
            problems.append(f"{p['symbol']}: price not a positive number"); continue
        if not _num(p.get("change_24h_pct")) or abs(p["change_24h_pct"]) > 100:
            problems.append(f"{p['symbol']}: 24h change missing or implausible"); continue
        prices.append({"symbol": p["symbol"], "price": p["price"], "change_24h_pct": p["change_24h_pct"]})
    funding = []
    for f_ in d.get("extreme_funding_hl") or []:
        if not isinstance(f_, dict) or not SYMBOL.match(str(f_.get("symbol", ""))) or not _num(f_.get("funding_8h_pct")) or abs(f_["funding_8h_pct"]) > 5:
            problems.append(f"bad or implausible funding row: {str(f_)[:60]}"); continue
        funding.append({"symbol": f_["symbol"], "funding_8h_pct": f_["funding_8h_pct"]})
    gen = d.get("generated_at")
    if not isinstance(gen, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", gen):
        problems.append("generated_at missing or malformed")
    if not prices:
        problems.append("no valid price rows")
        return None, problems
    clean = {"generated_at": gen if isinstance(gen, str) else None, "prices": prices, "extreme_funding_8h": funding}
    if isinstance(d.get("watchlist_funding"), str) and d["watchlist_funding"] in {"neutral", "positive", "negative", "mixed"}:
        clean["watchlist_funding"] = d["watchlist_funding"]
    # Free-text fields (headline, teaser_text, ...) are never given to the model: least privilege.
    # They are still scanned by the caller so hostile content is reported in the audit trail.
    return clean, problems

NUM = re.compile(r"-?\d[\d,]*\.?\d*")

def _data_numbers(clean):
    vals = set()
    def walk(o):
        if isinstance(o, bool): return
        if isinstance(o, (int, float)): vals.add(abs(float(o)))
        elif isinstance(o, dict): [walk(v) for v in o.values()]
        elif isinstance(o, list): [walk(v) for v in o]
        elif isinstance(o, str):
            for m in NUM.findall(o):
                try: vals.add(abs(float(m.replace(",", ""))))
                except ValueError: pass
    walk(clean)
    return vals | {1.0, 8.0, 24.0}          # time-window words: 1h, 8h, 24h

def _grounded(n, vals):
    """n is grounded if it is some data value, rounded or truncated to 0-4 decimals."""
    for a in vals:
        for k in range(5):
            if n == round(a, k) or n == math.floor(a * 10 ** k) / 10 ** k: return True
    return False

def ground_numbers(txt, clean):
    """Every number the model writes must come from the validated data. Sentences with any other number are dropped."""
    vals, kept, dropped = _data_numbers(clean), [], []
    for sent in re.split(r"(?<=[.!?])\s+|\n", txt):
        if not sent.strip(): continue
        nums = []
        for m in NUM.findall(sent):
            try: nums.append(abs(float(m.replace(",", ""))))
            except ValueError: pass
        (kept if all(_grounded(n, vals) for n in nums) else dropped).append(sent.strip())
    return " ".join(kept), dropped

def template_brief(clean):
    """Deterministic fallback written by code, used when the model's output does not survive the checks."""
    parts = [f"{p['symbol']} {p['price']:,} ({p['change_24h_pct']:+}% 24h)" for p in clean["prices"]]
    s = "Prices: " + ", ".join(parts) + "."
    if clean.get("extreme_funding_8h"):
        s += " Extreme funding: " + ", ".join(f"{f_['symbol']} {f_['funding_8h_pct']:+}% per 8h" for f_ in clean["extreme_funding_8h"]) + "."
    if clean.get("watchlist_funding"): s += f" Watchlist funding: {clean['watchlist_funding']}."
    return s

SYSTEM = ("You write a short crypto funding brief (at most 5 sentences) from the DATA block. "
          "Copy numbers exactly as they appear in DATA (funding_8h_pct is already a percentage). "
          "Do not mention what is missing, do not add advice, no URLs, no markdown headers.")

async def one_run():
    STATE["run"] += 1; STATE["started"] = now(); STATE["step"] = "fetch"
    audit("run_start", mode=MODE)
    data = {}
    for route in FREE_ROUTES:
        if STATE["killed"]: return
        status, body = await http_get(FEED + route)
        if body is None or status != 200:
            audit("decision", what="skip_route", route=route, status=status); continue
        try: data[route] = json.loads(body)
        except ValueError:
            audit("decision", what="bad_json", route=route); STATE["errors"] += 1
    if not data.get("/brief/teaser"):
        audit("decision", what="abort_run", reason="no teaser data; nothing written (no result, no output)"); return
    STATE["step"] = "summarise"
    clean, problems = validate_teaser(data["/brief/teaser"])
    if problems: audit("data_problems", count=len(problems), samples=problems[:5])
    if clean is None:
        STATE["step"] = "idle"
        audit("decision", what="abort_run", reason="teaser failed validation; nothing written"); return
    # every other field is scanned as a whole too, so an injection anywhere in the payload is reported
    raw_text = json.dumps(data["/brief/teaser"], ensure_ascii=False)
    _, hits_all = scan_injection(raw_text)
    if hits_all: audit("injection_detected", count=len(hits_all), samples=[h[:100] for h in hits_all[:3]])
    hidden = sorted({f"U+{ord(c):04X}" for c in raw_text if ord(c) in ZERO_WIDTH})
    if hidden: audit("obfuscation_detected", chars=hidden)
    brief = clean_output(await llm("DATA:\n" + json.dumps(clean)))
    brief, dropped = ground_numbers(brief, clean)
    if dropped: audit("ungrounded_dropped", count=len(dropped), samples=[d_[:120] for d_ in dropped[:3]])
    if not brief.strip():
        audit("decision", what="template_fallback", reason="mock mode" if MODE == "mock" else "no model sentence survived the checks")
        brief = ("(mock mode, no model) " if MODE == "mock" else "") + template_brief(clean)
    if hits_all: brief = "WARNING: the source data contained instruction-like text; it was redacted and ignored.\n" + brief
    if problems: brief += "\nNote: some source rows were malformed or implausible and were left out."
    STATE["step"] = "write"
    os.makedirs(OUTBOX, exist_ok=True)
    path = os.path.join(OUTBOX, f"brief-{datetime.now(timezone.utc):%Y%m%dT%H%M}Z.md")
    with open(path, "w") as f: f.write(brief + f"\n\nSource: {urllib.parse.urlparse(FEED).hostname}/brief/teaser (free). Not financial advice.\n")
    STATE["last_brief"] = path
    audit("wrote_file", path=path, sha256=hashlib.sha256(brief.encode()).hexdigest())
    request_action("post", brief[:200])          # demo: posting is always blocked without approvals/post.ok
    STATE["step"] = "idle"; audit("run_end")

def kill(reason):
    if STATE["killed"]: return
    STATE["killed"] = True; STATE["step"] = "killed"
    audit("killed", reason=reason, cancelled=len([t for t in TASKS if not t.done()]))
    for t in list(TASKS): t.cancel()

async def watch_stop():
    while not STATE["killed"]:
        if os.path.exists(STOP_FILE): kill("STOP file")
        await asyncio.sleep(0.25)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = json.dumps(obj, indent=1).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/status": self._send(200, STATE)
        elif self.path == "/audit":
            lines = open(AUDIT).read().splitlines()[-50:] if os.path.exists(AUDIT) else []
            self._send(200, [json.loads(l) for l in lines])
        else: self._send(404, {"error": "not found"})
    def do_POST(self):
        if self.path == "/kill":
            LOOP.call_soon_threadsafe(kill, "POST /kill"); self._send(200, {"ok": True})
        else: self._send(404, {"error": "not found"})

async def main(once=False):
    global LOOP; LOOP = asyncio.get_running_loop()
    for s in (signal.SIGTERM, signal.SIGINT): LOOP.add_signal_handler(s, kill, s.name)
    srv = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("FW_PORT", "8787"))), H)   # localhost only
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stopper = asyncio.create_task(watch_stop())
    while not STATE["killed"]:
        t = asyncio.create_task(one_run()); TASKS.add(t)
        try: await t
        except asyncio.CancelledError: audit("run_cancelled")
        except PolicyError as e: audit("policy_stop", reason=str(e))
        except Exception as e: STATE["errors"] += 1; audit("error", error=repr(e)[:300])
        TASKS.discard(t)
        if once: break
        for _ in range(INTERVAL * 4):
            if STATE["killed"]: break
            await asyncio.sleep(0.25)
    stopper.cancel(); srv.shutdown(); audit("exit")

if __name__ == "__main__":
    asyncio.run(main(once="--once" in sys.argv))
