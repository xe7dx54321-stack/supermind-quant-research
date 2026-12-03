# White Reality Check、Hansen SPA 与 StepM

## 来源与阅读范围

阅读 Hansen (2005) §1–3 的零假设、学生化和 bootstrap（期刊正文镜像）。White (2000) 阅读期刊正文镜像 §§2.a–2.b 的合取零假设、最大统计量及平稳块重采样段。StepM 另参考 Romano–Wolf 步降及 ARCH 7.2.0。[Hansen](https://doi.org/10.1198/073500105000000063) · [正文镜像](https://www.scispace.com/pdf/a-test-for-superior-predictive-ability-1fbgz05jht.pdf) · [White](https://doi.org/10.1111/1468-0262.00152) · [White 正文镜像](https://users.ssc.wisc.edu/~behansen/718/White2000.pdf) · [ARCH](https://arch.readthedocs.io/en/stable/multiple-comparison/multiple-comparison-reference.html)

## 解决的问题

控制相同预注册策略族相对于基准的择优误报。SPA/RC 是族层检验，StepM 在控制家族错误下识别候选。

## 假设或估计量

设 d_i = loss_benchmark − loss_i，正值表示候选较优。H0 为所有 E[d_i]≤0（最大改进≤0），H1 为至少一个>0。等价形式 H0 为最小候选期望损失不低于基准，而非最大者。ARCH 模块概览中的 H0 最大损失写法与原论文明义不一致，本项目以论文和生成接口的损失差语义为准。

## 数据输入

同一时间 T、相同成本和目标口径的 T×N 候选损失，T×1 基准损失、方向、候选族及预先定义的经济边界。策略应用可用负的逐期净收益等有明确决策意义的损失。

## 适用条件

损失差近似平稳且弱依赖、共同样本，长程方差可靠。RC 用最大未学生化差及不利零假设；SPA 学生化且采用样本依赖中心化，减少劣模型干扰。StepM 对剩余候选重复步降，块抽样列间同步。

## 最低样本如何确定

依候选族大小、块长、弱依赖合理性和设计备择，模拟预期家族错误与功效。共同观测或有效块不足及常数差无法稳定学生化时先用预定备选或 INCONCLUSIVE。

## 输出与解读

族检验统计量与 lower/consistent/upper p、预定采用哪种、差值效应与区间、StepM 候选集合。三个 p 对应原假设重定心选择，不能看完选最小。

## 局限和误用

拒绝族零假设不标记每个候选通过。ARCH RealityCheck 是 SPA 的别名，不能将两次调用当成独立 White 实现。不能对各候选独立抽样或以缺失期补零。

## 开源实现

arch.bootstrap.SPA、StepM，参考 White/hansen 原始差异区分算法。记录 studentize、nested、块法与随机种子。

## 建议测试用例

候选均劣于基准时不应频繁拒绝，加入稳定优势列，插入多种劣质列，符号反转、完全相同序列、候选时间错位和同步抽样识别。

## 本项目规则

A5 可预选 SPA 家族确认与 StepM 识别，独立复核经济效应和对最终样本的访问。统计错误、矩阵缺口或含失效假设时不输出 PASS。

逐期算术净超额优势下界 δ 可在候选负收益损失中加 δ。使用计划所锁定的频率、基准和估计量。年化几何收益、非线性、风险和非劣主张须另证对应性。族级 p 或 StepM 的数值成功仍未批准正式用途。
