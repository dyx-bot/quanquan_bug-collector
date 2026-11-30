#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.1.8 脚本级单元测试：REG-011 / REG-021 / REG-022 的确定性组装与校验。

运行：python3 -I -m unittest discover -s tests -v
不依赖正式业务系统、在线数据源或 expected-results。
"""
import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "skill", "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, HERE)

import bc_assemble  # noqa: E402
import bc_validate  # noqa: E402

TIME = "2026-11-27T10:00:00+08:00"
TIME2 = "2026-11-27T11:00:00+08:00"
RUN = "20261127-test-01"

BG_TEXT = "希望后面支持导出 PDF，这是一个需求背景，不是缺陷"
DEF_TEXT = "数据归集上传后匹配加工策略失败，前端统一显示为匹配失败"
DEF2_TEXT = "第二个独立缺陷：任务中心同名文件重传后解析状态不更新"
ALT_TEXT = "滚动窗口内存持续上涨，疑似泄漏"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_index(root, cases):
    """cases: {case_id: {ref: (text, iso_time)}}"""
    recs = []
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "records_index.jsonl"), "w", encoding="utf-8") as f:
        for case_id, refs in cases.items():
            for ref, (text, t) in refs.items():
                rec = {
                    "case_ids": [case_id], "content_sha256": sha(text),
                    "identity": {"case_id": case_id, "ref": ref},
                    "refs": [ref], "sender": "测试", "sender_quality": "declared",
                    "source": "synthetic", "source_key": "synthetic:%s:%s" % (case_id, ref),
                    "source_time_iso": t, "source_time_raw": t, "text": text,
                    "time_precision": "seconds", "time_source_field": "time", "verifiable": True,
                }
                recs.append(rec)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(os.path.join(root, "case_scopes.json"), "w", encoding="utf-8") as f:
        json.dump({c: ["synthetic:%s:%s" % (c, r) for r in refs] for c, refs in cases.items()}, f,
                  ensure_ascii=False, indent=2)


def sk(case_id, ref):
    return "synthetic:%s:%s" % (case_id, ref)


def filter_row(case_id, ref, decision="candidate", cids=None):
    row = {"run_id": RUN, "batch_id": "b1", "source_key": sk(case_id, ref), "record_type": "message",
           "filter_decision": decision, "priority": "mid", "triage_reason": "report",
           "reason": "单元测试筛选结论", "analyzed_fields": ["text"],
           "evidence_role": None, "linked_bug_id": None, "decided_at": TIME}
    if cids is not None:
        row["candidate_ids"] = list(cids)
    return row


def ev(local_key, case_id, ref, bug_local_key, role="report"):
    text = DEF_TEXT if ref == "G5" else (DEF2_TEXT if ref == "G6" else (ALT_TEXT if ref == "G7" else BG_TEXT))
    return {"local_key": local_key, "evidence_id": local_key, "source": "synthetic",
            "source_key": sk(case_id, ref), "kind": "message", "source_time": TIME,
            "content_sha256": sha(text), "summary": "单元测试证据", "quote": text,
            "raw_pointer": {"path": "records_index.jsonl", "source_key": sk(case_id, ref),
                            "locator": "/source_key"},
            "bug_links": [{"bug_id": bug_local_key, "role": role, "basis": "单测",
                           "linked_at": TIME}] if bug_local_key else []}


def bug(local_key, title, ev_local_keys, anchors=None, category="defect", quote=DEF_TEXT):
    return {"local_key": local_key, "bug_id": local_key, "project": "offline-test", "title": title,
            "module": {"name": "单测", "confidence": "confirmed"}, "category": category,
            "trigger_conditions": "单测触发", "actual_behavior": "单测现象", "expected_behavior": "单测预期",
            "impact": None, "environment": {"name": None, "version": None, "raw_text": None},
            "first_observed_at": TIME, "root_cause": {"summary": None, "status": "unknown"},
            "lifecycle": "open", "source_status": {}, "recurrence_signals": [],
            "evidence_ids": ev_local_keys,
            "related": [], "merge": {"merged_into": None, "reason": None, "merged_at": None},
            "review": {"needed": False, "reason": None, "fields_unverified": []},
            "fact_anchors": anchors if anchors is not None else [
                {"fact": "单测现象与证据原文一致", "evidence_id": ev_local_keys[0], "quote": quote}],
            "created_at": TIME, "updated_at": TIME, "created_by_run": RUN}


def occ(local_key, bug_local_key, kind="first", at=TIME, ev_keys=("e1",)):
    return {"local_key": local_key, "occurrence_id": local_key, "bug_id": bug_local_key, "kind": kind,
            "observed_at": at, "environment": None, "reported_by": None,
            "evidence_ids": list(ev_keys), "basis": "单测", "confirmed_by": "run",
            "diff_note": None, "verified": False}


def candidate(local_key, title, refs):
    return {"local_key": local_key, "candidate_id": local_key,
            "bug_candidate": {"project": "offline-test", "title": title,
                              "module": {"name": "单测", "confidence": "inferred"},
                              "category": "defect", "trigger_conditions": "单测", "actual_behavior": "单测",
                              "expected_behavior": "单测", "environment": {"name": None, "version": None,
                                                                            "raw_text": None},
                              "first_observed_at": TIME, "root_cause": {"summary": None, "status": "unknown"}},
            "source_refs": refs, "created_by_run": RUN}


def match_row(cid, bug_local_key):
    return {"candidate_id": cid, "match_result": "new", "confidence": "high",
            "target_bug_id": bug_local_key, "match_basis": ["单测"], "differences": [],
            "missing_evidence": []}


COVERAGE = ("时间窗 2026-11-27 当日；来源 synthetic；时间精度 seconds；未知 0 条；"
            "事件去重已确认合并 0 组、待复核 0 条；未覆盖：无")


def golden_plan(case_id="TC-G"):
    """一个满足 V0.1.8 全部双向关联的基准案例草稿。"""
    refs = {"G1": (BG_TEXT, TIME), "G5": (DEF_TEXT, TIME)}
    write_index_holder[0] = refs
    return {
        "run_id": RUN, "mode": "offline",
        "cases": [{
            "case_id": case_id,
            "filter_results": [
                filter_row(case_id, "G1", "context"),
                filter_row(case_id, "G5", "candidate"),
            ],
            "candidates": [candidate("c1", "[数据归集] 502 被显示为匹配失败", [sk(case_id, "G5")])],
            "match_results": {"items": [match_row("c1", "b1")]},
            "bugs": [bug("b1", "[数据归集] 502 被显示为匹配失败", ["e1"])],
            "evidence": [ev("e1", case_id, "G5", "b1")],
            "occurrences": [occ("o1", "b1")],
            "transitions": [],
            "review_queue": [],
            "context_events": [{
                "local_key": "ce1", "event_id": "dup", "event_type": "background",
                "source_key": sk(case_id, "G1"), "summary": "需求背景留痕",
                "reason": "非缺陷事件留痕", "evidence_ids": [], "case_id": case_id,
                "created_at": TIME}],
            "actual_counts_extra": {"fix_actions": 0, "coverage": COVERAGE},
        }],
    }


write_index_holder = [None]


def build_golden(tmp, case_id="TC-G"):
    """写出索引 + 用组装器生成案例目录，返回 (index_dir, run_dir)。"""
    plan = golden_plan(case_id)
    idx = os.path.join(tmp, "index")
    write_index(idx, {case_id: write_index_holder[0]})
    out = os.path.join(tmp, "run")
    asm = bc_assemble.Assembler(plan, out)
    code = asm.run()
    if code != 0:
        raise AssertionError("golden assemble failed: %s" % json.dumps(asm.report, ensure_ascii=False))
    return idx, out


def load_case_files(out, case_id):
    root = os.path.join(out, case_id)
    res = {}
    for name in ("filter_results.jsonl", "candidates.jsonl", "context_events.jsonl"):
        with open(os.path.join(root, "process", name), encoding="utf-8") as f:
            res[name] = [json.loads(l) for l in f if l.strip()]
    for name in ("bugs.json", "evidence.json", "occurrences.json"):
        with open(os.path.join(root, "library", name), encoding="utf-8") as f:
            res[name] = json.load(f)
    with open(os.path.join(root, "process", "match_results.json"), encoding="utf-8") as f:
        res["match"] = json.load(f)
    with open(os.path.join(root, "reports", "actual_counts.json"), encoding="utf-8") as f:
        res["counts"] = json.load(f)
    return res


def dump_case_files(out, case_id, files):
    root = os.path.join(out, case_id)
    for name in ("filter_results.jsonl", "candidates.jsonl", "context_events.jsonl"):
        with open(os.path.join(root, "process", name), "w", encoding="utf-8") as f:
            for r in files[name]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for name in ("bugs.json", "evidence.json", "occurrences.json"):
        with open(os.path.join(root, "library", name), "w", encoding="utf-8") as f:
            json.dump(files[name], f, ensure_ascii=False, indent=2)


def validate(idx, out, case_id="TC-G"):
    ck = bc_validate.Checker(idx)
    return ck.run(None, None, (case_id, os.path.join(out, case_id)))


def codes(result):
    return [c["code"] for c in result["checks"]]


class TestAssembleLinks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _asm(self, plan):
        out = os.path.join(self.dir, "run")
        a = bc_assemble.Assembler(plan, out)
        code = a.run()
        return a, code, out

    def test_one_to_one_candidate_source(self):
        plan = golden_plan()
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        cid = files["candidates.jsonl"][0]["candidate_id"]
        rows = {r["source_key"]: r for r in files["filter_results.jsonl"]}
        self.assertEqual(rows[sk("TC-G", "G5")]["candidate_ids"], [cid])
        self.assertEqual(rows[sk("TC-G", "G1")]["candidate_ids"], [])

    def test_one_source_multiple_candidates(self):
        plan = golden_plan()
        case = plan["cases"][0]
        case["candidates"].append(candidate("c2", "[数据归集] 第二个候选", [sk("TC-G", "G5")]))
        case["match_results"]["items"].append(match_row("c2", "b2"))
        case["bugs"].append(bug("b2", "[数据归集] 第二个候选", ["e2"], quote=DEF_TEXT))
        case["evidence"].append(ev("e2", "TC-G", "G5", "b2"))
        case["occurrences"].append(occ("o2", "b2"))
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        cids = sorted(c["candidate_id"] for c in files["candidates.jsonl"])
        row = [r for r in files["filter_results.jsonl"] if r["source_key"] == sk("TC-G", "G5")][0]
        self.assertEqual(sorted(row["candidate_ids"]), cids)

    def test_candidate_multiple_sources(self):
        plan = golden_plan()
        case = plan["cases"][0]
        case["filter_results"].append(filter_row("TC-G", "G6", "candidate"))
        case["candidates"][0]["source_refs"] = [sk("TC-G", "G5"), sk("TC-G", "G6")]
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        cid = files["candidates.jsonl"][0]["candidate_id"]
        rows = {r["source_key"]: r for r in files["filter_results.jsonl"]}
        self.assertEqual(rows[sk("TC-G", "G5")]["candidate_ids"], [cid])
        self.assertEqual(rows[sk("TC-G", "G6")]["candidate_ids"], [cid])

    def test_auxiliary_source_rejected_not_backfilled(self):
        plan = golden_plan()
        case = plan["cases"][0]
        case["candidates"][0]["source_refs"] = [sk("TC-G", "G1")]
        a, code, out = self._asm(plan)
        self.assertEqual(code, 3)
        errs = [e["code"] for e in a.report["cases"]["TC-G"]["errors"]]
        self.assertIn("ASM-CAND-003", errs)
        files = load_case_files(out, "TC-G")
        row = [r for r in files["filter_results.jsonl"] if r["source_key"] == sk("TC-G", "G1")][0]
        self.assertEqual(row["candidate_ids"], [])
        self.assertEqual(row["filter_decision"], "context")

    def test_unknown_source_record(self):
        plan = golden_plan()
        plan["cases"][0]["candidates"][0]["source_refs"] = [sk("TC-G", "G9")]
        a, code, _ = self._asm(plan)
        self.assertEqual(code, 3)
        errs = [e["code"] for e in a.report["cases"]["TC-G"]["errors"]]
        self.assertIn("ASM-CAND-002", errs)

    def test_declared_candidate_ids_conflict_surfaced(self):
        plan = golden_plan()
        case = plan["cases"][0]
        rows = {r["source_key"]: r for r in case["filter_results"]}
        rows[sk("TC-G", "G1")]["candidate_ids"] = ["c1"]
        a, code, out = self._asm(plan)
        self.assertEqual(code, 3)
        conf = [c["code"] for c in a.report["cases"]["TC-G"]["conflicts"]]
        self.assertIn("ASM-LINK-001", conf)
        files = load_case_files(out, "TC-G")
        rows = {r["source_key"]: r for r in files["filter_results.jsonl"]}
        cid = files["candidates.jsonl"][0]["candidate_id"]
        self.assertEqual(rows[sk("TC-G", "G1")]["candidate_ids"], [])
        self.assertEqual(rows[sk("TC-G", "G5")]["candidate_ids"], [cid])

    def test_bug_multiple_occurrences_backfilled(self):
        plan = golden_plan()
        case = plan["cases"][0]
        case["occurrences"].append(occ("o2", "b1", "repeat_unresolved", TIME2, ("e1",)))
        case["occurrences"].append(occ("o3", "b1", "repeat_unresolved", "2026-11-27T12:00:00+08:00", ("e1",)))
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        b = files["bugs.json"][0]
        ids = [o["occurrence_id"] for o in files["occurrences.json"]]
        self.assertEqual(b["occurrence_ids"], ids)
        self.assertEqual(len(set(ids)), 3)

    def test_bug_without_occurrence_empty(self):
        plan = golden_plan()
        case = plan["cases"][0]
        case["occurrences"] = []
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        self.assertEqual(files["bugs.json"][0]["occurrence_ids"], [])

    def test_occurrence_unknown_bug(self):
        plan = golden_plan()
        plan["cases"][0]["occurrences"][0]["bug_id"] = "bX"
        a, code, _ = self._asm(plan)
        self.assertEqual(code, 3)
        errs = [e["code"] for e in a.report["cases"]["TC-G"]["errors"]]
        self.assertIn("ASM-OCC-001", errs)

    def test_declared_occurrence_ids_conflict_corrected(self):
        plan = golden_plan()
        plan["cases"][0]["bugs"][0]["occurrence_ids"] = []
        a, code, out = self._asm(plan)
        self.assertEqual(code, 3)
        conf = [c["code"] for c in a.report["cases"]["TC-G"]["conflicts"]]
        self.assertIn("ASM-LINK-002", conf)
        files = load_case_files(out, "TC-G")
        self.assertEqual(files["bugs.json"][0]["occurrence_ids"], [files["occurrences.json"][0]["occurrence_id"]])

    def test_context_events_same_source_unique_ids(self):
        plan = golden_plan()
        case = plan["cases"][0]
        base = copy.deepcopy(case["context_events"][0])
        for i in range(2):
            e = copy.deepcopy(base)
            e["local_key"] = "ce_extra_%d" % i
            e["event_id"] = "dup"
            e["summary"] = "同一消息拆出的第 %d 个事件" % i
            case["context_events"].append(e)
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        ids = [e["event_id"] for e in files["context_events.jsonl"]]
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all(i.startswith("CE-%s-" % RUN) for i in ids))

    def test_duplicate_event_ids_reassigned_with_warning(self):
        plan = golden_plan()
        case = plan["cases"][0]
        e = copy.deepcopy(case["context_events"][0])
        e["local_key"] = "ce2"
        e["event_id"] = "dup"
        case["context_events"].append(e)
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        warns = [w["code"] for w in a.report["cases"]["TC-G"]["warnings"]]
        self.assertIn("ASM-CE-001", warns)
        ids = [e["event_id"] for e in load_case_files(out, "TC-G")["context_events.jsonl"]]
        self.assertEqual(len(set(ids)), 2)

    def test_object_ids_unique_across_cases(self):
        plan = golden_plan()
        second = copy.deepcopy(plan["cases"][0])
        second["case_id"] = "TC-H"
        for r in second["filter_results"]:
            r["source_key"] = r["source_key"].replace("TC-G", "TC-H")
        second["candidates"][0]["source_refs"] = [sk("TC-H", "G5")]
        second["evidence"][0]["source_key"] = sk("TC-H", "G5")
        second["evidence"][0]["raw_pointer"]["source_key"] = sk("TC-H", "G5")
        second["context_events"][0]["source_key"] = sk("TC-H", "G1")
        second["context_events"][0]["case_id"] = "TC-H"
        plan["cases"].append(second)
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        all_ids = []
        for cid in ("TC-G", "TC-H"):
            f = load_case_files(out, cid)
            all_ids += [b["bug_id"] for b in f["bugs.json"]]
            all_ids += [e["evidence_id"] for e in f["evidence.json"]]
            all_ids += [o["occurrence_id"] for o in f["occurrences.json"]]
            all_ids += [e["event_id"] for e in f["context_events.jsonl"]]
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_alias_occurrence_kind_and_time_untouched(self):
        plan = golden_plan()
        case = plan["cases"][0]
        case["bugs"].append(bug("b2", "[数据归集] 同一现象别名记录", ["e2"], category="defect", quote=DEF2_TEXT))
        case["bugs"][1]["merge"] = {"merged_into": "b1", "reason": "同一事件", "merged_at": TIME}
        case["evidence"].append(ev("e2", "TC-G", "G6", "b2"))
        case["occurrences"].append(occ("o2", "b2", "first", TIME2, ("e2",)))
        a, code, out = self._asm(plan)
        self.assertEqual(code, 0)
        files = load_case_files(out, "TC-G")
        o2 = [o for o in files["occurrences.json"] if o["kind"] == "first" and o["bug_id"] == files["bugs.json"][1]["bug_id"]][0]
        self.assertEqual(o2["kind"], "first")
        self.assertEqual(o2["observed_at"], TIME2)
        self.assertEqual(files["bugs.json"][1]["occurrence_ids"], [o2["occurrence_id"]])


class TestValidatorLinkage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.idx, self.out = build_golden(self.tmp.name)
        self.files = load_case_files(self.out, "TC-G")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, files=None):
        dump_case_files(self.out, "TC-G", files or self.files)
        return validate(self.idx, self.out, "TC-G")

    def test_clean_case_has_no_new_linkage_failures(self):
        res = self._run()
        bad = [c for c in res["checks"] if c["code"].startswith(("CAND-", "OCC-", "CTX-", "ISO-")) and c["severity"] == "FAIL"]
        self.assertEqual(bad, [], json.dumps(bad, ensure_ascii=False))
        self.assertEqual(res["summary"]["fail_count"], 0,
                         json.dumps([c for c in res["checks"] if c["severity"] == "FAIL"], ensure_ascii=False))

    def test_cand005_candidate_ref_not_backlinked(self):
        rows = self.files["filter_results.jsonl"]
        for r in rows:
            r["candidate_ids"] = []
        res = self._run(self.files)
        self.assertIn("CAND-005", codes(res))

    def test_cand006_record_candidate_not_in_source_refs(self):
        rows = self.files["filter_results.jsonl"]
        cid = self.files["candidates.jsonl"][0]["candidate_id"]
        for r in rows:
            if r["filter_decision"] == "context":
                r["candidate_ids"] = [cid]
        res = self._run(self.files)
        self.assertIn("CAND-006", codes(res))

    def test_cand008_auxiliary_record_with_candidate_ids(self):
        rows = self.files["filter_results.jsonl"]
        cid = self.files["candidates.jsonl"][0]["candidate_id"]
        for r in rows:
            if r["filter_decision"] == "context":
                r["candidate_ids"] = [cid]
        res = self._run(self.files)
        self.assertIn("CAND-008", codes(res))

    def test_cand007_candidate_without_source_refs(self):
        self.files["candidates.jsonl"][0]["source_refs"] = []
        res = self._run(self.files)
        self.assertIn("CAND-007", codes(res))

    def test_cand010_source_not_in_case_filters(self):
        self.files["candidates.jsonl"][0]["source_refs"] = [sk("TC-G", "G9")]
        res = self._run(self.files)
        self.assertIn("CAND-010", codes(res))

    def test_occ007_orphan_occurrence_reference(self):
        self.files["bugs.json"][0]["occurrence_ids"] = ["OC-NOT-EXIST"]
        res = self._run(self.files)
        self.assertIn("OCC-007", codes(res))

    def test_occ008_empty_occurrence_ids_but_occurrence_exists(self):
        self.files["bugs.json"][0]["occurrence_ids"] = []
        res = self._run(self.files)
        self.assertIn("OCC-008", codes(res))

    def test_occ009_occurrence_wrongly_attached_to_other_bug(self):
        b2 = copy.deepcopy(self.files["bugs.json"][0])
        b2["bug_id"] = "b2"
        b2["evidence_ids"] = self.files["bugs.json"][0]["evidence_ids"]
        b2["occurrence_ids"] = [self.files["occurrences.json"][0]["occurrence_id"]]
        self.files["bugs.json"].append(b2)
        res = self._run(self.files)
        self.assertIn("OCC-009", codes(res))

    def test_occ009_duplicate_occurrence_ids(self):
        oid = self.files["occurrences.json"][0]["occurrence_id"]
        self.files["bugs.json"][0]["occurrence_ids"] = [oid, oid]
        res = self._run(self.files)
        self.assertIn("OCC-009", codes(res))

    def test_cand009_candidate_sourced_only_from_auxiliary_records(self):
        rows = self.files["filter_results.jsonl"]
        for r in rows:
            if r["source_key"].endswith("G5"):
                r["filter_decision"] = "evidence_only"
                r["candidate_ids"] = []
        res = self._run(self.files)
        self.assertIn("CAND-005", codes(res))
        self.assertIn("CAND-009", codes(res))

    def test_occ006_occurrence_ids_not_array(self):
        self.files["bugs.json"][0]["occurrence_ids"] = "OC-1"
        res = self._run(self.files)
        self.assertIn("OCC-006", codes(res))

    def test_ctx004_missing_event_id(self):
        self.files["context_events.jsonl"][0].pop("event_id", None)
        res = self._run(self.files)
        self.assertIn("CTX-004", codes(res))

    def test_ctx004_duplicate_event_id(self):
        events = self.files["context_events.jsonl"]
        e = copy.deepcopy(events[0])
        e["summary"] = "同一消息的第二个非缺陷事件"
        events.append(e)
        res = self._run(self.files)
        self.assertIn("CTX-004", codes(res))

    def test_cand003_filter_references_unknown_candidate(self):
        rows = self.files["filter_results.jsonl"]
        cid = self.files["candidates.jsonl"][0]["candidate_id"]
        for r in rows:
            if r["source_key"].endswith("G5"):
                r["candidate_ids"] = [cid, "CAND-NOT-EXIST"]
        res = self._run(self.files)
        self.assertIn("CAND-003", codes(res))

    def test_iso001_candidate_source_from_other_case(self):
        self.files["candidates.jsonl"][0]["source_refs"] = [sk("TC-H", "G5")]
        res = self._run(self.files)
        self.assertIn("ISO-001", codes(res))

    def test_bug_without_occurrence_is_legal(self):
        self.files["occurrences.json"] = []
        self.files["bugs.json"][0]["occurrence_ids"] = []
        res = self._run(self.files)
        self.assertNotIn("OCC-007", codes(res))
        self.assertNotIn("OCC-008", codes(res))

    def test_iso004_cross_case_object_id_duplication(self):
        # 第二个案例独立组装（计数器重置），复制到同一 runs-root
        plan2 = golden_plan("TC-H")
        out2 = os.path.join(self.tmp.name, "run2")
        a = bc_assemble.Assembler(plan2, out2)
        self.assertEqual(a.run(), 0)
        dup_dir = os.path.join(self.tmp.name, "run")
        import shutil
        shutil.copytree(os.path.join(out2, "TC-H"), os.path.join(dup_dir, "TC-H"))
        ck = bc_validate.Checker(self.idx)
        res = ck.run(dup_dir, None, None)
        self.assertIn("ISO-004", codes(res))


if __name__ == "__main__":
    unittest.main(verbosity=2)
