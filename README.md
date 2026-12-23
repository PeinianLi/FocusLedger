<h1 align="center">
  <img src="docs/images/guide/cover-en.svg" width="100%" alt="FocusLedger">
</h1>

<p align="center">
  <strong>English</strong>　/　<a href="README_ZH.md">简体中文</a><br>
  <a href="#start-the-collector-and-open-the-dashboard">Quick start</a> ·
  <a href="#explore-a-day">Gallery</a> ·
  <a href="#how-it-works">Architecture</a> ·
  <a href="#ask-the-analyst">Local AI</a> ·
  <a href="#benchmark">Evaluation</a> ·
  <a href="docs/CLI_USAGE.md">CLI guide</a>
</p>

**Where did the afternoon go?** FocusLedger records foreground apps, window titles and idle time on your computer. Zoom into a timeline, check which apps took the most time or ask a local model to explain the numbers. Mail and Windows screen capture are opt-in. The desktop collector does not log individual keystrokes.

## Start the collector and open the dashboard

After installation, run these two commands in order in the same terminal. New here? [Install FocusLedger first](#first-installation).

```bash
python -m focusledger start --background
python -m focusledger report
```

The first command starts the background collector. The second opens today’s dashboard in your browser and prints its `127.0.0.1` URL. Both work offline without Ollama.

Press `Ctrl+C` in the dashboard terminal to stop the web server. The collector keeps running. Check it with `python -m focusledger status` and stop it with `python -m focusledger stop`.

<details>
<summary>按章节切换到中文版 · Read a section in Chinese</summary>

[启动采集和打开看板](README_ZH.md#启动采集和打开看板) · [首次安装](README_ZH.md#首次安装) · [从看板读懂一天](README_ZH.md#从看板读懂一天) · [工作原理](README_ZH.md#工作原理) · [让本地模型解释数据](README_ZH.md#让本地模型解释数据) · [评测集](README_ZH.md#评测集) · [FocusLedger 与 Fole](README_ZH.md#focusledger-与-fole) · [文档](README_ZH.md#文档) · [开发与测试](README_ZH.md#开发与测试)

</details>

## First installation

Use Python 3.11 or newer from the repository root. Collection runs on Windows and macOS. On macOS, use `python3` if needed and grant Screen Recording permission for window titles. Linux can query an existing ledger but cannot collect samples yet.

```bash
python -m pip install -e .
```

Then run the two commands above. Both `start` and `report` initialize the config and database automatically. If upgrading an existing ledger, back it up first as described in section 18 of the CLI guide.

<details>
<summary>Windows · Resume collection at sign-in and add a dashboard shortcut</summary>

To resume collection after Windows updates, run these once using the Python environment you installed above.

```powershell
python -m focusledger autostart install
python -m focusledger tray --shortcut
```

At the next sign-in, look for the **F** icon in the notification area. Click it to open the dashboard. Right-click to pause, resume, switch off automatic startup or quit. The **FocusLedger** desktop shortcut also opens the dashboard. It leaves a stopped collector stopped.

To start the tray and collector now, run `python -m focusledger tray`. The tray and CLI share a single collector lock. See [section 15 of the CLI guide](docs/CLI_USAGE.md#15-start-at-login).

</details>

## Explore a day

Start on **Overview** to see when you were active. To check what happened between 3 and 4 pm, open **Desktop activity**, zoom into that hour and compare foreground apps with idle intervals. Select any screenshot to view it at full size. The screenshots show the current Chinese interface with synthetic data.

<table>
  <tr>
    <td width="74%" align="center"><a href="docs/images/workspace-overview.png"><img src="docs/images/workspace-overview.png" width="100%" alt="Daily focus, activity and sensor status"></a></td>
    <td width="26%" align="center"><a href="docs/images/workspace-overview-mobile.png"><img src="docs/images/workspace-overview-mobile.png" width="100%" alt="The dashboard in a narrow browser"></a></td>
  </tr>
  <tr>
    <td align="center">Daily overview</td>
    <td align="center">Narrow layout</td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%" align="center"><a href="docs/images/workspace-mail.png"><img src="docs/images/workspace-mail.png" width="100%" alt="Two aliases with one week of mail counts"></a></td>
    <td width="50%" align="center"><a href="docs/images/workspace-privacy.png"><img src="docs/images/workspace-privacy.png" width="100%" alt="Separate permission switches for each sensor"></a></td>
  </tr>
  <tr>
    <td align="center">Mailbox activity by account</td>
    <td align="center">Sensor permissions</td>
  </tr>
</table>

<details>
<summary>Match the English instructions to the dashboard buttons</summary>

| In this guide | On screen | In this guide | On screen |
|---|---|---|---|
| Overview | 今日概览 | Desktop activity | 桌面活动 |
| AI Analysis | AI 分析 | Main conversation | 主对话 |
| Sensors | 感知器管理 | Permissions | 权限管理 |
| Mail | 电子邮件 | Screenshots | 屏幕截图 |
| Add account | 添加账号 | Sync all | 同步全部 |
| Read-only AI access | AI 只读查信 | Read this message | 读这封 |
| Local mail history | 查看本地邮箱记录 | Manual access to classic Outlook | 手动访问经典版 Outlook |

</details>

**Main conversation** resumes your latest answered dashboard conversation. Scroll up for earlier turns. In **AI Analysis**, press `Enter` to send or `Shift+Enter` for a new line. The microphone supports [optional local dictation](docs/CLI_USAGE.md#ask-the-local-model-from-the-page-ask-the-analyst) in Mandarin and English.

**Reminders** appear under the bell on Overview and AI Analysis. They use permitted local summaries to flag gaps, long focus sessions, new mail or stale syncs. Selecting one opens a page or fills an unsent draft. Dismiss suggestions for today or turn them off per sensor under **Permissions**. The Windows tray menu also offers opt-in desktop reminders and a test notification.

<details>
<summary>Open the desktop timeline and try five ways to check your day</summary>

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

</details>

## How it works

### From a desktop sample to an activity total

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/architecture-en-dark.svg">
  <img src="docs/images/guide/architecture-en-light.svg" width="100%" alt="A desktop collector writes window and idle samples to SQLite. Python computes totals for the dashboard, CLI, local analyst and optional activity MCP server.">
</picture>

The [collector](focusledger/agent/runner.py) samples once per second by default. SQLite keeps recent samples and archives older days as intervals. The [activity service](focusledger/services/activity.py) computes totals from both. You can review past days with collection stopped or leave collection running after closing the dashboard. The [architecture guide](docs/ARCHITECTURE.md) traces the code and write permissions.

### Four sources, separate controls

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/sources-en-dark.svg">
  <img src="docs/images/guide/sources-en-light.svg" width="100%" alt="Desktop activity goes to the ledger, mail statistics use per-account metadata, screenshots stay in the local viewer and bank CSV data is CLI-only.">
</picture>

**Mail counts and message access have separate permissions.** Opening the dashboard does not sync mail. In **Mail**, allow manual access to classic Outlook for Windows, select **Add account** to give each signed-in store a local alias, choose a date range and select **Sync all**. You can also [import local mail exports](docs/PERSONAL_BENCH.md#import-without-classic-outlook). The overview reports partial coverage and shows a dash when it cannot confirm a zero count.

For “What emails did I receive yesterday?”, enable local mail history, manual Outlook access and **Read-only AI access** under **Permissions → Mail**. The [mail reader](focusledger/services/mail_reader.py) retrieves subjects or excerpts from Outlook on demand. Select **Read this message** to inspect a specific message. A local model can summarize the results. The dashboard keeps mail questions and answers out of saved chat history. The [separate mail MCP server](docs/CLI_USAGE.md#separate-mail-mcp-server) has its own access settings.

**Compare sources by date.** The Windows [`observations` CLI](docs/OBSERVATIONS.md) combines selected mail timestamps, screen change times and bank CSV imports. Preview an import before writing it with `--apply`. Transactions with only a date stay in a separate list. The tool does not infer an exact time or a reason for the payment. Bank records remain CLI-only.

### How two monitors share a storage budget

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/screens-en-dark.svg">
  <img src="docs/images/guide/screens-en-light.svg" width="100%" alt="At 30-second intervals, A changes first, then B. The collector saves four frames across three checks and skips both displays when locked.">
</picture>

At 09:00:30, only display A switches from code to a chart. Display B still shows the same document. At 09:01, only B changes. That produces four saved images across three checks. Locking the computer skips both displays.

- **Enable and review.** On Windows, open **Sensors → Screenshots**, select all displays or the primary one and confirm. Use the tray viewer to inspect frames, run Windows OCR on one image or save a note. Restart older collector processes after upgrading.
- **Defaults.** Check every 30 seconds, adjustable down to one second. Compare frames per display, scale the longest side to at most 1,600 pixels and prefer WebP. Local retention defaults to seven days or 2 GiB, whichever comes first. External archiving requires separate setup and scheduling.
- **Privacy.** Windows DPAPI protects image content for the current user. Time and monitor metadata remain visible. Images stay out of model prompts, MCP and search. Other displays and notifications can contain sensitive text. Pause capture before handling private material. [Storage and deletion guide](docs/SCREENSHOTS.md) · [Capture code](focusledger/services/screenshots.py)

## Ask the analyst

With [Ollama](https://ollama.com/download) running locally, download the default analyst model once. Then ask a question in **Ask the Analyst** or run it from a second terminal.

```bash
ollama pull qwen3.5:9b
python -m focusledger analyst ask "Which app took the most time today?" --trace
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/analyst-en-dark.svg">
  <img src="docs/images/guide/analyst-en-light.svg" width="100%" alt="A local model requests a tool. Python reads the ledger and returns results. Answers have numeric checks and proposed activity edits need approval.">
</picture>

`--trace` shows [tool calls behind the answer](focusledger/services/analyst.py). For an app usage question, the model selects a query, Python totals the time and the analyst checks the answer for unsupported numbers. You can approve or decline a proposed absence or category change, then undo an approved edit. Raw samples stay intact.

The diagram shows the general activity path. The dashboard can answer common [Chinese weekly questions](focusledger/services/weekly.py) directly, including follow-ups, and flags missing days. Without Ollama, try “上周我都干了些啥？” (What did I do last week?) and then “那具体玩了什么游戏？” (Which games did I play?).

### Find a topic in past activity

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/retrieval-en-dark.svg">
  <img src="docs/images/guide/retrieval-en-light.svg" width="100%" alt="Local search combines keyword matches with optional vector similarity using reciprocal rank fusion.">
</picture>

Try searching for *thesis*. [Local search](focusledger/services/search.py) checks indexed window titles, saved conversations and Markdown memories. With optional multilingual embeddings it can also surface related Chinese titles such as “毕业论文”. The search service combines the two rankings and falls back to keyword search when vectors are unavailable. Semantic matches give an estimate of related time. Use activity summaries for daily totals. [Index settings and coverage](docs/CLI_USAGE.md#saved-conversations-memory-and-local-search)

### Data you control

- **Local storage.** SQLite holds the ledger and saved activity conversations. The analyst can update editable Markdown memories after an exchange. You can inspect, undo or disable those updates separately from activity corrections.
- **Sharing.** The optional read-only activity MCP server has three disclosure levels. Its default `standard` policy hides window titles. A local brief defaults to `full`. Review it before pasting it elsewhere. A connected MCP client can forward results to its provider.
- **Limits.** A title can contain sensitive text. Recognized private browser windows have their titles masked. Time since input is a proxy for attention, so a quiet reading session can look like a break.

See [data handling and configuration](docs/ARCHITECTURE.md#data-and-storage) and [MCP setup](docs/CLI_USAGE.md#let-other-clients-ask-mcp-server).

## Benchmark

The current suite has **59 cases** on a synthetic ledger. It tests tool use, memory, retrieval, answers, cost and safety. List the cases without calling a model.

```bash
python -m focusledger analyst bench --list
```

<details>
<summary>Historical comparison · 37 cases, November 2026</summary>

The published comparison used the **earlier 37-case suite** with English prompts on November 12, 2026 (RTX 5070 12 GB, Ollama 0.40, seed 7).

| Model | Cases passed | Median latency | Tokens per case |
|---|---:|---:|---:|
| `qwen3.5:9b` | 37/37 | 6.7 s | 6,617 |
| `qwen3:8b` | 35/37 | 11.8 s | 6,158 |
| `deepseek-r1:8b` | 33/37 | 19.7 s | 6,133 |

One test caught a failed tool call being cached. Another exposed an ambiguous tool description that led all three models to pick the wrong tool. Both issues were fixed. See [evaluation details](docs/ARCHITECTURE.md#benchmark) for individual checks and [reproduction commands](docs/CLI_USAGE.md#grade-models-on-known-answers-analyst-bench).

</details>

### Personal backtest

`python -m focusledger profile-bench` tests four predictions against past desktop records. It runs offline rules by default. Optional comparisons measure how a local model uses daily labels or a statistical profile. Results stay in your data directory. [Backtest instructions](docs/PERSONAL_BENCH.md#backtest-desktop-history)

## FocusLedger and Fole

FocusLedger runs on one computer. The narrow screenshot shows the web layout. **Fole** is the proposed next step with paired devices, shared context, mobile clients and cross-device actions. Current reminders use local rules, and distraction alerts use thresholds and cooldowns.

## Documentation

| Document | English | 中文 |
|---|---|---|
| Command reference | [CLI_USAGE.md](docs/CLI_USAGE.md) | [CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md) |
| Architecture and source | [ARCHITECTURE.md](docs/ARCHITECTURE.md) | [ARCHITECTURE_ZH.md](docs/ARCHITECTURE_ZH.md) |
| Screenshots, OCR and archives | [SCREENSHOTS.md](docs/SCREENSHOTS.md) | [SCREENSHOTS_ZH.md](docs/SCREENSHOTS_ZH.md) |
| Mail and personal backtesting | [PERSONAL_BENCH.md](docs/PERSONAL_BENCH.md) | [PERSONAL_BENCH_ZH.md](docs/PERSONAL_BENCH_ZH.md) |
| Cross-source CLI | [OBSERVATIONS.md](docs/OBSERVATIONS.md) | [OBSERVATIONS_ZH.md](docs/OBSERVATIONS_ZH.md) |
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

After editing the [diagram source](docs/render_readme.py), run `python docs/render_readme.py` to regenerate both covers and all diagram variants. It uses only the Python standard library and never reads a personal ledger.

The [preview builder](docs/preview/README.md) bundles both READMEs and seven guide pairs into one offline page. Changing languages keeps your place in the current section.
