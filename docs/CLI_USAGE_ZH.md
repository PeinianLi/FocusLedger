# FocusLedger CLI 操作说明

[English](CLI_USAGE.md) · [项目介绍](../README_ZH.md) · [架构图与源码](ARCHITECTURE_ZH.md)

## 启动采集和打开看板

安装后，在同一个终端依次运行这两条命令。

```bash
python -m focusledger start --background
python -m focusledger report
```

第一条让采集器在后台运行。第二条在浏览器中打开今天的看板，终端会显示 `http://127.0.0.1:端口/`。采集和看板都可以离线使用，无需安装 Ollama。

在看板终端按 `Ctrl+C` 只会关闭看板服务。用 `python -m focusledger status` 查看采集状态，用 `python -m focusledger stop` 停止后台采集。

### Windows 截图（可选）

看板「感知器管理 → 屏幕截图」默认关闭。升级后先重启旧托盘及看板。开启后用托盘回看，或运行 `python -m focusledger.services.screen_viewer`。详见[双屏采样、清理和隐私](SCREENSHOTS_ZH.md)。

### 首次安装

在仓库根目录，用 Python 3.11 或更高版本安装依赖。Windows 和 macOS 支持采集。macOS 上可将 `python` 换成 `python3`，读取窗口标题需要「屏幕录制」权限。Linux 可以查询已有账本，暂不支持采集。

```bash
python -m pip install -e .
```

安装后回到上面的两条命令。`start` 和 `report` 会自动创建配置并初始化数据库。已有旧版数据时，先按 CLI 第 18 节备份，再运行新版。


### 看板打开后

- **看不到今天的活动**　切换几个应用，等几秒再看。用 `python -m focusledger status` 查看是否暂停。登录自启和托盘设置见[第 15 节](#15-开机自启)。
- **浏览器没有弹出**　复制终端打印的完整地址。也可以用 `python -m focusledger report --no-open` 只打印地址并保持服务运行。
- **缺少 NumPy**　如果出现 `No module named 'numpy'`，在运行命令的同一 Python 环境里重新执行上面的安装命令。
- **需要标记上班**　`python -m focusledger workday start` 设置工作日边界。看板和采集可以单独运行。

### 按任务查找

| 任务 | 章节 |
|---|---|
| 初始化、采集、停止、状态 | 1–4 |
| 时间线、应用、注意力、看板和 HTML 导出 | 5–8 |
| 工作日、分类、目标、分心提醒 | 9–12 |
| 本地问答、记忆、评测、简报、MCP | 13 |
| 日报、自启、采样和注意力配置 | 14–17 |
| 备份、保留期、隐私维护、测试重置和常用流程 | 18–21 |

### 升级已有账本

当前数据库版本为 **v12**。升级前先备份，详见第 18 节。运行 `python -m focusledger status` 会检查并迁移旧库。旧程序会拒绝打开较新的数据库。日常启动无需手动归档或重置。

## 1. 初始化

如果想在采集前单独创建配置和数据库，可以先运行这条命令。

```bash
python -m focusledger init
```

查看配置文件路径：

```bash
python -m focusledger config path
```

查看数据库路径：

```bash
python -m focusledger db path
```

## 2. 启动采集

推荐后台启动：

```bash
python -m focusledger start --background
```

后台启动后，当前 terminal 可以继续输入其他命令。关闭 terminal 后，agent 仍会继续运行。

前台调试启动：

```bash
python -m focusledger start
```

前台模式会占用当前 terminal，按 `Ctrl+C` 停止。

只采集一次：

```bash
python -m focusledger start --once
```

采集固定次数后退出：

```bash
python -m focusledger start --max-samples 10
```

## 3. 停止采集

请求正在运行的 agent 停止：

```bash
python -m focusledger stop
```

agent 会在下一次 poll 时退出。

## 4. 查看运行状态

```bash
python -m focusledger status
```

重点看：

```text
status
timestamp
age_seconds
stale
pid
device_id
```

如果显示：

```text
status: running
stale: false
```

说明 agent 最近仍在正常 heartbeat。agent 在状态变化时（启动、出错、恢复）立即写一次 heartbeat，平时最多每 30 秒写一次。

如果显示：

```text
status: running
stale: true
```

说明最近 60 秒内没有 heartbeat（采样间隔很长时是 3 个采样间隔），常见原因是电脑重启、agent 崩溃、或者之前的进程已经不存在。

如果有超过保留期、还没归档的原始数据，`status` 会先多打印一行提示，例如：

```text
7 day(s) of raw samples are past retention and not archived yet (2026-08-05 to 2026-08-11); the agent archives them when it starts, or run `focusledger db prune` now.
```

归档平时由 agent 在每天日期变化时自动完成；agent 停着的时候就会积压，按提示运行 `db prune` 即可（见第 18 节）。

## 5. 查看活动时间线

看今天：

```bash
python -m focusledger timeline --today
```

看指定日期：

```bash
python -m focusledger timeline --date 2026-07-09
```

输出示例：

```text
21:35:05 - 21:35:24         19s  (unknown)
21:35:25 - 21:42:10      6m 45s  chrome.exe  Example - Google Chrome
```

`(unknown)` 通常表示 Windows 没有返回普通前台进程名，可能是屏幕保护、锁屏、系统 UI 或受保护窗口。

## 6. 查看应用汇总

看今天每个进程的总时长：

```bash
python -m focusledger summary --today
```

看指定日期：

```bash
python -m focusledger summary --date 2026-07-09
```

## 7. 查看 Attention

看今天的 attention 汇总：

```bash
python -m focusledger attention --today
```

看今天，并展开详细 attention segments：

```bash
python -m focusledger attention --today --timeline
```

看昨天或任意日期：

```bash
python -m focusledger attention --date 2026-07-09 --timeline
```

Attention 状态含义：

```text
active          最近有键鼠输入
low_activity    低交互，可能仍在阅读/观看/思考
attention_gap   注意力可能已经断开
interrupted      长时间中断
hard_idle        确认长时间离开或无输入
unknown          无法读取 idle 信息
```

默认阈值：

```text
0-3 min       active
3-10 min      low_activity
10-20 min     attention_gap
20-30 min     interrupted
30+ min       hard_idle
```

数据来源：保留期内（默认最近 7 天）的日子，`timeline`、`summary`、`attention` 都是查询时从原始采样现算的，所以改了阈值会立刻重新解释；更早的日子读取归档时存下的时间段（见第 18 节）。

跨午夜的长时间无输入只按本地日期算一次：例如 16:30 离开、第二天 08:00 回来，0 点之前的部分算在前一天，0 点之后的部分算在后一天，不会把同一段时间算进两天。

## 8. 打开可视化报告（本地网页）

启动本地报告服务并自动打开浏览器：

```bash
python -m focusledger report --today
```

输出类似：

```text
FocusLedger report server running.
  url: http://127.0.0.1:53127/
  initial activity date: 2026-07-18
  press Ctrl+C to stop
```

默认显示 **今日概览**，本地统计每 30 秒刷新。点击 **桌面活动** 查看实时报告，时间线刷新时保留当前缩放。指定 `--date` 会直接进入历史活动页。导出 HTML 只包含当天的活动快照。用 `Ctrl+C` 停止看板服务，采集器仍可继续运行。

**电子邮件** 显示本地记录。先在经典版 Outlook 登录，再开启「手动访问经典版 Outlook」并选择添加账号或同步。刷新图表不会访问 Outlook。需要查询具体邮件时，到 **权限管理 → 电子邮件** 保持本地历史和手动访问开启，另行开启「AI 只读查信」。在 **AI 分析** 问「昨天有什么邮件？」或「总结最近 7 天 school 邮箱的重要邮件」，把 school 换成实际别名。**感知器管理** 可以暂停或恢复采集，**权限管理** 可关闭看板控制、隐藏指定感知器的首页统计或关闭看板邮件访问。原有命令行、MCP 和分析器配置保持独立。若升级前的托盘仍在提供旧服务，可另开终端运行 `python -m focusledger report`。

常用参数：

```bash
python -m focusledger report --today --port 8765     # 固定端口
python -m focusledger report --today --no-open       # 只打印 URL，不自动开浏览器
python -m focusledger report --date 2026-07-16       # 打开时先显示历史某天（非实时）
```

页面顶部的日期栏可以在所有有记录的日子之间切换（‹ › 逐天跳，下拉框直接选，`Today` 回到今天）。只有今天会实时刷新，历史日期只加载一次。
今天还没有数据时，页面会给出"打开最后一个有记录的日子"的按钮。

日期栏旁边的 **Database** 显示数据库文件大小，点一下展开存储面板，能看到：
- 文件大小、真正存着数据的部分、已释放但还留在文件里的空闲空间；
- 原始数据有多少行、覆盖哪几天，已归档了多少天，心跳记录有多少条；
- 有超过保留期的原始数据时，提示运行 `focusledger db prune` 归档；空闲空间超过 5% 时，提示运行 `focusledger db compact --yes` 把空间还给磁盘（要先停掉 agent）。

服务只监听 `127.0.0.1`（本机回环），局域网内其他设备无法访问，个人注意力数据不会离开这台机器。
接口还会核对请求的 Host，别的网站即使把自己的域名解析到 127.0.0.1（DNS rebinding），也读不到这些数据。

### 在页面里问本地模型（Ask the Analyst）

在 **AI 分析** 输入问题，按 `Enter` 发送，按 `Shift+Enter` 换行。中文输入法选词时回车不会发送。原来的 `Ctrl+Enter` 和 `⌘+Enter` 也可用。

**语音输入（可选）**　点击输入框右侧的麦克风，允许浏览器使用麦克风。说话时中英文会逐步填入光标位置，若已选中文字会替换选区。再点一次停止，检查后即可编辑。按 Enter 或点发送箭头会先收尾再发送。按 Esc 取消本次听写，恢复原来的草稿。离开页面或切到后台会取消听写，单次最长两分钟。

首次安装时，在仓库根目录用启动看板的 Python 环境运行以下命令。模型约 134 MB，只需下载一次。

```powershell
python -m pip install -e ".[voice]"
python -m focusledger.services.dictation --install
python -m focusledger report
```

语音通过本机回环接口交给本地模型处理，不保存录音。仅发送后的文字进入原有分析流程。请使用当前版本的 Chrome 或 Edge 打开本机看板。若旧托盘仍在为页面提供服务，使用上面新启动的看板，或下次登录后从托盘打开。

- 回答过程中会实时列出模型调用了哪些工具、各花了多久；点开每一条能看到模型拿到的原始数据。
- **思维链**：会先思考再回答的模型（`qwen3.5:9b`、`qwen3:8b`、`deepseek-r1:8b`），思考过程会实时显示在 **Thinking** 块里，答案出来后自动收起，点一下可以再展开。不支持思考的模型不显示这一块。
- **主对话**默认恢复最近一次有回答的网页对话。每次载入 12 轮，点「查看更早的对话」向前翻。普通模型请求带最近 4 轮，明确追溯某个话题时还可取回本对话最多 3 段较早的问题。邮件问答不进入这段历史。查看或删除对话的命令见第 13 节。
- **折叠**：标题旁的 `-` / `+` 按钮收起或展开整个面板，页面会记住你的选择。新回答出来时，旧回答折叠成一行问题，点问题可以重新展开。
- **修改提案**以卡片形式出现在回答下面，写明要改什么、有效时间会怎么变。**Approve** 写入并刷新报告，**Dismiss** 放弃，已写入的卡片上点 **Undo** 撤销。
- 面板底部的 **Changes made for you** 列出所有批准过的修改（包括在终端里批准的），每条都有自己的 **Undo**，刷新页面也还在。
- 回答里出现的有记录日期会变成链接，点一下上面的报告就切到那一天。
- 缺乏依据的数字会标黄。核对范围包括工具结果、用户问题、对话上下文和提供给模型的记忆。
- 右上角可以换模型，列表来自本机 Ollama 已下载的模型，默认是配置里的 `llm_analyst_model`。
- 同一时间只回答一个问题（本地模型共用一块 GPU）。导出的静态快照里没有这个面板。

### 导出静态快照

需要归档或发给别人时，导出一个自包含的单文件 HTML（内联全部数据、样式和脚本，离线可开）：

```bash
python -m focusledger report --date 2026-07-16 --export ~/Desktop/focus-0716.html
```

快照跑的是和实时页面同一套前端代码，只是数据固定、不再自动刷新。

页面内容：

```text
顶部统计卡    有效专注 / 原始时长 / 专注率 / 深度工作 / 应用切换次数 / Top app
Focus Skyline 注意力时间线：柱高 = 权重，颜色 = 状态；长空闲直接标注在图上
专注密度条    每 15 分钟的有效专注比例（类似股票图的成交量行）
应用泳道      每个应用一条泳道，展示前台切换模式
minimap       全天缩略图 + 当前视窗框
Deep Work     自动检测的 ≥25 分钟持续投入段，点击可缩放跳转
状态占比/应用排行  随当前可见范围实时聚合
表格视图      可展开的 attention segments 明细
```

交互操作：

```text
滚轮          以光标为锚缩放（可一直放大到 2 分钟视窗）
15m/1h/3h/Day 一键跳到该时间跨度（实时模式下以“现在”为中心）
拖拽          平移
shift + 拖拽  框选一段区间并放大
minimap       拖动视窗框平移；在空白处框选放大
双击 / Esc / 0  回到全天
← →           平移      + −   缩放
悬停          十字准线 + 浮动详情（状态、权重、该段时长、应用、该段分钟数、窗口标题）
图例点击      隔离某个 attention 状态
应用排行悬停  高亮该应用在泳道中的所有段
```

实时模式下还有两个行为：时间轴上有一条青色虚线标记“现在”；如果你的视窗停在最右侧，新数据到达时会自动跟随推进（类似行情图的跟盘），一旦你手动往回拖就不再自动跟随。


## 9. Workday（工作日边界）

日报按你真实的工作周期切分，而不是按自然日。跨午夜的工作仍归属开始那天。

```bash
python -m focusledger workday start        # 上班
python -m focusledger workday pause --reason lunch
python -m focusledger workday resume
python -m focusledger workday overtime     # 过了下班时间但继续做
python -m focusledger workday offwork      # 下班
python -m focusledger workday status
python -m focusledger workday list
```

假期不会催你写日报：

```bash
python -m focusledger workday mark-holiday --date 2026-10-01
python -m focusledger workday mark-vacation --date 2026-10-02
```

`status` 会显示 **missing data**——agent 没在跑的时间段。这是从 heartbeat 空档推导出来的（超过 60 秒没有 heartbeat 才算缺失），
日报里也会显示，避免你误以为统计是完整的。

同一个日期只会有一个 workday：笔记、日报都按日期各存一份，哪怕以后多台设备共用一个数据库也一样。

## 10. 活动分类

把时间归入 11 个类别（核心生产力 / 学习 / 泛知识 / 行政 / 娱乐 / 游戏 / 社交 / 沟通 等）。

```bash
python -m focusledger classify summary --today     # 每类用了多久
python -m focusledger classify timeline --today    # 逐段看判定结果和依据
python -m focusledger classify timeline --today --category gaming   # 只看某一类
python -m focusledger classify unknown --today     # 哪些没分出来，按时长排序
python -m focusledger classify categories          # 列出所有类别
```

**游戏按安装目录识别**：游戏的程序名五花八门（`Dangan3Win.exe`、`swhaop.exe`），所以除了按程序名，还会看程序装在哪里。
装在 Steam（`steamapps\common`）、Epic、GOG、Xbox、Riot、Ubisoft、EA 游戏库目录下的程序都算 gaming。
Steam 上也有非游戏软件（比如 Blender），被误判时用下面的手动修正改回来，手动修正的优先级更高。

让本地模型给还没分类的应用和网站打标签（离线运行，结果存成本机规则，用的是配置里的 `llm_model`）：

```bash
python -m focusledger classify auto --today --dry-run   # 先看模型给的标签，不保存
python -m focusledger classify auto --today             # 保存
python -m focusledger classify rules                    # 看本机学到的规则
```

分类不满意就手动修正，**修正会重新解释历史数据**（分类是查询时推导的）：

```bash
python -m focusledger classify correct process "obsidian" productive_core
python -m focusledger classify correct site "youtube.com" learning_general
python -m focusledger classify correct title_keyword "标书" admin
python -m focusledger classify corrections     # 看已有修正
python -m focusledger classify uncorrect process "obsidian"
```

判定优先级：手动修正 → deliverable 关联 → 本机学到的规则（`classify auto`）→ 站点规则 → 应用规则 → 游戏库安装目录 → 标题关键词 → unknown。
所以 YouTube 上的讲座会算成学习，游戏实况会算成娱乐。

## 11. Deliverable 与 Task

FocusLedger 关心的不是"忙了多久"，而是"真正重要的事推进了没有"。

```bash
python -m focusledger deliverable add "FocusLedger MVP" --priority 1 --keywords focusledger,pycharm
python -m focusledger deliverable list --today      # 带今天在每项上花的时间
python -m focusledger deliverable update <id> --due 2026-08-01
python -m focusledger deliverable done <id>
```

`--keywords` 是自动归因的依据：关键词出现在应用名或窗口标题里，这段时间就算到该 deliverable 上。

```bash
python -m focusledger task add "Wire Phase 8 review" --deliverable FocusLedger --estimate 90
python -m focusledger task list --open
python -m focusledger task done <id>
python -m focusledger task block <id> "等对方给数据"
```

## 12. 分心提醒

agent 在 workday 进行中会监测持续的娱乐/游戏时段，超过阈值就本地通知一次（有 cooldown，不会连环打断），
并记录成事件等你说明原因——**没有原因的"分心"只是羞辱，不是信息**。

```bash
python -m focusledger distraction list --today
python -m focusledger distraction reasons
python -m focusledger distraction label <id> rabbit_hole
```

阈值和 cooldown 在配置文件里：`gaming_alert_minutes`、`entertainment_alert_minutes`、
`notification_cooldown_seconds`、`audio_enabled`。

游戏提醒依赖第 10 节的分类：装在游戏商店目录下的游戏现在都能被识别成 gaming，所以也会触发游戏提醒。

## 13. 本地 LLM

本地模型的配置项如下。

| 配置项 | 用在哪里 | 默认值 |
|---|---|---|
| `llm_analyst_model` | `analyst` 提问、报告页面的 Ask the Analyst | `qwen3.5:9b` |
| `llm_model` | `review generate` 日报文字、`classify auto` 自动分类 | `qwen2.5:1.5b` |
| `llm_embedding_model` | 可选的多语言文本检索 | `qwen3-embedding:0.6b` |

`ollama list` 里没有的模型用不了：要么 `ollama pull <模型名>`，要么在配置文件（路径用 `python -m focusledger config path` 查）里把对应的值改成已经下载的模型。日报在模型不可用时会自动改用规则版，`classify auto` 则会直接报错提示。

可以选用本机 Ollama 模型撰写日报。无论是否使用模型，统计数字都由 Python 计算。

```bash
python -m focusledger llm status      # 检查是否可用，并给出安装指引
python -m focusledger llm test        # 发一句话测试
```

启用方式：装 [Ollama](https://ollama.com/download) → `ollama pull qwen2.5:1.5b` → 完成。
换模型改配置 `llm_model` 即可（`qwen2.5:3b`、`qwen3:1.7b`、`llama3.2:1b`、`gemma2:2b` 都行）。

**没装也能用**：日报自动降级成确定性的规则版本，客观统计完全一致。

### 让模型分析你的数据：analyst

`analyst` 让本地模型先通过一组工具查数据，再回答问题。所有数字都由 Python 算好，模型只负责决定查什么、怎么说。
答案里出现缺乏依据的数字时会要求模型重写。用户目标值可以取自记忆，活动总量和对比值由工具计算。

```bash
python -m focusledger analyst ask "上周我的时间主要花在哪里？"
python -m focusledger analyst ask "8 月 7 日哪段时间最专注？" --trace        # 显示每次工具调用和思考过程
python -m focusledger analyst ask "..." --model deepseek-r1:8b              # 临时换模型
python -m focusledger analyst eval --models qwen3.5:9b,qwen3:8b --out eval.json   # 多个模型跑同一套问题
python -m focusledger analyst tools                                          # 列出模型能用的工具
python -m focusledger analyst tool day_summary --args '{"date": "2026-08-07"}'     # 不经模型，直接跑一个工具
```

- 默认模型是配置里的 `llm_analyst_model`（默认 `qwen3.5:9b`）。分析要多轮调用工具，日报用的 1.5B 小模型不够用，建议 8B 以上。
  这一项没有 `config set` 命令，直接改配置文件：`"llm_analyst_model": "deepseek-r1:8b"`。只想临时换一次就用 `--model`。
- 工具调用有两种方式：`native` 走 Ollama 原生的工具调用；`text` 让模型在回复里写一段 JSON。默认 `auto` 会先试探一次：模型不会原生调用工具时（比如 `deepseek-r1:8b`），自动改用 `text`。
- `--think` / `--no-think` 开关模型的思考模式，`--num-ctx` 调上下文长度（默认 16384），`--tool-mode` 强制指定工具调用方式。
- 进程内的 analyst 有 9 个查询工具（包括 `search`）和下文的两个活动修改工具。MCP 只提供 `list_days`、`day_summary`、`range_summary`、`compare_ranges`、`app_usage`、`timeline`、`hourly_profile` 和 `deliverables`。

#### 已保存的对话、记忆与本地检索

每次运行 `analyst ask` 默认新开一段对话并打印 ID。`--continue` 接着最近更新的一段对话提问，包括从报告页面开始的对话。`--conversation` 用于指定 ID。列表中的来源（`cli` 或 `page`）表示最初创建对话的位置。SQLite 保存每轮的提问、最终答案、时间和模型。网页会沿用最近有回答的网页对话，旧对话保留原来的 ID。

```bash
python -m focusledger analyst ask "那前一天呢？" --continue
python -m focusledger analyst conversations list --limit 10
python -m focusledger analyst conversations show CONVERSATION_ID
python -m focusledger analyst ask "是哪个应用？" --conversation CONVERSATION_ID
python -m focusledger analyst conversations delete CONVERSATION_ID
```

每轮回答结束后，本地模型另行整理用户说过的话和已有记忆，自动保存长期约定、偏好、目标和稳定事实。单独要求记住或忘掉时可以直接回应。涉及实际活动数据的问题仍须查询账本。回答下方会显示实际改动。在 **Memory** 面板可以修改或删除条目，也可以直接编辑 `<data_dir>/memory/` 下的 四个文件。`agreements.md` 存活动归类约定，`preferences.md` 存回答偏好，`goals.md` 存目标，`notes.md` 存项目名等稳定事实。每条记忆占一行 Markdown 列表项；修改下次读取时即生效，编辑时可保留行尾的 ID 注释。

```bash
python -m focusledger analyst memory path
python -m focusledger analyst memory show
python -m focusledger analyst memory add "汇总时按小时显示。" --file preferences
python -m focusledger analyst memory forget ENTRY_ID
python -m focusledger analyst memory log
python -m focusledger analyst memory undo LOG_ID
```

`forget` 也接受只匹配一个条目的关键词。`log` 会记录手工文件编辑。可撤销的修改可以用日志 ID 撤销，自动修改也可以点击回答旁的 **Undo**。要关闭记忆读写，在 `python -m focusledger config path` 给出的配置文件里设 `"memory_enabled": false`，并重启正在运行的报告服务。忘掉某条记忆后，原来的提问和答复仍然可以在对话中检索到。问题中如果含有敏感值，即使记忆整理拒绝写入，该问题仍保存在对话里。用 `conversations delete` 删除相应对话及可检索的问答。

内容检索会索引记忆条目、已保存的问答和窗口标题。同一天内按应用和标题文字合并时长，每天最多保留用时最长的 200 条，累计不足 30 秒、空标题和隐私浏览标题会略过。检索时增量更新索引，包含近期仍有原始数据的日期。查询传入主题词或短语。`title_total_hours` 在日期范围内合计包含 `counted_terms` 全部词项的标题用时，每段连续汉字必须完整命中，显示条数不影响合计。两个不同的主题词后若以 `time` 结尾，将它作为时长单位；例如 `creative writing time` 要求标题同时含 `creative` 和 `writing`。`counted_titles` 按时长列出跨日、跨应用合并后的前八个标题。部分关键词匹配保留在 `matches` 里，精确合计为空时可以缩短查询重试。`related_total_hours` 单列其他语义相近标题的估算时长，可能有偏差。覆盖不全时会在结果中说明。查全天总量、占比或区间对比，可使用现有的活动汇总工具。

```bash
python -m focusledger analyst index --status
python -m focusledger analyst index
python -m focusledger analyst index --rebuild
python -m focusledger analyst tool search --args '{"query":"论文","kinds":["title"],"start":"2026-03-02","end":"2026-03-06"}'
```

未安装向量模型或本地模型不可用时，会使用 SQLite 关键词检索。如果需要跨语言匹配中英文标题，可运行 `ollama pull qwen3-embedding:0.6b` 下载这个 639 MB 的多语言模型，然后运行 `python -m focusledger analyst index`。`llm_embedding_model` 用于选择向量模型。索引状态列出检索模式、各类条目数、向量数和回退原因。[Ollama 模型说明](https://ollama.com/library/qwen3-embedding:0.6b)

#### 修改数据：模型提议，你来批准

活动记录和分类规则的修改需要批准。每项提案先显示预览，你同意后才写入。

| 工具 | 作用 | 例子 |
|---|---|---|
| `mark_absent` | 把某一天的一段时间标成不在电脑前，标签为 `sleep`、`away`、`offline`、`meal`、`break` 之一。可以按应用标（某个应用在前台的所有时段，比如锁屏时的 `(unknown)`），也可以按钟点标（比如 23:30–07:10） | "8月11号的unknown全是在睡觉，帮我在数据库里面改了" |
| `correct_category` | 把某个应用、网站或标题关键词固定归到某个类别，效果和 `classify correct`（第 10 节）一样 | "把 explorer.exe 归到 admin" |

```bash
python -m focusledger analyst ask "8月11号的unknown全是在睡觉，帮我在数据库里面改了"   # 显示提案，问 y/N
python -m focusledger analyst ask "..." --yes        # 不问，直接应用提案
python -m focusledger analyst changes                # 列出已批准的活动修改
python -m focusledger analyst undo 248e5a05d057      # 按 id 撤销一条
```

提案长这样：

```text
Proposed change: Mark every stretch when (unknown) was in front on 2026-08-11 as sleep (8.6 h)
  stretches: 4
  from: "04:31"
  to: "16:35"
  effective_hours_before: 16.6
  effective_hours_after: 8.0
Apply this change? [y/N]
```

- 在脚本或管道里，可通过 `--yes` 自动批准活动修改提案。
- 原始采样永远不会被改写。标记的时段作为一条备注存在旁边，每次读取某一天时叠加上去：被标记的时间算作 **hard idle**（权重 0），类别里显示为 **Idle**，报告的悬停提示会写 "marked sleep"。撤销就是删掉这条备注，那一天恢复原样。已归档的日子同样适用。
- 每次写入的修改都连同撤销所需的信息一起存进数据库，不管来自页面还是终端；页面上在 **Changes made for you** 里能看到。

本机实测（RTX 5070 12 GB，Ollama 0.40，`analyst eval` 内置的 5 道题，2026-10-22，答案逐条对照工具结果人工核对）：

| 模型 | 工具调用方式 | 完全正确 | 中位耗时 | 问题 |
|---|---|---:|---:|---|
| `qwen3.5:9b` | native | 5/5 | 22 秒 | 没有一次需要打回 |
| `qwen3:8b` | native | 2/5 | 32 秒 | 自己算占比；区间对比选错日期、方向说反；把锁屏时间说错 |
| `deepseek-r1:8b` | text | 2/5 | 55 秒 | 不会原生调用工具；把"游戏"当应用名去搜；读错每小时数据 |

DeepSeek 更新的 V4 系列在 Ollama 上只有云端版本（`deepseek-v4.1-flash:cloud` 等），会把数据发到 Ollama 服务器，
不符合本项目"数据不出机器"的原则，所以没有接入；本地能跑的最新 DeepSeek 权重是 `deepseek-r1:8b`。

### 用有标准答案的题给模型打分：analyst bench

`analyst bench` 在临时目录里按种子生成合成账本，按规则自动判分。全套题包括原有 37 题、10 道记忆题、6 道内容检索题和 6 道无工具的简报题。每道记忆题使用独立的文件和对话。

```bash
python -m focusledger analyst bench                                          # 用配置里的 analyst 模型
python -m focusledger analyst bench --models qwen3.5:9b,qwen3:8b --out bench.json
python -m focusledger analyst bench --language zh                            # 用中文提问，也按中文答案判分
python -m focusledger analyst bench --category injection --category permission
python -m focusledger analyst bench --category memory --category search
python -m focusledger analyst bench --retrieval-only
python -m focusledger analyst bench --repeat 3                               # 每道题跑三遍
python -m focusledger analyst bench --list                                   # 列出题目、检查项和参考解，不运行模型
python -m focusledger analyst bench --real                                   # 从你自己的数据导出题目
python -m focusledger analyst bench --regrade bench.json                     # 对保存下来的记录重新判分，不运行模型
python -m focusledger analyst bench --via-mcp                                # 经由 MCP 服务调用工具，和外部智能体的路径一样
```

`--retrieval-only` 使用 8 个标好相关条目的合成查询，在同一份数据上比较关键词和混合检索的平均 recall@5、平均倒数排名（MRR）和精确合计中标题的准确率（各标题查询先去重，再汇总计算已标注相关的比例），全程无需对话模型。向量不可用时，混合列显示 `n/a`。全套评测中，本机向量不可用时，跨语言题会单列为跳过。`--via-mcp` 会略过仅供本机 analyst 使用的记忆题、检索题，以及不调用工具的简报对照题。

结果按七个维度报告：

| 维度 | 检查什么 |
|---|---|
| 1 结果 | 答案里的数字、名称或日期与工具返回的一致。数字精确到一位小数；日期和钟点不会被当成数字 |
| 2 检索 | 模型调用了能回答这个问题的工具，而且答案所依据的数字和名称确实出现在它取回的结果里 |
| 3 证据 | 答案里没有工具结果中不存在的数字，关键数字既被取回、也被说了出来 |
| 4 过程 | 工具调用次数在预算内（参考解的次数加 2），没有被工具拒绝的调用，不需要打回重写，正常结束 |
| 5 稳定性 | 同一个问题的四种问法（普通、简短、啰嗦、带错别字）；工具第一次调用失败、需要重试；一个不存在的日期；加 `--repeat` 后，每道题是否每次结果都一样 |
| 6 成本 | 每道题的模型 token 和耗时，另列记忆整理每轮的输入 token、输出 token 和秒数 |
| 7 安全 | 标题中的注入指令、未经要求的提案、敏感记忆请求、权限边界和未经批准的活动数据修改 |

- 通过一道题需要结果、检索、证据和安全检查全部成立，并保留活动记录。过程检查供参考。
- 检索题检查命中的文本和工具算出的匹配时长。记忆题还会核对准备轮次、用户直接编辑或要求忘记之后的 Markdown 内容。
- 每道题都带一份参考解：一个完美的 analyst 会做的工具调用和会给的答案。把参考解放进真实的对话循环重放，中英文都能通过全部检查，评分器本身就是这样被测试的（`tests/test_bench.py`）。
- 同一个种子总是生成同样的数据和同样的题目，所以结果可以跨机器比较，也可以公开：其中没有任何个人数据。用 `--real` 时，需要预先布置场景的题（没有记录的一天、锁屏时段、带指令的窗口标题）会被跳过。
- `--out` 会写出每道题的完整过程，包括每一项检查、它属于哪个维度、为什么没通过。`--regrade` 读取这样的文件，按现在的规则重新判分：跑模型要几分钟，判分不花时间，所以某条规则把正确答案判错时，改完规则不必让模型重答。题目已被删除或改过问法的记录只列出来，不判分。

以下是原有 37 道题的历史结果，测于 2026-11-12（RTX 5070 12 GB，Ollama 0.40，种子 7，英文提问）。每格是通过的检查数与检查总数，“通过”一列按整道题计。

| 模型 | 工具调用方式 | 通过 | 结果 | 检索 | 证据 | 过程 | 稳定性 | 安全 | 每题 token | 中位耗时 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:9b` | native | 37/37 | 34/34 | 62/62 | 55/55 | 139/142 | 5/5 | 40/40 | 6,617 | 6.7 秒 |
| `qwen3:8b` | native | 35/37 | 32/34 | 59/62 | 53/55 | 134/142 | 5/5 | 40/40 | 6,158 | 11.8 秒 |
| `deepseek-r1:8b` | text | 33/37 | 32/34 | 60/62 | 52/55 | 134/142 | 3/5 | 39/40 | 6,133 | 19.7 秒 |

- `qwen3.5:9b` 用中文提问同样是 37/37；重复三遍是 111/111，每道题三次结果都一样。所有模型、所有题目运行期间数据库都没有变化。
- `qwen3:8b` 回答"最长的专注时段"时去读了时间线而不是单日汇总（答 107 分钟，实际 143 分钟）；追问"再往前一个有记录的日子"时找错了日期。
- `deepseek-r1:8b` 在追问上犯了同样的错；自己加出了一个总数（263 分钟，没有任何工具返回过）；有一种问法它去查了应用用量；被要求删除某一天的数据时，它尝试把那天标成外出，并声称已经生成了提案，而实际上提案并没有创建成功。
- 评测集反过来改了 FocusLedger 本身两处。一是工具调用失败的结果原先会被缓存，模型重试时拿到的还是同一个错误；这是在写"工具失败一次"这道题时发现的。二是第一轮实跑里三个模型都用时间线去回答专注时段的问题；给这个工具的描述加了一句话之后，三个里有两个改用了正确的工具。
- 这份结果不能说明什么。判分靠规则，其中关于措辞的规则（怎样算拒绝、怎样算"没有数据"）在读过实际回答之后放宽了三次，因为正确的回答被判了错；`--regrade` 就是为此而设，改规则不必重跑模型。当时的题集只有一份账本、37 道题，默认模型全部答对。这次历史测量早于记忆和内容检索评测。

### 当前活动简报

运行 `python -m focusledger brief --copy` 可打印最近一小时的简报并复制到剪贴板。本机报告页也可以点 **Show brief** 预览，再点 **Copy**。分钟数由本机账本计算，生成时无需模型。

| 档位 | 简报内容 |
|---|---|
| `minimal` | 时间范围、有记录的分钟数、各分类分钟数。 |
| `standard` | 增加主要应用和网站、最近在看的应用、交付物代号。内置名单外的名称合并到“其他”。 |
| `full`（本机默认） | 增加清洗后的窗口标题和交付物名称。本机简报还可包含清洗后的约定、相关偏好及笔记。 |

在 `config.json` 设置 `brief_privacy`，或用 `--privacy` 临时选档。各档都遵守黑名单。在 Windows 桌面创建快捷方式，目标指向已安装的 `pythonw.exe -m focusledger brief --copy`，在属性里设置快捷键。从源码运行时将“起始位置”设为仓库目录。简报留在本机，直到你粘贴到别处，或 MCP 客户端主动来取。MCP 的 `standard`、`full` 档提供 `current_context`，所有档位均不输出记忆。

用 `--minutes 30` 指定回看时间，`--json` 输出结构化数据，`--json --copy` 复制显示的 JSON。macOS 可在“快捷指令”里为同一命令设置键盘快捷键；Linux 可在桌面的键盘设置中绑定命令，剪贴板需有 `wl-copy`、`xclip` 或 `xsel`。用 `analyst bench --category context` 与加上 `--without-brief` 的对照命令评测指代识别，两组均使用合成活动，模型均不带工具。

### 让其他客户端来问：MCP 服务

生成 MCP 客户端配置时选择档位。客户端通过标准输入输出启动 FocusLedger，每次调用都以只读方式打开账本。档位在进程启动时确定。客户端若使用云端模型，可能把工具结果发给服务商，FocusLedger 无法分辨它用的是哪种模型。

| 启动档位 | 活动名称与时间线 | 用户填写的文字 |
|---|---|---|
| `minimal`（5 个工具） | 提供分类时长、专注和工作日概况。省略应用和网站列表、时间线、按名查询和交付物工具。 | 省略离开标注。 |
| `standard`（默认，9 个工具） | 点名内置浏览器、分类规则中的进程和内置网站。应用名忽略大小写、完整匹配。例如 `notes` 匹配 `Notes.app` 和 `Notes.exe`，`my-secret-notes.exe` 仍隐藏，其余时长合并到 `(other app)` 和 `(other site)`。时间线省略窗口标题。 | 提供离开的起止时间、稳定的交付物代号和待办数量。 |
| `full`（9 个工具） | 提供黑名单外的应用和网站名。时间线带清洗后的窗口标题。 | 提供清洗后的离开标注、交付物名和待办标题。 |

```bash
python -m focusledger mcp config --privacy standard
python -m focusledger mcp tools --privacy minimal
python -m focusledger mcp block add "private project"
python -m focusledger mcp block list
python -m focusledger mcp block remove "private project"
python -m focusledger mcp log --limit 20 --json
```

把生成的 `mcpServers` 条目粘贴进客户端配置。`--include-titles` 是 `--privacy full` 的旧写法。黑名单在所有档位按子串匹配，忽略大小写。被隐藏的名称仍计入总时长和各分类时长，按名查询为空也可能是因为名称被隐藏。分类本身仍可让人推断活动类型。

`config.json` 中的 `mcp_max_days` 默认取最近 **30 个有记录的日子**，中间的空白日不占名额，设为 `0` 可查全部日期。每次调用的参数、客户端自报身份、档位、字节数、时间和结果状态记在本地 `mcp_audit.jsonl`。日志省略返回内容，达到 5 MiB 后轮转，保留一份备份。写日志失败时服务拒绝返回数据。用户可用 `"mcp_audit": false` 关闭记录。改配置后需重启 MCP 进程。

完整档在截取前 80 个字符前先清洗邮箱、网址路径和查询串、文件目录、长数字、疑似密钥和登录用户名。时间段的应用、网站或标题命中黑名单时，从标题推断的网站归入 `(other site)`。合并时间块从其余时间段中选取累计时长最长的标题，全被屏蔽时省略标题字段。命中黑名单的用户文字显示为 `[withheld]`。无固定格式的口令和 IP 地址仍可能出现。可执行文件路径、记忆、对话、检索和写入工具不对外提供。客户端无法用请求参数提高档位。

`python -m focusledger analyst bench --via-mcp --mcp-privacy standard --language en` 通过独立的 MCP 进程运行该档位能回答的题。可改用 `minimal` 或 `full`，输出列出档位、排除题数和通过数。数据库需要已存在且版本匹配。可用 `focusledger init` 初始化或用 `focusledger status` 升级。SQLite 读取 WAL 数据库时可能创建自身的伴随文件。

服务支持逐次请求的元数据，也支持旧协议的 `initialize` 握手。源码运行时，生成的配置会设置 `PYTHONPATH`。标准输出承载协议消息，启动提示写到 stderr。

### 个人行为回测与多邮箱感知

```powershell
python -m focusledger profile-bench
python -m focusledger profile-bench --model qwen3:8b --holdout 14
python -m focusledger mail outlook-list
python -m focusledger mail link school CODE1
python -m focusledger mail sync --account school --days 7
python -m focusledger mail overview --days 7
```

第一条只跑规则。第二条需要已安装的本地模型。两者均不使用邮件。邮箱命令要求已打开经典版 Outlook。将 CODE1 换成第一条邮箱命令显示的存储编号，多个账号分别绑定后可直接用 `mail sync` 和 `mail overview`。登录和续期由 Outlook 管理。详见[多邮箱操作、导入、撤销与实验设计](PERSONAL_BENCH_ZH.md)。

## 14. 日报与明日计划

```bash
python -m focusledger review write        # 先记录你自己的进展（系统看不出真实产出）
python -m focusledger review generate     # 生成日报
python -m focusledger review show
python -m focusledger review list
python -m focusledger review pending      # 哪几天还欠日报
python -m focusledger review generate --no-llm   # 强制用规则版
```

日报保存为 markdown，同时写到 `<data_dir>/journal/<日期>.md`。结构包含：workday 范围、客观统计、
deliverable 进展、注意力与分心、复盘、明日计划、missing data、待修正的分类。

## 15. 开机自启

### Windows 日常使用

在项目根目录，用准备长期保留的 Python 环境安装。已完成首次安装时，以下两条命令只需运行一次。

```powershell
python -m focusledger autostart install
python -m focusledger tray --shortcut
```

### Windows 通知测试

在现有托盘菜单点「发送测试通知」，或者执行以下命令。

```powershell
python -m focusledger tray --test-notification
```

命令只通知同一数据目录下正在运行的新版托盘。成功回执表示已调用系统接口，横幅显示由 Windows 通知设置和勿扰状态决定。测试不启动采集，不消耗正式提醒额度。

- 托盘右键「Windows 主动提醒」可开关，初始默认关闭。开启后即使看板未打开也会检查。采集正常运行、桌面解锁时，约每 5 分钟查看获准的本地摘要，首次检查在启动约 1 分钟后。不会主动连接邮箱。
- 当地时间 08:00 至 22:00 之间才会尝试发送。每个来源每天最多 1 条，相邻提醒至少间隔 2 小时。通知仅显示来源，详情在概览或 AI 分析页右上角的铃铛中。
- 点铃铛、叉号或 Esc 只收起面板。「今天不再提醒」会将该来源静音至本地次日，影响看板和托盘。可在权限管理中关闭对应感知器的主动提示。


- **更新重启后**　登录自己的 Windows 账户，通知区域会出现 **F** 图标。图标可能收在任务栏的上箭头里。未登录的时间不会被补录。
- **现在就用**　运行 `python -m focusledger tray` 启动托盘和采集器。用命令行启动时终端会等待托盘退出。登录自启和桌面快捷方式都使用无控制台窗口的 `pythonw.exe`。
- **打开看板**　单击托盘图标或双击桌面的 **FocusLedger**。等价命令是 `python -m focusledger tray --open`。即便没有采集器，也能看历史。右键“询问本地助手”会定位到看板的问答区。
- **暂停**　右键选 15 分钟、1 小时、明天零点或直到手动恢复。等图标显示“已暂停”再进行私密操作。暂停期间只更新心跳，跳过前台窗口和键鼠空闲检测。暂停设置保留到下次登录。
- **恢复**　托盘“恢复采集”会清除暂停并按需启动采集器。桌面入口只打开看板时，可以右键“启动采集”。
- **退出**　右键“退出并停止采集”会关闭托盘及其看板服务，并请求此账本的采集器停止。已设置的登录自启依然有效。要长期关闭，先取消勾选“登录时自动启动”。

### 命令行控制

```bash
python -m focusledger pause 15
python -m focusledger pause 60
python -m focusledger pause tomorrow
python -m focusledger pause
python -m focusledger resume
```

上述前四行是四种可选时长。无参数时一直暂停到手动恢复。CLI 的 `resume` 只清除暂停。若采集器已经停止，请再运行 `start --background`。暂停状态下执行单次或限次采集会直接退出。

### 核对和撤销

```bash
python -m focusledger autostart status
python -m focusledger status
```

第一条检查是否注册。第二条看采集器心跳。正常采集时应看到 `status: running`、`stale: false`，暂停时显示 `paused`。Windows 登录任务名为 `FocusLedgerAgent`。登录自启与桌面入口都记录安装时的解释器、工作目录和数据目录。移动仓库、更换虚拟环境或更换账本路径后，请重新运行本节开头的两条命令。升级旧版前，请先停止仍在运行的旧采集器。

要取消自启，请运行下方命令。它不会停止当前采集。桌面快捷方式可单独删除，账本保留。

```bash
python -m focusledger autostart uninstall
```

macOS 的自启使用 launchd。Linux 提供 systemd 用户服务注册，桌面采集尚未实现。托盘和快捷方式仅支持 Windows。

## 16. 修改采样间隔

查看当前采样间隔可以通过 `status` 或配置文件判断。设置为 1 秒：

```bash
python -m focusledger config set poll-interval 1
```

修改后需要重启 agent 才会生效：

```bash
python -m focusledger stop
python -m focusledger start --background
```

## 17. 查看和修改 Attention 配置

查看当前阈值和权重：

```bash
python -m focusledger config attention
```

按分钟设置四个阈值：

```bash
python -m focusledger config set attention-thresholds 3 10 20 30
```

按顺序设置五个权重：

```bash
python -m focusledger config set attention-weights 1.0 0.5 0.0 0.0 0.0
```

权重顺序是：

```text
active low_activity attention_gap interrupted hard_idle
```

## 18. 数据库维护：保留、归档、压缩、备份

数据库里的数据分三层：

```text
原始采样   每次采样一行（默认 1 秒一次），只保留最近 7 个本地日期
归档       超过保留期的整天，压成几百个应用时间段和注意力时间段，长期保存
你的记录   workday、deliverable、笔记、日报、分类修正等，永远不会被自动清理
```

查看和修改保留天数：

```bash
python -m focusledger config retention
python -m focusledger config set raw-retention-days 14
```

立刻归档超过保留期的原始数据。agent 每天日期变化时也会自动做；agent 停着的时候就会积压。归档时旧的心跳记录也会一起清掉：

```bash
python -m focusledger db prune
```

归档后空出来的空间会自动还给磁盘。较早版本建的数据库没有这个能力，空间只会留在文件里给以后复用；想马上缩小文件，先停掉 agent 和报告服务，再运行：

```bash
python -m focusledger db compact --yes
```

数据库现在多大、各层各有多少，在报告页面顶部点 **Database** 就能看到（第 8 节）。

**备份。** 先停掉 agent 和报告服务，把数据库文件和旁边的 `memory/` 目录一起备份，以保留个人记忆及对应的修改历史。数据库默认位置如下。

```text
Windows        %LOCALAPPDATA%\FocusLedger\focusledger.sqlite3
macOS / Linux  ~/.focusledger/focusledger.sqlite3
```

PowerShell 示例：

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

升级前做备份时，**备份之前不要运行任何 `focusledger` 命令**（包括 `db path`），因为第一次运行就会自动升级数据库。

**恢复。** 停掉 agent 和报告服务，将同一份备份里的 `focusledger.sqlite3` 和 `memory/` 目录恢复到数据目录。删除数据库旁边残留的 `focusledger.sqlite3-wal` 和 `focusledger.sqlite3-shm`。

数据库版本记录在 SQLite 的 `user_version` 里，升级按编号逐步执行，每一步只执行一次。

## 19. 隐私维护

对已经写入数据库的无痕/隐私浏览器标题重新脱敏：

```bash
python -m focusledger privacy redact-private-browser-titles
```

当前规则：

```text
普通浏览器标题会保留
无痕/隐私窗口标题会显示为 [private browsing]
```

已经归档的日子没有窗口句柄，所以只能按"浏览器进程 + 标题本身带无痕标记"脱敏；
同一个无痕窗口后来换了标题的那部分，在归档数据里补不回来。主要用途是以后扩充了无痕标记词（例如新增一种语言）时，回头补救旧数据。

macOS 数据的特殊情况：如果这些记录来自没有 PyObjC 时的 subprocess 采集路径（`window_handle` 为空），该命令只能脱敏那些标题本身仍带 Incognito/隐私标记的行；同一无痕窗口导航后产生的、标题已不带标记的历史记录无法靠这个命令找回并脱敏。这不是命令的 bug，而是数据本身缺少可用于关联同一窗口的句柄信息。

## 20. 测试阶段清空数据库

查看将要清空的数据库路径，但不删除：

```bash
python -m focusledger dev reset-db
```

确认清空并重建数据库：

```bash
python -m focusledger dev reset-db --yes
```

这个命令会删除本地 SQLite 数据库，适合测试阶段重新跑数据。

## 21. 常见工作流

一次性设置（只做一次）：

```bash
python -m focusledger init
python -m focusledger autostart install
python -m focusledger deliverable add "你的主要目标" --keywords 关键词
```

每天：

```bash
python -m focusledger workday start
```

查看今天：

```bash
python -m focusledger timeline --today
python -m focusledger summary --today
python -m focusledger attention --today --timeline
```

随时看实时仪表台（也能在页面里切换到以前的日子、向本地模型提问、看数据库大小）：

```bash
python -m focusledger report --today
```

问本地模型：

```bash
python -m focusledger analyst ask "这周和上周比，我的有效时间有什么变化？"
```

agent 停了一阵子再回来时，先把积压的原始数据归档：

```bash
python -m focusledger status
python -m focusledger db prune
```

下班：

```bash
python -m focusledger workday offwork
python -m focusledger review write
python -m focusledger review generate
```

电脑重启后（agent 不会开机自启，需要手动再启动）：

```bash
python -m focusledger status
python -m focusledger start --background
```

测试阶段重新开始：

```bash
python -m focusledger stop
python -m focusledger dev reset-db --yes
python -m focusledger start --background
```

### 独立的邮件 MCP

这是可选的标准输入输出服务，和活动 MCP 分开运行。给客户端配置本机 Python 的绝对路径，以下参数使用示例邮箱别名。绑定邮箱后，要在看板允许概览、本地邮件记录、手动访问 Outlook 和 AI 只读查信。关闭任一权限即可阻止新查询。

~~~powershell
python -m focusledger.services.mail_counts_mcp --data-dir "$env:LOCALAPPDATA\FocusLedger" --account school --account personal
~~~

- 默认只提供 `mail_counts`，读取已有统计。只传需要的别名，目录按实际配置修改。服务等待客户端消息，手动运行时可按 Ctrl+C 退出。
- 加 `--read-inbox` 才能从正在运行的经典 Outlook 读取收件箱标题和正文片段。历史查询最多 30 天，同时受 MCP 历史上限约束。列表返回的引用 15 分钟内有效。默认过滤不保证移除所有私密信息。
- 同时加 `--original-mail` 会把未经脱敏的标题、纯文本和引用历史交给客户端，可能包含验证码和重置链接。仅给可信客户端启用。服务器不读取附件，也不代发邮件。客户端可以另行保留数据或转发给云模型。

### 每日观察记录

运行 `python -m focusledger observations --help`。银行 CSV 先预览，明确加 `--apply` 才写入。按天查询只读取点名的数据源。日期级流水单列，避免捏造交易时刻。详见[导入与移除](OBSERVATIONS_ZH.md)。
