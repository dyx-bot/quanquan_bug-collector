#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_delivery_gate.py — 正式交付闸门（V0.1.9.3，REG-037-a/b/c）

用途：在正式交付前一次性核对四件事，任何一项不满足都不得声明交付成功：
  1. 校验报告存在且 fail_count=0（运行级 case="*" 的 FAIL 也计入，不得被案例级合计吞掉）；
  2. 实际案例范围与校验报告/显式 --expected-cases 一致，无缺失、无额外案例；
  3. 质量自检文件存在，且按「实际案例 × 适用检查项」逐项覆盖（严格精确匹配）；
  4. 每条自检结论只有 PASS 可放行；FAIL/PENDING/缺失/无理由 N/A/重复记录一律阻止。

诊断模式（--mode diagnostic）保留，但无论检查结果如何都不会给出正式交付通过结论。

用法：
  python3 -I scripts/bc_delivery_gate.py --run-dir <运行根> --qc-file <质量自检.md>
      [--expected-cases CASE-A,CASE-B] [--qc-items QC-01,QC-42,...]
      [--validate-report <validate-all.json>] [--mode formal|diagnostic]
      [--out <运行根>/reports/delivery-gate.json]

退出码：0 = 正式交付通过；2 = 闸门未通过；3 = 诊断模式（永远不算正式通过）；1 = 使用/读取错误。
只依赖 Python 标准库。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bc_qc  # noqa: E402


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except Exception as e:
        return None, str(e)


def _check(name, ok, message, detail=None, code=None):
    return {"name": name, "ok": bool(ok), "code": code or name,
            "message": message, "detail": detail or {}}


def _summaries(run_dir, cases, explicit_report=None):
    """返回 (source, per_case_summary, errors)。优先运行级 validate-all.json。"""
    errs = []
    all_path = explicit_report or os.path.join(run_dir, "reports", "validate-all.json")
    if os.path.exists(all_path):
        data, err = _load_json(all_path)
        if err:
            return all_path, {}, ["读取 %s 失败: %s" % (all_path, err)]
        summary = (data or {}).get("summary") if isinstance(data, dict) else None
        if not isinstance(summary, dict):
            return all_path, {}, ["%s 缺少 summary 对象" % all_path]
        return all_path, {"*": summary}, []
    if explicit_report:
        return explicit_report, {}, ["指定的校验报告不存在: %s" % explicit_report]
    per = {}
    for case in sorted(cases):
        p = os.path.join(cases[case], "reports", "validate-report.json")
        if not os.path.exists(p):
            errs.append("%s 缺少 reports/validate-report.json" % case)
            continue
        data, err = _load_json(p)
        if err:
            errs.append("读取 %s 失败: %s" % (p, err))
            continue
        summary = (data or {}).get("summary") if isinstance(data, dict) else None
        if not isinstance(summary, dict):
            errs.append("%s 缺少 summary 对象" % p)
            continue
        per[case] = summary
    return "各案例 reports/validate-report.json", per, errs


def run_gate(run_dir, qc_file, expected_cases=None, qc_items=None,
             validate_report=None, mode="formal", checklist=None):
    checks = []
    run_dir = os.path.abspath(run_dir)
    if not os.path.isdir(run_dir):
        return {"ok": False, "formal_pass": False, "errors": ["run-dir 不存在: %s" % run_dir],
                "checks": [], "cases": [], "qc_items": []}

    cases = bc_qc.discover_cases(run_dir)
    checks.append(_check("cases_found", bool(cases),
                         "发现 %d 个案例目录" % len(cases), {"cases": sorted(cases)},
                         code="GATE-CASE-000"))

    # 1) 校验报告
    source, summaries, rep_errors = _summaries(run_dir, cases, validate_report)
    checks.append(_check("validate_reports_present", not rep_errors,
                         "校验报告齐全" if not rep_errors else "校验报告缺失或不可解析",
                         {"source": source, "errors": rep_errors}, code="GATE-VAL-000"))
    no_case_reports = [c for c in cases if c not in summaries and "*" not in summaries]
    checks.append(_check("validate_covers_all_cases", not no_case_reports,
                         "校验报告覆盖全部实际案例" if not no_case_reports else "部分案例没有校验结论",
                         {"missing": sorted(no_case_reports)}, code="GATE-VAL-001"))

    fails = {}
    bad_ok = {}
    for key, s in summaries.items():
        fc = s.get("fail_count")
        if not isinstance(fc, int):
            bad_ok[key] = "缺少 fail_count"
            continue
        if fc != 0:
            fails[key] = fc
        if s.get("ok") is not True:
            bad_ok[key] = "summary.ok 不为 true"
    checks.append(_check("validate_no_fail", not fails,
                         "校验 FAIL=0" if not fails else "存在未解决的校验 FAIL",
                         {"fails": fails}, code="GATE-VAL-002"))
    checks.append(_check("validate_ok", not bad_ok,
                         "校验报告 summary.ok=true" if not bad_ok else "校验报告未明确通过",
                         {"bad": bad_ok}, code="GATE-VAL-003"))

    # 2) 案例范围
    scope_from_report = None
    for s in summaries.values():
        if isinstance(s.get("expected_cases"), list):
            scope_from_report = set(s["expected_cases"])
            break
    actual = set(cases)
    if expected_cases:
        expected = set(expected_cases)
        scope_source = "--expected-cases"
    elif scope_from_report is not None:
        expected = scope_from_report
        scope_source = "validate summary.expected_cases"
    else:
        expected = set()
        scope_source = "缺失"
    scope_ok = bool(expected) and expected == actual
    checks.append(_check("case_scope", scope_ok,
                         "案例范围一致" if scope_ok else "实际案例范围与预期集合不一致或没有可核对的预期集合",
                         {"source": scope_source, "expected": sorted(expected),
                          "actual": sorted(actual),
                          "missing": sorted(expected - actual),
                          "extra": sorted(actual - expected)}, code="GATE-SCOPE"))

    # 3) 组装失败闸门
    gate_files = []
    cands = [os.path.join(run_dir, "reports", "ASSEMBLY_FAILED.json")]
    for c, p in cases.items():
        cands.append(os.path.join(p, "reports", "ASSEMBLY_FAILED.json"))
    for p in cands:
        if os.path.exists(p):
            gate_files.append(p)
    checks.append(_check("assembly_gate_absent", not gate_files,
                         "无组装失败标记" if not gate_files else "存在 ASSEMBLY_FAILED.json，产物仅可诊断",
                         {"files": gate_files}, code="GATE-001"))

    # 4) 适用检查项
    if not checklist:
        # 默认清单路径按“脚本所在 Skill 根 / 当前工作目录的 skill 镜像”依次查找，兼容解压包与验证镜像。
        candidates = [
            os.path.join(os.path.dirname(HERE), "references", "quality-checklist.md"),
            os.path.join(HERE, "..", "references", "quality-checklist.md"),
            os.path.join(os.getcwd(), "skill", "references", "quality-checklist.md"),
            os.path.join(os.getcwd(), "references", "quality-checklist.md"),
        ]
        checklist = next((p for p in candidates if os.path.exists(p)), candidates[0])
    all_items, checklist_err = bc_qc.parse_checklist_items(checklist)
    if checklist_err and not qc_items:
        return {"ok": False, "formal_pass": False, "errors": [checklist_err],
                "checks": checks, "cases": sorted(actual), "qc_items": []}
    if qc_items:
        items = [x.strip().upper() for x in qc_items if x.strip()]
        bad_items = [x for x in items if not bc_qc.QC_ID_RE.match(x)]
        if bad_items:
            return {"ok": False, "formal_pass": False,
                    "errors": ["--qc-items 含非法检查项: %s" % ", ".join(bad_items)],
                    "checks": checks, "cases": sorted(actual), "qc_items": items}
    else:
        items = list(all_items or [])
    # 正式交付不得缩减适用检查项；不适用项应在 QC 文件中写 N/A + 理由。诊断模式可用子集排查。
    full_scope_ok = True
    if mode == "formal" and all_items is not None:
        full_scope_ok = set(items) == set(all_items)
    checks.append(_check("qc_items_available", bool(items), "适用检查项 %d 个" % len(items),
                         {"items": items, "checklist_total": len(all_items or [])},
                         code="GATE-QC-ITEMS"))
    checks.append(_check("qc_items_full_scope", full_scope_ok,
                         "适用检查项为全量清单" if full_scope_ok else
                         "正式交付缩减了适用检查项；不适用项请写 N/A + 理由，或改用 --mode diagnostic 排查",
                         {"selected": len(items), "checklist_total": len(all_items or []),
                          "missing": sorted(set(all_items or []) - set(items))},
                         code="GATE-QC-SCOPE"))

    # 5) QC 文件与逐案例逐项核对
    if not qc_file:
        qc = {"ok": False, "errors": [{"code": "QC-FILE", "message": "未提供质量自检文件"}],
              "error_count": 1, "counts": {}, "missing": [], "duplicates": []}
        parsed = {"rows": [], "errors": [], "format": None}
    else:
        parsed = bc_qc.parse_qc_file(qc_file)
        qc = bc_qc.check_rows(parsed["rows"], actual, items, parse_errors=parsed["errors"])
    checks.append(_check("qc_file_parsed", not parsed["errors"],
                         "质量自检文件可解析" if not parsed["errors"] else "质量自检文件解析失败",
                         {"format": parsed.get("format"),
                          "errors": parsed["errors"][:20]}, code="GATE-QC-FILE"))
    checks.append(_check("qc_coverage_and_results", qc["ok"],
                         "质量自检逐案例逐项通过" if qc["ok"] else "质量自检存在未通过/缺失/重复/无理由 N/A",
                         {"counts": qc["counts"], "missing": qc["missing"],
                          "duplicates": qc["duplicates"],
                          "errors": qc["errors"][:30],
                          "error_count": qc["error_count"]}, code="GATE-QC"))

    formal_pass = mode == "formal" and all(c["ok"] for c in checks)
    errors = [c["message"] for c in checks if not c["ok"]]
    if mode != "formal":
        errors.append("诊断模式仅用于排查，不得作为正式交付通过依据")
    return {"ok": formal_pass, "formal_pass": formal_pass, "mode": mode,
            "release_decision": "ALLOW_LIMITED_TRIAL" if formal_pass else (
                "DIAGNOSTIC_ONLY" if mode == "diagnostic" else "NOT_ALLOWED"),
            "errors": errors, "checks": checks,
            "cases": sorted(actual), "qc_items": items,
            "qc_counts": qc.get("counts", {}), "validate_source": source}


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 正式交付闸门（V0.1.9.3）")
    ap.add_argument("--run-dir", required=True, help="本轮运行根目录")
    ap.add_argument("--qc-file", required=True, help="质量自检文件（Markdown 表或 JSON）")
    ap.add_argument("--expected-cases", help="显式声明预期案例集合（逗号分隔）；缺省取校验报告 expected_cases")
    ap.add_argument("--qc-items", help="诊断模式可缩小检查项（逗号分隔）；正式模式必须为全量清单，缩减会失败")
    ap.add_argument("--validate-report", help="运行级校验报告路径；缺省 <run-dir>/reports/validate-all.json 或逐案例报告")
    ap.add_argument("--mode", choices=("formal", "diagnostic"), default="formal",
                    help="formal=正式交付闸门；diagnostic=只诊断，永不判正式通过")
    ap.add_argument("--checklist", help="quality-checklist.md 路径（缺省取 Skill 包 references/quality-checklist.md）")
    ap.add_argument("--out", help="闸门报告输出路径（缺省 <run-dir>/reports/delivery-gate.json）")
    args = ap.parse_args()

    expected = [x.strip() for x in args.expected_cases.split(",") if x.strip()] if args.expected_cases else None
    qc_items = [x.strip() for x in args.qc_items.split(",") if x.strip()] if args.qc_items else None
    result = run_gate(args.run_dir, args.qc_file, expected, qc_items,
                      args.validate_report, args.mode, args.checklist)
    out = args.out or os.path.join(os.path.abspath(args.run_dir), "reports", "delivery-gate.json")
    try:
        if os.path.islink(out):
            raise OSError("输出路径是符号链接（拒绝写入）: %s" % out)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        result["report_path"] = out
    except Exception as e:
        result["errors"].append("闸门报告写入失败: %s" % e)
    print(json.dumps({k: result.get(k) for k in
                      ("ok", "formal_pass", "release_decision", "mode", "cases",
                       "qc_counts", "errors")}, ensure_ascii=False))
    if result.get("formal_pass"):
        return 0
    if args.mode == "diagnostic":
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
