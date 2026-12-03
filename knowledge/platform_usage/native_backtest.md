# 原生回测

- VERIFIED（历史）：`api.run_research_strategy` 使用策略文件及日期、资金、频率参数产生原生结果。初始化、历史预热和回调须遵循当前官方 strategy_development.md 与示例；历史测试不是本项目环境验收。来源：/Users/apple/Documents/Supermind/supermind_validation/SuperMind能力验证报告.md §4。

## 联审 05 原生证据来源及验真清单

本机授权原件属于阶段 04 技术运行 6b10bf32c3900100c38604ec。命名、项目内权威路径和五份 SHA256 见阶段 04 清单。实施方已只读复核原件和登记输入，指挥官对交易原件的直接独立验真保持 OPEN。可共享的内容限于已许可的摘要及对账结果，原件由已授权的环境托管。[阶段 04 原件清单](../../manifests/phase04_manifest.json) · [联审 05 本机回放](../../reports/evidence/joint05/native_readonly_replay.json)

| 来源 | 文件或字段映射 | 验证边界 |
|---|---|---|
| 平台原生报告与导出 | 回测报告.md 标识运行 ID。回测报告.html 是同包原件。净值曲线.csv 的时间、策略权益、策略单位净值及基准单位净值映射到 date、equity、nav、benchmark_nav | 校验原始摘要、运行 ID 和净值口径。观察日期可用于核对本包，独立完整交易日历待验 |
| 平台原生成交 CSV | 交易记录.csv 提供证券、时间、买卖方向、开平仓、数量、成交价、税费、佣金和交易成本 | CSV 省略订单和成交 ID，使用安全键与回调一对一配对。相同键的多笔部分成交保留计数 |
| 研究策略写入的原生回调 | 日志.log 的 PH04_ORDER 包括 order_id、symbol、datetime、order_type、amount、filled_amount、status。PH04_TRADE 包括 order_id、exec_id、trading_datetime、order_book_id、last_quantity、last_price、transaction_cost。PH04_ACCOUNT 提供可用/冻结现金、汇总市值和总资产 | 记录值来自回调对象，选择和打印字段由登记策略决定。成交方向从 CSV 与订单方向核对。撤销事件时间取日志内的模拟交易时间。原生订单独立导出及回调完备性待验证 |
| 本地派生对账 | 核对价格和费用的既定舍入差、成交金额、净交易数量变化、现金残差、总资产及净值。净值从权益和登记资本推导，原始四舍五入净值同时保留 | 证券级期初/期末持仓和公司行动台账缺失。分红、送转、拆合股及外部现金流需原件才能解释。无法归因的现金差异记录 INCONCLUSIVE |
| Research Agent 声明 | 登记策略规则、标的、参数、代码摘要、默认滑点设置和目标股数 | 代码中的目标股数是研究规则。实际目标权重、成交后权重、量化滑点及精确成交模型仍待核对 |
| 独立 Audit Agent | 在授权环境验证原件、登记输入、字段语义、独立来源及派生流程 | 先验声明及软件运行成功不能替代验真。阶段 04 是模拟成交技术例，准入待证 |

| 供应商数据能力 | 待独立核验内容 |
|---|---|
| 独立交易日历及复权价格 | 固定交易所、日期、版本、开收相位和复权锚点。用独立来源重建停市、缺口、除权与可交易收益 |
| 停牌、涨跌停及历史证券池 | 核对当时可见状态与可成交性，保留退市、停牌和限价样本，重建历史股票池 |
| 行业及指数历史成分 | 记录公布日、生效日和版本，排查当前分类回填及幸存者偏差 |
| 财务披露及修订 | 核对首次披露、历史修订版本、口径与实际可用时点 |
| 一致预期数据 | 复核 S1 快照时间、数据可用时间、跨年同目标财年及量纲，保持 OPEN |
| 权重、滑点及成交模型 | 取得实际目标与成交后权重、版本化执行模型、真实参数及证券级持仓。特殊公司行动需提供完整资金和持仓流水 |
| 原生回测和研究环境版本 | 记录引擎、服务行为、客户端、官方 Skill、依赖及哈希。客户端已知发布对象摘要和产品语义版本分别记录 |
| 官方 FactorAnalyse | 本地适配器及独立 Alphalens 试验可提供技术证据，完整官方端到端仍为 NOT_VERIFIED |

授权方可在项目根目录只读复核。第一个命令同时核对清单原始摘要、运行 ID、登记参数、代码和作业配置。输出写入新文件。

```sh
native='artifacts/backtests/phase04/phase04_native_smoke_回测结果_20261203_090029'
mkdir -p .local
replay_dir=$(mktemp -d .local/joint05-readonly.XXXXXX)
.venv/bin/python scripts/prepare_phase04_native_request.py "$native" --verify-original --output "$replay_dir/request.json"
.venv/bin/python scripts/run_audit.py "$replay_dir/request.json" --output "$replay_dir/result.json"
```

供应商语义入口包括官方 Skill 的 Order、Trade 和 Bar 类型说明，以及原生研究环境和量化实验室文档。[官方 Skill 安装定位](../../manifests/supermind_skill_manifest.json) · [研究环境](https://quant.10jqka.com.cn/view/help/14) · [量化实验室](https://quant.10jqka.com.cn/view/help/24)

## 阶段 06 日频成交价格核对

官方 Skill 1.0 的 `set_execution` 文档默认值为 `next_open`，描述为下一 Bar 开盘价。两次同一标的技术运行的 09:31 成交唯一符合委托当日开盘价经默认滑点调整后的价格。应用于其他日期、频率、调用方式时需单独复核。以截止前一交易日的数据生成信号时，仍须按已核验的委托、成交和可交易标签起点做回测。下一步在同一已授权开发范围内显式设置并核对撮合口径。[专项观察与计划](../../reports/Phase06_原生成交价格基准与推进路线.md)

后续对照 `6b119b985000724e6ecbd026` 显式设置 `next_open` 和零滑点，两笔原生成交继续记录在委托当日 09:31，价格与同日开盘完全一致。使用前日信号的开发评价据此采用次日开盘到其后一交易日开盘，即以信号数据最后一日为基准的下一日开盘起算。实盘成交可达性、成本及其他调用配置须用各自证据核验。 [本轮实测](../../reports/Phase06_显式撮合与开盘到开盘开发评价.md)
