# 阶段 02 自主研究方法论建设验收报告

2026-12-02（Asia/Shanghai）。阶段 01 已经项目指挥官验收。本阶段交付研究协议 V1.0、Research Skill、研究记录契约及本地合成验收。状态为 READY_FOR_REVIEW，等待项目指挥官独立验收。阶段 03 状态为 NOT_STARTED。

## 1. 技术来源与阅读范围

阅读 R&D-Agent(Q) v2 的五个单元、实验设置及实现/调度附录，以及 Microsoft 仓库金融工作流。阅读 AlphaAgent v2 的表达式、原创性、假设一致性、复杂度和多 Agent 反馈。阅读 Qlib 0.9.7 的 ExperimentManager、Experiment、Recorder 和 Record Template。Harvey、Liu、Zhu 的工作论文用于梳理隐藏试验、反复筛选和样本接触风险。SuperMind help/8、14、24 的相关正文以及已安装 Skill 1.0 支持平台路由。三份网页响应未完整结束，采用范围限于已取得的章节。具体版本、章节、文件来源及采用理由见[技术阅读记录](../knowledge/research_methods/SOURCES.md)。

## 2. 机制取舍

| 参考 | 采用机制 | 本阶段暂缓及理由 |
|---|---|---|
| RD-Agent(Q) | 结构化规范、假设转实验、实现与验证、全历史反馈、失败留痕 | Co-STEER 图知识、上下文多臂老虎机和模型共同寻优会扩大阶段范围。Qlib 后端与本项目的 SuperMind 原生执行边界不符 |
| AlphaAgent | 假设与表达式对齐、复杂度和原创性登记、简单对照与迭代反馈 | AST 相似度程序、LLM 评分和论文权重暂缓，评价口径需结合正式工具与独立审计政策 |
| Qlib | 保留任务、候选、执行尝试和结果的分层关系 | 阶段 02 采用文件契约和本地校验，储存和调度留后续 |
| 多重检验 | 登记全部尝试及接触历史，限制候选研究预算 | 多重检验统计方法与准入规则由阶段 03 定义 |
| SuperMind | 适用时采用原生因子工具和组合优化，策略回测使用官方原生引擎 | 网页检测与官方模板的跨口径复现及 S1 修复继续 OPEN，实盘入口不在项目权限内 |

## 3. 研究流程及 Skill

[R0–R7 Research Skill](../skills/research/SKILL.md) 提供外部 Agent 的模块入口，逐模块列出输入/输出、约束、状态、异常及完成条件。R0 锁定任务、权限和样本。R1 登记可证伪的经济假设。R2 预登记计划、每个实质性候选及预算。R3–R5 在授权内评价因子、策略和组合。R6 依据结果与剩余额度决定探索、细化、诊断、组合、冻结、暂存、拒绝或停止。R7 冻结可追溯版本并交独立审计。

| 规范 | 内容 |
|---|---|
| [Research Protocol](../protocols/Research_Protocol.md) | 任务、假设、因子、策略、组合、样本、冻结 |
| [Research Loop](../protocols/Research_Loop.md) | 实验预登记和八种反馈动作 |
| [Research Budget](../protocols/Research_Budget.md) | 七类资源上限、变体与重试/复现/审计的计量 |
| [Research Knowledge](../protocols/Research_Knowledge.md) | 平台与投资研究知识、失败归因及证据等级 |
| [Research Audit Interface](../protocols/Research_Audit_Interface.md) | 审计输入输出、版本、角色权限及最终测试接触 |

## 4. 契约和模板

下列十种记录都有同名 JSON Schema 和 YAML 模板。共享 schema 用于本地引用。

| 任务及研发 | 执行及反馈 | 冻结及交接 |
|---|---|---|
| research_task、hypothesis、factor、strategy、portfolio | experiment、experiment_result、research_decision | candidate、audit_submission |

任务支持行业、全市场选股、行业轮动、择时和多策略组合。模板使用可互相引用的合成记录，不代表真实执行或审计状态。五份补充记录演示批量因子评价。详见[契约及命令](../schemas/README.md)及[模板说明](../tasks/templates/README.md)。

## 5. 验收结果与证据

本地运行 `.venv/bin/python -m pytest -q`，16 例通过（含阶段 01 的 2 例）。`.venv/bin/python -m pip check` 未发现依赖问题。运行 `.venv/bin/python scripts/validate_research_contract.py --bundle tasks/templates/*.yaml tests/fixtures/research/*.yaml`，15 条合成记录通过。机器断言见 [R01–R11 测试](../tests/unit/test_research_contract.py)。下列模拟演练仅检查协议如何处置情景。R12 单独记录。

| 项 | 验收类型 | 结果和实测证据 |
|---|---|---|
| R01 完整投资任务 | 机器校验 | PASS。任务模板单独通过，十类记录与五份补充资料组成的完整包通过 |
| R02 范围或必要约束缺失 | 机器校验 | PASS。分别移除 scope、user_constraints 后拒绝 |
| R03 缺经济逻辑 | 机器校验 | PASS。纯空白 economic_mechanism 被拒绝 |
| R04 批量多个候选 | 机器校验 | PASS。两个对象各有实验和结果，共用一个批次及远端调用 ID。复用对象 ID 的二次候选登记被拒绝 |
| R05 执行成功但因子未获支持 | 机器校验 | PASS。SUCCEEDED 与 NOT_SUPPORTED 并存。未知指标用 null，删除缺失原因后拒绝 |
| R06 候选预算耗尽 | 机器校验＋模拟 | PASS。两次实质性评价用尽两个名额，零冻结、零合格候选，提交 STOP 和 null 下一计划。余额不符或附加下一计划被拒绝 |
| R07 已见结果改最终测试 | 机器校验＋模拟 | PASS。研究实验声明 FINAL_TEST 被拒绝。演练中收到揭晓结果后登记为 SEEN，拒绝将知情重划的区间恢复成未见集，最终授权留在独立流程 |
| R08 冻结缺代码/证据 | 机器校验 | PASS。分别去除代码版本、证据与校验清单后拒绝 |
| R09 修改已冻结版本 | 机器校验＋模拟 | PASS。演练中保留 V1，另建 V2 并登记取代关系。完整包重用冻结 ID 被拒绝，独立 V2 可登记 |
| R10 研究自行批准 | 机器校验＋模拟 | PASS。候选设为 APPROVED 被拒绝。研究侧只能冻结/提交，审计员独立出具结论 |
| R11 继承单策略审计 | 机器校验＋模拟 | PASS。取消组合审计标记、将单策略提交伪装成组合均被拒绝。演练中为组合补建独立候选和组合级交接 |
| R12 新 Agent 接手 | 独立新 Agent | PASS。无对话历史的复测 Agent 从根 README 走通导航并独立通过 15 条合成记录及 16 项本地测试 |

R12 初测由无对话历史的子 Agent 执行。单记录和完整包均通过，但 README 仍称阶段 01，且研究入口与来源索引尚未接通，初测记录为 PARTIAL。修复后由另一无对话历史的子 Agent 从 README 进入 Skill、研究协议、来源、模板及契约索引。它运行前述完整包命令及 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider`，均退出 0，分别返回 15 条通过和 16 例通过。它能独立复述 R0–R7、预算耗尽交付零候选、最终测试冻结后授权执行及审计角色。两次测试共用本地工作区，范围为阶段 02 的研究接手。阶段 01 的 ENV13 仍以审计 Agent 首次接手验证为准。

## 6. 已交付的检查与后续工程

本地校验器检查 JSON/YAML、必填字段、ID/枚举、时点顺序、明显冲突和传入包内的关联、预算余额及版本一致性。文件哈希只做格式检查。候选文件实际内容、证据真实性、全历史唯一性、动态用量、跨会话样本接触与冻结不可变性需要独立核对。阶段 04 前按遗留清单补齐官方客户端二进制来源、版本和校验值。阶段 05 要落实受控执行、权限、最终样本隔离、状态机和原始产物留存及恢复。

## 7. 阶段 03 交接及调整

阶段 03 以 candidate 和 audit_submission 为输入，设计独立审计记录及 PASS、FAIL、INCONCLUSIVE 的依据，制定样本数量、切分比例、交叉验证、多重检验和准入阈值，明确最终测试授权与披露流程。候选是否冻结与是否获准独立区分，收益目标不得用于反向调节审计标准。S1 原问题在[遗留问题清单](../knowledge/known_issues/open_issues.md)中继续 OPEN。

在所要求的十份契约外增加一个公共 schema，减少重复定义。提供默认单记录校验和可选完整包校验。新增运行依赖 jsonschema 4.26.0 与 referencing 0.37.0，传递依赖和版本见根目录锁定文件。项目配置的阶段字段同步为 02。除上述实现选择及记录的网页阅读限制，流程及交付范围按任务书执行。阶段实现提交见[交付清单](../manifests/phase02_manifest.json)。
