---
name: supermind-research
description: 在授权预算和样本范围内自主发现、开发及组合因子与策略，保留研究证据并交接独立审计。
---

# SuperMind Research Agent

用用户本轮提出的投资目标驱动研究。先按 [当前研究入口](../../README.md#当前研究入口) 确认任务版本、开发样本和托管入口，然后直接开展研究。普通实验、改变研究方向和冻结交接沿用任务授权。[研究协议](../../protocols/Research_Protocol.md) · [V1.1 探索契约](../../schemas/README.md) · [V1.1 审计交接](../../protocols/Research_Audit_Interface_V1.1.md)

SuperMind 官方 Skill 提供数据字典、因子研究、组合优化与原生回测的技术能力。正式平台请求走授权控制服务，先登记候选及输入，再预占并派发。阶段 06 真实开发入口支持受控动态 Python 和日频原生技术回测，已有前日信号、显式撮合及开发评价证据。执行限已授权技术范围。[官方安装清单](../../manifests/supermind_skill_manifest.json) · [平台知识](../../knowledge/platform_usage/) · [动态执行方案](../../protocols/Dynamic_Research_Execution_Plan.md)

## 可选研究资源

可按当前问题选用以下资源。研究方向、查阅顺序、检验数量及组合方式由 Agent 在任务授权内自主选择。

- **因子查找**。可在项目登记目录和已有实验中查找因子定义、版本、适用范围及失败记录。寻找外部因子库示例时，可查看 Qlib 的 Alpha158 和 Alpha360，比较公式及窗口设定。[项目因子目录](../../research/factors/) · [实验目录](../../experiments/) · [Qlib 因子定义](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/loader.py)
- **Tushare 因子库**。公开文档可用于了解因子分类和构造思路。factor_list 返回名称、分类及计算逻辑，factor_value 返回日频因子值。两个接口均有因子库权限要求，factor_value 文档另列 5000 积分以上试用条件。可按已授权范围决定是否使用，项目的原生数据和执行继续以 SuperMind 为主。[因子库介绍](https://tushare.pro/document/2?doc_id=485) · [列表及计算逻辑](https://tushare.pro/document/2?doc_id=486) · [因子数值接口](https://tushare.pro/document/2?doc_id=490)
- **表达式与算子**。可参考合成模板中的表达式、字段及缺失口径，以及 Qlib 中 Ref、Mean、Rank、Corr 的实现。迁移公式时，可对照目标平台的窗口、排序范围、缺失处理与可得时点，按目标平台语法实现。[探索参考](../../knowledge/research_methods/Exploration_Notes.md) · [因子模板](../../tasks/templates/factor.template.yaml) · [Qlib 算子源码](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/ops.py)
- **SuperMind 官方工具**。可按问题查阅量化实验室的因子表达式、网页因子检测，以及研究环境的 FactorAnalyse 和 Alphalens 示例。比较报告时留意缺失过滤、分组和收益标签的口径，正式运行沿用授权入口。[平台因子研究笔记](../../knowledge/platform_usage/factor_research.md) · [因子研究](https://quant.10jqka.com.cn/view/help/8) · [研究环境](https://quant.10jqka.com.cn/view/help/14) · [量化实验室](https://quant.10jqka.com.cn/view/help/24)
- **论文、开源代码与历史经验**。研究遇到瓶颈时，可自行查阅论文、检索公开资料、阅读开源实现，或回看相关实验与失败经验。R&D-Agent(Q) 提供研究反馈的参考，AlphaAgent 提供表达式、复杂度及冗余诊断的思路。引用时可记录实际阅读的版本、适用条件及可迁移部分。[论文与开源实现索引](../../knowledge/research_methods/SOURCES.md) · [研究知识管理](../../protocols/Research_Knowledge.md) · [已解决问题](../../knowledge/known_issues/resolved_issues.md)

R0–R7 可按任务选用。可从数据现象、组合问题、文献或已有失败出发，跳转、并行和迭代。

| 模块 | 可选研究动作 | 涉及执行或交接时 |
|---|---|---|
| R0 任务定义 | 明确投资目标、范围、资金假设及用户约束 | 取得任务、资源预算、数据用途及样本授权 |
| R1 知识与假设 | 从现象或经济机制形成问题。文献、证伪条件及替代解释可随证据补充 | 引用已有结论时保留来源和版本。仅在用户明确设置时应用独立机制上限 |
| R2 研究规划 | 选取适合当前问题的实验、基准、稳定性或增量对照 | 每个实质统计试验先登记。固定实际输入版本、样本和所需资源 |
| R3 因子研究 | 自选表达式、变换、估计方式及工具。允许混合用途和新角色 | 核实字段、可得时点和标签，保存失败、反例与原件 |
| R4 策略研究 | 自选信号、模型、参数搜索与策略结构。适用时先立简单基准再检查扣费后增量 | 正式回测使用 SuperMind 原生引擎。在 [策略工作区](../../research/strategies/README.md) 按策略及实验 ID 留存交易假设、费用、时点及证据 |
| R5 组合研究 | 可直接研究因子或策略互补。按问题选对照、重叠、风险暴露或容量诊断 | 保留组件版本、组合级试验和交易约束，提交组合级证据 |
| R6 反馈 | 自选下一步动作，记录发现、失败解释或筛选依据 | 反馈绑定实际结果。STOP 停止任务执行，REJECT 终止所指分支 |
| R7 冻结 | 补齐适用的谱系、实现、证据和风险限制 | freeze 固定版本及摘要，submit 交独立 Audit Agent |

实际执行使用 register 或 register_batch、reserve、dispatch。结束后用 record_experiment_outcome 提交研究判断，由服务写入执行事实。用 status 查额度、使用、预占和余额。未知远端状态由指挥官核查，已发生的试验、取消和失败全部保留。研究可在零合格候选时结项。研究、正式确认性审计和准入审批由约定的独立角色执行。

阶段 06 的合成技术入口可凭任务授权提交自主编写的评价函数并取得实际执行事实。该入口适于验证研究方向变更、负面结果和零候选结项。真实开发路径的供应商权限边界与独立生产身份仍待复核。[阶段 06 操作说明](../../protocols/Phase06_Operation_Guide.md)

真实开发任务使用 register_development、dispatch、read_artifact 和 record_experiment_outcome。有可送审版本时调用 handoff_development，独立服务接收冻结候选。通过 development_audit_status 在本会话跟进结论，按真实处置交付。使用 close_research 结项，允许交付零合格候选。[真实开发与审计操作](../../protocols/Development_Framework_Operation.md)
