# V1.1 合成回执独立接管

审计角色 4300 在隔离测试状态中锁定 `aplan-joint02`，执行一次 V1.1 合成确认并从审计工件入口读取回执。回执的 SHA-256 与执行返回及当前状态接口一致。三个端点均为 **INCONCLUSIVE**，整体为 **PENDING_EVIDENCE**。状态接口返回 `evidence_current=true`、`NOT_QUALIFIED`、生产批准 `NONE`。[预检](mean_confirmation_preflight.json) · [锁定](mean_confirmation_lock.json) · [执行](mean_confirmation_execution.json) · [当前状态](mean_confirmation_status.json)

## 冻结与授权

锁定前，审计角色从 `audit_package` 独立核对 `cand-benchmark` 的任务、冻结和提交摘要、结构化目标、三个预登记端点和家族摘要。冻结完整且已提交，包内未见最终样本接触事件。执行后，同一入口可见一项 `FINAL_EXECUTED` 事件，其审计角色、计划、候选、样本版本和执行授权与回执一致。回执以测试台账为签发来源，标签为合成用途。审计会话使用的材料限于包内元数据与派生统计量，保留样本输入及派生序列的摘要仅作交叉核对。[合成回执原件](mean_confirmation_receipt.json) · [独立复算](mean_confirmation_independent_check.json)

## 三个端点的独立复算

每项基于 128 个合成观测，经济优势边界为逐期净超额收益 0.002。用回执披露的均值、标准误和观测数计算单边 t 原始 p 值及 Bonferroni 区间，并按各方向 0.025 的预算对完整家族独立复算 Holm 调整。结果与原件、两方向成员原始摘要、校正结果摘要和执行状态相符。三条区间均跨越经济边界，双方向均无 Holm 拒绝。[独立复算](mean_confirmation_independent_check.json)

| 端点 | 均值 | 同时区间 | 通过原始 p | 通过 Holm p | 反证原始 p | 反证 Holm p |
|---|---:|---:|---:|---:|---:|---:|
| `claim-effect-0` | 0.002305 | [−0.001645, 0.006254] | 0.425955 | 0.851910 | 0.574045 | 1.000000 |
| `claim-effect-1` | 0.003832 | [−0.000154, 0.007818] | 0.133422 | 0.400267 | 0.866578 | 1.000000 |
| `claim-effect-2` | 0.001371 | [−0.002509, 0.005250] | 0.652749 | 0.851910 | 0.347251 | 1.000000 |

A8 中历史要求的通过限于合成区间内的已核事实。硬约束、前瞻收益和风险目标的支持证据均不足，A8 整体仍为 `INCONCLUSIVE`。本次证据覆盖独立会话、角色化服务入口和合成回执链。实际操作系统身份隔离、真实数据适用性及生产签发权限仍待独立验收。[独立复算](mean_confirmation_independent_check.json)
