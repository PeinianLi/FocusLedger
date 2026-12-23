# 个人行为回测与多邮箱感知

[English](PERSONAL_BENCH.md) · [项目介绍](../README_ZH.md) · [CLI 手册](CLI_USAGE_ZH.md)

这两个实验默认分开运行。桌面回测回答“以前的行为能不能预测另一天”。邮箱目前能告诉你多个账号各自的收发节奏。桌面采集、自启任务、看板和模型都不会因为新增命令而自动读取邮件。

## 在本地看板接入

```powershell
python -m focusledger report
```

![多邮箱的本地统计，使用模拟数据](images/workspace-mail.png)

1. 打开经典版 Outlook 完成账号登录。进入看板的 **电子邮件**，打开 **手动访问经典版 Outlook**。该开关默认关闭。看板打开或自动刷新只查询本地缓存。
2. 点击 **添加账号**。账号下拉菜单会显示 Outlook 中的名称，以及已绑定的别名。每个未绑定的存储使用一个不同别名。查看别名对应的账号时，留意屏幕共享或截图中的个人信息。
3. 选择 7、14、28 或 90 天，再点击 **同步全部** 或某行的 **同步**。按别名筛选后，可对照每日收发与四个 6 小时时段。图表使用本机时区，计入今天，CLI 的 `mail brief` 和 `mail overview` 用滚动时间窗口，首日边界可能不同。切换筛选不会主动补采。
4. 刚添加的 IMAP 账号可能先出现在 Outlook 已挂载的存储列表中。看板只允许选择独立的账号存储或已打开、有邮箱地址标签、没有本地数据文件路径的非 Exchange 存储。若显示「本机缓存为空」，先确认经典版 Outlook 是否已下载邮件。新账号未刷新时，可在保存工作后重开经典版再试。
5. 关闭 **权限管理 → 查看本地邮箱记录** 会同时阻止本看板读取邮箱历史、访问 Outlook 和移除账号。撤销手动访问可保留本地统计。移除账号需要输入本机别名确认，会清除该别名的本地记录。看板权限不改变命令行权限，既有 CLI 操作仍需单独管理。

### 开发者入口

- `focusledger/services/sensors.py` 的 `Sensor` 定义状态、摘要、详情和操作。通过 `Registry.register()` 注册，每个感知器声明独立权限。未声明的操作会被拒绝，同一看板进程对每个感知器的修改操作互斥。
- `focusledger/server/app.py` 提供 `GET /api/overview`、`GET /api/sensors`、`GET /api/sensors/mail?days=7` 和 `POST /api/sensors/{id}/{action}`。常规读取不联系 Outlook。看板只绑定回环地址，校验 Host，修改请求还会校验 JSON 类型及浏览器提供的 Origin。
- `focusledger/server/static/workspace.js` 和 `workspace.css` 提供工作区。感知器清单自动进入管理和权限页。专用统计界面仍需要对应组件。原有 `app.js` 负责活动时间线、问答和独立快照。静态资源随 Python 包分发。

## 先接一个邮箱

1. 在 Windows 打开 **Outlook (classic)**。在同一个 Outlook 配置文件里添加账号，完成登录，等收件箱和已发送文件夹同步。已添加的账号可以直接沿用。新版 Outlook 不提供本工具使用的 [Outlook Object Model](https://support.microsoft.com/en-us/outlook/getstarted/feature-comparison-between-new-outlook-and-classic-outlook)。
2. [Gmail](https://support.microsoft.com/en-us/outlook/getstarted/add-a-gmail-account-to-outlook-for-windows) 在 Google 页面授权。Microsoft 365 和 Outlook.com 按微软或组织的登录提示操作。[QQ 邮箱](https://support.microsoft.com/zh-cn/outlook/add-a-qqmail-account-to-outlook) 在网页设置中启用所需服务，用生成的客户端授权码配置 Outlook。密码、验证码、授权码都不交给 FocusLedger。
3. 让经典版保持运行，在本机终端列出可以绑定的投递存储。终端会显示账号名称，截图前请遮挡。工具只列出当前配置中能单独归属的账号存储，跳过已识别为多个账号共用的存储。

```powershell
python -m focusledger mail outlook-list
```

把下面的 `CODE1` 换成对应行的 16 位 `code`。这是 Outlook 存储标识的摘要，和邮箱的登录授权码无关。先读一个账号最近七天的数据，核对计数。

```powershell
python -m focusledger mail link gmail CODE1
python -m focusledger mail sync --account gmail --days 7
python -m focusledger mail overview --days 7
```

## 再加任意多个账号

每个存储对应一个本机别名，允许小写字母、数字、短横线和下划线，最长 48 个字符。首字符使用字母或数字。不要用邮箱地址。两个 Gmail 也可以分别取名 `gmail` 和 `gmail2`。每个存储只绑定一次，绑定时不读邮件行。

```powershell
python -m focusledger mail link school CODE2
python -m focusledger mail link qq CODE3
python -m focusledger mail link gmail2 CODE4
python -m focusledger mail sync
python -m focusledger mail overview
python -m focusledger mail brief school --days 7
```

- 日常需要更新时，先运行 `mail sync`，再运行 `mail overview` 看各别名和总计。默认窗口为最近 28 天，`--days` 可取 1 至 366。汇总只查已经入库的记录，增大汇总窗口不会自动补采。
- `empty_cache` 表示本机的两个默认文件夹都没有可见条目。`read` 表示成功扫描本机 Outlook 中可见的两个文件夹，`added` 为新增数。重复同步同一 EntryID 不增加计数。一个账号不可访问时显示 `unavailable`。某个文件夹失败或任一文件夹达到一万行的扫描上限且后面还有数据时，查看 `partial` 的详情。其他可访问的账号继续扫描。
- `last_complete_outlook_read_utc` 是最近完整读取本地文件夹的时间。Outlook 离线或登录失效时仍可能提供缓存。先检查 Outlook 本身是否能收到新邮件。需要验证时在原客户端完成，然后用 `mail sync --account school` 单独重试。学校或公司可设置[重新登录频率](https://learn.microsoft.com/en-us/entra/identity/conditional-access/concept-session-lifetime)，客户端不能解除这类要求。
- 同一个 Outlook 配置文件内调整账号顺序不会重绑。更换配置文件或重建存储后标识可能改变。先重新列出并核对，旧映射不会自动指向新账号。
- 只汇总可见的默认收件箱和已发送文件夹。搬移、删除、转发、过滤规则、不同账号收到同一封邮件都会影响计数。入库后保留观察记录，不回放服务器的移动或删除。它不能代替邮件客户端、推断已读状态或确定待办事项。

## 在 AI 分析里查信

1. 保持经典版 Outlook 已打开、已登录。在 **权限管理 → 电子邮件** 检查「查看本地邮箱记录」「手动访问经典版 Outlook」和「AI 只读查信」。后两个开关默认关闭。手动同步只收集统计，不会授予模型读信权限。
2. 在 **AI 分析** 问「昨天有什么邮件？」。默认查询所有已绑定账号的收件箱。需要区分账号时可问「昨天 gmail2 有什么邮件？」。列表显示发件人、主题和时间。点「读这封」能查看去掉常见引用、网址、邮箱地址后的纯文本片段，最长 6,500 字符。过滤无法保证清除所有个人信息。
3. 问「梳理我和 Avery 在 school 邮箱的邮件往来，哪些有明确答复？对方提到的旧通知有哪些？」会同时查看收件箱和已发送。换成你实际使用的别名和联系人。核对原始邮件卡片上的收发方向、日期和编号。模型可能误判人物、时限和引用。涉及申请结果和账单等事项，请再核对原始记录。
4. 若模型未运行，仍可查看授权范围内的邮件列表和所选片段。若无授权或经典版 Outlook 不可用，只能看到允许访问的本地收发统计。离线缓存、用户规则、文件夹移动等都会影响结果。旧版托盘还在运行时，可另开终端执行 `python -m focusledger report` 加载新版本。

未指定日期时，普通列表默认近 7 天，含检索词时近 30 天，往来默认近 365 天。可指定 YYYY-MM-DD 或起止日期，最多 366 天。按本机自然日统计，每个默认文件夹最多扫描 10,000 行。匹配主要依赖联系人和主题，不是全文检索。列表最多列出 60 封直接匹配。问内容时最多读取前 10 封正文片段。追溯旧通知时还会在同一账号的候选中临时核对最多 32 封，选出最多 3 封参考。旧通知只能帮助定位资料，不能证明它是唯一出处。

查信不会打开网址、读取附件、写回邮箱或使用活动分析工具。邮件问答不存入对话和长期记忆。服务进程临时保存最近最多 20 个分析任务，完成 10 分钟后的下一次访问会清理过期邮件引用。撤销权限或移除账号会使看板中的服务端引用失效。刷新页面清除已显示的内容。服务端只向回环地址的本地模型提交材料，模型自身日志由运行环境管理。

### 用虚构邮件比较两个模型

独立脚本 [mail_compare.py](../benchmarks/mail_compare.py) 固定七道虚构题，比较给定证据后的生成质量。它只读取源码中的通用系统提示，不读真实邮箱、用户配置或活动记录。评分要点不发给模型。与看板的在线检索和特定问题的格式提示分别测试。

```powershell
python benchmarks/mail_compare.py --output "$env:TEMP\mail-local.jsonl"
# 可选的付费对照。只发送虚构样本至 DeepSeek 官方接口，按提示隐藏输入密钥。
python benchmarks/mail_compare.py --deepseek --output "$env:TEMP\mail-cloud.jsonl"
```

默认使用本机 11434 端口的 qwen3.5:9b。对照组用 deepseek-flash。两边均关闭思考，温度为 0，输出上限 1,400 tokens。结果文件包含逐题输入、答案、耗时和核对要点。再次运行请换一个新文件名。评估时优先区分事实错配、未确认事项和引用错误，每次各跑一次只能用来发现问题。

## 没有经典版 Outlook 时

可以手动导入本地导出文件。只用你有权处理的邮箱。给每个导出来源取单独别名，避免和已绑定的账号混用。

```powershell
python -m focusledger mail import archive "D:\Exports\sent.mbox" --folder sent --preview
python -m focusledger mail import archive "D:\Exports\sent.mbox" --folder sent
python -m focusledger mail import archive "D:\Exports\inbox" --folder inbox
python -m focusledger mail brief archive
```

支持单个 `.eml`、直接包含 `.eml` 的文件夹和传统 `.mbox`。混合导出请省略 `--folder`，方向记为 `unknown`。`--preview` 在内存中检查本批数据，不检查与磁盘现有记录的重复项。导入以邮件头中的 Date 为准，没有时区或头部超长的记录会跳过。mbox 会扫描文件以寻找下一封的分界，不解析正文和附件。已发邮件带回复头只说明有引用信息。

## 本地保存与撤销

- 邮箱元数据位于数据目录的 `mail/metadata.sqlite3`。保留别名、每个账号的随机密钥、存储标识摘要、邮件去重摘要、方向、时间、首次导入时间和导出文件可选的回复头标记。常规 Outlook 统计同步仅提取条目标识、消息类型和收发时间。数据库不存账号显示名、原始邮件地址、主题、正文、附件、密码或登录令牌。
- 这是应用代码对读取范围的约束。经典 Outlook 接口本身权限更广。数据库和报告是敏感本地文件，没有额外的应用层加密。避免将数据目录放进代码仓库、共享盘和公共备份。
- `python -m focusledger mail forget school --yes` 删除本工具中的该别名、绑定和历史计数。原邮箱、Outlook 配置、导出文件和其他备份均保持原状。撤销登录授权需在对应服务商处操作。

## 用已经积累的桌面数据回测

```powershell
python -m focusledger profile-bench
python -m focusledger profile-bench --model qwen3:8b --holdout 14
python -m focusledger profile-bench --help
```

首条命令只跑规则。第二条需要启用本机 Ollama、已经安装所选模型且使用默认回环地址。每个日期有两次独立请求。默认取最后 14 个可测日，样本不足时用 `--holdout 3` 等更小的数字，范围 1 至 365。可用 `--before YYYY-MM-DD` 固定截止日，排除该日及以后。运行结束后打开终端提示的离线 `report.html`。

### 一天怎样变成四道题

1. 以只读方式提取桌面记录，屏蔽窗口标题、路径和手工标签。按采集地自然日将前台程序类别与注意力权重逐秒对齐。同秒冲突或注意力未知的片段不参与计数。跳过多设备混合、前台时区不明确、重叠时间不足 240 分钟或有效加权时间不足 60 分钟的日期。没有记录的日期保持缺失。
2. 每个待预测日期只能看之前 28 个自然日内至少 7 个合格日。前面的测试日结束后可成为后续日期的历史。用四个问题衡量行为预测，分别是高峰时段、主要应用类别、加权时长档和开发工具是否达到 30 分钟。每题一分。时长按取整后的分钟数分档，分界为 180、360 分钟。
3. 对比上一有效日、近七个有效日多数、窗口内多数、同为周末或工作日的多数。可选模型对比逐日标签和预先计算的频数画像。输入只含相对日期、星期、类别及模拟声明。模型每次输出固定 JSON，缺失或无效计错。两组模型输入均不含窗口原文、真实日期、邮件和目标答案。
4. 额外核对近期两个众数，测试模型是否在没有表达偏好时承认未知、在明确表达偏好时听懂肯定与否定，以及是否凭工具使用猜测职业。合成声明仅用于对照。报告内可以自填偏好、项目、遗漏场景，再手动下载标注。个人标注不进入自动评分。

### 怎样判断画像有用

同一批日期比较预测命中率、各类别平均召回、输入长度与逐日胜负。日期共享历史，单人的题数不能当成独立用户数。主要应用常落入“其他”时要先检查分类覆盖。预测到晚上活跃，仍然不知道本人是否喜欢晚间工作或愿意在此时被打扰。

数据目录中每次新建 `benchmarks/footprints-v1/<运行时间>/`。在 `manifest.json` 查提示词、输出约束和快照指纹，`days.json` 查每日汇总，`inputs.json` 查盲测输入，`gold.json` 查标准答案，`trials.json` 查实际输出，`scores.json` 查得分。分享代码或发表结果前请排除这些文件。

下一轮可在同步开始后收集新的测试日。只允许使用预测截止前已导入的邮件聚合，在相同日期比较桌面与桌面加邮件两组，并让本人独立标注当天是否需要提醒。历史导入的邮件不能假装在过去已经被系统看见。桌面行为回测未把邮件加入模型输入。上面的按需查信使用独立的授权和输入。
