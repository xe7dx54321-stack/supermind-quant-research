# 阶段 04 研究及审计工具集成验收报告

2026-12-03（Asia/Shanghai）。阶段 04 状态为 **READY_FOR_REVIEW**。已交付本地计算、数值对照、真实 SuperMind 原生证据和端到端技术报告，统计确认范围受下文验证结果约束。阶段 05 保持 NOT_STARTED。阶段 02、03 的文件级独立审核按固定基准延期至阶段 05 后联合验收。[项目状态](../PROJECT_STATUS.md) · [阶段 03 验收意见](Phase03_项目指挥官验收意见.md)

## A. 软件安装及兼容性

本地 Python 3.12.15 / macOS arm64 使用项目 venv。NumPy 1.26.4、pandas 2.2.3、SciPy 1.14.1、Statsmodels 0.14.4、ARCH 7.2.0、Alphalens Reloaded 0.4.6、Empyrical Reloaded 0.7.3 和 pytest 8.4.2 均实际导入，pip check 通过。本地依赖按锁定文件复现，官方远端依赖沿用平台配置。pyfolio-reloaded 与 skfolio 经利用场景和兼容性资料评估暂缓安装。许可证、来源与技术取舍见[选型](../knowledge/audit_methods/Tool_Selection_Phase04.md)及[导入证据](../artifacts/validation/phase04/imports.json)。

官方 Skill 1.0 的下载渠道与已安装 macOS arm64 客户端按 SHA256 匹配，摘要为 8a349b396317109bd5694b7e2601ba1533582805b64ce5509d04a0a4bba1a4af。官方接口未提供客户端语义版本，已保留发行地址、Last-Modified、ETag、长度及本地路径。官方 doctor 在 /etc/ssl/cert.pem 下通过，客户端内部 TLS 实现的独立核验仍保留阶段 01 原状态。[客户端校验清单](../manifests/supermind_client_manifest.json)

## B. 算法数值正确性

项目测试合计 **56 项通过**，其中阶段 04 增加 25 项。T01–T18 覆盖全部指定场景，另有 Lo 时序年化正负例、HAC 多因子回归对照、稳健性与正式接口的合成检查。固定代码、种子和误差在测试中可复核。[测试记录](../artifacts/validation/phase04/pytest_summary.txt) · [源代码](../tests/unit/test_phase04_tools.py)

| 用例 | 参考对照 |
|---|---|
| T01–T06 | 已知权益累计 21%、最大回撤 −25%、Sharpe 与日历 CAGR 手算。因子 Pearson/Rank IC 均为 1，分组均值 0.015 和 0.035。跨年 FY2/FY1 对齐至 2023，近零与缺失保留原因，错误期间起点拒绝。极端未来收益或缺失只改变结果覆盖，不更改并列分组 |
| T07–T09 | 事前 IID 功效所需 34 期，按长程标准差正态规划示例 32 期。HAC 与手算 Bartlett 截距方差一致（相对误差 1e−12）。同步块中完全相同的两列差恒为零。Holm 原 p [0.01, 0.03, 0.04] 对应 [0.03, 0.06, 0.06] |
| T10–T13 | ARCH SPA 和 StepM 对损失符号互换识别反向候选，同序列不同研究 ID 保留。DSR 对照的单期选择门槛 0.157459830134575，结果 0.285854812178783（绝对容差 1e−13）。两块三候选的手算 CSCV 两个 OOS 排名均为 1，logit = ln(1/3)，PBO=1 |
| T14–T18 | 不完整族或缺少证据只得 INCONCLUSIVE。日期异常拒绝。Purging 清除训练标签重叠，Embargo 排除紧邻测试的样本。静态正交协方差组合波动为 √(2/3)，Euler 分解求和一致。冻结内容变更触发正确性 FAIL |

统计方法、许可、版本、前提、允许用途和实现位置均列入[能力矩阵](../knowledge/audit_methods/Tool_Capability_Phase04.md)。统计结果分离原生研究输出、独立描述与正式确认性证据。

## C. 统计适用性及重复模拟

第一轮固定种子 20261203，80 次、每次 240 观测、块 Bootstrap 199 次重采样。Holm 独立零假设拒绝 2/80，Wilson 95% 区间 0.69%–8.66%。相关厚尾候选族的 SPA 零假设拒绝 6/80，区间 3.48%–15.41%，已知强效应分支拒绝 80/80。HAC 与 stationary percentile 对零效应 AR(1) 都拒绝 12/80，暴露覆盖不足。[重复模拟证据](../artifacts/validation/phase04/calibration.json)

用独立种子 20361203 复核，800 次同长度 AR(1) 的已知方差检验拒绝率 4.875%。Bartlett 预列滞后 4、8、16、24 的拒绝率依次为 13.00%、9.75%、9.00%、10.75%。平均标准误只有已知标准误的 76.0%–88.4%。160 次下三类块、长度 6/12/24 的 percentile 拒绝率范围为 11.25%–16.25%，未见通过选块消除该问题的证据。HAC/IC HAC 与本轮块区间记录为 NUMERIC_ONLY，阻止作为正式确认性 PASS 的唯一数值来源。继续进行任务级覆盖复核与更大规模阶段 06 校准。FWER 0.05 和设计功效 0.80 仍属于经批准的设计参考。未引入通用绩效阈值。[敏感性证据](../artifacts/validation/phase04/calibration_sensitivity.json)

## D. SuperMind 真实证据

在执行前锁定 000001.SZ、沪深 300 基准、2023-01-03 至 2023-02-10、日频、初始资金 100,000 CNY。第二次回调目标 100 股，第七次回调目标 0 股，保留原生费用与滑点设置。本轮仅执行一次该固定样例。官方原生回测 ID 为 **6b10bf32c3900100c38604ec**。[预登记](../research/phase04/native_smoke_registration.json)

原生导出含 25 个净值点（含 2022-12-30 锚点）、24 个日收益、2 个订单、6 条订单状态事件、2 笔真实回测模拟成交及 24 条现金/总市值记录。CSV 按 4 位成交价精度与回调对账，合计交易成本 11.443555 CNY，期末权益 100,059.7404 CNY。导出的六位单位净值以 0.5×10⁻⁶ 单位精度与权益核对。本地用高精度权益比计算净收益，累计 0.0597404%，最大回撤 −0.0428446%。日历 CAGR 0.520713% 含锚点实际跨度，原生报告的年化口径不同。原生报表未提供逐期无风险收益，独立 Sharpe 记 null。逐日精确标的权重、滑点数值及独立交易日历未证实。[本地技术报告和原始文件摘要](../artifacts/validation/phase04/native_audit_run.json)

原件保存在本地受 Git 忽略的 artifacts/backtests/phase04 目录。Git 仅收录汇总与校验值。ROC 官方接口探针固定三只股票和四个交易日，返回 3×4 且 12 值非缺失，只保存计数。官方完整 FactorAnalyse 远端执行仍标为 NOT_VERIFIED。其网页模板的清洗入口未公开未来收益过滤与可交易标签参数，本轮复用宽表布局与字段，独立 Alphalens 明确 filter_zscore=None。S1 跨年、近零和时点规则已通过合成检验，历史预测快照复核仍保留 OPEN。[ROC 探针](../artifacts/validation/phase04/roc_api_summary.json) · [遗留问题](../knowledge/known_issues/open_issues.md)

## E. 端到端执行

Audit Runner 按配置检查锁定计划、证据哈希、研究包和运行参数，执行适用统计并保留逐项错误。真实技术链完成了官方原生回测、原件 SHA256、费用与净值对账、主动收益描述及 JSON 报告。HAC 因 24 期低于技术样例预列条件而阻断。运行完成，审计汇总为 **PENDING_EVIDENCE**，三维均 INCONCLUSIVE。阶段 03 独立决定可作为受验证输入，校验成功本身不建立合格策略。[执行入口](../scripts/run_audit.py) · [证据契约](../schemas/tooling/README.md)

## F. 阶段 05 控制与交接

实际目录权限、各 Agent 身份授权、隔离最终样本、冻结不可变、研究全量历史追溯及原始证据长期留存恢复仍待阶段 05。研究及审计程序目前只做静态合同一致性与字节校验，声明真伪及实际用户授权由独立过程复核。阶段 01 的 ENV13 仍在 Audit Agent 首次正式接手时执行。阶段 02、03 的文件级审核基准保持已登记版本。阶段 04 实现与证据校验见[交付清单](../manifests/phase04_manifest.json)。
