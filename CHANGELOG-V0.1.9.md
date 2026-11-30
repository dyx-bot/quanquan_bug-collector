# CHANGELOG — Bug Collector Skill V0.1.9

> 基线：V0.1.8（GitHub `dyx-bot/quanquan_bug-collector`，提交 `74fe93d1abbde7ca9db7b9ae35f311a1ea849e00`）
> 整改依据：《Bug Collector Skill 问题跟踪清单 — 20261130 完整修订版》（REG-001～037 / BIZ-01～05）
> 整改范围：只做确定性结构、范围、统计、披露与闸门的整改；不替 Agent 判断缺陷成立性、归并归属或事件独立性，不修改任何业务口径。

## 1. 整改问题与根因

| 问题 | 根因（V0.1.8 实测） | 修改文件 | 具体修改 |
|---|---|---|---|
| REG-023（P0） | 映射记录 `case_id::local_key` 与旧 ID 混在一个字典，引用按裸键查；不同类型共用 `old_to_new`，同名键互相覆盖；`match_results.candidate_id` 未知时原样保留 | `scripts/bc_assemble.py` | 建立「案例 × 对象类型」双向映射（`local_key` 与受支持旧 ID 均可解析）；引用按目标类型解析，未知引用 `ASM-REF`、歧义 `ASM-REF-AMBIG` 明确报错；未知 candidate 引用同样报错 |
| REG-024（P0） | 按已存在目录发现案例、再用 `--only` 过滤，未与预期集合比对；空目录/未知 `--only` 可 0 FAIL；必需文件缺失按空读 | `scripts/bc_validate.py` | 新增 `SCOPE-000~003`：完整运行取索引 `case_scopes.json` 冻结范围，部分运行须显式声明；`LIB-000` 覆盖 10 个必需文件并区分「文件不存在 / 合法空文件 / 坏行」；报告披露预期/实际/缺失/额外 |
| REG-025（P0） | `dedupe_occurrences` 按原始 `bug_id` 分组，未解析 `merge.merged_into`；`bugs_without_occurrence` 也按原始归属 | `bc_validate.py`（`resolve_main_bug` / `dedupe_occurrences` / `compute_counts`） | 统计前先解析主记录（支持多层归并），别名 occurrence 计入主记录；无效目标/环 `REF-002`；主记录无发生而别名有时不再计入 `bugs_without_occurrence`；原始 occurrence 不改 |
| REG-026（P0） | 仅按同缺陷+同时间+共享 report+`independent_evidence` 近似判断，未处理环境/版本冲突、时区固定 CST、无交集直接判两次 | 同上 + `references/recurrence-rules.md` §3.8 补「执行分工」 | 时间按项目时区（`--timezone`，默认 `Asia/Shanghai`）归一；日期精度按同自然日；`role=report` 交集才可合并；环境/版本冲突与 `independent_evidence` 阻断；同日无交集且不能判两次 → `recurrence_check`（`REC-001/002`，待复核数必须披露，`independent_occurrences` 必须为 null） |
| REG-027（P1） | `compute_counts` 返回 `_verified_environments`，组装时被下划线过滤；校验仅在字段存在时检查 | `bc_assemble.py` / `bc_validate.py` | 正式写出 `counts.verified_environments`；无可归一时写「未知（原因）」；缺失或与流转不一致 `STAT-009/STAT-006`；明确禁止由 `coverage` 同名字段顶替、禁止单环境外推 |
| REG-028（P1） | `alloc` 对同类型同键返回已有编号，同案例重复身份键被静默复用 | `bc_assemble.py` | 同案例同类型重复 `local_key` → `ASM-DUP-KEY`；重复旧编号（CE 除外）→ `ASM-DUP-OLD`；重复旧 `event_id` 仍允许重分配并 `ASM-CE-001`（区分「允许重分配的旧事件编号」与「对象身份键」） |
| REG-029（P1） | `cand_by_id[cid]=c` 覆盖重复条目；主键检查只覆盖 bugs/evidence/occurrences | `bc_assemble.py` / `bc_validate.py` | 组装器重复 `candidate_id` → `ASM-DUP-KEY`；校验器新增 `CAND-011`；`REF-003` 扩展到 transitions / review_queue / candidates |
| REG-030（P1） | 仅当存在 occurrence 时才报 `occurrence_ids` 缺失 | `bc_assemble.py` / `bc_validate.py` | 组装器恒写数组；校验器 `OCC-010`：缺字段或 null 一律 FAIL，`[]` 合法，不从字段凭空生成 occurrence |
| REG-031（P1） | 声明的 `candidate_ids`/`occurrence_ids` 未先重映射就比较 | `bc_assemble.py` | 先按类型重映射再比较；合法旧引用不再误报 `ASM-LINK-001/002`，真实冲突仍报告 |
| REG-032（P1） | `bug_ids`/`evidence_ids` 只校验存在性 | `bc_assemble.py` / `bc_validate.py` | 组装器按本案例对象独立导出 `bug_ids`（全部缺陷）与 `evidence_ids`（缺陷关联证据并集）并查重；校验器 `STAT-010`：缺失、重复、漏列、额外、把背景证据计入均 FAIL |
| REG-033（P1） | 直接拼接 `out_dir/case_id` 写文件 | `bc_assemble.py` | 写前 `preflight()`：重复 `case_id`、非法目录名、`output_dir` 越界、输出根指向输入索引、报告路径不在输出根内 → 拒绝执行（退出码 2，零写入）；案例目录发现跳过 `reports/runs/process/library/preprocess-index` 等非案例目录 |
| REG-034（P2） | FIX-003 文档 WARN / 代码 FAIL；`--preserve-ids` 名义保留实际重排；失败产物仍落盘可被当交付；mode 未传递 | `bc_assemble.py` / `bc_validate.py` / `references/output-schema.md` | 文档统一为 **FIX-003 = FAIL**（不降低校验标准）；`--preserve-ids` 真正按声明保留旧编号并与 offline 互斥；失败写 `reports/ASSEMBLY_FAILED.json` 闸门，校验 `GATE-001`；`actual_counts` 写入 `mode` 与 `run_id`；`STAT-011` 禁止用浮点/字符串降格表示未知 |
| REG-035（P1） | 12 条 `review.needed=true`，5 份复核池全空，全局 0 FAIL | `bc_validate.py` | `RV-001` 结构/枚举/原因；`RV-002` 引用存在性；`RV-003` 人工专属字段保护（须 `resolution_source: "human"`）；`RV-004` 规则可确定复核缺失（medium 归并、未核实 MR、事件去重歧义、验证流转缺可归一环境、suspect 待确认）；`RV-005`（WARN）其余 `review.needed`；空复核池合法 |
| REG-036（P2） | 汇总把全局 IDX WARN 逐案例累计（11 → 19） | `bc_run_summary.py` | `collect_validation()`：优先运行级 `validate-all.json`；否则案例级告警逐案例计、索引级告警（`case="*"`）只取一次；`run-summary.md` 写明统计口径与来源；R1 重放 11 条 |
| REG-037（P1） | TC-A1 无更正链却 QC-42 PASS；更正链无结构校验；自检不覆盖全部案例 | `bc_validate.py` / `bc_run_summary.py` / `references/quality-checklist.md` | `EV-006` 双向一致/存在性/无环；`--qc-file` + `check_qc_coverage()` 要求 QC-42 等自检项逐案例覆盖；QC-57~61 新增；TC-A1 的 G13/G17 关系仍留待 BIZ-03 人工裁定，未强制建链 |

## 2. 契约与兼容性变化

- **新增正式字段**：`reports/actual_counts.json` 顶层 `mode`；`counts.verified_environments` 升为必需字段（此前由 `coverage` 同名字段顶替的写法不再通过）。
- **新增可选字段**：复核任务 `resolution_source`（取值 `"human"`），用于区分人工回填与 AI 预填。
- **CLI 新增**：`bc_validate.py --expected-cases`、`--timezone`；`bc_run_summary.py --qc-file`、`--qc-id`。
- **兼容性**：V0.1.8 语义草稿（含 `local_key` + 同值旧 ID 的双字段写法）可直接组装，实测 R1 `plan.json`（5 案例 / 31 缺陷 / 24 occurrence / 43 上下文事件）0 错误 0 冲突通过；旧产物在 V0.1.9 校验器下会因缺少 `verified_environments` 与复核任务而失败，这正是本轮要检出的历史缺口。
- **不兼容（有意收紧）**：`fix_actions` 缺字段由 WARN 改为 FAIL；`occurrence_ids` 缺失/null 一律 FAIL；案例范围不匹配一律 FAIL。

## 3. 未完成事项

- REG-001～022 的语义类整改（附件名称线索、多主题完整性、更正链语义、MR 原文对账、构造案例输入修订等）未在本轮展开，仍按历史状态跟踪（见《问题跟踪清单更新建议-V0.1.9.md》）。
- REG-035 的「真实复核任务生成能力」属 Agent 语义能力，脚本只能检出「应有而未生成」，无法证明生成的复核任务内容正确；需 Agent 重新执行语义分析验证。
- `run-20261130-01` 中 TC-A1 的 G13/G17 更正链、TC-002/007 的发生门槛等属 BIZ-01～05，未擅自定义。
- 完整 25 案例独立业务回归不在本轮（技术验收）范围。
