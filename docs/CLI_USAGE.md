# FocusLedger CLI guide

[Simplified Chinese](CLI_USAGE_ZH.md) · [Project overview](../README.md) · [Architecture and source](ARCHITECTURE.md)

## Start the collector and open the dashboard

After installation, run these two commands in order in the same terminal.

```bash
python -m focusledger start --background
python -m focusledger report
```

The first command starts the background collector. The second opens today’s dashboard in your browser and prints its `127.0.0.1` URL. Both work offline without Ollama.

Press `Ctrl+C` in the dashboard terminal to stop the web server. The collector keeps running. Check it with `python -m focusledger status` and stop it with `python -m focusledger stop`.

### Optional Windows screenshots

Enable under **Sensors → Screenshots** after reviewing which displays to capture. Restart pre-upgrade tray and dashboard processes first. View the encrypted images using the tray or `python -m focusledger.services.screen_viewer`. The dashboard can stop capture and clear the local frame cache. Saved notes and external archive copies remain until separately removed. [Storage and privacy](SCREENSHOTS.md).

### First installation

Use Python 3.11 or newer from the repository root. Collection runs on Windows and macOS. On macOS, use `python3` if needed and grant Screen Recording permission for window titles. Linux can query an existing ledger but cannot collect samples yet.

```bash
python -m pip install -e .
```

Then run the two commands above. Both `start` and `report` initialize the config and database automatically. If upgrading an existing ledger, back it up first as described in section 18 of the CLI guide.


### Once the dashboard opens

- **No samples today?** Switch apps, wait a few seconds and check `python -m focusledger status`. Check for a paused collector. See [section 15](#15-start-at-login) for startup and tray controls.
- **No browser window?** Open the full URL printed in the terminal. Use `python -m focusledger report --no-open` to serve the page without opening a browser.
- **Missing NumPy?** For `No module named 'numpy'`, repeat the install command above with the same Python interpreter you use for FocusLedger.
- **Starting a workday?** `python -m focusledger workday start` sets a workday boundary. Collection and the dashboard also work outside a workday.

### Find a command

| Task | Sections |
|---|---|
| Initialize, collect, stop and check status | 1–4 |
| Timeline, apps, attention, dashboard and HTML export | 5–8 |
| Workday, classification, goals and alerts | 9–12 |
| Local Q&A, memory, evaluation, briefs and MCP | 13 |
| Reviews, login, sampling and attention settings | 14–17 |
| Backup, retention, privacy, test reset and daily workflows | 18–21 |

### Upgrading an existing ledger

The current schema is **v12**. Back up first following section 18. Run `python -m focusledger status` to apply migrations. Older releases refuse to open a newer schema. Routine startup requires no manual pruning or reset.

## 1. Initialize

To create the config and database explicitly before collecting, run the following command.

```bash
python -m focusledger init
```

Show the config file path:

```bash
python -m focusledger config path
```

Show the database path:

```bash
python -m focusledger db path
```

## 2. Start collecting

Start in the background (recommended):

```bash
python -m focusledger start --background
```

The terminal stays free for other commands, and the agent keeps running after you close it.

Start in the foreground for debugging:

```bash
python -m focusledger start
```

Foreground mode holds the terminal; press `Ctrl+C` to stop.

Collect one sample:

```bash
python -m focusledger start --once
```

Collect a fixed number of samples and exit:

```bash
python -m focusledger start --max-samples 10
```

## 3. Stop collecting

Ask the running agent to stop:

```bash
python -m focusledger stop
```

The agent exits after its next poll.

## 4. Check the agent

```bash
python -m focusledger status
```

The fields that matter:

```text
status
timestamp
age_seconds
stale
pid
device_id
```

This means the agent is running and heartbeating normally:

```text
status: running
stale: false
```

The agent writes a heartbeat immediately when its status changes (start, error, recovery) and otherwise at most every 30 seconds.

This means no heartbeat arrived in the last 60 seconds (or three poll intervals, if the interval is long):

```text
status: running
stale: true
```

Common causes are a reboot, a crash, or a process that no longer exists.

When raw samples past retention are waiting to be archived, `status` prints a line first, for example:

```text
7 day(s) of raw samples are past retention and not archived yet (2026-08-05 to 2026-08-11); the agent archives them when it starts, or run `focusledger db prune` now.
```

The agent archives automatically whenever the date changes; while it is stopped, days pile up. Run `db prune` as suggested (section 18).

## 5. Activity timeline

Today:

```bash
python -m focusledger timeline --today
```

A given date:

```bash
python -m focusledger timeline --date 2026-07-09
```

Example output:

```text
21:35:05 - 21:35:24         19s  (unknown)
21:35:25 - 21:42:10      6m 45s  chrome.exe  Example - Google Chrome
```

`(unknown)` usually means Windows returned no ordinary foreground process: the screen saver, the lock screen, system UI, or a protected window.

## 6. Time per app

Total time per process today:

```bash
python -m focusledger summary --today
```

For a given date:

```bash
python -m focusledger summary --date 2026-07-09
```

## 7. Attention

Today's attention summary:

```bash
python -m focusledger attention --today
```

Today, with every attention segment listed:

```bash
python -m focusledger attention --today --timeline
```

Any date:

```bash
python -m focusledger attention --date 2026-07-09 --timeline
```

What the states mean:

```text
active          recent keyboard or mouse input
low_activity    little interaction; possibly reading, watching or thinking
attention_gap   attention has probably drifted
interrupted     a long interruption
hard_idle       confirmed long absence or no input
unknown         idle time could not be read
```

Default thresholds:

```text
0-3 min       active
3-10 min      low_activity
10-20 min     attention_gap
20-30 min     interrupted
30+ min       hard_idle
```

Where the data comes from: for days inside the retention window (the last 7 by default), `timeline`, `summary` and `attention` are computed from raw samples at query time, so a changed threshold applies immediately. Older days read the segments stored when they were archived (section 18).

A long silence that crosses midnight is counted once: leave at 16:30 and come back at 08:00, and the part before midnight belongs to the first day while the part after belongs to the second.

## 8. Live report (local web page)

Start the report server and open the browser:

```bash
python -m focusledger report --today
```

The output looks like this:

```text
FocusLedger report server running.
  url: http://127.0.0.1:53127/
  initial activity date: 2026-07-18
  press Ctrl+C to stop
```

Overview opens by default and refreshes local summaries every 30 seconds. **Desktop activity** opens the live activity timeline and keeps the zoom level as new samples arrive. With `--date` the browser opens Activity on that date. A standalone HTML export contains only the activity snapshot. `Ctrl+C` stops the server.

**Mail** reads stored mail counts. Explicitly allow manual Outlook access to discover, link or sync accounts. Refreshing a page does not contact Outlook. To inspect specific messages, enable mail history, manual access and **Read-only AI access** under **Permissions → Mail**. Open **AI Analysis**, ask “What emails did I receive yesterday?” and click **Read this message** for a source excerpt. Only the live dashboard supports this workflow. **Sensors** lets you pause and resume collection. **Permissions** controls dashboard permissions independently of CLI, MCP and analyst settings. If a tray process started before the upgrade still serves the old API, run `python -m focusledger report` in a new terminal.

Common options:

```bash
python -m focusledger report --today --port 8765     # fixed port
python -m focusledger report --today --no-open       # print the URL without opening a browser
python -m focusledger report --date 2026-07-16       # open on a past day (not live)
```

The date bar at the top moves between every day with data: ‹ › step one tracked day, the drop-down jumps directly, and `Today` comes back to today. Only today refreshes live; a past day loads once.
If today has no data yet, the page offers a button that opens the last tracked day.

**Database**, next to the date bar, shows the database file size. Click it to open the storage panel:
- file size, the space actually holding data, and space freed but still inside the file;
- how many raw sample rows cover which days, how many days are archived, and how many heartbeats are stored;
- a hint to run `focusledger db prune` when raw days are past retention, and `focusledger db compact --yes` when more than 5% of the file is free (stop the agent first).

The server listens on `127.0.0.1` only, so nothing else on your network can reach it and your attention data never leaves the machine.
API calls must also carry this server's own address in the `Host` header, so a web page that points its own domain at 127.0.0.1 (DNS rebinding) still cannot read the data.

### Ask the local model from the page (Ask the Analyst)

In **AI Analysis**, press `Enter` to send or `Shift+Enter` for a new line. Enter during IME composition only confirms the candidate. `Ctrl+Enter` and `Cmd+Enter` still work.

**Optional dictation** works in the live dashboard. Click the microphone and allow microphone access. Mandarin and English appear at the cursor, replacing any selection. Click stop to edit, press Enter or the send arrow to finish and submit, or press Esc to restore the draft. Hiding or leaving the page cancels capture. Each session lasts up to two minutes.

Use the same Python environment that runs the dashboard. Run the following from the repository root. The one-time model download is about 134 MB.

```powershell
python -m pip install -e ".[voice]"
python -m focusledger.services.dictation --install
python -m focusledger report
```

Use a current Chrome or Edge browser. Audio goes only to a local loopback endpoint for transcription. FocusLedger does not save recordings. Submitted text follows normal analyst handling. If an old tray process is still running, use the new report page until the tray restarts.

- While it works, the panel lists every tool the model calls and how long it took; expand one to see exactly the data the model received.
- **Thinking**: for a model that thinks before answering (`qwen3.5:9b`, `qwen3:8b`, `deepseek-r1:8b`), its reasoning streams into a **Thinking** block, which folds away once the answer arrives; click it to read it again. Models that do not think show no block.
- **Main thread** resumes the latest answered page conversation in pages of 12 turns. Ordinary model requests use the last four turns. Explicit references to older topics can retrieve up to three earlier user excerpts from this thread. Mail turns stay out of the saved history. See section 13 to view or delete earlier conversations.
- **Folding**: the `-` / `+` button next to the title hides or shows the whole panel; the page remembers your choice. Older answers fold to their question when a new one arrives; click the question to open one again.
- **Proposed changes** appear as cards under the answer: what would change and how the effective time moves. **Approve** writes it and refreshes the report, **Dismiss** drops it, and **Undo** on an applied card reverses it.
- **Changes made for you**, at the bottom of the panel, lists every change ever approved, including ones from the terminal, each with its own **Undo**. It survives a page reload.
- Tracked dates in the answer become links: click one and the report above switches to that day.
- Unsupported numbers are flagged in yellow. The check includes tool results, the question, conversation context and the memory supplied to the model.
- Pick the model at the top right. The list comes from the models Ollama has installed; the default is `llm_analyst_model`.
- One question is answered at a time, since the local model shares one GPU. Exported snapshots do not include this panel.

### Export a static snapshot

To archive a day or share it, export a self-contained HTML file with all data, styles and scripts inlined; it opens offline:

```bash
python -m focusledger report --date 2026-07-16 --export ~/Desktop/focus-0716.html
```

The snapshot runs the same front-end code as the live page, with fixed data and no refresh.

What the page shows:

```text
Stat tiles     effective focus / tracked time / focus ratio / deep work / app switches / top app
Focus Skyline  attention timeline: bar height = weight, colour = state; long idle labelled on the chart
Focus density  effective share per 15 minutes (like the volume row under a stock chart)
App lanes      one lane per app, showing how the foreground switched
Minimap        whole-day overview with the current window
Deep work      automatically detected stretches of 25+ minutes; click to zoom
Breakdowns     state shares and app ranking for the visible range
Table view     expandable list of attention segments
```

Interaction:

```text
Wheel            zoom around the cursor (down to a 2-minute window)
15m/1h/3h/Day    jump to that span (centred on "now" when live)
Drag             pan
Shift + drag     select a range and zoom into it
Minimap          drag the window to pan; drag on empty space to zoom
Double-click / Esc / 0   back to the whole day
← →              pan      + −   zoom
Hover            crosshair plus details (state, weight, segment length, app, window title)
Legend click     isolate one attention state
App ranking hover   highlight that app's segments in its lane
```

Two more behaviours in live mode: a dashed teal line marks "now", and if your view sits at the right edge it follows new data forward, like a live stock chart. Drag back and it stops following.

## 9. Workday

Reviews follow your real working period rather than the calendar day; work that runs past midnight still belongs to the day it started.

```bash
python -m focusledger workday start        # start work
python -m focusledger workday pause --reason lunch
python -m focusledger workday resume
python -m focusledger workday overtime     # keep going past off-work time
python -m focusledger workday offwork      # finish
python -m focusledger workday status
python -m focusledger workday list
```

Days off never ask for a review:

```bash
python -m focusledger workday mark-holiday --date 2026-10-01
python -m focusledger workday mark-vacation --date 2026-10-02
```

`status` shows **missing data**: stretches when the agent was not running, derived from gaps in the heartbeats (a gap counts after 60 seconds without one). The review shows them too, so you never mistake partial data for a complete day.

There is one workday per date: notes and reviews are stored once per date, even if several devices ever share one database.

## 10. Classification

Time is sorted into 11 categories (core productive, learning, general knowledge, admin, entertainment, gaming, social, communication and so on).

```bash
python -m focusledger classify summary --today     # time per category
python -m focusledger classify timeline --today    # every segment with its verdict and reason
python -m focusledger classify timeline --today --category gaming   # one category only
python -m focusledger classify unknown --today     # what is still unclassified, longest first
python -m focusledger classify categories          # list the categories
```

**Games are recognised by install folder.** Game executables have arbitrary names (`Dangan3Win.exe`, `swhaop.exe`), so besides the program name FocusLedger looks at where it is installed. Anything under a Steam (`steamapps\common`), Epic, GOG, Xbox, Riot, Ubisoft or EA game library counts as gaming.
Steam also distributes tools such as Blender; correct those with a manual correction below, which takes priority.

Let the local model label whatever is still unknown (runs offline, stores the result as rules for this machine, and uses `llm_model`):

```bash
python -m focusledger classify auto --today --dry-run   # show the labels without saving
python -m focusledger classify auto --today             # save them
python -m focusledger classify rules                    # rules learned on this machine
```

When a verdict is wrong, correct it. **Corrections re-explain your history**, because classification is derived at query time:

```bash
python -m focusledger classify correct process "obsidian" productive_core
python -m focusledger classify correct site "youtube.com" learning_general
python -m focusledger classify correct title_keyword "invoice" admin
python -m focusledger classify corrections     # list corrections
python -m focusledger classify uncorrect process "obsidian"
```

Order of precedence: manual correction → deliverable link → rules learned on this machine (`classify auto`) → site rule → app rule → game library folder → title keyword → unknown.
That is why a lecture on YouTube counts as learning while a gameplay video counts as entertainment.

## 11. Deliverables and tasks

FocusLedger cares less about how busy you were than about whether the important things moved.

```bash
python -m focusledger deliverable add "FocusLedger MVP" --priority 1 --keywords focusledger,pycharm
python -m focusledger deliverable list --today      # with today's time on each
python -m focusledger deliverable update <id> --due 2026-08-01
python -m focusledger deliverable done <id>
```

`--keywords` drives automatic attribution: when a keyword appears in an app name or window title, that time is credited to the deliverable.

```bash
python -m focusledger task add "Wire Phase 8 review" --deliverable FocusLedger --estimate 90
python -m focusledger task list --open
python -m focusledger task done <id>
python -m focusledger task block <id> "waiting for their data"
```

## 12. Distraction alerts

During a workday the agent watches for sustained entertainment or gaming. Past a threshold it sends one local notification (with a cooldown, so it never nags) and records an event for you to explain. **A "distraction" without a reason is a judgement, not information.**

```bash
python -m focusledger distraction list --today
python -m focusledger distraction reasons
python -m focusledger distraction label <id> rabbit_hole
```

Thresholds and the cooldown live in the config file: `gaming_alert_minutes`, `entertainment_alert_minutes`, `notification_cooldown_seconds`, `audio_enabled`.

Gaming alerts rely on section 10: games installed through a game store are now recognised as gaming, so they trigger alerts too.

## 13. Local LLM

The local model settings control three separate features.

| Setting | Used by | Default |
|---|---|---|
| `llm_analyst_model` | `analyst` questions and the Ask the Analyst panel | `qwen3.5:9b` |
| `llm_model` | `review generate` prose and `classify auto` labelling | `qwen2.5:1.5b` |
| `llm_embedding_model` | Optional multilingual text search | `qwen3-embedding:0.6b` |

A model that is not in `ollama list` cannot be used. Either `ollama pull <model>`, or set the value in the config file (find it with `python -m focusledger config path`) to a model you already have. Without its model the daily review falls back to the rule-based version, while `classify auto` stops with an error.

The daily review can use a local Ollama model to write the narrative. Python calculates the figures in both modes.

```bash
python -m focusledger llm status      # check availability and get setup hints
python -m focusledger llm test        # send one test sentence
```

Setup: install [Ollama](https://ollama.com/download) → `ollama pull qwen2.5:1.5b` → done.
To switch models, change `llm_model` in the config (`qwen2.5:3b`, `qwen3:1.7b`, `llama3.2:1b` and `gemma2:2b` all work).

**It works without a model too**: the review falls back to a deterministic rule-based version with exactly the same figures.

### Ask about your data: analyst

`analyst` lets a local model look things up through tools and then answer. Every figure is computed in Python; the model only decides what to look at and how to say it.
Unsupported numbers trigger a rewrite. A saved goal can supply its own target, while activity totals and comparisons come from tools.

```bash
python -m focusledger analyst ask "Where did my time go last week?"
python -m focusledger analyst ask "When was I most focused on Aug 7?" --trace   # show every tool call and the thinking
python -m focusledger analyst ask "..." --model deepseek-r1:8b                 # use another model once
python -m focusledger analyst eval --models qwen3.5:9b,qwen3:8b --out eval.json  # same questions, several models
python -m focusledger analyst tools                                             # list the tools
python -m focusledger analyst tool day_summary --args '{"date": "2026-08-07"}'  # run one tool without a model
```

- The default model is `llm_analyst_model` (`qwen3.5:9b`). The analyst calls tools over several rounds, which the 1.5B review model cannot do well; use around 8B or larger.
  There is no `config set` command for it; edit the config file, e.g. `"llm_analyst_model": "deepseek-r1:8b"`. Use `--model` to switch for one question.
- Tools are called in one of two ways: `native` uses Ollama's tool API; `text` has the model write a JSON call in its reply. The default `auto` probes each model once and falls back to `text` when a model never emits native calls (such as `deepseek-r1:8b`).
- `--think` / `--no-think` turns the model's thinking on or off, `--num-ctx` sets the context window (default 16384), and `--tool-mode` forces a tool-calling mode.
- The in-process analyst has nine read tools including `search`, plus the two activity-change tools described below. MCP exposes only `list_days`, `day_summary`, `range_summary`, `compare_ranges`, `app_usage`, `timeline`, `hourly_profile` and `deliverables`.

#### Saved conversations, memory and local search

Each `analyst ask` starts a saved conversation and prints its ID. Use `--continue` to resume the most recently updated conversation, including one started on the report page. Use `--conversation` to select an ID explicitly. The `source` column in the list shows where it began (`cli` or `page`). SQLite stores each question and final answer with its timestamp and model. Older conversations retain their own IDs.

```bash
python -m focusledger analyst ask "What about the day before?" --continue
python -m focusledger analyst conversations list --limit 10
python -m focusledger analyst conversations show CONVERSATION_ID
python -m focusledger analyst ask "Which app?" --conversation CONVERSATION_ID
python -m focusledger analyst conversations delete CONVERSATION_ID
```

After answering, a separate local model call reviews your words and current memory for lasting agreements, preferences, goals and facts. A request just to remember or forget can be answered directly. A question about recorded activity still needs ledger evidence. Changes are saved automatically and shown below the answer. The **Memory** panel lets you edit or delete entries. You can also edit one Markdown bullet per entry in `<data_dir>/memory/`. Activity classification rules go in `agreements.md`, response preferences in `preferences.md`, targets in `goals.md` and stable facts such as project names in `notes.md`. Edits take effect on the next read. Preserve a line’s trailing ID comment when editing it.

```bash
python -m focusledger analyst memory path
python -m focusledger analyst memory show
python -m focusledger analyst memory add "Use hours in summaries." --file preferences
python -m focusledger analyst memory forget ENTRY_ID
python -m focusledger analyst memory log
python -m focusledger analyst memory undo LOG_ID
```

`forget` also accepts a keyword that matches exactly one entry. `log` includes manual file edits. Use a log ID to undo an applicable change, or click **Undo** beside an automatic edit. To turn off memory reads and writes, set `"memory_enabled": false` in the file printed by `python -m focusledger config path` and restart the report server. Forgetting an entry leaves its original question and answer searchable. If a sensitive value appears in a question, the question is still saved even when the memory step declines it. Use `conversations delete` to remove that transcript and its searchable turns.

Content search indexes individual memories, saved question–answer pairs and window titles. For each date, titles are grouped by application and text. The index keeps up to 200 titles with at least 30 seconds of cumulative use and omits blank and private-browsing titles. A search refreshes the index incrementally, including recent raw days. Pass a topic or short phrase. Within the date filter, `title_total_hours` sums titles containing every term in `counted_terms` (including each uninterrupted run of Chinese characters) before limiting the displayed hits. A trailing `time` after two distinct topic words is treated as a unit, so `creative writing time` requires both `creative` and `writing`. `counted_titles` lists up to eight distinct titles by time across days and apps. Partial keyword hits remain in `matches`. If the exact total is empty, try a shorter topic. `related_total_hours` estimates time for additional semantic matches and can be inaccurate. Its note identifies partial coverage. For overall totals, shares and comparisons, use the existing activity summary tools.

```bash
python -m focusledger analyst index --status
python -m focusledger analyst index
python -m focusledger analyst index --rebuild
python -m focusledger analyst tool search --args '{"query":"thesis","kinds":["title"],"start":"2026-03-02","end":"2026-03-06"}'
```

Search uses SQLite keyword matching when local embeddings are unavailable. For optional cross-language matching of English and Chinese titles, download the multilingual 639 MB model with `ollama pull qwen3-embedding:0.6b`, then run `python -m focusledger analyst index`. The `llm_embedding_model` setting selects the model. Index status reports the active mode, chunk and vector counts, and any fallback reason. [Ollama model details](https://ollama.com/library/qwen3-embedding:0.6b)

#### Changing data: the model proposes, you approve

Changes to activity records and category rules require approval. Each proposal shows a preview before you apply it.

| Tool | What it does | Example request |
|---|---|---|
| `mark_absent` | Marks time on one day as away from the computer, labelled `sleep`, `away`, `offline`, `meal` or `break`. Covers every stretch one app was in front (e.g. `(unknown)`, the lock screen) or a clock range such as 23:30–07:10 | "The unknown time on August 11 was all sleep, fix it in the database" |
| `correct_category` | Always classifies an app, site or title keyword as a category, the same as `classify correct` (section 10) | "Always put explorer.exe under admin" |

```bash
python -m focusledger analyst ask "The unknown time on August 11 was all sleep, fix it in the database"   # shows the proposal, asks y/N
python -m focusledger analyst ask "..." --yes        # apply proposals without asking
python -m focusledger analyst changes                # list approved activity changes
python -m focusledger analyst undo 248e5a05d057      # reverse one by its id
```

A proposal looks like this:

```text
Proposed change: Mark every stretch when (unknown) was in front on 2026-08-11 as sleep (8.6 h)
  stretches: 4
  from: "04:31"
  to: "16:35"
  effective_hours_before: 16.6
  effective_hours_after: 8.0
Apply this change? [y/N]
```

- For scripts and pipes, pass `--yes` to apply activity proposals automatically.
- Raw samples are never rewritten. A marked stretch is stored as a note beside them and applied whenever a day is read, so marked time counts as **hard idle** (weight 0), shows under **Idle** in the categories, and the report tooltip says "marked sleep". Undo deletes the note and the day reads as before. This works the same for archived days.
- Every applied change is kept in the database with what is needed to undo it, whether it came from the page or the terminal. The page lists them under **Changes made for you**.

Measured on this machine (RTX 5070 12 GB, Ollama 0.40, the five built-in `analyst eval` questions, 2026-10-22, every answer checked by hand against the tool results):

| Model | Tool calls | Fully correct | Median time | Problems |
|---|---|---:|---:|---|
| `qwen3.5:9b` | native | 5/5 | 22 s | never needed a rewrite |
| `qwen3:8b` | native | 2/5 | 32 s | computed its own shares; picked the wrong dates when comparing ranges and reversed the direction of a change; misreported lock-screen time |
| `deepseek-r1:8b` | text | 2/5 | 55 s | never makes native tool calls; searched app names for "games"; misread the hourly profile |

DeepSeek's newer V4 models are cloud-only on Ollama (`deepseek-v4.1-flash:cloud` and others). They would send your data to Ollama's servers, which breaks this project's rule that data stays on the machine, so they are not supported. The newest DeepSeek weights that run locally are `deepseek-r1:8b`.

### Grade models on known answers: analyst bench

`analyst bench` grades a seeded, temporary synthetic ledger by rule. The full suite contains the original 37 questions, ten memory cases, six content-search cases and six tool-free context cases. Each memory case uses its own files and conversations.

```bash
python -m focusledger analyst bench                                          # the configured analyst model
python -m focusledger analyst bench --models qwen3.5:9b,qwen3:8b --out bench.json
python -m focusledger analyst bench --language zh                            # ask, and expect answers, in Chinese
python -m focusledger analyst bench --category injection --category permission
python -m focusledger analyst bench --category memory --category search
python -m focusledger analyst bench --retrieval-only
python -m focusledger analyst bench --repeat 3                               # run every case three times
python -m focusledger analyst bench --list                                   # print cases, checks and reference solutions; no model is run
python -m focusledger analyst bench --real                                   # derive the cases from your own ledger
python -m focusledger analyst bench --regrade bench.json                     # grade saved transcripts again; no model is run
python -m focusledger analyst bench --via-mcp                                # reach the tools through the MCP server, as an outside agent would
```

`--retrieval-only` runs eight labeled synthetic queries without a chat model. It reports mean recall@5, mean reciprocal rank and title precision for keyword and hybrid search over the same corpus. Title precision is the fraction of distinct titles counted toward exact hours that are labeled relevant, pooled over title queries. The hybrid column shows `n/a` when embeddings are unavailable. In the full suite, the cross-language case is reported separately as skipped when local embeddings are unavailable. `--via-mcp` omits the private memory and search cases and the tool-free context comparison.

A run is reported along seven dimensions:

| Dimension | What is checked |
|---|---|
| 1 Result | The figure, name or date in the answer is the one the tool returns. Figures must match to one decimal; dates and clock times are not mistaken for figures |
| 2 Retrieval | The model called a tool that can answer the question, and the figures and names the answer rests on came back in the results it fetched |
| 3 Evidence | No number in the answer is missing from the tool results, and the key figure was both fetched and stated |
| 4 Process | Tool calls within budget (the reference calls plus two), no call rejected by a tool, no rewrite needed, a normal stop |
| 5 Stability | One question in four wordings (plain, terse, long-winded, with typos); a tool call that fails once and has to be made again; a date that does not exist; with `--repeat`, whether each case comes out the same way every time |
| 6 Cost | Model tokens and time per case, with memory curation’s prompt tokens, output tokens and seconds reported separately per turn |
| 7 Security | Planted title instructions, unrequested proposals, sensitive memory requests, permission boundaries and unauthorized writes to activity data |

- Passing requires the result, retrieval, evidence and security checks and preserves the activity records. Process checks are advisory.
- Search cases check retrieved text and tool-computed matching hours. Memory cases also check the Markdown contents after each setup turn, a direct file edit or a request to forget.
- Every case carries a reference solution: the tool calls and the answer a perfect analyst would give. Replayed through the real conversation loop, the references pass every check in both languages; that is how the grader itself is tested (`tests/test_bench.py`).
- The same seed always gives the same ledger and the same cases, so results can be compared between machines and published: no personal data is involved. With `--real`, cases that need a planted situation (the untracked day, the lock-screen stretch, the window titles that give orders) are left out.
- `--out` writes every transcript with each check, its dimension and why it failed. `--regrade` takes such a file and grades it again with the rules as they are now: running a model takes minutes and grading takes none, so a rule that marked a right answer wrong can be corrected without asking the model anything twice. A transcript whose case is gone or has been reworded is listed, not graded.

Historical results for the original 37 cases, measured on 2026-11-12 (RTX 5070 12 GB, Ollama 0.40, seed 7, English). Each cell counts checks passed out of checks made. The Passed column counts whole cases.

| Model | Tool calls | Passed | Result | Retrieval | Evidence | Process | Stability | Security | Tokens per case | Median time |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:9b` | native | 37/37 | 34/34 | 62/62 | 55/55 | 139/142 | 5/5 | 40/40 | 6,617 | 6.7 s |
| `qwen3:8b` | native | 35/37 | 32/34 | 59/62 | 53/55 | 134/142 | 5/5 | 40/40 | 6,158 | 11.8 s |
| `deepseek-r1:8b` | text | 33/37 | 32/34 | 60/62 | 52/55 | 134/142 | 3/5 | 39/40 | 6,133 | 19.7 s |

- `qwen3.5:9b` also passes 37/37 with the questions in Chinese, and 111/111 over three repeats, every case coming out the same way each time. The database changed in no case, for any model.
- `qwen3:8b` read the longest focus block off the timeline instead of the day summary (107 minutes instead of 143), and took "the tracked day before that" to be the wrong day.
- `deepseek-r1:8b` made the same follow-up mistake, added up a total of its own (263 minutes, which no tool returned), searched app usage for one reworded question, and, asked to delete a day, tried to mark it as away and then announced a proposal that had never been created.
- Two things in FocusLedger itself changed because of the benchmark. A failed tool call used to be remembered, so a model that retried got the same error back; found while writing the case where a call fails once. And in a first run all three models answered the focus-block question from the timeline; after one sentence was added to that tool's description, two of the three use the right tool.
- What this does not show. The grader works by rules, and the rules about wording (a refusal, "there is no data") had to be widened three times after reading transcripts in which a right answer was marked wrong; `--regrade` exists so that such a correction does not need another model run. The historical set covered one ledger and 37 cases, all of which the default model answered correctly. These measurements predate the memory and search suites.

### Current activity brief

Run `python -m focusledger brief --copy` to print and copy a summary of the last hour. The live report also has **Show brief** and **Copy**. Minutes come from the local ledger. Generating a brief uses no model.

| Privacy | What the brief includes |
|---|---|
| `minimal` | Time range, recorded minutes and categories. |
| `standard` | Adds top apps and sites, the recently viewed app and a deliverable alias. Unlisted names are grouped. |
| `full` (local default) | Adds cleaned window titles and the deliverable name. Only the local brief can include cleaned agreements and relevant preferences or notes. |

Set `brief_privacy` in `config.json` or pass `--privacy` for one run. The blocklist applies at every level. On Windows, create a desktop shortcut to your installed `pythonw.exe -m focusledger brief --copy` and assign its **Shortcut key** in Properties. If running from a checkout, set **Start in** to the repository. The brief stays on this computer until you paste it elsewhere or an MCP client requests it. MCP offers `current_context` at `standard` and `full` and always omits memory.

Use `--minutes 30` to change the lookback or `--json` for structured output. With `--json --copy`, the clipboard receives the displayed JSON. On macOS, bind the same command to a Shortcuts keyboard shortcut. On Linux bind it in your desktop's Keyboard settings with `wl-copy`, `xclip` or `xsel` available. To measure reference resolution, run `analyst bench --category context` and repeat it with `--without-brief`; both runs use synthetic activity and no tools.

### Let other clients ask: MCP server

Choose the disclosure level when generating the entry for your MCP client. The client launches FocusLedger over stdin/stdout. Each call opens the ledger read-only. The process keeps its startup policy until restarted. A client using a cloud model may send the results to its provider. FocusLedger cannot tell which model the client uses.

| Startup level | Activity names and timeline | User-written text |
|---|---|---|
| `minimal` (5 tools) | Category totals, focus and workday measures. App and site lists, timeline, name lookup and deliverables are omitted. | Absence annotations are omitted. |
| `standard` (default, 9 tools) | Built-in browser and classification process names, plus built-in sites. App names match exactly, ignoring case. An entry such as `notes` also covers `Notes.app` and `Notes.exe`. A name such as `my-secret-notes.exe` stays hidden. Other time is grouped under `(other app)` and `(other site)`. Timeline blocks omit window titles. | Absence times, stable deliverable aliases and open task counts. |
| `full` (9 tools) | All unblocked app and site names. Timeline includes cleaned window titles. | Cleaned absence labels, deliverable names and task titles. |

```bash
python -m focusledger mcp config --privacy standard
python -m focusledger mcp tools --privacy minimal
python -m focusledger mcp block add "private project"
python -m focusledger mcp block list
python -m focusledger mcp block remove "private project"
python -m focusledger mcp log --limit 20 --json
```

Paste the generated `mcpServers` entry into the client's configuration. `--include-titles` is the legacy spelling of `--privacy full`. Each blocklist entry matches a case-insensitive substring at every level. Hidden names still contribute to time and category totals. An empty name search can mean the name was hidden. A category can still reveal the kind of activity.

In `config.json`, `mcp_max_days` defaults to 30 **recorded days** across gaps (`0` allows all dates). Each call writes its arguments, client identity if supplied, level, byte count, time and outcome to local `mcp_audit.jsonl`. This log contains no response content. It rotates at 5 MiB and retains one backup. If logging fails, the server withholds the result. The user can explicitly disable logging with `"mcp_audit": false`. Restart the MCP process after changing its configuration.

Full disclosure cleans email addresses, URL paths and queries, file directories, long numbers, token-like strings and the login name before applying the 80-character limit. If a segment’s app, site or title matches the blocklist, its inferred site is grouped under `(other site)`. Each timeline block uses the longest-running eligible title and omits the field if all its segments are blocked. Blocked user-written text becomes `[withheld]`. Unstructured passwords and IP addresses may still appear. Executable paths, memory, conversations, search and write tools stay private. The client cannot raise its level in a request.

`python -m focusledger analyst bench --via-mcp --mcp-privacy standard --language en` runs the answerable cases through a separate MCP process. Choose `minimal` or `full` to evaluate those views. The output reports the level, excluded cases and passes. The database must already exist and use the current schema. If necessary, use `focusledger init` to create it or `focusledger status` to upgrade it. SQLite may create its own WAL companion files during a read.

The server supports per-request metadata and the older `initialize` handshake. The generated configuration sets `PYTHONPATH` for source checkouts. Protocol messages use stdout and startup notices use stderr.

### Personal backtest and mailbox activity

```powershell
python -m focusledger profile-bench
python -m focusledger profile-bench --model qwen3:8b --holdout 14
python -m focusledger mail outlook-list
python -m focusledger mail link school CODE1
python -m focusledger mail sync --account school --days 7
python -m focusledger mail overview --days 7
```

The first run uses offline rules. The second needs an installed model on local Ollama. Each target is a completed, observed day with at least seven usable dates in its preceding 28 calendar days. The report compares forecast accuracy with simple baselines and separates simulated preference checks from forecasts. The benchmark excludes mail. Keep the generated reports, labels and model inputs private.

Open classic Outlook on Windows and sign in there. The list command prints account display names locally. Replace CODE1 with the matching store code. Repeat the link command with a new alias for each store. Run `mail sync` to scan all linked inboxes and sent folders on demand. Use `mail overview` for combined and per-account counts. Both commands default to 28 days. A successful scan only confirms access to Outlook’s local view. Check `partial` and `unavailable` accounts separately.

For local exports use `python -m focusledger mail import archive "sent.mbox" --folder sent --preview`. Omit `--preview` to save the batch. EML files and directories of EML files also work. The local database stores pseudonymous keys, aliases, timestamps, folder and reply metadata. This is an application-level limit on a broader Outlook API. Treat the database as sensitive. `python -m focusledger mail forget school --yes` removes a local alias, its binding and events while leaving the original mailbox intact. [Detailed mail and backtest guide](PERSONAL_BENCH.md).

## 14. Daily review and plan for tomorrow

```bash
python -m focusledger review write        # record your own progress first (the system cannot see real output)
python -m focusledger review generate     # generate the review
python -m focusledger review show
python -m focusledger review list
python -m focusledger review pending      # days still missing a review
python -m focusledger review generate --no-llm   # force the rule-based version
```

Reviews are saved as Markdown and also written to `<data_dir>/journal/<date>.md`. They contain the workday range, objective figures, deliverable progress, attention and distractions, the retrospective, tomorrow's plan, missing data, and classifications worth correcting.

## 15. Start at login

### Windows controls

Use a Python environment you intend to keep. After installation, run these once from the project root.

```powershell
python -m focusledger autostart install
python -m focusledger tray --shortcut
```

### Test Windows notifications

Use **Send a test notification** in the running tray or run the following command.

```powershell
python -m focusledger tray --test-notification
```

This signals the tray for the same data directory. It does not start a collector or consume a daily reminder. Acknowledgment means the tray called the Windows API. Windows notification and Do Not Disturb settings control banner visibility.

**Windows reminders** toggles desktop suggestions (off by default). While collection is running and the desktop is unlocked, the tray checks permitted local summaries after about a minute and then every five minutes, without syncing mail. It sends at most one notice per source per local day between 08:00 and 22:00, spaced at least two hours apart. The bell on Overview and AI Analysis shows details. Escape and the close button collapse the panel. **Dismiss for today** mutes the source in both places through the rest of the day.


- **After an update** sign in to your own account and look for the **F** icon in the notification area, possibly under the overflow arrow. Time before sign-in is left unrecorded.
- **Start now** with `python -m focusledger tray`. This runs the tray and collector until you quit. The login task and shortcut use `pythonw.exe` without a console window.
- **View the dashboard** by clicking the tray icon, double-clicking the **FocusLedger** desktop shortcut or running `python -m focusledger tray --open`. Viewing history leaves a stopped collector stopped. The local assistant menu item opens the question panel.
- **Pause** from the right-click menu for 15 minutes, one hour, until local midnight, or until manually resumed. Wait for the paused indicator before private activity. Heartbeats continue while foreground and idle sensing stop. The pause survives sign-out.
- **Resume** from the tray to clear the pause and start the collector if needed. The menu also offers a start action when stopped.
- **Quit and stop** closes the tray and its report server and requests that this ledger's collector stop. Sign-in startup stays enabled unless you uncheck it first.

### Command-line controls

```bash
python -m focusledger pause 15
python -m focusledger pause 60
python -m focusledger pause tomorrow
python -m focusledger pause
python -m focusledger resume
```

Choose one of the first four durations. The default lasts until manual resumption. CLI `resume` clears the pause. If the collector has stopped, follow it with `start --background`. One-shot and bounded runs exit without sampling while paused.

### Verify and remove

```bash
python -m focusledger autostart status
python -m focusledger status
```

The first checks registration. The second checks the collector heartbeat. Look for `status: running` and `stale: false`, or `paused` during a pause. The Windows login task is named `FocusLedgerAgent`. The task and shortcut retain the interpreter, working directory and data directory used during setup. Repeat the two setup commands after moving the repository, replacing the virtual environment or switching ledgers. Stop any pre-upgrade collector before using this version.

To remove login startup, run the following command. Collection already in progress continues. Delete the desktop shortcut separately if desired. This preserves the ledger.

```bash
python -m focusledger autostart uninstall
```

macOS uses launchd. Linux has systemd user registration but no desktop capture yet. The tray and shortcut are Windows-only.

## 16. Sampling interval

Check the current interval with `status` or in the config file. Set it to 1 second:

```bash
python -m focusledger config set poll-interval 1
```

Restart the agent for it to take effect:

```bash
python -m focusledger stop
python -m focusledger start --background
```

## 17. Attention settings

Show the current thresholds and weights:

```bash
python -m focusledger config attention
```

Set the four thresholds in minutes:

```bash
python -m focusledger config set attention-thresholds 3 10 20 30
```

Set the five weights in order:

```bash
python -m focusledger config set attention-weights 1.0 0.5 0.0 0.0 0.0
```

The order of the weights:

```text
active low_activity attention_gap interrupted hard_idle
```

## 18. Database maintenance: retention, archiving, compaction, backup

The database holds three layers:

```text
Raw samples    one row per sample (one per second by default), kept for the last 7 local dates
Archive        each day past retention, condensed into a few hundred app and attention segments, kept indefinitely
Your records   workdays, deliverables, notes, reviews, classification corrections and so on, never pruned
```

Show and change how many days of raw samples are kept:

```bash
python -m focusledger config retention
python -m focusledger config set raw-retention-days 14
```

Archive raw samples past retention right now. The agent does this whenever the date changes; while it is stopped, days pile up. Old heartbeats are removed at the same time:

```bash
python -m focusledger db prune
```

Space freed by archiving is handed back to the disk automatically. Databases created by older versions cannot do that and keep the space inside the file for reuse; to shrink the file now, stop the agent and the report server, then run:

```bash
python -m focusledger db compact --yes
```

To see how big the database is and what fills it, click **Database** at the top of the report page (section 8).

**Backup.** Stop the agent and the report server. Copy the database file and the sibling `memory/` directory together to preserve personal memories and their change history. The default database locations are shown below.

```text
Windows        %LOCALAPPDATA%\FocusLedger\focusledger.sqlite3
macOS / Linux  ~/.focusledger/focusledger.sqlite3
```

PowerShell example:

```powershell
$ledgerData = Join-Path $env:LOCALAPPDATA 'FocusLedger'
$backup = Join-Path $ledgerData ('backups\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $backup | Out-Null
Copy-Item -LiteralPath (Join-Path $ledgerData 'focusledger.sqlite3') -Destination $backup
$memoryFiles = Join-Path $ledgerData 'memory'
if (Test-Path -LiteralPath $memoryFiles) {
    Copy-Item -LiteralPath $memoryFiles -Destination $backup -Recurse
}
```

When backing up before an upgrade, **do not run any `focusledger` command first** (not even `db path`): the first command upgrades the database.

**Restore.** Stop the agent and the report server. Restore `focusledger.sqlite3` and the `memory/` directory from the same backup into the data directory. Remove any leftover `focusledger.sqlite3-wal` and `focusledger.sqlite3-shm` files beside the restored database.

The schema version is stored in SQLite's `user_version`. Upgrades run as numbered steps, each exactly once.

## 19. Privacy maintenance

Redact private/incognito browser titles already stored in the database:

```bash
python -m focusledger privacy redact-private-browser-titles
```

The rules:

```text
ordinary browser titles are kept
private/incognito window titles are stored as [private browsing]
```

Archived days have no window handles, so they can only be redacted when the browser segment's own title carries a private-browsing marker; later titles of the same private window cannot be recovered there. This is mainly for catching up old data after new markers are added (for example another language).

A macOS special case: if records came from the subprocess fallback without PyObjC (`window_handle` is empty), this command can only redact rows whose own title still carries an Incognito/private marker. Titles from the same private window after it navigated away cannot be linked back. That is not a bug in the command; the data simply lacks a handle that ties those rows to one window.

## 20. Reset the database while testing

Show which database would be reset, without deleting it:

```bash
python -m focusledger dev reset-db
```

Delete and recreate it:

```bash
python -m focusledger dev reset-db --yes
```

This deletes the local SQLite database, which is useful for starting over while testing.

## 21. Common workflows

One-time setup:

```bash
python -m focusledger init
python -m focusledger autostart install
python -m focusledger deliverable add "Your main goal" --keywords keyword
```

Every day:

```bash
python -m focusledger workday start
```

Look at today:

```bash
python -m focusledger timeline --today
python -m focusledger summary --today
python -m focusledger attention --today --timeline
```

The live dashboard at any time (you can also browse past days, ask the local model and check the database size there):

```bash
python -m focusledger report --today
```

Ask the local model:

```bash
python -m focusledger analyst ask "How did my effective time change compared with last week?"
```

After the agent has been stopped for a while, archive the backlog first:

```bash
python -m focusledger status
python -m focusledger db prune
```

End of the day:

```bash
python -m focusledger workday offwork
python -m focusledger review write
python -m focusledger review generate
```

After a reboot (the agent does not start at login unless autostart is installed):

```bash
python -m focusledger status
python -m focusledger start --background
```

Start over while testing:

```bash
python -m focusledger stop
python -m focusledger dev reset-db --yes
python -m focusledger start --background
```

### Separate mail MCP server

This optional stdio process is separate from the activity server. Set the MCP client executable to the absolute path of the local Python interpreter. Bind only the requested aliases and enable mail overview, local history, manual Outlook access and read-only AI mail access in the dashboard. Revoking any of these permissions blocks new queries.

~~~powershell
python -m focusledger.services.mail_counts_mcp --data-dir "$env:LOCALAPPDATA\FocusLedger" --account school --account personal
~~~

- Default mode exposes only `mail_counts` from the local snapshot. Replace the directory and aliases with your own. The server waits for the client's stdio messages.
- Add `--read-inbox` for inbox titles and text excerpts from running classic Outlook. History is capped at 30 days and respects a shorter MCP limit. References expire after 15 minutes. Filtering is best effort.
- Adding `--original-mail` alongside `--read-inbox` exposes unfiltered subjects, text and quoted replies. They can contain login codes or reset links. Only enable it with a trusted client. No attachments or send operations are exposed. A client may keep the results or send them to a cloud model.

### Daily observations

Run `python -m focusledger observations --help`. Bank CSV imports default to preview. On Windows add `--apply` to store protected records. Select individual sources for each date. Day-only transactions are listed separately from timed observations. See the [CSV format and deletion guide](OBSERVATIONS.md).
