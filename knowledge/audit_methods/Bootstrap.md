# 时间序列 Bootstrap

## 来源与阅读范围

ARCH 7.2.0 Time-series Bootstraps、stationary/circular/moving block 的区别及 optimal_block_length 入口。原理来源见 Politis–Romano 文献链接及 [ARCH 文档](https://arch.readthedocs.io/en/stable/bootstrap/timeseries-bootstraps.html) · [Stationary bootstrap 原文 DOI](https://doi.org/10.1080/01621459.1994.10476870)

## 解决的问题

为均值、Sharpe、回撤或成对绩效差估计抽样不确定性，在近似保留短程依赖的同时重采样。

## 假设或估计量

估计指定统计量的采样分布、区间或在恰当中心化和零假设构造下的 p 值。针对净收益差可设 H0 为优势不超过最低效应。

## 数据输入

等距共同时间索引、可复现的基准/候选损失向量、所选统计量、块法、块长、重采样次数、种子及区间规则。各列同一次抽样使用同一索引。

## 适用条件

stationary bootstrap 以几何长度抽块（平均长度需登记），circular block 固定长度并环绕，moving block 固定长度不环绕且有端点权重差。要求可重采样窗口内近似平稳、可估弱依赖。不对明显结构断点简单拼接。

## 最低样本如何确定

观察 T/平均块长、交易/持有周期和制度阶段覆盖，基于规划过程做覆盖率、功效及区间稳定性模拟。重复数决定 Monte Carlo 精度，不提高实际样本。预登记块长估计与有限敏感性。

## 输出与解读

区间、中心化原假设下的 p、块长曲线及 Monte Carlo 误差。报告有效块量和重复数。同期抽样保留候选、基准和持仓敞口之间的相关性。

## 局限和误用

随机重排日收益破坏重叠与自相关。不能专挑块长得出显著结果，不能跨非平稳区块声称稳健，也不能把普通 percentile 区间自动转成任意零假设检验。

## 开源实现

arch.bootstrap.StationaryBootstrap、CircularBlockBootstrap、MovingBlockBootstrap、optimal_block_length。多列联合抽样，种子及库版本固定。

## 建议测试用例

白噪声及 AR 过程的区间覆盖，复制同一列后差值始终为零，打乱单列或块边界的拒绝测试，区间对块长及少交易时点敏感性。

## 本项目规则

用于 A3–A7。按原始输入和块法二次比对。依赖、共同区间或有效块数量不足时 INCONCLUSIVE。检验族应以同步抽样执行。

## 阶段 04 实测

三类块及同步配对的数值对照通过。240 期 AR(1) 百分位区间 undercoverage 在独立种子敏感性中仍可见。当前区块区间为 NUMERIC_ONLY，仅供描述或诊断。多个块长或其他诊断一致也不能支持正式确认。 [能力矩阵](Tool_Capability_Phase04.md) · [验收报告](../../reports/Phase04_研究及审计工具集成验收报告.md)

联审 03 保留 三类时间区块的同步抽样与不利覆盖证据。区间本身仍为 NUMERIC_ONLY。Fixed-b、studentized 块等仅列为[后续校准](../../protocols/Statistical_Calibration_Plan.md)候选。
