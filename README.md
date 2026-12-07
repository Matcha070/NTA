# NTA — Network Troubleshooting Agent

**English** · [ภาษาไทย](README.th.md)

[![CI](https://github.com/Matcha070/NTA/actions/workflows/ci.yml/badge.svg)](https://github.com/Matcha070/NTA/actions/workflows/ci.yml)

A chat assistant for network problems that runs entirely on your own computer. Describe the symptom in plain
language ("games lag on the dorm Wi-Fi but not on my phone hotspot"). NTA plans an investigation, runs real
read-only measurements (ping, DNS, traceroute, latency per network segment, NAT type, bufferbloat…) and
explains the result in Thai for beginners, using a **local LLM** (Ollama + Qwen3).

- **Works when the internet doesn't** — the model runs locally, so the assistant still answers when your connection is down: the moment you need it most.
- **Grounded answers** — numbers come from tool output, a deterministic rule engine makes the diagnosis, and a fact-checker flags numbers the model made up.
- **Remembers measurements** — saves snapshots per network and monitors latency over hours, so it can compare *dorm vs hotspot* or find the worst hour of the night.
- **Security first** — no shell execution, strict input validation, confirmation before heavy or data-sharing tests, and a web UI locked to `127.0.0.1`.

## Demo

The "dorm vs hotspot" conversation from the [Docker lab](#evaluation-docker-fault-injection-lab), run through the web UI
(translated from Thai; in the lab the hotspot is deliberately the worse network):

```text
You: Why is gaming on the dorm network worse than on my phone hotspot?
NTA: ✅ list_snapshots → no saved measurements yet
     Which network are you on right now, dorm or hotspot?
You: Dorm. The game server is game.lab.test
NTA: ❌ run_test_suite(label=dorm, target=game.lab.test) → saved snapshot #1 (7 tools)
     ⏭️ run_test_suite(label=hotspot)  — blocked by code: "wait for the user to switch networks first"
     Please switch to your phone hotspot and tell me when you're ready.
You: Ready
NTA: ❌ run_test_suite(label=hotspot, target=game.lab.test) → saved snapshot #2
     ✅ compare_snapshots(dorm, hotspot)
        To router (A): dorm better (0.056 vs 36.45 ms) · To internet (B): dorm better (0.091 vs 67.2 ms)
     Summary: the dorm network has far lower latency to both the router and the internet…
```

The ❌ on each suite is one expected failed check (TCP 443 on a game server that only listens on 7777).
The web UI streams every tool call as it runs, asks before ⚠️ tests with *Run / Don't run* buttons, and has a
history page with saved snapshots and a monitor graph (median, p95, "slow" threshold, red bands for rounds with no reply).

## Quick start (Windows / PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
ollama pull qwen3:8b          # needs Ollama: https://ollama.com
nta web                       # web chat at http://127.0.0.1:8765
```

| Command | What it does | Uses AI |
|---|---|---|
| `nta check [host] --summary` | "Can't connect" checks, bottom-up: IP → Wi-Fi → gateway → ping router / internet → captive portal → DNS → TCP 443 → HTTPS, then a verdict | No |
| `nta perf [host] --summary` | "Slow / laggy" checks: Wi-Fi, local usage, latency + jitter per segment (A: to router, B: to ISP, C: to server), DNS speed, NAT/UDP | No |
| `nta suite --label dorm [host]` | Standard measurement set, saved as a snapshot | No |
| `nta compare dorm hotspot` | Compare the latest snapshots of two networks | No |
| `nta monitor` / `nta monitor-results` | Measure every N minutes for hours, then summarise by hour | No |
| `nta tool <name>` | Run one tool (`--explain` adds a beginner explanation) | No |
| `nta chat` / `nta web` | Chat with the agent in the terminal or the browser | Yes |

Linux and macOS are supported too (tool output is parsed per OS); development and the lab target Windows + Linux.

## Architecture

```mermaid
flowchart TD
    U([User]) <--> UI["Chat UI<br/>nta chat (Typer + Rich) · nta web (FastAPI + SSE)"]
    UI <--> S["ChatSession<br/>history + context compaction"]
    S <--> DB[("Measurement store<br/>SQLite: snapshots, monitor samples")]
    S <--> L["Agent turn loop<br/>local LLM via Ollama (OpenAI-compatible API)"]
    L --> T["Tool layer: 25 read-only tools in 5 groups<br/>(core always on, others enabled on demand)"]
    L --> KB["Knowledge base<br/>28 beginner pages, keyword search (Thai has no spaces between words)"]
    L --> R["Rule engine (no AI)<br/>diagnose tool + offline fallback"]
    T --> V["validation.py (every input) · confirm (⚠️ tools) · subprocess as a list, never a shell"]
```

Design decisions worth knowing:

1. **Local LLM (Ollama).** A cloud-only agent fails exactly when the network is down. Local means offline, free,
   and network details (IP addresses, Wi-Fi names) never leave the machine.
2. **The rule engine decides, the LLM explains.** In evaluation the small model sometimes skipped the right tool and
   guessed. A deterministic engine (12/12 in the lab) now runs the standard checks and states the root cause; the
   LLM turns it into a beginner-friendly answer.
3. **Lazy tool groups.** A 4–8B model gets confused by 25 tools at once, so it starts with a small core set and calls
   `enable_tools("performance")` when it needs more.
4. **Guards in code, not just in the prompt.** Ollama silently drops the oldest messages (the system prompt) when the
   context is full, so every safety rule is enforced in Python: validation, limits, confirmations, ≤ 15 tool calls
   per message, "switch networks before measuring again", required-argument checks.
5. **Measurement memory.** Snapshots and monitor samples let the agent compare networks and times — something a
   plain chat cannot do.

## Security design

NTA runs commands on your machine, so the design assumes the model *and* other web pages may misbehave.

| Risk | Defence |
|---|---|
| Command injection through a target name | Commands are built as argument lists (never `shell=True`); every target must be a valid IPv4/IPv6 address or RFC 1123 hostname |
| Runaway or abusive measurements | Hard limits: ping count 1–10, ≤ 30 hops, one port at a time, subprocess timeout ≤ 30 s, monitor ≤ 24 h and at most every 5 min, ≤ 15 tool calls per message |
| Using data or sharing information without consent | Speed test, bufferbloat test, public-IP lookup and background monitoring ask the user **every time** (default answer: no) |
| Changing the system | No tool modifies anything: no DNS flush, no route changes, no interface restarts |
| Other machines on the dorm Wi-Fi using the web UI | Server bound to `127.0.0.1` only; there is deliberately no `--host` option |
| DNS rebinding (a malicious site resolving to 127.0.0.1) | Requests must carry `Host: 127.0.0.1` or `localhost` |
| CSRF (another open tab posting to the local server) | Non-GET requests must come from the same `Origin` |
| Clickjacking the ⚠️ confirm button | CSP `frame-ancestors 'none'` |
| XSS from model or tool output | Text is inserted with `textContent` only; CSP `script-src 'self'`; a test scans the static files for `innerHTML`, inline scripts and `on*=` handlers |
| Advice that breaks someone else's network rules | The agent suggests what the user may do and helps write a report for the network admin instead of bypassing firewalls |

Security-relevant tests were mutation-checked: each defence was removed on purpose and a test had to fail.

## Evaluation: Docker fault-injection lab

`lab/` is a sealed Docker network (home router, a worse "phone hotspot", DNS, web, game server, a fake internet on
documentation IP ranges) where `lab/scenarios.py` breaks one thing on purpose with `tc netem` and `iptables`
(DNS down, wrong DNS answer, blocked port, HTTP 500, no gateway, blocked UDP, LAN jitter, slow ISP, far server,
slow DNS, bufferbloat, low bandwidth). A scripted user then chats with NTA and the answer is graded by reading it.

**Rule engine (no AI): 12/12 root causes correct.**

**AI chat (qwen3:8b):**

| Round | Change | Correct root cause (of 12) | Report card made |
|---|---|---|---|
| 1 | Baseline agent | 7 | 0/13 |
| 2 | Enable tool groups from the symptom, nudge for a report | 9 (+½) | 9/13 |
| 3 | Clearer tool messages, "game" alone no longer opens NAT tools | 8 | 7/13 |
| 4 | Rule engine as a `diagnose` tool, run automatically; AI explains | **10** | 12/13 |

The comparison scenario (dorm vs hotspot) passed in every round. Rounds 1–3 swung by ±2 between runs because the model
chose tools differently; most errors were "didn't call the right tool, guessed instead". The two remaining misses in
round 4 need ⚠️ tools (bufferbloat and speed tests) that require the user's permission, so `diagnose` does not run
them. Full per-scenario table (Thai): [README.th.md](README.th.md).

## Testing

- **1149 tests** (`pytest`): parsers with real command output from each OS, dangerous-input validation, statistics,
  rule engine branches, scripted agent conversations with a fake LLM client, the SQLite store, and the web app.
- No real network or Ollama calls in tests, so they run the same anywhere — **CI** runs ruff + pytest on Ubuntu
  (Python 3.11, 3.12) and Windows (3.12) for every push.
- Manual integration on a real machine, and end-to-end evaluation in the Docker lab.

## Limitations

- Small local models still vary from run to run; each evaluation round was run once.
- The AI asks about ⚠️ tests in text instead of calling them, so bufferbloat / low-bandwidth cases are missed in chat
  (the rule engine and `nta perf` still cover them).
- Ollama's default context here is 4096 tokens; long tool output can push the system prompt out — which is why the
  safety rules live in code.
- Explanations are in Thai (the target users); the code and commands are in English.

## Project layout

```text
src/nta/
  tools/      read-only measurement tools (connectivity, performance, nat, history)
  rules/      rule engine (no AI)
  agent/      chat session, tool schemas, fact / language checks, LLM client
  web/        FastAPI app, chat bridge, static page (no build step, no external scripts)
  store.py    SQLite snapshots + monitor samples
  validation.py, confirm.py   safety gates
docs/kb/      knowledge base (28 pages)
lab/          Docker fault-injection lab, scenarios, evaluation driver
tests/        pytest suite
```

Built step by step as a learning project; the full plan is in [plan.md](plan.md) (Thai).
