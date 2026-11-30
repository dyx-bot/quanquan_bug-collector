#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_assemble.py — Bug Collector 结构化产物组装（V0.1.8）

职责边界（REG-011 / REG-021 / REG-022 的确定性部分）：
  1. 临时编号分配：offline 对象统一 offline-<run_id>-<TYPE>-<NNNN>，同一 run 跨案例全局唯一；
     上下文事件编号 CE-<run_id>-NNNN、候选编号 CAND-<run_id>-NNNN，均按整轮计数，绝不由
     「case_id + source_ref」拼接（同一消息拆出的多个事件必然得到不同编号）。
  2. 双向关联建立：
     - filter_results[].candidate_ids 由 candidates[].source_refs 推导（source_refs 是 Agent
       给出的语义判断）；仅 filter_decision=candidate 的记录会被写入 candidate_ids，
       辅助记录（context/template/sync/noise/evidence_only）一律拒绝并报错，不机械回填。
     - bugs[].occurrence_ids 由 occurrences[].bug_id 推导，按 occurred_at 排序；
       不改 kind / observed_at / evidence_ids，不新增 occurrence。
  3. 引用重写与完整性：把 draft 内部引用按新编号映射重写；未知引用报错不补造。
  4. 派生统计：调用 bc_validate.compute_counts 复算 13 项计数（与校验器同一实现）。
     coverage / fix_actions 等语义字段只从 draft 原样搬运，脚本不生成、不猜测。

本脚本不判断缺陷是否成立、不做根因/去重/复发分类；输入中的语义结论原样保留。
双向关联冲突（draft 自带的 candidate_ids / occurrence_ids 与推导结果不一致）只报告、
按推导值落盘并置 ok=false（退出码 3），不静默掩盖原始归属错误。

用法：
  python3 bc_assemble.py --plan plan.json --out <run_dir> [--report r.json] [--preserve-ids]

plan.json：
{
  "run_id": "20261127-offline-01",
  "mode": "offline",
  "cases": [
    {
      "case_id": "TC-X",
      "filter_results": [{"source_key": "...", "filter_decision": "candidate",
                          "priority": "high", "triage_reason": "...", "reason": "...",
                          "analyzed_fields": ["title"]}],
      "candidates": [{"local_key": "c1", "source_refs": ["..."], "bug_candidate": {...}}],
      "match_results": {"items": [{"candidate_id": "c1", "match_result": "new", ...}]},
      "bugs": [{"local_key": "b1", "title": "...", "evidence_ids": ["e1"], ...}],
      "evidence": [{"local_key": "e1", "source_key": "...", ...}],
      "occurrences": [{"local_key": "o1", "bug_id": "b1", "kind": "first", ...}],
      "transitions": [], "review_queue": [], "context_events": [],
      "actual_counts_extra": {"fix_actions": 0, "coverage": {...}}
    }
  ]
}

退出码：0 = 无冲突无错误；3 = 存在双向关联冲突/结构错误；2 = 输入或环境错误。
只依赖 Python 标准库。
"""
import argparse
import json
import os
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

TYPE_ORDER = ["BUG", "EV", "OC", "TR", "RV"]
ID_KEYS = {"BUG": "bug_id", "EV": "evidence_id", "OC": "occurrence_id",
           "TR": "transition_id", "RV": "review_id"}
LIST_FIELDS = {
    "bugs": "bugs", "evidence": "evidence", "occurrences": "occurrences",
    "transitions": "transitions", "review_queue": "review", "context_events": "context_events",
    "candidates": "candidates", "filter_results": "filters",
}


class Assembler:
    def __init__(self, plan, out_dir, preserve_ids=False):
        self.plan = plan
        self.run_id = plan.get("run_id")
        self.mode = (plan.get("mode") or "offline").lower()
        self.out_dir = out_dir
        self.preserve_ids = preserve_ids or self.mode != "offline"
        self.counters = {"BUG": 0, "EV": 0, "OC": 0, "TR": 0, "RV": 0, "CAND": 0, "CE": 0}
        self.maps = {t: {} for t in TYPE_ORDER}          # local_key -> new id
        self.cand_map = {}
        self.ce_map = {}
        self.report = {"run_id": self.run_id, "mode": self.mode, "ok": True, "cases": {},
                       "summary": {}}
        self.totals = {"cases": 0, "bugs": 0, "evidence": 0, "occurrences": 0,
                       "candidates": 0, "context_events": 0, "conflicts": 0, "errors": 0}

    # ---------- 报告 ----------
    def case_report(self, case_id):
        return self.report["cases"].setdefault(case_id, {"allocated": {}, "derived": {},
                                                         "conflicts": [], "errors": [], "warnings": []})

    def error(self, case_id, code, message, detail=None):
        self.case_report(case_id)["errors"].append({"code": code, "message": message, "detail": detail})
        self.totals["errors"] += 1
        self.report["ok"] = False

    def conflict(self, case_id, code, message, detail=None):
        self.case_report(case_id)["conflicts"].append({"code": code, "message": message, "detail": detail})
        self.totals["conflicts"] += 1
        self.report["ok"] = False

    def warn(self, case_id, code, message, detail=None):
        self.case_report(case_id)["warnings"].append({"code": code, "message": message, "detail": detail})

    # ---------- 编号 ----------
    def alloc(self, type_code, local_key):
        if type_code == "CAND":
            if local_key in self.cand_map:
                return self.cand_map[local_key]
        elif type_code == "CE":
            if local_key in self.ce_map:
                return self.ce_map[local_key]
        elif local_key in self.maps.get(type_code, {}):
            return self.maps[type_code][local_key]
        self.counters[type_code] += 1
        n = self.counters[type_code]
        if type_code == "CAND":
            new_id = "CAND-%s-%04d" % (self.run_id, n)
            self.cand_map[local_key] = new_id
        elif type_code == "CE":
            new_id = "CE-%s-%04d" % (self.run_id, n)
            self.ce_map[local_key] = new_id
        elif self.mode == "offline" and not self.preserve_ids:
            new_id = "offline-%s-%s-%04d" % (self.run_id, type_code, n)
            self.maps[type_code][local_key] = new_id
        else:
            prefix = (self.plan.get("numbering") or {}).get("prefix")
            if not prefix:
                raise ValueError("非 offline 模式必须提供 numbering.prefix 或 --preserve-ids")
            new_id = "%s-%04d" % (prefix, n)
            self.maps[type_code][local_key] = new_id
        return new_id

    def key_of(self, obj, type_code, index, case_id=None):
        k = obj.get("local_key") or obj.get(ID_KEYS.get(type_code, "")) or "#%d" % index
        k = str(k)
        return "%s::%s" % (case_id, k) if case_id else k

    def assign_objects(self, case_id, case):
        """按固定类型顺序分配对象编号，返回 旧引用 -> 新编号 的映射（含 local_key 与旧 id）。"""
        old_to_new = {}
        case_rep = self.case_report(case_id)["allocated"]
        for type_code, field in (("BUG", "bugs"), ("EV", "evidence"), ("OC", "occurrences"),
                                 ("TR", "transitions"), ("RV", "review_queue")):
            for i, obj in enumerate(case.get(field) or []):
                if not isinstance(obj, dict):
                    self.error(case_id, "ASM-INPUT", "%s[%d] 不是对象" % (field, i))
                    continue
                local_key = self.key_of(obj, type_code, i, case_id)
                new_id = self.alloc(type_code, local_key)
                old = obj.get(ID_KEYS[type_code])
                if old:
                    old_to_new[str(old)] = new_id
                old_to_new[local_key] = new_id
                obj[ID_KEYS[type_code]] = new_id
                case_rep[new_id] = local_key
        return old_to_new

    def assign_candidates(self, case_id, case):
        mapping = {}
        for i, c in enumerate(case.get("candidates") or []):
            local_key = self.key_of(c, "CAND", i, case_id)
            new_id = self.alloc("CAND", local_key)
            mapping[local_key] = new_id
            if c.get("candidate_id"):
                mapping[str(c["candidate_id"])] = new_id
        return mapping

    def assign_context_events(self, case_id, case):
        mapping = {}
        for i, ev in enumerate(case.get("context_events") or []):
            local_key = self.key_of(ev, "CE", i, case_id)
            mapping[local_key] = self.alloc("CE", local_key)
        return mapping

    # ---------- 引用重写 ----------
    @staticmethod
    def remap(value, mapping):
        if value is None:
            return None
        return mapping.get(str(value), value)

    def rewrite_refs(self, case_id, case, old_to_new, cand_map):
        unknown = []

        def ref(v, kind):
            if v is None:
                return None
            if str(v) in old_to_new:
                return old_to_new[str(v)]
            if v not in [None, ""]:
                unknown.append({"kind": kind, "ref": v})
            return v

        for b in case.get("bugs") or []:
            b["evidence_ids"] = [ref(e, "evidence") for e in (b.get("evidence_ids") or [])]
            for a in b.get("fact_anchors") or []:
                if isinstance(a, dict) and a.get("evidence_id"):
                    a["evidence_id"] = ref(a["evidence_id"], "fact_anchors.evidence_id")
            for rel in b.get("related") or []:
                if isinstance(rel, dict):
                    rel["bug_id"] = ref(rel.get("bug_id"), "related.bug_id")
            if isinstance(b.get("merge"), dict) and b["merge"].get("merged_into"):
                b["merge"]["merged_into"] = ref(b["merge"]["merged_into"], "merge.merged_into")
            for t in b.get("mr_refs") or []:
                if isinstance(t, dict) and t.get("evidence_id"):
                    t["evidence_id"] = ref(t["evidence_id"], "mr_refs.evidence_id")
        for e in case.get("evidence") or []:
            for link in e.get("bug_links") or []:
                if isinstance(link, dict):
                    link["bug_id"] = ref(link.get("bug_id"), "evidence.bug_links.bug_id")
            for f in ("supersedes", "superseded_by"):
                if e.get(f):
                    e[f] = ref(e[f], "evidence." + f)
        for o in case.get("occurrences") or []:
            o["bug_id"] = ref(o.get("bug_id"), "occurrence.bug_id")
            o["evidence_ids"] = [ref(x, "occurrence.evidence_ids") for x in (o.get("evidence_ids") or [])]
        for t in case.get("transitions") or []:
            t["bug_id"] = ref(t.get("bug_id"), "transition.bug_id")
            t["evidence_ids"] = [ref(x, "transition.evidence_ids") for x in (t.get("evidence_ids") or [])]
        for r in case.get("review_queue") or []:
            for f in ("bug_id", "occurrence_id", "evidence_id"):
                if r.get(f):
                    r[f] = ref(r[f], "review." + f)
        for item in (case.get("match_results") or {}).get("items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("candidate_id") in cand_map:
                item["candidate_id"] = cand_map[item["candidate_id"]]
            if item.get("target_bug_id"):
                item["target_bug_id"] = ref(item["target_bug_id"], "match.target_bug_id")
        for ev in case.get("context_events") or []:
            ev["evidence_ids"] = [ref(x, "context_event.evidence_ids") for x in (ev.get("evidence_ids") or [])]
        for c in case.get("candidates") or []:
            for t in c.get("mr_refs") or []:
                if isinstance(t, dict) and t.get("evidence_id"):
                    t["evidence_id"] = ref(t["evidence_id"], "candidate.mr_refs.evidence_id")
        if unknown:
            self.error(case_id, "ASM-REF", "存在无法映射的引用（未补造）", unknown)

    # ---------- 双向关联 ----------
    def derive_candidate_links(self, case_id, case, cand_map):
        filters = case.get("filter_results") or []
        rows = {}
        for line in filters:
            sk = line.get("source_key")
            if sk:
                rows.setdefault(sk, []).append(line)
        derived = {sk: [] for sk in rows}
        for i, c in enumerate(case.get("candidates") or []):
            cid = cand_map[self.key_of(c, "CAND", i, case_id)]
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
            declared = [x for x in (c.get("source_refs") or []) if x]
            self.case_report(case_id)["derived"].setdefault("candidate_sources", {})[cid] = declared
        for sk, lines in rows.items():
            want = sorted(set(derived.get(sk, [])))
            for line in lines:
                if "candidate_ids" not in line:
                    line["candidate_ids"] = want
                    continue
                declared = sorted(set(line.get("candidate_ids") or []))
                declared = [cand_map.get(x, x) for x in declared]
                if declared != want:
                    self.conflict(case_id, "ASM-LINK-001",
                                  "filter_results.candidate_ids 与 candidates.source_refs 推导结果不一致",
                                  {"source_key": sk, "declared": declared, "derived": want})
                    line["candidate_ids"] = want
                else:
                    line["candidate_ids"] = want
        self.case_report(case_id)["derived"]["candidate_ids"] = derived

    def derive_occurrence_links(self, case_id, case):
        derived = {}
        for o in case.get("occurrences") or []:
            bid = o.get("bug_id")
            derived.setdefault(bid, []).append(o)
        for b in case.get("bugs") or []:
            bid = b.get("bug_id")
            group = derived.get(bid, [])
            ordered = sorted(group, key=lambda x: str(x.get("observed_at") or ""))
            want = [o.get("occurrence_id") for o in ordered if o.get("occurrence_id")]
            declared = b.get("occurrence_ids")
            if declared is not None and sorted(map(str, declared)) != sorted(map(str, want)):
                self.conflict(case_id, "ASM-LINK-002",
                              "bugs.occurrence_ids 与 occurrences.bug_id 推导结果不一致",
                              {"bug_id": bid, "declared": declared, "derived": want})
            b["occurrence_ids"] = want
            self.case_report(case_id)["derived"].setdefault("occurrence_ids", {})[bid] = want
        known_bugs = {b.get("bug_id") for b in (case.get("bugs") or [])}
        for o in case.get("occurrences") or []:
            if o.get("bug_id") not in known_bugs:
                self.error(case_id, "ASM-OCC-001", "occurrence.bug_id 指向不存在的缺陷（不自动改挂）",
                           {"occurrence_id": o.get("occurrence_id"), "bug_id": o.get("bug_id")})

    def assign_event_ids(self, case_id, case, ce_map):
        old_seen = set()
        for i, ev in enumerate(case.get("context_events") or []):
            old = ev.get("event_id")
            new_id = ce_map[self.key_of(ev, "CE", i, case_id)]
            if old and old in old_seen:
                self.warn(case_id, "ASM-CE-001", "event_id 重复，已按整轮唯一序列重新分配",
                          {"old_event_id": old, "new_event_id": new_id})
            if old:
                old_seen.add(old)
            ev["event_id"] = new_id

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
        counts, missing_bugs, missing_ev = compute_counts(
            case.get("bugs") or [], case.get("evidence") or [], case.get("occurrences") or [],
            case.get("transitions") or [], case.get("context_events") or [])
        if missing_bugs:
            self.error(case_id, "ASM-STAT", "bugs 内部引用不存在", {"bug_ids": missing_bugs})
        if missing_ev:
            self.error(case_id, "ASM-STAT", "evidence 引用不存在", {"evidence_ids": missing_ev})
        extra = case.get("actual_counts_extra") or {}
        entry = {
            "case_id": case_id,
            "bug_ids": [b.get("bug_id") for b in (case.get("bugs") or []) if b.get("bug_id")],
            "evidence_ids": [e.get("evidence_id") for e in (case.get("evidence") or [])
                             if any(e.get("evidence_id") in (b.get("evidence_ids") or [])
                                    for b in (case.get("bugs") or []))],
            "counts": {k: v for k, v in counts.items() if not k.startswith("_")},
        }
        # 语义字段只搬运：coverage / fix_actions / fix_actions_note 必须由 Agent 提供，脚本不生成
        for k in ("coverage", "fix_actions", "fix_actions_note", "meta"):
            if k in extra:
                entry["counts"][k] = extra[k]
            elif k != "meta":
                self.warn(case_id, "ASM-COV-001", "未提供 %s，脚本不代为填写（校验会相应报出）" % k)
        self.dump_json(os.path.join(self.out_dir, case_id, "reports", "actual_counts.json"), {
            "run_id": self.run_id,
            "cases": {case_id: entry},
        })

    # ---------- 主流程 ----------
    def run(self):
        if not self.run_id:
            raise ValueError("plan.run_id 不能为空")
        seen_ids = {}
        for idx, case in enumerate(self.plan.get("cases") or []):
            case_id = case.get("case_id") or "CASE-%03d" % (idx + 1)
            self.totals["cases"] += 1
            old_to_new = self.assign_objects(case_id, case)
            cand_map = self.assign_candidates(case_id, case)
            ce_map = self.assign_context_events(case_id, case)
            # 对象本地键 -> 新编号（含旧 id），供引用重写
            self.rewrite_refs(case_id, case, old_to_new, cand_map)
            self.derive_candidate_links(case_id, case, cand_map)
            self.derive_occurrence_links(case_id, case)
            self.assign_event_ids(case_id, case, ce_map)
            # 候选编号回填（按顺序）
            for i, c in enumerate(case.get("candidates") or []):
                c["candidate_id"] = cand_map[self.key_of(c, "CAND", i, case_id)]
            self.write_case(case_id, case)
            self.build_counts(case_id, case)
            for field, key in (("bugs", "bug_id"), ("evidence", "evidence_id"),
                               ("occurrences", "occurrence_id"), ("candidates", "candidate_id"),
                               ("context_events", "event_id")):
                for obj in case.get(field) or []:
                    v = obj.get(key)
                    if v:
                        seen_ids.setdefault(v, set()).add(case_id)
            self.totals["bugs"] += len(case.get("bugs") or [])
            self.totals["evidence"] += len(case.get("evidence") or [])
            self.totals["occurrences"] += len(case.get("occurrences") or [])
            self.totals["candidates"] += len(case.get("candidates") or [])
            self.totals["context_events"] += len(case.get("context_events") or [])
        for v, cases in seen_ids.items():
            if len(cases) > 1:
                self.error(sorted(cases)[0], "ASM-UNIQUE", "对象编号跨案例重复", {"id": v, "cases": sorted(cases)})
        self.report["summary"] = self.totals
        return 0 if self.report["ok"] else 3


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 结构化产物组装（V0.1.8）")
    ap.add_argument("--plan", required=True, help="语义草稿 plan.json")
    ap.add_argument("--out", required=True, help="本轮输出根目录")
    ap.add_argument("--report", help="汇总报告路径（默认 <out>/assemble-report.json）")
    ap.add_argument("--preserve-ids", action="store_true", help="非 offline 模式下保留 plan 中已有编号")
    args = ap.parse_args()
    try:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "plan 读取失败: %s" % e}, ensure_ascii=False))
        return 2
    try:
        asm = Assembler(plan, args.out, args.preserve_ids)
        code = asm.run()
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 2
    report_path = args.report or os.path.join(args.out, "assemble-report.json")
    os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(asm.report, f, ensure_ascii=False, indent=2)
    print(json.dumps(asm.report["summary"], ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
