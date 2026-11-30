# Bug Collector Skill V0.1.9 — 交付说明

## 目录

```
bug-collector-V0.1.9/            正式 Skill（SKILL.md / config / references / scripts）
bug-collector-V0.1.9-verify/     验证包
├── scripts/                     正式脚本副本 + 夹具生成/自测/一致性检查
├── tests/                       73 项单元测试（V0.1.8 原 32 项 + V0.1.9 新增 41 项）
├── fixtures/                    合成夹具（index / clean / defective / offline-*）
├── verify/                      自测与一致性结果 JSON、汇总视图、QC 覆盖样例
└── skill/                       指向正式 Skill 的副本（保证测试与一致性检查可独立运行）
CHANGELOG-V0.1.9.md
唯一权威文件清单-V0.1.9.md
执行记录-V0.1.9.md
新增校验项验证结果-V0.1.9.md
问题跟踪清单更新建议-V0.1.9.md
业务口径待裁定清单-V0.1.9.md
```

## 复现

```bash
cd bug-collector-V0.1.9-verify
python3 -I scripts/make_fixtures_v019.py            # 生成夹具
python3 -I scripts/bc_validate.py --index fixtures/index --runs-root fixtures/clean --out verify/clean-report-v019.json
python3 -I scripts/bc_validate.py --index fixtures/index --runs-root fixtures/defective --out verify/defective-report-v019.json
python3 -I scripts/bc_run_summary.py --run-dir fixtures/clean --out verify/clean-run-summary-v019.md --qc-file verify/qc-self-check-ok.md
python3 -I scripts/check_consistency_v019.py        # 226 项一致性检查
python3 -I -m unittest discover -s tests -v         # 73 项单元测试
python3 -I scripts/selftest_v019.py                 # 一键自测（20 项检查）
```

## 结果口径

- clean / offline-clean：0 FAIL；defective / offline-defective：命中预期确定性缺陷码（含 STAT-009/STAT-010/FIX-001/OCC-010）。
- 一致性：226 项通过，0 error；单元测试 73 项通过。
- 历史产物重放（run-20261130-01 副本）：检出 STAT-009×5、RV-004×21；汇总 WARN 由 19 校正为 11；旧语义草稿组装 0 错误 0 冲突。
- 借用边界：以上均为**技术验收**证据；完整 25 案例独立业务回归、复核任务语义正确性、BIZ-01～05 业务裁定不在本轮范围。
