#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_validate.py — Bug Collector 确定性校验（V0.1.8）

V0.1.8 在 V0.1.7 基础上新增（REG-011/021/022 最小整改，确定性结构违规一律 FAIL）：
  CAND-005/006  筛选记录 candidate_ids ⇄ 候选 source_refs 双向回查不一致
  CAND-007      候选缺少 source_refs（产生来源缺失）
  CAND-008      非候选筛选记录（context/template/sync/noise/evidence_only）挂有 candidate_ids
  CAND-009（WARN） 候选的所有来源记录均非 candidate 决策（来源语义可疑，需人工复核）
  OCC-006/007/008/009  bugs.occurrence_ids ⇄ occurrences.bug_id 双向一致、无孤儿/重复/错挂
  CTX-004       同一案例内 context_event.event_id 缺失或重复
  ISO-004       对象编号跨案例重复（案例间隔离）
V0.1.7 既有 ATT-001/002、V0.1.6 ZEN/OFF/MRV/FIX/STAT-008/UNK 与
V0.1.5 身份/时间/哈希/归属/引用检查全部保留。
不以消除全部 WARN 为目标；不得通过补造证据或时间使校验通过。
注意能力边界：CAND-* 只证明结构双向一致，不能证明候选的业务来源判断正确；来源语义由 Agent 基于原文判定。

把“原始输入”与“实际输出”做确定性比对，专门覆盖首轮离线测试暴露的 P0 问题：
  DEF-001 原始消息身份错误（source_key / message_id 被重写、补造）
  DEF-002 时间错误（来源时间、发生时间、采集/处理时间混用；精度被补造）
  DEF-003 证据归属与跨案例上下文污染（引用其他案例事实、事实挂错证据）
  DEF-004 自检只查输出内部引用，无法发现来源错误
并检查：筛选覆盖、枚举/引用、发生记录、非缺陷事件留痕、actual_counts 统计一致性。

只依赖 Python 标准库。退出码：0 = 无 FAIL（可有 WARN）；2 = 存在 FAIL；1 = 使用错误。

用法：
  python3 bc_validate.py --index <preprocess_out> --runs-root <runs> --out report.json
  python3 bc_validate.py --index <preprocess_out> --run-dir <case_run> --case-id TC-A5 --out r.json

runs-root 约定：<runs-root>/<case_id>/{process,library,reports}
  process/filter_results.jsonl
  process/candidates.jsonl
  process/match_results.json
  process/context_events.jsonl
  library/bugs.json
  library/evidence.json
  library/occurrences.json
  library/transitions.jsonl
  library/review_queue.json
  reports/actual_counts.json
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))

ENUMS = {
    "category": {"defect", "suspect", "requirement_related"},
    "lifecycle": {"open", "fixing", "fixed_unverified", "verified_fixed", "closed", "wont_fix"},
    "filter_decision": {"candidate", "evidence_only", "template", "sync", "noise", "context"},
    "priority": {"high", "mid", "low"},
    "match_result": {"new", "merge_into", "related_to", "duplicate_record", "review"},
    "confidence": {"high", "medium", "low"},
    "evidence_kind": {"message", "bug_record", "commit", "mr", "file", "review_note"},
    "role": {"primary_fix", "related_fix", "background", "status_evidence", "report"},
    "occurrence_kind": {"first", "repeat_unresolved", "repeat_after_fix", "rollback_regress"},
    "related_kind": {"same_incident", "caused_by", "blocked_by", "similar_class", "other"},
    "event_type": {"environment_event", "platform_incident", "evidence_gap", "requirement",
                   "operation_command", "execution_receipt", "performance_issue",
                   "capability_boundary", "reporting_discrepancy", "remediation", "background"},
    "record_type": {"commit_normal", "commit_merge", "mr", "message", "zentao_bug", "file"},
    "mr_ref_status": {"unverified", "verified"},
}

MR_REF_RE = re.compile(r"(?<![A-Za-z0-9_])!(\d{1,6})(?!\d)|/merge_requests/(\d{1,6})(?!\d)")
# V0.1.7：附件引用识别（与 bc_preprocess.ATTACH_REF_RE 同口径；只证明"存在引用"）
ATTACH_REF_RE = re.compile(r"(media[_ ]?id|file[_ ]?id|resource[_ ]?refs)\s*[=:：]\s*[\w+/=\-]{4,}", re.I)
OFFLINE_ID_RE = re.compile(r"^offline-[^\-].*-(BUG|EV|OC|RV|TR)-\d{4,}$")
FORMAL_LIKE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-\d{3,4}$|^TEST-[A-Z]*-?\d{3,4}$")

STAT_FIELDS = [
    "confirmed_defects", "suspect_defects", "evidence_items", "independent_occurrences",
    "repeat_unresolved_events", "recurrence_events", "unresolved_open_bugs",
    "related_cases", "bugs_without_occurrence", "recurrence_by_subtype",
]
EVENT_PREFIX = {
    "environment_events": "environment_event",
    "platform_incidents": "platform_incident",
    "evidence_gaps": "evidence_gap",
    "performance_issues": "performance_issue",
}


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                rows.append({"__parse_error__": "%s:%d %s" % (path, i, e)})
    return rows


def norm_ws(s):
    if s is None:
        return ""
    return re.sub(r"\s+", "", str(s))


def norm_num(s):
    return str(s).replace(",", "")


def nums_in(text):
    return {norm_num(x) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or ""))}


QUOTE_SPLIT = re.compile(r"…|\.\.\.|⋯⋯")


def quote_matches(quote, raw_text):
    if not quote or not raw_text:
        return False
    raw = norm_ws(raw_text)
    parts = [p for p in (norm_ws(x) for x in QUOTE_SPLIT.split(quote)) if p]
    if not parts:
        return False
    return all(p in raw for p in parts)


def parse_iso(s):
    if not s:
        return None, "unknown"
    s = str(s).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?(Z|[+-]\d{2}:?\d{2})?$", s)
    if not m:
        return None, "unknown"
    y, mo, d, hh, mm, ss, tz = m.groups()
    if hh is None:
        return datetime(int(y), int(mo), int(d), tzinfo=CST), "date"
    dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss or 0))
    prec = "seconds" if ss is not None else "minutes"
    if tz in (None, ""):
        dt = dt.replace(tzinfo=CST)
    elif tz == "Z":
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        t = tz.replace(":", "")
        sign = 1 if t[0] == "+" else -1
        dt = dt.replace(tzinfo=timezone(timedelta(hours=int(t[1:3]), minutes=int(t[3:5])) * sign))
    return dt.astimezone(CST), prec


def same_time(a, b, prec_a="seconds", prec_b="seconds"):
    da, pa = parse_iso(a)
    db, pb = parse_iso(b)
    if da is None or db is None:
        return False
    if "date" in (prec_a, prec_b, pa, pb):
        return da.date() == db.date()
    return da == db


def role_of_evidence(evidence_by_id, eid, bid):
    e = evidence_by_id.get(eid) or {}
    for link in e.get("bug_links") or []:
        if link.get("bug_id") == bid:
            return link.get("role")
    return None


def dedupe_occurrences(occs, evidence_by_id):
    """按 recurrence-rules §3.8 的脚本化近似：同缺陷、同时间、report 证据交集且无反证 → 视为同一事件。"""
    occs = [o for o in occs if o.get("kind") in ENUMS["occurrence_kind"]]
    by_bug = {}
    for o in occs:
        by_bug.setdefault(o.get("bug_id"), []).append(o)
    kept_all = []
    for bid, group in by_bug.items():
        kept = []
        for o in sorted(group, key=lambda x: str(x.get("observed_at") or "")):
            dup = False
            for k in kept:
                if same_time(o.get("observed_at"), k.get("observed_at")):
                    inter = set(o.get("evidence_ids") or []) & set(k.get("evidence_ids") or [])
                    report = {eid for eid in inter if role_of_evidence(evidence_by_id, eid, bid) == "report"}
                    if report and not o.get("independent_evidence") and not k.get("independent_evidence"):
                        dup = True
                        break
            if not dup:
                kept.append(o)
        kept_all.extend(kept)
    return kept_all


def compute_counts(bugs, evidence, occurrences, transitions, context_events, evidence_by_id=None,
                   bug_ids=None, evidence_ids=None):
    """13 项案例计数（确定性复算）。返回 (counts, missing_bug_ids, missing_evidence_ids)。

    bc_validate 与 bc_assemble 共用本函数，保证「派生统计与底层记录一致」只有一个实现。
    evidence_ids 传入时按该清单计 evidence_items（并核对存在性），否则按缺陷关联证据并集。
    """
    evidence_by_id = evidence_by_id if evidence_by_id is not None else \
        {e.get("evidence_id"): e for e in evidence if e.get("evidence_id")}
    bug_by_id = {b.get("bug_id"): b for b in bugs if b.get("bug_id")}
    target = []
    missing_bug_ids = []
    for bid in (bug_ids if bug_ids is not None else [b.get("bug_id") for b in bugs]):
        if bid in bug_by_id:
            target.append(bug_by_id[bid])
        else:
            missing_bug_ids.append(bid)
    main_bugs = [b for b in target if not (b.get("merge") or {}).get("merged_into")]
    confirmed = sum(1 for b in main_bugs if b.get("category") == "defect")
    suspect = sum(1 for b in main_bugs if b.get("category") == "suspect")
    ev_ids = sorted(set(evidence_ids)) if evidence_ids is not None else \
        sorted({eid for b in target for eid in (b.get("evidence_ids") or [])})
    missing_ev_ids = [eid for eid in ev_ids if eid not in evidence_by_id]
    deduped = [o for o in dedupe_occurrences(occurrences, evidence_by_id)
               if o.get("bug_id") in {b.get("bug_id") for b in target}]
    by_kind = {}
    for o in deduped:
        by_kind[o.get("kind")] = by_kind.get(o.get("kind"), 0) + 1
    related = sum(1 for b in main_bugs for r in (b.get("related") or []) if r.get("kind") == "similar_class")
    open_bugs = sum(1 for b in main_bugs if b.get("lifecycle") in ("open", "fixing"))
    without_occ = sum(1 for b in main_bugs
                      if not any(o.get("bug_id") == b.get("bug_id") for o in deduped))
    verified = set()
    for t in transitions:
        if t.get("field") == "lifecycle" and t.get("to") in ("verified_fixed", "closed"):
            env = t.get("environment")
            if isinstance(env, dict) and env.get("canonical_name"):
                verified.add(env["canonical_name"])
            elif isinstance(env, str) and env:
                verified.add(env)
    ctx = {}
    for ev in context_events:
        ctx[ev.get("event_type")] = ctx.get(ev.get("event_type"), 0) + 1
    counts = {
        "confirmed_defects": confirmed,
        "suspect_defects": suspect,
        "evidence_items": len(ev_ids),
        "independent_occurrences": len(deduped),
        "repeat_unresolved_events": by_kind.get("repeat_unresolved", 0),
        "recurrence_events": by_kind.get("repeat_after_fix", 0) + by_kind.get("rollback_regress", 0),
        "unresolved_open_bugs": open_bugs,
        "related_cases": related,
        "bugs_without_occurrence": without_occ,
        "recurrence_by_subtype": {
            "repeat_after_fix": by_kind.get("repeat_after_fix", 0),
            "rollback_regress": by_kind.get("rollback_regress", 0),
        },
        "_verified_environments": sorted(verified),
        "_event_counts": ctx,
    }
    return counts, missing_bug_ids, missing_ev_ids


class Checker:
    def __init__(self, index_dir, raw_root=None, contamination_min_len=10):
        self.index_dir = index_dir
        self.index_path = index_dir if index_dir.endswith(".jsonl") else os.path.join(index_dir, "records_index.jsonl")
        self.records = load_jsonl(self.index_path)
        self.by_key = {}
        self.duplicate_keys = []
        for r in self.records:
            k = r.get("source_key")
            if not k:
                continue
            if k in self.by_key:
                self.duplicate_keys.append(k)
            else:
                self.by_key[k] = r
        scopes_path = os.path.join(os.path.dirname(self.index_path), "case_scopes.json")
        self.scopes = load_json(scopes_path, {}) or {}
        self.raw_root = raw_root or os.path.dirname(os.path.abspath(self.index_path))
        self.contamination_min_len = contamination_min_len
        self.results = []

    # ---------- 基础 ----------
    def add(self, case, code, severity, message, detail=None):
        self.results.append({
            "case": case, "code": code, "severity": severity,
            "message": message, "detail": detail,
        })

    def fail(self, case, code, msg, detail=None):
        self.add(case, code, "FAIL", msg, detail)

    def warn(self, case, code, msg, detail=None):
        self.add(case, code, "WARN", msg, detail)

    # ---------- 索引自检 ----------
    def check_index(self):
        case = "*"
        for k in sorted(set(self.duplicate_keys)):
            self.fail(case, "IDX-002", "records_index 中 source_key 重复", {"source_key": k})
        for r in self.records:
            sk = r.get("source_key") or r.get("unresolved_key")
            if not sk:
                self.fail(case, "IDX-001", "记录缺少 source_key 且无法生成临时键", {"refs": r.get("refs")})
                continue
            recomputed = self.recompute_key(r)
            if recomputed is not None and recomputed != sk:
                self.fail(case, "IDX-001", "source_key 不能由原始身份字段重算", {
                    "source_key": sk, "recomputed": recomputed, "identity": r.get("identity")})
            if not r.get("source_time_iso") and r.get("source") in ("dingtalk", "gitlab", "zentao"):
                self.warn(case, "IDX-003", "来源时间无法确定性解析", {"source_key": sk, "raw": r.get("source_time_raw")})
        mapped = [r for r in self.records if "conversation_id_from_mapping" in (r.get("notes") or [])]
        if mapped:
            self.warn(case, "IDX-005", "conversationId 来自显式映射而非原始输入字段；必须披露，不得当作输入自带身份",
                      {"count": len(mapped), "samples": [r.get("source_key") for r in mapped[:3]]})
        sender_bad = [r for r in self.records if "sender_equals_message_id" in (r.get("notes") or [])]
        if sender_bad:
            self.warn(case, "IDX-004", "输入 sender 字段等于 messageId，已按无效发送人处理（不得作为身份）",
                      {"count": len(sender_bad), "samples": [r.get("source_key") for r in sender_bad[:5]]})

    @staticmethod
    def recompute_key(r):
        src = r.get("source")
        ident = r.get("identity") or {}
        if src == "dingtalk":
            cid, mid = ident.get("conversation_id"), ident.get("message_id")
            return "dingtalk:%s:%s" % (cid, mid) if cid and mid else None
        if src == "zentao":
            inst, bid = ident.get("instance"), ident.get("bug_id")
            return "zentao:%s:%s" % (inst, bid) if inst and bid is not None else None
        if src == "gitlab":
            proj, sha, iid = ident.get("project"), ident.get("sha"), ident.get("iid")
            if iid is not None:
                return "gitlab:%s:mr:%s" % (proj, iid) if proj else None
            return "gitlab:%s:%s" % (proj, sha) if proj and sha else None
        if src == "synthetic":
            return "synthetic:%s:%s" % (ident.get("case_id"), ident.get("ref"))
        if src == "file":
            return "file:%s:%s" % (ident.get("case_id"), ident.get("ref"))
        return None

    # ---------- 案例数据 ----------
    def load_case(self, case_id, root):
        lib = os.path.join(root, "library")
        proc = os.path.join(root, "process")
        rep = os.path.join(root, "reports")
        data = {
            "case_id": case_id, "root": root,
            "filters": load_jsonl(os.path.join(proc, "filter_results.jsonl")),
            "candidates": load_jsonl(os.path.join(proc, "candidates.jsonl")),
            "match_results": load_json(os.path.join(proc, "match_results.json"), {}) or {},
            "context_events": load_jsonl(os.path.join(proc, "context_events.jsonl")),
            "bugs": load_json(os.path.join(lib, "bugs.json"), []) or [],
            "evidence": load_json(os.path.join(lib, "evidence.json"), []) or [],
            "occurrences": load_json(os.path.join(lib, "occurrences.json"), []) or [],
            "transitions": load_jsonl(os.path.join(lib, "transitions.jsonl")),
            "review": load_json(os.path.join(lib, "review_queue.json"), []) or [],
            "actual_counts": load_json(os.path.join(rep, "actual_counts.json"), {}) or {},
        }
        ac = data["actual_counts"] or {}
        data["mode"] = ac.get("mode") or ac.get("run_mode")
        data["generated_at"] = ac.get("generated_at") or ac.get("reported_at")
        data["missing"] = [p for p in [
            os.path.join(proc, "filter_results.jsonl"), os.path.join(lib, "bugs.json"),
            os.path.join(lib, "evidence.json"), os.path.join(lib, "occurrences.json"),
            os.path.join(rep, "actual_counts.json")] if not os.path.exists(p)]
        data["evidence_by_id"] = {e.get("evidence_id"): e for e in data["evidence"] if e.get("evidence_id")}
        data["bug_by_id"] = {b.get("bug_id"): b for b in data["bugs"] if b.get("bug_id")}
        data["occ_by_id"] = {o.get("occurrence_id"): o for o in data["occurrences"] if o.get("occurrence_id")}
        return data

    # ---------- 单个案例 ----------
    def check_case(self, d):
        case = d["case_id"]
        for p in d["missing"]:
            self.fail(case, "LIB-000", "缺少必需输出文件", {"path": p})
        scope = set(self.scopes.get(case, []))

        # 筛选覆盖与身份
        seen = {}
        candidate_ids_in_filters = set()
        records_with_cands = {}
        decision_by_sk = {}
        for line in d["filters"]:
            if "__parse_error__" in line:
                self.fail(case, "JSON-000", "filter_results 行无法解析", line["__parse_error__"])
                continue
            sk = line.get("source_key")
            if not sk:
                self.fail(case, "ID-001", "筛选记录缺少 source_key", {"line": line})
                continue
            seen[sk] = seen.get(sk, 0) + 1
            if sk not in self.by_key:
                self.fail(case, "ID-001", "筛选记录的 source_key 不在原始输入中（疑似补造/改写）", {"source_key": sk})
            if scope and sk not in scope:
                self.fail(case, "ISO-001", "筛选记录不属于本案例输入范围（跨案例上下文污染）", {"source_key": sk})
            self.check_enum(case, "filter_decision", line.get("filter_decision"), "filter_results", sk)
            self.check_enum(case, "priority", line.get("priority"), "filter_results", sk)
            if not line.get("triage_reason") or not line.get("reason"):
                self.fail(case, "FIL-001", "筛选记录缺少 triage_reason/reason", {"source_key": sk})
            line_cands = [cid for cid in (line.get("candidate_ids") or []) if cid]
            for cid in line_cands:
                candidate_ids_in_filters.add(cid)
            records_with_cands.setdefault(sk, set()).update(line_cands)
            decision_by_sk[sk] = line.get("filter_decision")
            # V0.1.8（REG-011）：非候选记录不得被写成候选的产生来源
            if line_cands and line.get("filter_decision") != "candidate":
                self.fail(case, "CAND-008", "非候选筛选记录挂有 candidate_ids（辅助记录被误写为候选产生来源）", {
                    "source_key": sk, "filter_decision": line.get("filter_decision"),
                    "candidate_ids": line_cands})
            # 非缺陷事件留痕
            dec = line.get("filter_decision")
            if dec in ("template", "sync", "noise", "context"):
                has_ctx = any(e.get("source_key") == sk for e in d["context_events"])
                confirmed_noise = dec == "noise" and line.get("noise_scope") == "confirmed_irrelevant" and line.get("reason")
                if not has_ctx and not confirmed_noise:
                    self.fail(case, "CTX-001", "非候选记录未在 context_events 中结构化保留", {"source_key": sk, "decision": dec})

        if scope:
            for sk in sorted(scope - set(seen)):
                self.fail(case, "COV-001", "原始输入记录没有对应的筛选结论", {"source_key": sk})
        if not d["filters"]:
            self.fail(case, "COV-000", "filter_results.jsonl 为空或缺失")

        cand_by_id = {}
        for c in d["candidates"]:
            cid = c.get("candidate_id")
            if not cid:
                self.fail(case, "CAND-001", "候选缺少 candidate_id", {"candidate": c})
                continue
            cand_by_id[cid] = c
            for sk in c.get("source_refs") or []:
                if sk not in self.by_key:
                    self.fail(case, "CAND-002", "候选 source_refs 指向不存在的原始记录", {"candidate_id": cid, "source_key": sk})
                if scope and sk not in scope:
                    self.fail(case, "ISO-001", "候选引用了本案例之外的原始记录", {"candidate_id": cid, "source_key": sk})
            self.check_mr_refs(case, c, d, owner="candidate")
        for cid in candidate_ids_in_filters - set(cand_by_id):
            self.fail(case, "CAND-003", "筛选记录引用的候选不存在", {"candidate_id": cid})
        for cid in cand_by_id:
            if cid not in set(l.get("candidate_id") for l in d["match_results"].get("items", []) if isinstance(l, dict)):
                self.fail(case, "CAND-004", "候选没有匹配结果（unknown 状态不得静默丢弃）", {"candidate_id": cid})

        # V0.1.8（REG-011）：筛选记录 candidate_ids ⇄ 候选 source_refs 双向回查
        self.check_candidate_links(case, d, cand_by_id, records_with_cands, decision_by_sk)

        # 证据
        for e in d["evidence"]:
            self.check_evidence(case, e, scope)

        # 缺陷与事实锚点
        for b in d["bugs"]:
            self.check_bug(case, b, d, scope)

        # 发生记录
        for o in d["occurrences"]:
            self.check_occurrence(case, o, d)
        # V0.1.8（REG-021）：Bug ⇄ occurrence 双向关联
        self.check_occurrence_links(case, d)

        # 上下文事件
        for ev in d["context_events"]:
            self.check_context_event(case, ev, scope)
        # V0.1.8（REG-022）：event_id 唯一
        self.check_context_event_ids(case, d)

        # 引用完整性 / 枚举 / 归并
        self.check_refs(case, d)

        # 统计
        self.check_stats(case, d)

        # V0.1.6：离线临时键
        self.check_offline_keys(case, d)

        # 跨案例短语污染
        self.check_contamination(case, d)

        # V0.1.7：附件引用与实际获取状态
        self.check_attachment(case, d)

    def check_candidate_links(self, case, d, cand_by_id, records_with_cands, decision_by_sk):
        """REG-011：筛选记录 candidate_ids 与候选 source_refs 双向回查（结构性，FAIL）。

        能力边界：本节只证明两个方向的结构引用一致；某个记录是否真是候选的业务产生来源
        仍由 Agent 依据原文判定（CAND-009 只对明显的辅助记录给出 WARN 提示）。
        """
        filter_keys = set(records_with_cands)
        for cid, c in cand_by_id.items():
            refs = [sk for sk in (c.get("source_refs") or []) if sk]
            if not refs:
                self.fail(case, "CAND-007", "候选缺少 source_refs（无法回查产生来源）", {"candidate_id": cid})
                continue
            for sk in refs:
                if sk not in filter_keys:
                    self.fail(case, "CAND-010", "候选来源在本案例筛选结果中不存在（无法回查产生来源）", {
                        "candidate_id": cid, "source_key": sk})
                    continue
                if cid not in records_with_cands.get(sk, set()):
                    self.fail(case, "CAND-005", "候选 source_refs 指向的记录未在 candidate_ids 中回指该候选（双向关联不一致）", {
                        "candidate_id": cid, "source_key": sk})
            decisions = [decision_by_sk.get(sk) for sk in refs]
            if refs and all(x is not None and x != "candidate" for x in decisions):
                self.warn(case, "CAND-009", "候选的所有来源记录筛选结论均非 candidate（疑似把辅助记录当作产生来源，需人工复核）", {
                    "candidate_id": cid, "source_refs": refs, "decisions": decisions})
        for sk, cids in records_with_cands.items():
            for cid in sorted(cids):
                c = cand_by_id.get(cid)
                if not c:
                    continue  # 已由 CAND-003 报出
                if sk not in (c.get("source_refs") or []):
                    self.fail(case, "CAND-006", "筛选记录 candidate_ids 中的候选未在 source_refs 中回指该记录（双向关联不一致）", {
                        "source_key": sk, "candidate_id": cid,
                        "candidate_source_refs": c.get("source_refs") or []})

    def check_enum(self, case, enum_name, value, where, sk):
        allowed = ENUMS.get(enum_name)
        if allowed and value not in allowed:
            self.fail(case, "ENUM-001", "非法枚举值", {"field": enum_name, "value": value, "where": where, "source_key": sk})

    def check_evidence(self, case, e, scope):
        eid = e.get("evidence_id") or "<no-id>"
        sk = e.get("source_key")
        if not sk:
            self.fail(case, "ID-002", "证据缺少 source_key", {"evidence_id": eid})
            return
        rec = self.by_key.get(sk)
        if rec is None:
            self.fail(case, "ID-002", "证据 source_key 不在原始输入中（疑似补造 message_id/SHA/禅道号）",
                      {"evidence_id": eid, "source_key": sk})
            return
        if scope and sk not in scope:
            self.fail(case, "ISO-001", "证据引用了本案例之外的原始记录", {"evidence_id": eid, "source_key": sk})
        self.check_enum(case, "evidence_kind", e.get("kind"), "evidence", sk)
        # 身份字段逐项比对
        ident = rec.get("identity") or {}
        for field in ("message_id", "bug_id", "sha", "iid"):
            if field in e and e.get(field) is not None and ident.get(field) is not None:
                if str(e.get(field)) != str(ident.get(field)):
                    self.fail(case, "ID-003", "证据身份字段与原始输入不一致", {
                        "evidence_id": eid, "field": field, "evidence": e.get(field), "raw": ident.get(field)})
        # 时间：来源记录时间
        st = e.get("source_time") or e.get("source_record_time")
        if st is None:
            self.warn(case, "TIME-004", "证据缺少 source_time，无法确定性核对来源时间（不得因此标 PASS）",
                      {"evidence_id": eid})
        elif rec.get("source_time_iso"):
            rp = rec.get("time_precision")
            if rp == "date":
                if not same_time(st, rec["source_time_iso"], "date", "date"):
                    self.fail(case, "TIME-003", "来源仅日期精度，证据时间不匹配", {"evidence_id": eid, "evidence": st, "raw": rec["source_time_iso"]})
            elif not same_time(st, rec["source_time_iso"], "seconds", rp):
                self.fail(case, "TIME-001", "证据时间与原始来源时间不一致", {
                    "evidence_id": eid, "evidence": st, "raw": rec["source_time_iso"]})
        # 内容哈希
        if e.get("content_sha256") and rec.get("content_sha256") and e["content_sha256"] != rec["content_sha256"]:
            self.fail(case, "ID-005", "证据内容哈希与原始输入不一致", {"evidence_id": eid})
        # quote
        if e.get("quote"):
            if rec.get("verifiable") is False:
                self.warn(case, "EV-001", "构造输入无法校验 quote（只作离线夹具）", {"evidence_id": eid})
            elif not quote_matches(e["quote"], rec.get("text")):
                self.fail(case, "EV-001", "证据 quote 与原始内容不符", {
                    "evidence_id": eid, "quote": str(e["quote"])[:120]})
        else:
            self.warn(case, "EV-004", "证据缺少 quote", {"evidence_id": eid})
        # raw_pointer
        self.check_raw_pointer(case, e, rec)
        # bug_links
        for link in e.get("bug_links") or []:
            if not link.get("bug_id"):
                self.fail(case, "REF-001", "证据 bug_links 缺少 bug_id", {"evidence_id": eid})
            self.check_enum(case, "role", link.get("role"), "evidence.bug_links", sk)
        # 更正链
        for field in ("supersedes", "superseded_by"):
            if e.get(field):
                if not isinstance(e[field], str):
                    self.fail(case, "EV-005", "%s 应为 evidence_id 字符串" % field, {"evidence_id": eid})
        # 传播证据不能直接当状态证据等语义项由 QC 语义复核；脚本只查引用存在

    def check_raw_pointer(self, case, e, rec):
        p = e.get("raw_pointer")
        eid = e.get("evidence_id") or "<no-id>"
        if not p:
            self.fail(case, "EV-002", "证据缺少 raw_pointer", {"evidence_id": eid})
            return
        if isinstance(p, str):
            ok = (e.get("source_key") or "") in p or (rec.get("refs") or [""])[0] in p
            if not ok:
                self.fail(case, "EV-002", "raw_pointer 无法解析到原始输入", {"evidence_id": eid, "raw_pointer": p})
            return
        if not isinstance(p, dict):
            self.fail(case, "EV-002", "raw_pointer 结构非法", {"evidence_id": eid})
            return
        psk = p.get("source_key")
        if psk and psk != e.get("source_key"):
            self.fail(case, "EV-002", "raw_pointer.source_key 与证据不一致", {"evidence_id": eid, "pointer": psk, "evidence": e.get("source_key")})
            return
        if psk and psk in self.by_key:
            return
        path = p.get("path")
        if path:
            full = path if os.path.isabs(path) else os.path.join(self.raw_root, path)
            if os.path.exists(full):
                if full.endswith(".json"):
                    try:
                        obj = load_json(full)
                        loc = p.get("locator")
                        if isinstance(loc, str) and loc.startswith("/"):
                            cur = obj
                            for part in [x for x in loc.split("/") if x]:
                                cur = cur[int(part)] if isinstance(cur, list) else cur[part]
                            if isinstance(cur, dict) and cur.get("source_key") in (None, e.get("source_key")):
                                return
                    except Exception:
                        pass
                return
            if psk:
                # 原始快照文件不在本机时，允许以索引作为可回查代理
                self.warn(case, "EV-002", "raw_pointer.path 不存在，已用 records_index 代理核对", {"evidence_id": eid, "path": path})
                return
        self.fail(case, "EV-002", "raw_pointer 无法解析到真实输入", {"evidence_id": eid, "raw_pointer": p})

    def check_bug(self, case, b, d, scope):
        bid = b.get("bug_id") or "<no-id>"
        self.check_enum(case, "category", b.get("category"), "bugs", bid)
        self.check_enum(case, "lifecycle", b.get("lifecycle"), "bugs", bid)
        ev_ids = b.get("evidence_ids") or []
        if not ev_ids:
            self.fail(case, "BUG-001", "缺陷没有任何证据", {"bug_id": bid})
        ev_texts = {}
        report_times = []
        for eid in ev_ids:
            e = d["evidence_by_id"].get(eid)
            if not e:
                self.fail(case, "REF-001", "缺陷 evidence_ids 指向不存在的证据", {"bug_id": bid, "evidence_id": eid})
                continue
            rec = self.by_key.get(e.get("source_key"))
            if rec:
                ev_texts[eid] = rec.get("text") or ""
            role = None
            for link in e.get("bug_links") or []:
                if link.get("bug_id") == bid:
                    role = link.get("role")
            if role == "report" and rec and rec.get("source_time_iso"):
                report_times.append(rec["source_time_iso"])
        # first_observed_at 必须来自来源时间
        if b.get("first_observed_at"):
            expected = min(report_times) if report_times else None
            if expected:
                # 精度按来源
                prec = "seconds"
                for eid in ev_ids:
                    e = d["evidence_by_id"].get(eid)
                    rec = self.by_key.get((e or {}).get("source_key"))
                    if rec and rec.get("time_precision") == "date":
                        prec = "date"
                        break
                if not same_time(b["first_observed_at"], expected, "seconds", prec):
                    self.fail(case, "TIME-001", "缺陷 first_observed_at 与来源记录时间不一致", {
                        "bug_id": bid, "bug": b["first_observed_at"], "expected": expected})
            else:
                self.warn(case, "TIME-005", "无法从证据来源时间核对 first_observed_at", {"bug_id": bid})
        else:
            self.fail(case, "TIME-006", "缺陷缺少 first_observed_at", {"bug_id": bid})
        # 事实锚点
        anchors = b.get("fact_anchors") or []
        if b.get("category") == "defect" and not anchors:
            self.fail(case, "ISO-003", "缺陷缺少 fact_anchors，事实无法逐条落到自身证据", {"bug_id": bid})
        for a in anchors:
            eid = a.get("evidence_id")
            fact = a.get("fact") or ""
            quote = a.get("quote") or ""
            if eid not in ev_ids:
                self.fail(case, "ISO-003", "事实锚点指向未关联证据", {"bug_id": bid, "evidence_id": eid})
                continue
            txt = ev_texts.get(eid, "")
            if not txt:
                self.warn(case, "ISO-003", "事实锚点证据为构造/不可校验输入", {"bug_id": bid, "evidence_id": eid})
                continue
            if quote and not quote_matches(quote, txt):
                self.fail(case, "ISO-003", "事实锚点 quote 不在所挂证据中", {"bug_id": bid, "evidence_id": eid, "quote": quote[:80]})
            missing = nums_in(fact) - (nums_in(txt) | nums_in(quote))
            if missing:
                self.fail(case, "ISO-003", "事实中的数字在所挂证据中找不到支持（疑似挂错证据）", {
                    "bug_id": bid, "evidence_id": eid, "fact": fact[:100], "missing": sorted(missing)[:10]})
        # 关联
        for rel in b.get("related") or []:
            self.check_enum(case, "related_kind", rel.get("kind"), "bugs.related", bid)
            if rel.get("bug_id") and rel.get("bug_id") not in d["bug_by_id"]:
                self.fail(case, "REF-001", "related.bug_id 不存在", {"bug_id": bid, "target": rel.get("bug_id")})
        # 归并别名不得重复计入统计（统计阶段处理）
        # V0.1.6 新增
        self.check_zentao_status(case, b, d)
        self.check_mr_refs(case, b, d, owner="bug")
        self.check_unknown_fields(case, b)

    def check_zentao_status(self, case, b, d):
        """ZEN-001~003：禅道快照结构、snapshot_at 来源、bug_id 保真。"""
        bid = b.get("bug_id")
        ss = b.get("source_status")
        if not isinstance(ss, dict):
            return
        zs = ss.get("zentao")
        if zs is None:
            return
        if not isinstance(zs, list):
            self.fail(case, "ZEN-001", "source_status.zentao 必须是数组（一个缺陷可关联多个禅道单）", {"bug_id": bid})
            return
        zentao_ids = set()
        for sk in self.scopes.get(case, []):
            rec = self.by_key.get(sk) or {}
            ident = rec.get("identity") or {}
            if ident.get("bug_id") is not None:
                zentao_ids.add(str(ident["bug_id"]))
        case_text = "\n".join((self.by_key.get(sk, {}) or {}).get("text") or "" for sk in self.scopes.get(case, []))
        forbidden = {e.get("collected_at") for e in d["evidence"] if e.get("collected_at")}
        if d.get("generated_at"):
            forbidden.add(d["generated_at"])
        unverified_fields = (b.get("review") or {}).get("fields_unverified") or []
        for i, z in enumerate(zs):
            if not isinstance(z, dict):
                self.fail(case, "ZEN-001", "禅道快照条目不是对象", {"bug_id": bid, "index": i})
                continue
            zid = z.get("bug_id")
            if zid in (None, ""):
                self.fail(case, "ZEN-001", "禅道快照缺少原始 bug_id", {"bug_id": bid, "index": i})
            if not z.get("status"):
                self.fail(case, "ZEN-001", "禅道快照缺少原始 status", {"bug_id": bid, "index": i})
            if "resolution" not in z:
                self.fail(case, "ZEN-001", "禅道快照缺少 resolution 键（未知写 null）", {"bug_id": bid, "index": i})
            snap = z.get("snapshot_at")
            if not snap:
                if "source_status.zentao[].snapshot_at" not in unverified_fields:
                    self.fail(case, "ZEN-001", "禅道快照缺少 snapshot_at（未知须写 null 并在 review.fields_unverified 披露）",
                              {"bug_id": bid, "index": i})
            else:
                for t in forbidden:
                    if t and same_time(snap, t):
                        self.fail(case, "ZEN-002", "snapshot_at 使用了采集/处理/报告生成时间替代", {
                            "bug_id": bid, "snapshot_at": snap, "forbidden_time": t})
                        break
            if zid not in (None, "") and str(zid) not in zentao_ids and str(zid) not in case_text:
                self.fail(case, "ZEN-003", "禅道 bug_id 在本案例原始输入中找不到依据（疑似补造/改写）", {
                    "bug_id": bid, "zentao_bug_id": zid})

    def check_mr_refs(self, case, b, d, owner="bug"):
        """MRV-001/002：文本中的 MR 引用必须有结构化留痕，或被已核验 kind=mr 证据覆盖。"""
        texts = []
        prefix = "bug_candidate." if owner == "candidate" else ""
        cand = b.get("bug_candidate") if owner == "candidate" else b
        if not isinstance(cand, dict):
            return
        for k in ("title", "trigger_conditions", "actual_behavior", "expected_behavior", "impact"):
            v = cand.get(k)
            if isinstance(v, str):
                texts.append(v)
        rc = cand.get("root_cause")
        if isinstance(rc, dict) and isinstance(rc.get("summary"), str):
            texts.append(rc["summary"])
        blob = "\n".join(texts)
        refs = set()
        for m in MR_REF_RE.finditer(blob):
            iid = m.group(1) or m.group(2)
            if iid:
                refs.add(str(int(iid)))
        if not refs:
            return
        verified = {}
        for e in d["evidence"]:
            if e.get("kind") != "mr":
                continue
            iid = e.get("iid")
            if iid is None:
                mm = re.search(r":mr:(\d+)$", str(e.get("source_key") or ""))
                iid = mm.group(1) if mm else None
            if iid is not None:
                verified[str(int(iid))] = e.get("evidence_id")
        traces = {}
        for t in cand.get("mr_refs") or []:
            if not isinstance(t, dict):
                continue
            self.check_enum(case, "mr_ref_status", t.get("status"), "mr_refs", t.get("source_key"))
            tiid = t.get("iid")
            if tiid is not None:
                traces[str(int(tiid))] = t
            if t.get("source_key") and t.get("source_key") not in self.by_key:
                self.fail(case, "MRV-001", "mr_refs.source_key 不在原始输入中", {"iid": tiid, "source_key": t.get("source_key")})
            if t.get("status") == "verified" and not t.get("evidence_id"):
                self.fail(case, "MRV-001", "mr_refs 标记 verified 但未挂 kind=mr 证据", {"iid": tiid})
        for iid in sorted(refs, key=lambda x: int(x)):
            has_ev = iid in verified
            has_trace = iid in traces
            if not has_ev and not has_trace:
                msg = "MR 引用仅出现在描述中，缺少 mr_refs 待核实留痕"
                if owner == "candidate":
                    self.warn(case, "MRV-003", msg, {"candidate_id": cand.get("candidate_id"), "iid": iid})
                else:
                    self.fail(case, "MRV-001", msg, {"bug_id": cand.get("bug_id"), "iid": iid})
            elif has_ev and not has_trace:
                self.warn(case, "MRV-002", "存在 kind=mr 证据但未在 mr_refs 登记核验状态", {
                    "bug_id": cand.get("bug_id") if owner == "bug" else None,
                    "candidate_id": cand.get("candidate_id") if owner == "candidate" else None,
                    "iid": iid})

    def check_unknown_fields(self, case, b):
        """UNK-001（WARN）：未知字段应在 review.fields_unverified 说明，不得静默留空。"""
        review = b.get("review") or {}
        listed = review.get("fields_unverified") or []
        null_fields = []
        for k in ("trigger_conditions", "actual_behavior", "expected_behavior", "impact"):
            if b.get(k) in (None, ""):
                null_fields.append(k)
        rc = b.get("root_cause") or {}
        if rc.get("status") == "unknown" and rc.get("summary") in (None, ""):
            null_fields.append("root_cause.summary")
        if null_fields and not listed:
            self.warn(case, "UNK-001", "存在未知字段但 review.fields_unverified 未说明", {
                "bug_id": b.get("bug_id"), "fields": null_fields})


    def check_occurrence(self, case, o, d):
        oid = o.get("occurrence_id") or "<no-id>"
        self.check_enum(case, "occurrence_kind", o.get("kind"), "occurrences", oid)
        bid = o.get("bug_id")
        if bid not in d["bug_by_id"]:
            self.fail(case, "OCC-004", "发生记录指向不存在的缺陷", {"occurrence_id": oid, "bug_id": bid})
            return
        ev_ids = o.get("evidence_ids") or []
        if not ev_ids:
            self.fail(case, "OCC-001", "发生记录没有证据（虚构 occurrence）", {"occurrence_id": oid, "bug_id": bid})
            return
        times = []
        for eid in ev_ids:
            e = d["evidence_by_id"].get(eid)
            if not e:
                self.fail(case, "OCC-005", "发生记录的 evidence_ids 不存在", {"occurrence_id": oid, "evidence_id": eid})
                continue
            if eid not in (d["bug_by_id"][bid].get("evidence_ids") or []):
                self.fail(case, "OCC-005", "发生记录引用的证据未关联到该缺陷", {"occurrence_id": oid, "evidence_id": eid})
            rec = self.by_key.get(e.get("source_key"))
            if rec and rec.get("source_time_iso"):
                times.append(rec["source_time_iso"])
        if o.get("observed_at") and times:
            if not any(same_time(o["observed_at"], t) for t in times):
                self.fail(case, "TIME-002", "发生时间与所引证据的来源时间不一致（不得借用其他消息时间）", {
                    "occurrence_id": oid, "observed_at": o["observed_at"], "evidence_times": times})
        elif not o.get("observed_at"):
            self.fail(case, "TIME-006", "发生记录缺少 observed_at", {"occurrence_id": oid})
        env = o.get("environment")
        if isinstance(env, dict) and not any(v for v in env.values()):
            self.fail(case, "ENV-001", "environment 为全空对象，应写 null", {"occurrence_id": oid})

    def check_occurrence_links(self, case, d):
        """REG-021：bugs.occurrence_ids ⇄ occurrences.bug_id 双向一致（FAIL）。

        能力边界：本检查不判定 kind / observed_at / evidence_ids 是否正确，也不判断
        两条 occurrence 是否同一事件（事件去重语义见 recurrence-rules §3.8）。
        """
        occ_ids = {o.get("occurrence_id"): o for o in d["occurrences"] if o.get("occurrence_id")}
        for b in d["bugs"]:
            bid = b.get("bug_id")
            ids = b.get("occurrence_ids")
            if ids is None:
                if any(o.get("bug_id") == bid for o in d["occurrences"]):
                    self.fail(case, "OCC-008", "缺陷存在 occurrence，但 occurrence_ids 字段缺失/未回填", {
                        "bug_id": bid, "actual": sorted(o.get("occurrence_id") for o in d["occurrences"] if o.get("bug_id") == bid)})
                continue
            if not isinstance(ids, list):
                self.fail(case, "OCC-006", "occurrence_ids 必须是数组", {"bug_id": bid, "value": ids})
                continue
            seen = set()
            for oid in ids:
                if oid in seen:
                    self.fail(case, "OCC-009", "occurrence_ids 内部重复", {"bug_id": bid, "occurrence_id": oid})
                    continue
                seen.add(oid)
                o = occ_ids.get(oid)
                if not o:
                    self.fail(case, "OCC-007", "occurrence_ids 引用不存在的发生记录（孤儿引用）", {
                        "bug_id": bid, "occurrence_id": oid})
                elif o.get("bug_id") != bid:
                    self.fail(case, "OCC-009", "occurrence_ids 引用了其他缺陷的发生记录", {
                        "bug_id": bid, "occurrence_id": oid, "actual_bug_id": o.get("bug_id")})
        for o in d["occurrences"]:
            oid, bid = o.get("occurrence_id"), o.get("bug_id")
            b = d["bug_by_id"].get(bid)
            if not oid or not b:
                continue  # 缺少 bug_id / 缺陷不存在已由 OCC-004 报出
            ids = b.get("occurrence_ids")
            if isinstance(ids, list) and oid not in ids:
                self.fail(case, "OCC-008", "发生记录未回填到所属缺陷的 occurrence_ids（反向关联缺失）", {
                    "occurrence_id": oid, "bug_id": bid})

    def check_context_event_ids(self, case, d):
        """REG-022：同一案例内 context_events.event_id 必须存在且唯一（FAIL）。

        能力边界：只查编号唯一性；同一来源消息拆成几个事件、各属什么 event_type 属语义判断。
        """
        seen = {}
        for ev in d["context_events"]:
            eid = ev.get("event_id")
            if not eid:
                self.fail(case, "CTX-004", "非缺陷事件缺少 event_id", {"source_key": ev.get("source_key")})
                continue
            if eid in seen:
                self.fail(case, "CTX-004", "非缺陷事件编号重复（同一来源拆出的多个事件必须各自唯一）", {
                    "event_id": eid, "source_key": ev.get("source_key"),
                    "first_source_key": seen[eid]})
            else:
                seen[eid] = ev.get("source_key")

    def check_context_event(self, case, ev, scope):
        eid = ev.get("event_id") or "<no-id>"
        self.check_enum(case, "event_type", ev.get("event_type"), "context_events", eid)
        sk = ev.get("source_key")
        if not sk or sk not in self.by_key:
            self.fail(case, "CTX-002", "非缺陷事件 source_key 不在原始输入中", {"event_id": eid, "source_key": sk})
        if scope and sk and sk not in scope:
            self.fail(case, "CTX-003", "非缺陷事件引用本案例之外的记录", {"event_id": eid, "source_key": sk})
        if not ev.get("summary") or not ev.get("reason"):
            self.fail(case, "CTX-002", "非缺陷事件缺少 summary/reason", {"event_id": eid})

    def check_refs(self, case, d):
        # 证据 -> 缺陷引用
        for e in d["evidence"]:
            for link in e.get("bug_links") or []:
                if link.get("bug_id") not in d["bug_by_id"]:
                    self.fail(case, "REF-001", "证据关联的缺陷不存在", {"evidence_id": e.get("evidence_id"), "bug_id": link.get("bug_id")})
        # 归并无环
        graph = {b.get("bug_id"): (b.get("merge") or {}).get("merged_into") for b in d["bugs"]}
        for start in graph:
            seen = set()
            cur = start
            while cur and cur in graph:
                if cur in seen:
                    self.fail(case, "REF-002", "merge.merged_into 成环", {"bug_id": start})
                    break
                seen.add(cur)
                cur = graph.get(cur)
        # 主键唯一
        for name, items, key in (("bugs", d["bugs"], "bug_id"), ("evidence", d["evidence"], "evidence_id"),
                                 ("occurrences", d["occurrences"], "occurrence_id")):
            ids = [x.get(key) for x in items if x.get(key)]
            if len(ids) != len(set(ids)):
                self.fail(case, "REF-003", "%s 主键重复" % name)
        # 更正链引用
        for e in d["evidence"]:
            for field in ("supersedes", "superseded_by"):
                tgt = e.get(field)
                if tgt and tgt not in d["evidence_by_id"]:
                    self.fail(case, "EV-005", "%s 指向不存在的证据" % field, {"evidence_id": e.get("evidence_id"), "target": tgt})
        # 去重事件提醒
        deduped = self.deduped_occurrences(d)
        if len(deduped) < len([o for o in d["occurrences"] if o.get("kind") in ENUMS["occurrence_kind"]]):
            self.warn(case, "OCC-003", "存在同缺陷同一事件的重复 occurrence 记录；统计已按 §3.8 去重，原始记录保留", {
                "raw": len(d["occurrences"]), "deduped": len(deduped)})

    def deduped_occurrences(self, d):
        return dedupe_occurrences(d["occurrences"], d["evidence_by_id"])

    @staticmethod
    def role_of(d, eid, bid):
        return role_of_evidence(d["evidence_by_id"], eid, bid)

    # ---------- 统计 ----------
    def case_counts(self, d, entry):
        case = d["case_id"]
        bugs = []
        bug_ids = entry.get("bug_ids")
        if bug_ids is None:
            # 退化：按案例 scope 证据反查缺陷
            scope = set(self.scopes.get(case, []))
            bug_ids = [b.get("bug_id") for b in d["bugs"]
                       if any((d["evidence_by_id"].get(eid) or {}).get("source_key") in scope for eid in (b.get("evidence_ids") or []))]
        computed, missing_bug_ids, missing_ev_ids = compute_counts(
            d["bugs"], d["evidence"], d["occurrences"], d["transitions"], d["context_events"],
            evidence_by_id=d["evidence_by_id"], bug_ids=bug_ids, evidence_ids=entry.get("evidence_ids"))
        for bid in missing_bug_ids:
            self.fail(case, "REF-001", "actual_counts.bug_ids 指向不存在的缺陷", {"bug_id": bid})
        for eid in missing_ev_ids:
            self.fail(case, "STAT-005", "actual_counts.evidence_ids 指向不存在的证据", {"evidence_id": eid})
        return computed

    def check_stats(self, case, d):
        ac = d["actual_counts"]
        entry = None
        if isinstance(ac, dict):
            if "cases" in ac:
                cases = ac["cases"]
                if isinstance(cases, dict):
                    entry = cases.get(case)
                elif isinstance(cases, list):
                    entry = next((x for x in cases if x.get("case_id") == case), None)
            if entry is None and ac.get("case_id") == case:
                entry = ac
        if entry is None:
            self.fail(case, "STAT-001", "缺少本案例 actual_counts", {"path": os.path.join(d["root"], "reports/actual_counts.json")})
            return
        declared = entry.get("counts") or entry.get("actual_counts") or {}
        computed = self.case_counts(d, entry)
        for f in STAT_FIELDS:
            if f == "recurrence_by_subtype":
                continue
            if f not in declared:
                self.fail(case, "STAT-001", "actual_counts 缺少字段", {"field": f})
                continue
            if declared.get(f) is None:
                if f in ("suspect_defects", "independent_occurrences"):
                    continue  # 允许 undetermined
                self.fail(case, "STAT-002", "actual_counts 字段为 null 但该指标不允许缺省", {"field": f})
                continue
            if declared.get(f) != computed[f]:
                self.fail(case, "STAT-002", "actual_counts 与输出记录重算不一致", {
                    "field": f, "declared": declared.get(f), "computed": computed[f]})
        sub = declared.get("recurrence_by_subtype")
        if sub is None:
            self.fail(case, "STAT-003", "缺少 recurrence_by_subtype", {})
        else:
            if sub != computed["recurrence_by_subtype"]:
                self.fail(case, "STAT-003", "复发子类型分布与重算不一致", {"declared": sub, "computed": computed["recurrence_by_subtype"]})
            if sum(v for v in sub.values() if isinstance(v, int)) != computed["recurrence_events"]:
                self.fail(case, "STAT-003", "复发子类型合计不等于 recurrence_events", {"subtype": sub, "computed": computed["recurrence_events"]})
        # verified_environments
        if "verified_environments" in declared:
            dv = declared["verified_environments"]
            if computed["_verified_environments"]:
                if isinstance(dv, str) or set(dv or []) != set(computed["_verified_environments"]):
                    self.fail(case, "STAT-006", "verified_environments 与流转记录不一致", {
                        "declared": dv, "computed": computed["_verified_environments"]})
            else:
                if not (isinstance(dv, str) and ("未知" in dv or "unknown" in dv.lower())):
                    self.fail(case, "STAT-006", "无可归一环境时必须报未知，不得写 0 或空", {"declared": dv})
        # coverage
        if not declared.get("coverage"):
            self.fail(case, "STAT-004", "actual_counts 缺少 coverage", {})
        # 非缺陷事件计数
        for field, etype in EVENT_PREFIX.items():
            if field in declared and declared[field] != computed["_event_counts"].get(etype, 0):
                self.fail(case, "STAT-002", "非缺陷事件计数与 context_events 不一致", {
                    "field": field, "declared": declared[field], "computed": computed["_event_counts"].get(etype, 0)})
        # fix_actions：V0.1.6 三分口径（0 / 整数 / null + note）
        fa = declared.get("fix_actions")
        if fa is not None and (not isinstance(fa, int) or isinstance(fa, bool)):
            self.fail(case, "STAT-007", "fix_actions 只能是整数或 null", {"declared": fa})
        note = entry.get("fix_actions_note") or declared.get("fix_actions_note")
        bugs = [d["bug_by_id"].get(bid) for bid in (entry.get("bug_ids") or []) if d["bug_by_id"].get(bid)]
        fix_ev = set()
        for b in bugs:
            for eid in b.get("evidence_ids") or []:
                e = d["evidence_by_id"].get(eid) or {}
                for link in e.get("bug_links") or []:
                    if link.get("bug_id") == b.get("bug_id") and link.get("role") in ("primary_fix", "related_fix"):
                        fix_ev.add(eid)
        mr_ev = {e.get("evidence_id") for e in d["evidence"] if e.get("kind") == "mr"}
        if "fix_actions" not in declared and "fix_actions" not in entry:
            self.fail(case, "FIX-003", "actual_counts 缺少 fix_actions（已知无修复动作写 0，未知写 null + fix_actions_note）", {})
        elif fa is None and not note:
            self.fail(case, "FIX-002", "fix_actions=null 但未提供 fix_actions_note 说明无法确定的原因", {})
        elif fa == 0 and (fix_ev or mr_ev):
            self.fail(case, "FIX-001", "fix_actions=0 但存在修复证据", {
                "fix_evidence": sorted(fix_ev)[:5], "mr_evidence": sorted(x for x in mr_ev if x)[:5]})
        elif isinstance(fa, int) and fa > 0 and not fix_ev:
            self.warn(case, "FIX-004", "fix_actions>0 但无可枚举的 primary_fix/related_fix 证据（可能使用了非证据推断）", {"declared": fa})
        # coverage 必备要素（V0.1.6，STAT-008）
        cov = declared.get("coverage")
        missing = self.coverage_missing(cov)
        if missing:
            self.fail(case, "STAT-008", "coverage 缺少必备要素", {"missing": missing, "coverage": cov})

    @staticmethod
    def coverage_missing(cov):
        if cov is None:
            return ["coverage"]
        if isinstance(cov, dict):
            miss = []
            for k in ("time_window", "sources", "time_precision", "unknown_counts"):
                if not cov.get(k):
                    miss.append(k)
            ed = cov.get("event_dedupe")
            if not isinstance(ed, dict):
                miss.append("event_dedupe")
            else:
                for k in ("confirmed_merged", "pending_review"):
                    if ed.get(k) is None:
                        miss.append("event_dedupe.%s" % k)
            return miss
        s = str(cov)
        miss = []
        if not re.search(r"时间窗|时间范围", s):
            miss.append("时间窗")
        if not re.search(r"来源", s):
            miss.append("来源")
        if not re.search(r"精度", s):
            miss.append("时间精度")
        if not re.search(r"未知", s):
            miss.append("未知数量")
        if not re.search(r"去重", s):
            miss.append("事件去重")
        if not re.search(r"待复核|复核", s):
            miss.append("去重待复核数")
        if not re.search(r"\d", s):
            miss.append("数量")
        return miss

    def check_offline_keys(self, case, d):
        """OFF-001~003：offline 临时键前缀/格式、案例内唯一；禁正式形态编号。"""
        ids = []
        for b in d["bugs"]:
            if b.get("bug_id"):
                ids.append(("bug", b["bug_id"]))
        for e in d["evidence"]:
            if e.get("evidence_id"):
                ids.append(("evidence", e["evidence_id"]))
        for o in d["occurrences"]:
            if o.get("occurrence_id"):
                ids.append(("occurrence", o["occurrence_id"]))
        for t in d["transitions"]:
            if t.get("transition_id"):
                ids.append(("transition", t["transition_id"]))
        for r in d["review"]:
            if r.get("review_id"):
                ids.append(("review", r["review_id"]))
        mode = str(d.get("mode") or "").lower()
        any_offline = any(str(i).startswith("offline-") for _, i in ids)
        if not (mode == "offline" or any_offline):
            return
        for kind, i in ids:
            if FORMAL_LIKE_RE.match(str(i)) or str(i).startswith("TEST-"):
                self.fail(case, "OFF-003", "offline 出现正式形态编号（含 TEST-*）", {"kind": kind, "id": i})
        run_id = d["actual_counts"].get("run_id") or ""
        if not run_id:
            self.fail(case, "OFF-001", "offline 运行缺少 run_id，无法核验临时键前缀", {})
            return
        prefix = "offline-%s-" % run_id
        for kind, i in ids:
            i = str(i)
            if not i.startswith(prefix) or not OFFLINE_ID_RE.match(i):
                self.fail(case, "OFF-001", "offline 对象编号未按 offline-<run_id>-<TYPE>-<NNNN> 命名", {
                    "kind": kind, "id": i, "expected_prefix": prefix})
        seen = {}
        for kind, i in ids:
            if i in seen:
                self.fail(case, "OFF-002", "同一案例内临时键重复", {"id": i})
            seen[i] = kind

    # ---------- 跨案例污染 ----------
    def shingles(self, text, n):
        s = norm_ws(text)
        out = set()
        for i in range(0, max(0, len(s) - n + 1)):
            piece = s[i:i + n]
            cjk = sum(1 for ch in piece if "一" <= ch <= "鿿")
            if cjk >= max(4, n - 2):
                out.add(piece)
        return out

    def has_attachment_ref(self, rec):
        """V0.1.7：记录是否存在附件引用（自带 resource_refs 或正文含 mediaId/fileId 等标识）。"""
        if not rec:
            return False
        refs = rec.get("resource_refs")
        if isinstance(refs, list) and refs:
            return True
        if isinstance(refs, str) and refs.strip():
            return True
        return bool(ATTACH_REF_RE.search(rec.get("text") or ""))

    def check_attachment(self, case, d):
        """V0.1.7 ATT-001/002：附件引用 ≠ 附件内容已获取。

        ATT-001（WARN）：记录存在附件引用，但既无 kind=file 证据（已取得实体），
                         也无 event_type=evidence_gap 的留痕。对 candidate 混合消息同样适用。
        ATT-002（WARN）：存在 kind=file 证据，但对应原始记录既不是 file 来源、也无任何附件引用
                         （疑似凭引用或凭空生成附件内容）。
        """
        content_keys = {e.get("source_key") for e in d["evidence"] if e.get("kind") == "file"}
        gap_keys = {ev.get("source_key") for ev in d["context_events"]
                    if ev.get("event_type") == "evidence_gap"}
        for line in d["filters"]:
            sk = line.get("source_key")
            rec = self.by_key.get(sk) or {}
            if not self.has_attachment_ref(rec):
                continue
            if sk in content_keys or sk in gap_keys:
                continue
            self.warn(case, "ATT-001",
                      "记录含附件引用，但既无附件内容证据也无 evidence_gap 留痕（附件获取状态未登记）",
                      {"source_key": sk, "filter_decision": line.get("filter_decision")})
        for e in d["evidence"]:
            if e.get("kind") != "file":
                continue
            sk = e.get("source_key")
            rec = self.by_key.get(sk) or {}
            if rec.get("source") == "file":
                continue
            if not self.has_attachment_ref(rec):
                self.warn(case, "ATT-002",
                          "存在 kind=file 证据，但原始记录无附件引用/实体依据（疑似编造附件内容）",
                          {"evidence_id": e.get("evidence_id"), "source_key": sk})

    def check_contamination(self, case, d):
        n = self.contamination_min_len
        own_text = "\n".join((self.by_key.get(sk, {}) or {}).get("text") or "" for sk in self.scopes.get(case, []))
        own = self.shingles(own_text, n)
        foreign = set()
        for other, keys in self.scopes.items():
            if other == case:
                continue
            for sk in keys:
                foreign |= self.shingles((self.by_key.get(sk, {}) or {}).get("text") or "", n)
        foreign -= own
        if not foreign:
            return
        bug_text = "\n".join(str(b.get(k) or "") for b in d["bugs"]
                             for k in ("title", "actual_behavior", "expected_behavior", "trigger_conditions", "impact"))
        hits = sorted(self.shingles(bug_text, n) & foreign)
        if hits:
            self.fail(case, "ISO-002", "缺陷描述包含仅出现在其他案例输入中的原文片段（跨案例上下文污染）", {
                "hits": hits[:8], "count": len(hits)})

    # ---------- 入口 ----------
    def run(self, runs_root, only_cases=None, single=None):
        self.check_index()
        case_roots = {}
        if single:
            case_roots[single[0]] = single[1]
        else:
            for name in sorted(os.listdir(runs_root)):
                root = os.path.join(runs_root, name)
                if os.path.isdir(root):
                    case_roots[name] = root
        if only_cases:
            case_roots = {k: v for k, v in case_roots.items() if k in set(only_cases)}
        offline_seen = {}
        all_seen = {}
        offline_run = False
        for case_id, root in case_roots.items():
            d = self.load_case(case_id, root)
            self.check_case(d)
            pairs = []
            for kind, items, key in (("bug", d["bugs"], "bug_id"), ("evidence", d["evidence"], "evidence_id"),
                                     ("occurrence", d["occurrences"], "occurrence_id"),
                                     ("transition", d["transitions"], "transition_id"),
                                     ("review", d["review"], "review_id"),
                                     ("context_event", d["context_events"], "event_id"),
                                     ("candidate", d["candidates"], "candidate_id")):
                for x in items:
                    v = x.get(key)
                    if v:
                        pairs.append((kind, str(v)))
            ids = [i for _, i in pairs]
            if str(d.get("mode") or "").lower() == "offline" or any(i.startswith("offline-") for i in ids):
                offline_run = True
            for i in ids:
                offline_seen.setdefault(i, []).append(case_id)
            for kind, i in pairs:
                all_seen.setdefault(i, []).append((case_id, kind))
        if offline_run:
            for i, cases in offline_seen.items():
                uniq = sorted(set(cases))
                if i.startswith("offline-") and len(uniq) > 1:
                    for c in uniq[1:]:
                        self.fail(c, "OFF-002", "offline 临时键跨案例重复（同 run 内必须唯一）", {"id": i, "cases": uniq})
        # V0.1.8（跨案例隔离）：同一对象编号在多个案例重复出现
        shared_fail = {"evidence", "occurrence", "transition", "review", "context_event", "candidate"}
        for i, entries in all_seen.items():
            uniq = sorted({c for c, _ in entries})
            if len(uniq) <= 1 or i.startswith("offline-"):
                continue  # offline 重复由 OFF-002 负责
            kinds = sorted({k for _, k in entries})
            detail = {"id": i, "cases": uniq, "kinds": kinds}
            if set(kinds) & shared_fail:
                for c in uniq[1:]:
                    self.fail(c, "ISO-004", "对象编号跨案例重复（案例间编号/引用必须隔离）", detail)
            elif "bug" in kinds:
                for c in uniq[1:]:
                    self.warn(c, "ISO-004", "缺陷编号在多个案例出现（若为同一项目缺陷共享请说明，否则应隔离）", detail)
        fails = [r for r in self.results if r["severity"] == "FAIL"]
        warns = [r for r in self.results if r["severity"] == "WARN"]
        summary = {
            "ok": len(fails) == 0,
            "cases": sorted(case_roots),
            "fail_count": len(fails),
            "warn_count": len(warns),
            "by_code": {},
        }
        for r in self.results:
            key = r["code"] + ":" + r["severity"]
            summary["by_code"][key] = summary["by_code"].get(key, 0) + 1
        return {"summary": summary, "checks": self.results}


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 确定性校验")
    ap.add_argument("--index", required=True, help="bc_preprocess.py 输出目录或 records_index.jsonl")
    ap.add_argument("--runs-root", help="案例运行根目录（每个子目录一个 case_id）")
    ap.add_argument("--run-dir", help="单个案例运行目录")
    ap.add_argument("--case-id", help="配合 --run-dir 的案例 ID")
    ap.add_argument("--only", nargs="*", help="只校验指定案例")
    ap.add_argument("--raw-root", help="raw_pointer.path 的解析根目录")
    ap.add_argument("--contamination-min-len", type=int, default=10)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not args.runs_root and not (args.run_dir and args.case_id):
        ap.error("必须提供 --runs-root 或 --run-dir + --case-id")
    ck = Checker(args.index, args.raw_root, args.contamination_min_len)
    result = ck.run(args.runs_root, args.only, (args.case_id, args.run_dir) if args.run_dir else None)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0 if result["summary"]["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
