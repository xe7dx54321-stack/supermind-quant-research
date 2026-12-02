# 审计工具集成规范 V1.0

阶段 03 定义接口、比较基准与验收。阶段 04 提交统计接口、库/官方客户端版本来源与 SHA256、最小复现、参考输出比对及容错记录。阶段 05 落实权限、最终样本隔离、登记与留存。

| 环节 | 接口及候选实现 |
|---|---|
| 原生取证 | 按 SuperMind Skill 的 references、stubs 和 run.py 查询。保存原生报告、日志、净值、成交、风险模型与归因，记录版本和哈希 |
| 证据标准化 | 独立导出 observation、decision、execution、label-start/end、候选与基准序列。明确日历、频率、币种、成本、损失方向和缺失处理 |
| 依赖与区间 | statsmodels HAC 回归/截距协方差、arch 的依赖 bootstrap。同步块样本、固定 seed，对照手算或第二实现 |
| 多重比较 | statsmodels multipletests 的 Holm/BH/BY；Romano–Wolf 校验联合 bootstrap step-down；arch SPA、StepM 的行为共同时间、列为候选 |
| 选择与过拟合 | VectorBT DSR 核对单位、矩、试验族，pypbo CSCV 核对排名、平手、次序，skfolio CPCV 作样本切分参照 |
| 因子及组合 | Alphalens Reloaded 显式 filter_zscore=null，验证标签可交易时点，原生回测和平台报告用于正式证据 |
| 失败与输出 | 保留计划/尝试 ID、输入哈希、版本、参数、日志、有效 N、随机种子、估计、区间、原始/校正 p 和缺失原因，执行错误与判定分开 |

一个接口处理一个预登记方法。元数据用 JSON/YAML，时序使用约定表格及逐列定义。保留原文件、规范化文件和统计输出的独立引用。禁止未知补零、静默删掉候选、以自建撮合替代正式回测。阶段 04 根据[方法卡](../knowledge/audit_methods/SOURCES.md)覆盖已知答案、小样本、合并错位、奇异性、无效矩、重叠标签、错成本、前视过滤和依赖版本变化。数值比较明示容差、单位和资格判断，每项推断先验证适用性。
