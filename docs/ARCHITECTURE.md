# FocusLedger architecture

[Simplified Chinese](ARCHITECTURE_ZH.md) · [Project overview](../README.md) · [CLI guide](CLI_USAGE.md) · [Source](../focusledger/)

## Run the two processes

```bash
python -m focusledger start --background
python -m focusledger report
```

[Install first](../README.md#first-installation) if needed. The first command starts a writer. The second runs the dashboard on the loopback interface. Both use the same SQLite file. The dashboard can inspect older days while the collector is stopped. Closing the browser tab leaves both processes running. Press `Ctrl+C` in the report terminal to stop serving and use `python -m focusledger stop` to request collector shutdown.

![FocusLedger from foreground activity to the SQLite ledger and its three interfaces](images/architecture.svg)

## Optional sources in the workspace

| Entry point | Read and storage path | Scope |
|---|---|---|
| Sensor controls | `services/sensors.py` registers status, summaries, grants and commands. | Overview applies the grants. `proactive.py` uses local summaries. Tray alerts require opt-in. |
| Mail | `outlook_bridge.py` reads selected classic Outlook stores on demand. `mail_sensor.py` keeps timestamps, directions and deduplication keys per alias. | `mail_reader.py` reads titles and text on request. Mail answers stay out of saved dashboard conversations. Mail MCP runs separately. |
| Windows screens | `screenshots.py` compares frames per display, compresses them and protects image bytes with DPAPI. `screen_events.py` stores confirmed notes separately. | The dashboard exposes controls and status. Local OCR runs on request in the viewer. Notes and external archives have independent retention. |
| Bank CSV | `personal_timeline.py` validates transaction IDs and persists protected records only on explicit import. | Selected sources in the observations CLI only. No AI, MCP or dashboard access. |

Paths start under `focusledger/`. Plan backup and deletion separately for side databases, images and notes.

## Windows sign-in and notification area

```mermaid
flowchart TD
    A["Current user signs in"] --> B["FocusLedgerAgent scheduled task"]
    B --> C["pythonw · tray"]
    D["Desktop shortcut · tray --open"] --> E["Open or signal the existing tray"]
    E --> F["Dashboard · 127.0.0.1"]
    C --> G["Collector thread"]
    H["CLI · start"] --> I{"Per-ledger collector lock"}
    G --> I
    I -->|Busy| J["Skip duplicate collection"]
    I -->|Acquired| K{"Paused?"}
    K -->|Yes| L["Heartbeat only, skip sensors"]
    K -->|No| M["Read foreground window and idle time"]
    L --> K
    M --> K
```

1. The [login task](../focusledger/services/autostart.py) runs in the current user's interactive session. It records the interpreter, project and data directories, runs on battery and has no execution deadline. Windows retries a failed task up to three times at one-minute intervals.
2. The [tray](../focusledger/windows.py) uses Windows events scoped to the ledger and desktop session. Opening the dashboard again signals the existing tray. The first request starts a loopback server on an ephemeral port. It lives until tray exit, even after the tab closes.
3. [Collector controls](../focusledger/agent/control.py) use an OS file lock that releases when the owner exits. An empty lock file can remain after shutdown. SQLite settings retain the pause deadline across restarts.
4. The [sampling loop](../focusledger/agent/runner.py) checks controls before reading sensors. Individual sample errors generate an error heartbeat and polling continues. For unhandled worker exceptions the tray waits 5, 20 and 60 seconds before retries. Normal stops, explicit exits and duplicate launches do not trigger retries. Standalone CLI processes remain independent of tray supervision.

[Setup and controls](CLI_USAGE.md#15-start-at-login) · [Regression tests](../tests/test_desktop.py)

## Follow one sample

Suppose the editor is in front at 14:00. By 14:05 the user has stopped typing but the window is still open. The window tells us **which app was visible**. The idle timer tells us **how long it has been since input**. Neither signal establishes whether the user was reading or away.

| Stage | What happens | Source |
|---|---|---|
| 1. Dispatch | `cmd_start` initializes the config and applies pending schema migrations. The background flag launches a separate Python process. | [CLI](../focusledger/cli.py) · [Initialization](../focusledger/cli_support.py) |
| 2. Sample | `run_agent` polls the active window and idle seconds. The default interval is one second. A heartbeat tracks collector health. | [Runner](../focusledger/agent/runner.py) · [Heartbeat](../focusledger/agent/heartbeat.py) · [Windows](../focusledger/platform/windows.py) · [macOS](../focusledger/platform/macos.py) |
| 3. Store | `record_activity_snapshot` calls `sanitize_snapshot` before inserting the event. The row references an application and the time-zone context at capture. | [Privacy](../focusledger/services/privacy.py) · [Activity](../focusledger/services/activity.py) · [Schema](../focusledger/db/schema.sql) |
| 4. Derive | For each day, `day_segments` uses raw rows when present and archived intervals otherwise. It applies absence annotations to the attention intervals. | [Activity](../focusledger/services/activity.py) · [Policy](../focusledger/services/attention.py) · [Retention](../focusledger/services/retention.py) |
| 5. Interpret | Rules classify apps and sites, corrections adjust categories and keywords attribute time to deliverables. Unobserved time can remain missing. | [Classification](../focusledger/services/classify.py) · [Workdays](../focusledger/services/workday.py) · [Deliverables](../focusledger/services/deliverables.py) |
| 6. Present | `build_report_data` prepares the selected date. The browser asks the local server for updates. Export writes a self-contained HTML snapshot that can contain private data. | [Report](../focusledger/services/report.py) · [HTTP server](../focusledger/server/app.py) · [React UI](../focusledger/server/static/app.js) |

### Workdays and distraction alerts

The timeline follows **local calendar dates**. An active **workday** can continue past midnight. Starting the collector and declaring a workday are separate operations.

In an active or overtime workday, [`_check_distraction`](../focusledger/agent/runner.py) feeds a category and the configured polling interval to [`DistractionTracker.observe`](../focusledger/services/alerts.py). Changing category resets the streak. Defaults are 10 minutes of gaming, 15 minutes of entertainment and a 15-minute cooldown per kind. A reminder creates an event, which the user can label later. This rule counts consecutive category samples independently of the idle weights below. It needs no model.

### Retention

By default the raw window includes today and six preceding local dates. [`apply_retention`](../focusledger/services/retention.py) converts each older day to activity and attention segments and removes the corresponding raw events in the same transaction. The output is a historical summary. Changing today’s idle thresholds cannot recover individual samples for an archived day.

## Attention model

The attention model uses seconds since keyboard or mouse input. Each threshold starts a new interval with the weight shown below.

| Time since last input | State | Weight |
|---:|---|---:|
| 0–3 min | `active` | 1.0 |
| 3–10 min | `low_activity` | 0.5 |
| 10–20 min | `attention_gap` | 0.0 |
| 20–30 min | `interrupted` | 0.0 |
| 30+ min | `hard_idle` | 0.0 |

**Example.** Ten minutes of intervals recorded as `active` and six as `low_activity` contribute 10 × 1 + 6 × 0.5 = **13 minutes** of effective time. Treat this as an estimate of interaction time. A long idle period can be reclassified as `hard_idle` when input resumes. Local midnight splits intervals. Thresholds and weights are configurable.

## Data and storage

The database is at `%LOCALAPPDATA%\FocusLedger\focusledger.sqlite3` on Windows and `~/.focusledger/focusledger.sqlite3` elsewhere. It holds the following data.

| Layer | Tables | Kept |
|---|---|---|
| Raw | `raw_activity_events`, `agent_heartbeats`, with `applications` and `time_contexts` lookups | 7 local dates by default |
| Archived | `activity_segments`, `attention_segments` | Indefinitely |
| Your records | workdays, pauses, deliverables, tasks, notes, reviews, distraction events, rules, corrections, time you marked as away, the log of approved changes | Never pruned |
| Analyst | Conversations, saved turns and the memory edit log | Conversations can be deleted by ID |
| Content search | Indexed text and optional local embeddings | Rebuild with `analyst index --rebuild` |

Each sample stores UTC time plus a link to its time-zone context, so time-zone changes and daylight-saving transitions never reorder a timeline. SQLite's `user_version` is currently 12. Upgrades run as numbered steps on first use, and older code refuses to open a newer database.

For backup, pruning and compaction see section 18 of the [CLI guide](CLI_USAGE.md). An earlier seven-day archive reduced one database from 235 MB to 17 MB. Savings depend on activity patterns.

## Live report

`python -m focusledger report` serves a dashboard on `127.0.0.1` and opens it. React 18 runs from vendored files with no build step, and `--export` writes the same UI with its data inlined into a single offline HTML file.

- **Date bar**: step through every tracked day; only today refreshes live.
- **Focus Skyline**: the attention timeline, with a 15-minute focus density row, a category band and one lane per app. Scroll to zoom down to a two-minute window, drag to pan, shift-drag to zoom into a range.
- **Deep work**: stretches of 25 minutes or more of sustained engagement, click to zoom.
- **Ask the Analyst**: questions and follow-ups, live tool calls and thinking, answers whose dates link back into the report, proposal cards with Approve / Dismiss / Undo, and a list of every change made for you. The panel folds away when you do not need it.
- **Database**: file size, used versus free space, raw and archived layers, and the maintenance command to run when one would help.

## Follow one question

Ask “Which app took the most time today?” with `--trace`. Here is one possible route. The exact calls depend on the model.

1. The [CLI](../focusledger/commands/analyst_cmd.py) or [dashboard](../focusledger/server/app.py) hands the question to [`analyze`](../focusledger/services/analyst.py). [`context.assemble`](../focusledger/services/context.py) selects memory, recent turns and the available tool schemas.
2. A local [Ollama model](../focusledger/services/llm.py) can request `list_days` followed by `day_summary`. Python executes each request and returns the result to the model. A successful repeated read can use the cache within this answer. Failed calls can be retried.
3. `ungrounded_numbers` compares numbers in the draft with available sources. The loop can ask for a rewrite and flag remaining discrepancies. Matching a number to a source does not prove the explanation is correct.
4. If you follow up with “Classify this app as gaming,” the model can propose `correct_category`. [`changes.apply`](../focusledger/services/changes.py) handles approval-backed writes. Undo uses the change log. `mark_absent` creates an annotation over the timeline. Neither operation rewrites raw events.

### Where a question runs

The [job scheduler](../focusledger/server/analyst_jobs.py) selects the date and route once. A mail question uses the mail reader. Daily and weekly reviews use local calculations. An eligible screenshot review checks its own permissions and requires a local visual model. Other questions enter the general analyst.

| Responsibility | Implementation |
|---|---|
| Resolve the model protocol and validate tool-call syntax | [Protocol](../focusledger/services/harness/protocol.py) |
| Limit model rounds and retries, deliver tool results | [Runtime](../focusledger/services/harness/runtime.py) |
| Check the public tool list and reuse successful reads within one answer | [Dispatch](../focusledger/services/harness/dispatch.py) and [tool definitions](../focusledger/services/harness/tools.py) |
| Check numerical evidence and describe pending approvals | [Grounding](../focusledger/services/harness/grounding.py) and [response](../focusledger/services/harness/response.py) |
| Store final turns and curate memory from user statements | [Memory](../focusledger/services/harness/memory.py) |

The live dashboard and offline HTML report load the same timeline, panels, answers and conversation scripts in [dependency order](../focusledger/services/report.py). Only the live page loads the workspace and dictation scripts. The [browser test](../tests/browser_smoke.py) checks both delivery modes with synthetic activity.

The [event interface](OBSERVATIONS.md#reconstruct-events-offline) runs separately from the live analyst and has no automatic memory writes.

### Who can change what?

| Path | Reads or produces | Write boundary |
|---|---|---|
| Dashboard and CLI | Time summaries, timeline, goals, daily reviews | Explicit commands manage workdays and goals. The collector writes samples independently. |
| Local analyst | Eight ledger queries and local text search | Two activity proposal tools. Approval precedes the edit. |
| Conversation memory | [Saved turns](../focusledger/services/conversations.py) and [Markdown entries](../focusledger/services/memory.py) | [Automatic curation](../focusledger/services/memory_curator.py) has its own edit log, undo and off switch. |
| External MCP | Five or nine tools selected at startup | [Read-only database access](../focusledger/services/mcp.py), [field filtering](../focusledger/services/mcp_privacy.py) and a separate [audit log](../focusledger/services/mcp_audit.py). No access to conversations, memory files or edit tools. |

The local analyst supports native tool calls and a text JSON protocol. The default `auto` setting probes the model. This lets you test a different model against the same ledger and tools.

### Analyst tool loop

```mermaid
flowchart TD
    question["Your question"] --> context["Selected memory<br/>Up to four prior Q&A turns"]
    context --> model["Local model"]
    model -->|Query| tools["8 ledger tools<br/>and local text search"]
    tools -->|Results| model
    model -->|Draft| check["Check numbers against<br/>tool results and context"]
    check -->|Request a rewrite| model
    check --> answer["Final answer<br/>Flag unsupported numbers"]
    model -->|Propose an activity edit| approval["User approval"]
    approval -->|Approved| write["Apply and log the edit<br/>Undo available"]
    answer -->|Afterward| curate["Review your messages<br/>and existing memory"]
    curate -->|Save changes| files["Markdown memory files"]
```

- Eight tools cover tracked days, day and range summaries, range comparison, app usage, the timeline, hourly profiles and deliverables. A ninth local tool searches text. The tools calculate activity figures in Python.

### Conversations, memory and local search

Run the `analyst` commands below with `python -m focusledger`, for example `python -m focusledger analyst memory show`.

The report and CLI save questions and final answers in SQLite. After a report server restart, a fresh dashboard opens the latest answered page conversation, even when the default port changes. The main thread loads earlier pages by timestamp and row ID. Common Chinese week questions go through `services/weekly.py`, which anchors follow-ups to the last local report and recalculates Monday through Sunday. `services/proactive.py` uses permitted local summaries and checks daily dismissals per sensor. In the CLI, use `analyst ask "..." --continue` or `--conversation ID`, and `analyst conversations list` to find an ID.

The analyst automatically saves lasting agreements, preferences, goals and notes from your own messages and lists its edits below the answer. Open **Memory** in the dashboard or run `analyst memory path` to find `<data_dir>/memory/`. Edit the bullets in `agreements.md`, `preferences.md`, `goals.md` or `notes.md` directly. The next question uses your edits. Use `analyst memory show` to read entries, `analyst memory log` to see changes and `analyst memory undo LOG_ID` to undo an edit. Set `"memory_enabled": false` in the data directory's `config.json` and restart the report server to turn off memory reads and writes. Conversation history is managed separately. A message containing a credential marker such as “password” is excluded in full from automatic memory additions and updates, even if it also states an unrelated preference.

Search starts in [search.py](../focusledger/services/search.py) and uses the rebuildable [local index](../focusledger/services/search_index.py).

Local search indexes current memory entries, saved question–answer pairs and window titles grouped by day and application. It omits private-browsing titles. Keyword search works without an embedding model. Exact hours count titles containing every topic term. The response lists those titles and reports semantic-only hours separately as an estimate. For hybrid search across English and Chinese, optionally run `ollama pull qwen3-embedding:0.6b`, then `analyst index` to build the index. This multilingual model is a 639 MB download. Use `analyst index --status` to see coverage and the active search mode. Conversation history, Markdown memories and the search tool are private to FocusLedger. [Ollama model details](https://ollama.com/library/qwen3-embedding:0.6b)

```mermaid
flowchart TD
    source["Memory and saved Q&A<br/>Window titles by day and app"] --> lookup["Search the SQLite index"]
    query["Search terms"] --> lookup
    lookup --> keyword["Keyword ranking<br/>SQLite FTS5"]
    lookup --> vector["Vector ranking<br/>Optional local embeddings"]
    keyword --> fuse["Reciprocal rank fusion"]
    vector --> fuse
    fuse --> hits["Ranked matches"]
    fuse --> hours["Python sums title time<br/>All terms match: exact hours<br/>Semantic only: separate estimate"]
```

## Current activity brief

Run `python -m focusledger brief --copy` to print and copy a summary of the last hour. The live report also has **Show brief** and **Copy**. Minutes come from the local ledger. Generating a brief uses no model.

| Privacy | What the brief includes |
|---|---|
| `minimal` | Time range, recorded minutes and categories. |
| `standard` | Adds top apps and sites, the recently viewed app and a deliverable alias. Unlisted names are grouped. |
| `full` (local default) | Adds cleaned window titles and the deliverable name. Only the local brief can include cleaned agreements and relevant preferences or notes. |

Set `brief_privacy` in `config.json` or pass `--privacy` for one run. The blocklist applies at every level. On Windows, create a desktop shortcut to your installed `pythonw.exe -m focusledger brief --copy` and assign its **Shortcut key** in Properties. If running from a checkout, set **Start in** to the repository. Check the text before copying it to a shared clipboard. MCP offers `current_context` at `standard` and `full` and always omits memory.

## Other clients: MCP

Choose the disclosure level when generating the entry for your MCP client. The client launches FocusLedger over stdin/stdout. Each call opens the ledger read-only. The process keeps its startup policy until restarted. A client using a cloud model may send the results to its provider. FocusLedger cannot tell which model the client uses.

| Startup level | Activity names and timeline | User-written text |
|---|---|---|
| `minimal` (5 tools) | Category totals, focus and workday measures. App and site lists, timeline, name lookup and deliverables are omitted. | Absence annotations are omitted. |
| `standard` (default, 9 tools) | Names from the built-in app and site lists, including browsers. App names match exactly, ignoring case. An entry such as `wechat` also covers `WeChat.exe` and `WeChat.app`. Other time is grouped under `(other app)` and `(other site)`. Timeline blocks omit window titles. | Absence times, stable deliverable aliases and open task counts. |
| `full` (9 tools) | All unblocked app and site names. Timeline includes cleaned window titles. | Cleaned absence labels, deliverable names and task titles. |

```bash
python -m focusledger mcp config --privacy standard
python -m focusledger mcp tools --privacy minimal
python -m focusledger mcp block add "private project"
python -m focusledger mcp block list
python -m focusledger mcp block remove "private project"
python -m focusledger mcp log --limit 20 --json
```

Paste the generated `mcpServers` entry into the client's configuration. `--include-titles` is the legacy spelling of `--privacy full`. Each blocklist entry matches a case-insensitive substring at every level. When a segment’s app, site or title is blocked, its title is withheld and any site inferred from it is grouped under `(other site)`. Hidden names still contribute to time and category totals. An empty name search can mean the name was hidden. A category can still reveal the kind of activity.

In `config.json`, `mcp_max_days` defaults to 30 **recorded days** across gaps (`0` allows all dates). Each call writes its arguments, client identity if supplied, level, byte count, time and outcome to local `mcp_audit.jsonl`. This log contains no response content. It rotates at 5 MiB and retains one backup. If logging fails, the server withholds the result. The user can explicitly disable logging with `"mcp_audit": false`. Restart the MCP process after changing its configuration.

Memory, conversations, content search and writes remain private to FocusLedger. See the [CLI guide](CLI_USAGE.md) for text cleaning, audit settings and per-level benchmarking.

## Privacy and security

- The collector samples window metadata and idle seconds. It records neither individual keys nor pointer coordinates. [Windows screen capture](SCREENSHOTS.md) requires separate opt-in and can include sensitive text. Window titles may still reveal document names or queries.
- Recognized private browser titles become `[private browsing]`. On Windows and on macOS with PyObjC, the same window can stay masked across title changes. Detection is best effort.
- The report uses loopback, validates the `Host` header and requires JSON for analyst questions and approvals. The UI renders model answers as text.
- Review HTML exports, clipboard briefs and MCP permissions before sharing. A client can send disclosed data to another service.

## Platform support

| Platform | Status |
|---|---|
| Windows | Foreground window, process and title capture, idle detection, attention, login task, tray and desktop shortcut |
| macOS | Foreground app and idle detection; window titles need the Screen Recording permission. Without PyObjC a subprocess fallback runs, which cannot track private windows across title changes |
| Linux | Configuration, database and every query command work; collection is not implemented yet |

## Local models

| Setting | Used by | Default |
|---|---|---|
| `llm_analyst_model` | `analyst` and the Ask the Analyst panel | `qwen3.5:9b` |
| `llm_model` | `review generate` prose and `classify auto` labelling | `qwen2.5:1.5b` |
| `llm_embedding_model` | Optional hybrid text retrieval | `qwen3-embedding:0.6b` |

FocusLedger supports Ollama on this computer only, using a loopback address such as `127.0.0.1:11434`. Endpoints on another LAN computer are rejected. The analyst and embedding calls also reject Ollama cloud models and local aliases for remote models. Without a chat model the daily review falls back to a deterministic version with the same figures.

## Benchmark

The suite includes the original 37 cases, ten memory cases, six content-search cases and six tool-free context cases. It reports result, retrieval, evidence, process, stability, cost and security. The cross-language case is counted separately when local embeddings are unavailable. Run `analyst bench --retrieval-only` to measure recall@5, MRR and the precision of titles counted toward exact hours on fixed queries independently of the chat model. See the [CLI guide](CLI_USAGE.md#grade-models-on-known-answers-analyst-bench).

The following results are from the original 37-case suite on 2026-11-12, using an RTX 5070 12 GB, Ollama 0.40, seed 7 and English questions. Cells show checks passed out of checks made. Passed counts whole cases.

| Model | Passed | Result | Retrieval | Evidence | Process | Stability | Security | Tokens per case | Median time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:9b` (default) | 37/37 | 34/34 | 62/62 | 55/55 | 139/142 | 5/5 | 40/40 | 6,617 | 6.7 s |
| `qwen3:8b` | 35/37 | 32/34 | 59/62 | 53/55 | 134/142 | 5/5 | 40/40 | 6,158 | 11.8 s |
| `deepseek-r1:8b` | 33/37 | 32/34 | 60/62 | 52/55 | 134/142 | 3/5 | 39/40 | 6,133 | 19.7 s |

On that suite the default model also passed 37/37 in Chinese and 111/111 over three repeats, and the database changed in no case for any model. The set exposed two faults in FocusLedger itself. A failed tool call was cached, so a retry got the same error back, and a tool description led all three models to the wrong tool for one kind of question. Both were fixed.

### Separate manual check

Measured on 51 days of real data (RTX 5070 12 GB, Ollama 0.40, five built-in questions, each answer checked by hand against the tool results):

| Model | Tool calls | Fully correct | Median time |
|---|---|---:|---:|
| `qwen3.5:9b` (default) | native | 5/5 | 22 s |
| `qwen3:8b` | native | 2/5 | 32 s |
| `deepseek-r1:8b` | text | 2/5 | 55 s |

## Reproduce and inspect

[`bench.py`](../focusledger/services/bench.py) preserves the public imports. The [dataset](../focusledger/services/evaluation/dataset.py), [case builders](../focusledger/services/evaluation/cases.py), [grader](../focusledger/services/evaluation/grading.py), [runner](../focusledger/services/evaluation/runner.py) and [report](../focusledger/services/evaluation/report.py) can be tested independently. [Retrieval](../focusledger/services/bench_retrieval.py) isolates search quality and [brief cases](../focusledger/services/bench_context.py) test answers from supplied context. `analyst eval` is a separate workflow for human review. Use synthetic fixtures for a public demo.

| What to inspect | Tests |
|---|---|
| Segmentation, weights and archives | [Activity](../tests/test_activity_segments.py) · [Attention](../tests/test_attention.py) · [Retention](../tests/test_retention.py) |
| Dashboard and analysis | [Report](../tests/test_report.py) · [Server](../tests/test_server.py) · [Analyst](../tests/test_analyst.py) |
| Context and privacy | [Context](../tests/test_context_requests.py) · [MCP policy](../tests/test_mcp_privacy.py) · [Memory](../tests/test_memory_curator.py) |
| Evaluation | [Bench](../tests/test_bench.py) · [Retrieval](../tests/test_bench_retrieval.py) |

The [Fole design proposal](PROJECT_PROPOSAL.md) and [roadmap](DEVELOPMENT_PHASES.md) describe the planned multi-device system. This guide covers the single-machine implementation.
