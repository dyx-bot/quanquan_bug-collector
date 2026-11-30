# 运行汇总 · 20261127-offline-01

> 生成方式：`python3 -I scripts/bc_run_summary.py --run-dir <运行根>`（V0.1.7 只读派生视图）
> 生成时间：2026-11-27T18:13:23+08:00；案例数：3；模式：offline
> 口径：数字取自各案例 `reports/actual_counts.json`（缺值回落实际记录并标注）；校验列取自 `reports/validate-report.json` 或运行级 `validate-all.json`。
> 注意：本视图存在与数字一致**不等于**案例通过；结论以各案例 `actual_counts` + 校验报告为准。

## 一、案例总表

| 案例 | 输入记录 | 确认缺陷 | 疑似缺陷 | 证据 | 独立发生 | 复发 | fix_actions | 校验 FAIL | 校验 WARN |
|---|---|---|---|---|---|---|---|---|---|
| TC-OFF | 4 | 1 | 0 | 1 | 1 | 0 | 0 | — | — |
| TC-OFF2 | 2 | 1 | 0 | 1 | 1 | 0 | 0 | — | — |
| TC-OFF3 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | — | — |
| **合计** | 8 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 |

- 合计列对 `null`/未知值不计入（不把未知当 0）；`—` 表示该案例取不到对应值。

## 二、WARN 聚类

无 WARN（或未提供可解析的校验报告，见「口径异常」）。

## 三、口径异常

- TC-OFF：无校验报告（fail/warn 未判定）
- TC-OFF2：无校验报告（fail/warn 未判定）
- TC-OFF3：无校验报告（fail/warn 未判定）

## 四、视图自检

- 行数：3（案例目录 3 个），一致
- 只读校验：本文件不写回 `actual_counts.json` / `library/`，不新增契约字段。
