# 联审 03 独立数值对照报告

使用项目锁定环境，Python 3.12.15。NumPy 1.26.4、pandas 2.2.3、SciPy 1.14.1、Statsmodels 0.14.4、ARCH 7.2.0、Alphalens Reloaded 0.4.6、Empyrical Reloaded 0.7.3 均实际导入并执行相关测试。[环境](../artifacts/validation/joint03/environment.json)

| 对照 | 独立方法 |
|---|---|
| 1 Bartlett 截距方差 | T08 以残差 Bartlett 加权自乘积及小样本因子核对标准误平方 |
| 2 HAC 非零零假设 | 手算截距减 0.02 的 z 值，以 NormalDist 核对单侧 p |
| 3 HAC 单侧置信限 | 用独立重算的标准误乘分位数，核对有限一侧及空侧 |
| 4 多因子完整协方差 | 矩阵算术独立构造 scores、滞后交叉乘积及 sandwich |
| 5 含并列 Holm | 原始四成员产生 0.04、0.04、0.04、0.05。两成员 [0.02,0.03] 得 [0.04,0.04] |
| 6–7 IID 单侧向上和向下功效 | 用非中心 t 逐整数寻找最低样本，双向分别核对 |
| 8 PSR | 独立 NormalDist 与固定 Sharpe、偏度、普通峰度及边界 |
| 9 CSCV | 四块、三候选，手枚举六种组合的样本内选择、样本外排名、并列和 logit |
| 10 Walk-forward | 12 个明示交易日的三个窗口按独立索引参考，另验证标签成熟 |
| 11 Purging 与非因果标志 | 闭区间触及边界即清除、随后一期 embargo、未来训练标记非因果 |
| 12 重复候选 | ARCH 与 DSR 保持重复收益列、原候选 ID 及相关性记录 |

[原 T 系列](../tests/unit/test_phase04_tools.py) · [选择与推断](../tests/unit/test_joint03_selection_inference.py) · [因子和时点](../tests/unit/test_joint03_factor_temporal.py) · [Runner 和绩效](../tests/unit/test_joint03_runner_performance.py)

方差为 1 时，高斯最大值密度积分的门槛在有效次数 1、1.01、1.1、1.2、1.5、2、3、10、100 分别约为 0、0.008973、0.084795、0.160023、0.344051、0.564190、0.846284、1.538753、2.507594。实现用正负尾积分。非整数是数学延拓，相关候选的有效次数仍需提供敏感性分析。方差 0.01、次数 1.1 的旧门槛 −0.03176188，零 Sharpe DSR 0.688296。新门槛 0.00847948，零 Sharpe DSR 低于 0.5。原 T12 的 10 次论文近似值为 1.574598 × sqrt(0.01)，由显式历史模式复核；新积分为 1.538753 × sqrt(0.01)。[旧缺陷复现](../artifacts/validation/joint03/baseline_reproductions.json)

原 800 次 AR(1) 及 160 次 Bootstrap 敏感性回放与固定 JSON 逐字节一致。独立种子 20371203、240 期、AR(1) 系数 0.65、名义水平 5% 的 2000 次模拟，已知方差及 lag=4、8、16、24 的拒绝数分别为 107、297、227、204、205。HAC 平均标准误比为 0.760553、0.841283、0.881930、0.884370。全部拒绝数、Wilson 区间及标准误偏差已留存。有限样本适用性继续受限。[800 次](../artifacts/validation/joint03/calibration_800_replay.json) · [2000 次](../artifacts/validation/joint03/hac_2000.json)

实际 ARCH 调用覆盖同步三类块、完整候选、SPA 三类 p、StepM 和经济界值。Alphalens 完成 Rank IC、分组及价格标签负例。Empyrical 完成累计、按期年化、回撤及 Sharpe 对照。锁定原生材料在本地只读对账，无新远端调用。[专项输出](../artifacts/validation/joint03/pytest_targeted.txt) · [原生回放](../artifacts/validation/joint03/native_readonly_replay.json)
