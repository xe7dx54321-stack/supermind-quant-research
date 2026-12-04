# SuperMind 研究接手

以用户本轮给出的投资目标和限制为准。托管任务就绪后，一个研究会话负责探索、原生回测、冻结送审和交付。因子、组合和研究方向由 Agent 在同一授权范围内自主决定。

## 日常操作

从 [策略工作区](research/strategies/README.md) 查找或建立当前策略的独立目录。把源码、配置和每次回测存入对应的实验子目录，并更新本机索引。

1. 用托管方提供的任务 ID、开发样本及研究入口查询任务状态。按 [Research Skill](skills/research/SKILL.md) 和 [操作说明](protocols/Development_Framework_Operation.md) 开始。已授权的取数、实验及回测可以直接登记运行。
2. 有值得送审的版本时，调用 `handoff_development`。独立审计服务会从冻结队列读取候选，锁定计划并按规则归档。原研究会话用 `development_audit_status` 跟进，并把摘要和实际处置带回用户。
3. 按结论交付通过、待补证或拒绝的候选。正式证据不足时可以继续授权范围内的其他研究。全部开发分支结项时，允许交付零个正式通过的策略。

托管方根据用户本轮指令一次性登记模拟本金、任务授权和样本范围，并维护凭据及审计服务。暂时的服务故障交托管方处理。凭据和受限样本由各自的托管身份持有。

## 本机已有记录

本机托管入口为容器 `sm07-tech-research` 中的 `/bus/b.sock`，研究身份为 UID `4200`。查询已有任务示例

```sh
docker exec -i -u 4200 sm07-tech-research python /work/scripts/research_control.py call /bus/b.sock status /dev/stdin <<'JSON'
{"task_id":"task-phase07b-tech-2m"}
JSON
```

旧的 100 万元任务 `task-phase07-tech-research` 与 200 万元任务 `task-phase07b-tech-2m` 的开发评价均已结项。后者使用样本 `sample-phase07b-tech-2m-development-v1`。新任务沿用用户新给出的本金，历史任务和结果保留原登记。

200 万元任务的三项开发候选分别为 `cand-tech2m-brake-top2-v1`、`cand-tech2m-top2-hold5-v1`、`cand-tech2m-top2-stop15-v1`。三项独立开发审计已归档，均为 `PENDING_EVIDENCE`，正式通过数为零。

## 正式确认性审计

开发审计可验证冻结和检查原生证据。正式确认还需要独立托管的未见样本、针对投资主张验证并获批的统计方法，以及可绑定冻结版本和检验族的真实执行回执。现有本机入口优先完成能做的取证及复核，正式证据缺失时直接列明缺口。生产正式准入和生产最终样本释放关闭。
