# Bug Collector Skill V0.1.9.2 — README

## 一、这是什么

Bug Collector Skill 是把「原始群消息 / Commit / MR / 禅道单」等记录，按确定性规则抽成结构化缺陷库、发生记录、
证据与统计的技能包。V0.1.9.2 是在 V0.1.9.1 正式 Skill 上叠加的**定向补丁**，目标是消除已复现的 P0 阻断问题、
补齐确定性脚本边界、并明确 Agent 执行质量与交付闸门规则。

## 二、两个包（严格区分）

| 包 | 内容 | 给谁 |
|---|---|---|
| `bug-collector-V0.1.9.2/`（正式 Skill ZIP） | `SKILL.md` + `references/`（7 份）+ `config/`（3 份）+ `scripts/`（4 个） | 独立业务执行方 / 正式运行 |
| `bug-collector-V0.1.9.2-verify/`（技术验证 ZIP） | 正式 Skill 副本 + 历史测试（V0.1.8/V0.1.9/V0.1.9.1）+ 本轮专项测试（`test_v0192_revision.py`）+ 一致性脚本 + 夹具 + 执行日志 + 旧版复现脚本 | 开发侧技术验收，不交付给独立执行方 |

**正式 Skill 不含任何测试答案、审查材料、历史运行产物或案例专属判断**；独立执行方只应拿到正式 Skill 与冻结的 `test-inputs`。

## 三、运行要求

- Python 3.8+（本次 3.12.3 验证），仅标准库。
- 仅 offline 模式：所有产物写入 `--out` 指定隔离目录，不写正式库/水位/永久编号。
- 正常使用顺序：`bc_preprocess.py`（预处理）→ 语义分析（Agent）→ `bc_assemble.py`（组装）→ `bc_validate.py`（校验）→ `bc_run_summary.py`（汇总，交付前带 `--qc-file`）。
- 可选 `--config config/default.json --project config/projects/<p>.json` 载入环境注册表（用于 `verified_environments` 别名归一）。

## 四、版本边界

- 版本标识统一 V0.1.9.2；V0.1.9.1 及更早正式版本未被覆盖或删除，仅在其上新增。
- 本轮只做定向整改，未重构框架、未新增无必要的生产字段/枚举/数据结构。
- BIZ-03~05 业务口径仍待裁定；涉及具体案例的语义正确性由独立回归评估。

## 五、技术验收现状（截至 2026-12-01，开发侧）

- 旧 94 项单测 + 本轮新增 16 项 = **110 项全部通过**。
- 静态一致性 V0.1.9.2：**95 项通过（78 旧 + 17 新），0 error**。
- 端到端自测 V0.1.9.2 与 legacy V0.1.9.1：**23 项 checks 均通过**。
- P0 REG-026 / REG-033 旧问题均已用 V0.1.9.1 基线脚本复现，并由 V0.1.9.2 修复（见 `verify/repro-old-v0191.txt`）。
- **未执行**：历史 R1/R2 只读重放（本环境未提供运行 ZIP）；五案例业务回归（由独立需求搭档执行）。

## 六、后续独立回归方式（需求搭档）

1. 仅加载正式 `bug-collector-V0.1.9.2/` 与冻结 `test-inputs-V1.4.json`，不读取问题清单、candidate-cases、expected-results。
2. 按冻结范围跑五案例与历史问题案例，用 `bc_validate.py` 出报告，`bc_run_summary.py --qc-file` 出汇总与自检覆盖。
3. 对照已批准的规则与待裁定边界验收；新规则检出历史真实缺口属有效验证，不要求历史产物全过。
