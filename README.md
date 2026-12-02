# SuperMind 自主量化研究与审计平台

本项目独立于其他本地项目，目标是以 SuperMind 官方数据、研究功能和原生回测为基础，建立自主研究与独立审计体系，由用户作最终投资决策。当前仅阶段 01，禁止自动实盘、付费和自建回测引擎；研究及审计方法留待后续阶段。

架构：本地负责任务、知识、实验与审计；SuperMind 远端负责金融数据、研究计算与原生回测。研究与审计职责独立。

首次进入阅读顺序：本文件 → AGENTS.md → PROJECT_STATUS.md → config/ → knowledge/platform_usage/ → reports/Phase01_基础环境建设验收报告.md。官方 Skill 入口为 skills/official/supermind/SKILL.md（不纳入 Git，按清单校验和恢复）。

初始化：`python3.12 -m venv .venv`；`.venv/bin/pip install -r requirements.lock`。本地 Python 与远端 Python 是两个独立环境。运行 `.venv/bin/python scripts/doctor.py --json`；测试 `.venv/bin/python -m pytest`。远端诊断需安全注入 MGLLM_API_KEY，执行 `JUPYTER_WORKDIR=mcp/supermind_autonomous_research_phase01 .venv/bin/python scripts/doctor.py --remote --json`。远端诊断只在已存在客户端时调用官方 doctor，不自动安装；普通诊断默认不调用远端。

目录：config 配置；skills 官方、研究、审计入口；knowledge 平台知识、来源及问题；protocols/schemas 预留规范；tasks 任务；research/experiments 研究与实验；registry/strategies/portfolios 版本与组合；audit 审计；artifacts 结果；tests/scripts 验证与入口；reports/manifests 交付及证据；logs 临时日志。空目录以 .gitkeep 保留。大结果及官方文件不进 Git；不删除失败实验，后续需建立独立留存机制。

官方 Skill 使用 `.venv/bin/python scripts/supermind.py --help`，实际子命令见官方 SKILL.md。仅同步必需文件，先确认远端映射；禁止关闭 SSL 或把密钥写入文件。Git 无远程上传。阶段完成须项目指挥官独立验收。
