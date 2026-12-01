# Bug Collector Skill CHANGELOG — V0.1.9.2

> 基线：V0.1.9.1 正式 Skill（本目录 `bug-collector-V0.1.9.2/` 为在其上叠加的定向补丁）
> 日期：2026-12-01｜范围：开发侧定向整改 + 技术验证（不含独立业务回归，见「未修改/未完成范围」）
> 依据：用户下发的《Bug Collector Skill V0.1.9.2 定向整改任务》与《Bug-Collector-Skill-问题跟踪清单 20261130》

## 一、本轮定位

V0.1.9.2 是**定向补丁**，不重构 Bug 收集框架、不重新设计数据结构、不改业务口径未授权的裁定。整改严格按
批次 A（P0 确定性）→ B（P1 确定性补齐）→ C（业务口径简化）→ D（Agent 执行质量）→ E（既有能力保护）推进。

## 二、逐项修改（代码/规则）

### 批次 A：P0 确定性整改

**REG-026 事件去重正确性（`scripts/bc_validate.py::dedupe_occurrences`）**
- REG-026-a：`decision=independent` 提升为**持续有效**阻断条件——独立 occurrence 独立成簇且永不合并；含独立成员的簇不再吸收后续记录；处理顺序固定按 `(observed_at, occurrence_id)` 排序，**合并结果与输入记录顺序无关**。修复「O1 独立在前、O2 同时间共享 report 证据被错误并入」。
- REG-026-b：显式 `event_group_id` / `same_event` **不得绕过必要条件**。新增 `_same_event_necessary()` 统一校验「同主记录 + 时间及精度兼容 + `role=report` 现象报告类证据交集 + 无环境/版本/独立反证」；与必要条件冲突时进 `recurrence_check`（pending），不静默合并。删除旧实现「同组即合并、same_event 即合并」的旁路。
- REG-026-c：**待复核簇与已确认合并组严格互斥**——待复核簇不再写入 `merged_groups`，`coverage.event_dedupe.confirmed_merged` 不再虚增；`independent_occurrences` 在有歧义时由组装器写 `null`。
- REG-026-d：`event_group_id` / `event_judgement` 载体继续参与组装/校验/统计；规则明确「仅在有比较对象需判断同/异事件时使用，单条无从比较的记录不得为凑覆盖率补造判断」（见 SKILL.md §4.6.5 与 recurrence-rules §3.8）。

**REG-033 输出路径隔离（`scripts/bc_assemble.py`）**
- 新增模块常量 `CASE_INTERMEDIATE_DIRS` / `CASE_OUTPUT_FILES` 与 `_assert_within_root()`；`preflight()` 对**案例目录、`process/`/`library/`/`reports/` 中间目录、既有目标文件及其符号链接、报告目标**逐个预检：越界符号链接、绝对/`../` 路径、重复 `case_id`、多案例中后续案例非法一律在**写前**拒绝，不产生任何部分写入。
- 新增写阶段二次核验 `_guard_write()`：每个落盘目标写前再次核对 realpath 在隔离根内且目标本身非越界符号链接（`dump_json`/`dump_jsonl` 改为实例方法受其保护），不再仅依赖字符串前缀比较。
- 保留 V0.1.9.1 的案例目录符号链接检查与报告路径 `check_report_path()` 预检。

### 批次 B：P1 确定性补齐

**REG-012/013 附件引用与名称线索（`scripts/bc_preprocess.py`）**
- 预处理 `ATTACH_REF_RE` 与校验器统一为同一套口径（支持 `@` 前缀 `@lQL...`、`mediaId=@...`、`fileId: ...`、`spaceId`/`downloadId` 等键），消除「校验器能识别、预处理识别不到」的两套正则不一致。
- 新增 `extract_attachment_refs()`：把正文中真实匹配的附件引用写入 `resource_refs`（字段：`type`/`value`/`source=text_inline`/`raw`/`message_ref`），保留原始引用值与来源；与输入自带 `resource_refs` 合并去重。**引用≠实体获取**：不据此认定读取截图/文件；附件实体缺失仍由 `evidence_gap`/`ATT-001` 留痕；普通文件名文本、人员提及（`@张三`）、纯数字不误判。

**REG-027 验证环境派生（`scripts/bc_validate.py` + `scripts/bc_assemble.py`）**
- 新增 `_derive_verified_environments()`：从 `lifecycle → verified_fixed/closed` 流转的 `environment` 及其**引用证据的 environment** 派生 `counts.verified_environments`。
- 新增 `load_env_registry()` 与 CLI `--config` / `--project`：按项目 `environment_registry` 做 canonical_name 精确→别名归一（如 `81`/`81 环境` → `soso-dev`）；无法归一的不猜、不计入并按 `RV-004` 进复核；一环境结论不外推到其他环境。
- 未提供注册表时保持既有「原样保留」口径，保证旧调用/旧单测不退化。

### 批次 C：业务口径简化（规则/文档，见 SKILL.md §4.6.5）

- **BIZ-01 观察时间与发生记录**：不新增时间字段；`first_observed_at` 取证据范围内最早可信来源时间；仅修复提交不得默认生成 occurrence；不因个别时间未知机械加 `fields_unverified`/复核任务（仅当影响归并/独立性/复发判断时核实）。
- **BIZ-02a fix_actions**：维持 `0 / 正整数 / null+note` 三分口径；不以 Commit/MR/整改领域数代替独立修复动作数；仅数量未知时保留 `null`+说明不强制复核；汇总区分已知数与未知数。
- **BIZ-02b 编号线索**：区分禅道实体/明确编号/潜在编号线索/MR 编号与普通数量；禁止「所有五位数字即禅道号」通用正则；未核实只作线索；缺陷成立性与编号核实相互独立。
- **BIZ-03~05 保持待裁定**，未擅自给出结论。

### 批次 D：Agent 执行质量及交付闸门（规则/文档 + 既有脚本能力）

- **REG-003/005/015 逐主题提取与原文对账**：固定执行链「原始记录→逐主题拆分→分类→候选/非缺陷事件→证据与归并→原文与输出对账→确定性组装→校验与质量自检」；多主题长消息不得漏项、不得把已发生异常整体归入整改需求、不得仅凭同模块/同文档/同 Commit/同 MR 归并。
- **REG-006/016/037 事实更正与数字对账**：明确更正须保留原件、建立双向 `supersedes`/`superseded_by`、不新增发生、不把不同时间/环境/范围的重新统计当作更正；脚本校验已声明更正链双向一致/存在性/无环。
- **REG-035 人工复核**：规则可确定情形生成结构化复核任务（V0.1.9.1 已实现 `RV-001~007`），本轮规则层再次明确「有具体疑点/缺失证据/关联对象、不机械一一对应、不为减任务省略、offline 不预填人工结论」。
- **REG-037 逐案例自检与交付闸门**：`bc_run_summary.py --qc-file` 逐案例覆盖检查（V0.1.9.1 已实现）配合本轮规则要求（完整逐案例自检、不得用一个案例 PASS 代表全部、缺项/未解决 FAIL 不得判交付通过）。

### 批次 E：既有能力保护

未改 V0.1.9.1 已通过的确定性检查与能力（REG-011/014/018/021/022/023/024/025/028~032/034/036 等）；旧 94 项单测、78 项一致性检查全部保留并通过（版本断言按授权参数化，详见执行记录）。

## 三、版本标识统一

`config/default.json.meta.skill_version`、`SKILL.md` 版本行、7 份 `references/*.md` 版本头、`bc_validate.py::VERSION`、`bc_assemble.py` 报告 `version` 均统一为 **V0.1.9.2**；历史补丁说明（V0.1.9.1/V0.1.9/... 描述性文字）保留不改。

## 四、兼容性影响

- `bc_preprocess.py` 输出的 `resource_refs` 现在**包含正文提取项**（此前仅回显输入自带项）。下游按 `resource_refs` 非空判定「存在附件引用」的语义不变（更完整）；不影响统计字段。
- `compute_counts` / `Checker` / `Assembler` 新增 `env_registry` 可选参数，默认 `None` 即保持旧行为；不传 `--config/--project` 时与原结果一致。
- 事件去重结果在「存在独立/显式同组/待复核」边界场景会与 V0.1.9.1 不同（这是修复目标）；常规「同时间+共享 report 证据」与「环境冲突阻断」结果不变（旧单测全部通过验证）。

## 五、未修改 / 未完成范围（如实声明）

- **未做独立业务回归**：五案例业务正确性（TC-002/007/A1/A2/A7）与 TC-A3/A4/A5/A8 等由独立需求搭档执行；本轮仅开发侧技术验收。
- **未取得历史运行 ZIP**：本次环境未提供 `run-20261130-01.zip`（R1）与 `run-20261130-02.zip`（R2），历史产物只读重放**未执行**（详见执行记录 §R1/R2 与问题跟踪清单更新建议）。缺失不影响本轮确定性修复与专项单测的可执行结论。
- **BIZ-03~05** 仍待业务裁定；**部分 Agent 语义项**（逐主题提取质量、事实更正语义完整性、复核覆盖的语义充分性）只能由规则约束 + 独立语义回归评估，脚本不能证明其语义正确。
- **未修改**：冻结输入 `test-inputs-V1.4.json`、候选参考答案 `expected-results`、历史运行产物、GitHub 正式文件、正式 Bug 库。未提交任何远端代码。
