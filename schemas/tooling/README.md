# 阶段 04 证据与 Audit Runner 契约 V1.0

沿用阶段 02 研究 JSON 和阶段 03 审计 JSON。新增 [运行请求](audit_run_request.schema.json)与[执行结果](audit_run.schema.json)，独立于原契约。运行结果保留软件版本、时间、输入 SHA256、预注册参数、执行状态和审计处置。研究/审计身份由签署输入声明并在阶段 05 落实。

| 证据 | 输入、来源及单位 | 缺失和对齐纪律 |
|---|---|---|
| A 策略序列 | experiment_id、candidate_id、date、nav；return_gross、return_net、benchmark_return、risk_free_return 为逐期简单比例；trading_cost 与 exposure 分别为币种金额和净值占比 | 首行锚点收益 null。确认无外部现金流才能用权益比。期望日期与观察日期须区别；基准及现金序列无值时不推定零 |
| B 候选矩阵 | metadata.family、family_ref、family_experiments（每列关联实验 ID 数组）、expected_dates、complete_search_record；rows 含 date、candidate_id、return_net、benchmark_return | 日期逐列与明确登记的共同窗口严格相同，重复、缺失、错序或基准冲突均拒绝。相同收益列保留原 ID。DSR 另传 risk_free_period_returns 和 risk_free_source |
| C 因子证据 | security_id、factor_id、observation_at、available_at、execution_at、forward_return_start/end、factor_value、forward_return、industry、eligibility、missing_reason，另记持有期、单位、字典、来源、实际价格口径 | 需要带时区的可用和执行时间。标签始于可交易执行。因子覆盖和分组基于当时特征，未来标签缺失只影响评价覆盖。官方宽表另有标明来源的适配入口 |
| D 交易和组合 | 保留原始订单、成交、持仓、现金、费用、滑点设置、风险暴露、调仓、组合成员及资金分配的官方证据或受控索引 | 本次原生产物有 CSV 和日志回调。未取得逐标的日持仓、单独订单导出及滑点数值。静态组合风险权重须与组件收益列严格对齐 |
| E 溯源元数据 | 冻结代码与配置 SHA256、原生 ID、Skill/客户端身份、全部关联实验、接触史、审计计划、频率、复权与成本口径。所有文件路径须落在证据根，逐个校验 SHA256 | 保留输入原件和运行派生输出的分离。限制数据留在官方授权环境。本工具不会上传或替代访问控制 |

## 执行接口

JSON/YAML 运行请求的 files 列出证据 ID、相对路径及 SHA256。jobs_id 引用一份包含 jobs 数组的文件，每项包含 check_key、method、parameters，以及适用时的 evidence_id / evidence_sha256。普通统计证据文件的 data 包含 metadata 和 rows。时序 metadata 记录 expected_dates 和 outcome_column 或 ordered_columns。单/多因子回归用 regressors 指定列。事件切分工具采用注册交易日历和起止日期。

FORMAL_TOOLS 模式要求 plan_id 和完整 research_ids，检查审计计划的 tool_plan 等于 `sha256:<jobs 文件摘要>`，冻结候选、任务、提交及原始文件须通过旧契约和字节校验。统计方法须与已锁定计划一致。可选 review_ids 是阶段 03 独立签发的检查、证据与报告。只有该组经旧契约及证据核对后才采用三维结果。未核实方法禁止正式确认性通过，NUMERIC_ONLY 允许求数但不足以独立形成确认性 PASS。

TECHNICAL_SMOKE 使用预登记的单策略、代码及原生导出，保留真实模拟成交和净值。执行完成且样本不足时输出 PENDING_EVIDENCE。所有接口只读原始证据，报告路径须新建。账户与交易由 SuperMind 原生回测提供。

联审 03 的 V1.0 Runner 历史入口检查矩阵与工具配置的共同用途，正式工具任务要求 job 绑定数据摘要、适用的最低观察数，输出独立摘要和方法用途。V1.0 独立审阅历史可以保留正确性否决。统计 PASS 或 FAIL 需要另行获得可信 V1.1 实际回执。V1.1 合成 Holm 使用族、方向及完整原始成员向量独立复算。[V1.1 执行边界](../AUDIT_V1.1.md)

逐期净超额优势可在 SPA job 的 economic_claim 中提交估计量 MEAN_PERIOD_NET_EXCESS、period_return 单位、SUPERIORITY、有来源的基准及经济下界。可用兼容 V1.1 主张结构，Runner 仍只输出技术或诊断结果。因子标签合同随已哈希输入附日历版本、开/收盘相位、价格口径与价格/日历摘要。Walk-forward 可附完整事件时间和冻结时点作为诊断。历史无验证来源的标签继续标为外部未验证。
