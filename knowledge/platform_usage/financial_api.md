# 财务 API

- VERIFIED（历史）：`date` 查交易日当时可得截面；`statDate='2019'` 或 `'2019q1'` 查报告期，不能混用。`latest=False` 首次披露，`True` 最新修订；回测不得将事后修订当作当时信息。`date` 列如 `income_operating_income`，`statDate` 列如 `income_stat_operating_income`。
- VERIFIED（历史）：002689.SZ 2019 年报首次营收 809748619.29、最新 686510508.84，差 -123238110.45；来源 /Users/apple/Documents/Supermind/supermind_validation/SuperMind能力验证V2-复核修订.md §2。旧报告 statDate 空表及版本缺陷结论已撤回。
