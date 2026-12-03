# 阶段 04 选型与版本

本地 Python 3.12.15、macOS arm64。统计依赖固定在 pyproject.toml 与 requirements.lock。环境配置区分本地和远端。本轮只调用原生研究接口及回测，未改 SuperMind 远端依赖。[版本与导入结果](../../artifacts/validation/phase04/imports.json)

| 库 | 实际安装/许可证 | 用途与兼容性 |
|---|---|---|
| NumPy 1.26.4 / pandas 2.2.3 / SciPy 1.14.1 | PyPI，BSD-3-Clause（含各发行包附属许可） | 固定稳定 arm64 wheel；索引、相关、矩和独立参考数值 |
| statsmodels 0.14.4 | PyPI，BSD-3-Clause | OLS HAC、Holm、IID 功效。兼容当前 SciPy，实际执行通过 |
| ARCH 7.2.0 | PyPI，NCSA | 三类时间块、块长、SPA/StepM。移动块 SPA 用代码识别的 mbb 别名 |
| Alphalens Reloaded 0.4.6 | PyPI，Apache-2.0 | 直接用 Rank IC、理论分组收益；严格日期、保留并列和显式 None 预处理。没有将理论收益视作撮合结果 |
| Empyrical Reloaded 0.7.3 | PyPI，Apache-2.0 | Alphalens 已依赖，直接复核 CAGR 以外的复利、波动和回撤等指标。日历 CAGR 自明示年龄公式。依赖 peewee 3.17.3 在本机成功构建 |
| pytest 8.4.2 | PyPI，MIT | 测试框架。精确版本及传递依赖写入锁定文件 |
| pyfolio-reloaded / skfolio | 技术文档与依赖评估，当前未安装 | pyfolio 的 tear sheet 与现有统计输出重复。skfolio 用于参考切分和组合评价，CPCV 可含晚于测试的训练，不作为顺序历史绩效；项目现有时间工具已覆盖当前验收 |
| pypbo / VectorBT | 参考源码，未安装 | pypbo 为 AGPL-3.0，核对切块、rank/logit 定义。VectorBT 当前公开指标源码使用带 Commons Clause 的许可，参照符号和单位，不复制代码。两项都以独立论文公式和手算复核 |

安装命令使用项目 venv，pip check 无冲突。Statsmodels stable 文档接口与实际固定版本有所不同，以本机测试为准。Alphalens 对理论标签数据的默认填充/极值逻辑必须显式控制。Help/14 原模板通过未开放过滤参数的 get_clean_factor_data 生成标签，且抓取代码中部分日志格式占位已失真。已复用官方原生因子字段和 FactorAnalyse 宽表语义，以独立 Alphalens 路径进行计算。完整官方模板远端执行依然列为 NOT_VERIFIED，不能把其结果混称为本项目输出。

[SuperMind help/14](https://quant.10jqka.com.cn/view/help/14) · [Alphalens 文档](https://alphalens.ml4trading.io/api-reference.html) · [ARCH SPA](https://arch.readthedocs.io/en/stable/multiple-comparison/generated/arch.bootstrap.SPA.html) · [ARCH StepM](https://arch.readthedocs.io/en/stable/multiple-comparison/generated/arch.bootstrap.StepM.html) · [块长](https://arch.readthedocs.io/en/stable/bootstrap/generated/arch.bootstrap.optimal_block_length.html) · [Statsmodels](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) · [DSR](https://doi.org/10.2139/ssrn.2460551) · [PBO](https://escholarship.org/uc/item/4w1110bb) · [skfolio](https://skfolio.org/user_guide/backtesting_and_evaluation.html)

阶段 03 的审计标准继续适用。HAC 与 Bootstrap 对部分有限样本场景的覆盖问题由本轮模拟记录，不能以文献或安装成功替代适用性判断。状态及允许范围见[能力矩阵](Tool_Capability_Phase04.md)。
