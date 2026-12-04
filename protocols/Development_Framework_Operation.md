# 真实开发研究及独立审计操作

适用于获授权的 SuperMind 开发课题。标准入口为 `scripts/research_control.py`。用户授予技术开发任务范围，研究 Agent 在范围内选择研究逻辑、登记评价和形成结论。原生回测继续使用同花顺官方客户端。正式策略准入、真实交易及生产最终样本释放保持关闭。

## 1. Provision 由托管人建立

以 broker 私有目录创建 test 台账，然后用 `--supermind-development-workspace` 启动服务。给调研和审计准备不同的本地 OS UID。broker UID 单独运行且持有私有台账、对象文件和供应商凭据。Linux 及 macOS 可通过 Unix socket 提供对端身份。完整生产资格规则维持原政策。有独立真实 UID 且目录符合托管权限的开发环境可开放 socket 供这些 UID 接入，所有操作仍按角色和任务授权。开发台账只允许开发样本，不接受最终样本注册或准入授权。

托管人通过标准入口 `create_task` 登记 V1.1 任务。使用 `grant` 给研究身份授予 `RESEARCH` 与精确的 `EXECUTE_SUPERMIND_DEVELOPMENT` 权限，scope 为 `supermind-real-development`。给独立审计身份授予该任务 `AUDIT`。将含 `dataset_identity`、`window`、`symbols` 的开发声明以 CONTROL 原件上传，再通过 `register_sample` 登记为 DEVELOPMENT。研究 Agent 获知任务、样本 ID 和范围。

按用户最新指令登记模拟本金。适配器校验原生回测使用任务金额，金额与账户资源及费用分别记录。用户修改本金时，托管方登记对应任务版本并引用旧搜索历史。任务授权覆盖范围内的正常实验和候选交接。

托管方以已登记的独立 AUDIT 系统身份常驻运行 `python scripts/development_audit_worker.py /bus/b.sock`。进程读取该身份有权处理的冻结队列，自动锁定计划、执行固定开发证据审计并归档。使用 `--once` 可核对当前队列和进程身份。服务重启时沿用原台账，未归档的计划可继续处理。

## 2. Research 从标准入口独立推进

通过 socket 调用放有具体参数的 JSON 文件。示例中的 socket 为本次隔离验证实际使用路径，参数可以经标准输入传入。

```sh
python scripts/research_control.py call /bus/b.sock status /dev/stdin
```

| 操作 | 参数及输出 |
|---|---|
| `register_development` | 提供 `task_id`、`sample_id`、`experiment_id`、`code_base64`、`config_base64`、`resources`。返回 `attempt_id`。输入源码与配置按内容摘要冻结，配置沿用真实开发 broker。资源字段为 `remote_runs`、`backtests`、`compute_seconds`、`fees_minor`、`data_units`、`storage_bytes`。 |
| `dispatch` | 提供 `attempt_id`。返回实际原件索引和 `execution_state`。`SUCCEEDED` 或 `FAILED` 来自 broker 留存并验证的终态回执。仍为 `UNKNOWN` 的尝试不可当作成功。 |
| `read_artifact` 和 `record_experiment_outcome` | 研究方读取获准原件后提交 `task_id`、`experiment_id`、`feedback`、`conclusion`，可附 `metrics`。执行事实由台账生成，研究方填写自身判断。 |
| `handoff_development` | 对完成的原生回测提供 `attempt_id`、`candidate_id`。服务从原件和实际版本生成冻结证据与审计提交。任务内每项评价先保留结果。 |
| `development_audit_status` | 提供 `candidate_id`。读取候选状态、审计处置、三维结论和检查摘要。研究会话用此入口跟进并交付。 |
| `close_research` | 提供 `task_id`、`why`。一项任务可移交技术候选后结项，也可在没有候选时结项。未明尝试仍需核对。 |

纯 Python 探索直接用经批准的开发范围计算并回传。标准预约的配置包含 `kind`、`outputs`、`parameters`。原生示例用 `kind=backtest`，股票、日频、固定获准日期，实际参数与代码摘要共同锁定。普通探索用 `kind=research`，代码内可读取 `SM_DEVELOPMENT_SCOPE` 和 `SM_RESEARCH_PARAMETERS`。供应商远端任意代码的可访问数据范围仍需按实际服务权限验证，任务声明与托管不能证明台账外搜索完整性。

## 3. 独立审计服务

审计服务按 `pending_development_audits` 取件，调用 `lock_development_audit` 和 `finish_development_audit`，生成绑定冻结、提交、任务、审计身份和政策摘要的留存报告。有独立人工复核任务时，从 `audit_package` 与 `read_artifact` 读取获准原件。研究与审计角色由系统身份区分，研究侧仅接收结论摘要。开发审计关闭与可投资资格分开记录。

技术报告覆盖 A0–A8 和三维结论。可以检查冻结原件、登记历史、原生 ID、成交范围、费用算术和净值一致性。确认存在矛盾时对应维度 FAIL，缺独立数据时点、订单语义、批准方法或样本时保留 INCONCLUSIVE。V1.1 的正式确认性途径沿用已锁定的样本、方法和授权条件。真实开发审计不使用生产最终样本，也没有正式策略资格入口。
