# 因子验证与可交易标签

## 来源与阅读范围

Harvey–Liu–Zhu 的因子族证据、SuperMind 因子检测和 FactorAnalyse 示例、Alphalens Reloaded 的 utils.py 及 performance.py 入口。[因子实践](https://quant.10jqka.com.cn/view/help/8) · [研究环境](https://quant.10jqka.com.cn/view/help/14) · [Alphalens Reloaded](https://github.com/stefan-jansen/alphalens-reloaded) · [因子统计论文](https://www.nber.org/papers/w20592)

## 解决的问题

按 Alpha、Timing、Risk、Eligibility、Weighting 的不同功能检验增量，避免把相关性或数据可取误判成可交易收益。

## 假设或估计量

Alpha 可预注册逐期截面 Rank IC 均值、分组单调性或净收益增量，检验目标是超过指定有意义效应。择时看风险状态轮换效果，资格因子看过滤覆盖与假阳性，风险/加权看风险约束改善与成本变化。

## 数据输入

历史可见因子、行业/市值等控制、当时证券池、去极值/缺失记录、观察/委托/可成交/收益起止、逐期基准和成本。S1 跨年对同目标财年，保存近零分母及极值处理，未修复历史指标只作背景。

## 适用条件

以实际可成交价格开始计算标签，并保持日历/时区、复权和退市对齐。缺失标的、暂停交易、现金与持有重叠按预定口径检视。分层比较时控制事前可知的行业及暴露。

## 最低样本如何确定

同一时期的证券数解决截面估计精度，逐期 IC 依赖决定推断有效样本。根据覆盖、持有期、最小效应和方案功效设置，检查低流动性和跨 regime 的有效交易。

## 输出与解读

样本覆盖、暴露、IC/分组估计及依赖稳健区间、价格标签端点、扣费增量及可成交性。分组毛利结果不能替代真实费用和可交易性。

## 局限和误用

Alphalens Reloaded 的高层 get_clean_factor_and_forward_returns 默认 filter_zscore=20。底层用未来收益全段均值/标准差筛选会泄漏信息，确认性调用显式传 None，并核对底层价格 ffill 语义不把无成交日当已成交。平台网页、官方模板与自编统计的收益标签、切分和分组未对齐前不可混用。

## 开源实现

SuperMind 原生因子检测和官方模板取证，Alphalens Reloaded 显式停用未来收益过滤，独立核对对齐，statsmodels HAC/ARCH 对逐期统计量做依赖修正。

## 建议测试用例

跨日收盘后观测、交易暂停、近零分母、跨年目标财年错位、注入极端未来收益、两评估入口分别显式 None，以及分位覆盖漂移。

## 本项目规则

A3 需要功能与效果匹配、时点与覆盖可复核。确认未来信息时 CORRECTNESS FAIL，缺失边界证据时 INCONCLUSIVE。审计方不修改待审因子。

## 阶段 04 实测

同目标财年比较及分母保护通过合成负例。原生字段 roc 的小样本接口取得 12 个非缺失值。原始官方 FactorAnalyse 的 get_clean_factor_data 未证明其过滤及成交口径，完整流程仍为 NOT_VERIFIED。 [能力矩阵](Tool_Capability_Phase04.md) · [验收报告](../../reports/Phase04_研究及审计工具集成验收报告.md)

联审 03 使用版控交易会话、开收盘相位、实际价格摘要核查预计算标签。开到收、开到下一开、收到下一收各有独立口径。未核实外部标签限诊断，分组按特征与资格生成，未来缺失和极端收益不改变历史成员。覆盖报告区分分组与可计算收益；合成或完整案例收益不等于可交易组合。
