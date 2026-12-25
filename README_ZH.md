<h1 align="center">
  <img src="docs/images/guide/cover-zh.svg" width="100%" alt="FocusLedger">
</h1>

<p align="center">
  <a href="README.md">English</a>　/　<strong>简体中文</strong><br>
  <a href="#启动采集和打开看板">快速启动</a> ·
  <a href="#从看板读懂一天">看板预览</a> ·
  <a href="#工作原理">系统架构</a> ·
  <a href="#让本地模型解释数据">本地问答</a> ·
  <a href="#评测集">评测集</a> ·
  <a href="docs/CLI_USAGE_ZH.md">CLI 手册</a>
</p>

**上周我都干了些什么？** FocusLedger 把前台应用、窗口标题和空闲时长记在本机。你可以沿时间线核对用时，追问「那具体玩了什么游戏？」，也可以单独接入邮箱或开启 Windows 多屏回看。桌面采集不记录逐键输入，截图默认关闭。

## 启动采集和打开看板

安装后，在同一个终端依次运行这两条命令。第一次使用请先看[安装说明](#首次安装)。

```bash
python -m focusledger start --background
python -m focusledger report
```

第一条让采集器在后台运行。第二条在浏览器中打开今天的看板，终端会显示 `http://127.0.0.1:端口/`。采集和看板都可以离线使用，无需安装 Ollama。

在看板终端按 `Ctrl+C` 只会关闭看板服务。用 `python -m focusledger status` 查看采集状态，用 `python -m focusledger stop` 停止后台采集。

<details>
<summary>按章节切换到英文版 · Read this section in English</summary>

[Start the collector and open the dashboard](README.md#start-the-collector-and-open-the-dashboard) · [First installation](README.md#first-installation) · [Explore a day](README.md#explore-a-day) · [How it works](README.md#how-it-works) · [Ask the analyst](README.md#ask-the-analyst) · [Benchmark](README.md#benchmark) · [FocusLedger and Fole](README.md#focusledger-and-fole) · [Documentation](README.md#documentation) · [Development](README.md#development)

</details>

## 首次安装

在仓库根目录，用 Python 3.11 或更高版本安装依赖。Windows 和 macOS 支持采集。macOS 上可将 `python` 换成 `python3`，读取窗口标题需要「屏幕录制」权限。Linux 可以查询已有账本，暂不支持采集。

```bash
python -m pip install -e .
```

安装后回到上面的两条命令。`start` 和 `report` 会自动创建配置并初始化数据库。已有旧版数据时，先按 CLI 第 18 节备份，再运行新版。

<details>
<summary>Windows 登录后自动恢复采集，添加桌面快捷方式</summary>

想让 Windows 更新重启后自动恢复采集，在安装依赖的 Python 环境中运行一次下面两条命令。

```powershell
python -m focusledger autostart install
python -m focusledger tray --shortcut
```

下次登录 Windows 时，通知区域会出现 **F** 图标。单击打开看板，右键可暂停、恢复、关闭登录自启或退出。桌面 **FocusLedger** 快捷方式也可以打开看板。采集已停止时，打开看板不会开启采集。

现在就要显示托盘并采集，可运行 `python -m focusledger tray`。托盘与命令行共用同一把采集锁。详见 [CLI 手册第 15 节](docs/CLI_USAGE_ZH.md#15-开机自启)。

</details>

## 从看板读懂一天

打开看板，先看「今日概览」里的有效专注时间和活动节奏。想知道下午三点那一小时花在哪里，进入「桌面活动」放大那一段，对照前台应用与空闲记录。下图使用模拟数据，点击可看原图。

<table>
  <tr>
    <td width="74%" align="center"><a href="docs/images/workspace-overview.png"><img src="docs/images/workspace-overview.png" width="100%" alt="今日概览，包含有效专注、常用应用和传感器状态"></a></td>
    <td width="26%" align="center"><a href="docs/images/workspace-overview-mobile.png"><img src="docs/images/workspace-overview-mobile.png" width="100%" alt="窄屏浏览器中的同一看板"></a></td>
  </tr>
  <tr>
    <td align="center">今日概览</td>
    <td align="center">窄屏布局</td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%" align="center"><a href="docs/images/workspace-mail.png"><img src="docs/images/workspace-mail.png" width="100%" alt="两个邮箱过去七天的收发趋势"></a></td>
    <td width="50%" align="center"><a href="docs/images/workspace-privacy.png"><img src="docs/images/workspace-privacy.png" width="100%" alt="按数据源控制各项权限"></a></td>
  </tr>
  <tr>
    <td align="center">分账号的邮件统计</td>
    <td align="center">按来源控制权限</td>
  </tr>
</table>

<details>
<summary>中英文界面名称对照</summary>

| 中文界面 | 英文指南 | 中文界面 | 英文指南 |
|---|---|---|---|
| 今日概览 | Overview | 桌面活动 | Desktop activity |
| AI 分析 | AI Analysis | 主对话 | Main conversation |
| 感知器管理 | Sensors | 权限管理 | Permissions |
| 电子邮件 | Mail | 屏幕截图 | Screenshots |
| 添加账号 | Add account | 同步全部 | Sync all |
| AI 只读查信 | Read-only AI access | 读这封 | Read this message |
| 查看本地邮箱记录 | Local mail history | 手动访问经典版 Outlook | Manual access to classic Outlook |

</details>

**主对话**会接着最近一次网页问答继续。向上翻可以查看历史。在「AI 分析」里按 `Enter` 发送，`Shift+Enter` 换行。安装[本机语音组件](docs/CLI_USAGE_ZH.md#在页面里问本地模型ask-the-analyst)后，可用麦克风中英听写。

**主动提示**在概览和 AI 分析右上角的铃铛里。它根据已授权的本机统计提醒你检查记录缺口、长时间专注、今日收件或同步异常。点击只会打开页面或填入问题草稿。可以选「今天收起」，也可在权限管理按来源关闭。Windows 托盘支持单独开启桌面提醒和发送测试通知。

<details>
<summary>展开桌面时间线，试试五种核对用时的方法</summary>

![FocusLedger 合成数据示例，展示注意力时间线与按应用划分的泳道](docs/images/report.png)

*截图使用合成数据。首次启动后，看板从你自己的第一条采样开始显示。*

在 **Focus Skyline** 里放大一段你记得很清楚的时间，对照应用泳道和注意力色带。编辑器开了一小时，中间可能离开过座位。安静读论文的几分钟，也可能被算成空闲。看板同时展示记录时长和加权后的有效时间，方便你核对差异。

| 想知道什么 | 从哪里看 |
|---|---|
| 上午时间主要花在哪些应用？ | 在看板选中上午，或另开终端运行 `python -m focusledger summary --today --app` 查看全天汇总。 |
| 为什么有效时间更短？ | `python -m focusledger attention --today --timeline` 列出按空闲时长划分的时间段。 |
| 刚才这一小时做了什么？ | `python -m focusledger brief --minutes 60 --privacy minimal` 生成简报，无需模型。 |
| 哪个目标分到了时间？ | 为交付目标设置关键词，检查匹配到的时间和未完成任务。 |
| 工作时有哪些分心时段？ | 开始工作日后，连续游戏或娱乐达到阈值会触发本机提醒，之后可以标注原因。 |

</details>

## 工作原理

### 一条桌面记录怎样变成统计结果

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/architecture-zh-dark.svg">
  <img src="docs/images/guide/architecture-zh-light.svg" width="100%" alt="操作系统向后台采集器提供前台窗口和空闲时长，SQLite 保存记录，Python 为看板、命令行、本地问答和活动 MCP 计算统计。">
</picture>

[采集器](focusledger/agent/runner.py)默认每秒取样一次。SQLite 保存近期采样，把较早的日期归档为时间段。[统计服务](focusledger/services/activity.py)从两层数据计算用时。你可以停止采集后继续查询历史，也可以关闭看板让采集继续运行。[架构导读](docs/ARCHITECTURE_ZH.md)列出了每一步的源码与写入权限。

### 四种数据源，各自能看到什么

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/sources-zh-dark.svg">
  <img src="docs/images/guide/sources-zh-light.svg" width="100%" alt="桌面活动进入账本，邮件看板使用分账号的元数据，截图在本机回看，银行流水仅供命令行查询。">
</picture>

**邮件统计和查信分开授权。** 打开看板不会同步邮箱。需要查看收发趋势时，在「电子邮件」允许手动访问，为 Windows 经典版 Outlook 中已登录的账号分别绑定别名，选好日期后点「同步全部」。也可以[导入本机邮件文件](docs/PERSONAL_BENCH_ZH.md)。如果只读到部分账号，概览会显示读取进度，无法确认的零值显示为「—」。

要问「昨天有什么邮件？」，在「权限管理 → 电子邮件」打开「查看本地邮箱记录」「手动访问经典版 Outlook」和「AI 只读查信」。[查信服务](focusledger/services/mail_reader.py)按需从 Outlook 读取标题或正文片段，点「读这封」可核对出处。摘要由本地模型生成，网页查信问答不写入主对话历史。另行启动的[邮件 MCP](docs/CLI_USAGE_ZH.md#独立的邮件-mcp)有自己的访问范围。

**按天核对多种记录。** Windows 的 [`observations` 命令](docs/OBSERVATIONS_ZH.md)可把指定邮箱的时间、截图变化时间和手动导入的银行 CSV 放到同一天。流水先预览，加 `--apply` 才写入。只有日期的交易单独列出，不推断支付时刻或原因。银行记录仅供命令行查询。

### 双屏截图怎样节省空间

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/screens-zh-dark.svg">
  <img src="docs/images/guide/screens-zh-light.svg" width="100%" alt="每隔 30 秒分别检查两块屏幕。第二次只保存 A，第三次只保存 B，第四次锁屏后都跳过。">
</picture>

示例中，09:00:30 只有屏幕 A 从代码切到了图表，屏幕 B 仍是同一页文档。到 09:01，只有 B 发生明显变化。这样三轮检查共保存四张图。锁屏后两块屏幕都跳过。

- **开启与回看**　在 Windows「感知器管理 → 屏幕截图」选择所有屏幕或仅主屏，确认后开启。从托盘回看，按需对单张图片运行 Windows 本机 OCR，也可手动保存笔记。升级后需重启旧采集进程。
- **默认设置**　每 30 秒检查一次，可调到 1 秒。按屏比较变化，长边最多 1600 像素，优先用 WebP。默认本机最多保留 7 天或 2 GiB，先到哪个上限就按哪个清理。外置归档另行绑定和调度。
- **隐私边界**　Windows 当前账户的 DPAPI 保护图片内容，时间、屏幕编号等元数据仍可见。模型默认无权读取截图。在「权限管理 → 屏幕截图 → AI 只读看图」单独授权后，日回顾可由本机视觉模型按需分析最多 12 张截图。原图不进入 MCP、搜索或导出报告。副屏和通知可能含敏感内容，处理私密资料前请暂停。[存储与删除说明](docs/SCREENSHOTS_ZH.md) · [采样源码](focusledger/services/screenshots.py)

## 让本地模型解释数据

如果需要自然语言问答，先在本机运行 [Ollama](https://ollama.com/download)，下载一次默认分析模型。之后可以在看板的 **Ask the Analyst** 提问，也可以另开终端运行下面的命令。

```bash
ollama pull qwen3.5:9b
python -m focusledger analyst ask "我今天用得最久的应用是什么？" --trace
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/analyst-zh-dark.svg">
  <img src="docs/images/guide/analyst-zh-light.svg" width="100%" alt="本地模型选择工具，Python 查询并返回结果。程序检查回答中的数字，修改活动分类要先让用户批准。">
</picture>

`--trace` 展示[模型调用了哪些工具](focusledger/services/harness/runtime.py)。比如查询应用用时，模型负责选择查询条件，Python 做加总并核对回答中的数字。对于缺少依据的数值，程序会标记出来。修改分类或标注离开时段需要你先批准，之后仍可撤销，原始采样保持不变。

上图展示一般活动问答。看板里常见的[中文周回顾和追问](focusledger/services/weekly.py)由本机直接计算，缺记录的日期会单独列出。即使没有 Ollama，也能先试试开头那两个问题。

### 怎么从历史记录里找线索

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/guide/retrieval-zh-dark.svg">
  <img src="docs/images/guide/retrieval-zh-light.svg" width="100%" alt="搜索按关键词和可选的向量相似度分别排序，再按倒数排名融合算法整合结果。">
</picture>

例如搜「毕业论文」，[本地检索](focusledger/services/search.py)会查询已索引的窗口标题、保存的问答和 Markdown 记忆。安装可选的向量模型后，也能尝试匹配英文标题里的 *thesis*。两路结果按各自排名合并，向量不可用时仍能按关键词搜索。语义相关的时长只是估算，核对全天用时请看活动汇总。[索引配置与覆盖范围](docs/CLI_USAGE_ZH.md#已保存的对话记忆与本地检索)

### 哪些数据由你控制

- **本地保存**　SQLite 保存账本和普通问答。本地助手可以在问答后自动更新 Markdown 记忆。记忆可查看、撤销和关闭，与活动修正的审批分开管理。
- **对外共享**　可选的只读活动 MCP 服务分三档，默认 `standard` 隐藏窗口标题。本机简报默认 `full`，粘贴到外部前请先预览。外部 MCP 客户端也可能把查询结果转发给其模型服务商。
- **使用边界**　窗口标题可能含敏感文字。识别到无痕窗口后，采集器会遮蔽其标题。键鼠空闲时长只能间接反映注意力，建议结合时间线判断。

详见[数据与存储](docs/ARCHITECTURE_ZH.md#数据与存储)和 [MCP 配置](docs/CLI_USAGE_ZH.md#让其他客户端来问mcp-服务)。

## 评测集

目前的合成账本有 **59 个用例**，覆盖工具选择、记忆、检索、回答质量、成本和安全等维度。下面的命令只列出用例，无需调用模型。

```bash
python -m focusledger analyst bench --list
```

<details>
<summary>历史对照实验 · 2026 年 11 月，早期 37 题</summary>

下表是 **早期 37 题版本** 的历史结果。测试于 2026 年 11 月 12 日进行，使用英文提问、RTX 5070 12 GB、Ollama 0.40 和随机种子 7。

| 模型 | 通过题数 | 中位耗时 | 平均每题 token 数 |
|---|---:|---:|---:|
| `qwen3.5:9b` | 37/37 | 6.7 秒 | 6,617 |
| `qwen3:8b` | 35/37 | 11.8 秒 | 6,158 |
| `deepseek-r1:8b` | 33/37 | 19.7 秒 | 6,133 |

这套评测曾发现两个程序问题。失败的工具调用被缓存，重试时仍会拿到旧错误。另有一处工具描述让三个模型都选错了工具。两项均已修复。详见[逐项结果](docs/ARCHITECTURE_ZH.md#评测集)和[复现命令](docs/CLI_USAGE_ZH.md#用有标准答案的题给模型打分analyst-bench)。

</details>

### 个人行为回测

`python -m focusledger profile-bench` 用历史桌面记录回测四项行为预测。默认运行离线规则，也可比较本地模型读取逐日记录和统计画像时的效果。结果保存在自己的数据目录里。[配置与回测方法](docs/PERSONAL_BENCH_ZH.md)

## FocusLedger 与 Fole

FocusLedger 当前在单台电脑运行。窄屏截图展示的是网页布局。**Fole** 的规划包括设备配对、跨设备同步、手机端和跨设备执行。当前主动提示基于本机规则，分心提醒使用阈值和冷却时间。

## 文档

| 文档 | English | 中文 |
|---|---|---|
| 命令说明 | [CLI_USAGE.md](docs/CLI_USAGE.md) | [CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md) |
| 架构图与源码 | [ARCHITECTURE.md](docs/ARCHITECTURE.md) | [ARCHITECTURE_ZH.md](docs/ARCHITECTURE_ZH.md) |
| 截图、OCR 与归档 | [SCREENSHOTS.md](docs/SCREENSHOTS.md) | [SCREENSHOTS_ZH.md](docs/SCREENSHOTS_ZH.md) |
| 邮箱与个人回测 | [PERSONAL_BENCH.md](docs/PERSONAL_BENCH.md) | [PERSONAL_BENCH_ZH.md](docs/PERSONAL_BENCH_ZH.md) |
| 多源时间线命令 | [OBSERVATIONS.md](docs/OBSERVATIONS.md) | [OBSERVATIONS_ZH.md](docs/OBSERVATIONS_ZH.md) |
| 项目提案（Fole） | [PROJECT_PROPOSAL.md](docs/PROJECT_PROPOSAL.md) | [PROJECT_PROPOSAL_ZH.md](docs/PROJECT_PROPOSAL_ZH.md) |
| 开发阶段（Fole） | [DEVELOPMENT_PHASES.md](docs/DEVELOPMENT_PHASES.md) | [DEVELOPMENT_PHASES_ZH.md](docs/DEVELOPMENT_PHASES_ZH.md) |
| 最初的生产力审计方案 | | [docs/legacy](docs/legacy/README.md) |
| 开发日志 | | [devlog/](devlog/) |

## 开发与测试

在 Windows 上先运行 `python -m pip install tzdata`，为时区测试提供数据。然后在仓库根目录运行测试和语法检查。

```bash
python -m unittest discover -s tests
python -m compileall focusledger tests
```

在 Windows 上做完整发布前检查时，先激活项目环境，准备 Python 3.13、Git、Node.js 和 Edge，然后从仓库根目录运行

```powershell
python -m pip install -e ".[verify]"
python scripts/verify.py --browser-channel msedge
```

[验证脚本](scripts/verify.py)依次检查源码、运行单元测试、在全新浏览器配置中操作临时看板，并在临时目录安装和验证 wheel。单跑某一项可以追加 `--only static`、`--only unit`、`--only browser` 或 `--only wheel`。[Windows 工作流](.github/workflows/verify.yml)使用 Playwright Chromium。检查过程不会发布版本。

要试验信息源遮蔽，先运行 `python -m scripts.event_demo`，再运行 `python -m scripts.event_demo --mask assistant`。演示只用合成数据，详见[离线事件重建](docs/OBSERVATIONS_ZH.md#离线事件重建)。

用本地模型处理指定记录的步骤见[在本机提取事件节点](docs/OBSERVATIONS_ZH.md#在本机提取事件节点)。

修改 [README 绘图脚本](docs/render_readme.py)后，运行 `python docs/render_readme.py` 即可重新生成中英文封面和深浅色架构图。脚本只依赖 Python 标准库，不读取个人账本。

用 [预览生成器](docs/preview/README_ZH.md) 可以把中英文 README 和七份配套指南打包成一个离线网页。切换语言时会留在当前章节。
