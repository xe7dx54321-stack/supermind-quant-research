# SuperMind 真实开发研究与独立审计框架交付

用户确认交付目标为 Agent 能在规则内自主使用 SuperMind 做研究、将候选移交独立审计、并取得结构化结论。框架依实际流程、权限负例及可复核证据验收，研究盈利不作为交付条件。实施代码基准为 `17c1f31817edbdd45fdb3160212e3dcf5e238f61`，容器内所用研究交接、审计及服务模块逐份与本地 SHA256 对上。验收使用官方 Linux x86_64 客户端、已锁定 Python 依赖与三个独立 Unix socket 角色。凭据由 broker 私有进程临时持有。

| 顺序 | 要验证的能力 | 实际结果 |
|---|---|---|
| 1. 真实研究结项与冻结 | 登记实际代码、派发、读取原件、提交判断，冻结提交或零候选结项 | 独立研究 UID 4200 完成真实校正后的原生运行 `6b1219e13e75fea933586930`，冻结 `cand-framework-native`、提交审计并结项。第二项真实开发任务读取供应商日历，登记结果，以零候选结项 |
| 2. 独立审计 | 锁定与冻结版本绑定的计划，从 broker 读取原件，输出 A0–A8 和三维结论 | 审计 UID 4300 对九份冻结文件执行验证，复核 79 条估值和两笔模拟成交，形成结构化报告并关闭审计。候选判为 `PENDING_EVIDENCE` |
| 3. 新会话接手与权限反例 | 从项目规则和 CLI 自行继续，并验证角色与证据隔离 | 新研究会话自行选择授权历史日期覆盖诊断，实际取得 78 个有效且对齐的日期，登记结果并零候选结项。新审计会话复核同一冻结交接。研究与审计身份分别验证无法直读 broker 台账及凭据进程，角色越权、访问封存合成标记、最终样本释放及正式准入尝试均遭拒 |

[真实冻结交接](evidence/phase06_framework/native_handoff.json) · [零候选结项](evidence/phase06_framework/zero_candidate_close.json) · [独立角色报告](evidence/phase06_framework/independent_role_report.json) · [研究接手](evidence/phase06_framework/research_takeover.md) · [权限负例](evidence/phase06_framework/role_isolation.json) · [核验的原件备份摘要](evidence/phase06_framework/custody_checkpoints.json)

## 独立复核发现并修复的缺陷

首轮 `6b1216566871f5d4b4f44d53` 的技术任务声明和原生参数采用不同模拟本金。早期独立角色报告没有识别这一点。独立接手审计复核发现该矛盾，按授权资料给出适配性 FAIL，并保留原运行与原报告。修复后，broker 在派发前拒绝本金与授权不符的配置，审计用冻结参数和任务本金再核对。校正后新任务的声明、原生参数和初始资本均为 100,000 CNY，已重跑并复核交接；现有证据范围下其正式适配性仍为 INCONCLUSIVE。[原首次交接](evidence/phase06_framework/first_run_handoff.json) · [原首次报告](evidence/phase06_framework/first_run_audit_report.json) · [独立接手核验](evidence/phase06_framework/audit_takeover.md)

## 三维结论与边界

- **CORRECTNESS — INCONCLUSIVE。** A0 冻结及本任务谱系完整性通过。原生报告、净值及交易记录通过已执行的日期、标的、费用算术与净值核对。独立时点和订单证据要求仍应按具体候选补齐。
- **VALIDITY — INCONCLUSIVE。** 本次固定样例只验证流程。已有确认性方法限制继续生效。真实开发证据不升级为最终样本结论。
- **SUITABILITY — INCONCLUSIVE。** 本次任务只验证原生技术，缺少投资任务的结构化目标证据。核对交易越界和硬约束必须使用实际适用资料。

新增的原生对账负例使用明确矛盾的模拟交易成本，独立审计将该候选拒绝；证据不足的有效技术样例留在待补证。后台状态未明的尝试不可登记成功。阶段 06 的已批准真实开发框架已交付并完成接管验证。生产审批、最终样本释放、独立正式统计签发和任意远端 Python 搜索范围验证继续按已有专项处理。阶段 07 尚未启动。

全仓 **290 项回归通过**。标准入口和角色操作见运行说明。 [测试记录](evidence/phase06_framework/pytest_full.txt) · [框架操作说明](../protocols/Development_Framework_Operation.md)
