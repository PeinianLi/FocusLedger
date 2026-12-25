# FocusLedger 研究参考 · 个人 Agent 如何持续理解用户

> 研究问题：同一件事散落在不同记录里。后来出现一条用户口述，助手能否只更新它支持的那一步，停止过时的提醒，同时保留还未完成的手续？

这份索引按问题组织。标有“源码核对”的两项固定到具体提交，其他工作附论文或项目入口。表中“怎么用”是给 FocusLedger 的实验建议。所有案例均可用公开合成数据或虚构流程演示。

## 先读这五项

| 想解决的问题 | 从哪里开始 | 先做的实验 |
|---|---|---|
| 电脑一直开着，什么值得记？ | [Coco 项目](https://collaborative-agents.github.io/) · [Observer 与执行端](https://github.com/collaborative-agents/coco) · [Deep Personalization](https://arxiv.org/abs/2611.13457) | 把观察、维护用户上下文、决定提醒和真正执行分开。分别记录用户接受、忽略、纠正。 |
| 一件大事包含哪些小事？ | [LifeBench 论文](https://arxiv.org/abs/2603.03781) · [v2 数据](https://huggingface.co/datasets/C1754955896/Lifebenchv2.0) | 隐藏树与 ID，从足迹重建同一事项、同一步骤和父子边。 |
| 邮件之外，用户告诉 AI 的话怎么改变结论？ | [RHELM 项目](https://microsoft.github.io/RHELM/) · [论文](https://arxiv.org/abs/2605.31086) · [代码](https://github.com/microsoft/RHELM) · [数据](https://huggingface.co/datasets/microsoft/RHELM) | 有对话、邮件、文件和随时间变化的资料。选同一事项按时间截断，对比邮件、用户发言、两者合并。需另核是否有可直接采用的父子边或逐时状态标注。 |
| 证据互相矛盾时，何时该说不知道？ | [Selective QA over Conflicting Multi-Source Personal Memory](https://arxiv.org/abs/2605.30087) | 分开测资料没找全与拿齐资料后判错。控制遗漏和错误，画出覆盖率与已答问题准确率的关系。 |
| 已有个人助手如何把这些放进产品？ | [NearSide / Nova](https://github.com/deepnovacore/NovaPersonalAgent) · [架构](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/docs/en/architecture.md) | 先复用“证据、版本、事项卡”的思路，再证明显式子事件的收益。 |

## 01 · LifeBench 2.0 的事件树与数据边界（源码核对）

固定版本 [b4adbe3](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/README.md)。读法按真实生成方向排列。

1. [总流程](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/scripts/run.py#L342-L430) 与 [递归分解](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/src/lifebench/event/draft/event_tree.py#L581-L827) 先把长事件拆成更小的部分，再安排到日程。树边表示某件事是另一件事的一部分，单靠这条边无法推出先后、因果或批准关系。
2. [日程调度和写树](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/src/lifebench/event/draft/scheduler.py#L3289-L3325) 与 [手机字段转换](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/src/lifebench/event/phone_data_gen.py#L684-L699) 指向两条路径。手机记录的 event_id 数组可直接指向叶子，daily_event_id 指向日常发生记录，后者的 atomic_id 才回到树。必须先区分虚拟用户。
3. [冲突题](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/src/lifebench/event/qa_generator/qa_conflict_generator.py#L461-L484) 明确生成短信与 AI 对话说法不一致的情况。[更新题](https://github.com/1754955896/LifeBench/blob/b4adbe3d0afa66efa4ab362e9d67160089f860dd/src/lifebench/event/qa_generator/qa_knowledge_updating_generator.py#L142-L178) 从月度生活轨迹寻找用户状态变化。[官方评测](https://github.com/1754955896/LifeBench_eval) 主要评问答表现，另建重建任务才有父子边和状态更新分数。
4. 公开中文版有 10 个虚拟用户，47,409 条手机记录，3,380 题。实测 2,159 棵树，9,349 个结构叶子，6,192 个有可解析的手机直接引用，259 个同时有短信与 AI 对话。330 个根同时覆盖这两种来源，其中 134 个根下两者没有共同叶子。适合考“同一大事、不同步骤”。九类手机数据里没有独立 email 渠道。
5. 具体复查 [马秀兰数据](https://github.com/1754955896/LifeBench/tree/b4adbe3d0afa66efa4ab362e9d67160089f860dd/life_bench_data/version2/data/maxiulan)。QA 数组从零起第 180 项。短信 487 说 24 日修屋顶，对话 822 里用户将日期更正为 23 日。树中 94-5 是施工，94-6 是验收付款。两条问答证据都缺直接树标签。不能把 23 日施工与 24 日付款当成同一步的日期冲突。

## 02 · NearSide 的画像、记忆和事件（源码核对）

本节对应 [v1.2.0 · 1b2e795](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/README.md) 的默认本地记忆路径。阅读的是静态代码，连接器权限、实际输入和模型输出均会影响结果。

| 层 | 源码入口 | 能证明什么 |
|---|---|---|
| 证据与记忆 | [store.ts](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/memory-substrate/store.ts#L27-L59) | 有来源、观测与记录时间、trust、evidence_refs、entity_refs。条目有版本和 supersedes，区分明确陈述与推断。 |
| 等回复和改状态 | [抽取提示](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/memory-substrate/resource.ts#L41-L75) · [消歧与合并](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/memory-substrate/resource.ts#L829-L875) · [目标校验](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/memory-substrate/resolution.ts#L8-L28) | 等别人答复可归入 owed_to_me，承诺状态有 open、done、dropped。模型选新增、更新或不变。程序校验目标属于候选集且类型一致。新事实和旧承诺若分属不同类型，不能靠这条更新路径直接跨类型结案。 |
| 用户画像 | [批处理与发布](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/source-processing-agent.ts#L232-L295) · [字段定义](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/profile-warmup.ts#L25-L38) · [写作规则](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/model/personal-writer.ts#L63-L66) | 从授权资料提出观察和候选，追加、去重、定期压缩。about、work、interests、keywords 都能引用来源。一次变动不宜升级为长期偏好。 |
| 时间线输入 | [消息池](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/memory-substrate/store.ts#L304-L326) · [主机汇合](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/host.ts#L2895-L2903) | 消息池默认回看 14 天的日历、即时消息、邮件、照片，另处理保留的引用。主机还组合授权的记忆、文件等。聊天里的每句话不保证直接进入时间线。 |
| 归组和卡片 | [组结构与开关](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/model/timeline-groups.ts#L12-L50) · [增量归组](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/model/personal-writer.ts#L201-L228) · [卡片结构](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/timeline-brief.ts#L49-L62) · [修订](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/timeline-brief.ts#L461-L479) | 一组可关联多条引用、多张卡。卡有事实、状态、时间和下一步。prior_id 用于修订旧卡。滚动分块的实验开关是 false，基本归组仍工作。 |
| 主动提醒与权限 | [简报筛选](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/timeline-digest.ts#L42-L64) · [连接与处理授权](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/docs/en/sources-and-connectors.md) | 这条简报路径只挑引用均为消息、仍有效且尚未讲过的卡片。混入 memory: 或 source: 引用会影响入选。连接来源和允许模型处理分开管理。 |
| 容易看错的关系 | [目标与待办](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/personal-agent/life.ts#L19-L22) · [工作区关系](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/memory-ledger/models.ts#L59-L79) · [运行时事件](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/src/core/events.ts#L4-L18) | 待办可连目标，工作区有关系边，运行时有触发、进度和模型完成信号。三者都未规定任意生活事件可以递归包含子事件。 |

可接着读 [画像压缩测试](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/test/profile-compaction-sequence.test.ts)、[时间线增量测试](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/test/timeline-incremental.test.ts)、[记忆合并约束测试](https://github.com/deepnovacore/NovaPersonalAgent/blob/1b2e795e505bd426d8fbc76b3bc13d5f01ceccd7/runtime/test/memory-resolution-contract.test.ts)。这里没有运行真实账号或在线模型。

## 03 · NeurIPS 与事件结构

与“事件树”直接重合的是 MemForest 的术语。这里也保留几种相关方法和评测规范，便于按技术问题回查。会议身份按下列链接标明，未将所有预印本归入 NeurIPS。

| 工作 | 关键区别 | 给 FocusLedger 的启发 |
|---|---|---|
| [MemForest 论文](https://arxiv.org/abs/2609.08273) · [作者仓库标注 NeurIPS 2026](https://github.com/Celina-love-sweet/MemForest) | 按语义与时间分区，在区内建最大生成树，逐步合并高权重边上的冗余记忆。边的语义是关联强度。 | 作为压缩基线。检验旧日期、否认和更正是否被压掉。不能直接把最大生成树边当父子事件标签。 |
| [ContextAgent · NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/f4e5cd2079f5a6cf5176818add841531-Abstract-Conference.html) · [源码](https://github.com/openaiotlab/ContextAgent) | 结合可穿戴传感器和用户背景判断何时介入、调用哪些工具。 | 将“该不该提醒”和“工具选得对不对”分开评。 |
| [MemSim · NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/826aea2253363fe04e8c4991b2a8869e-Abstract-Conference.html) | 模拟个人助手的消息与记忆问答。 | 合成同一申请的批准、反悔、延期等可控分支，避免公开真实邮箱。 |
| [A-Mem · NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/19909c36f51abc4856b4560aff3d36d6-Abstract-Conference.html) | 以能动态链接、更新的记忆笔记组织信息。 | 和平铺检索、事件树比较历史证据被召回的能力。 |
| [G-Memory · NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/136a45cd9b841bf785625709a19c6508-Abstract-Conference.html) | 讨论多 Agent 协作中的分层记忆。 | 区分“多位 Agent 参与”和“同一个人的多个数据来源”。 |
| [NeurIPS 2026 Evaluations & Datasets](https://neurips.cc/Conferences/2026/CallForEvaluationsDatasets) · [评审指南](https://neurips.cc/Conferences/2026/EvaluationsDatasetsReviewerGuidelines) | 对评测本身、适用范围和失败模式提出研究问题。 | 报告时间捷径、标注噪声、可观察范围和失败案例，说明哪些结论不能外推。 |

## 04 · 资料组织与评测对照

| 方向 | 参考 | 能借什么 |
|---|---|---|
| 事件层次 | [HiEve](https://aclanthology.org/L14-1020/) · [MAVEN-ERE](https://github.com/THU-KEG/MAVEN-ERE) | 分开标注同一事件、子事件、时间和因果关系。新闻领域的标注方法可借鉴，个人数据需要另标。 |
| 事件与用户长期特征 | [HiMem](https://arxiv.org/abs/2601.06377) · [ES-Mem](https://arxiv.org/abs/2601.07582) | 区分事件分段、经历记忆和稳定知识。保留每次更新的依据。 |
| 变化与有效期 | [Zep 论文](https://arxiv.org/abs/2501.13956) · [Graphiti](https://github.com/getzep/graphiti) | 同时记录事实何时成立、系统何时得知。后来获知的消息不得泄漏到更早的回放。 |
| 长对话基线 | [LoCoMo](https://arxiv.org/abs/2402.17753) · [LongMemEval](https://arxiv.org/abs/2410.10813) | 在单信源上测跨会话、时间推理、更正和拒答，避免将上下文长度混同于多源能力。 |
| 多模态与个人指代 | [ATM-Bench / According to Me](https://arxiv.org/abs/2603.01990) | 长期邮件、图像和视频里“那个人”“上次的事”如何定位，哪些证据才足够。 |
| 何时开口 | [ProAgentBench](https://arxiv.org/abs/2602.04482) · [π-Bench](https://arxiv.org/abs/2605.14678) | 前者区分介入时机与建议内容，后者关注跨任务隐藏意图，补充只评问答的盲区。 |
| 个性化方法 | [Coco 评测与方法库](https://github.com/NVlabs/deep-personalization) | 固定模型和输入，依次比较无画像、显式画像、提示词迭代，再考虑微调。 |

## 05 · 工程项目索引

下列链接用于继续读实现，功能描述按各项目公开说明整理。未做统一实机测评，不据此推断隐私或安全保证。

- **设备感知**　[Screenpipe](https://github.com/screenpipe/screenpipe) 的本地活动历史、[Sentient OS](https://github.com/Sentient-OS-Labs/sentient-os) 的本机上下文与建议。先测只保留标题或摘要会丢失哪些必要信息。
- **跨设备**　[nanoMuse](https://github.com/nano-muse/nanoMuse) 和 [Sentient](https://github.com/existence-master/Sentient) 可对照设备协作与长任务。Sentient 和上面的 Sentient OS 是两个仓库。
- **工具与运行时**　[OpenClaw](https://github.com/openclaw/openclaw) 的多渠道入口、[Hermes Agent](https://github.com/NousResearch/hermes-agent) 的技能积累、[OpenFuse](https://github.com/CopilotKit/openfuse) 的交互与操作确认。
- **权限边界**　[NanoClaw](https://github.com/nanocoai/nanoclaw) 的容器隔离与 [IronClaw](https://github.com/nearai/ironclaw) 的工具运行边界。阅读权限、供模型处理的权限、对外发送权限分别检查。

## 06 · 放回 FocusLedger

建议使用 [现有检索评测](../focusledger/services/bench_retrieval.py)、[用户模型评测](../focusledger/services/profile_bench.py) 的实验思路。证据分别来自 [邮件读取](../focusledger/services/mail_reader.py) 与 [用户发言](../focusledger/services/conversations.py)，结合 [记忆整理](../focusledger/services/memory_curator.py) 和 [主动提示](../focusledger/services/proactive.py) 核对边界。这是落地建议，尚未改动这些模块。

**控制案例**　邮件说一个申请需要导师答复和教务批准。用户后来告诉助手“导师私下已经同意”。正确判断可以同时包括以下三项。

- 导师意见为“用户明确转述已同意”，不再催问导师是否同意。
- 邮件渠道是否收到书面回复仍未知。如果制度要求书面材料，继续核实缺件。
- 教务批准仍未知。不能把局部完成扩展成整件事办完，也不能未经授权发信。

**实验顺序**　固定同一用户、模型、预算、可见时刻和问题。先比邮件单独、对话单独、两者合并，再删关键句、插入不相关同名项目、补后续撤回。接着在同样的输入上比较平铺检索、可修订事项卡和带证据的子事件树。分别统计关联错误、状态错误、误结案、过时催促、漏掉下一步和多问的轮数。只有最后一组比较能回答“显式的树有没有带来额外价值”。

## 07 · 多信源回测数据补充

- [RHELM 固定版本](https://huggingface.co/datasets/microsoft/RHELM/tree/d0e8e0cc7be6b7042819175ddef550d217c7c5a9) 的 625 个邮件文件包含 1,182 条摘要。逐题检查后，87 道引用邮件的题只列了邮件证据。可用 [改期邮件](https://huggingface.co/datasets/microsoft/RHELM/blob/d0e8e0cc7be6b7042819175ddef550d217c7c5a9/emails/David_R._Ellis/44_email_2024_05_30.txt) 和 [同日第 8 轮用户发言](https://huggingface.co/datasets/microsoft/RHELM/blob/d0e8e0cc7be6b7042819175ddef550d217c7c5a9/conversations/David_R._Ellis/conversation_2024_05_30.json) 构造“已提出改期、双方同意、新时间尚未知”的分步问题。邮件只有日期，不能推出同日顺序。
- [冲突记忆基准数据](https://huggingface.co/datasets/ytc1997/multisource-membench) · [下载及校验脚本](https://github.com/TianchengY/multisource-membench/blob/main/data/fetch_benchmark.py)。结构化自报、计划、日志和画像可用来测证据缺失或相互冲突时的决策。仓库附真实事件表，评分时单独保管，禁止直接送入模型。
- [ProAgentBench 数据卡](https://huggingface.co/datasets/qv9n2xk7m1z8pt4/ProAgentBench) 附事件与截图，可用于比较主动介入时机。用户曾打开模型不等于那个时刻应该弹窗。对应 [本地双屏采集说明](SCREENSHOTS_ZH.md)。
