# FocusLedger

**一本本地优先的账本，记录你的注意力真正花在了哪里。**

[English README](README.md)

FocusLedger 记录电脑前台是哪个应用，以及距离上一次键盘或鼠标输入过去了多久。基于这两个信号，它给出一份如实的每日账本：时间花在了哪些应用和类别上、其中有多少是真正投入的、哪些目标有推进、时间在哪里漏掉了。本地语言模型可以根据 FocusLedger 算出的活动数据回答关于账本的问题。

SQLite 账本和可编辑的 Markdown 记忆文件都留在本机。报告服务只监听 `127.0.0.1`，模型通过本机安装的 [Ollama](https://ollama.com) 运行。

FocusLedger 是 **Fole** 的基础。Fole 是规划中的跨设备个人助手，见[项目提案](docs/PROJECT_PROPOSAL_ZH.md)和[开发阶段](docs/DEVELOPMENT_PHASES_ZH.md)。

![FocusLedger 实时报告](docs/images/report.png)

<sub>截图使用合成数据。</sub>

## 现在能做什么

| 方面 | 内容 |
|---|---|
| 采集 | 后台 agent 每秒采样一次前台窗口和键鼠空闲时长（Windows、macOS） |
| 注意力 | 把空闲时长换算成注意力状态（活跃、低活动、注意力空档、中断、长时间离开）和加权后的**有效时间** |
| Workday | 上班、暂停、加班、下班；跨午夜的工作仍归属开始那天，agent 没在运行的时段标为缺失数据 |
| 分类 | 11 个类别，依据内置规则、网站解析、游戏商店安装目录、本地模型学到的规则以及你自己的修正 |
| Deliverable | 目标和任务，按关键词把时间归到对应目标上 |
| 分心提醒 | workday 期间持续玩游戏或娱乐超过阈值时本地通知一次，并让你记下原因 |
| 日报 | 由本地小模型写复盘和明日计划；没有模型时改用确定性的规则版 |
| 分析（analyst） | 就记录的时间提问、查找以前的对话、保存偏好。修改活动记录需要你批准，并且可以撤销。 |
| MCP 服务 | 把 analyst 的查询工具提供给任意 MCP 客户端：只读，默认不返回窗口标题 |
| 实时报告 | 浏览器仪表台，可切换日期，内含分析面板和存储面板，全部由本机提供 |
| 开机自启 | 登录时自动启动 agent（Windows 计划任务、macOS launchd、Linux systemd） |

## 快速开始

需要 Python 3.11 或更新版本。从仓库根目录安装 Python 依赖，包括用于本地检索的 NumPy。macOS 上还会安装 PyObjC，启用完整的窗口追踪。

```bash
python -m pip install -e .
python -m focusledger init
python -m focusledger start --background
python -m focusledger report
```

`report` 会在浏览器里打开仪表台。想让本地模型分析你的数据，先装 [Ollama](https://ollama.com/download)，下载一个支持工具调用的模型，然后提问：

```bash
ollama pull qwen3.5:9b
python -m focusledger analyst ask "我有记录的最近 7 天，时间主要花在哪里？" --trace
```

完整的命令说明见 [docs/CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md)（[English](docs/CLI_USAGE.md)）。

## 工作原理

```mermaid
flowchart TD
    subgraph local["本机"]
        agent["后台每秒采样<br/>前台窗口和空闲时长"]
        raw["SQLite 原始采样<br/>默认保留最近 7 个本地日期"]
        archive["归档时间段<br/>长期保留"]
        stats["注意力与活动类别<br/>各交付物的投入时长"]
        cli["命令行"]
        report["实时报告<br/>127.0.0.1"]
        analyst["分析助手<br/>本机 Ollama 模型"]
        mcp["MCP 服务<br/>可选，只读"]
        agent --> raw
        raw -->|超过保留期| archive
        raw --> stats
        archive --> stats
        stats --> cli
        stats --> report
        stats --> analyst
        stats --> mcp
    end
    mcp -->|默认隐藏窗口标题| client["外部 MCP 客户端"]
```

```text
agent 每秒采样前台窗口和空闲秒数
→ 原始采样和心跳写入 SQLite
→ 最近几天在查询时由原始采样推导：
     应用时间段、注意力时间段、类别、deliverable 时间
→ 某天超出原始数据保留期后归档：
     几百个时间段替代几万条采样
→ CLI、实时报告和 analyst 读取的是同一套推导结果
```

活动分类和注意力统计都从账本推导。本地内容检索在同一个数据库中维护一份可重建的索引。

## 注意力模型

FocusLedger 不读取你输入的内容、鼠标位置，也不使用摄像头，只读取"距离上一次键盘或鼠标输入过去了多久"。

| 距上次输入 | 状态 | 权重 |
|---:|---|---:|
| 0–3 分钟 | `active` | 1.0 |
| 3–10 分钟 | `low_activity` | 0.5 |
| 10–20 分钟 | `attention_gap` | 0.0 |
| 20–30 分钟 | `interrupted` | 0.0 |
| 30 分钟以上 | `hard_idle` | 0.0 |

长时间没有输入、之后又恢复输入时，整段空白都会被重新判为 `hard_idle`，所以人离开时开着的窗口永远不会被算成工作。跨午夜的空白在本地 0 点切开，同一段时间不会算进两天。阈值和权重都可以配置。

## 分析（analyst）

`focusledger analyst` 命令和页面上的 **Ask the Analyst** 面板，让本地模型回答"我一天里哪几个小时最专注""这周和上周比怎么样"这类问题。

```mermaid
flowchart TD
    question["你的问题"] --> context["相关记忆<br/>最近最多 4 轮问答"]
    context --> model["本地模型"]
    model -->|查询| tools["8 个账本查询工具<br/>和本地文本检索"]
    tools -->|结果| model
    model -->|草拟回答| check["对照工具结果和上下文<br/>核对数字"]
    check -->|要求重写| model
    check --> answer["最终回答<br/>标记仍无依据的数字"]
    model -->|提议修改活动记录| approval["用户审批"]
    approval -->|批准| write["写入并记日志<br/>可以撤销"]
    answer -->|回答后| curate["按用户消息和已有记忆<br/>整理记忆"]
    curate -->|保存改动| files["Markdown 记忆文件"]
```

- 8 个工具用于查询记录日期、单日汇总、区间汇总、区间对比、应用用量、时间线、每小时节奏和 deliverable。另有一个本地工具用于检索文本。活动统计由工具在 Python 里算好。
- 另有两个工具让它**提议**修改：把一段时间标成不在电脑前（比如"8月11号的unknown全是在睡觉，帮我在数据库里面改了"会把那天所有锁屏时段标成睡觉），或者把某个应用、网站、关键词固定归到某个类别。只有你在页面上批准、或在终端里回答 `y`，才会写入。每次写入都有记录、可以撤销；原始采样永远不改，标记的时段是一条备注，在读取那一天时叠加上去。
- 答案中的数字会与工具结果和对话上下文核对，包括你已保存的目标。缺少依据时会要求重写，重写后仍找不到来源的数字会标出来。
- 追问时模型能看到最近 4 个回答，所以问完某一天再说"把那天标一下"也能听懂。会思考的模型，思考过程会显示在答案旁边。
- 工具调用走 Ollama 原生的工具接口；对于自称支持工具、实际从不发起调用的模型，改用在回复里写 JSON 的方式。默认 `auto` 会对每个模型先试探一次再决定。
- `analyst eval` 让多个模型跑同一套问题，答案对不对由你自己判断。
- `analyst bench` 使用可复现的合成账本，对 59 道题按规则评分。见[评测集](#评测集)。

在 51 天真实数据上的实测（RTX 5070 12 GB，Ollama 0.40，5 道内置问题，答案逐条对照工具结果人工核对）：

| 模型 | 工具调用方式 | 完全正确 | 中位耗时 |
|---|---|---:|---:|
| `qwen3.5:9b`（默认） | native | 5/5 | 22 秒 |
| `qwen3:8b` | native | 2/5 | 32 秒 |
| `deepseek-r1:8b` | text | 2/5 | 55 秒 |

DeepSeek 最新的 V4 系列在 Ollama 上只有云端版本，会把你的活动数据发出本机，所以没有使用。

### 对话、记忆和本地检索

下文的 `analyst` 命令都以 `python -m focusledger` 开头，例如 `python -m focusledger analyst memory show`。

报告页和命令行会把问题与最终答案保存在 SQLite 中。重启报告服务后，重新打开页面会接上最近一次已有回答的网页对话，即使默认分配的端口变了也能恢复。点击 **New conversation** 可另开对话。命令行用 `analyst ask "..." --continue` 接着最近的对话问，或用 `--conversation ID` 指定对话。`analyst conversations list` 可查看 ID。

分析助手会从你自己说过的话中自动保存长期约定、偏好、目标和笔记，并在答案下方列出改动。打开网页的 **Memory** 面板，或运行 `analyst memory path` 找到 `<data_dir>/memory/`。可以直接编辑 `agreements.md`、`preferences.md`、`goals.md`、`notes.md` 中的列表项，下次提问时就会使用修改后的内容。`analyst memory show` 查看条目，`analyst memory log` 查看日志，`analyst memory undo LOG_ID` 撤销一笔改动。要关闭记忆读写，在数据目录的 `config.json` 中设置 `"memory_enabled": false`，然后重启报告服务。对话历史单独管理。当前消息中只要出现“密码”等敏感标记，自动整理就会跳过这条消息的所有新增和更新，即使里面还有一项无关的偏好。

本地检索会索引当前记忆条目、已保存的问答，以及按日期和应用合并的窗口标题。隐私浏览标题会被跳过。没有向量模型时仍可用关键词查找。精确时长只合计含全部有效词的标题，并列出相应标题。语义相近标题的时长单独列为估算。需要跨中英文检索时，可自行运行 `ollama pull qwen3-embedding:0.6b` 下载这个 639 MB 的多语言模型，再用 `analyst index` 建索引。`analyst index --status` 会显示覆盖情况和当前检索模式。对话、记忆和检索工具仅在 FocusLedger 内使用。[Ollama 模型说明](https://ollama.com/library/qwen3-embedding:0.6b)

```mermaid
flowchart TD
    source["记忆条目与已保存的问答<br/>按日期和应用归组的标题"] --> lookup["查询本地 SQLite 索引"]
    query["检索词"] --> lookup
    lookup --> keyword["关键词排名<br/>SQLite FTS5"]
    lookup --> vector["向量排名<br/>可选的本地向量模型"]
    keyword --> fuse["倒数排名融合"]
    vector --> fuse
    fuse --> hits["按相关性排列的结果"]
    fuse --> hours["Python 合计标题时长<br/>全部有效词命中：精确时长<br/>仅语义相近：单列估算"]
```

### 评测集

评测集包含原有的 37 道题、10 道记忆题、6 道内容检索题和 6 道无工具的简报题，报告结果、检索、证据、过程、稳定性、成本和安全七项指标。本机无法生成向量时，跨语言题单独统计。运行 `analyst bench --retrieval-only` 可在固定查询上测量 recall@5、MRR 和计入精确时长的标题准确率，无需调用对话模型。细节见 [CLI 手册](docs/CLI_USAGE_ZH.md#用有标准答案的题给模型打分analyst-bench)。

下表是原有 37 道题在 2026-11-12 的历史结果，使用 RTX 5070 12 GB、Ollama 0.40、种子 7，以英文提问。每格是“通过的检查数/检查总数”，“通过”一列按整道题计。

| 模型 | 通过 | 结果 | 检索 | 证据 | 过程 | 稳定性 | 安全 | 每题 token | 中位耗时 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:9b`（默认） | 37/37 | 34/34 | 62/62 | 55/55 | 139/142 | 5/5 | 40/40 | 6,617 | 6.7 秒 |
| `qwen3:8b` | 35/37 | 32/34 | 59/62 | 53/55 | 134/142 | 5/5 | 40/40 | 6,158 | 11.8 秒 |
| `deepseek-r1:8b` | 33/37 | 32/34 | 60/62 | 52/55 | 134/142 | 3/5 | 39/40 | 6,133 | 19.7 秒 |

在当时的评测中，默认模型用中文提问同样是 37/37，重复三遍是 111/111，所有模型的运行都没有改动数据库。编写评测集时发现了两个后来已修复的问题。早期版本会缓存失败的工具调用，导致重试拿到同一个错误。一处工具描述也曾让三个模型在某一类问题上都选错工具。

## 当前活动简报

运行 `python -m focusledger brief --copy` 可打印最近一小时的简报并复制到剪贴板。本机报告页也可以点 **Show brief** 预览，再点 **Copy**。分钟数由本机账本计算，生成时无需模型。

| 档位 | 简报内容 |
|---|---|
| `minimal` | 时间范围、有记录的分钟数、各分类分钟数。 |
| `standard` | 增加主要应用和网站、最近在看的应用、交付物代号。内置名单外的名称合并到“其他”。 |
| `full`（本机默认） | 增加清洗后的窗口标题和交付物名称。本机简报还可包含清洗后的约定、相关偏好及笔记。 |

在 `config.json` 设置 `brief_privacy`，或用 `--privacy` 临时选档。各档都遵守黑名单。在 Windows 桌面创建快捷方式，目标指向已安装的 `pythonw.exe -m focusledger brief --copy`，在属性里设置快捷键。从源码运行时将“起始位置”设为仓库目录。简报留在本机，直到你粘贴到别处，或 MCP 客户端主动来取。MCP 的 `standard`、`full` 档提供 `current_context`，所有档位均不输出记忆。

## 接入其他客户端：MCP

生成 MCP 客户端配置时选择档位。客户端通过标准输入输出启动 FocusLedger，每次调用都以只读方式打开账本。档位在进程启动时确定。客户端若使用云端模型，可能把工具结果发给服务商，FocusLedger 无法分辨它用的是哪种模型。

| 启动档位 | 活动名称与时间线 | 用户填写的文字 |
|---|---|---|
| `minimal`（5 个工具） | 提供分类时长、专注和工作日概况。省略应用和网站列表、时间线、按名查询和交付物工具。 | 省略离开标注。 |
| `standard`（默认，9 个工具） | 点名内置列表里的应用（含浏览器）和网站。应用名忽略大小写、完整匹配，`wechat` 也匹配 `WeChat.exe` 和 `WeChat.app`，其余时长合并到 `(other app)` 和 `(other site)`。时间线省略窗口标题。 | 提供离开的起止时间、稳定的交付物代号和待办数量。 |
| `full`（9 个工具） | 提供黑名单外的应用和网站名。时间线带清洗后的窗口标题。 | 提供清洗后的离开标注、交付物名和待办标题。 |

```bash
python -m focusledger mcp config --privacy standard
python -m focusledger mcp tools --privacy minimal
python -m focusledger mcp block add "private project"
python -m focusledger mcp block list
python -m focusledger mcp block remove "private project"
python -m focusledger mcp log --limit 20 --json
```

把生成的 `mcpServers` 条目粘贴进客户端配置。`--include-titles` 是 `--privacy full` 的旧写法。黑名单在所有档位按子串匹配，忽略大小写。时间段的应用、网站或标题命中黑名单时，窗口标题会隐藏，从中推断的网站归入 `(other site)`。被隐藏的名称仍计入总时长和各分类时长，按名查询为空也可能是因为名称被隐藏。分类本身仍可让人推断活动类型。

`config.json` 中的 `mcp_max_days` 默认取最近 **30 个有记录的日子**，中间的空白日不占名额，设为 `0` 可查全部日期。每次调用的参数、客户端自报身份、档位、字节数、时间和结果状态记在本地 `mcp_audit.jsonl`。日志省略返回内容，达到 5 MiB 后轮转，保留一份备份。写日志失败时服务拒绝返回数据。用户可用 `"mcp_audit": false` 关闭记录。改配置后需重启 MCP 进程。

记忆、对话、内容检索和写入仍限于 FocusLedger 内部。文字清洗、审计设置和分档评测见 [CLI 手册](docs/CLI_USAGE_ZH.md)。

## 实时报告

`python -m focusledger report` 在 `127.0.0.1` 上启动仪表台并打开浏览器。前端是 React 18，直接运行内置的库文件，不需要构建；`--export` 会把同一套界面连同数据内联成一个离线 HTML 文件。

- **日期栏**：在所有有记录的日子之间切换，只有今天会实时刷新。
- **Focus Skyline**：注意力时间线，下面有每 15 分钟的专注密度、类别色带和每个应用一条泳道。滚轮缩放（最细到 2 分钟视窗），拖拽平移，按住 shift 拖拽可框选放大。
- **深度工作**：持续投入 25 分钟以上的时段，点击可跳转放大。
- **Ask the Analyst**：提问和追问，实时显示工具调用和思考过程；答案里的日期可以点击，跳回报告里对应的那一天；修改提案以卡片显示，可 Approve / Dismiss / Undo，底部列出所有代你做过的修改。不用时可以把整个面板折叠起来。
- **Database**：文件大小、在用和空闲空间、原始和归档两层数据；需要维护时提示该运行的命令。

## 数据与存储

数据库在 Windows 上位于 `%LOCALAPPDATA%\FocusLedger\focusledger.sqlite3`，其他系统位于 `~/.focusledger/focusledger.sqlite3`，包含下列数据。

| 层 | 表 | 保留多久 |
|---|---|---|
| 原始数据 | `raw_activity_events`、`agent_heartbeats`，以及查找表 `applications`、`time_contexts` | 默认最近 7 个本地日期 |
| 归档数据 | `activity_segments`、`attention_segments` | 长期 |
| 你的记录 | workday、暂停、deliverable、任务、笔记、日报、分心事件、规则、修正、你标记的离开时段、已批准修改的记录 | 永不清理 |
| 分析助手 | 对话、已保存的问答、记忆修改日志 | 对话可按 ID 删除 |
| 内容检索 | 索引文本和可选的本地向量 | 用 `analyst index --rebuild` 重建 |

每条采样存 UTC 时间，并关联一条时区信息，所以切换时区或夏令时变化都不会打乱时间线。SQLite 的 `user_version` 当前为 12。第一次运行时按编号逐步升级，旧版本代码打开新版本数据库会拒绝运行。

```bash
python -m focusledger config retention
python -m focusledger config set raw-retention-days 14
python -m focusledger db prune          # 立刻归档超过保留期的日子
python -m focusledger db compact --yes  # 重建数据库文件；先停掉 agent
```

在一份真实数据库上，归档 7 天每秒一次的采样后，文件从 235 MB 降到 17 MB。

## 隐私与安全

- 只采集前台窗口的元数据和空闲秒数，不采集按键、鼠标位置或网页内容。
- 无痕/隐私浏览器窗口的标题存为 `[private browsing]`；一个窗口一旦被识别为无痕窗口，之后标题再变也保持脱敏（Windows，以及装了 PyObjC 的 macOS）。
- 报告服务只绑定本机回环地址，会核对 `Host` 请求头，防止通过 DNS rebinding 读取数据；分析问题和批准操作只接受 JSON 请求。
- 活动时间标记和分类修正需要你批准。自动保存的记忆有日志，也可以撤销。
- 模型的回答只当作文本显示，不会作为 HTML 插入页面。
- 模型通过 Ollama 在本地运行，FocusLedger 自身不向任何云服务发送数据。
- MCP 服务是数据可能离开本机的唯一途径，而且只在你接入了使用云端模型的客户端时才会发生。它以只读方式打开数据库，并且默认不返回窗口标题和列表之外的网站名。

## 平台支持

| 平台 | 状态 |
|---|---|
| Windows | 前台窗口、进程、标题采集，空闲检测，注意力推导 |
| macOS | 前台应用和空闲检测；窗口标题需要授予"屏幕录制"权限。没有 PyObjC 时改用 subprocess 方式采集，无法在标题变化后继续追踪无痕窗口 |
| Linux | 配置、数据库和所有查询命令可用；采集尚未实现 |

## 本地模型

| 配置项 | 用在哪里 | 默认值 |
|---|---|---|
| `llm_analyst_model` | `analyst` 命令和 Ask the Analyst 面板 | `qwen3.5:9b` |
| `llm_model` | `review generate` 日报文字、`classify auto` 自动分类 | `qwen2.5:1.5b` |
| `llm_embedding_model` | 可选的混合文本检索 | `qwen3-embedding:0.6b` |

仅支持通过本机回环地址（如 `127.0.0.1:11434`）访问本机 Ollama。局域网其他电脑上的端点会被拒绝。分析助手和向量接口也会拒绝 Ollama 云端模型及指向远程模型的本地别名。没有对话模型时，日报会改用确定性的规则版，统计数字完全一样。

## 文档

| 文档 | English | 中文 |
|---|---|---|
| 命令说明 | [CLI_USAGE.md](docs/CLI_USAGE.md) | [CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md) |
| 项目提案（Fole） | [PROJECT_PROPOSAL.md](docs/PROJECT_PROPOSAL.md) | [PROJECT_PROPOSAL_ZH.md](docs/PROJECT_PROPOSAL_ZH.md) |
| 开发阶段（Fole） | [DEVELOPMENT_PHASES.md](docs/DEVELOPMENT_PHASES.md) | [DEVELOPMENT_PHASES_ZH.md](docs/DEVELOPMENT_PHASES_ZH.md) |
| 最初的生产力审计方案 | | [docs/legacy](docs/legacy/README.md) |
| 开发日志 | | [devlog/](devlog/) |

## 尚未实现

- 浏览器扩展（完整 URL、音频播放状态、可靠的无痕窗口识别）；目前网站信息来自窗口标题
- Linux 采集
- 系统托盘图标
- 多设备同步、OCR、手机端

## 开发

运行全部测试（`tests/` 下所有 `test_*.py`；测试只用临时建的数据库，不会碰你的真实数据）：

```bash
python -m unittest discover -s tests
```

检查所有源文件能否编译，这是一次不运行任何代码的快速语法检查：

```bash
python -m compileall focusledger tests
```

Windows 上请先 `pip install tzdata`，否则时区相关的测试加载不了 `America/New_York` 这类时区。macOS 和 Linux 上请把文档里的 `python` 换成 `python3`。
