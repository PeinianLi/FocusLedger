# FocusLedger

[English](README.md) · [CLI 手册](docs/CLI_USAGE_ZH.md) · [系统架构](docs/ARCHITECTURE_ZH.md) · [评测集](#评测集)

**下午这三个小时花在哪了？** FocusLedger 用前台窗口和键鼠空闲时长，在本机生成一条可以回看的时间线。你可以放大一段时间，查看它计入了哪个目标，也可以让本地模型解释统计结果。采集器只记录窗口元数据和空闲时间，不截图，不记录输入内容。

## 启动采集和打开看板

安装后，在同一个终端依次运行这两条命令。 [首次安装](#首次安装)

```bash
python -m focusledger start --background
python -m focusledger report
```

第一条让采集器在后台运行。第二条在浏览器中打开今天的看板，终端会显示 `http://127.0.0.1:端口/`。采集和看板都可以离线使用，无需安装 Ollama。

在看板终端按 `Ctrl+C` 只会关闭看板服务。用 `python -m focusledger status` 查看采集状态，用 `python -m focusledger stop` 停止后台采集。

## 首次安装

在仓库根目录，用 Python 3.11 或更高版本安装依赖。Windows 和 macOS 支持采集。macOS 上可将 `python` 换成 `python3`，读取窗口标题需要「屏幕录制」权限。Linux 可以查询已有账本，暂不支持采集。

```bash
python -m pip install -e .
```

安装后回到上面的两条命令。`start` 和 `report` 会自动创建配置并初始化数据库。已有旧版数据时，先按 CLI 第 18 节备份，再运行新版。

## Windows 登录后自动采集

想让 Windows 更新重启后自动恢复采集，在安装依赖的 Python 环境中运行一次下面两条命令。

```powershell
python -m focusledger autostart install
python -m focusledger tray --shortcut
```

下次登录 Windows 时，通知区域会出现 **F** 图标。单击打开看板，右键可暂停、恢复、关闭登录自启或退出。桌面 **FocusLedger** 快捷方式也可以打开看板。采集已停止时，打开看板不会开启采集。

现在就要显示托盘并采集，可运行 `python -m focusledger tray`。托盘与命令行共用同一把采集锁。详见 [CLI 手册第 15 节](docs/CLI_USAGE_ZH.md#15-开机自启)。

## 从看板读懂一天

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

## 工作原理

![桌面信号经后台采集器写入 SQLite，Python 计算结果供看板、本地问答及只读 MCP 服务使用](docs/images/architecture-zh.svg)

采集器默认每秒取样一次。SQLite 保留近期采样，把更早的日期归档为时间段。Python 从两层数据计算时长、活动分类和目标用时。看板和命令行直接读取这些统计结果。

[架构导读](docs/ARCHITECTURE_ZH.md)沿着一条采样和一次提问展开，标出每一步的 Python 源码、数据去向和写入权限。

## 让本地模型解释数据

如果需要自然语言问答，先在本机运行 [Ollama](https://ollama.com/download)，下载一次默认分析模型。之后可以在看板的 **Ask the Analyst** 提问，也可以另开终端运行下面的命令。

```bash
ollama pull qwen3.5:9b
python -m focusledger analyst ask "我今天用得最久的应用是什么？" --trace
```

`--trace` 展示回答背后的工具调用。模型选择要查的内容，Python 负责计算、核对数字并标记仍缺依据的数值。模型可以提议标记离开时段或修正活动分类。你可以批准、拒绝或撤销，原始采样保持不变。

### 哪些数据由你控制

- **本地保存**　SQLite 保存账本和对话。本地助手可以在问答后自动更新 Markdown 记忆。记忆可查看、撤销和关闭，与活动修正的审批分开管理。
- **对外共享**　可选的只读 MCP 服务分三档，默认 `standard` 隐藏窗口标题。本机简报默认 `full`，粘贴到外部前请先预览。外部 MCP 客户端也可能把查询结果转发给其模型服务商。
- **使用边界**　窗口标题可能含敏感文字。识别到无痕窗口后，采集器会遮蔽其标题。键鼠空闲时长只能间接反映注意力，建议结合时间线判断。

详见[数据与存储](docs/ARCHITECTURE_ZH.md#数据与存储)和 [MCP 配置](docs/CLI_USAGE_ZH.md#让其他客户端来问mcp-服务)。

## 评测集

目前的合成账本有 **59 个用例**，覆盖工具选择、记忆、检索、回答质量、成本和安全等维度。下面的命令只列出用例，无需调用模型。

```bash
python -m focusledger analyst bench --list
```

下表是 **早期 37 题版本** 的历史结果。测试于 2026 年 11 月 12 日进行，使用英文提问、RTX 5070 12 GB、Ollama 0.40 和随机种子 7。

| 模型 | 通过题数 | 中位耗时 | 平均每题 token 数 |
|---|---:|---:|---:|
| `qwen3.5:9b` | 37/37 | 6.7 秒 | 6,617 |
| `qwen3:8b` | 35/37 | 11.8 秒 | 6,158 |
| `deepseek-r1:8b` | 33/37 | 19.7 秒 | 6,133 |

这套评测曾发现两个程序问题。失败的工具调用被缓存，重试时仍会拿到旧错误。另有一处工具描述让三个模型都选错了工具。两项均已修复。详见[逐项结果](docs/ARCHITECTURE_ZH.md#评测集)和[复现命令](docs/CLI_USAGE_ZH.md#用有标准答案的题给模型打分analyst-bench)。

## FocusLedger 与 Fole

FocusLedger 当前运行在单台电脑上。**Fole** 是下一阶段的个人助手计划，目标是让多台设备共享用户授权的上下文，逐渐学会何时提供帮助。设备同步、手机端、OCR 和跨设备执行仍在规划中。当前分心提醒使用固定阈值和冷却时间。

## 文档

| 文档 | English | 中文 |
|---|---|---|
| 命令说明 | [CLI_USAGE.md](docs/CLI_USAGE.md) | [CLI_USAGE_ZH.md](docs/CLI_USAGE_ZH.md) |
| 架构图与源码 | [ARCHITECTURE.md](docs/ARCHITECTURE.md) | [ARCHITECTURE_ZH.md](docs/ARCHITECTURE_ZH.md) |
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
