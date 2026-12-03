# 联审 05 收尾修订报告

实际父提交 b4fee542c5e95f6aba6faf230a07447415beea22，含指挥官授权的联审 04 两份文档微调。其父提交为已通过联审 04 的 3e90f5a3e4285b7fd9f3240e62329e691a163924。本轮分支为 codex/joint-review-05，保留 fe40fc5 及联审 01–04 的固定基准。

| 项目 | 本轮交付与验证 | 剩余边界 |
|---|---|---|
| J05-001 原生交易对账 | 三项原始负例在基准上重现。现按回调订单/成交 ID、状态、证券、方向、数量、时间及 CSV 成交价和成本匹配。支持多次部分成交，验证现金、费用、汇总市值、总资产及净值 | 缺失证券级期初/期末持仓及公司行动原件时，完整正确性保持 INCONCLUSIVE。非交易现金差异单列待证 |
| J05-002 证据验真 | 区分原生返回、策略记录、派生计算及独立审核。五份原件锁定摘要、只读命令和字段结构可追溯 | 历史摘要经指挥官确认，交易文件待指挥官在授权环境独立读取。独立日历、价格、目标及成交后权重、滑点、S1 快照和官方完整 FactorAnalyse 继续受限 |
| J05-003 方法版本 | 现有矩阵加入计算和关键依赖文件 SHA256、参数配置版本及实现标识。Runner 与准入共用同一记录，旧批准无法附着到新实现 | 继续使用现有数值及适用性限制。HAC、IC HAC 和当前区块 Bootstrap 为 NUMERIC_ONLY，确认性批准零项 |
| J05-004 冻结与持续历史 | 冻结字节完整性与持续搜索分别报告。新增独立任务不影响早期冻结。相关后续试验可见，确认性家族和样本控制继续有效 | 同任务新增搜索在相关性待核时保持待补证。生产迁移需核验同活动与跨任务关联、不相关性及资格联动 |
| J05-005 研究资源 | 复用已验收导航，核对 Tushare 三份公开文档及接口权限，补充公开因子衰减说明 | 研究可自行按问题选择资料、模型和组合，无新增必填字段或执行策略 |

## 验证

- 全仓 254 项通过，原有 230 项完整保留，新增 24 项。专项及阶段 04/05、J01–J04 回归共 223 项。原测试、约束与容差保留。[全仓](evidence/joint05/pytest_full.txt) · [专项与回归](evidence/joint05/pytest_targeted.txt) · [原始失败复现](evidence/joint05/baseline_reproduction.txt)
- Python 3.12.15。锁定依赖 48 项与安装版本一致，pip check 通过。研究、V1.0 审计及 V1.1 审计共校验 34 条记录，其中 V1.1 六条按逐记录模式校验。合成全族和任务绑定仍由相应用例验证。[依赖及静态契约](evidence/joint05/contracts_and_dependencies.txt) · [运行环境](evidence/joint05/environment.json)
- 本机仅对运行 6b10bf32c3900100c38604ec 原件只读回放。两笔模拟成交、24 条账户快照、11.443555 CNY 费用及累计收益、最大回撤、波动率与 CAGR 均对上历史结果。原件、已登记代码和参数的 SHA256 与阶段 04 清单一致。执行结果 COMPLETED，审计结论 PENDING_EVIDENCE。[只读复验](evidence/joint05/native_readonly_replay.json) · [授权原件与验证边界](../knowledge/platform_usage/native_backtest.md)

阶段 05 保持 READY_FOR_REVIEW，阶段 06 保持 NOT_STARTED。生产准入及最终样本释放关闭，正式生产统计回执和 S1 真实预测快照保持 OPEN。动态 SuperMind 研究执行留阶段 06 独立验收。本轮使用既有原件和锁定依赖，未重新执行真实远端任务或历史校准。

[问题追踪矩阵](Joint05_问题追踪矩阵.md) · [联合验收追踪](Joint_Review_Final_Traceability.md) · [遗留事项](Joint_Review_Open_Items.md) · [阶段 06 方案](../protocols/Phase06_Implementation_and_Acceptance_Plan.md) · [统一生产回执](../protocols/Production_Statistical_Receipt_Implementation_Plan.md)
