#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_consistency_v018.py — V0.1.8 静态一致性检查（0 error 目标；WARN 不作为失败）。

在 v017 基础上追加：筛选⇄候选与 Bug⇄occurrence 双向关联、event_id 唯一、跨案例隔离
（CAND-005~010 / OCC-006~009 / CTX-004 / ISO-004）、bc_assemble.py、QC-54~56、版本头 V0.1.8。
"""
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(BASE, "skill")
errors = []
warnings = []
ok = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def check(cond, msg):
    if cond:
        ok.append(msg)
    else:
        err(msg)


def main():
    # 1 JSON 文件与版本
    for p in ["config/default.json", "config/projects/_template.json", "config/projects/offline-test.json"]:
        full = os.path.join(SKILL, p)
        try:
            json.load(open(full, encoding="utf-8"))
            ok.append("json:%s" % p)
        except Exception as e:
            err("JSON 解析失败 %s: %s" % (p, e))
    d = json.load(open(os.path.join(SKILL, "config/default.json"), encoding="utf-8"))
    check(d["meta"]["skill_version"] == "V0.1.8", "default.json skill_version=V0.1.8")
    check(d.get("validation", {}).get("required") is True, "default.json validation.required=true")
    check(d["numbering"].get("offline_temp_key_format") == "offline-<run_id>-<TYPE>-<NNNN>",
          "default.json 离线临时键格式已登记")
    for c in ["zentao_source_status", "offline_temp_keys", "mr_ref_trace", "fix_actions_semantics",
              "coverage_elements", "unknown_field_disclosure", "attachment_evidence", "run_summary",
              "candidate_source_links", "occurrence_links", "context_event_id_unique",
              "cross_case_id_isolation"]:
        check(c in d["validation"]["checks"], "default.json validation.checks 含 %s" % c)
    check(16 in d["outputs"]["enabled_default"], "default.json outputs 含第 16 项（汇总视图）")
    check(d["outputs"].get("run_summary", {}).get("generator") == "scripts/bc_run_summary.py",
          "default.json outputs.run_summary.generator 已登记")
    check(d["validation"].get("assemble_script") == "scripts/bc_assemble.py",
          "default.json validation.assemble_script 已登记")

    # 2 版本头
    skill = read(os.path.join(SKILL, "SKILL.md"))
    check("版本：V0.1.8" in skill, "SKILL.md 版本 V0.1.8")
    for f in ["collection-rules.md", "filtering-rules.md", "dedup-rules.md", "recurrence-rules.md",
              "output-schema.md", "quality-checklist.md", "execution-rules.md"]:
        s = read(os.path.join(SKILL, "references", f))
        head = "\n".join(s.split("\n")[:5])
        check("V0.1.8" in head, "references/%s 版本头含 V0.1.8" % f)

    # 3 V0.1.6 口径仍存在（不得回退）
    need = {
        "mr_refs": "references/output-schema.md",
        "fix_actions_note": "references/output-schema.md",
        "offline-<run_id>-": "references/output-schema.md",
        "snapshot_at": "references/output-schema.md",
        "### 3.1 禅道快照契约": "references/output-schema.md",
        "### 4.1 未核实 MR 引用的留痕": "references/output-schema.md",
        "### 2.9": "references/recurrence-rules.md",
        "### 2.10": "references/recurrence-rules.md",
        "### 4.4 数据缺陷与一次性整改": "references/filtering-rules.md",
        "QC-46": "references/quality-checklist.md",
        "QC-51": "references/quality-checklist.md",
        "ZEN-001": "SKILL.md",
        "OFF-001": "SKILL.md",
        "MRV-001": "SKILL.md",
        "FIX-001": "SKILL.md",
        "STAT-008": "SKILL.md",
        "数据缺陷与一次性整改": "SKILL.md",
        "长消息必须做多主题完整性复查": "SKILL.md",
    }
    for token, rel in need.items():
        s = read(os.path.join(SKILL, rel))
        check(token in s, "%s 含 %s" % (rel, token))

    # 4 V0.1.7 口径跨文件存在
    need17 = {
        "### 4.2 附件引用与附件内容未获取的登记": "references/output-schema.md",
        "resource_refs": "references/output-schema.md",
        "evidence_gap": "references/output-schema.md",
        "### 9.2 跨案例汇总视图": "references/output-schema.md",
        "run-summary.md": "references/output-schema.md",
        "mediaId": "references/collection-rules.md",
        "fileId": "references/collection-rules.md",
        "附件内容未获取": "references/collection-rules.md",
        "不得断言原始附件已丢失": "references/collection-rules.md",
        "QC-52": "references/quality-checklist.md",
        "QC-53": "references/quality-checklist.md",
        "ATT-001": "SKILL.md",
        "ATT-002": "SKILL.md",
        "bc_run_summary.py": "SKILL.md",
        "run-summary.md": "SKILL.md",
        "附件引用不等于附件内容已获取": "SKILL.md",
    }
    for token, rel in need17.items():
        s = read(os.path.join(SKILL, rel))
        check(token in s, "%s 含 %s" % (rel, token))
    # 4b V0.1.8 口径跨文件存在
    need18 = {
        "### 4.6.2 结构与关联的确定性组装": "SKILL.md",
        "CAND-005": "SKILL.md",
        "OCC-006~009": "SKILL.md",
        "CTX-004": "SKILL.md",
        "ISO-004": "SKILL.md",
        "bc_assemble.py": "SKILL.md",
        "双向关联强制口径": "references/output-schema.md",
        "event_id 唯一": "references/output-schema.md",
        "OCC-006~009": "references/output-schema.md",
        "CAND-010": "references/output-schema.md",
        "QC-54": "references/quality-checklist.md",
        "QC-55": "references/quality-checklist.md",
        "QC-56": "references/quality-checklist.md",
    }
    for token, rel in need18.items():
        s2 = read(os.path.join(SKILL, rel))
        check(token in s2, "%s 含 %s" % (rel, token))
    asm = read(os.path.join(BASE, "scripts", "bc_assemble.py"))
    for token in ("offline-%s-%s-%04d", "ASM-LINK-001", "ASM-LINK-002", "ASM-CE-001", "compute_counts"):
        check(token in asm, "bc_assemble.py 含 %s" % token)

    # 通用性：不得按案例编号特判硬编码
    coll = read(os.path.join(SKILL, "references/collection-rules.md"))
    check("G10" in coll and "G12" in coll and "不得只对特定案例" in coll,
          "collection-rules 明确该规则通用适用、不按 G10/G12 特判")

    # 5 枚举一致性
    schema = read(os.path.join(SKILL, "references/output-schema.md"))
    filtering = read(os.path.join(SKILL, "references/filtering-rules.md"))
    validator = read(os.path.join(BASE, "scripts", "bc_validate.py"))
    for ev in ["environment_event", "platform_incident", "evidence_gap", "requirement", "operation_command",
               "execution_receipt", "performance_issue", "capability_boundary", "reporting_discrepancy",
               "remediation", "background"]:
        check(ev in schema and ev in validator, "event_type 枚举一致: %s" % ev)
    for fd in ["candidate", "evidence_only", "template", "sync", "noise", "context"]:
        check(fd in filtering, "filter_decision 含 %s" % fd)
        check(fd in schema, "output-schema filter_decision 含 %s" % fd)
    for k in ["first", "repeat_unresolved", "repeat_after_fix", "rollback_regress"]:
        check(k in validator, "occurrence kind 校验含 %s" % k)
    check("mr_ref_status" in validator and "unverified" in validator and "verified" in validator,
          "validator 含 mr_ref_status 枚举")
    check("mr_ref_status" in schema, "output-schema 含 mr_ref_status")
    check("ATT-001" in validator and "ATT-002" in validator, "validator 含 ATT-001/002 检查")
    for code in ["CAND-005", "CAND-006", "CAND-007", "CAND-008", "CAND-010",
                 "OCC-006", "OCC-007", "OCC-008", "OCC-009", "CTX-004", "ISO-004"]:
        check(code in validator, "validator 含 %s 检查" % code)
    check("ATTACH_REF_RE" in validator, "validator 含附件引用识别正则")
    pre = read(os.path.join(BASE, "scripts", "bc_preprocess.py"))
    check("resource_refs" in pre and "attachment_refs_present" in pre,
          "preprocess 保留 resource_refs 并标注附件引用")

    # 6 13 项统计字段 + V0.1.6/V0.1.7 附加
    for f in ["confirmed_defects", "suspect_defects", "evidence_items", "independent_occurrences",
              "repeat_unresolved_events", "recurrence_events", "recurrence_by_subtype",
              "unresolved_open_bugs", "related_cases", "bugs_without_occurrence", "fix_actions",
              "verified_environments", "coverage"]:
        check(f in skill, "SKILL actual_counts 含 %s" % f)
        check(f in schema, "output-schema actual_counts 含 %s" % f)
    check("event_dedupe" in schema and "pending_review" in schema, "coverage 事件去重要素已登记")

    # 7 脚本可编译（skill 与工作区两份同口径）
    for s in ["bc_preprocess.py", "bc_validate.py", "bc_run_summary.py", "bc_assemble.py"]:
        p = os.path.join(SKILL, "scripts", s)
        check(os.path.exists(p), "skill/scripts/%s 存在" % s)
        r = subprocess.run([sys.executable, "-I", "-m", "py_compile", p], capture_output=True)
        check(r.returncode == 0, "skill/scripts/%s 可编译" % s)
        q = os.path.join(BASE, "scripts", s)
        if os.path.exists(q):
            check(read(p) == read(q), "skill/scripts/%s 与 scripts/%s 内容一致" % (s, s))
    r = subprocess.run([sys.executable, "-I", "-m", "py_compile", os.path.join(BASE, "scripts", "bc_validate.py")],
                       capture_output=True)
    check(r.returncode == 0, "工作区 scripts/bc_validate.py 可编译")

    # 8 Markdown 代码围栏闭合
    for root, _, files in os.walk(SKILL):
        for fn in files:
            if not fn.endswith(".md"):
                continue
            p = os.path.join(root, fn)
            n = read(p).count("```")
            if n % 2:
                err("代码围栏未闭合: %s" % os.path.relpath(p, SKILL))

    # 9 版本头不残留旧版
    for rel in ["SKILL.md", "references/output-schema.md", "references/quality-checklist.md",
                "references/recurrence-rules.md", "references/filtering-rules.md"]:
        s = read(os.path.join(SKILL, rel))
        first = "\n".join(s.split("\n")[:12])
        check("版本：V0.1.8" in first, "%s 当前版本头为 V0.1.8" % rel)

    result = {"ok": not errors, "error_count": len(errors), "warning_count": len(warnings),
              "errors": errors, "warnings": warnings, "passed_count": len(ok)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    with open(os.path.join(BASE, "verify", "consistency-v018.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
