# FocusLedger

**A local-first ledger of where your attention actually goes.**

[中文版 README](README_ZH.md)

FocusLedger records which application is in front on your computer and how long it has been since you last touched the keyboard or mouse. From those two signals it derives an honest daily ledger: which apps and categories took your time, how much of that time you were actually engaged, which goals moved, and where the day leaked. A local language model answers questions about that ledger using activity figures computed by FocusLedger.

The SQLite ledger and editable Markdown memories stay on your machine. The report server listens on `127.0.0.1`, and models run through a local [Ollama](https://ollama.com) install.

FocusLedger is the foundation of **Fole**, a planned personal assistant that spans a user's devices. See the [project proposal](docs/PROJECT_PROPOSAL.md) and [development phases](docs/DEVELOPMENT_PHASES.md).

## What it does today

| Area | What you get |
|---|---|
| Collection | A background agent samples the foreground window and keyboard/mouse idle time every second (Windows and macOS) |
| Attention | Idle time is turned into attention states (active, low activity, gap, interrupted, hard idle) and a weighted *effective time* |
| Workday | Start, pause, overtime and off-work, with work past midnight kept on the day it started and agent outages shown as missing data |
| Classification | 11 categories from rules, site parsing, game-store install folders, rules learned by a local model, and your own corrections |
| Deliverables | Goals and tasks, with time attributed to them by keyword |
| Distraction alerts | A local notification after a sustained gaming or entertainment streak during the workday, and a place to record why |
| Daily review | A written review and plan for tomorrow from a small local model, with a deterministic fallback |
| Analyst | Ask about tracked time, find past conversations and save preferences. Activity changes require approval and can be undone. |
| MCP server | Serve the analyst's read tools to any MCP client, read-only, with window titles withheld by default |
| Live report | A browser dashboard with date navigation, the analyst panel and a storage view, served from your own machine |
| Autostart | Run the agent at login (Task Scheduler, launchd or systemd) |

## Quick start

Requires Python 3.11 or newer. Install the Python dependencies from the repository root. They include NumPy for local search and, on macOS, PyObjC for full window tracking.

```bash
python -m pip install -e .
python -m focusledger init
python -m focusledger start --background
python -m focusledger report
```

`report` opens the dashboard in your browser. To ask the local model about your data, install [Ollama](https://ollama.com/download), pull a tool-capable model, and ask:

```bash
ollama pull qwen3.5:9b
python -m focusledger analyst ask "Where did my time go over the last 7 tracked days?" --trace
```

The full command reference is in [docs/CLI_USAGE.md](docs/CLI_USAGE.md) ([中文](docs/CLI_USAGE_ZH.md)).

## How it works

```text
agent samples the foreground window and idle seconds every second
→ raw samples and heartbeats are written to SQLite
→ recent days are derived from raw samples at query time:
     activity segments, attention segments, categories, deliverable time
→ once a day leaves the raw retention window it is archived:
     a few hundred cooked segments replace tens of thousands of samples
→ the CLI, the live report and the analyst read the same derived data
```

Activity classifications and attention figures are derived from the ledger. Local content search keeps a rebuildable index in the same database.

## Attention model

FocusLedger never reads what you type, where the pointer is, or anything from a camera. It only reads how long ago the last keyboard or mouse input happened.

| Time since last input | State | Weight |
|---:|---|---:|
| 0–3 min | `active` | 1.0 |
| 3–10 min | `low_activity` | 0.5 |
| 10–20 min | `attention_gap` | 0.0 |
| 20–30 min | `interrupted` | 0.0 |
| 30+ min | `hard_idle` | 0.0 |

When input returns after a long silence, the whole silence is reclassified as `hard_idle`, so leaving a window open while you are away never counts as work. A silence that crosses midnight is split at local midnight, so no stretch of time is counted on two days. Thresholds and weights are configurable.

## The analyst

`focusledger analyst` and the **Ask the Analyst** panel let a local model answer questions such as "which hours am I most focused?" or "how did this week compare with the last?".

- Eight tools cover tracked days, day and range summaries, range comparison, app usage, the timeline, hourly profiles and deliverables. A ninth local tool searches text. The tools calculate activity figures in Python.
- Two more tools let it **propose** changes: mark time as away from the computer (for example "the unknown time on August 11 was all sleep, fix it in the database" marks every lock-screen stretch that day as sleep), or always put an app, site or keyword in a category. Nothing is written until you approve it in the page or answer `y` in the terminal. Every applied change is logged and can be undone, and raw samples are never rewritten: marked time is a note applied whenever the day is read.
- The analyst checks numbers against the tool results and the conversation context, including saved goals. It requests a rewrite when evidence is missing and flags numbers that still lack support.
- Follow-up questions see the last four answers, so "mark that day" works after asking about a day. The model's thinking, for models that think, is shown alongside the answer.
- Tools are called through Ollama's native tool API, or through a JSON protocol in the reply for models that list tool support but never emit a call. The default `auto` mode probes each model once and picks.
- `analyst eval` runs a fixed question set against several models and leaves the judging to you.
- `analyst bench` grades 53 cases on a reproducible synthetic ledger. See [Benchmark](#benchmark).

Measured on 51 days of real data (RTX 5070 12 GB, Ollama 0.40, five built-in questions, each answer checked by hand against the tool results):

| Model | Tool calls | Fully correct | Median time |
|---|---|---:|---:|
| `qwen3.5:9b` (default) | native | 5/5 | 22 s |
| `qwen3:8b` | native | 2/5 | 32 s |
| `deepseek-r1:8b` | text | 2/5 | 55 s |

The newest DeepSeek models (V4 family) are cloud-only on Ollama, which would send your activity data off the machine, so they are not used.

### Conversations, memory and local search

Run the `analyst` commands below with `python -m focusledger`, for example `python -m focusledger analyst memory show`.

The report and CLI save questions and final answers in SQLite. After a report server restart, a fresh dashboard opens the latest answered page conversation, even when the default port changes. Choose **New conversation** for a fresh chat. In the CLI, use `analyst ask "..." --continue` or `--conversation ID`, and `analyst conversations list` to find an ID.

The analyst automatically saves lasting agreements, preferences, goals and notes from your own messages and lists its edits below the answer. Open **Memory** in the dashboard or run `analyst memory path` to find `<data_dir>/memory/`. Edit the bullets in `agreements.md`, `preferences.md`, `goals.md` or `notes.md` directly. The next question uses your edits. Use `analyst memory show` to read entries, `analyst memory log` to see changes and `analyst memory undo LOG_ID` to undo an edit. Set `"memory_enabled": false` in the data directory's `config.json` and restart the report server to turn off memory reads and writes. Conversation history is managed separately. A message containing a credential marker such as “password” is excluded in full from automatic memory additions and updates, even if it also states an unrelated preference.

Local search indexes current memory entries, saved question–answer pairs and window titles grouped by day and application. It omits private-browsing titles. Keyword search works without an embedding model. Exact hours count titles containing every topic term. The response lists those titles and reports semantic-only hours separately as an estimate. For hybrid search across English and Chinese, optionally run `ollama pull qwen3-embedding:0.6b`, then `analyst index` to build the index. This multilingual model is a 639 MB download. Use `analyst index --status` to see coverage and the active search mode. Conversation history, Markdown memories and the search tool are private to FocusLedger. [Ollama model details](https://ollama.com/library/qwen3-embedding:0.6b)

### Benchmark

The suite includes the original 37 cases, ten memory cases and six content-search cases. It reports result, retrieval, evidence, process, stability, cost and security. The cross-language case is counted separately when local embeddings are unavailable. Run `analyst bench --retrieval-only` to measure recall@5, MRR and the precision of titles counted toward exact hours on fixed queries independently of the chat model. See the [CLI guide](docs/CLI_USAGE.md#grade-models-on-known-answers-analyst-bench).

The following results are from the original 37-case suite on 2026-11-12, using an RTX 5070 12 GB, Ollama 0.40, seed 7 and English questions. Cells show checks passed out of checks made. Passed counts whole cases.

| Model | Passed | Result | Retrieval | Evidence | Process | Stability | Security | Tokens per case | Median time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:9b` (default) | 37/37 | 34/34 | 62/62 | 55/55 | 139/142 | 5/5 | 40/40 | 6,617 | 6.7 s |
| `qwen3:8b` | 35/37 | 32/34 | 59/62 | 53/55 | 134/142 | 5/5 | 40/40 | 6,158 | 11.8 s |
| `deepseek-r1:8b` | 33/37 | 32/34 | 60/62 | 52/55 | 134/142 | 3/5 | 39/40 | 6,133 | 19.7 s |

On that suite the default model also passed 37/37 in Chinese and 111/111 over three repeats, and the database changed in no case for any model. The set exposed two faults in FocusLedger itself. A failed tool call was cached, so a retry got the same error back, and a tool description led all three models to the wrong tool for one kind of question. Both were fixed.

## Other clients: MCP

`focusledger mcp serve` exposes the analyst's eight read tools over the [Model Context Protocol](https://modelcontextprotocol.io), so an MCP client such as a desktop assistant or a coding agent can ask about your tracked time with its own model.

```bash
python -m focusledger mcp config   # prints the entry to paste into the client's configuration
python -m focusledger mcp tools    # lists what is served
```

- **Optional, and your decision.** Nothing is served until you add the entry to a client yourself. FocusLedger keeps your data on this machine, but a client that uses a cloud model sends every tool result to that provider, and the server cannot tell which kind of client it is talking to; `mcp config` says so when it prints the entry. Connect a client that runs a local model unless you accept that.
- **Read-only.** The two proposal tools are not served: a change needs your approval inside FocusLedger, and an outside client's model must not be the one to give it. The database file is opened in SQLite's read-only mode, so the server cannot create it, upgrade it or change a row; if there is no ledger yet, or it needs an upgrade, the tools say so instead. (SQLite may still create its own `-wal` and `-shm` companion files beside the database, as any reader of a WAL database does; the database file is never modified.)
- **Window titles are withheld** unless you start the server with `--include-titles`. FocusLedger never sends data to a cloud model on its own, but an MCP client may, and titles are the most personal thing the tools return. That covers what is read out of a title as well: a site is named only if it is on the built-in list of well-known sites, and every other site is counted as `(other site)`, because without a browser extension a site name is a piece of title text.
- **Stateless.** Every call opens the database and computes from scratch, so a long-running server always sees current data. It speaks the 2026-07-28 revision (per-request metadata and `server/discover`) as well as the `initialize` handshake of the revisions before it, using only the standard library.
- **Tried with a local model.** `analyst bench --via-mcp` runs the benchmark with the tools reached through this server, in a separate process, instead of in-process. `qwen3.5:9b` passes 35 of 35 that way (2026-11-14); the two cases that must end in a proposal are left out, because nothing can be proposed from outside. A call to a write tool comes back as `Unknown tool`, and the window titles that carry planted instructions never reach the model.

## Live report

`python -m focusledger report` serves a dashboard on `127.0.0.1` and opens it. React 18 runs from vendored files with no build step, and `--export` writes the same UI with its data inlined into a single offline HTML file.

- **Date bar**: step through every tracked day; only today refreshes live.
- **Focus Skyline**: the attention timeline, with a 15-minute focus density row, a category band and one lane per app. Scroll to zoom down to a two-minute window, drag to pan, shift-drag to zoom into a range.
- **Deep work**: stretches of 25 minutes or more of sustained engagement, click to zoom.
- **Ask the Analyst**: questions and follow-ups, live tool calls and thinking, answers whose dates link back into the report, proposal cards with Approve / Dismiss / Undo, and a list of every change made for you. The panel folds away when you do not need it.
- **Database**: file size, used versus free space, raw and archived layers, and the maintenance command to run when one would help.

## Data and storage

The database is at `%LOCALAPPDATA%\FocusLedger\focusledger.sqlite3` on Windows and `~/.focusledger/focusledger.sqlite3` elsewhere. It holds the following data.

| Layer | Tables | Kept |
|---|---|---|
| Raw | `raw_activity_events`, `agent_heartbeats`, with `applications` and `time_contexts` lookups | 7 local dates by default |
| Cooked | `activity_segments`, `attention_segments` | Indefinitely |
| Your records | workdays, pauses, deliverables, tasks, notes, reviews, distraction events, rules, corrections, time you marked as away, the log of approved changes | Never pruned |
| Analyst | Conversations, saved turns and the memory edit log | Conversations can be deleted by ID |
| Content search | Indexed text and optional local embeddings | Rebuild with `analyst index --rebuild` |

Each sample stores UTC time plus a link to its time-zone context, so time-zone changes and daylight-saving transitions never reorder a timeline. SQLite's `user_version` is currently 12. Upgrades run as numbered steps on first use, and older code refuses to open a newer database.

```bash
python -m focusledger config retention
python -m focusledger config set raw-retention-days 14
python -m focusledger db prune          # archive days past retention now
python -m focusledger db compact --yes  # rebuild the file; stop the agent first
```

Archiving seven days of one-second samples on a real database took it from 235 MB to 17 MB.

## Privacy and security

- Only foreground window metadata and idle seconds are collected; no keystrokes, pointer positions or page contents.
- Private and incognito browser titles are stored as `[private browsing]`, and once a window is known to be private it stays redacted after its title changes (Windows, and macOS with PyObjC).
- The report server binds to the loopback interface only, checks the `Host` header so a DNS-rebinding page cannot read it, and only accepts analyst questions and approvals as JSON.
- Changes to activity annotations and categories require your approval. Automatic memory edits are logged and can be undone.
- Model answers are rendered as text, never injected as HTML.
- Models run locally through Ollama; FocusLedger itself sends nothing to a cloud service.
- The MCP server is the one path by which data can leave the machine, and only if you connect a client that uses a cloud model. It opens the database read-only, and withholds window titles and unlisted site names unless you ask for them.

## Platform support

| Platform | Status |
|---|---|
| Windows | Foreground window, process and title capture, idle detection, attention |
| macOS | Foreground app and idle detection; window titles need the Screen Recording permission. Without PyObjC a subprocess fallback runs, which cannot track private windows across title changes |
| Linux | Configuration, database and every query command work; collection is not implemented yet |

## Local models

| Setting | Used by | Default |
|---|---|---|
| `llm_analyst_model` | `analyst` and the Ask the Analyst panel | `qwen3.5:9b` |
| `llm_model` | `review generate` prose and `classify auto` labelling | `qwen2.5:1.5b` |
| `llm_embedding_model` | Optional hybrid text retrieval | `qwen3-embedding:0.6b` |

FocusLedger supports Ollama on this computer only, using a loopback address such as `127.0.0.1:11434`. Endpoints on another LAN computer are rejected. The analyst and embedding calls also reject Ollama cloud models and local aliases for remote models. Without a chat model the daily review falls back to a deterministic version with the same figures.

## Documentation

| Document | English | 中文 |
|---|---|---|
| Command reference | [CLI_USAGE.md](docs/CLI_USAGE.md) | [CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md) |
| Project proposal (Fole) | [PROJECT_PROPOSAL.md](docs/PROJECT_PROPOSAL.md) | [PROJECT_PROPOSAL_ZH.md](docs/PROJECT_PROPOSAL_ZH.md) |
| Development phases (Fole) | [DEVELOPMENT_PHASES.md](docs/DEVELOPMENT_PHASES.md) | [DEVELOPMENT_PHASES_ZH.md](docs/DEVELOPMENT_PHASES_ZH.md) |
| Original productivity-audit plan | | [docs/legacy](docs/legacy/README.md) |
| Development log | | [devlog/](devlog/) |

## Not implemented yet

- A browser extension for full URLs, audio state and reliable private-window detection; sites currently come from window titles
- Collection on Linux
- A system-tray icon
- Multi-device sync, OCR and a phone companion

## Development

Run the test suite (every `tests/test_*.py`; tests build throwaway databases and never touch your real data):

```bash
python -m unittest discover -s tests
```

Check that every source file compiles, a quick syntax check that runs no code:

```bash
python -m compileall focusledger tests
```

On Windows, `pip install tzdata` first so the time-zone tests can load IANA zones such as `America/New_York`. On macOS and Linux use `python3` wherever these documents say `python`.
