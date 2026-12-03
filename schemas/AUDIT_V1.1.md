# 审计附属契约 V1.1

V1.0 的 JSON Schema 和既有字段继续使用。V1.1 扩展以 `policy_version="1.1"` 明确版本，从已冻结内容和已批准研究活动派生。可独立验证的 JSON Schema 位于 [contracts.schema.json](audit_v11/contracts.schema.json)。

| 记录 | 主键、关系及口径 |
|---|---|
| confirmation_campaign_v11 | `research_campaign_id` 由指挥官绑定独立审核的 `research_scope_sha256` 和累计 FWER 上限。实质研究范围包含已知谱系、主要方向及选择范围，摘要不取任务显示名称。 |
| confirmation_family_v11 | `confirmation_family_id` 指向同一活动。成员按候选冻结、claim、hypothesis、endpoint 及主张摘要标识。固定一次 `planned_looks` 记录具体样本和区间。绑定过去暴露复核、注册事件、选择规则、停止与补证规则。 |
| statistical_claim_v11 | 单个统计主张存估计量、单位、基准、经济边界与方向、事前设计备择/功效/样本、族及局部 PASS/FAIL 错误分配、区间规则。描述性主张没有独立确认规则。 |
| research_objectives_v11 | 附原 `task_id` 和规范化 JSON `task_sha256`，存活动 ID 与各类 A8 目标。目标证据绑定每项目标摘要。 |
| audit_plan_extension_v11 | `plan_id` 与冻结摘要、原任务、目标、家族摘要和独立审计身份绑定。按 `check_key` 容纳同一模块的多检查、主要与其他端点、必要及诊断分类和组关系。 |
| confirmation_receipt_v11 | 锁定的计划、冻结、主张和端点摘要及 ID。绑定特定样本号、来源、版本、内容和日期，实际授权与读出事件、原始/派生输入和输出摘要、统计错误率输入验证、实际实现、依赖、参数和批准引用、执行时间与身份。 |

静态校验交叉核对实际登记家族和全量主张，拒绝省略成员、改阈值或改检查类型。命令使用仓库合成模板：

```sh
.venv/bin/python scripts/validate_audit_v11.py --bundle \
  --task tasks/templates/research_task.template.yaml \
  tasks/templates/audit_v11/*.json tests/fixtures/joint02/plan.json tests/fixtures/joint02/family.json
.venv/bin/python scripts/validate_audit_v11.py tests/fixtures/joint02/campaign.json tests/fixtures/joint02/receipt.json
```

控制入口 `register_confirmation_campaign` 和 `reserve_confirmation_family` 仅允许指挥官在测试命名空间调用。实际事件及配额按 SQLite 写事务登记供核对；保留样本一经预占，旧版合成读出也被拦截。既有活动按范围摘要、候选谱系及同代码/配置绑定。对语义等价但所有元数据均已改写的研究，仍需独立核验。每家族只支持一次预登记观察，预算已预占即持续占用。

`audit.confirmation_rules.evaluate_plan` 是合成判定接口。样本实际输入、授权、执行事件、统计输出、匹配区间及全族 p 值可用性由可信执行见证输入。该见证在本轮由测试构造。CLI 只校验合同。任何新的生产回执解析、见证铸造及资格写入都须独立建设和验收。[J01 与 J02 回执边界](../reports/Joint02_方法论修订报告.md)

联审 03 为 Holm 加入完整、按决策方向的原始成员束。成员绑定主张摘要、假设、端点、经济边界、方向、原始 p、原始回执摘要和适用证据。原始回执摘要不含下游校正值，避免自引用。结果绑定家族摘要、分配预算、校正值与拒绝集合。合成台账以 family/direction 固定一次结果，校验器复算并比对该结果，生产签发待建设。[统一实施清单](../protocols/Production_Statistical_Receipt_Implementation_Plan.md)
