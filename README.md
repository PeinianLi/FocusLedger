# FocusLedger

[中文](README_ZH.md) · [CLI guide](docs/CLI_USAGE.md) · [Architecture](docs/ARCHITECTURE.md) · [Evaluation](#benchmark)

**Where did the afternoon go?** FocusLedger turns the foreground window and time since your last input into a daily timeline on your computer. Inspect a block of time, see which goal it contributed to, or ask a local model to explain the numbers. The collector records window metadata and idle time. It never captures screenshots or individual keystrokes.

## Start the collector and open the dashboard

After installation, run these two commands in order in the same terminal. [First installation](#first-installation)

```bash
python -m focusledger start --background
python -m focusledger report
```

The first command starts the background collector. The second opens today’s dashboard in your browser and prints its `127.0.0.1` URL. Both work offline without Ollama.

Press `Ctrl+C` in the dashboard terminal to stop the web server. The collector keeps running. Check it with `python -m focusledger status` and stop it with `python -m focusledger stop`.

## First installation

Use Python 3.11 or newer from the repository root. Collection runs on Windows and macOS. On macOS, use `python3` if needed and grant Screen Recording permission for window titles. Linux can query an existing ledger but cannot collect samples yet.

```bash
python -m pip install -e .
```

Then run the two commands above. Both `start` and `report` initialize the config and database automatically. If upgrading an existing ledger, back it up first as described in section 18 of the CLI guide.

## Start at Windows sign-in

To resume collection after Windows updates, run these once using the Python environment you installed above.

```powershell
python -m focusledger autostart install
python -m focusledger tray --shortcut
```

At the next sign-in, look for the **F** icon in the notification area. Click it to open the dashboard. Right-click to pause, resume, switch off automatic startup or quit. The **FocusLedger** desktop shortcut also opens the dashboard. It leaves a stopped collector stopped.

To start the tray and collector now, run `python -m focusledger tray`. The tray and CLI share a single collector lock. See [section 15 of the CLI guide](docs/CLI_USAGE.md#15-start-at-login).

## Explore a day

![FocusLedger dashboard with an attention timeline and application lanes, using synthetic data](docs/images/report.png)

*The screenshot uses synthetic data. Your dashboard starts with your own samples.*

Open **Focus Skyline** and zoom into a stretch you remember well. Compare the app lanes with the attention band. Leaving an editor open for an hour can include a break, and reading a long paper can look like inactivity. FocusLedger exposes both the recorded duration and a weighted estimate of active time so you can check the difference.

| Question | Where to look |
|---|---|
| Which apps took my time today? | The dashboard, or `python -m focusledger summary --today --app` in a second terminal. |
| Why is effective time lower? | `python -m focusledger attention --today --timeline` shows the idle-based intervals. |
| What was I doing in the past hour? | `python -m focusledger brief --minutes 60 --privacy minimal` summarizes the last hour without a model. |
| Which goals received time? | Define deliverables and keywords. Review the matching time and open tasks. |
| How often did I get distracted at work? | Start a workday to enable rule-based alerts for sustained gaming or entertainment. You can label the reason afterward. |

## How it works

![Desktop signals flow through a background collector and SQLite into Python calculations shared by the dashboard, local analyst and read-only MCP server](docs/images/architecture.svg)

The collector samples once per second by default. SQLite keeps recent samples and archives older days as intervals. Python computes durations, categories and goal totals from both layers. The dashboard and command line use those figures directly.

The [architecture guide](docs/ARCHITECTURE.md) follows a sample from the OS to a report, traces a question through the model and tools, and maps those paths to the Python source.

## Ask the analyst

With [Ollama](https://ollama.com/download) running locally, download the default analyst model once. Then ask a question in **Ask the Analyst** or run it from a second terminal.

```bash
ollama pull qwen3.5:9b
python -m focusledger analyst ask "Which app took the most time today?" --trace
```

The trace shows the tools behind the answer. The model chooses what to query. Python computes the figures, checks the answer against the available evidence and flags unsupported numbers. You can approve or dismiss a proposed absence or category correction, then undo an approved edit. The original samples stay intact.

### Data you control

- **Local storage.** SQLite holds the ledger and saved conversations. The analyst can update editable Markdown memories after an exchange. You can inspect, undo or disable those updates separately from activity corrections.
- **Sharing.** The optional read-only MCP server has three disclosure levels. Its default `standard` policy hides window titles. A local brief defaults to `full`. Review it before pasting it elsewhere. A connected MCP client can forward results to its provider.
- **Limits.** A title can contain sensitive text. Recognized private browser windows have their titles masked. Time since input is a proxy for attention, so a quiet reading session can look like a break.

See [data handling and configuration](docs/ARCHITECTURE.md#data-and-storage) and [MCP setup](docs/CLI_USAGE.md#let-other-clients-ask-mcp-server).

## Benchmark

The current suite has **59 cases** on a synthetic ledger. It tests tool use, memory, retrieval, answers, cost and safety. List the cases without calling a model.

```bash
python -m focusledger analyst bench --list
```

The published comparison used the **earlier 37-case suite** with English prompts on November 12, 2026 (RTX 5070 12 GB, Ollama 0.40, seed 7).

| Model | Cases passed | Median latency | Tokens per case |
|---|---:|---:|---:|
| `qwen3.5:9b` | 37/37 | 6.7 s | 6,617 |
| `qwen3:8b` | 35/37 | 11.8 s | 6,158 |
| `deepseek-r1:8b` | 33/37 | 19.7 s | 6,133 |

One test caught a failed tool call being cached. Another exposed an ambiguous tool description that led all three models to pick the wrong tool. Both issues were fixed. See [evaluation details](docs/ARCHITECTURE.md#benchmark) for individual checks and [reproduction commands](docs/CLI_USAGE.md#grade-models-on-known-answers-analyst-bench).

## FocusLedger and Fole

FocusLedger runs on one computer. **Fole** is the proposed next step, with paired devices, shared context and personalized decisions about when to offer help. Device sync, mobile clients, OCR and autonomous cross-device actions remain future work. The current desktop alerts use thresholds and cooldowns.

## Documentation

| Document | English | 中文 |
|---|---|---|
| Command reference | [CLI_USAGE.md](docs/CLI_USAGE.md) | [CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md) |
| Architecture and source | [ARCHITECTURE.md](docs/ARCHITECTURE.md) | [ARCHITECTURE_ZH.md](docs/ARCHITECTURE_ZH.md) |
| Project proposal (Fole) | [PROJECT_PROPOSAL.md](docs/PROJECT_PROPOSAL.md) | [PROJECT_PROPOSAL_ZH.md](docs/PROJECT_PROPOSAL_ZH.md) |
| Development phases (Fole) | [DEVELOPMENT_PHASES.md](docs/DEVELOPMENT_PHASES.md) | [DEVELOPMENT_PHASES_ZH.md](docs/DEVELOPMENT_PHASES_ZH.md) |
| Original productivity-audit plan | | [docs/legacy](docs/legacy/README.md) |
| Development log | | [devlog/](devlog/) |

## Development

On Windows, install the time-zone data used by the tests with `python -m pip install tzdata`. Then run the tests and the compilation check from the repository root.

```bash
python -m unittest discover -s tests
python -m compileall focusledger tests
```
