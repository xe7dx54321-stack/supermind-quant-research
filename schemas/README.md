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
