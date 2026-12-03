# 联审 02 问题追踪矩阵

本表对应 `2473b13` 之后的专项修订。测试均为合成。用例函数位于 [test_joint02_methodology.py](../tests/unit/test_joint02_methodology.py)，实际执行记录在[专项及回归](../artifacts/validation/joint02/pytest_review_and_regression.txt)。

| 问题及用例 | 验收目标 | 实现与复核位置 | 结果和保留边界 |
|---|---|---|---|
| J02-001 C01 | 100 开发候选与一项独立最终检验分开 | test_c01；研究史制品和 confirmation_family_v11 | 单成员固定族预占 0.05，搜索记录单独保留 |
| J02-001 C02 | 多候选必须预登记完整族 | test_c02；check_family、check_plan | 多成员 SINGLE 拒绝，完整 Holm 预登记通过 |
| J02-001 C03 | 更名或分支不能增加错误预算 | test_c03、test_campaign_allows_preallocated_disjoint_batches_without_recycling；活动范围和谱系控制 | 同源更名、重复计划和重复策略谱系受阻，既定独立子批次可分配 |
| J02-001 C04 | 已揭晓保留样本不可跨活动复用 | test_c04；台账暴露与同源日期判定 | 已见样本跨任务、活动仍拒绝 |
| J02-001 C05 | 无效边际 p 不可由 Holm 修复 | test_c05；supports_decision | 合成见证少一项便 INCONCLUSIVE，真实边际输入验真待生产 |
| J02-002 D01–D04 | 经济界值支持、跨界、预登记反证、显著于零 | test_d01–test_d04；evaluate_endpoint | 真正支持界值才 PASS，逆向匹配证据才 FAIL，其余未确定 |
| J02-002 D05–D06 | 区分优效、非劣、等效、上界与事后功效 | test_d05、test_d06；check_claim 和回执 Schema | 类型方向绑定、错主张拒绝，事后功效字段拒绝 |
| J02-003 E01 | 仅开发证据或读出未评价 | test_e01；终点见证和输出摘要 | 结果缺失维持 INCONCLUSIVE，开发集输入拒绝 |
| J02-003 E02–E03 | 样本摘要、候选、终点、输入和执行事件不能替换 | test_e02、test_e03、test_receipt_execution_must_follow_locked_plan_and_holdout_read；validate_receipt | 失配和早于锁定执行拒绝 |
| J02-003 E04–E05 | 合成与生产隔离，暴露、撤销及非活动实例失效 | test_e04、test_e05；生产硬阻断与可信见证 | 合成演练通过，生产回执 OPEN |
| J02-003 E06 | 统计检查改变名称不得绕过 | test_e06、test_reserved_v11_sample_cannot_be_executed_via_legacy_plan；受控类型/旧入口护栏 | 改名称、移出必要终点或走旧读出均拒绝 |
| J02-004 F01–F03 | 范围硬约束、历史回撤条件、未来支持不确定性 | test_f01–test_f03；research_objectives_v11、evaluate_objectives | 硬违规 FAIL、仅历史通过、缺未来情景未确定 |
| J02-004 F04–F05 | 观察与资格区分，不能改标准满足目标 | test_f04、test_f05；三维聚合与固定任务摘要 | 观察保留，跨版本漂移和放宽阈值拒绝 |
| J02-005 用途 | NUMERIC_ONLY 与 NOT_VERIFIED 无正式通过资格 | test_matrix_restrictions_block_unapproved_or_numeric_methods；既有机器矩阵、V1.1 政策 | 用途硬约束保留，无新增确认性方法 |
| J02-005 多检查 | 同一槽多检查，必要/辅助、AND/OR/分层和正确性否决 | test_multiple_endpoints_aggregate_only_by_predeclared_relationship、test_auxiliary_diagnostic_cannot_replace_endpoint_and_correctness_is_a_veto、test_deterministic_eligibility_check_needs_no_extra_statistical_endpoint | 合成契约及聚合已验证；生产持久化和执行见证留联合修订 |
