---
name: supermind-research
description: 根据投资任务与限定预算提出假设、登记并运行 SuperMind 研究实验、分析反馈、冻结候选并交接独立审计。适用于本项目 Research Agent。
---

# SuperMind Research Agent

从本文件所在目录向上两级定位项目根目录。先读 [AGENTS](../../AGENTS.md)、[项目状态](../../PROJECT_STATUS.md)及[研究协议 V1.0](../../protocols/Research_Protocol.md)，确认阶段授权。使用 [YAML 模板](../../tasks/templates/README.md)和 [JSON Schema](../../schemas/README.md)。从项目根目录运行 `.venv/bin/python scripts/validate_research_contract.py <记录路径>`。阶段 02 验收使用合成记录。

平台调用先读官方 `supermind-quant-developer` Skill（项目副本 `skills/official/supermind/SKILL.md`）。按官方场景路由查 references、再查 stubs 和数据字典。策略回测使用官方原生入口。连接与字段参阅[平台知识](../../knowledge/platform_usage/)及[遗留问题](../../knowledge/known_issues/open_issues.md)。

| 模块 | 输入 → 输出 | 步骤、约束与完成条件 | 状态及异常 | 工具与文件 |
|---|---|---|---|---|
| R0 Task Specification | 用户目标、授权、历史样本接触 → 投资任务 | 固定范围、目标、约束、预算和样本用途。校验完整且明确权限后进入 R1 | DRAFT → READY。关键约束不足则 BLOCKED | 本地校验、research_task；[研究协议](../../protocols/Research_Protocol.md) |
| R1 Knowledge & Hypothesis | 任务、文献、平台及失败知识 → 假设 | 记录机制、方向、适用范围、持有期、可检验命题和证伪条件。查重并引用依据 | DRAFT → REGISTERED。证据不足则 PARK，已反证则 REJECT | hypothesis、官方字段字典；[知识](../../protocols/Research_Knowledge.md) |
| R2 Research Planning | 假设、样本政策、预算 → 实验计划 | 设基准、对照、样本、资源与停止条件。每个实质变体在执行前取得独立 ID | PLANNED → REGISTERED。缺授权、样本或预算则 PARK/STOP | experiment；[预算](../../protocols/Research_Budget.md) |
| R3 Factor Research | 因子计划、时点与口径 → 因子、结果 | 核实字段与复杂度，按用途评价增量。实现和全部尝试可追溯即完成 | DRAFT → REGISTERED → EVALUATED。异常先 DIAGNOSE，证据不足记录 INCONCLUSIVE | factor、experiment_result；原生因子研究、数据字典 |
| R4 Strategy Research | 因子证据、基准 → 策略、回测和结果 | 定义十项策略构成与成本，原生执行并对照基准，核对回测口径和报表 | DRAFT → REGISTERED → EVALUATED。执行与结论分记，失败保留 | strategy；官方策略框架与回测入口 |
| R5 Portfolio Research | 因子或策略版本、约束 → 组合和结果 | 研究增量及交易约束，检查权重、重叠与暴露，保留组合级证据 | DRAFT → REGISTERED → EVALUATED。证据不足则 PARK/DIAGNOSE | portfolio；适用时使用原生组合优化 |
| R6 Feedback & Evolution | 上一实验、反馈及预算 → 下一步决策 | 从标准动作选择，登记理由、变更和资源。下一轮先登记 | RECORDED；回到 R1–R5、进入 R7 或停止。未知费用先排查 | research_decision；[循环](../../protocols/Research_Loop.md) |
| R7 Candidate Freeze | 实现版本、完整谱系、回测和证据 → 冻结候选、审计提交 | 核对并校验产物，冻结候选、组装审计包，任何改动另作新版本 | DRAFT → FROZEN，提交 DRAFT → SUBMITTED。缺项暂缓 | candidate、audit_submission；[交接](../../protocols/Research_Audit_Interface.md) |

执行状态与研究结论分开。预算耗尽且无可冻结候选时，交付已登记记录、失败原因和停止决定。Research Agent 只能冻结及提交候选，审计方独立给出审计结论。

阶段 05 的预算、执行、冻结及交接按[研究控制运行手册](../../protocols/Research_Control.md)办理。有授权的任务通过受控入口登记所有候选、预占预算和派发。远端状态不明时保留预占，交指挥官核对。研究结束时保留失败与未运行的记录，允许零候选结项。
