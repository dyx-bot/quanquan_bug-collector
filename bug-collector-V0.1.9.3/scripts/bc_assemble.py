#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_assemble.py — Bug Collector 结构化产物组装（V0.1.9.3）

V0.1.9.3 相对 V0.1.9.2 的定向整改（REG-033-b）：
  报告最终目标在任何案例文件写入之前统一检查：默认/自定义路径、目标符号链接（含悬空链接）、
  父目录 realpath 越界、报告落在案例目录内、与 ASSEMBLY_FAILED.json 同名；写阶段复用统一
  _guard_write() 二次核验。非法时非零退出、外部哨兵不变、案例文件零写入。

V0.1.9.2 相对 V0.1.9.1 的定向整改：
  REG-033 预检覆盖案例目录/中间目录/既有目标文件/报告目标的符号链接与越界，写阶段二次核验；
  REG-027 verified_environments 由流转+引用证据派生并支持环境注册表别名归一（--config/--project）；
  REG-026 待复核簇不计入已确认合并组（coverage.event_dedupe.confirmed_merged 不再虚增）。

V0.1.9 相对 V0.1.8 的确定性整改（只做机械处理，不判断业务语义）：
  REG-023 引用映射按「案例 × 对象类型」建立：local_key 与受支持的旧 ID 都能解析；
          不同类型的同名键互不串引；歧义引用明确报错；未知引用不补造。
  REG-028 同案例同类型的重复身份键（local_key）明确报错，不再静默复用编号；
          重复的旧事件编号（CE）按规则重新分配并 WARN，重复的其他旧编号报错。
  REG-029 候选 candidate_id 主键重复、缺失都报错，不再静默覆盖映射。
  REG-030 bugs[].occurrence_ids 始终是数组（无发生写 []）。
  REG-031 声明关联先按类型重映射再比较，合法旧引用不误报冲突。
  REG-032 reports/actual_counts.json 的 bug_ids / evidence_ids 由本案例实际对象独立导出，
          必须唯一完整；脚本同时核对 Agent 给出的统计范围。
  REG-033 写出前先对整个运行计划做预检查：重复 case_id、非法案例目录名、路径越界、
          报告路径不在本轮输出根内、输出根指向输入索引所在目录等一律拒绝，不写任何文件。
  REG-034 组装失败的产物打 NOT_VALID_FOR_DELIVERY 闸门标记；写出 mode / run_id；
          --preserve-ids 真正按声明保留旧编号（offline 模式禁用）。
  REG-027 counts.verified_environments 正式字段由验证流转派生并写出。

职责边界与 V0.1.8 相同：不判断缺陷是否成立、不做根因/去重/复发分类，语义结论原样保留。
双向关联冲突（draft 自带 candidate_ids / occurrence_ids 与推导结果不一致）只报告、
按推导值落盘并置 ok=false（退出码 3），不静默掩盖原始归属错误。

用法：
  python3 bc_assemble.py --plan plan.json --out <run_dir> [--report r.json] [--preserve-ids]

退出码：0 = 无冲突无错误；3 = 存在结构错误/双向关联冲突；2 = 输入或环境错误（未写任何案例文件）。
只依赖 Python 标准库。
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    from bc_validate import compute_counts, set_timezone, load_env_registry  # 与校验器共用同一套计数/时区/环境注册表实现
except Exception as exc:  # pragma: no cover - 部署缺失时给出明确原因
    compute_counts = None
    set_timezone = None
    load_env_registry = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None

TYPE_ORDER = ["BUG", "EV", "OC", "TR", "RV", "CAND", "CE"]
ID_KEYS = {"BUG": "bug_id", "EV": "evidence_id", "OC": "occurrence_id",
           "TR": "transition_id", "RV": "review_id", "CAND": "candidate_id",
           "CE": "event_id"}
FIELD_TYPE = {"bugs": "BUG", "evidence": "EV", "occurrences": "OC",
              "transitions": "TR", "review_queue": "RV", "candidates": "CAND",
              "context_events": "CE"}
# 引用字段 -> 目标对象类型（REG-023：只在本类型映射内解析，跨类型同名键不得串引）
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
GATE_FILE = "ASSEMBLY_FAILED.json"
# V0.1.9.2（REG-033）：本脚本会写出的全部案例内相对输出目标（预检逐个核对，防止越界/符号链接）
CASE_INTERMEDIATE_DIRS = ("process", "library", "reports")
CASE_OUTPUT_FILES = (
    ("process", "filter_results.jsonl"),
    ("process", "candidates.jsonl"),
    ("process", "match_results.json"),
    ("process", "context_events.jsonl"),
    ("library", "bugs.json"),
    ("library", "evidence.json"),
    ("library", "occurrences.json"),
    ("library", "transitions.jsonl"),
    ("library", "review_queue.json"),
    ("reports", "actual_counts.json"),
)


class PlanError(Exception):
    pass


class Assembler:
    def __init__(self, plan, out_dir, preserve_ids=False, env_registry=None, allow_overwrite=False):
        self.plan = plan
        self.run_id = plan.get("run_id")
        self.mode = (plan.get("mode") or "offline").lower()
        self.out_dir = os.path.abspath(out_dir)
        self.preserve_ids = bool(preserve_ids)
        self.env_registry = env_registry
        self.allow_overwrite = bool(allow_overwrite)
        self.counters = {t: 0 for t in TYPE_ORDER}
        # case_id -> {TYPE: {local_key: new_id}}；仅身份键命名空间（REG-023 V0.1.9.1）
        self.cmaps = {}
        # case_id -> {TYPE: {old_id: (new_id, local_key)}}；旧 ID 引用别名命名空间
        self.alias_map = {}
        # (case_id, TYPE) -> [(local_key, new_id, old_id)]，待 build_aliases 处理
        self._pending_alias = {}
        # case_id -> {TYPE: {key: True}} 同一键指向多个对象时为歧义
        self.ambiguous = {}
        self.registered = {}   # case_id -> {TYPE: {local_key: True}}
        self.report = {"run_id": self.run_id, "mode": self.mode, "version": "V0.1.9.3",
                       "ok": True, "deliverable": True, "cases": {}, "summary": {}, "plan_errors": []}
        self.totals = {"cases": 0, "bugs": 0, "evidence": 0, "occurrences": 0,
                       "candidates": 0, "context_events": 0, "transitions": 0,
                       "review_queue": 0, "conflicts": 0, "errors": 0}

    # ---------- 报告 ----------
    def case_report(self, case_id):
        return self.report["cases"].setdefault(case_id, {"allocated": {}, "derived": {},
                                                         "conflicts": [], "errors": [], "warnings": []})

    def error(self, case_id, code, message, detail=None):
        self.case_report(case_id)["errors"].append({"code": code, "message": message, "detail": detail})
        self.totals["errors"] += 1
        self.report["ok"] = False
        self.report["deliverable"] = False

    def conflict(self, case_id, code, message, detail=None):
        self.case_report(case_id)["conflicts"].append({"code": code, "message": message, "detail": detail})
        self.totals["conflicts"] += 1
        self.report["ok"] = False
        self.report["deliverable"] = False

    def warn(self, case_id, code, message, detail=None):
        self.case_report(case_id)["warnings"].append({"code": code, "message": message, "detail": detail})

    def plan_error(self, code, message, detail=None):
        self.report["plan_errors"].append({"code": code, "message": message, "detail": detail})

    # ---------- 计划预检查（REG-033） ----------
    def preflight(self):
        """写出任何文件之前检查整个运行计划；返回可执行的案例列表。"""
        if not self.run_id or not isinstance(self.run_id, str):
            raise PlanError("plan.run_id 不能为空")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", self.run_id):
            raise PlanError("plan.run_id 含非法字符：%r" % self.run_id)
        cases = self.plan.get("cases")
        if not isinstance(cases, list) or not cases:
            raise PlanError("plan.cases 必须是非空数组（拒绝空运行）")
        if self.preserve_ids and self.mode == "offline":
            raise PlanError("--preserve-ids 与 offline 模式互斥：离线必须使用 offline-<run_id>-<TYPE>-<NNNN> 临时编号")
        if not os.path.isabs(self.out_dir):
            raise PlanError("输出根目录必须是绝对路径")
        if os.path.exists(os.path.join(self.out_dir, "records_index.jsonl")):
            raise PlanError("输出根目录指向原始输入索引所在目录（禁止覆盖输入）：%s" % self.out_dir)
        if os.path.exists(os.path.join(self.out_dir, GATE_FILE)):
            raise PlanError("输出根目录已有上一轮失败标记 %s，请使用新的隔离目录" % GATE_FILE)
        # V0.1.9.3 Beta 试用隔离：默认要求本轮使用新的/空的输出目录，不覆盖其他运行结果；
        # 确需在原目录重跑时必须显式 --allow-overwrite。
        if os.path.isdir(self.out_dir) and not self.allow_overwrite:
            entries = [x for x in os.listdir(self.out_dir) if x not in (".", "..")]
            if entries:
                raise PlanError("输出目录非空，拒绝覆盖其他运行结果；请使用新的隔离目录，"
                                "或显式 --allow-overwrite：%s" % self.out_dir)
        elif os.path.exists(self.out_dir) and not os.path.isdir(self.out_dir):
            raise PlanError("输出路径已存在且不是目录：%s" % self.out_dir)
        seen = {}
        for idx, case in enumerate(cases):
            if not isinstance(case, dict):
                raise PlanError("cases[%d] 不是对象" % idx)
            cid = case.get("case_id")
            if not cid or not isinstance(cid, str):
                raise PlanError("cases[%d] 缺少 case_id" % idx)
            if not CASE_ID_RE.match(cid):
                raise PlanError("案例目录名非法（只允许字母数字与 ._-，且不得以点开头）：%r" % cid)
            if cid in seen:
                raise PlanError("重复的 case_id：%s（拒绝覆盖先前案例结果）" % cid)
            seen[cid] = idx
            # V0.1.9.2（REG-033）：对整个案例输出计划做统一安全预检——
            # 案例目录、中间目录（process/library/reports）、既有目标文件及其符号链接，
            # 以及本案例报告目标（reports/actual_counts.json）都必须落在本轮隔离输出根内。
            case_dir = os.path.join(self.out_dir, cid)
            self._assert_within_root(case_dir, "案例输出目录")
            if os.path.islink(case_dir):
                raise PlanError("案例输出目录是符号链接（可能越界写入，拒绝执行）：%s" % case_dir)
            for sub in CASE_INTERMEDIATE_DIRS:
                subp = os.path.join(case_dir, sub)
                if os.path.islink(subp):
                    raise PlanError("案例中间目录是符号链接（可能越界写入，拒绝执行）：%s" % subp)
                self._assert_within_root(subp, "案例中间目录")
            for sub, fname in CASE_OUTPUT_FILES:
                tp = os.path.join(case_dir, sub, fname)
                if os.path.islink(tp):
                    raise PlanError("目标文件是符号链接（可能越界写入，拒绝执行）：%s" % tp)
                self._assert_within_root(tp, "案例目标文件")
            for f in ("filter_results", "candidates", "bugs", "evidence", "occurrences",
                      "transitions", "review_queue", "context_events"):
                v = case.get(f)
                if v is not None and not isinstance(v, list):
                    raise PlanError("%s.%s 必须是数组" % (cid, f))
            mr = case.get("match_results")
            if mr is not None and not isinstance(mr, dict):
                raise PlanError("%s.match_results 必须是对象" % cid)
            out_override = case.get("output_dir")
            if out_override:
                raise PlanError("%s 不允许自带 output_dir（输出位置由 --out 决定，避免越界写入）" % cid)
        return [c for c in cases]

    def check_report_path(self, report_path):
        """REG-033-b（V0.1.9.3）：报告最终目标在任何案例文件写入前完成统一安全检查。

        检查项：默认路径与自定义路径、目标本身符号链接（含悬空链接）、目标父目录 realpath 越界、
        目标落在某个案例目录内（会覆盖案例产物）、目标与组装失败闸门文件同名。
        """
        rp = os.path.abspath(report_path)
        root = os.path.realpath(self.out_dir)
        # 目标本身是符号链接（islink 对悬空链接同样为 True）：一律拒绝，避免通过链接写到根外。
        if os.path.islink(rp):
            raise PlanError("报告目标是符号链接（含悬空链接，可能越界写入，拒绝执行）：%s" % rp)
        if os.path.exists(rp) and not os.path.isfile(rp):
            raise PlanError("报告目标已存在且不是普通文件（拒绝执行）：%s" % rp)
        parent = os.path.realpath(os.path.dirname(rp))
        try:
            if os.path.commonpath([root, parent]) != root:
                raise PlanError("报告路径父目录解析到本轮输出根之外（越界写入，拒绝执行）：%s" % rp)
        except ValueError:
            raise PlanError("报告路径与本轮输出根不在同一路径层级，拒绝执行：%s" % rp)
        real_rp = os.path.realpath(rp)
        # 报告不得写进任何案例目录，避免覆盖 process/library/reports 产物。
        cases = self.plan.get("cases") if isinstance(self.plan, dict) else None
        for case in cases or []:
            if not isinstance(case, dict) or not case.get("case_id"):
                continue
            case_dir = os.path.realpath(os.path.join(self.out_dir, str(case["case_id"])))
            try:
                if os.path.commonpath([case_dir, real_rp]) == case_dir:
                    raise PlanError("报告路径落在案例输出目录内（会覆盖案例产物，拒绝执行）：%s" % rp)
            except ValueError:
                pass
        # 不得与组装失败闸门文件同名，否则失败标记会被报告覆盖。
        if os.path.basename(real_rp) == GATE_FILE and \
                os.path.realpath(os.path.dirname(real_rp)) == os.path.realpath(os.path.join(self.out_dir, "reports")):
            raise PlanError("报告路径与组装失败闸门文件冲突，拒绝执行：%s" % rp)
        return rp

    def _assert_within_root(self, path, label="输出路径"):
        """REG-033：路径解析（含符号链接）后必须落在本轮隔离输出根内，否则拒绝。"""
        root = os.path.realpath(self.out_dir)
        if os.path.islink(path) and os.path.realpath(path) != root and \
                os.path.commonpath([root, os.path.realpath(path)]) != root:
            raise PlanError("%s解析到输出根之外（符号链接越界，拒绝执行）：%s" % (label, path))
        parent = os.path.realpath(os.path.dirname(path))
        try:
            if os.path.commonpath([root, parent]) != root:
                raise PlanError("%s目录解析到输出根之外（越界写入，拒绝执行）：%s" % (label, path))
        except ValueError:
            raise PlanError("%s与输出根不在同一路径层级，拒绝执行：%s" % (label, path))
        return path

    # ---------- 编号（REG-023 V0.1.9.1：身份键与旧 ID 别名分命名空间） ----------
    def _bucket(self, case_id, type_code):
        """对象身份键命名空间：local_key -> new_id。"""
        return self.cmaps.setdefault(case_id, {}).setdefault(type_code, {})

    def _alias(self, case_id, type_code):
        """引用别名命名空间：旧 ID -> (new_id, 所属 local_key)。"""
        return getattr(self, "alias_map", {}).setdefault(case_id, {}).setdefault(type_code, {})

    def _amb(self, case_id, type_code):
        return self.ambiguous.setdefault(case_id, {}).setdefault(type_code, set())

    def _new_id(self, type_code):
        self.counters[type_code] += 1
        n = self.counters[type_code]
        if type_code == "CAND":
            return "CAND-%s-%04d" % (self.run_id, n)
        if type_code == "CE":
            return "CE-%s-%04d" % (self.run_id, n)
        if self.mode == "offline" and not self.preserve_ids:
            return "offline-%s-%s-%04d" % (self.run_id, type_code, n)
        prefix = (self.plan.get("numbering") or {}).get("prefix")
        if not prefix:
            raise PlanError("非 offline 模式必须提供 numbering.prefix 或 --preserve-ids")
        return "%s-%04d" % (prefix, n)

    def alloc(self, case_id, type_code, key):
        """按身份键分配编号；同一 (case,type,key) 重复调用返回同一编号。"""
        m = self._bucket(case_id, type_code)
        if key in m:
            return m[key]
        new_id = self._new_id(type_code)
        m[key] = new_id
        return new_id

    def register(self, case_id, type_code, obj, index):
        """为一对象分配身份编号，并暂存旧 ID 供 build_aliases 建立引用别名。

        身份键（local_key）与旧 ID 别名是两个命名空间：身份键绝不与别名共用同一字典，
        避免「对象 A 的旧 ID」与「对象 B 的 local_key」同值时两对象被分配同一编号。
        """
        local_key = obj.get("local_key")
        if local_key is None:
            local_key = obj.get(ID_KEYS[type_code])
        if local_key is None:
            local_key = "#%d" % index
            self.warn(case_id, "ASM-KEY-000", "对象缺少 local_key 与旧编号，已按位置编号", {
                "type": type_code, "index": index, "new_id": None})
        local_key = str(local_key)
        old = obj.get(ID_KEYS[type_code])
        reg = self.registered.setdefault(case_id, {}).setdefault(type_code, {})
        if local_key in reg:
            # REG-028：同案例同类型重复身份键必须报错，不得静默复用编号
            self.error(case_id, "ASM-DUP-KEY", "同案例同类型重复对象身份键（local_key），拒绝复用编号", {
                "type": type_code, "local_key": local_key, "index": index,
                "first_index": reg[local_key]})
            new_id = self._new_id(type_code)  # 仍给独立编号，避免两对象共享同一 ID 掩盖问题
            obj[ID_KEYS[type_code]] = new_id
            return new_id
        reg[local_key] = index
        if self.preserve_ids and old:
            new_id = str(old)
            if new_id in set(self._bucket(case_id, type_code).values()):
                self.error(case_id, "ASM-DUP-ID", "preserve-ids 模式下旧编号重复", {
                    "type": type_code, "id": new_id})
            self._bucket(case_id, type_code)[local_key] = new_id
        else:
            new_id = self.alloc(case_id, type_code, local_key)
        obj[ID_KEYS[type_code]] = new_id
        self._pending_alias.setdefault((case_id, type_code), []).append((local_key, new_id, old))
        return new_id

    def build_aliases(self, case_id):
        """在全部对象分配身份编号后建立旧 ID -> 新编号别名，并检测碰撞/歧义（REG-023）。

        - 旧 ID 与**另一对象**的 local_key 同值 → 引用键歧义，显式报错（ASM-AMBIG），不得让两对象共用编号；
        - 同案例同类型旧编号重复 → 非 CE 报 ASM-DUP-OLD，CE 允许重分配并 WARN（ASM-CE-001）。
        """
        for (cid, type_code), rows in list(self._pending_alias.items()):
            if cid != case_id:
                continue
            identmap = self._bucket(case_id, type_code)
            aliasmap = self._alias(case_id, type_code)
            amb = self._amb(case_id, type_code)
            for local_key, new_id, old in rows:
                if old in (None, ""):
                    continue
                okey = str(old)
                if okey == local_key:
                    continue  # 身份键即旧编号，无需别名
                # 同类型旧编号重复
                if okey in aliasmap and aliasmap[okey][0] != new_id:
                    if type_code == "CE":
                        self.warn(case_id, "ASM-CE-001", "event_id 重复，已按整轮唯一序列重新分配", {
                            "old_event_id": okey, "new_event_id": new_id})
                        amb.add(okey)
                        aliasmap.pop(okey, None)
                        continue
                    self.error(case_id, "ASM-DUP-OLD", "同案例内旧编号重复（会造成编号重复/引用歧义）", {
                        "type": type_code, "old_id": okey,
                        "objects": [aliasmap[okey][1], local_key]})
                    amb.add(okey)
                    aliasmap.pop(okey, None)
                    continue
                aliasmap[okey] = (new_id, local_key)
                # 旧编号与另一对象的身份键冲突 → 歧义
                if okey in identmap and identmap[okey] != new_id:
                    self.error(case_id, "ASM-AMBIG",
                               "对象身份键与另一对象的旧编号别名同值（引用键歧义，拒绝复用编号）", {
                                   "type": type_code, "key": okey,
                                   "identity_of": identmap[okey], "alias_of": new_id})
                    amb.add(okey)
            self._pending_alias.pop((cid, type_code), None)

    def assign_objects(self, case_id, case):
        alloc_rep = self.case_report(case_id)["allocated"]
        for field in ("bugs", "evidence", "occurrences", "transitions", "review_queue",
                      "candidates", "context_events"):
            type_code = FIELD_TYPE[field]
            for i, obj in enumerate(case.get(field) or []):
                if not isinstance(obj, dict):
                    self.error(case_id, "ASM-INPUT", "%s[%d] 不是对象" % (field, i))
                    continue
                new_id = self.register(case_id, type_code, obj, i)
                alloc_rep[new_id] = "%s::%s" % (case_id, obj.get("local_key") or "")
        self.build_aliases(case_id)

    # ---------- 引用重写（REG-023 / REG-031） ----------
    def ref(self, case_id, value, type_code, kind):
        """按目标类型解析引用：先身份键、后旧 ID 别名；歧义/未知一律报错，不原样保留后宣称成功。"""
        if value is None:
            return None
        key = str(value)
        amb = self._amb(case_id, type_code)
        if key in amb:
            self.error(case_id, "ASM-REF-AMBIG", "引用键在本类型内指向多个对象（身份键与旧 ID 别名碰撞，歧义）", {
                "kind": kind, "ref": value, "target_type": type_code})
            return value
        identmap = self._bucket(case_id, type_code)
        if key in identmap:
            return identmap[key]
        aliasmap = self._alias(case_id, type_code)
        if key in aliasmap:
            return aliasmap[key][0]
        self.error(case_id, "ASM-REF", "存在无法映射的引用（未补造）", {
            "kind": kind, "ref": value, "target_type": type_code})
        return value

    def ref_list(self, case_id, values, type_code, kind):
        return [self.ref(case_id, v, type_code, kind) for v in (values or [])]

    def rewrite_refs(self, case_id, case):
        for b in case.get("bugs") or []:
            if not isinstance(b, dict):
                continue
            b["evidence_ids"] = self.ref_list(case_id, b.get("evidence_ids"), "EV", "bug.evidence_ids")
            for a in b.get("fact_anchors") or []:
                if isinstance(a, dict) and a.get("evidence_id"):
                    a["evidence_id"] = self.ref(case_id, a["evidence_id"], "EV", "bug.fact_anchors.evidence_id")
            for rel in b.get("related") or []:
                if isinstance(rel, dict) and rel.get("bug_id"):
                    rel["bug_id"] = self.ref(case_id, rel["bug_id"], "BUG", "bug.related.bug_id")
            if isinstance(b.get("merge"), dict) and b["merge"].get("merged_into"):
                b["merge"]["merged_into"] = self.ref(case_id, b["merge"]["merged_into"], "BUG", "bug.merge.merged_into")
            for t in b.get("mr_refs") or []:
                if isinstance(t, dict) and t.get("evidence_id"):
                    t["evidence_id"] = self.ref(case_id, t["evidence_id"], "EV", "bug.mr_refs.evidence_id")
            if b.get("occurrence_ids") is not None:
                b["occurrence_ids"] = self.ref_list(case_id, b.get("occurrence_ids"), "OC", "bug.occurrence_ids")
        for e in case.get("evidence") or []:
            if not isinstance(e, dict):
                continue
            for link in e.get("bug_links") or []:
                if isinstance(link, dict) and link.get("bug_id"):
                    link["bug_id"] = self.ref(case_id, link["bug_id"], "BUG", "evidence.bug_links.bug_id")
            for f in ("supersedes", "superseded_by"):
                if e.get(f):
                    e[f] = self.ref(case_id, e[f], "EV", "evidence." + f)
        for o in case.get("occurrences") or []:
            if not isinstance(o, dict):
                continue
            o["bug_id"] = self.ref(case_id, o.get("bug_id"), "BUG", "occurrence.bug_id")
            o["evidence_ids"] = self.ref_list(case_id, o.get("evidence_ids"), "EV", "occurrence.evidence_ids")
        for t in case.get("transitions") or []:
            if not isinstance(t, dict):
                continue
            t["bug_id"] = self.ref(case_id, t.get("bug_id"), "BUG", "transition.bug_id")
            t["evidence_ids"] = self.ref_list(case_id, t.get("evidence_ids"), "EV", "transition.evidence_ids")
        for r in case.get("review_queue") or []:
            if not isinstance(r, dict):
                continue
            for f, t in (("bug_id", "BUG"), ("occurrence_id", "OC"), ("evidence_id", "EV")):
                if r.get(f):
                    r[f] = self.ref(case_id, r[f], t, "review." + f)
            # V0.1.9.1（REG-035）：复核任务的 candidate_snapshot.candidate_id 同步按候选类型重写
            snap = r.get("candidate_snapshot")
            if isinstance(snap, dict) and snap.get("candidate_id"):
                snap["candidate_id"] = self.ref(case_id, snap["candidate_id"], "CAND",
                                                "review.candidate_snapshot.candidate_id")
        for item in (case.get("match_results") or {}).get("items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("candidate_id") is not None:
                item["candidate_id"] = self.ref(case_id, item["candidate_id"], "CAND", "match.candidate_id")
            if item.get("target_bug_id"):
                item["target_bug_id"] = self.ref(case_id, item["target_bug_id"], "BUG", "match.target_bug_id")
        for ev in case.get("context_events") or []:
            if not isinstance(ev, dict):
                continue
            ev["evidence_ids"] = self.ref_list(case_id, ev.get("evidence_ids"), "EV", "context_event.evidence_ids")
        for c in case.get("candidates") or []:
            if not isinstance(c, dict):
                continue
            for t in c.get("mr_refs") or []:
                if isinstance(t, dict) and t.get("evidence_id"):
                    t["evidence_id"] = self.ref(case_id, t["evidence_id"], "EV", "candidate.mr_refs.evidence_id")

    # ---------- 双向关联 ----------
    def derive_candidate_links(self, case_id, case):
        filters = case.get("filter_results") or []
        rows = {}
        for line in filters:
            if not isinstance(line, dict):
                continue
            sk = line.get("source_key")
            if sk:
                rows.setdefault(sk, []).append(line)
        derived = {sk: [] for sk in rows}
        for c in case.get("candidates") or []:
            if not isinstance(c, dict):
                continue
            cid = c.get("candidate_id")
            refs = [sk for sk in (c.get("source_refs") or []) if sk]
            if not refs:
                self.error(case_id, "ASM-CAND-001", "候选缺少 source_refs，无法建立产生来源", {"candidate_id": cid})
                continue
            for sk in refs:
                if sk not in rows:
                    self.error(case_id, "ASM-CAND-002", "候选来源不在本案例筛选记录中（不自动补建筛选行）",
                               {"candidate_id": cid, "source_key": sk})
                    continue
                decisions = [r.get("filter_decision") for r in rows[sk]]
                if "candidate" not in decisions:
                    self.error(case_id, "ASM-CAND-003",
                               "候选来源记录的筛选结论不是 candidate（辅助记录不得写成产生来源）",
                               {"candidate_id": cid, "source_key": sk, "decisions": decisions})
                    continue
                derived[sk].append(cid)
        for sk, lines in rows.items():
            want = sorted(set(derived.get(sk, [])))
            for line in lines:
                if line.get("candidate_ids") is None:
                    line["candidate_ids"] = want
                    continue
                # REG-031：声明值先按类型重映射，再比较
                declared = []
                for x in line.get("candidate_ids") or []:
                    m = self._bucket(case_id, "CAND")
                    declared.append(m.get(str(x), x))
                if sorted(set(declared)) != want:
                    self.conflict(case_id, "ASM-LINK-001",
                                  "filter_results.candidate_ids 与 candidates.source_refs 推导结果不一致",
                                  {"source_key": sk, "declared": declared, "derived": want})
                line["candidate_ids"] = want
        self.case_report(case_id)["derived"]["candidate_ids"] = derived

    def derive_occurrence_links(self, case_id, case):
        derived = {}
        for o in case.get("occurrences") or []:
            if isinstance(o, dict):
                derived.setdefault(o.get("bug_id"), []).append(o)
        for b in case.get("bugs") or []:
            if not isinstance(b, dict):
                continue
            bid = b.get("bug_id")
            group = derived.get(bid, [])
            ordered = sorted(group, key=lambda x: str(x.get("observed_at") or ""))
            want = [o.get("occurrence_id") for o in ordered if o.get("occurrence_id")]
            declared = b.get("occurrence_ids")
            if declared is not None and sorted(map(str, declared)) != sorted(map(str, want)):
                self.conflict(case_id, "ASM-LINK-002",
                              "bugs.occurrence_ids 与 occurrences.bug_id 推导结果不一致",
                              {"bug_id": bid, "declared": declared, "derived": want})
            b["occurrence_ids"] = want  # REG-030：始终为数组
            self.case_report(case_id)["derived"].setdefault("occurrence_ids", {})[bid] = want
        known_bugs = {b.get("bug_id") for b in (case.get("bugs") or []) if isinstance(b, dict)}
        for o in case.get("occurrences") or []:
            if isinstance(o, dict) and o.get("bug_id") not in known_bugs:
                self.error(case_id, "ASM-OCC-001", "occurrence.bug_id 指向不存在的缺陷（不自动改挂）",
                           {"occurrence_id": o.get("occurrence_id"), "bug_id": o.get("bug_id")})

    # ---------- 文件写出 ----------
    def _guard_write(self, path):
        """REG-033：写阶段再次核验实际目标落在输出根内且目标本身不是越界符号链接。"""
        self._assert_within_root(path, "写目标")
        if os.path.islink(path):
            raise PlanError("写目标是符号链接（可能越界写入，拒绝执行）：%s" % path)

    def dump_json(self, path, obj):
        self._guard_write(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=False)

    def dump_jsonl(self, path, rows):
        self._guard_write(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=False) + "\n")

    def write_case(self, case_id, case):
        root = os.path.join(self.out_dir, case_id)
        self.dump_jsonl(os.path.join(root, "process", "filter_results.jsonl"), case.get("filter_results") or [])
        self.dump_jsonl(os.path.join(root, "process", "candidates.jsonl"), case.get("candidates") or [])
        self.dump_json(os.path.join(root, "process", "match_results.json"), case.get("match_results") or {"items": []})
        self.dump_jsonl(os.path.join(root, "process", "context_events.jsonl"), case.get("context_events") or [])
        self.dump_json(os.path.join(root, "library", "bugs.json"), case.get("bugs") or [])
        self.dump_json(os.path.join(root, "library", "evidence.json"), case.get("evidence") or [])
        self.dump_json(os.path.join(root, "library", "occurrences.json"), case.get("occurrences") or [])
        self.dump_jsonl(os.path.join(root, "library", "transitions.jsonl"), case.get("transitions") or [])
        self.dump_json(os.path.join(root, "library", "review_queue.json"), case.get("review_queue") or [])

    def build_counts(self, case_id, case):
        if compute_counts is None:
            self.error(case_id, "ASM-COUNTS", "无法导入 bc_validate.compute_counts", {"error": str(_IMPORT_ERROR)})
            return
        counts, missing_bugs, missing_ev, dedupe = compute_counts(
            case.get("bugs") or [], case.get("evidence") or [], case.get("occurrences") or [],
            case.get("transitions") or [], case.get("context_events") or [],
            env_registry=self.env_registry)
        if missing_bugs:
            self.error(case_id, "ASM-STAT", "bugs 内部引用不存在", {"bug_ids": missing_bugs})
        if missing_ev:
            self.error(case_id, "ASM-STAT", "evidence 引用不存在", {"evidence_ids": missing_ev})
        extra = case.get("actual_counts_extra") or {}
        bug_ids = [b.get("bug_id") for b in (case.get("bugs") or []) if isinstance(b, dict) and b.get("bug_id")]
        dup_bug = sorted({i for i in bug_ids if bug_ids.count(i) > 1})
        if dup_bug:
            self.error(case_id, "ASM-STAT-001", "缺陷编号重复（统计会膨胀）", {"bug_ids": dup_bug})
        ev_ids = []
        seen_ev = set()
        for b in case.get("bugs") or []:
            if not isinstance(b, dict):
                continue
            for eid in b.get("evidence_ids") or []:
                if eid and eid not in seen_ev:
                    seen_ev.add(eid)
                    ev_ids.append(eid)
        unknown_ev = [e for e in ev_ids if e not in {x.get("evidence_id") for x in (case.get("evidence") or [])}]
        if unknown_ev:
            self.error(case_id, "ASM-STAT-002", "统计证据清单包含不存在的证据", {"evidence_ids": unknown_ev})

        verified = counts.get("_verified_environments") or []
        if "verified_environments" in extra:
            declared_env = extra["verified_environments"]
            if verified and isinstance(declared_env, list) and set(declared_env) != set(verified):
                self.error(case_id, "ASM-ENV", "声明的 verified_environments 与验证流转推导不一致", {
                    "declared": declared_env, "derived": verified})
        if verified:
            env_value = verified
        else:
            env_value = "未知（无 lifecycle 到 verified_fixed/closed 的验证流转，或环境无法归一）"

        entry = {
            "case_id": case_id,
            "run_id": self.run_id,
            "mode": self.mode,
            "bug_ids": bug_ids,
            "evidence_ids": ev_ids,
            "counts": {k: v for k, v in counts.items() if not k.startswith("_")},
        }
        entry["counts"]["verified_environments"] = env_value
        # V0.1.9.1（REG-026）：存在事件去重歧义时 independent_occurrences 必须为 null（不得强给确定数）
        pending = dedupe.get("pending") or []
        merged_groups = dedupe.get("merged_groups") or []
        if pending:
            entry["counts"]["independent_occurrences"] = None
        # 语义字段只搬运：coverage / fix_actions / fix_actions_note 必须由 Agent 提供，脚本不生成
        for k in ("coverage", "fix_actions", "fix_actions_note", "meta"):
            if k in extra:
                entry["counts"][k] = extra[k]
            elif k != "meta":
                self.warn(case_id, "ASM-COV-001", "未提供 %s，脚本不代为填写（校验会相应报出）" % k)
        # V0.1.9.1（REG-026）：事件去重的合并组数/待复核数由确定性结果派生并写入 coverage.event_dedupe，
        # 保证「合法的不确定性草稿」可被正确组装（其余覆盖要素仍由 Agent 提供，脚本不编造）。
        cov = entry["counts"].get("coverage")
        if isinstance(cov, dict):
            ed = cov.setdefault("event_dedupe", {})
            if isinstance(ed, dict):
                if ed.get("confirmed_merged") not in (None, len(merged_groups)):
                    self.warn(case_id, "ASM-COV-002", "coverage.event_dedupe.confirmed_merged 与实际合并组数不一致，按派生值写入", {
                        "declared": ed.get("confirmed_merged"), "derived": len(merged_groups)})
                if ed.get("pending_review") not in (None, len(pending)):
                    self.warn(case_id, "ASM-COV-002", "coverage.event_dedupe.pending_review 与实际待复核数不一致，按派生值写入", {
                        "declared": ed.get("pending_review"), "derived": len(pending)})
                ed["confirmed_merged"] = len(merged_groups)
                ed["pending_review"] = len(pending)
        # V0.1.9.1（REG-034）：负数的 fix_actions 不是合法计数
        fa = entry["counts"].get("fix_actions")
        if isinstance(fa, int) and not isinstance(fa, bool) and fa < 0:
            self.error(case_id, "ASM-FIX-NEG", "fix_actions 不能为负数（已知无动作写 0，未知写 null+说明）", {"fix_actions": fa})
        self.dump_json(os.path.join(self.out_dir, case_id, "reports", "actual_counts.json"), {
            "run_id": self.run_id,
            "mode": self.mode,
            "cases": {case_id: entry},
        })
        rep = self.case_report(case_id)
        rep["derived"]["dedupe"] = dedupe

    # ---------- 主流程 ----------
    def run(self):
        """执行组装。前置检查失败抛 PlanError（不写任何文件）。"""
        cases = self.preflight()
        seen_ids = {}
        for idx, case in enumerate(cases):
            case_id = case["case_id"]
            self.totals["cases"] += 1
            self.case_report(case_id)
            self.assign_objects(case_id, case)
            self.rewrite_refs(case_id, case)
            self.derive_candidate_links(case_id, case)
            self.derive_occurrence_links(case_id, case)
            self.write_case(case_id, case)
            self.build_counts(case_id, case)
            for field, key in (("bugs", "bug_id"), ("evidence", "evidence_id"),
                               ("occurrences", "occurrence_id"), ("candidates", "candidate_id"),
                               ("context_events", "event_id"), ("transitions", "transition_id"),
                               ("review_queue", "review_id")):
                for obj in case.get(field) or []:
                    if isinstance(obj, dict):
                        v = obj.get(key)
                        if v:
                            seen_ids.setdefault(v, set()).add(case_id)
            for f in ("bugs", "evidence", "occurrences", "candidates", "context_events",
                      "transitions", "review_queue"):
                self.totals[f] += len(case.get(f) or [])
        for v, case_set in seen_ids.items():
            if len(case_set) > 1:
                self.error(sorted(case_set)[0], "ASM-UNIQUE", "对象编号跨案例重复", {"id": v, "cases": sorted(case_set)})
        self.report["summary"] = self.totals
        if not self.report["ok"]:
            self.mark_failed()
        return 0 if self.report["ok"] else 3

    def mark_failed(self):
        """REG-034：失败的组装产物打闸门标记，不得被下游认定为有效交付。"""
        self.dump_json(os.path.join(self.out_dir, "reports", GATE_FILE), {
            "ok": False,
            "deliverable": False,
            "run_id": self.run_id,
            "message": "组装存在错误或双向关联冲突；本目录产物仅作诊断，不得作为有效交付或校验输入",
            "errors": self.totals["errors"],
            "conflicts": self.totals["conflicts"],
        })


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 结构化产物组装（V0.1.9.3）")
    ap.add_argument("--plan", required=True, help="语义草稿 plan.json")
    ap.add_argument("--out", required=True, help="本轮输出根目录（隔离目录，绝对路径）")
    ap.add_argument("--report", help="汇总报告路径（默认 <out>/assemble-report.json，必须位于 --out 内）")
    ap.add_argument("--preserve-ids", action="store_true",
                    help="非 offline 模式下按 plan 已有编号原样保留（offline 模式禁用，避免与临时编号冲突）")
    ap.add_argument("--timezone", default="Asia/Shanghai",
                    help="项目时区（事件去重时间归一，默认 Asia/Shanghai；非法时区直接报错）")
    ap.add_argument("--config", help="默认配置 config/default.json（含 environment_registry，用于 verified_environments 别名归一）")
    ap.add_argument("--project", help="项目配置 config/projects/<p>.json（环境注册表与默认合并）")
    args = ap.parse_args()
    try:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "plan 读取失败: %s" % e}, ensure_ascii=False))
        return 2
    # V0.1.9.1（REG-026）：时区非法必须报错，不得与校验器产生不同去重结果
    if set_timezone is not None:
        try:
            set_timezone(args.timezone)
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e), "written": False}, ensure_ascii=False))
            return 2
    env_registry = load_env_registry(args.config, args.project) if load_env_registry else None
    asm = Assembler(plan, args.out, args.preserve_ids, env_registry=env_registry)
    # V0.1.9.1（REG-033）：报告路径写前预检，越界时不写任何案例文件
    report_path = args.report or os.path.join(args.out, "assemble-report.json")
    try:
        report_path = asm.check_report_path(report_path)
    except PlanError as e:
        print(json.dumps({"ok": False, "error": str(e), "written": False}, ensure_ascii=False))
        return 2
    try:
        code = asm.run()
    except PlanError as e:
        asm.report["ok"] = False
        asm.report["deliverable"] = False
        asm.plan_error("ASM-PLAN", str(e))
        asm.report["summary"] = asm.totals
        print(json.dumps({"ok": False, "error": str(e), "written": False}, ensure_ascii=False))
        return 2
    except Exception as e:
        asm.report["ok"] = False
        asm.report["deliverable"] = False
        asm.plan_error("ASM-ENV", str(e))
        print(json.dumps({"ok": False, "error": str(e), "written": False}, ensure_ascii=False))
        return 2
    # REG-033-b：报告写入复用统一写入守卫（写前再次核验，防止预检后被替换成符号链接）。
    try:
        asm._guard_write(report_path)
        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(asm.report, f, ensure_ascii=False, indent=2)
    except PlanError as e:
        print(json.dumps({"ok": False, "error": str(e), "written": False}, ensure_ascii=False))
        return 2
    except Exception as e:
        print(json.dumps({"ok": False, "error": "报告写入失败: %s" % e, "written": False},
                         ensure_ascii=False))
        return 2
    print(json.dumps(asm.report["summary"], ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
