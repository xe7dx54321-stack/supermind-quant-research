# 独立审计数据契约 V1.0

输入沿用 Research V1.0 的 research_task、candidate 与 audit_submission。独立记录在 audit 子目录，按 kind 对应 JSON Schema Draft 2020-12。研究接口依兼容方式保留。

| 记录 | ID | 内容 |
|---|---|---|
| audit_plan | aplan | 受理的任务、提交、候选及字节哈希，审计身份、授权、锁定时点、检查条目、适用性谓词、确认性终点/假设/效应、样本与误差计划、最终样本版本和接触声明 |
| audit_check | acheck | 预先登记的检查键、模块和维度，执行状态、审计状态、方法及触发、区间和 p 值等结果摘要、证据和缺口 |
| audit_evidence_manifest | aevm | 证据 aev ID、路径或受控定位符、原文件 SHA256、来源、访问级别和保管者 |
| audit_report | arpt | 固定的输入、检查和证据清单、三维结果、处置、最终样本授权/执行/披露与限制 |

元数据时间采用带时区的 ISO 8601，数据表单独声明时区、交易日历及频率。确认性记录宜同时提供观测 N、有效样本估计及原始/校正 p 值。未知指标用 null 并在方法说明或缺口说明原因。单侧区间可缺一个端点。计划的必查映射包括 CORRECTNESS 的 A0/A1/A2/A6、VALIDITY 的 A3/A4/A5/A6/A7、SUITABILITY 的 A8。A3、A7 由预定谓词判定适用性，其他必要模块必须出具检查状态。计划可以登记额外检查。A6 的正确性记录样本管理有无已证实错误，有效性记录独立样本是否支持主张。

对齐表按 [工具集成规范](../protocols/Audit_Tool_Integration.md)保留：收益/损失表用共同时间键、候选 ID、基准 ID、频率、币种和扣费口径，缺失原因独立记录；因子表用历史证券 ID、观测、委托、执行及标签起止；持仓与成交表明确组合、组件、价格、数量、成本及权重时点。限制级证据使用受控定位符，公共报告不泄露内容或授权资料。

运行可复现的合成示例：

```sh
.venv/bin/python scripts/validate_audit_contract.py --bundle \
  --research tasks/templates/research_task.template.yaml tasks/templates/candidate.template.yaml tasks/templates/audit_submission.template.yaml \
  tests/fixtures/audit/*.yaml
```

默认校验单记录，--bundle 加查已声明的身份、计划及结果时间、必查覆盖、三维聚合、证据引用及最终样本授权顺序。可选 --research 校对已提供的三份冻结输入的字节哈希和已声明的关联。SYNTHETIC 标示合成演练，与 INDEPENDENT_AUDIT 证据隔开。工具提供静态记录校验，文件内容真实性、逐项原始证据哈希、权限、统计功效和未见样本仍由授权的审计人员复核。

V1.1 作为独立版本扩展任务目标、确认性检验族、锁定主张、多个检查键及统计回执。历史 V1.0 文件继续由原校验命令处理。[V1.1 附属契约](AUDIT_V1.1.md)
