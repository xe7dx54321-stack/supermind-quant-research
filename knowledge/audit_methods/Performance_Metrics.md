# 绩效度量、Sharpe 年化与不确定性

## 来源与阅读范围

Lo (2002) 《The Statistics of Sharpe Ratios》正文 IID、Non-IID 及 Time Aggregation，SuperMind 原生回测报告/归因，ARCH 依赖 bootstrap。[作者入口](https://alo.mit.edu/research-page/the-statistics-of-sharpe-ratios/) · [期刊正文 PDF](https://traders.studentorg.berkeley.edu/papers/The-Statistics-of-Sharpe-Ratios.pdf) · [原生报告](https://quant.10jqka.com.cn/view/help/14) · [ARCH](https://arch.readthedocs.io/en/stable/bootstrap/timeseries-bootstraps.html)

## 解决的问题

在净值、回撤、波动、跟踪误差、Sharpe 和 IR 的同口径基础上比较效应，区分样本点估计及其不确定性。

## 假设或估计量

Sharpe 为单期扣费超额于无风险收益的均值除波动，IR 使用相对指定基准的主动收益和波动。q 期可加的平稳超额收益按 Var(sum)=qγ₀+2Σ(q−k)γₖ 聚合。零自相关且单位一致时才退化为 √q 换算；复利回报在其自身口径定义。

## 数据输入

策略与基准/无风险收益、日历、现金流和权益时点、费用、币种、采样间隔与年化周期，保留持仓及原生成交归集。简单净值由实际原生结果导出。

## 适用条件

样本频率及基准可对齐，短程依赖、尾部、波动和经济时期可解释。回撤保留序列顺序。Sharpe 区间对均值与方差的联合误差用合适 delta 方法或依赖 bootstrap。

## 最低样本如何确定

按主效应计划功效、长程方差、真实交易次数及周期覆盖制定。零/近零波动、极短记录和任意持有期不可机械年化或报告确定风险。

## 输出与解读

报告周期净值和年化定义、回撤、净收益/Sharpe/IR 的点估计与区间、依赖修正和基准版本。与平台报表不一致时逐项对账。

## 局限和误用

复利年化、算术乘数和波动年化不能混用。不能把 HAC 均值区间除以样本波动就称为完整 Sharpe 区间，不能把 IR 与超额于现金的 Sharpe 混为同指。

## 开源实现

SuperMind 原生净值/风险产出作基准，统计层 ARCH 联合 bootstrap 与 statsmodels 估计均值/回归协方差，PSR/DSR 单期输入另核对 VectorBT。

## 建议测试用例

IID √q 边界、正负自相关聚合、恒定收益、含现金流和净费归集、IR 基准切换、复利与算术差。对比报表的零收益和空样本语义。

## 本项目规则

A4 确认效应与区间，A8 对照用户口径。观测点估计好但区间不支持时 INCONCLUSIVE，不赋予未来收益保证。

确认性绩效须采用经济边界下的匹配检验及区间。相对零的显著性不能说明达到了已登记的收益要求。历史回撤证据的结论限于指定区间，未来风险预算还需情景和容量证据。[V1.1 政策](../../protocols/Audit_Policy_V1.1.md)

分别报告累计净值、实际日历 CAGR、固定期数年化、累计收益差、复合主动收益和相对财富比率。原生毛收益不可从净值反推。Lo 自协方差以 N 为分母，在锁定滞后后截断，聚合方差须严格为正。Lo 调整指标只作描述。
