# CHANGELOG — Bug Collector V0.1.8（2026-11-27）

> 基线：V0.1.7。本次为 **最小范围整改**，只处理 REG-011、REG-021、REG-022（含其确定性编号/关联部分）。
> 保留：V0.1.7 包、全部历史运行产物、原始测试输入与 expected-results，均未修改、未重新跑 25 个业务案例。

## 1. 问题与根因

| 编号 | 级别 | 现象 | 根因 |
|---|---|---|---|
| REG-011 | P0 | TC-A3/A4/A8 中候选被关联到需求背景/验收回执，真正产生候选的记录 `candidate_ids` 为空；出现 `filter_decision=context` 却挂 `candidate_ids` | 中间产物由临时脚本按消息顺序/数组下标回填关联，未以「候选真实来源」为准；校验器只查单向引用存在性 |
| REG-021 | P0 | run-20261127-02 有 17 条 occurrence，但对应 Bug 的 `occurrence_ids` 全部为空；按 occurrences 聚合统计表面正确，从 bugs.json 查询不一致 | 临时 `build_run.py` 创建 Bug 时初始化 `occurrence_ids=[]`，创建 occurrence 后未回填；校验器未检出反向缺失 |
| REG-022 | P1 | TC-A2 的 12 条 `context_events` 只有 2 个不同 `event_id` | 用「案例 ID + 消息 ref」拼 event_id，同一消息拆出的多个事件天然重号 |

## 2. 改动概览

1. **新增确定性组装器 `scripts/bc_assemble.py`**（Skill 包内，仅标准库）：临时编号分配、双向关联建立、引用重写、13 项计数复算；冲突只报告不静默改写（退出码 3）。
2. **`scripts/bc_validate.py` 新增 12 个确定性检查**：CAND-005~010、OCC-006~009、CTX-004、ISO-004；结构违规一律 FAIL（CAND-009 为语义提示 WARN）。V0.1.7 已有检查全部保留，未降低标准。
3. **契约与规则同步**：`output-schema.md` §1.1 明确双向关联与 event_id 唯一；§10.6 增补校验码与能力边界；`SKILL.md` 新增 §4.6.2 组装契约、交付清单与闸门命令；`quality-checklist.md` 新增 QC-54/55/56；`config/default.json` 增补检查项与 `assemble_script`。
4. **脚本级单元测试** `tests/test_v018_linkage.py`：32 项，覆盖一对一/一对多/多来源、缺失/错误/孤儿引用、跨案例污染、多 occurrence/无 occurrence/空回填/重复/错挂、同源多事件、事件重号、别名归并后 kind/时间不变等正反例。

## 3. 双向关联契约（实现口径）

### 3.1 筛选记录 ⇄ 候选

- `candidates[].source_refs` 是 Agent 给出的语义判断（候选真实产生来源）；组装器据此推导每条 `filter_results[].candidate_ids`。
- 两个方向必须互为镜像：记录 R 的 `candidate_ids` 含 C ⇔ 候选 C 的 `source_refs` 含 R 的 `source_key`。
- **只有 `filter_decision=candidate` 的记录可作为产生来源**；`context/template/sync/noise/evidence_only` 写入 `candidate_ids` 属结构违规。组装器拒绝并报 `ASM-CAND-003`，**不会**把辅助记录改成 candidate，也不会机械回填。
- 草稿自带 `candidate_ids` 与推导结果不一致 → `ASM-LINK-001` 冲突（退出码 3），按推导值落盘，原始错误在报告中保留。

### 3.2 Bug ⇄ occurrence

- 按 `occurrences[].bug_id` 确定性回填 `bugs[].occurrence_ids`（按 `observed_at` 升序）。
- 不新增 occurrence、不改 `kind` / `observed_at` / `evidence_ids`；不重新判定归并、别名与发生迁移。
- 草稿自带 `occurrence_ids` 与推导不一致（含显式空数组）→ `ASM-LINK-002` 冲突；`occurrence.bug_id` 指向不存在缺陷 → `ASM-OCC-001`，不自动改挂。

### 3.3 event_id

- offline 上下文事件统一 `CE-<run_id>-NNNN`（整轮计数）；**不再使用 case_id + source_ref 拼接**。重复输入编号会被重新分配并记 `ASM-CE-001` WARN。
- 优先级：编号唯一性 > 保留草稿编号。业务分类（event_type）脚本不修改。
- 另：offline 的缺陷/证据/发生/流转/复核编号统一 `offline-<run_id>-<TYPE>-<NNNN>`，跨案例全局唯一；候选 `CAND-<run_id>-NNNN`。

## 4. 新增校验码

| 校验码 | 级别 | 触发条件 | 规则来源 |
|---|---|---|---|
| CAND-005 | FAIL | 候选 `source_refs` 指向的记录未在 `candidate_ids` 回指该候选（反向缺失） | output-schema §1.1 |
| CAND-006 | FAIL | 记录 `candidate_ids` 中的候选未在 `source_refs` 回指该记录（正向缺失） | output-schema §1.1 |
| CAND-007 | FAIL | 候选缺少 `source_refs`（产生来源缺失） | output-schema §1.1 |
| CAND-008 | FAIL | 非候选记录（context/template/sync/noise/evidence_only）挂有 `candidate_ids` | output-schema §1.1 |
| CAND-009 | WARN | 候选所有来源记录筛选结论均非 candidate（来源语义可疑，需人工复核） | output-schema §1.1 |
| CAND-010 | FAIL | 候选来源不在本案例筛选结果中（无法回查） | output-schema §1.1 |
| OCC-006 | FAIL | `bugs[].occurrence_ids` 不是数组 | output-schema §3 |
| OCC-007 | FAIL | `occurrence_ids` 引用不存在的 occurrence（孤儿引用） | output-schema §3 |
| OCC-008 | FAIL | occurrence 未回填所属 Bug 的 `occurrence_ids`（含字段缺失） | output-schema §3 |
| OCC-009 | FAIL | `occurrence_ids` 内部重复，或引用其他缺陷的 occurrence | output-schema §3 |
| CTX-004 | FAIL | 同一案例内 `event_id` 缺失或重复 | output-schema §1.1 |
| ISO-004 | FAIL/WARN | 同一对象编号跨案例重复；evidence/occurrence/transition/review/context_event/candidate 判 FAIL，bug_id 判 WARN | output-schema §10.6 |

组装器错误码：`ASM-CAND-001`（候选无来源）、`ASM-CAND-002`（来源不在筛选记录）、`ASM-CAND-003`（辅助记录当来源）、`ASM-LINK-001/002`（双向关联冲突）、`ASM-OCC-001`（occurrence 挂不存在的 Bug）、`ASM-REF`（无法映射的引用，不补造）、`ASM-UNIQUE`（编号跨案例重复）、`ASM-STAT`（引用不存在的统计对象）、`ASM-CE-001`（event_id 重号已重分配，WARN）。

## 5. 执行与验证（本轮实际结果）

| 检查 | 命令 | 结果 |
|---|---|---|
| 单元测试 | `python3 -I -m unittest discover -s tests -v` | **32 passed, 0 failed**，退出码 0 |
| 静态一致性 | `python3 -I scripts/check_consistency_v018.py` | **168 项通过，0 error / 0 warning** |
| 夹具自测 | `python3 -I scripts/selftest_scripts.py` | ok=true；clean 0 FAIL / 8 WARN，offline-clean 0 FAIL / 4 WARN；defective 19 FAIL，offline-defective 11 FAIL |
| 端到端组装演示 | `bc_assemble.py --plan verify/demo/demo-plan.json` → `bc_validate.py` | 2 案例，0 冲突 0 错误，校验 **0 FAIL / 2 WARN**，退出码 0 |
| 负向组装演示 | 候选来源改为 context 记录 | 退出码 **3**，报 `ASM-CAND-003`，该记录 `candidate_ids` 保持为空 |

> 单元测试通过 ≠ Bug Collector 整体功能验收通过。本轮只做脚本级确定性验证，业务语义（候选来源是否判断正确、是否同一事件、kind 是否恰当）仍需独立 Agent 回归。

## 6. 能力边界与未解决

1. **结构一致 ≠ 业务正确**：CAND-005/006 只能证明两个方向可回查。若 Agent 把来源判断错、但两个方向都按同一错误来源写齐，校验器无法发现。来源语义必须由 Agent 依据原文判断。
2. **不判断事件去重**：OCC-006~009 只查归属与引用完整性；两条 occurrence 是否同一事件仍按 `recurrence-rules §3.8` 判定，脚本不合并、不删除历史记录。
3. **bug_id 跨案例重复仅 WARN**：同一项目缺陷可能被多个案例引用/复盘，判 FAIL 会误伤；evidence/occurrence/event/candidate 等案例内对象判 FAIL。
4. **本轮未展开**（按整改边界）：附件正则与 resource_refs 提取、修复 Commit 首次发生门槛、长消息多主题分类与过度归并、更正链数字语义、MR 引用完整性、构造案例输入修订、完整语义流水线重构。
5. **未重跑 25 个业务案例**；`run-20261127-02` 离线包不在本机，未验证其 17 条 occurrence 回填后的真实输出。
6. 组装器只接受「已形成语义判断」的草稿；草稿缺 `coverage` / `fix_actions` 时只告警，不代为填写（校验会按 STAT-004/FIX-003 报出）。

## 7. 文件差异

| 文件 | 变更 |
|---|---|
| `skill/SKILL.md` | 版本 V0.1.8；新增 §4.6.1(7) 后接 §4.6.2 组装契约；§6 新增 4 条交付检查；§6.1 闸门加 `bc_assemble.py` 与 V0.1.8 校验码；§7 文件表与统一版本 |
| `skill/references/output-schema.md` | §1.1 双向关联强制口径、event_id 唯一、确定性组装；§3 occurrence_ids 约束；§10.6 新增 12 个校验码与边界 |
| `skill/references/quality-checklist.md` | 新增 QC-54/55/56；版本头 |
| `skill/references/{collection,filtering,dedup,recurrence,execution}-rules.md` | 仅版本头同步（正文口径不变） |
| `skill/config/default.json` | `skill_version=V0.1.8`；`validation.assemble_script`；`validation.checks` +4 项；说明更新 |
| `skill/scripts/bc_validate.py` | 新增 CAND-005~010、OCC-006~009、CTX-004、ISO-004；抽出 `compute_counts` / `dedupe_occurrences` 公共函数；版本头 |
| `skill/scripts/bc_assemble.py` | **新增**（约 430 行，仅标准库） |
| `skill/scripts/bc_preprocess.py` / `bc_run_summary.py` | 未改动 |
| `scripts/check_consistency_v018.py` | **新增**（在 v017 基础上追加 V0.1.8 校验） |
| `scripts/make_fixtures.py` | clean 夹具补双向关联与 occurrence 回填（语义结论不变） |
| `scripts/selftest_scripts.py` | 增加单元测试执行与 OCC-008 预期 |
| `tests/test_v018_linkage.py` | **新增** 32 项脚本级单元测试 |
