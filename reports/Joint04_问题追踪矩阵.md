# 联审 04 问题追踪矩阵

本表对应基准 942e6c611a03a18de123241f4e3280380d7ef3bd 上的原始复现，以及补充指令认可的自主研究范围。专项测试使用合成数据。

| 编号 | 修订及所在入口 | 验收对应 | 状态及证据 |
|---|---|---|---|
| J04-001 | register、research_decision_facts、resume_research，读取真实结果摘要与账本额度，原子记录 STOP 和分支 REJECT | P01 虚假预算。P02 未知与预占。P03 停止及恢复。P04 结算、归档、冻结与结项。P05 分支局部拒绝。P06 缺失或错误结果。P07 零候选结项 | 本地通过。资金调整不自动恢复。精确匹配的停止任务禁止改名重开。跨任务语义同源判定待专项 |
| J04-002 | check_experiment、check_followup、verify_retry_repair、reserve。绑定技术失败、修复证据、确定性输入及实际尝试 | Q01 成功后伪装重试。Q02 有核对依据的技术修复。Q03 配置变化。Q04 复现。Q05 三候选批次。Q06 未知不重派。Q07 失败留痕。Q08 改名仍留搜索账 | 本地通过。非实质代码变更由独立身份核查，未知台账外搜索保持 INCONCLUSIVE |
| J04-003 | record_experiment_outcome、experiment_execution_facts、结果契约及冻结谱系 | R01 虚构调用。R02 错误用量。R03 费用与币种。R04 未知并保留预占。R05 共享计量。R06 成功同时 NOT_SUPPORTED。R07 保留负面判断 | 本地通过。历史不一致记录原样保留，导出标明事实待核 |
| J04-004 | freeze、research_snapshot、audit_package、bind_research_objectives，分开提供冻结、本任务持续搜索和独立家族 | S01 对象及 V1.1 目标。S02 失败、反馈和预算。S03 后续试验。S04 独立任务。S05 组合及组件。S06 缺口。S07 角色及保留数据隔离 | 本地通过。旧冻结可无权威谱系，视图标记 UNAVAILABLE。跨任务搜索合并和正式资格动态联动待专项 |
| 补充指令 | V1.1 探索契约、自由动作与混合因子、任务及样本控制、简化批量登记 | 开放型合成探索、原子登记、越权样本拒绝及显式限制回归 | 本地通过。动态执行方案已交付，真实执行只在阶段 06 专项实施 |

[原始失败复现](evidence/joint04/baseline_reproduction.txt) · [专项测试](../tests/unit/test_joint04_research_control.py) · [约束分类](Joint04_研究约束分类表.md) · [动态执行设计](../protocols/Dynamic_Research_Execution_Plan.md)
