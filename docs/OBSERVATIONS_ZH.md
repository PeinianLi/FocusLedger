# 把流水、邮件和双屏记录放到同一天

[English](OBSERVATIONS.md) · [项目介绍](../README_ZH.md) · [CLI 手册](CLI_USAGE_ZH.md)

在项目目录的 Windows PowerShell 里执行。先导入一份虚构的 CSV，检查输出后再决定是否使用自己的导出文件。

```powershell
.\.venv\Scripts\python.exe -m focusledger observations import-bank checking .\statement.csv
.\.venv\Scripts\python.exe -m focusledger observations import-bank checking .\statement.csv --apply
.\.venv\Scripts\python.exe -m focusledger observations show --day 2026-12-31 --bank checking --mail school --screens
```

CSV 使用 UTF-8，表头如下。金额按收入正、支出负填写，不带货币符号和千位分隔。description 可省略。transaction_id 使用来源的稳定交易号。没有交易号时请先整理一份稳定编号，多次导入保持不变。

```csv
transaction_id,date,amount,currency,description
TX17,2026-12-31,-2000.00,CNY,合租对账
```

- 不接网银、不要求密码。预览只显示计数。加 --apply 才写入本机 bank/observations.sqlite3。每个账户使用不同别名。重复导入按别名和交易号去重，同一编号内容改变会拒绝整批。金额、币种及描述等记录内容经 Windows 当前用户 DPAPI 保护。账户别名、日期和交易编号衍生的索引可见。原始 CSV 需单独保管。
- 邮件可使用已有的 `python -m focusledger mail import school .\mail.mbox --folder inbox`。观察命令只读邮件时间和文件夹等元数据。截图只读本机已保存变化帧的时间与屏幕标识，不打开图片或外置归档。--mail 和 --bank 可以重复指定别名。未选择的源不加入结果。
- timed 按本地日期查询并按实际时刻排序。day_only 单列只有账单日期的流水，不推断午夜付款。unavailable 表示源文件缺失。某个别名返回空列表时应核对是否导入成功。无法从流水和截图时间相近直接推断动机。
- 显示结果包含私人数据，仅在本地查看。没有接入云模型、MCP 或看板。删除该别名的已存银行记录可执行 `python -m focusledger observations forget-bank checking --confirm`，原始 CSV 仍在。

## 离线事件重建

在仓库根目录运行以下两条命令。演示使用四条虚构记录和固定规则，不读取个人账本，不调用模型，也不登录账号。

```powershell
python -m scripts.event_demo
python -m scripts.event_demo --mask assistant
```

| 可见信息源 | 事件数 | 关系数 | 待核对的用户事实 |
|---|---:|---:|---:|
| 即时通讯、AI 对话、邮件、照片 | 4 | 3 | 1 |
| 即时通讯、邮件、照片 | 3 | 1 | 0 |

朋友发来邀请，用户随后查了食谱。食谱和食材送达都可能促成聚餐。遮掉 AI 对话后，查食谱这个事件和它连接的两条边消失，只保留食材送达与聚餐之间的关系。照片使用文字说明代替。这个例子用来验证流程，无法衡量模型的理解能力。

1. 从单个用户明确选定的数据开始。[适配器](../focusledger/services/timeline_events.py)可以接收 `personal_timeline.show` 的输出，仅保留银行金额和币种、邮件文件夹、屏幕标识等字段，不加载邮件正文或截图像素。调用方要保留 `unavailable` 列表，区分数据缺失和确实没有记录。
2. [`extract_events`](../focusledger/services/events.py) 先按来源与账号筛选，再分别调用提取器。每个事件只能引用所在信息流的记录。记录编号在所在流内唯一，事件编号在整张图中唯一。
3. `link_events` 只把事件标签、记录引用和观察时间交给关系判断器。程序拒绝不存在的端点、重复边、环和明确的时间矛盾。仅有日期的流水不能确定当天先后顺序。消息发出时间和消息里提到的事件时间可能不同，结构校验通过也不代表因果关系已经得到证明。
4. `profile_candidates` 要求每条候选事实引用已有事件。结果仅供核对，不会自动写入长期记忆。接入模型时，调用方负责隔离模型上下文，并控制事件标签里能出现哪些信息。此接口不授予账号权限，也没有接管看板问答。

可直接查看[演示代码](../scripts/event_demo.py)和[接口测试](../tests/test_event_reconstruction.py)。

## 在本机提取事件节点

`events extract` 按需执行 Task 1，读取指定的输入并输出一份 JSON 快照。它不会启动采集器、推断事件关系、更新画像或改变看板回答。

每个来源的每个账号用一个 UTF-8 文件，记录编号在该文件中唯一。相册输入使用图片的文字描述。下面是一条合成记录。

```json
{"source":"聊天","records":[{"id":"c1","time":"2026-12-27T13:00:00-05:00","text":"午饭一共 18，你转我 9 就好。"}]}
```

把它保存为 `private/chat.json`，启动已配置的本地 Ollama 服务，在项目根目录运行以下命令。

```powershell
python -m focusledger events extract --source chat@home=private/chat.json --zone America/New_York --out private/points.json
```

- 重复传入 `--source` 可指定多个来源。`--mask chat` 跳过所有聊天文件，`--mask chat@home` 只跳过该账号。程序不会打开被遮蔽的文件。文件只接受可选的 `source` 和 `records`，每条记录只有 `id`、`time`、`text`。不要把标注或答案写入任何字段。
- 建议使用带偏移量的 ISO 时间。`12-27 13:00:00` 这样的时间需加 `--year 2026`。只有日期的记录仍然只保留日期。`--zone` 用于解释本地时间和按天排序。钟表时间有歧义时请提供明确的时区偏移量。
- 使用已有且可信的本机 llama.cpp 服务时，追加 `--llama-url http://127.0.0.1:18087 --model k2`，替换为实际端口和模型别名。客户端只接受本机回环地址，服务端的日志、联网和显存策略由部署者控制。
- 也可以运行 `python -m focusledger events extract --day 2026-12-27 --mail school --zone America/New_York --out private/day.json`。用 `--mail` 和 `--bank` 选择已有本机账号别名，或用 `--screens` 选择截图时间。此入口仅传递观测时间和文件夹、金额与币种、显示器等元数据，无法解读邮件正文或截图画面。

[提取器](../focusledger/services/node_extraction.py)按来源和账号隔离上下文，每次默认最多 48 条。上下文较小时可以调低 `--batch-size`。相隔至少 15 分钟、只有日期、已识别的对话对象改变，都会触发分段。要识别对话对象，请设置 `--person`，在发件人或 `发件人 → 收件人` 后用全角空格 U+3000 分隔正文。整批都是独立单条凭证时逐条解读，模型跨段合并时会单独重提。长对话在批次交界处可能被切开。

`nodes` 中的 `refs` 指向该来源、该账号下的连续原始记录。`start` 和 `asof` 是首末观测时间。事件编号只在本次输出内有效。`audit` 标出切批、重提和重试，`quoted_nodes` 列出直接保留说话人和短对话原文的节点。引用完整不保证模型的描述和类型准确，请对照原文核查。结果可能包含隐私原文，建议保存在 `private/` 下。不传 `--out` 会将结果输出到终端。已有文件不会被覆盖。

### 对照三种分段模式

命令行默认使用 `--granularity semantic`。以下两条命令使用同一份输入，写到不同文件。

```powershell
python -m focusledger events extract --source chat@home=private/chat.json --zone America/New_York --person Sam --granularity rules --out private/rules.json
python -m focusledger events extract --source chat@home=private/chat.json --zone America/New_York --person Sam --granularity semantic --out private/semantic.json
```

- `rules` 只按日期精度、停顿和聊天对象分段。模型调用为零，事件描述是占位文本，不受推理批次限制。
- `semantic` 在相同的分段内，让本地模型识别意图和状态的变化。对于至少三条消息且有明确收发箭头的双人对话，另外让模型定位「异议、替代方案、同意或拒绝」或「询问过去的支出、提供凭证、另行分摊」各自的证据行。程序校验行号范围、先后次序和发言人交替，再按证据切分。普通应答可以保留在原段内。未命中特定模式时，通用提取器仍可判断是否细分。长输入还可能出现技术切批。
- `session` 使用上一版批量提取器。为兼容已有代码，直接调用 Python 接口时仍默认使用此模式，传 `granularity="semantic"` 启用语义细分。

比较结果时按来源、账号和有序 `refs` 对齐，事件编号可能改变。在 `audit` 中查找 `semantic_split`，查看切口 `split_before`、节点类型 `types` 和可用的定位证据 `evidence`。`invalid_probe` 代表某次专门判断返回的格式不可用。`chunk_boundary` 代表技术切批。语义细分不会跨聊天对象合并事件。接受方案只证明双方达成约定，不能证明已完成执行。此模式会增加模型调用，也可能漏掉含蓄表达的约定。

### 构建和查询事件图

`events link` 读取一份已提取语义的 Task 1 文件。纯规则基线只有占位文本，无法直接建图。`events ask` 在独立上下文里读取保存好的图。两个命令都要求使用新的输出文件名，不修改观测数据或用户记忆。

```powershell
python -m focusledger events link --points private/points.json --out private/dag.json
python -m focusledger events ask --dag private/dag.json --question "原来的计划发生了什么变化？" --out private/answer.json
```

使用 llama.cpp 时，两个命令都要加上相同的本机 `--llama-url` 和 `--model`。建图会跨来源和账号处理所选节点，请只放入同意关联的数据。模型能看到节点编号、来源、末次观测时间、类型和描述。描述可能包含原话。模型不会收到原始记录引用、账号别名、提取审计、参考图或单独的原始文件，建图时也看不到下游问题。

[关系提取器](../focusledger/services/event_linking.py)按证据齐备时间排序，同一时刻再按开始时间和编号排序。排在前面不代表有因果关系。从第二个节点起，每个节点单开一次上下文，让模型从所有在前的节点中选择最多六个直接前驱。关系包括佐证、更新、准备、提供条件、回应和履约。程序拒绝未知编号、倒序、自环和重复的边，验证图并记录拓扑序。在 `audit` 中可核对程序拒绝的候选和重试。图结构有效不保证关系属实。单次输入超过字符预算时会报错，建议使用小规模快照。

可在同一问题下用三种视图对照。`--view nodes` 只给节点，默认的 `--view graph` 给全部节点和边的类型、证据强度，`--view focus --focus E003` 只给该节点及其有向上游和下游，请替换为图中的实际编号。输出记录本次可见的节点和图文件哈希。三种视图都不会把模型对关系的解释作为独立证据重复传入。结果请留在私有目录。

### 重建一次结算

选取一小段中文 Task 1 快照，分析两人之间的一笔人民币转账。把命令中的人名和转账凭证编号换成文件里的实际值。

```powershell
python -m focusledger events derive --points private/points.json --payer Alice --payee Bob --target E014 --out private/settlement.json
```

本机模型识别个人份额、账单更新、换汇和已付款。只有第二条证据同时说明原额和实付额，且唯一匹配时，Python 才会核销旧付款。模型先选本次要一起结算的项目，此时看不到目标转账及事后对话。Python 以分为单位计算差额，有接受提案的证据才会抵扣。

用 `pre_transfer`、`trace`、`amounts`、`derived_nodes` 和 `derived_edges` 核对选择、金额和派生关系。结果保留了原始节点，请留在私有目录。这张计算图直接使用 Task 1 的观测，不使用 Task 2 的预测边。金额吻合只说明一种解释成立。旧付款归属不明或对方回复很短时尤其需要核对原文。请选择时间明确的小段记录。当前实验仅支持每项核销一笔旧付款、一次更新替换一项旧账、转账后一次抵扣。不会转钱或改写账本。
