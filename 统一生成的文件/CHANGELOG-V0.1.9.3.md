# Bug Collector Skill CHANGELOG — V0.1.9.3 Beta

> 版本：V0.1.9.3 Beta（发布前紧急整改）
> 日期：2026-12-02
> 基线：V0.1.9.2 正式包（`bug-collector-V0.1.9.2-20261201.zip`，SHA256 `d3f037bef1432450859eb2f47f3986fa070ed29ecb861299649760e831151ded`）
> 本轮产物：`bug-collector-V0.1.9.3-beta.zip`，SHA256 `9c11034a12d8070d7934031a95b5d317d82e11466c2b1a7e4b020263bfc0ead8`
> 依据：《Bug Collector Skill V0.1.9.3 发布前紧急整改》任务与《Bug-Collector-Skill-问题跟踪清单》2026-12-01 第二次更新版；实际代码以本地 V0.1.9.2 包逐文件核对后定向整改。

## 一、本轮定位

V0.1.9.3 是 **Beta 试用版发布前整改**，只消除已知致命缺陷、补齐正式交付闸门与试用保护，不重构框架、不新增业务口径、不开发 Excel 导出、不自动发布至技能市场。

整改顺序：P0（REG-033-b、REG-037-a/b/c）→ 试用隔离 → P1（REG-027/035、REG-012/013、REG-008/034/035）→ 发布包清理 → 发布前验证。

## 二、P0：输出路径安全（REG-033-b）

**`scripts/bc_assemble.py`**

- 新增 `check_report_path()` 的完整写前检查，且在主流程 `preflight()` 之前执行，确保**任何案例文件写入前**完成：
  - 默认报告路径 `<out>/assemble-report.json` 与 `--report` 自定义路径；
  - 报告目标本身是符号链接（`os.path.islink` 对悬空链接同样为真）→ 拒绝；
  - 报告目标已存在但不是普通文件 → 拒绝；
  - 报告父目录 `realpath` 越出 `--out` 隔离根 → 拒绝；
  - 报告落在任一案例目录内（会覆盖 `process/library/reports` 产物）→ 拒绝；
  - 报告与 `reports/ASSEMBLY_FAILED.json` 同名 → 拒绝。
- 非法路径：非零退出（2）、**不写任何案例文件**、外部哨兵文件保持不变。
- 报告写入改为复用统一写入守卫 `_guard_write()`（写前再次核验 realpath 与符号链接），不再直接 `open()`。
- 新增 Beta 试用隔离：默认要求输出目录为空；非空目录拒绝覆盖其他运行结果，确需重跑必须显式 `--allow-overwrite`。

**其他正式脚本同类入口排查**

- `scripts/bc_preprocess.py`：输出目录及 `records_index.jsonl` / `case_scopes.json` / `summary.json` 不得是符号链接或非普通文件；目标已存在默认拒绝（`--allow-overwrite` 显式重跑）；输入文件缺失/不可读时返回 2 并给出可读错误，不抛 traceback。
- `scripts/bc_validate.py`：`--out` 报告目标不得是符号链接（含悬空链接）或非普通文件，否则退出 1。
- `scripts/bc_run_summary.py`：`--out` 视图目标不得是符号链接或非普通文件，否则退出 1。
- `scripts/bc_delivery_gate.py`：闸门报告输出拒绝符号链接。

## 三、P0：质量自检与正式交付闸门（REG-037-a/b/c）

**新增 `scripts/bc_qc.py`（严格解析与覆盖核对）**

- 支持 Markdown 表（推荐）与 JSON 两种 QC 文件。
- 每个「实际案例 × 适用检查项」必须恰有一条记录；案例 ID、检查项 ID 均按单元格**整体精确匹配**：
  - `TC-1` 不能覆盖 `TC-10`；
  - `QC-42` 不能覆盖 `QC-420` 或 `QC-42（说明）`；
  - 不做子字符串或前后文窗口匹配。
- 同一（案例，检查项）出现多条记录一律失败（`QC-DUP`），后一条 PASS 不得掩盖前一条 FAIL。
- 只有 `PASS` 放行；`FAIL`（`QC-FAIL`）、`PENDING`（`QC-PENDING`）、缺失项（`QC-MISSING`）、无理由 `N/A`（`QC-NA-NOREASON`）、未知案例（`QC-UNKNOWN-CASE`）、未知检查项（`QC-UNKNOWN-ITEM`）、运行级 `*` 代替逐案例（`QC-SCOPE`）均阻止。
- `N/A` 理由只认「发现的问题或限制」「修正/复查结果」列，占位符（`-`/`无`/`不适用` 等）不算理由。

**新增 `scripts/bc_delivery_gate.py`（正式交付闸门）**

同时核对四类条件，任一不满足即 `formal_pass=false`、退出 2：

1. 校验报告齐全：运行级 `reports/validate-all.json` 或逐案例 `reports/validate-report.json`；`fail_count=0` 且 `summary.ok=true`；运行级 `case="*"` FAIL 计入；存在 `ASSEMBLY_FAILED.json` 直接阻止（`GATE-001`）。
2. 实际案例范围：运行目录发现的案例集合与 `summary.expected_cases` 或 `--expected-cases` 完全一致，无缺失、无额外（`GATE-SCOPE`）。
3. 适用检查项：默认解析 `references/quality-checklist.md` 全部 69 个 QC 编号，也可 `--qc-items` 显式声明；为空或非法时阻止（`GATE-QC-ITEMS`）。
4. 质量自检记录：存在、可解析、逐案例逐项覆盖、PASS-only（`GATE-QC-FILE` / `GATE-QC`）。

`--mode diagnostic` 保留用于排查，但永远返回 `formal_pass=false`、`release_decision=DIAGNOSTIC_ONLY`、退出码 3，不得作为正式交付依据。

**兼容入口**：`bc_run_summary.py --qc-file` 改用同一 `bc_qc` 严格解析，原有正反例保留。

**文档同步**

- `SKILL.md`：新增 §0「Beta 试用版高优先级执行约束」（10 条 + 确定性限制）、§4.6.6「V0.1.9.3 Beta 发布前整改」、§6.1 正式交付闸门命令与 V0.1.9.3 校验码、交付前检查清单 4 项。
- `references/quality-checklist.md`：新增 QC-68（报告最终目标安全）、QC-69（正式交付闸门）；§8.3 自检模板改为含「案例」列的严格格式；新增 §8.4 正式交付闸门要求；§8.2 交付判断增加闸门强制项。
- `config/default.json`：`skill_version=V0.1.9.3`，新增 `validation.delivery_gate_script`、`validation.qc_strict_gate`、`validation.report_path_safety`。

## 四、P1：优先处理项

### REG-027 / REG-035：验证环境三态

`scripts/bc_validate.py`：

- 新增 `_resolve_verification_env()` / `_derive_verified_env_detail()`，对验证流转及其引用证据统一解析为：
  - `resolved`：唯一可归一环境，且无未归一来源；计入 `verified_environments`；
  - `conflict`：多个来源归一后指向不同环境；**不计入**已确认验证环境；
  - `unknown`：无环境信息、存在无法归一的名称、或来源不足；**不计入**。
- 环境名兼容 `canonical_name` / `name` / `raw_text`；仍支持项目 `environment_registry` 精确→别名归一。
- `RV-004` 改为对 `conflict` / `unknown` 均要求 `field_verify` 复核任务，避免把某一来源单方面当作已验证环境。
- `compute_counts` 新增内部键 `_env_issues`（不写正式契约字段），供校验与排查。

### REG-012 / REG-013：附件引用共享实现

- 新增 `scripts/bc_attach.py`，`bc_preprocess.py` 与 `bc_validate.py` 共用同一正则与提取函数。
- 修正：
  - 去掉「只有键、没有值」也命中的分支（`mediaId=` 不再算引用）；
  - 裸 `@媒体ID` 前面不能是邮箱/账号字符，避免 `user@verylongdomain` 误判；
  - 裸 ID 还必须至少含一个数字或大写字母，降低长英文单词/英文人名误判；
  - `mediaId= fileId：` 这类把下一个键名当成值的情况不再命中；
  - 键值重叠按 `(type, value)` 去重。

### REG-008 / REG-034 / REG-035：未知辅助统计

- `bc_run_summary.py` 新增「未知值汇总范围」：逐指标列出未知值所在案例，明确这些值**未计入合计、也不代表 0**。
- `bc_validate.py` 新增 `STAT-012`（WARN）：`suspect_defects` 为 `null`/`undetermined` 时，`coverage.unknown_counts` 应说明疑似缺陷的未知范围。
- `fix_actions` 三分口径（0 / 正整数 / null+note）保持不变。

## 五、发布包清理

正式包（17 个文件）已清理：

- 移除 `config/projects/offline-test.json`（含具体测试案例、真实群名/群 ID、真实环境名与案例级说明）。
- 移除 `bc_preprocess.py` 内置的「<内部群名>」群 ID 默认映射；需要按群名解析时由调用方 `--conversation-map` 显式提供。
- 移除 SKILL.md 中 `TC-002`、`TC-007` 等具体案例审查提示；`output-schema.md` 示例中的 `env-dev`、`env-alias`、`TC-A5`、`TC-008` 等改为通用脱敏示例（`example-dev`、`测试环境 A`、`CASE-A5`、`CASE-008`）。
- 移除 `bc_validate.py` 用法示例中的 `TC-A5`。
- 不包含 `test-inputs` / `expected-results` / `candidate-cases` / 开发夹具 / 历史运行 ZIP / 个人账号 / 令牌 / Cookie / 内部附件实体。
- 不依赖开发机绝对路径、历史运行目录或个人配置；`SKILL.md` 引用的规则、配置、脚本均存在。
- 新增 Python 模块（`bc_attach.py`、`bc_qc.py`、`bc_delivery_gate.py`）均只依赖标准库，已按 `python3 -I` 从解压包、非技能目录 cwd 实测入口。

## 六、兼容性影响

- `bc_assemble.py` 默认拒绝非空输出目录；旧调用若复用同一目录需加 `--allow-overwrite`（这是 Beta 试用隔离的有意变更）。
- `bc_preprocess.py` 默认拒绝覆盖已存在的三个输出文件；旧调用复用目录需加 `--allow-overwrite`。
- `bc_run_summary.py --qc-file` 由「同段出现即可」收紧为「案例 × 检查项精确匹配、PASS-only」；旧的不规范 QC 文件会由通过变为失败（修复目标）。
- `bc_validate.py` 的 `verified_environments` 在环境冲突/未归一场景下会比 V0.1.9.2 更保守（不再错误标记已验证环境）；旧单测已全部回归通过。
- 事件去重、引用映射、统计字段、正式输出文件列表未改变。

## 七、未完成 / 不在本轮范围

- **未做独立 Agent 业务验收**：本轮仅开发侧技术验证；五案例业务正确性、逐主题提取质量、事实更正语义完整性、复核覆盖语义充分性仍需独立评审。
- **BIZ-03~05 仍待业务裁定**，未擅自结论。
- **未开发 Excel 导出**、未重构整体架构、未修改冻结测试输入、未调整已确定业务统计口径、未自动发布至技能市场。
- **历史运行 ZIP（R1/R2）未取得**，未做历史产物只读重放。
- `STAT-012` 为 WARN 而非 FAIL：避免在缺少业务裁定时把合法的辅助统计未知直接阻断；正式交付仍以 QC 文件中的显式结论为准。
- Beta 包不携带在线来源专用连接器/凭证；试用默认 offline，正式采集能力以部署环境授权为准。

## 八、验证摘要

- 单元测试：**144 项全部通过**（V0.1.9.2 原有 110 项 + V0.1.9.3 新增 34 项）。
- 静态一致性：**105 项通过、0 error、0 warning**。
- 夹具自测：**25 项全部通过**。
- 发布前实际场景：11 项全部通过（空输入、无缺陷全链路、来源不可访问、部分采集缺口、重复运行拒绝、只读、解压包独立入口、泄漏扫描等）。
- 完整 69 项 QC 文件 × 逐案例闸门实测：`formal_pass=true`。
- 正式结论：**允许受限试用（ALLOW_LIMITED_TRIAL）**；依据与限制见《发布前验证报告-V0.1.9.3.md》。
