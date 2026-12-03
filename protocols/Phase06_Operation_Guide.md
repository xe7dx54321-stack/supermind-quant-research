# 阶段 06 操作说明

## 合成技术研究

以下命令在项目根目录使用现有锁定环境。演示脚本创建独立的本地测试台账，登记一项合成课题，并为研究角色签发 RESEARCH 和 EXECUTE_DYNAMIC_TEST 授权。它使用 QuickJS 1.19.4 执行自主编写的 JavaScript，数据范围是登记的合成开发样本。真实 SuperMind 动态执行仍受权限阻塞。

```sh
work=$(mktemp -d /tmp/sm06-lab.XXXXXX)
.venv/bin/python -m tests.fixtures.phase06.demo init "$work/state"
cat > "$work/evaluation.js" <<'JS'
function evaluate(rows, config) {
    return {observations: rows.length, firstDecisionDate: rows[0].date};
}
JS
.venv/bin/python -m tests.fixtures.phase06.demo evaluate "$work/state" coverage "$work/evaluation.js"
.venv/bin/python -m tests.fixtures.phase06.demo note "$work/state" coverage INCONCLUSIVE "Reviewed declared coverage"
.venv/bin/python -m tests.fixtures.phase06.demo status "$work/state"
```

可继续上传任意适用的评价函数和配置。代码从受托管的 rows 获取样本，config 为已登记 JSON。使用不同请求和实验 ID 表示新实验。register_batch 可批量登记并预占。授权角色执行 dispatch 时核验任务、样本、原件和授权，返回各评价状态与制品索引。read_artifact 依任务权限读取指定结果。record_experiment_outcome 保留实际执行事实，研究方附判断及下一步方向。status 的预算同时显示 used、reserved 和 remaining。compute_seconds 为该本地批次观察用时，data_units 为提供给已记录评价的行数。远端调用、回测及费用为零。

停止新增实验时向 broker 注册 research_decision，动作填写 STOP。可用 research_decision 模板登记，V1.1 允许由 broker 生成实时预算。调回 ACTIVE 由指挥官调用 resume_research，传入 task_id、approval_ref 和 why。合法待派发预占可由持有它的研究角色通过 cancel 取消。完成每项结果登记后可正常零候选结项。

```sh
.venv/bin/python -m tests.fixtures.phase06.demo close "$work/state"
```

## 冻结与独立审计

对具有成功评价证据且搜索记录完整的合成对象，可先冻结与提交，再关闭研究部分。LOCAL_TECHNICAL 候选附实际评价原件，原生回测 ID 为空。

```sh
.venv/bin/python -m tests.fixtures.phase06.demo handoff "$work/state" coverage
```

独立审计角色用 audit_package 读取候选、历史、冻结原件及持续试验。已登记原件通过 read_artifact 按权限访问。对合成保留样本执行统计时，授权方先登记研究活动、结构化目标、合成样本、家族及其证据。审计方调用 lock_mean_confirmation 锁定已有 V1.1 计划，入参为 plan、family_id、claims。指挥官提供范围精确到 plan_id 的 FINAL_EXECUTION 授权，审计方再调用 execute_mean_confirmation。mean_confirmation_status 返回当前证据有效性以及原始端点结论。读取统计制品须使用独立审计角色。

要复现整个受控统计路径，可运行以下脚本。它分别创建零效应和已知效应的测试台账，实际计算边际 p 值及完整 Holm 家族。

```sh
.venv/bin/python scripts/phase06_technical_e2e.py --output "$work/technical-receipts.json"
```

端点 PASS 和 FAIL 均限于指定的合成统计主张。总体结论仍会因为数据、适用性或 A8 缺证保持 PENDING_EVIDENCE。验证设计不适用时保留 INCONCLUSIVE。HAC、IC HAC 和当前区块 Bootstrap 的数值记录继续限于诊断。现有生产审批项为零。

## 现有服务入口及恢复

生产环境的现有 broker 命令见 scripts/research_control.py 的帮助和运行手册。生产动态任务仍需获得实际独立角色、供应商权限、最小权限执行凭据和已明确授权工作区。当前可安全检查的是本地组件和部署条件。

```sh
.venv/bin/python scripts/phase06_preflight.py
.venv/bin/python scripts/research_control.py --help
```

使用同一 broker 时，create_task 读取现有任务契约和额度，grant 用 task_id、subject、action、scope、expires_at、why 记录授权。角色来自 Unix socket 的 OS 对端凭据。实际操作通过 research_control.py 的 call 子命令提交相应 JSON。权限或预算终止后保留原始事件和已发生的结算。

如果出现 UNKNOWN，不重新派发同等请求。先核对实际消费、运行身份和未决信息，保留预占，然后由指挥官通过 reconcile 提供托管证据和真实终态。recover_attempt 用于标明遗留的已派发尝试。启用恢复时，使用 backup 与 verify-backup 核对清单，restore 后台账先隔离，按现有 seal-handoff 与 activate-restore 规程核对最新独立检查点，确认唯一活动实例。旧备份的历史样本暴露和资格状态须与权威事件持续对账。[控制运行手册](Research_Control.md) · [生产验收要求](Phase06_Implementation_and_Acceptance_Plan.md)
