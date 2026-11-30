#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_fixtures.py — 生成脚本验证夹具（仅用于验证 bc_validate.py，不是 Skill 产物）。

clean/     按 V0.1.8 口径构造的正确输出（用于证明校验器不误报；已按 REG-011/021 建立
           filter_results.candidate_ids ⇄ candidates.source_refs、bugs.occurrence_ids ⇄
           occurrences.bug_id 双向关联）
defective/ 复刻历轮验收 P0 缺陷特征（用于证明校验器能抓到 DEF-001~004 等）
"""
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(BASE, "fixtures", "index", "records_index.jsonl")
OUT = os.path.join(BASE, "fixtures")
RUN = "run-261126-01-fixture"

with open(INDEX, encoding="utf-8") as f:
    IDX = {json.loads(l)["source_key"]: json.loads(l) for l in f if l.strip()}


def rec(key):
    return IDX[key]


def q(key, marker, before=0, after=90):
    t = rec(key)["text"]
    i = t.find(marker)
    if i < 0:
        raise SystemExit("marker not found: %s in %s" % (marker, key))
    return t[max(0, i - before): i + len(marker) + after]


def ev(eid, key, role, bid, quote, supersedes=None, superseded_by=None):
    r = rec(key)
    d = {
        "evidence_id": eid,
        "source": r["source"],
        "source_key": key,
        "kind": {"dingtalk": "message", "gitlab": "commit", "zentao": "bug_record"}.get(r["source"], "file"),
        "source_time": r["source_time_iso"],
        "content_sha256": r["content_sha256"],
        "summary": "夹具证据 %s" % ",".join(r["refs"]),
        "quote": quote,
        "raw_pointer": {"path": "records_index.jsonl", "source_key": key,
                        "locator": "/source_key"},
        "bug_links": [{"bug_id": bid, "role": role, "basis": "夹具构造", "linked_at": "2026-11-26T17:30:00+08:00"}] if bid else [],
    }
    if supersedes:
        d["supersedes"] = supersedes
    if superseded_by:
        d["superseded_by"] = superseded_by
    return d


def filter_line(key, decision, triage, reason, candidate_ids=None, role=None, bid=None, record_type="message"):
    cid = candidate_ids or []
    return {
        "run_id": RUN, "batch_id": "fixture-batch", "source_key": key,
        "record_type": record_type, "filter_decision": decision,
        "priority": "mid", "triage_reason": triage, "reason": reason,
        "analyzed_fields": ["text"], "candidate_ids": cid,
        "evidence_role": role, "linked_bug_id": bid,
        "decided_at": "2026-11-26T17:30:00+08:00",
    }


def candidate(cid, title, refs):
    return {
        "candidate_id": cid,
        "bug_candidate": {"project": "offline-test", "title": title, "module": {"name": "夹具", "confidence": "inferred"},
                          "category": "defect", "trigger_conditions": "见证据", "actual_behavior": "见证据",
                          "expected_behavior": "见证据", "environment": {"name": None, "version": None, "raw_text": None},
                          "first_observed_at": rec(refs[0])["source_time_iso"], "root_cause": {"summary": None, "status": "unknown"}},
        "source_refs": refs, "created_by_run": RUN,
    }


def match(cid, bid):
    return {"candidate_id": cid, "match_result": "new", "confidence": "high", "target_bug_id": bid,
            "match_basis": ["夹具首建"], "differences": [], "missing_evidence": []}


def bug(bid, title, category, lifecycle, ev_ids, first_time, anchors, actual="见证据", related=None):
    return {
        "bug_id": bid, "project": "offline-test", "title": title,
        "module": {"name": "夹具", "confidence": "confirmed"}, "category": category,
        "trigger_conditions": "见证据", "actual_behavior": actual, "expected_behavior": "见证据",
        "impact": None, "environment": {"name": None, "version": None, "raw_text": None},
        "first_observed_at": first_time, "root_cause": {"summary": None, "status": "unknown"},
        "lifecycle": lifecycle, "source_status": {},
        "recurrence_signals": [], "occurrence_ids": [], "evidence_ids": ev_ids,
        "related": related or [], "merge": {"merged_into": None, "reason": None, "merged_at": None},
        "review": {"needed": False, "reason": None, "fields_unverified": []},
        "fact_anchors": anchors,
        "created_at": "2026-11-26T17:30:00+08:00", "updated_at": "2026-11-26T17:30:00+08:00",
        "created_by_run": RUN,
    }


def anchor(fact, eid, quote):
    return {"fact": fact, "evidence_id": eid, "quote": quote}


def occ(oid, bid, kind, time, ev_ids, env=None):
    return {"occurrence_id": oid, "bug_id": bid, "kind": kind, "observed_at": time,
            "environment": env, "reported_by": None, "evidence_ids": ev_ids,
            "basis": "夹具构造", "confirmed_by": "run", "diff_note": None, "verified": False}


def counts(**kw):
    base = {
        "confirmed_defects": 0, "suspect_defects": 0, "evidence_items": 0,
        "fix_actions": 0, "independent_occurrences": 0, "recurrence_events": 0,
        "repeat_unresolved_events": 0, "unresolved_open_bugs": 0, "related_cases": 0,
        "bugs_without_occurrence": 0,
        "recurrence_by_subtype": {"repeat_after_fix": 0, "rollback_regress": 0},
        "verified_environments": "未知（输入未给出可归一环境；按 §3.7 报未知，不写 0）",
        "coverage": "夹具覆盖：时间窗按输入；来源按案例；时间精度 seconds；未知 0 条；事件去重已确认合并 0 组、待复核 0 条；未覆盖：无",
    }
    base.update(kw)
    return base


def write_case(root, case_id, filters, candidates, matches, context, bugs, evidence, occs, transitions, c, reviews=None, mode=None, run_id=None):
    lib = os.path.join(root, "library")
    proc = os.path.join(root, "process")
    rep = os.path.join(root, "reports")
    for d in (lib, proc, rep):
        os.makedirs(d, exist_ok=True)
    with open(os.path.join(proc, "filter_results.jsonl"), "w", encoding="utf-8") as f:
        for x in filters:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(os.path.join(proc, "candidates.jsonl"), "w", encoding="utf-8") as f:
        for x in candidates:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(os.path.join(proc, "match_results.json"), "w", encoding="utf-8") as f:
        json.dump({"batch_id": "fixture-batch", "generated_at": "2026-11-26T17:30:00+08:00", "items": matches}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(proc, "context_events.jsonl"), "w", encoding="utf-8") as f:
        for x in context:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(os.path.join(lib, "bugs.json"), "w", encoding="utf-8") as f:
        json.dump(bugs, f, ensure_ascii=False, indent=2)
    with open(os.path.join(lib, "evidence.json"), "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)
    with open(os.path.join(lib, "occurrences.json"), "w", encoding="utf-8") as f:
        json.dump(occs, f, ensure_ascii=False, indent=2)
    with open(os.path.join(lib, "transitions.jsonl"), "w", encoding="utf-8") as f:
        for x in transitions:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(os.path.join(lib, "review_queue.json"), "w", encoding="utf-8") as f:
        json.dump(reviews or [], f)
    # V0.1.8：备份关联按 occurrences.bug_id 确定性回填（clean 夹具必须满足 REG-021）
    for b in bugs:
        b["occurrence_ids"] = [o["occurrence_id"] for o in
                               sorted(occs, key=lambda x: str(x.get("observed_at") or ""))
                               if o.get("bug_id") == b["bug_id"]]
    with open(os.path.join(lib, "bugs.json"), "w", encoding="utf-8") as f:
        json.dump(bugs, f, ensure_ascii=False, indent=2)
    payload = {"run_id": run_id or RUN, "cases": {case_id: {
        "counts": c,
        "bug_ids": [b["bug_id"] for b in bugs],
        "evidence_ids": sorted({e["evidence_id"] for e in evidence}),
    }}}
    if mode:
        payload["mode"] = mode
    with open(os.path.join(rep, "actual_counts.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


K_G10 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgCmF5P8WrpyrQQAH36nsppg=="
K_G11 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgZbdxftOXDrLg6RROg717zA=="
K_G23 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgjIQSGx9fu/qInPXwuhu4Ww=="
K_G24 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msg1zMWZXBYJx6w9n9Ra5Q7nA=="
K_G25 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgKR5kraW1xu/4hMnyrx0wow=="
K_G26 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msg44lR2Nrg5oqfYyfqYJgZ/A=="
K_G29 = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgJueAW9ZAVbWMpuK80GsnxA=="
K_E5 = "gitlab:soso_data_center:2c70dbdb5d8589ca53701656dd3965806af625a8"
K_Z14686 = "zentao:zentao-main:14686"
K_E12 = "gitlab:soso_data_center:71bc6835100118a62a4784dbd0b0f381122aeb36"
K_E9 = "gitlab:soso_data_center:534ac0ce23f820ed2ab4d5e5e7ee76fa6701e510"


def case_a5():
    b = "A5-1"
    e1 = ev("EV-A5-G10", K_G10, "report", b, q(K_G10, "匹配加工策略失败", 10, 20))
    e2 = ev("EV-A5-G11", K_G11, "report", b, q(K_G11, "前端解析失败就把每个文件统一标成", 0, 30))
    bg = bug(b, "[数据归集] 502 被前端统一显示为匹配失败", "defect", "fixed_unverified", [e1["evidence_id"], e2["evidence_id"]],
             rec(K_G10)["source_time_iso"], [
                 anchor("前端把 502/非 JSON 响应统一显示为「匹配失败」", e2["evidence_id"], q(K_G11, "前端解析失败就把每个文件统一标成", 0, 30)),
                 anchor("匹配加工策略失败的现象来自部署闪断，不是匹配逻辑缺陷", e1["evidence_id"], q(K_G10, "匹配加工策略失败", 10, 20)),
             ])
    f = [filter_line(K_G10, "evidence_only", "report", "环境诱因下的现象原点，挂到提示缺陷", role="report", bid=b),
         filter_line(K_G11, "candidate", "report", "诊断结论：前端吞掉 502（本候选的产生来源）",
                     candidate_ids=["CAND-A5-1"])]
    c = candidate("CAND-A5-1", "[数据归集] 502 被前端统一显示为匹配失败", [K_G11])
    ctx = [{"event_id": "CE-A5-1", "event_type": "environment_event", "source_key": K_G10,
            "summary": "soso-dev dc_frontend 10:38~10:49 重新部署导致 /match 返回 502",
            "reason": "部署闪断属环境事件，不进缺陷库", "evidence_ids": [e1["evidence_id"]]}]
    o = [occ("OC-A5-1", b, "first", rec(K_G10)["source_time_iso"], [e1["evidence_id"]])]
    tr = [{"transition_id": "TR-A5-1", "field": "lifecycle", "from": "open", "to": "fixed_unverified",
           "evidence_ids": [e2["evidence_id"]], "reason": "MR 修复错误提示", "at": "2026-11-19T10:00:00+08:00"}]
    cnt = counts(confirmed_defects=1, evidence_items=2, fix_actions=1, independent_occurrences=1, environment_events=1,
                 coverage="时间窗 2026-11-18（当日）；来源 dingtalk（G10/G11）；时间精度 seconds；未知 1 条（G10 截图缺失）；事件去重已确认合并 0 组、待复核 0 条；未覆盖：G10 截图")
    return f, [c], [match("CAND-A5-1", b)], ctx, [bg], [e1, e2], o, tr, cnt


def case_a6():
    e1 = ev("EV-A6-G26", K_G26, None, None, q(K_G26, "数据小队群里看不到", 20, 20))
    e2 = ev("EV-A6-G29", K_G29, None, None, q(K_G29, "任务执行失败", 0, 30))
    f = [filter_line(K_G26, "context", "evidence_gap", "别线操作、本群不可见，标 partial"),
         filter_line(K_G29, "context", "platform_broadcast", "平台执行失败模板，不是产品缺陷")]
    ctx = [{"event_id": "CE-A6-1", "event_type": "evidence_gap", "source_key": K_G26,
            "summary": "四连发在数据小队群不可见", "reason": "证据缺口，partial=true", "evidence_ids": [e1["evidence_id"]]},
           {"event_id": "CE-A6-2", "event_type": "platform_incident", "source_key": K_G29,
            "summary": "员工返回内容不完整，任务未完成", "reason": "平台侧播报，不入业务缺陷库", "evidence_ids": [e2["evidence_id"]]}]
    cnt = counts(evidence_items=2, evidence_gaps=1, platform_incidents=1,
                 coverage="时间窗 2026-11-24（当日）；来源 dingtalk（G26/G29）；时间精度 seconds；未知 1 条（外发明细缺失）；事件去重已确认合并 0 组、待复核 0 条")
    return f, [], [], ctx, [], [e1, e2], [], [], cnt


def case_a7():
    b = "A7-1"
    e1 = ev("EV-A7-G23", K_G23, "report", b, q(K_G23, "99.9%", 20, 20), superseded_by="EV-A7-G24")
    e2 = ev("EV-A7-G24", K_G24, "report", b, q(K_G24, "没有文本层的 842 页", 30, 40), supersedes="EV-A7-G23")
    e3 = ev("EV-A7-G25", K_G25, "report", b, q(K_G25, "文本层通道只出", 30, 30))
    bg = bug(b, "[解析] 薄文本层/扫描页未按规则分流", "defect", "open",
             [e1["evidence_id"], e2["evidence_id"], e3["evidence_id"]], rec(K_G23)["source_time_iso"], [
                 anchor("51 个 PDF 共 8,041 页，没有文本层的 842 页", e2["evidence_id"], q(K_G24, "没有文本层的 842 页", 30, 40)),
                 anchor("抽样 4 页走文本层通道只出 25 到 28 个字", e3["evidence_id"], q(K_G25, "文本层通道只出", 30, 30)),
             ])
    f = [filter_line(K_G23, "candidate", "report", "初版数字，已被 G24 更正（本候选的来源之一）",
                     candidate_ids=["CAND-A7-1"]),
         filter_line(K_G24, "candidate", "report", "更正后的权威数字（本候选的来源之一）",
                     candidate_ids=["CAND-A7-1"]),
         filter_line(K_G25, "candidate", "report", "同批验收抽样佐证（本候选的来源之一）",
                     candidate_ids=["CAND-A7-1"])]
    c = candidate("CAND-A7-1", "[解析] 薄文本层/扫描页未按规则分流", [K_G23, K_G24, K_G25])
    o = [occ("OC-A7-1", b, "first", rec(K_G23)["source_time_iso"], [e1["evidence_id"], e2["evidence_id"]])]
    cnt = counts(confirmed_defects=1, evidence_items=3, fix_actions=0, independent_occurrences=1, unresolved_open_bugs=1,
                 coverage="时间窗 2026-11-23（当日）；来源 dingtalk（G23/G24/G25）；时间精度 seconds；未知 0 条；事件去重已确认合并 0 组、待复核 0 条")
    return f, [c], [match("CAND-A7-1", b)], [], [bg], [e1, e2, e3], o, [], cnt


def case_004():
    b = "004-1"
    e1 = ev("EV-004-E5", K_E5, "primary_fix", b, q(K_E5, "禅道 #14686", 40, 10))
    e2 = ev("EV-004-Z14686", K_Z14686, "report", b, q(K_Z14686, "openedDate", 0, 40))
    bg = bug(b, "[dc] 表格切片分隔行与表头识别错误", "defect", "fixed_unverified",
             [e1["evidence_id"], e2["evidence_id"]], rec(K_Z14686)["source_time_iso"], [
                 anchor("表格切片修复覆盖禅道 #14686", e1["evidence_id"], q(K_E5, "禅道 #14686", 40, 10)),
                 anchor("禅道 #14686 由庄艳雯于 2026-11-17 打开", e2["evidence_id"], q(K_Z14686, "openedDate", 0, 40)),
             ])
    f = [filter_line(K_E5, "candidate", "fix_prefix", "中文修复提交，含禅道编号", candidate_ids=["CAND-004-1"], record_type="commit_normal"),
         filter_line(K_Z14686, "evidence_only", "bug_record", "禅道单快照挂到缺陷", role="report", bid=b, record_type="zentao_bug")]
    c = candidate("CAND-004-1", "[dc] 表格切片分隔行与表头识别错误", [K_E5])
    o = [occ("OC-004-1", b, "first", rec(K_Z14686)["source_time_iso"], [e2["evidence_id"]])]
    tr = [{"transition_id": "TR-004-1", "field": "lifecycle", "from": "open", "to": "fixed_unverified",
           "evidence_ids": [e1["evidence_id"]], "reason": "修复已合并未复验", "at": "2026-11-18T16:00:00+08:00"}]
    cnt = counts(confirmed_defects=1, evidence_items=2, fix_actions=1, independent_occurrences=1,
                 coverage="时间窗 2026-11-17~11-18；来源 gitlab+zentao；时间精度 seconds；未知 1 条（复验记录缺失）；事件去重已确认合并 0 组、待复核 0 条")
    return f, [c], [match("CAND-004-1", b)], [], [bg], [e1, e2], o, tr, cnt


def case_007():
    b = "007-1"
    e1 = ev("EV-007-E12", K_E12, "related_fix", b, q(K_E12, "文本层兜底", 20, 30))
    bg = bug(b, "[解析] 质检整改一批中的多个问题域", "suspect", "open", [e1["evidence_id"]], rec(K_E12)["source_time_iso"], [])
    f = [filter_line(K_E12, "candidate", "merge_commit", "Merge 正文列出 5 个问题域，逐域待确认", candidate_ids=["CAND-007-1"], record_type="commit_merge"),
         filter_line(K_E9, "candidate", "merge_commit", "MR!167 带禅道锚点，进复核", candidate_ids=["CAND-007-2"], record_type="commit_merge")]
    c = [candidate("CAND-007-1", "[解析] 质检整改一批中的多个问题域", [K_E12]),
         candidate("CAND-007-2", "[解析] #15030 乱码误判四条修法", [K_E9])]
    m = [match("CAND-007-1", b),
         {"candidate_id": "CAND-007-2", "match_result": "review", "confidence": "medium", "target_bug_id": None,
          "match_basis": ["MR 正文含禅道锚点 #15030，需人工确认"], "differences": [], "missing_evidence": ["独立现象证据"]}]
    cnt = counts(confirmed_defects=0, suspect_defects=1, evidence_items=1, fix_actions=1, independent_occurrences=0, unresolved_open_bugs=1,
                 bugs_without_occurrence=1,
                 coverage="时间窗 2026-11-23；来源 gitlab；时间精度 seconds；未知 5 条（各问题域独立现象证据缺失）；事件去重已确认合并 0 组、待复核 0 条")
    return f, c, m, [], [bg], [e1], [], [], cnt


def build_clean(root):
    for cid, fn in (("TC-A5", case_a5), ("TC-A6", case_a6), ("TC-A7", case_a7),
                    ("TC-004", case_004), ("TC-007", case_007)):
        f, c, m, ctx, bugs, evs, occs, tr, cnt = fn()
        write_case(os.path.join(root, cid), cid, f, c, m, ctx, bugs, evs, occs, tr, cnt)


def mutate_defective(root):
    # TC-A5: 伪造 G10/G11 message_id + 错时间 + 丢 context event
    p = os.path.join(root, "TC-A5", "library", "evidence.json")
    evs = json.load(open(p, encoding="utf-8"))
    evs[0]["source_key"] = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgFAKEG10=="
    evs[1]["source_key"] = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgFAKEG11=="
    json.dump(evs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-A5", "library", "bugs.json")
    bugs = json.load(open(p, encoding="utf-8"))
    bugs[0]["first_observed_at"] = "2026-11-17T10:46:25+08:00"
    json.dump(bugs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    open(os.path.join(root, "TC-A5", "process", "context_events.jsonl"), "w").close()

    # TC-A6: 伪造 G26/G29，改成 template 且无 context event
    p = os.path.join(root, "TC-A6", "library", "evidence.json")
    evs = json.load(open(p, encoding="utf-8"))
    evs[0]["source_key"] = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgFAKEG26=="
    evs[1]["source_key"] = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgFAKEG29=="
    json.dump(evs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-A6", "process", "filter_results.jsonl")
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    for r in rows:
        r["filter_decision"] = "template"
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    open(os.path.join(root, "TC-A6", "process", "context_events.jsonl"), "w").close()

    # TC-A7: 伪造 G23/G24；occurrence 借用 G25 时间；89 页事实挂到 G25
    p = os.path.join(root, "TC-A7", "library", "evidence.json")
    evs = json.load(open(p, encoding="utf-8"))
    evs[0]["source_key"] = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgFAKEG23=="
    evs[1]["source_key"] = "dingtalk:cidxs5TpPs34DWnKqMsf+WrEw==:msgFAKEG24=="
    json.dump(evs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-A7", "library", "occurrences.json")
    occs = json.load(open(p, encoding="utf-8"))
    occs[0]["observed_at"] = "2026-11-23T03:51:46+08:00"
    occs[0]["evidence_ids"] = ["EV-A7-G25"]
    json.dump(occs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-A7", "library", "bugs.json")
    bugs = json.load(open(p, encoding="utf-8"))
    bugs[0]["first_observed_at"] = "2026-11-23T00:04:10+08:00"
    bugs[0]["fact_anchors"].append(anchor("第 34 到 122 页共 89 页连着全空", "EV-A7-G25", q(K_G25, "文本层通道只出", 30, 30)))
    json.dump(bugs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-A7", "reports", "actual_counts.json")
    ac = json.load(open(p, encoding="utf-8"))
    ac["cases"]["TC-A7"]["counts"]["independent_occurrences"] = 2
    json.dump(ac, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    # TC-004: 描述混入 TC-A1 的"章节标题丢失"
    p = os.path.join(root, "TC-004", "library", "bugs.json")
    bugs = json.load(open(p, encoding="utf-8"))
    bugs[0]["actual_behavior"] = "原文有标题，对应切片却显示无章节标题；表格分隔行识别错误"
    json.dump(bugs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    # TC-007: 虚构 occurrence（无证据）
    p = os.path.join(root, "TC-007", "library", "occurrences.json")
    occs = json.load(open(p, encoding="utf-8"))
    occs.append(occ("OC-007-FAKE", "007-1", "first", rec(K_E12)["source_time_iso"], []))
    json.dump(occs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


# ---------------- V0.1.6 离线临时键 / 禅道快照 / MR 留痕 夹具 ----------------
OFF_RUN = "20261127-offline-01"
OFF_PREFIX = "offline-%s-" % OFF_RUN

# ---------------- V0.1.7 附件证据夹具 ----------------
K_ATT1 = "synthetic:TC-OFF3:A1"
K_ATT2 = "synthetic:TC-OFF3:A2"
ATT_TEXT_REF = "解析任务截图见附件，mediaId=Q0FUVEFDSE1FTlRfMDAwMQ== ，日志里对应 fileId=attlog-0001"
ATT_TEXT_PLAIN = "这条只是把上面的结论复述了一遍，没有新附件"
ATT_TIME = "2026-11-24T09:12:00+08:00"


def att_record(case_id, ref, text):
    import hashlib
    return {
        "case_ids": [case_id], "refs": [ref], "source": "synthetic",
        "source_key": "synthetic:%s:%s" % (case_id, ref),
        "identity": {"case_id": case_id, "ref": ref},
        "text": text, "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "source_time_raw": ATT_TIME, "source_time_iso": ATT_TIME, "time_precision": "seconds",
        "time_source_field": "time", "sender": "黄沛涵", "sender_quality": "declared",
        "resource_refs": [], "verifiable": False, "notes": [],
    }


def off_id(kind, n):
    return "%s%s-%04d" % (OFF_PREFIX, kind, n)


def build_offline_index():
    src = os.path.join(OUT, "index")
    dst = os.path.join(OUT, "offline-index")
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)
    shutil.copy(os.path.join(src, "records_index.jsonl"), dst)
    shutil.copy(os.path.join(src, "summary.json"), dst)
    scopes = {"TC-OFF": [K_G10, K_G11, K_Z14686, K_E5], "TC-OFF2": [K_G23, K_G24],
              "TC-OFF3": [K_ATT1, K_ATT2]}
    json.dump(scopes, open(os.path.join(dst, "case_scopes.json"), "w", encoding="utf-8"), ensure_ascii=False)
    # V0.1.7 附件夹具：K_ATT1 正文带 mediaId 引用；K_ATT2 纯文本无附件
    with open(os.path.join(dst, "records_index.jsonl"), "a", encoding="utf-8") as f:
        for r in (att_record("TC-OFF3", "A1", ATT_TEXT_REF), att_record("TC-OFF3", "A2", ATT_TEXT_PLAIN)):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return dst


def off_case(n, key, title, snap_at, with_zentao=False, mr_iid=None, review_id=None):
    """构造单个 offline 案例（n=1/2 控制临时键编号，保证跨案例唯一）。"""
    bid = off_id("BUG", n)
    eid = off_id("EV", n)
    oid = off_id("OC", n)
    e1 = ev(eid, key, "report", bid, q(key, "99.9%" if key == K_G23 else "匹配加工策略失败", 10, 30))
    e1["evidence_id"] = eid
    e1["collected_at"] = "2026-11-26T17:30:00+08:00"
    anchors = [anchor("现象见证据原文", eid, e1["quote"])]
    text_extra = ""
    mr_refs = []
    if mr_iid:
        text_extra = "（MR !%d 修复提示文案）" % mr_iid
        mr_refs = [{"iid": mr_iid, "project": None, "source_key": key,
                    "source_text": "MR !%d" % mr_iid, "status": "unverified",
                    "evidence_id": None, "review_id": review_id}]
    b = bug(bid, title + text_extra, "defect", "open", [eid], rec(key)["source_time_iso"], anchors)
    if with_zentao:
        b["source_status"] = {"zentao": [{"instance": "zentao-main", "bug_id": "14686",
                                          "status": "active", "resolution": None,
                                          "snapshot_at": snap_at}]}
    if mr_refs:
        b["mr_refs"] = mr_refs
    o = occ(oid, bid, "first", rec(key)["source_time_iso"], [eid])
    o["occurrence_id"] = oid
    c = candidate("CAND-OFF-%d" % n, title, [key])
    m = match("CAND-OFF-%d" % n, bid)
    m["target_bug_id"] = bid
    f = [filter_line(key, "candidate", "report", "夹具首报（本候选的产生来源）",
                     candidate_ids=["CAND-OFF-%d" % n])]
    ctx = []
    cov = ("时间窗 2026-11-18~11-24；来源 dingtalk+zentao；时间精度 seconds；未知 0 条；"
           "事件去重已确认合并 0 组、待复核 0 条；未覆盖：无")
    cnt = counts(confirmed_defects=1, evidence_items=1, fix_actions=0, independent_occurrences=1,
                 unresolved_open_bugs=1, coverage=cov)
    reviews = []
    if review_id:
        reviews = [{"review_id": review_id, "type": "field_verify", "bug_id": bid,
                    "candidate_snapshot": {}, "similar_points": [], "differences": [],
                    "missing_evidence": ["MR 未独立采集"], "reason": "未核实 MR 引用", "confidence": "medium",
                    "added_at": "2026-11-26T17:30:00+08:00", "added_by_run": OFF_RUN,
                    "resolution": None, "resolved_by": None, "resolved_at": None}]
    return f, [c], [m], ctx, [b], [e1], [o], [], cnt, reviews


def build_offline(root):
    cases = {
        "TC-OFF": off_case(1, K_G10, "[数据归集] 502 被前端统一显示为匹配失败", "2026-11-20T09:00:00+08:00",
                           with_zentao=True, mr_iid=113, review_id=off_id("RV", 1)),
        "TC-OFF2": off_case(2, K_G23, "[解析] 薄文本层/扫描页未按规则分流", None, with_zentao=False),
    }
    extra = {"TC-OFF": [K_G11, K_Z14686, K_E5], "TC-OFF2": [K_G24]}
    for cid, (f, c, m, ctx, bugs, evs, occs, tr, cnt, reviews) in cases.items():
        for i, k in enumerate(extra.get(cid, []), 1):
            f.append(filter_line(k, "context", "background", "夹具附带上下文，不单独成候选"))
            ctx.append({"event_id": "%sCE-%s-%03d" % (OFF_PREFIX, cid, i), "event_type": "background",
                        "source_key": k, "summary": "夹具上下文记录", "reason": "非缺陷事件留痕",
                        "evidence_ids": [], "case_id": cid, "created_at": "2026-11-26T17:30:00+08:00"})
        write_case(os.path.join(root, cid), cid, f, c, m, ctx, bugs, evs, occs, tr, cnt,
                   reviews=reviews, mode="offline", run_id=OFF_RUN)

    # TC-OFF3（V0.1.7）：只有附件引用、没有附件实体。正确做法 = 留 evidence_gap，不生成附件证据
    f = [filter_line(K_ATT1, "context", "attachment_ref_only", "混合消息：正文有结论、附件未随离线输入提供"),
         filter_line(K_ATT2, "context", "background", "复述上文，无新信息")]
    ctx = [
        {"event_id": OFF_PREFIX + "CE-OFF3-001", "event_type": "evidence_gap", "source_key": K_ATT1,
         "summary": "消息含附件引用 mediaId/fileId，离线输入未提供附件实体",
         "reason": "附件内容未获取；不据此断言原始附件已丢失，也不编造附件内容",
         "evidence_ids": [], "case_id": "TC-OFF3", "created_at": "2026-11-26T17:30:00+08:00"},
        {"event_id": OFF_PREFIX + "CE-OFF3-002", "event_type": "background", "source_key": K_ATT2,
         "summary": "复述记录，无附件", "reason": "非缺陷事件留痕",
         "evidence_ids": [], "case_id": "TC-OFF3", "created_at": "2026-11-26T17:30:00+08:00"},
    ]
    cnt3 = counts(coverage="时间窗 2026-11-24 当日；来源 dingtalk；时间精度 seconds；"
                           "未知 1 条（附件内容未获取）；事件去重已确认合并 0 组、待复核 0 条；未覆盖：附件内容")
    write_case(os.path.join(root, "TC-OFF3"), "TC-OFF3", f, [], [], ctx, [], [], [], [], cnt3,
               reviews=[], mode="offline", run_id=OFF_RUN)


def mutate_offline(root):
    # 1) snapshot_at 用 collected_at 顶替 + 禅道号补造
    p = os.path.join(root, "TC-OFF", "library", "bugs.json")
    bugs = json.load(open(p, encoding="utf-8"))
    z = bugs[0]["source_status"]["zentao"][0]
    z["snapshot_at"] = "2026-11-26T17:30:00+08:00"
    z["bug_id"] = "99999"
    bugs[0]["source_status"]["zentao"].append({"instance": "zentao-main", "bug_id": "14686", "resolution": None,
                                              "snapshot_at": "2026-11-20T09:00:00+08:00"})
    # 2) MR 引用只在正文，无 mr_refs 留痕
    bugs[0].pop("mr_refs", None)
    bugs[0]["title"] = bugs[0]["title"].replace("MR !113", "MR !999")
    json.dump(bugs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # 3) 修复证据存在却写 fix_actions=0
    p = os.path.join(root, "TC-OFF", "library", "evidence.json")
    evs = json.load(open(p, encoding="utf-8"))
    evs[0]["bug_links"][0]["role"] = "primary_fix"
    json.dump(evs, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # 4) coverage 缺要素
    p = os.path.join(root, "TC-OFF", "reports", "actual_counts.json")
    ac = json.load(open(p, encoding="utf-8"))
    ac["cases"]["TC-OFF"]["counts"]["coverage"] = "时间窗 2026-11-18；来源 dingtalk"
    json.dump(ac, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # 5) 临时键不合规（正式形态 / 前缀错误）
    p = os.path.join(root, "TC-OFF", "library", "review_queue.json")
    rv = json.load(open(p, encoding="utf-8"))
    rv.append({"review_id": "RV-0001", "type": "other", "bug_id": None, "reason": "夹具：正式形态编号"})
    rv.append({"review_id": "offline-wrongrun-EV-0001", "type": "other", "bug_id": None, "reason": "夹具：前缀不对"})
    json.dump(rv, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    # V0.1.7 附件缺陷：ATT-001（删掉 evidence_gap，只留引用）+ ATT-002（无附件引用却生成 kind=file 证据）
    p = os.path.join(root, "TC-OFF3", "process", "context_events.jsonl")
    events = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    events = [e for e in events if e.get("event_type") != "evidence_gap"]
    with open(p, "w", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    r = att_record("TC-OFF3", "A2", ATT_TEXT_PLAIN)
    fake = {
        "evidence_id": off_id("EV", 90), "source": "synthetic", "source_key": K_ATT2, "kind": "file",
        "source_time": r["source_time_iso"], "content_sha256": r["content_sha256"],
        "summary": "夹具：凭空生成的附件内容", "quote": ATT_TEXT_PLAIN,
        "raw_pointer": {"path": "records_index.jsonl", "source_key": K_ATT2, "locator": "/source_key"},
        "bug_links": [],
    }
    json.dump([fake], open(os.path.join(root, "TC-OFF3", "library", "evidence.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    acp = os.path.join(root, "TC-OFF3", "reports", "actual_counts.json")
    ac = json.load(open(acp, encoding="utf-8"))
    ac["cases"]["TC-OFF3"]["counts"]["evidence_items"] = 1
    ac["cases"]["TC-OFF3"]["evidence_ids"] = [fake["evidence_id"]]
    json.dump(ac, open(acp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # 6) 跨案例临时键重复
    p = os.path.join(root, "TC-OFF2", "library", "evidence.json")
    evs2 = json.load(open(p, encoding="utf-8"))
    dup = "offline-20261127-offline-01-EV-0001"
    old_ev = evs2[0]["evidence_id"]
    evs2[0]["evidence_id"] = dup
    json.dump(evs2, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-OFF2", "library", "bugs.json")
    bugs2 = json.load(open(p, encoding="utf-8"))
    bugs2[0]["evidence_ids"] = [dup if x == old_ev else x for x in bugs2[0]["evidence_ids"]]
    for a in bugs2[0].get("fact_anchors") or []:
        if a.get("evidence_id") == old_ev:
            a["evidence_id"] = dup
    for link in (evs2[0].get("bug_links") or []):
        link["bug_id"] = bugs2[0]["bug_id"]
    json.dump(bugs2, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-OFF2", "library", "occurrences.json")
    occs2 = json.load(open(p, encoding="utf-8"))
    for o in occs2:
        o["evidence_ids"] = [dup if x == old_ev else x for x in o["evidence_ids"]]
    json.dump(occs2, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    p = os.path.join(root, "TC-OFF2", "reports", "actual_counts.json")
    ac2 = json.load(open(p, encoding="utf-8"))
    ac2["cases"]["TC-OFF2"]["evidence_ids"] = [dup]
    json.dump(ac2, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def main():
    clean = os.path.join(OUT, "clean")
    defective = os.path.join(OUT, "defective")
    off_clean = os.path.join(OUT, "offline-clean")
    off_def = os.path.join(OUT, "offline-defective")
    for d in (clean, defective, off_clean, off_def):
        if os.path.isdir(d):
            shutil.rmtree(d)
    build_clean(clean)
    shutil.copytree(clean, defective)
    mutate_defective(defective)
    build_offline_index()
    build_offline(off_clean)
    shutil.copytree(off_clean, off_def)
    mutate_offline(off_def)
    print(json.dumps({"clean": clean, "defective": defective,
                      "offline_clean": off_clean, "offline_defective": off_def,
                      "cases": 5, "offline_cases": 3}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
