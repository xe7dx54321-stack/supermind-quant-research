# 阶段 04 工具能力矩阵

“可用于正式审计”指可作为对应角色的证据。统计确认仍须证明适用性、有预登记计划及独立审查。NUMERIC_ONLY 仅可描述或诊断，单项及多个结果合并均不能作为正式确认性 PASS 或统计 FAIL 的依据。NOT_VERIFIED 不作为正式通过依据。V1.1 需要与具体批准配置、最终样本及主张绑定的回执。[现行用途约束](../../protocols/Audit_Policy_V1.1.md)

| 方法与来源 | 软件及实现 | 输入及适用条件 | 数值验证及正式用途 |
|---|---|---|---|
| 原生 NAV/回撤/绩效，Lo (2002) 与 [SuperMind](https://quant.10jqka.com.cn/view/help/14) | Empyrical 0.7.3，NumPy 1.26.4，[performance.py](../../audit/statistics/performance.py) | 正净值、清楚外部现金流、共同样本及基准，Sharpe 另须逐期无风险输入；Lo 不接受非正的聚合方差 | T01 和 Lo 手算通过，真实权益与成交对账通过。描述性复核，风险调整推断另评 |
| 基础描述、IC、单/多因子 OLS HAC，[Newey–West](https://www.nber.org/papers/t0055) | Statsmodels 0.14.4、SciPy 1.14.1，[base.py](../../audit/statistics/base.py) | 同底层等距交易期、经济下限及方向、滞后覆盖重叠、可估协方差 | 手算 Bartlett 方差和回归系数通过。描述统计可用。当前 HAC/IC HAC 有限样本校准偏宽，NUMERIC_ONLY |
| 事前功效与最小效应，[功效卡](Statistical_Power.md) | Statsmodels TTestPower，SciPy 分位数，[base.py](../../audit/statistics/base.py) | 预登记设计备择、预估可识别方差和依赖依据 | IID 已知 N=34、长程方差示例 N=32 对照通过，PLANNING_ONLY |
| 同步块 Bootstrap，[Politis–Romano](https://doi.org/10.1080/01621459.1994.10476870) | ARCH 7.2.0 三种块法及 optimal_block_length，[resampling.py](../../audit/statistics/resampling.py) | 共同日历，多列联合抽样，窗口近似平稳，预定方法、块长/种子，充分块数 | 复制列差为零、块法及依赖对照通过。百分位区间在当前 AR(1) 场景覆盖不足，NUMERIC_ONLY。块长估计可作诊断 |
| Holm，[多重检验卡](Multiple_Testing.md) | Statsmodels 0.14.4，[base.py](../../audit/statistics/base.py) | 完整假设族及已验证的边际 p、预定 FWER 和方向 | T09 修正值和拒绝集合手算一致。可用于确认性误差控制，条件是边际 p 有效 |
| [Hansen SPA](https://doi.org/10.1198/073500105000000063) / Romano–Wolf StepM | ARCH 7.2.0，[resampling.py](../../audit/statistics/resampling.py) | 共同日期、完整族、损失方向、有效块；指定主 p 和 FWER | T10、T11 方向、候选及重复列通过，小模拟保留区间。可有条件做族级/候选识别，不能把相关步骤算作独立确认 |
| 通用 Romano–Wolf | 未集成。ARCH StepM 仅对应登记的损失比较 | 一般联合统计量、步降校准另验 | NOT_VERIFIED，禁正式使用 |
| [PSR/DSR](https://doi.org/10.2139/ssrn.2460551) | SciPy 1.14.1 正态函数及逐公式最小实现，[selection.py](../../audit/statistics/selection.py) | 单期现金超额、普通峰度、观察数和完整族，引用相关性与有效试验区间 | T12 独立正态函数/手算与 VectorBT 定义参照；DIAGNOSTIC_VERIFIED，选择偏差诊断 |
| [PBO/CSCV](https://escholarship.org/uc/item/4w1110bb) | SciPy 1.14.1 平秩，最小论文复现，[selection.py](../../audit/statistics/selection.py) | 完整同期 T×N、等长偶数块、登记选择/平手及上游暴露 | T13 精确枚举、logit 和边界；DIAGNOSTIC_VERIFIED。共享折及全样本设计不视为独立确认 |
| 因子评价，[Alphalens](https://alphalens.ml4trading.io/api-reference.html) | Alphalens Reloaded 0.4.6、SciPy，[factors.py](../../audit/statistics/factors.py) | 时点可证、严格价格、因子/行业/资格字段及标签定义。并列值保留，显式禁用未来收益极值过滤 | T02–T06 通过，可作描述性证据。分组理论收益和名单变化代理不作为精确资金换手或真实可交易收益 |
| SuperMind 原生与 FactorAnalyse | 官方 Skill 1.0，[evidence.py](../../audit/adapters/evidence.py) | 真实原生产物和字段字典，宽表注明来源；网页检测、官方模板、本地独立统计分列 | 原生回测和 ROC 字段探针验证。完整官方 FactorAnalyse 远端执行 NOT_VERIFIED，禁作为正式方法通过 |
| Walk-forward、清除及隔离，[skfolio](https://skfolio.org/user_guide/backtesting_and_evaluation.html) | pandas 2.2.3，[temporal.py](../../audit/statistics/temporal.py) | 预登记日历、标签起止、训练验证测试时点及真实接触历史 | T15/T16 通过，可作结构证据。CPCV 比较不冒充时间顺序绩效。权限工程待阶段 05 |
| 组合风险和压力，[平台](https://quant.10jqka.com.cn/view/help/8) | NumPy 1.26.4，[performance.py](../../audit/statistics/performance.py)与[temporal.py](../../audit/statistics/temporal.py) | 共模协方差、对齐权重、同一口径，使用真实原生组合日志核对共享资金和实际交易 | T17 正交矩阵及风险贡献手算一致。静态风险诊断可用，正式组合绩效须独立原生回测 |

实验设计确认性默认值 FWER 0.05 和事前功效 0.80 已批准。工具根据各自适用前提、输入与预登记目标判断。[项目指挥官意见](../../reports/Phase03_项目指挥官验收意见.md) · [配置](../../config/audit_tools.yaml)

## 联审 03 状态与版本

| 审核维度 | 对应状态 |
|---|---|
| NUMERIC_VERIFIED | REFERENCE_VERIFIED 或具有明确数值对照的 NUMERIC_ONLY、DESCRIPTIVE_VERIFIED、DIAGNOSTIC_VERIFIED。仅在经验证输入范围内。 |
| DIAGNOSTIC_ONLY | 描述、诊断或规划许可。HAC、IC HAC 和当前区块区间明确使用 NUMERIC_ONLY。 |
| APPLICABILITY_PENDING | 精确任务配置的统计适用性尚待覆盖、功效、依赖及样本独立性校准。 |
| NOT_VERIFIED | 证据不足，无法作为通过依据。 |
| CONFIRMATORY_APPROVED | 需完整任务配置批准、实际回执与生产授权，本轮无新增。 |

实际用途权限来自[机器能力配置](../../config/method_capabilities_v1.json)。Runner 工具配置仅描述执行支持，两方冲突采用更严格状态。新版本细节及验证见[联审报告](../../reports/Joint03_统计算法修订报告.md)。
