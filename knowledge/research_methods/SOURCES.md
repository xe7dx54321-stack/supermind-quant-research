# 阶段 02 技术阅读与采用记录

阅读日期 2026-12-02（Asia/Shanghai）。下列笔记区分论文机制、项目采用方案和平台文档证据。未复现来源中的回测或统计结果。

## Microsoft R&D-Agent(Q)

- 论文 arXiv:2505.15155v2。阅读 §2.1–2.5、附录 A.1/A.2 的实现与排程描述，以及 §3 的实验设置和切分。开源仓库 main 的 README 阅读量化场景和 fin_factor 启动部分（Git blob 2b766a76a9adeaa1080c4dce058d0a84e782202d）。金融文档阅读六步工作流、Qlib 对照和 Usage 配置（GitHub contents API 文件 blob b19996ba15a428ea37f0d47f3510fed768ec4666）。[论文](https://arxiv.org/html/2505.15155v2) · [项目](https://github.com/microsoft/RD-Agent) · [金融文档](https://github.com/microsoft/RD-Agent/blob/main/docs/scens/data_agent_fin.rst)
- Specification 把背景、数据接口、产出协议和执行环境转为结构化规范，对应 R0/R2。Synthesis 依经济先验及历史反馈生成假设并拆为可执行任务，对应 R1。Implementation 将任务变为代码，Co-STEER 利用任务依赖和成功/失败反馈，对应版本绑定、尝试留痕。Validation 检查候选冗余后对基准组合进行回测，对应 R3–R5 的对照和 SuperMind 原生执行。Analysis 结合当前实验评价与全局历史支持下一步假设，对应 R6 的反馈规则及 R7 冻结接口。
- 采用假设—实现—验证—反馈的循环、结构化输入输出、基准对照及失败知识。当前以预登记预算和可解释动作决策，暂缓 Co-STEER 的图知识检索、上下文多臂老虎机、最优集挑选和模型联合优化。仓库金融 demo 的 Qlib、Alpha158/LGBModel、标的、样本切分及论文数值不转为本项目运行后端或准入政策，原因是执行平台、投资任务和独立审计边界不同。

## AlphaAgent

- arXiv:2502.16789v2，阅读 §3.1、§3.2.1–3.2.2、§3.3，以及 §4.1.2 的回测设定。§3.2 用表达式 AST 比较已有因子的最大公共子树，检查假设→描述→表达式一致性，并以表达式长度和自由参数约束复杂度。§3.3 的 idea、factor、eval 代理将可执行性、数值稳定、去重与经济反馈带入下一轮，保留失败原因。[论文](https://arxiv.org/html/2502.16789v2)
- 采用经济映射、简单基准、复杂度登记、既有因子对照和失败归因。阶段 02 用字段及人工规则记录这些检查。AST 自动相似度、LLM 评分权重及论文实验设置暂缓，相关性或复杂度估计也不能替代独立审计。暂不引入论文中用于运行实验的 Qlib 及市场数据后端。

## Microsoft Qlib

- Qlib 0.9.7 stable 文档，阅读 Recorder 页 Introduction、Experiment Manager、Experiment、Recorder 和 Record Template。ExperimentManager 管理多个 Experiment，Experiment 下记录多次运行，Recorder 保存参数、指标和产物及运行状态。另查阅 main 仓库 README 的工作流入口（Git blob a6963f6e40bd9ebee7dd2b5c88df94fe73a67dd4）。[Recorder 文档](https://qlib.readthedocs.io/en/stable/component/recorder.html) · [项目](https://github.com/microsoft/qlib)
- 采用任务→研究候选→执行尝试及结果的分层记录。批执行共享物理调用 ID，各试验和结果仍分别登记。Qlib 数据、回测、MLflow 实现及仪表盘暂缓，项目当前只需稳定文件契约和本地检查。

## Harvey、Liu、Zhu，多重检验

- NBER Working Paper 20592，2014 年 10 月工作论文版（PDF 封面）。查阅 §1、§4.1–4.3 和 §4.6 开头。多个因子在相近收益截面上被反复尝试，单次检验视角低估误报风险。发表偏差和隐藏试验导致可见结果遗漏失败，样本外验证须顾及研究者可见性。[论文页面](https://www.nber.org/papers/w20592) · [PDF](https://www.nber.org/system/files/working_papers/w20592/w20592.pdf)
- 在预算中拆分实质变体、执行重试、确定性复现和独立审计，登记全部尝试及样本接触。保留冻结才由授权流程运行的最终测试，不移植论文数值或统计检验代码，统计政策属阶段 03。

## SuperMind 官方文档与 Skill

| 来源 | 实际阅读与采用 | 版本或限制 |
|---|---|---|
| [因子研究 help/8](https://quant.10jqka.com.cn/view/help/8) | 从返回的正文读取「因子检测」的缺失/极值/标准化及报告分组/IC/行业组，「因子策略」及「组合优化器」的 OptimizePort 入口 | 无页面版本标签，响应超时后保留了上述可读章节 |
| [研究环境 help/14](https://quant.10jqka.com.cn/view/help/14) | 读取「内置接口」下「因子检验」的 FactorAnalyse 与 Alphalens 报告示例，以及「策略回测」入口。区分网页检测、官方模板和自编评价 | 无页面版本标签，响应超时后保留了上述可读章节。接口细节按安装 Skill 核对 |
| [量化实验室 help/24](https://quant.10jqka.com.cn/view/help/24) | 重试后读取「因子研究」§2.1、§2.2.4、§2.4 和「量化研究」策略生成与结果段。官方区分研究/复现入口，记载批量报告、原始 JSON、日志及该入口的次日开盘至再下一日开盘标签 | 无页面版本标签。响应超时后保留了上述可读章节，该标签仅对应页面所述场景 |
| [官方 Skill 安装清单](../../manifests/supermind_skill_manifest.json) | 查阅 SKILL §§1–3、mindgo_api §2、strategy_development §§1、4 和查询 stub 的 OptimizePort。优先原生因子工具、组合优化和原生回测；回测使用官方 run.py 与当前策略接口 | 1.0，版本和包校验值见清单。项目仍需阶段 04 核对二进制来源与权限，当前没有实测新的原生调用 |

沿用官方工具的目的是保持交易规则、成本和报告口径可追溯。网页因子检测和模板只在与已登记样本、时点及标签一致时用于比较。策略开发不采用 help/14 的实盘入口。S1 原生字段及历史证据见[平台知识](../platform_usage/factor_research.md)，遗留状态见[未解决问题](../known_issues/open_issues.md)。

联审 04 将这些技术阅读整理为[可选探索参考](Exploration_Notes.md)。文献中的流程、评分及模型是可选研究经验。
