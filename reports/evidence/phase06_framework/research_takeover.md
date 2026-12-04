# 独立研究会话接手续验

独立研究会话从 AGENTS.md、Research Skill 和真实开发研究操作规程接手。Linux UID 4200 通过标准 broker CLI 和独立 socket 身份完成所有操作。课题为 `task-framework-takeover`，开发样本为 `sample-framework-takeover`，授权范围为 000001.SZ 的 2023-01-03 至 2023-04-28。

研究会话自行选择只读覆盖诊断。SuperMind `get_price` 读取授权窗口内的日线原始收盘价（`fq=None`，保留停牌记录），并与同供应商 `get_trade_days` 的日期集合对齐。源码与配置在派发前登记并固定摘要。

| 证据 | 内容 |
|---|---|
| 评价与远端尝试 | `exp-framework-independent-takeover`，`exec-1185f37e367a4ac8bbf218cabc1c9a35` |
| 源码 SHA256 | `1cac01cad2af1f8bf9a29dafa6fde0149df765a84739ae080cf12a4b4efb4350` |
| 配置 SHA256 | `6e3101b830f07b394c5f38ebad948d9ef7d18a85ed4c3f006380457b2c384a5f` |
| 输出原件 | `artifact-4bc8f972b2dc4e13ac14829e0c6da291`，SHA256 `48aba48c5a4fc0427cdc1146ff36546e47af6195fffa85901080c102badbd00d` |
| 结果登记 | `res-c51e43dc3fee4b699025522d8b0cb324`，事实状态 `SUCCEEDED` |
| 结项 | `CLOSED`，零候选 |

官方执行回传 78 行，对应供应商日历 78 个交易日；78 个唯一日期，78 个正且有限的收盘价。缺少日期 0，超出日历日期 0，按日期排序为 true。托管的原始执行转录保留汇总；本次未逐行导出行情。这一诊断仅核对同供应商日历匹配与字段覆盖。投资判断登记为 `INCONCLUSIVE`，未建立投资策略候选。
