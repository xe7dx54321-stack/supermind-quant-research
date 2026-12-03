# 联审 03 问题追踪矩阵

执行证据见[专项及历史回归](../artifacts/validation/joint03/pytest_targeted.txt)和[全仓测试](../artifacts/validation/joint03/pytest_full.txt)。

| 缺陷与用例 | 主要实现 | 对照及当前边界 |
|---|---|---|
| J03-001 G01–G04 | selection.expected_max_sharpe | 一次为零，近 1 非负；2、3、10、100 及分数次数独立密度积分。版本与限制完整输出。 |
| J03-001 G05–G07 | selection.sharpe_selection、T12 | 不可估候选保留，非法次数阻断，经济门槛保持，渐近参考值原样。 |
| J03-002 H01–H05 | selection.psr_from_moments、sharpe_selection | NormalDist、峰度/方差/频率负例，缺失及常数候选原因保留。 |
| J03-002 H06–H08 | selection.cscv | 六种独立枚举、并列、logit=0、无效候选与搜索暴露。仅诊断。 |
| J03-003 I01–I03 | 独立校准脚本和两个回放 JSON | 原 800 次完全一致，新 2000 次精确复现拒绝次数；原不利输出均保留。 |
| J03-003 I04–I06 | 能力矩阵、Runner、V1.1 合成判定 | 诊断限制不能支持 PASS/FAIL，有利组合不能生成确认性批准。 |
| J03-004 J01–J05 | resampling.family_comparison | ARCH 实际损失方向、实际经济界值、零效应与强效应、所有无效、相关与重复列。 |
| J03-004 J06–J10 | audit/holm_family.py、confirmation_registry | Statsmodels 完整调整、拒绝集合、冲突及缺失拒绝；真实边际 p 验真 OPEN。 |
| J03-005 K01–K09 | factors.verify_forward_labels、forward_prices、evaluate_factor | 明确开收和实际持有期，数月跨度及错价格拒绝，缺失不重分组，实际 Alphalens 回归。 |
| J03-006 L01–L08 | factors.earnings_revision | 快照/发布分离，未知/不同财年、负/近零、陈旧、不可用及字典记录用合成例覆盖；S1 OPEN。 |
| J03-007 M01–M08 | temporal.validate_walk_forward、purge_and_embargo | 训练/选择跨界、停时、数据可用、闭区间、未来训练及样本不足。 |
| J03-008 N01–N04、N08–N13 | runner、HAC 适配和保守审阅路径 | 矩阵优先、字节摘要、运行时版本、样本要求、日期和执行错误负例，正确性仍可否决，生产闭环关闭。 |
| J03-008 N05–N07 | V1.1 样本绑定、实际 Holm 和 SPA 工具证据 | 仅开发样本或缺实际回执均不通过，Holm 非拒绝、SPA 经济下限不满足时外部 PASS 不生效。尚无生产见证。 |
| J03-009 O01–O10 | performance、temporal.robustness、原生回放 | 手算 NAV、年化及收益定义、Lo 与零方差、配权及风险贡献、场景和时点。诊断不代替确认性推断。 |
