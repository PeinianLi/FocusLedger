# FocusLedger 系统架构

[English](ARCHITECTURE.md) · [项目介绍](../README_ZH.md) · [CLI 手册](CLI_USAGE_ZH.md) · [源码目录](../focusledger/)

## 启动采集和打开看板

```bash
python -m focusledger start --background
python -m focusledger report
```

新环境请先看[首次安装](../README_ZH.md#首次安装)。第一条命令启动后台采集进程，第二条启动只监听本机的看板服务。两者使用同一个 SQLite 文件。即使停止采集，看板仍可查询历史。关闭浏览器标签页后，两个进程都还在运行。在报告终端按 `Ctrl+C` 关闭服务，用 `python -m focusledger stop` 请求停止采集。

![前台信号如何进入 SQLite 账本，随后由三个入口读取](images/architecture-zh.svg)

## 可选数据源如何进入工作区

| 入口 | 读取与存储 | 可见范围 |
|---|---|---|
| 感知器管理 | `services/sensors.py` 按来源注册状态、摘要、权限和操作。 | 概览按授权生成统计。`proactive.py` 使用本地统计生成提示，托盘提醒需单独开启。 |
| 邮箱 | `outlook_bridge.py` 手动读取已绑定的经典 Outlook 存储区。`mail_sensor.py` 按别名记录方向、时间和去重标识。 | `mail_reader.py` 按需查标题和正文。网页查信结果不进主对话历史。独立邮件 MCP 另行启动。 |
| Windows 截图 | `screenshots.py` 逐屏比较，压缩后以 DPAPI 保护图片。`screen_events.py` 单独保存确认过的笔记。 | 看板仅提供状态与控制。系统 OCR 由用户在回看器触发。外置归档与本机笔记有独立生命周期。 |
| 银行 CSV | `personal_timeline.py` 先校验交易号，明确应用后写入本机加密记录。 | 仅限指定来源的 observations 命令。未接入 AI 问答、MCP 或网页。 |

代码路径以 `focusledger/` 为起点。主账本以外的数据库、截图和笔记需要分别考虑备份与清理。

## Windows 登录与托盘

```mermaid
flowchart TD
    A["当前用户登录"] --> B["FocusLedgerAgent 计划任务"]
    B --> C["pythonw · tray"]
    D["桌面快捷方式 · tray --open"] --> E["打开看板或通知已有托盘"]
    E --> F["本机看板 · 127.0.0.1"]
    C --> G["采集线程"]
    H["CLI · start"] --> I{"同一账本的采集锁"}
    G --> I
    I -->|其他进程已持有| J["放弃重复采集"]
    I -->|取得锁| K{"已暂停？"}
    K -->|是| L["更新心跳，跳过传感器"]
    K -->|否| M["读取窗口和空闲时长"]
    L --> K
    M --> K
```

1. [登录任务](../focusledger/services/autostart.py)只在当前用户的交互式会话运行。它保存解释器、项目目录和数据目录，允许电池供电，运行时间不限。任务异常失败时，Windows 每隔一分钟重试一次，最多三次。
2. [托盘](../focusledger/windows.py)按账本和桌面会话区分实例。再次调用通过 Windows 事件通知已有托盘。看板首次打开时才监听本机随机端口。浏览器标签页关闭后仍可复用，托盘退出时关闭服务。
3. [采集锁与暂停](../focusledger/agent/control.py)使用两种机制。操作系统文件锁随持有进程退出而释放，残留空锁文件不表示正在运行。暂停截止时间保存在 SQLite 设置中，跨重启生效。
4. [采集循环](../focusledger/agent/runner.py)在访问传感器前检查控制状态。单次采样错误会记录错误心跳并继续轮询。托管线程意外抛出异常时，托盘分别等待 5、20、60 秒再试。正常停止、主动退出和重复实例不会触发重试。独立 CLI 进程不受托盘重试机制管理。

[操作步骤](CLI_USAGE_ZH.md#15-开机自启) · [回归测试](../tests/test_desktop.py)

## 跟踪一条采样

假设 14:00 时前台是编辑器。到了 14:05，键鼠已经静止了几分钟，编辑器依然打开。窗口能说明**哪个应用在前台**，空闲计时器能说明**多久没有输入**。仅靠这两项，无法判断你在读代码还是离开了座位。

| 步骤 | 程序做了什么 | 源码 |
|---|---|---|
| 1. 启动 | `cmd_start` 检查配置并迁移数据库。加上后台选项后，启动单独的 Python 进程。 | [CLI](../focusledger/cli.py) · [初始化](../focusledger/cli_support.py) |
| 2. 采样 | `run_agent` 默认每秒查询前台窗口和空闲秒数，并写心跳来标记采集器状态。 | [采集循环](../focusledger/agent/runner.py) · [心跳](../focusledger/agent/heartbeat.py) · [Windows](../focusledger/platform/windows.py) · [macOS](../focusledger/platform/macos.py) |
| 3. 存储 | `record_activity_snapshot` 先调用 `sanitize_snapshot` 处理已识别的隐私窗口。每个事件都关联应用及采样时的时区信息。 | [隐私处理](../focusledger/services/privacy.py) · [活动记录](../focusledger/services/activity.py) · [表结构](../focusledger/db/schema.sql) |
| 4. 还原时间段 | `day_segments` 优先用当天的原始记录推导活动和注意力区间。原始记录归档后，改读已存的区间，再叠加离开标注。 | [时间段计算](../focusledger/services/activity.py) · [权重策略](../focusledger/services/attention.py) · [归档](../focusledger/services/retention.py) |
| 5. 解释时间 | 规则识别应用和站点，人工修正调整类别，关键词把时间归到交付目标。未采集的时段可保留为数据缺口。 | [分类](../focusledger/services/classify.py) · [工作日](../focusledger/services/workday.py) · [交付目标](../focusledger/services/deliverables.py) |
| 6. 展示 | `build_report_data` 汇总选定日期。浏览器向本机服务请求更新。导出的独立 HTML 快照内含数据，分享前需要检查。 | [报告](../focusledger/services/report.py) · [HTTP 服务](../focusledger/server/app.py) · [React 页面](../focusledger/server/static/app.js) |

### 日期、工作日与分心提醒

时间线按**本地自然日**划分。**工作日**可以跨越午夜。后台采集和标记开始工作是两个独立操作。

在工作或加班状态下，[`_check_distraction`](../focusledger/agent/runner.py) 将当前应用类别和配置的采样间隔传给 [`DistractionTracker.observe`](../focusledger/services/alerts.py)。类别切换就重新计时。默认连续游戏 10 分钟或娱乐 15 分钟触发提醒，同类提醒冷却 15 分钟。程序记录事件后，你可以补充原因。这条规则使用同类采样的连续时长，和下方的注意力加权分开计算，无需调用模型。

### 归档如何保留历史

原始数据默认保留今天和前六个本地日期。[`apply_retention`](../focusledger/services/retention.py) 逐日处理更早的记录，在同一事务中写入活动段和注意力段，再移除相应的原始事件。归档保留历史区间。后来修改空闲阈值，不能恢复已归档日期逐秒的采样。

## 注意力模型

注意力模型按距离上次键鼠输入的秒数分段。下表列出默认值，达到下一档阈值就切换状态。

| 距上次输入 | 状态 | 权重 |
|---:|---|---:|
| 0–3 分钟 | `active` | 1.0 |
| 3–10 分钟 | `low_activity` | 0.5 |
| 10–20 分钟 | `attention_gap` | 0.0 |
| 20–30 分钟 | `interrupted` | 0.0 |
| 30 分钟以上 | `hard_idle` | 0.0 |

**举例**　假设有 10 分钟归为 `active`、6 分钟归为 `low_activity`，则有效时间为 10 × 1 + 6 × 0.5 = **13 分钟**。这只是根据输入活动做出的估计。长时间静止后恢复操作，整段空闲可能被重新归入 `hard_idle`。跨午夜时按本地零点切分，阈值和权重均可调整。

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

备份、归档和压缩命令见 [CLI 手册](CLI_USAGE_ZH.md)第 18 节。一次历史测试中，归档 7 天的采样使数据库从 235 MB 减小到 17 MB，实际压缩幅度取决于活动模式。

## 实时报告

`python -m focusledger report` 在 `127.0.0.1` 上启动仪表台并打开浏览器。前端是 React 18，直接运行内置的库文件，不需要构建；`--export` 会把同一套界面连同数据内联成一个离线 HTML 文件。

- **日期栏**：在所有有记录的日子之间切换，只有今天会实时刷新。
- **Focus Skyline**：注意力时间线，下面有每 15 分钟的专注密度、类别色带和每个应用一条泳道。滚轮缩放（最细到 2 分钟视窗），拖拽平移，按住 shift 拖拽可框选放大。
- **深度工作**：持续投入 25 分钟以上的时段，点击可跳转放大。
- **Ask the Analyst**：提问和追问，实时显示工具调用和思考过程；答案里的日期可以点击，跳回报告里对应的那一天；修改提案以卡片显示，可 Approve / Dismiss / Undo，底部列出所有代你做过的修改。不用时可以把整个面板折叠起来。
- **Database**：文件大小、在用和空闲空间、原始和归档两层数据；需要维护时提示该运行的命令。

## 跟踪一次提问

用 `--trace` 问「我今天用得最久的应用是什么？」下面是一条可能的路径，具体调用由模型选择。

1. [命令行](../focusledger/commands/analyst_cmd.py)或[看板](../focusledger/server/app.py)把问题交给 [`analyze`](../focusledger/services/analyst.py)。[`context.assemble`](../focusledger/services/context.py) 选取相关记忆、近期对话和本轮可用工具的参数定义。
2. 本地 [Ollama 模型](../focusledger/services/llm.py)可以先请求 `list_days`，再请求 `day_summary`。每次由 Python 查询账本并把结果交回模型。同一次回答里，重复的成功查询可以复用结果，失败的调用允许重试。
3. `ungrounded_numbers` 对照已知资料核查草稿中的数字。缺少依据时，程序可要求模型重写，最后标出仍未找到来源的数字。数字有出处也不能保证模型对它的解释正确。
4. 如果用户追问「把这个应用归类为游戏」，模型可提议 `correct_category`，经用户批准后才由 [`changes.apply`](../focusledger/services/changes.py) 写入。撤销依赖修改日志。另一个工具 `mark_absent` 给时间线叠加离开标注。两种操作都保留原始采样。

### 一次提问会经过哪些模块

[任务调度器](../focusledger/server/analyst_jobs.py)一次确定日期和处理路径。邮件交给邮件阅读器，日回顾和周回顾可直接由本机程序统计。符合条件的截图回顾会单独检查权限并使用本机视觉模型。其他问题进入通用分析器。

| 职责 | 实现 |
|---|---|
| 选择模型协议并检查工具调用格式 | [协议解析](../focusledger/services/harness/protocol.py) |
| 限制模型轮数与重试次数，回传工具结果 | [对话循环](../focusledger/services/harness/runtime.py) |
| 检查公开工具范围，在单次回答中复用成功查询 | [调用调度](../focusledger/services/harness/dispatch.py)和[工具定义](../focusledger/services/harness/tools.py) |
| 核对数字证据，说明待批准的变更 | [数字核对](../focusledger/services/harness/grounding.py)和[回答处理](../focusledger/services/harness/response.py) |
| 保存最终对话，根据用户陈述整理记忆 | [记忆处理](../focusledger/services/harness/memory.py) |

在线看板和离线 HTML 报告按[相同顺序](../focusledger/services/report.py)加载时间轴、详情面板、回答展示和对话脚本。工作区和语音脚本仅由在线页面加载。[浏览器测试](../tests/browser_smoke.py)使用合成活动验证两种页面。

[事件重建接口](OBSERVATIONS_ZH.md#离线事件重建)与在线分析器分开运行，不会自动写入长期记忆。

### 谁能改什么

| 入口 | 可以读取或生成 | 写入边界 |
|---|---|---|
| 看板和命令行 | 时间统计、时间线、目标、日报 | 用户通过明确的操作管理工作日和目标。采集器独立写入采样。 |
| 本地分析助手 | 8 个账本查询工具和本地文本检索 | 2 个工具可以提出活动修改，用户批准后才生效。 |
| 对话与记忆 | [已保存问答](../focusledger/services/conversations.py)和 [Markdown 条目](../focusledger/services/memory.py) | [自动整理](../focusledger/services/memory_curator.py)有独立的日志、撤销和关闭选项。 |
| 外部 MCP | 启动时按档位开放 5 或 9 个工具 | [只读打开数据库](../focusledger/services/mcp.py)，进行[字段过滤](../focusledger/services/mcp_privacy.py)，另外写[审计日志](../focusledger/services/mcp_audit.py)。不开放对话、记忆文件和修改工具。 |

本地助手兼容原生工具调用和文本 JSON 协议。默认 `auto` 会探测模型能力，便于用同一套工具和账本比较不同模型。

### 分析助手如何调用工具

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

### 对话、记忆和本地检索

下文的 `analyst` 命令都以 `python -m focusledger` 开头，例如 `python -m focusledger analyst memory show`。

报告页和命令行会把问题与最终答案保存在 SQLite 中。重启报告服务后，重新打开页面会接上最近一次已有回答的网页对话，即使默认分配的端口变了也能恢复。网页通过时间戳与行号组合游标分页，默认接续同一条主对话。常见中文周回顾由 `services/weekly.py` 按本地周一至周日计算，追问从本机周报的日期标题恢复范围后重新计数。`services/proactive.py` 只使用已授权的本机统计生成提示，按感知器分别保存当天的收起状态。命令行用 `analyst ask "..." --continue` 接着最近的对话问，或用 `--conversation ID` 指定对话。`analyst conversations list` 可查看 ID。

分析助手会从你自己说过的话中自动保存长期约定、偏好、目标和笔记，并在答案下方列出改动。打开网页的 **Memory** 面板，或运行 `analyst memory path` 找到 `<data_dir>/memory/`。可以直接编辑 `agreements.md`、`preferences.md`、`goals.md`、`notes.md` 中的列表项，下次提问时就会使用修改后的内容。`analyst memory show` 查看条目，`analyst memory log` 查看日志，`analyst memory undo LOG_ID` 撤销一笔改动。要关闭记忆读写，在数据目录的 `config.json` 中设置 `"memory_enabled": false`，然后重启报告服务。对话历史单独管理。当前消息中只要出现“密码”等敏感标记，自动整理就会跳过这条消息的所有新增和更新，即使里面还有一项无关的偏好。

查询入口在 [search.py](../focusledger/services/search.py)，使用[可重建的本地索引](../focusledger/services/search_index.py)。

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

## 当前活动简报

运行 `python -m focusledger brief --copy` 可打印最近一小时的简报并复制到剪贴板。本机报告页也可以点 **Show brief** 预览，再点 **Copy**。分钟数由本机账本计算，生成时无需模型。

| 档位 | 简报内容 |
|---|---|
| `minimal` | 时间范围、有记录的分钟数、各分类分钟数。 |
| `standard` | 增加主要应用和网站、最近在看的应用、交付物代号。内置名单外的名称合并到“其他”。 |
| `full`（本机默认） | 增加清洗后的窗口标题和交付物名称。本机简报还可包含清洗后的约定、相关偏好及笔记。 |

在 `config.json` 设置 `brief_privacy`，或用 `--privacy` 临时选档。各档都遵守黑名单。在 Windows 桌面创建快捷方式，目标指向已安装的 `pythonw.exe -m focusledger brief --copy`，在属性里设置快捷键。从源码运行时将“起始位置”设为仓库目录。若启用了跨设备剪贴板，请先检查内容再复制。MCP 的 `standard`、`full` 档提供 `current_context`，所有档位均不输出记忆。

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

记忆、对话、内容检索和写入仍限于 FocusLedger 内部。文字清洗、审计设置和分档评测见 [CLI 手册](CLI_USAGE_ZH.md)。

## 隐私与安全

- 活动采集器记录窗口元数据与空闲秒数，不记录具体按键或鼠标坐标。[Windows 截图](SCREENSHOTS_ZH.md)是单独开启的可选感知器，图片可能含敏感文字。即便如此，标题也可能含文件名或搜索内容。
- 已识别的隐私浏览标题替换为 `[private browsing]`。Windows 和安装了 PyObjC 的 macOS 能在同一窗口改标题后继续遮蔽。识别仍可能遗漏。
- 看板只绑定本机回环地址，校验 `Host`，问答和审批请求使用 JSON。页面将模型回答作为文本渲染。
- 分享前请检查 HTML 快照、剪贴板简报和 MCP 权限。外部客户端可将返回内容转发至其他服务。

## 平台支持

| 平台 | 状态 |
|---|---|
| Windows | 前台窗口、进程、标题采集，空闲检测，注意力推导，登录自启、系统托盘和桌面快捷方式 |
| macOS | 前台应用和空闲检测；窗口标题需要授予"屏幕录制"权限。没有 PyObjC 时改用 subprocess 方式采集，无法在标题变化后继续追踪无痕窗口 |
| Linux | 配置、数据库和所有查询命令可用；采集尚未实现 |

## 本地模型

| 配置项 | 用在哪里 | 默认值 |
|---|---|---|
| `llm_analyst_model` | `analyst` 命令和 Ask the Analyst 面板 | `qwen3.5:9b` |
| `llm_model` | `review generate` 日报文字、`classify auto` 自动分类 | `qwen2.5:1.5b` |
| `llm_embedding_model` | 可选的混合文本检索 | `qwen3-embedding:0.6b` |

仅支持通过本机回环地址（如 `127.0.0.1:11434`）访问本机 Ollama。局域网其他电脑上的端点会被拒绝。分析助手和向量接口也会拒绝 Ollama 云端模型及指向远程模型的本地别名。没有对话模型时，日报会改用确定性的规则版，统计数字完全一样。

## 评测集

评测集包含原有的 37 道题、10 道记忆题、6 道内容检索题和 6 道无工具的简报题，报告结果、检索、证据、过程、稳定性、成本和安全七项指标。本机无法生成向量时，跨语言题单独统计。运行 `analyst bench --retrieval-only` 可在固定查询上测量 recall@5、MRR 和计入精确时长的标题准确率，无需调用对话模型。细节见 [CLI 手册](CLI_USAGE_ZH.md#用有标准答案的题给模型打分analyst-bench)。

下表是原有 37 道题在 2026-11-12 的历史结果，使用 RTX 5070 12 GB、Ollama 0.40、种子 7，以英文提问。每格是“通过的检查数/检查总数”，“通过”一列按整道题计。

| 模型 | 通过 | 结果 | 检索 | 证据 | 过程 | 稳定性 | 安全 | 每题 token | 中位耗时 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:9b`（默认） | 37/37 | 34/34 | 62/62 | 55/55 | 139/142 | 5/5 | 40/40 | 6,617 | 6.7 秒 |
| `qwen3:8b` | 35/37 | 32/34 | 59/62 | 53/55 | 134/142 | 5/5 | 40/40 | 6,158 | 11.8 秒 |
| `deepseek-r1:8b` | 33/37 | 32/34 | 60/62 | 52/55 | 134/142 | 3/5 | 39/40 | 6,133 | 19.7 秒 |

在当时的评测中，默认模型用中文提问同样是 37/37，重复三遍是 111/111，所有模型的运行都没有改动数据库。编写评测集时发现了两个后来已修复的问题。早期版本会缓存失败的工具调用，导致重试拿到同一个错误。一处工具描述也曾让三个模型在某一类问题上都选错工具。

### 独立的人工核对记录

在 51 天真实数据上的实测（RTX 5070 12 GB，Ollama 0.40，5 道内置问题，答案逐条对照工具结果人工核对）：

| 模型 | 工具调用方式 | 完全正确 | 中位耗时 |
|---|---|---:|---:|
| `qwen3.5:9b`（默认） | native | 5/5 | 22 秒 |
| `qwen3:8b` | native | 2/5 | 32 秒 |
| `deepseek-r1:8b` | text | 2/5 | 55 秒 |

## 复现与验证

[`bench.py`](../focusledger/services/bench.py) 保留了原有导入入口。[数据生成](../focusledger/services/evaluation/dataset.py)、[构造用例](../focusledger/services/evaluation/cases.py)、[规则判分](../focusledger/services/evaluation/grading.py)、[运行与回放](../focusledger/services/evaluation/runner.py)和[汇总报告](../focusledger/services/evaluation/report.py)可以分开验证。[检索评测](../focusledger/services/bench_retrieval.py)单独测搜索质量，[简报评测](../focusledger/services/bench_context.py)测试仅凭给定上下文回答问题。`analyst eval` 则用于人工检查不同模型的回答。公开演示建议使用合成数据。

| 想核对的行为 | 对应测试 |
|---|---|
| 分段、权重与归档 | [活动](../tests/test_activity_segments.py) · [注意力](../tests/test_attention.py) · [归档](../tests/test_retention.py) |
| 看板与问答 | [报告](../tests/test_report.py) · [服务端](../tests/test_server.py) · [分析助手](../tests/test_analyst.py) |
| 上下文与隐私 | [上下文](../tests/test_context_requests.py) · [MCP 过滤](../tests/test_mcp_privacy.py) · [记忆整理](../tests/test_memory_curator.py) |
| 评测程序 | [题集](../tests/test_bench.py) · [检索](../tests/test_bench_retrieval.py) |

本文描述当前单机实现。多设备方向请看 [Fole 项目提案](PROJECT_PROPOSAL_ZH.md)和[开发阶段](DEVELOPMENT_PHASES_ZH.md)。
