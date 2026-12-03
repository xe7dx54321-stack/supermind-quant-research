# 联审 05 问题追踪矩阵

| 编号与验收项 | 代码或文档 | 本地证据及边界 |
|---|---|---|
| J05-001 T01、T02、T08、T09 | evidence.native_evidence、native_reconciliation.reconcile_orders | 正常单笔、多次部分成交及乱序 CSV 匹配，重复 ID 或孤立成交拒绝，撤销前合法部分成交保留 |
| J05-001 T03–T07、T10 | reconcile_orders、match_exports | 买卖反向、证券不同、累计失配、已成缺记录、超量、倒退及拒单成交的明确异常。未知和未完有独立状态 |
| J05-001 T11、T12 | reconcile_account、Runner 的原件核对 | 现金、费用、资产、净值冲突检查。可解释性不足的非交易现金变化以及缺原件不能形成完整 PASS |
| J05-001/J05-002 原件只读复验 | prepare_phase04_native_request.py 的 verify-original、平台原生清单 | 对照五份固定摘要，原两笔成交、24 条账户快照、11.443555 CNY 及净值绩效一致。指挥官直接验真仍 OPEN |
| J05-002 供应商能力 | 平台原生验真清单 | 区分原生字段、策略选择打印字段、当地派生、独立验证和缺证。S1 OPEN。完整官方 FactorAnalyse NOT_VERIFIED |
| J05-003 U01–U05 与 J03-R01 | method_capabilities_v1.json、Runner、admission | 校验算法字节、依赖、参数版本和审批身份。代码改动或沿用旧批准被阻断，未获准方法依额度和用途约束，原始版本可回溯 |
| J05-004 V01、V04、V06 | verify_freeze、admission_history、J01 撤销与暴露控制 | 字节篡改拒绝，实质变更要求新版本，样本接触不被更名消除 |
| J05-004 V02、V03、V05 | admission_history、audit_package、V1.1 交接 | 独立任务不影响原候选。同任务后来搜索报告独立待审，保留其不利结果。跨任务关联及同任务无关性确认留生产迁移，缺证无法宣布选择偏差已控制 |
| J05-005 主动学习与公开因子 | Research Skill、Exploration_Notes | 核对三份 Tushare 公开文档的接口、用途和权限，核对 McLean & Pontiff 摘要。延续已验收导航，无新增流程限制 |

[基准复现](evidence/joint05/baseline_reproduction.txt) · [本轮用例](../tests/unit/test_joint05_closeout.py) · [阶段 04 只读复验](evidence/joint05/native_readonly_replay.json) · [原生证据权威来源](../knowledge/platform_usage/native_backtest.md)
