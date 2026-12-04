# SuperMind 自主量化研究与审计平台

本项目独立于其他本地项目，目标是以 SuperMind 官方数据、研究功能和原生回测为基础，建立自主研究与独立审计体系，由用户作最终投资决策。阶段 01 已验收，项目阶段以 PROJECT_STATUS.md 为准。研究禁止自动实盘、购买付费服务和自建回测引擎。

架构：本地负责任务、知识、实验与审计；SuperMind 远端负责金融数据、研究计算与原生回测。研究与审计职责独立。

首次进入阅读顺序：本文件 → AGENTS.md → PROJECT_STATUS.md → config/ → knowledge/platform_usage/ → reports/Phase01_基础环境建设验收报告.md。官方 Skill 入口为 skills/official/supermind/SKILL.md（不纳入 Git，按清单校验和恢复）。

初始化：`python3.12 -m venv .venv`；`.venv/bin/pip install -r requirements.lock`。本地 Python 与远端 Python 是两个独立环境。运行 `.venv/bin/python scripts/doctor.py --json`；测试 `.venv/bin/python -m pytest`。远端诊断需安全注入 MGLLM_API_KEY，执行 `JUPYTER_WORKDIR=mcp/supermind_autonomous_research_phase01 .venv/bin/python scripts/doctor.py --remote --json`。远端诊断只在已存在客户端时调用官方 doctor，不自动安装；普通诊断默认不调用远端。

目录：config 配置；skills 官方、研究、审计入口；knowledge 平台知识、来源及问题；protocols/schemas 研究协议与契约；tasks 任务及模板；research/experiments 研究与实验；registry/strategies/portfolios 版本与组合；audit 审计；control 台账与访问控制；artifacts 结果；tests/scripts 验证与入口；reports/manifests 交付及证据；logs 临时日志。空目录以 .gitkeep 保留。官方文件、运行台账、大结果与保留样本由授权身份独立托管。

官方 Skill 使用 `.venv/bin/python scripts/supermind.py --help`，实际子命令见官方 SKILL.md。仅同步必需文件，先确认远端映射；禁止关闭 SSL 或把密钥写入文件。GitHub 推送与资料公开须有明确授权。阶段状态及已经验证的边界见项目状态。

阶段 05 提供研究预算、冻结交接、样本授权、准入判定和托管备份的本地入口。合成复现、异常处置及当前部署边界见[研究控制运行手册](protocols/Research_Control.md)和[阶段 05 验收报告](reports/Phase05_实验管理与Agent协作验收报告.md)。正式准入关闭。

## Research Agent

从 [Research Skill](skills/research/SKILL.md)进入 R0–R7 研究流程。先确认任务授权，再按[研究协议 V1.0](protocols/Research_Protocol.md)登记范围、预算和样本。任务与实验从 [YAML 模板](tasks/templates/README.md)复制，提交前用[契约校验命令](schemas/README.md)检查。技术来源见[研究方法参考](knowledge/research_methods/SOURCES.md)。

本地合成验收可运行：

```sh
.venv/bin/python scripts/validate_research_contract.py --bundle tasks/templates/*.yaml tests/fixtures/research/*.yaml
.venv/bin/python -m pytest
```

## Audit Agent

从 [Audit Skill](skills/audit/SKILL.md)进入 A0–A8，以冻结的研究提交作为输入。V1.1 联审使用[政策](protocols/Audit_Policy_V1.1.md)、[协议](protocols/Audit_Protocol_V1.1.md)和[附属契约](schemas/AUDIT_V1.1.md)。历史审计按原计划锁定的 V1.0 解释。[方法卡](knowledge/audit_methods/SOURCES.md)给出选择条件与证据限度，[审计契约](schemas/AUDIT.md)附本地合成校验命令，[工具集成规范](protocols/Audit_Tool_Integration.md)定义阶段 04 的接口与验收。

阶段 04 提供本地 [Audit Runner](scripts/run_audit.py)、[证据契约](schemas/tooling/README.md)与[能力矩阵](knowledge/audit_methods/Tool_Capability_Phase04.md)。先按锁定文件安装依赖，再用 `.venv/bin/python -m pytest` 验证。真实原生产物留在授权位置，可从已下载文件重建技术验证请求。

```sh
mkdir -p .local/phase04
.venv/bin/python scripts/prepare_phase04_native_request.py artifacts/backtests/phase04/*结果* --output .local/phase04/replay-request.json
.venv/bin/python scripts/run_audit.py .local/phase04/replay-request.json --output .local/phase04/replay-report.json
```

已完成真实 SuperMind 开发研究、冻结交接、零候选结项及独立角色审计的框架验收。[实际交付](reports/Phase06_真实研究与独立审计框架交付报告.md) · [标准操作](protocols/Development_Framework_Operation.md)
