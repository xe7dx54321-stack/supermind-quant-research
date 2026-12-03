# 联审 03 统计算法与审计执行修订报告

2026-12-03。分支 codex/joint-review-03 基于 3eb084c05dbd1db44cea8c94015dfdcc26eac07b。原审核基准 fe40fc5 及联审 01 2473b13 保留。阶段 05 为 READY_FOR_REVIEW，阶段 06 为 NOT_STARTED。生产最终样本和策略准入关闭，正式统计回执 OPEN。

| 专项 | 修订与验证边界 |
|---|---|
| J03-001 DSR | 生产诊断计算改用正负尾积分。论文渐近式保留为显式历史参考。非整数延拓和相关试验数都只作为敏感性，无法估计的族维持 INCONCLUSIVE。 |
| J03-002 输入与 PBO | PSR 检查同频逐期 Sharpe、普通峰度及严格正分母。候选缺失/不可估保留完整 ID、实验来源和原因。CSCV 执行登记的并列及零 logit 处理，保留上游暴露，不做分割次数二项推断。 |
| J03-003 HAC 与区块 | 800 次诊断回放逐字节一致。新 2000 次独立诊断复现指挥官结果，2000 次 HAC 拒绝率仍显著高于名义值。三项保持 NUMERIC_ONLY。 |
| J03-004 家族 | SPA/StepM 接受明确逐期净超额均值和经济下界，保持损失方向与完整候选；其他估计量需独立证明。Holm 实际复算完整 p 向量，合成台账为每家族方向固定同一结果。 |
| J03-005 因子 | 有结构化合同的标签按日历版本、真实开收相位、固定持有期和价格复算检查。外部自由文本标签只作未验证诊断。缺失和极值不改变当时分组，覆盖损失单列。 |
| J03-006 财年 | 优先使用已记录字典及版本的显式财年。辅助推导需要供应商快照规则。可用时间用于 PIT、快照用于陈旧判断；缺口不猜测，符号规则显式。S1 保持 OPEN。 |
| J03-007 时序 | 以闭标签区间、数据可用、实际完成时间和冻结时点验证因果顺序。按预登记处理清除及样本不足，CPCV 保持非严格因果。 |
| J03-008 Runner | 能力矩阵与工具配置取严格范围，核查实际依赖、样本数、哈希和日期对齐。历史工具的统计声明降为 INCONCLUSIVE，正确性可独立否决。合成 V1.1 Holm 以实际复算与回执内容匹配。 |
| J03-009 绩效与风险 | 独立核对 Empyrical、Lo、年化口径、三种基准收益定义、权重与 Euler、场景和时点。已归档的原生文件只读重放，结果仍 PENDING_EVIDENCE。 |

[逐项用例与保留缺口](Joint03_问题追踪矩阵.md) · [数值对照](Joint03_独立数值对照报告.md) · [原始失败复现脚本](../tests/fixtures/joint03/baseline_repro.py) · [旧基准日志](../artifacts/validation/joint03/baseline_reproductions.json)

## 兼容和原有验证

原 154 项均保留。T03/T04 的合成输入补足指标、币种、快照映射、决策与新鲜度，原数值和缺失原因仍做断言。T12 显式选择历史论文式，原参考公式和容差未改；新积分使用独立参考并单测。原 Phase04 Runner 正式结构合成测试补足锁定输入摘要及最低样本，仍要求计算成功但审计待补证。J02 合成 Holm 正例用实际全族 p 及独立复算见证重建，小于阈值才有原有正例表现；缺边际 p 的负例保持。历史报告、已有校准结果、V1.0 审计政策与项目状态未改写。

锁定依赖未升级或降级。新增实测覆盖 ARCH、Alphalens 和 Empyrical。全仓 210 项通过，其中新增 56 项。历史原生只读重放的 2 笔成交、24 条账户快照、11.443555 CNY 费用与原结果一致。无远端调用。[全仓结果](../artifacts/validation/joint03/pytest_full.txt) · [专项及回归结果](../artifacts/validation/joint03/pytest_targeted.txt) · [契约和依赖核对](../artifacts/validation/joint03/contracts_and_checks.txt) · [原生本地回放](../artifacts/validation/joint03/native_readonly_replay.json)

## 审核状态与后续事项

| 状态 | 本轮归类 |
|---|---|
| NUMERIC_VERIFIED | 参考数值在对应合成输入和锁定软件下核对通过。 |
| DIAGNOSTIC_ONLY | 高斯积分 DSR、CSCV、因子及风险统计、合成执行与本地原生技术对账限诊断或描述。 |
| APPLICABILITY_PENDING | HAC/IC HAC/Bootstrap 依赖及覆盖、经济主张与真实时点、组合及新推断配置仍需专项校准。 |
| NOT_VERIFIED | S1 真实跨年快照语义和历史复核、官方完整 FactorAnalyse、实际隔离生产签发均尚无独立运行证据。 |
| CONFIRMATORY_APPROVED | 本轮无新增。 |

供应商字段对照以既有字典摘录为线索。公开 help/24 仅取得片段，未确认跨年发布的快照基准，因此合成 FY1/FY2 映射不写成厂商证明。V1.1 执行见证、实际 p 值验真、独立身份签发及形式化资格写入留待生产专项，[统计校准设计](../protocols/Statistical_Calibration_Plan.md)仅为预案。[统一生产回执清单](../protocols/Production_Statistical_Receipt_Implementation_Plan.md)
