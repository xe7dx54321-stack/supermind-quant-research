# 研究契约 V1.0

JSON Schema 使用 Draft 2020-12。十种记录按 kind 选 schema，research_common 提供共享定义和本地引用。ID 在项目内唯一，实体记录带 task_id、parent_id、linked_ids、版本、时间、证据、状态与理由。不同研究试验使用新 ID。父级表示谱系，关联字段提供具体用途。任务自身的 task_id 等于 id，parent_id 为 null。未知数据按字段允许的 null 或 UNKNOWN 记录，已知缺失指标注明原因。

| 记录 | ID 前缀 | 关键关联与用途 |
|---|---|---|
| research_task | task | 约束、决策权限、预算、样本和接触历史 |
| hypothesis | hyp | 经济机制、独立机制 ID、证伪条件 |
| factor | fac | 假设 ID、角色、字段、公式及评价口径 |
| experiment | exp | 假设 ID、单个研究对象、尝试类型、父实验和样本 |
| experiment_result | res | 单次实验 ID、执行状态、研究结论、实际消耗 |
| research_decision | dec | 上一实验、反馈、动作、下一计划与余额 |
| strategy | str | 因子 ID、原生引擎、十项策略定义 |
| portfolio | port | 按类型关联因子或策略、组合级审计 |
| candidate | cand | 策略或组合、实验和结果、冻结版本、产物哈希 |
| audit_submission | audsub | 冻结候选、完整证据和独立审计边界 |

在项目根目录运行以下命令。退出码 0 表示通过当前检查，1 表示输入无效。

```sh
.venv/bin/python scripts/validate_research_contract.py tasks/templates/research_task.template.yaml
.venv/bin/python scripts/validate_research_contract.py --bundle tasks/templates/*.yaml tests/fixtures/research/*.yaml
```

默认检查文件结构、必填字段、ID 格式、状态枚举和明显冲突。--bundle 要求引用记录齐全且同属一个任务（可输入多组各自完整的任务），并检查若干关联约束，如实验窗口、候选谱系与审计提交一致性。它只检查传入快照及清单结构。证据真伪、哈希与文件内容匹配、全局历史唯一性、冻结后文件不可变性、样本披露权限和动态资源记账需依协议另行核验。

独立审计端的计划、检查、证据与报告见[审计契约 V1.0](AUDIT.md)。

## 研究探索 V1.1

新授权任务可选择 research_v11/ 下的契约。schema_version 与 protocol_version 均填写 1.1。固定 V1.0 记录、候选与审计提交契约继续可读取。候选和审计提交保持其既有版本，通过 V1.1 交接补充目标、活动、家族和证据。

| 变化 | V1.1 约定 |
|---|---|
| 研究任务 | 用户可选填独立机制数和深度上限。研究类型可自定义。范围、用途、资源和样本授权仍适用 |
| 假设和因子 | 可先记现象，经济解释、证伪、文献、用途和选用诊断可后补。因子用途可为单个或多个文字标签 |
| 策略和组合 | 适用性说明可逐步补全。组件可混合，版本及实际交易、成本、数据要求在候选交接核查 |
| 试验 | 每个实质变体独立登记。对照、基准及证伪条件可选。样本仅开发或验证，预占时核对实际代码、配置及授权资源 |
| 结果 | 推荐 record_experiment_outcome。由服务写入执行版本、状态、ID、消耗和币种。V1.1 的 remote_call_ids 使用权威 exec- ID，V1.0 兼容 call-exec- 映射 |
| 反馈 | 允许自定义动作。可省略手填预算。指定上一实验时，台账绑定其结果。可提交 result_ref 并核对结果 ID 和摘要。STOP 和 REJECT 具有受控状态含义 |

独立的静态文件校验检查结构及包内关系。执行事实、最新预算、未结算资源与状态由服务验证。V1.0 的静态预算示例反映纸面额度；运行记录要求与当时台账一致。没有跨任务或台账外搜索的独立证据时，搜索完整性保持未确认。
