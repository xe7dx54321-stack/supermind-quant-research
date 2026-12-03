# 阶段 05 研究控制运行手册

本手册为 [研究协议](Research_Protocol.md)、[研究预算](Research_Budget.md)、[独立审计协议](Audit_Protocol.md)及[审计政策](Audit_Policy.md)提供本地执行入口。先查阅 [项目状态](../PROJECT_STATUS.md) 和 [阶段 05 验收报告](../reports/Phase05_实验管理与Agent协作验收报告.md)。本阶段只交付实现与验证，生产准入关闭。

## 入口及身份

`scripts/research_control.py` 的 `init`、`serve`、`call`、`backup`、`verify-backup` 和 `restore` 负责建库、运行、调用及恢复。参数见 `--help`。服务通过本地 Unix 套接字取得操作系统对端 UID，按建库配置映射为指挥官、研究或审计角色。授权有任务、动作、作用域、有效期及理由，可追加撤销。创建数据库、服务代码、依赖、客户端、凭据、原件和备份由单独的服务身份托管。角色仅通过套接字访问。正式部署还须核验服务代码、解释器、依赖、凭据与网络的隔离。

当前环境用合成身份完成多角色流程测试，用当前 OS 账号验证套接字凭据识别和同 UID 生产启动拒绝。复现实验可直接运行：

```sh
.venv/bin/python -m pytest -q tests/unit/test_phase05_admission.py tests/unit/test_phase05_control.py
```

如需手工查看本机服务，可用独立临时目录启动 `test` 台账。角色配置是按名字索引的 JSON 对象。将当前 UID 填给合成指挥官，其余两个 UID 仅用于验证配置结构。该服务的套接字只允许当前所有者连接。完整跨角色样例见 [本地测试](../tests/unit/test_phase05_control.py)。

```sh
phase05_demo=$(mktemp -d /tmp/sm05.XXXXXX)
printf '{"commander":{"uid":%s,"role":"COMMANDER"},"research":{"uid":21001,"role":"RESEARCH"},"auditor":{"uid":21002,"role":"AUDIT"}}\n' "$(id -u)" > "$phase05_demo/roles.json"
printf '{}\n' > "$phase05_demo/empty.json"
.venv/bin/python scripts/research_control.py init "$phase05_demo/state" "$phase05_demo/roles.json" --namespace test
.venv/bin/python scripts/research_control.py serve "$phase05_demo/state" "$phase05_demo/control.sock" &
phase05_broker_pid=$!
```

等待套接字出现后，在同一终端查询合成检查点，再停止临时服务。实验状态以 SQLite 为准。交换用 JSON 用于调用和导出。

```sh
.venv/bin/python scripts/research_control.py call "$phase05_demo/control.sock" checkpoint "$phase05_demo/empty.json"
kill "$phase05_broker_pid"
```

## 研究、冻结与审计交接

| 顺序 | 角色及操作 | 证据和停止条件 |
|---|---|---|
| 1 | 指挥官 `create_task`、`grant`、`register_sample` | 使用任务契约，追加数据与存储额度，登记样本来源、版本、窗口及托管对象。实质额度调整由指挥官通过 `adjust_budget` 追加。 |
| 2 | 研究方 `register`、`reserve`、`dispatch` | 登记研究对象与全部实质评价。机制分类仅在用户明确限制时成为前置条件。register_batch 可原子批量登记和预占。用同一请求 ID 查询同一预占，重复派发返回当前状态。授权失效、数据作用域错误或预算不足时停止。 |
| 3 | 研究方 `status`、`record_experiment_outcome`，指挥官处理不明状态 | 服务写入已核实的执行事实，研究方独立记录成功、失败、经济结论和待确认事项。预算不足可用 `close_research` 结项并交付零候选。未核清的远端执行保留预占。 |
| 4 | 研究方 `upload`、`freeze`、`submit` | 冻结策略或组合版本、源码、配置、数据声明及原生证据。服务生成权威谱系。原生对象关联同版本成功运行。仍有未结算执行或缺实验结果时暂停。 |
| 5 | 审计方 `audit_package`、`read_artifact`、`lock_plan` | 授权后读取冻结包、同任务持续搜索和 V1.1 家族资料，核对 A0–A8 并锁定计划。计划绑定任务、候选、提交、样本及审核身份。 |
| 6 | 指挥官签发计划级授权，审计方 `execute_final`、`record_finding`、`disclose` | 合成环境验证单次接触、缺权拒绝、检查证据和单次限字段披露。生产最终测试数据释放当前关闭，待部署并核验隔离的审计执行环境。 |
| 7 | 指挥官 `admit`、`close_audit` | 准入从台账重建三维结论。证据待补可保持审计开启，或经指挥官记理由关闭。更正研究经重新登记后创建新冻结版本，原包和接触史可查。 |

### 决策、结算及版本

- 提交 research_decision 后，台账核验或自动记录额度、使用、预占、剩余以及未知耗用。反馈引用同任务的真实实验结果摘要。STOP 停止新增实验、预占和派发，已有执行仍可结算，证据可归档，满足条件时可冻结、提交及结项。REJECT 停止所指对象和实验分支。恢复原任务须指挥官调用 resume_research 并附理由及授权。
- 批次登记的 records 按依赖顺序排列。reservation 可随批次提交 request_id、recipe、scope 和 resources。服务按本批的全部实验 ID 原子预占。重放只接受匹配的对象、版本和请求。
- record_experiment_outcome 接收 task_id、experiment_id、feedback、conclusion 和可选 metrics。已核实的实际状态、调用与回测 ID、费用及货币由服务写入。共享调用的用量保留在对应尝试中。已派发且状态不明时保留资源持有。
- 变更代码的技术修复先登记新代码摘要，由指挥官通过 verify_retry_repair 绑定已结算的失败或取消记录与托管审核证据。实质变更登记新候选。
- 调用 bind_research_objectives 时使用 V1.1 结构化目标，绑定指挥官已登记的活动和任务摘要。audit_package 的 frozen、current_task、confirmation_families 与 sample_exposures 各自说明证据范围。旧案例无 broker 冻结谱系时状态为 UNAVAILABLE。

确认性结论须依赖能力矩阵中预获准的精确方法版本、依赖、数据类型和配置，以及独立验证、适用性校准和指挥官审批记录。证据不足记录 `INCONCLUSIVE` 或 `PENDING_EVIDENCE`。独立核实的正确性错误拒绝该版本。方法审批以[能力矩阵](../config/method_capabilities_v1.json)和[准入判定](../control/admission.py)为准。阶段 04 的审计报告和描述性统计可以作为来源材料。当前生产没有获准确认性配置。

已登记样本通过 `access_sample` 记接触，最终样本用单独授权。程序检查相同对象哈希和相同来源的重叠日期。发现台账外接触，指挥官上传托管证据并调用 `record_sample_exposure`。换版本、换候选或关闭审计都保留接触史。选用同批锁定的策略族或新的未见样本须依既有审计政策和专项授权。当前单次合成读出用于验证控制状态，正式多候选保留样本执行留待联合验收。

## 远端中断与异常恢复

当前唯一固定原生入口是既有阶段 04 技术样例。程序核对官方 Skill、客户端、源码及配置摘要，按固定参数同步和调用，用户请求不能带任意 Python、远端路径或参数。阶段 05 验证使用合成执行。该固定样例的时间段已经接触，后续只用于技术复测。

1. 先查 `status` 并保留操作 ID。已预占且确认未派发时，可由研究方 `cancel`。派发后失去响应时，核查本地服务和官方运行证据。
2. 服务中断后，指挥官将滞留 `STARTED` 的尝试用 `recover_attempt` 标记 `UNKNOWN`。保留预占。暂停重复执行，核实远端运行 ID、进度、日志及导出。官方后台任务可能在本地观察超时后继续。
3. 指挥官将核对证据上传为 `CONTROL`，用 `reconcile` 按实际发生记录终态和资源。实际超预占会记账并停止任务。仅在远端状态和消耗核清后结算。重试须追加尝试谱系，实质变体另登记候选。
4. 若证据缺失或相互冲突，保留 `UNKNOWN`，记录阻塞与待核对项。涉及泄露、越权或样本接触时，由指挥官撤销授权并保留原件与事件检查点。

## 产物、备份与恢复

台账采用外键、唯一约束、写事务、只追加触发器和版本化初始迁移。大对象保存在私有内容寻址库，读取重新校验字节和 SHA256。保留失败证据。单对象自动入库上限为 8 MiB。未自动归档的远端原件和后台日志由托管人根据捕获清单、尝试目录及官方运行证据核实，归档前按权限核查敏感内容。现有自动备份范围为 SQLite 一致快照及已登记的原件。未登记远端文件、临时目录、官方客户端和凭据独立托管。

1. 在服务身份下用 `backup <状态目录> <新备份目录>` 发布一致快照，保存返回的 `manifest_sha256` 与 `event_head`。目录父路径应由托管人控制。将检查点分别交由独立授权方保管，按项目权限备份原件。
2. 用 `verify-backup <备份目录>` 核对 SQLite、事件链及对象，将输出与独立保存的检查点比对。
3. 用 `restore <备份目录> <新状态目录> <独立持有的清单摘要>` 在新目录还原。恢复副本初始为 `QUARANTINED`，可查询任务状态、资格投影和检查点。研究、派发、结算、冻结、准入及样本读出均需活动实例。
4. 合成环境需要切换时，由托管人停止原服务、核清 `STARTED` 和 `UNKNOWN` 尝试，再执行 `seal-handoff`。退役后制作最新备份，还原到新目录，并按独立保存的最新检查点执行 `activate-restore`。每个检查点只允许一个恢复实例接替。无法证明最新业务状态时保持隔离。[联审 01 操作和迁移说明](../reports/Joint01_缺陷修订报告.md)

事件链辅助发现历史修改。拥有整套数据库、对象与检查点写权限的主体仍能重写整套证据。独立持有的检查点与托管权限是恢复验证的组成部分。
