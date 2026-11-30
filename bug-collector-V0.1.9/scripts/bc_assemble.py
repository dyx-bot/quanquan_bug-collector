#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_assemble.py — Bug Collector 结构化产物组装（V0.1.9）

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
    from bc_validate import compute_counts  # 与校验器共用同一套计数实现
except Exception as exc:  # pragma: no cover - 部署缺失时给出明确原因
    compute_counts = None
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


class PlanError(Exception):
    pass


class Assembler:
    def __init__(self, plan, out_dir, preserve_ids=False):
        self.plan = plan
        self.run_id = plan.get("run_id")
        self.mode = (plan.get("mode") or "offline").lower()
        self.out_dir = os.path.abspath(out_dir)
        self.preserve_ids = bool(preserve_ids)
        self.counters = {t: 0 for t in TYPE_ORDER}
        # case_id -> {TYPE: {key: new_id}}；key = local_key 或旧 ID
        self.cmaps = {}
        # case_id -> {TYPE: {key: True}} 同一键指向多个对象时为歧义
        self.ambiguous = {}
        self.registered = {}   # case_id -> {TYPE: {local_key: True}}
        self.report = {"run_id": self.run_id, "mode": self.mode, "version": "V0.1.9",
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
        rp = os.path.abspath(report_path)
        root = os.path.realpath(self.out_dir)
        real = os.path.realpath(os.path.dirname(rp))
        if os.path.commonpath([root, real]) != root:
            raise PlanError("报告路径必须位于本轮输出根目录内（拒绝写入原始输入/历史产物/正式库）：%s" % rp)
        return rp

    # ---------- 编号 ----------
    def _bucket(self, case_id, type_code):
        return self.cmaps.setdefault(case_id, {}).setdefault(type_code, {})

    def _amb(self, case_id, type_code):
        return self.ambiguous.setdefault(case_id, {}).setdefault(type_code, set())

    def alloc(self, case_id, type_code, key):
        """分配新编号。同一 (case,type,key) 重复调用返回同一编号。"""
        m = self._bucket(case_id, type_code)
        if key in m:
            return m[key]
        self.counters[type_code] += 1
        n = self.counters[type_code]
        if type_code == "CAND":
            new_id = "CAND-%s-%04d" % (self.run_id, n)
        elif type_code == "CE":
            new_id = "CE-%s-%04d" % (self.run_id, n)
        elif self.mode == "offline" and not self.preserve_ids:
            new_id = "offline-%s-%s-%04d" % (self.run_id, type_code, n)
        else:
            prefix = (self.plan.get("numbering") or {}).get("prefix")
            if not prefix:
                raise PlanError("非 offline 模式必须提供 numbering.prefix 或 --preserve-ids")
            new_id = "%s-%04d" % (prefix, n)
        m[key] = new_id
        return new_id

    def register(self, case_id, type_code, obj, index):
        """为一对象建立 local_key / 旧 ID -> 新编号映射，返回新编号。"""
        local_key = obj.get("local_key")
        if local_key is None:
            local_key = obj.get(ID_KEYS[type_code])
        if local_key is None:
            local_key = "#%d" % index
            self.warn(case_id, "ASM-KEY-000", "对象缺少 local_key 与旧编号，已按位置编号", {
                "type": type_code, "index": index, "new_id": None})
        local_key = str(local_key)
        reg = self.registered.setdefault(case_id, {}).setdefault(type_code, {})
        if local_key in reg:
            # REG-028：同案例同类型重复身份键必须报错，不得静默复用编号
            self.error(case_id, "ASM-DUP-KEY", "同案例同类型重复对象身份键（local_key），拒绝复用编号", {
                "type": type_code, "local_key": local_key, "index": index,
                "first_index": reg[local_key]})
            # 仍然分配独立编号，避免两个对象共享同一 ID 掩盖问题
            self.counters[type_code] += 1
            n = self.counters[type_code]
            return ("offline-%s-%s-%04d" % (self.run_id, type_code, n)
                    if type_code not in ("CAND", "CE")
                    else ("%s-%s-%04d" % (type_code, self.run_id, n)))
        reg[local_key] = index
        b = self._bucket(case_id, type_code)
        if self.preserve_ids and obj.get(ID_KEYS[type_code]):
            new_id = str(obj[ID_KEYS[type_code]])
            if new_id in set(b.values()):
                self.error(case_id, "ASM-DUP-ID", "preserve-ids 模式下旧编号重复", {
                    "type": type_code, "id": new_id})
            b[local_key] = new_id
        else:
            new_id = self.alloc(case_id, type_code, local_key)
        old = obj.get(ID_KEYS[type_code])
        if old not in (None, "") and str(old) != new_id:
            okey = str(old)
            b = self._bucket(case_id, type_code)
            owners = getattr(self, "_old_owner", None)
            if owners is None:
                self._old_owner = owners = {}
            owner = owners.setdefault((case_id, type_code), {})
            if okey in owner and owner[okey] != local_key:
                if type_code == "CE":
                    # 同一来源消息拆出的多个事件允许重复旧 event_id（REG-022/028）
                    self.warn(case_id, "ASM-CE-001", "event_id 重复，已按整轮唯一序列重新分配", {
                        "old_event_id": okey, "new_event_id": new_id})
                    self._amb(case_id, type_code).add(okey)
                    b.pop(okey, None)
                else:
                    self.error(case_id, "ASM-DUP-OLD", "同案例内旧编号重复（会造成编号重复/引用歧义）", {
                        "type": type_code, "old_id": okey, "objects": [owner[okey], local_key]})
                    self._amb(case_id, type_code).add(okey)
                    b.pop(okey, None)
            elif okey not in self._amb(case_id, type_code):
                owner[okey] = local_key
                b[okey] = new_id
        obj[ID_KEYS[type_code]] = new_id
        return new_id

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

    # ---------- 引用重写（REG-023 / REG-031） ----------
    def ref(self, case_id, value, type_code, kind):
        """按目标类型解析引用；歧义/未知一律报错，不原样保留后宣称成功。"""
        if value is None:
            return None
        key = str(value)
        m = self._bucket(case_id, type_code)
        if key in m:
            return m[key]
        if key in self._amb(case_id, type_code):
            self.error(case_id, "ASM-REF-AMBIG", "引用键在本类型内指向多个对象（歧义）", {
                "kind": kind, "ref": value, "target_type": type_code})
            return value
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
    @staticmethod
    def dump_json(path, obj):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=False)

    @staticmethod
    def dump_jsonl(path, rows):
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
            case.get("transitions") or [], case.get("context_events") or [])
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
        # 语义字段只搬运：coverage / fix_actions / fix_actions_note 必须由 Agent 提供，脚本不生成
        for k in ("coverage", "fix_actions", "fix_actions_note", "meta"):
            if k in extra:
                entry["counts"][k] = extra[k]
            elif k != "meta":
                self.warn(case_id, "ASM-COV-001", "未提供 %s，脚本不代为填写（校验会相应报出）" % k)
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
    ap = argparse.ArgumentParser(description="Bug Collector 结构化产物组装（V0.1.9）")
    ap.add_argument("--plan", required=True, help="语义草稿 plan.json")
    ap.add_argument("--out", required=True, help="本轮输出根目录（隔离目录，绝对路径）")
    ap.add_argument("--report", help="汇总报告路径（默认 <out>/assemble-report.json，必须位于 --out 内）")
    ap.add_argument("--preserve-ids", action="store_true",
                    help="非 offline 模式下按 plan 已有编号原样保留（offline 模式禁用，避免与临时编号冲突）")
    args = ap.parse_args()
    try:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "plan 读取失败: %s" % e}, ensure_ascii=False))
        return 2
    asm = Assembler(plan, args.out, args.preserve_ids)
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
    report_path = args.report or os.path.join(args.out, "assemble-report.json")
    try:
        report_path = asm.check_report_path(report_path)
    except PlanError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 2
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(asm.report, f, ensure_ascii=False, indent=2)
    print(json.dumps(asm.report["summary"], ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
