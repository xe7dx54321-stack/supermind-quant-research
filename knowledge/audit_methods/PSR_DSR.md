# PSR、DSR 与 MinTRL

## 来源与阅读范围

Bailey、López de Prado《The Deflated Sharpe Ratio》作者 PDF 的 PSR、预期最大 Sharpe 和 DSR 各节，以及附录的相关试验讨论。另读同作者《The Sharpe Ratio Efficient Frontier》§4 的 MinTRL 定义及 §3 的 PSR 框架。VectorBT metrics 的参数及量纲。[论文 DOI](https://doi.org/10.3905/jpm.2014.40.5.094) · [作者 PDF](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf) · [PSR 与 MinTRL 原文](https://www.davidhbailey.com/dhbpapers/sharpe-frontier.pdf) · [VectorBT](https://vectorbt.dev/api/returns/metrics/)

## 解决的问题

对 Sharpe 的有限样本、偏度/峰度及候选筛选乐观偏差估计置信支持和最低记录长度。

## 假设或估计量

PSR 估计真实单期 Sharpe 超过事先定义 SR* 的单侧支持度，以 Sharpe 渐近标准误含偏度和原始峰度。DSR 用选择过程下近似最大 Sharpe 的门槛代入 PSR。MinTRL 反解指定单侧置信度所需长度，在 SR 未高于门槛时不可宣称可行。

## 数据输入

同一频率的逐期超额收益、单期 SR、门槛、记录长度、偏度与非超额峰度、候选 Sharpe 的跨候选方差、实际候选数、相似性及有效试验评估依据。

## 适用条件

有限矩、近似分布、足够长度和可靠的候选族。原式不能一般抵消序列自相关；依赖显著时以预登记的替代/稳健结果为主，并说明 MinTRL 在原假设下的局限。

## 最低样本如何确定

预先用门槛、规划真实 SR、偏度/峰度和置信水平计算 MinTRL，并与功效和依赖调整核对。候选相关性用等效次数或联合模拟的依据及区间敏感性，不能随意用固定比例。近零方差或无可靠矩不足推断。

## 输出与解读

PSR、DSR、MinTRL、实际和采用次数及敏感性。PSR/DSR 是给定近似模型下的单侧支持度，不是普遍的复制成功概率或无偏收益估计。

## 局限和误用

输入年化 SR 或超额峰度会歪曲结果。不能用同一 SR 的抽样方差替代跨候选方差、用原始启动调用数替代实质候选数、用近似有效 T 弥补不满足分布假设。单试验的预期最大 Sharpe 退化要单独处理。

## 开源实现

VectorBT approx_exp_max_sharpe / deflated_sharpe_ratio，全部输入为单期、峰度以正态 3 为基准。PSR、MinTRL 候选实现阶段 04 按论文手算对照。

## 建议测试用例

同一数据的日度与年化单位错配、正态与负偏厚尾、相关/独立候选、单候选、候选遗漏、常数收益及样本接近门槛。

## 本项目规则

A5 作为预定诊断。无通用 DSR 阈值，结果不代替样本外。试验族无法重建、输入量纲或矩不足时不出具通过。

## 阶段 04 实测

实现以逐期现金超额、普通峰度和完整候选族计算，要求多候选有效次数敏感性。通过独立正态函数和公式对照，输出为选择偏差诊断。 [能力矩阵](Tool_Capability_Phase04.md) · [验收报告](../../reports/Phase04_研究及审计工具集成验收报告.md)

联审 03 选择门槛为 normal-maximum-survival-v1，采用正负生存尾积分。一次独立零中心抽样的期望为零。非整数定义为高斯 CDF 的幂延拓，仅作有效试验数敏感性。论文渐近模式存历史 T12 数值参考。收益矩需普通峰度，同频逐期 Sharpe 和观察数，相关性未校准不能作为确认性证据。无法计算 Sharpe 的候选保留 ID 及原因，族不完整时 DSR 降级。
