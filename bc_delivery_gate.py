#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_delivery_gate.py — 正式交付闸门（V0.1.9.3，REG-033 / REG-037 热修复）

用途：在正式交付前一次性核对四件事，任何一项不满足都不得声明交付成功：
  1. 校验报告存在且 fail_count=0（运行级 case="*" 的 FAIL 也计入，不得被案例级合计吞掉）；
  2. 实际案例范围与校验报告/显式 --expected-cases 一致，无缺失、无额外案例；
  3. 质量自检文件存在，且按「实际案例 × 适用检查项」逐项覆盖（严格精确匹配）；
  4. 每条自检结论只有 PASS 可放行；FAIL/PENDING/缺失/无理由 N/A/重复记录一律阻止。

诊断模式（--mode diagnostic）保留，但无论检查结果如何都不会给出正式交付通过结论。

热修复加固（不改版本号）：
  * REG-033 报告写入安全：报告写入前校验最终目标与父目录真实路径，确保落在本轮运行根内；
    拒绝符号链接（含悬空链接）、越界路径、落在案例目录内、非普通文件，以及会覆盖已有校验
    报告/运行产物（仅允许覆盖本闸门此前生成的报告）的目标；写入失败时强制 ok/formal_pass
    =false 并返回非零退出码，绝不因此前 formal_pass=true 而误报成功。
  * REG-037 正式交付闸门防绕过：formal 模式必须使用 Skill 自带权威 quality-checklist.md；
    权威清单缺失/不可读/编号不连续/数量少于权威基线一律失败，且禁止 --checklist /
    --qc-items 缩减正式检查范围；显式 --expected-cases、校验报告 expected_cases、校验报告
    actual_cases（实际覆盖范围）与实际案例集合必须全部一致，显式参数不得覆盖校验报告已有
    的范围异常。diagnostic 模式保留但不判正式通过。

维护提示：AUTHORITATIVE_MIN_ITEMS 是该版本权威清单的检查项数量基线（V0.1.9.3 = QC-01~QC-69）。
新增/调整正式清单时，应同步抬高该基线，避免清单被截断后闸门仍按缩减后的范围放行。

用法：
  python3 -I scripts/bc_delivery_gate.py --run-dir <运行根> --qc-file <质量自检.md>
      [--expected-cases CASE-A,CASE-B] [--qc-items QC-01,QC-42,...]
      [--validate-report <validate-all.json>] [--mode formal|diagnostic]
      [--out <运行根>/reports/delivery-gate.json]

退出码：0 = 正式交付通过；2 = 闸门未通过（含报告写入失败）；3 = 诊断模式（永远不算正式通过）；
        1 = 使用/读取错误。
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

# V0.1.9.3 权威清单基线：QC-01 ~ QC-69 共 69 项。清单被截断到更少项即视为不完整。
AUTHORITATIVE_MIN_ITEMS = 69

# 已有运行产物 / 校验报告文件名：报告目标与这些同名即视为“可能覆盖其他产物”，一律拒绝。
PROTECTED_REPORT_NAMES = {
    "validate-all.json", "validate-report.json", "validate.json",
    "actual_counts.json", "summary.json", "records_index.jsonl",
    "case_scopes.json", "assembly_failed.json",
}


class ReportPathError(Exception):
    """报告输出路径不安全（越界 / 符号链接 / 覆盖他人产物）。"""


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except Exception as e:
        return None, str(e)


def _check(name, ok, message, detail=None, code=None):
    return {"name": name, "ok": bool(ok), "code": code or name,
            "message": message, "detail": detail or {}}


def _is_within(child, root):
    """child 解析真实路径后是否等于或位于 root（解析真实路径后）之内。"""
    c = os.path.realpath(child)
    r = os.path.realpath(root)
    if c == r:
        return True
    return c.startswith(r.rstrip(os.sep) + os.sep)


def _authoritative_checklist_candidates():
    """Skill 自带权威清单候选（仅脚本包内相对路径，不含 cwd，避免被工作目录注入）。"""
    return [
        os.path.join(os.path.dirname(HERE), "references", "quality-checklist.md"),
        os.path.join(HERE, "..", "references", "quality-checklist.md"),
    ]


def _resolve_authoritative_checklist():
    for p in _authoritative_checklist_candidates():
        if os.path.isfile(p):
            return os.path.realpath(p)
    return None


def _diagnostic_checklist_candidates():
    """诊断模式额外允许 cwd 镜像，兼容验证环境。"""
    return _authoritative_checklist_candidates() + [
        os.path.join(os.getcwd(), "skill", "references", "quality-checklist.md"),
        os.path.join(os.getcwd(), "references", "quality-checklist.md"),
    ]


def _checklist_incomplete_reason(all_items):
    """权威清单完整性判定：编号必须从 1 连续到 N，且不少于版本基线。

    返回 None 表示完整；否则返回不完整原因。
    截断、缺号、只保留部分检查项都会在这里失败，避免用缩减后的“权威清单”放行正式交付。
    """
    nums = sorted(int(x.split("-")[1]) for x in all_items)
    if nums != list(range(1, len(nums) + 1)):
        return "检查项编号不连续（存在缺号或重号）：%s" % ", ".join("QC-%d" % n for n in nums[:5]) + (
            " ..." if len(nums) > 5 else "")
    if len(nums) < AUTHORITATIVE_MIN_ITEMS:
        return ("权威清单仅 %d 项，少于 V0.1.9.3 基线 %d 项，视为清单被截断"
                % (len(nums), AUTHORITATIVE_MIN_ITEMS))
    return None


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


def _evaluate_scope(actual, summaries, expected_cases, require_report_actual=False):
    """核对案例范围：显式 --expected-cases、校验报告 expected_cases / actual_cases、
    缺失/额外案例声明与实际案例集合必须全部一致。

    返回 (ok, detail)。显式参数不得覆盖校验报告已有的范围异常。
    require_report_actual=True（formal）时，校验报告必须显式给出 actual_cases，
    否则无法核对实际覆盖范围，判为不通过。
    """
    detail = {"actual": sorted(actual), "expected": [], "sources": {}, "problems": []}
    report_expected = set()
    report_actual = set()
    report_missing = set()
    report_extra = set()
    has_report_expected = False
    has_report_actual = False
    for s in summaries.values():
        if isinstance(s.get("expected_cases"), list):
            report_expected |= set(s["expected_cases"])
            has_report_expected = True
        if isinstance(s.get("actual_cases"), list):
            report_actual |= set(s["actual_cases"])
            has_report_actual = True
        if isinstance(s.get("missing_cases"), list):
            report_missing |= set(s["missing_cases"])
        if isinstance(s.get("extra_cases"), list):
            report_extra |= set(s["extra_cases"])

    expected_sources = []
    if has_report_expected:
        expected_sources.append(("validate summary.expected_cases", set(report_expected)))
    if expected_cases is not None:
        expected_sources.append(("--expected-cases", set(expected_cases)))

    if not expected_sources:
        detail["problems"].append(
            "没有任何可核对的预期案例集合（校验报告 expected_cases 与 --expected-cases 均缺失）")
        return False, detail

    base_name, base = expected_sources[0]
    for name, s in expected_sources[1:]:
        if s != base:
            detail["problems"].append(
                "预期来源不一致：%s=%s 与 %s=%s，不得用显式参数覆盖校验报告范围"
                % (base_name, sorted(base), name, sorted(s)))
    detail["expected"] = sorted(base)

    if base != actual:
        detail["problems"].append(
            "预期集合与实际案例不一致：缺少 %s，多出 %s"
            % (sorted(base - actual), sorted(actual - base)))

    if require_report_actual and not has_report_actual:
        detail["problems"].append(
            "校验报告缺少 actual_cases，无法核对实际覆盖范围（正式交付不得据此放行）")
    if has_report_actual and report_actual != actual:
        detail["problems"].append(
            "校验报告声明实际覆盖 %s 与本轮实际案例 %s 不一致"
            % (sorted(report_actual), sorted(actual)))

    if report_missing:
        detail["problems"].append(
            "校验报告声明缺失案例（范围异常未被修复，显式参数不得掩盖）：%s" % sorted(report_missing))
    if report_extra:
        detail["problems"].append(
            "校验报告声明额外案例（范围异常未被修复，显式参数不得掩盖）：%s" % sorted(report_extra))

    for name, s in expected_sources:
        detail["sources"][name] = sorted(s)
    return (not detail["problems"]) and bool(detail["expected"]), detail


def _resolve_items(mode, checklist, qc_items):
    """解析适用检查项，返回 (items, checks, fatal)。

    formal：必须使用 Skill 自带权威清单，禁止自定义 --checklist / 缩减 --qc-items。
    diagnostic：允许自定义清单与子集，但永不判正式通过。
    """
    appended = []
    formal = (mode == "formal")
    if formal:
        auth_path = _resolve_authoritative_checklist()
        if checklist is not None and (auth_path is None
                                      or os.path.realpath(checklist) != auth_path):
            appended.append(_check(
                "checklist_authoritative", False,
                "正式模式必须使用 Skill 自带权威质量检查清单，禁止自定义 --checklist：%s" % checklist,
                {"checklist": checklist, "authoritative": auth_path}, code="GATE-CHECKLIST"))
            return [], appended, True
        if auth_path is None:
            appended.append(_check(
                "qc_items_available", False,
                "权威质量检查清单缺失或不可读取，正式交付失败",
                {"candidates": _authoritative_checklist_candidates()}, code="GATE-QC-ITEMS"))
            return [], appended, True
        all_items, err = bc_qc.parse_checklist_items(auth_path)
        if err:
            appended.append(_check(
                "qc_items_available", False,
                "权威质量检查清单不可读取或不完整，正式交付失败：%s" % err,
                {"authoritative": auth_path}, code="GATE-QC-ITEMS"))
            return [], appended, True
        incomplete = _checklist_incomplete_reason(all_items)
        if incomplete:
            appended.append(_check(
                "qc_items_available", False,
                "权威质量检查清单不完整，正式交付失败：%s" % incomplete,
                {"authoritative": auth_path, "parsed": len(all_items),
                 "baseline": AUTHORITATIVE_MIN_ITEMS}, code="GATE-QC-ITEMS"))
            return [], appended, True
        if qc_items:
            sel = [x.strip().upper() for x in qc_items if isinstance(x, str) and x.strip()]
            bad = [x for x in sel if not bc_qc.QC_ID_RE.match(x)]
            if bad:
                appended.append(_check(
                    "qc_items_available", False,
                    "--qc-items 含非法检查项：%s" % ", ".join(bad),
                    {"bad": bad}, code="GATE-QC-ITEMS"))
                return [], appended, True
            if set(sel) != set(all_items):
                appended.append(_check(
                    "qc_items_full_scope", False,
                    "正式模式禁止通过 --qc-items 缩减或改变适用检查项；不适用项请写 N/A + 理由，"
                    "或改用 --mode diagnostic 排查",
                    {"selected": len(set(sel)), "checklist_total": len(all_items),
                     "missing": sorted(set(all_items) - set(sel)),
                     "extra": sorted(set(sel) - set(all_items))}, code="GATE-QC-SCOPE"))
                return [], appended, True
        items = list(all_items)
        appended.append(_check(
            "qc_items_available", bool(items), "适用检查项 %d 个（权威清单）" % len(items),
            {"items": items, "checklist_total": len(all_items), "authoritative": auth_path},
            code="GATE-QC-ITEMS"))
        appended.append(_check(
            "qc_items_full_scope", True, "适用检查项为权威全量清单",
            {"selected": len(items), "checklist_total": len(all_items)}, code="GATE-QC-SCOPE"))
        return items, appended, False

    # diagnostic
    path = checklist or next((p for p in _diagnostic_checklist_candidates()
                              if os.path.isfile(p)), None)
    all_items, err = bc_qc.parse_checklist_items(path) if path else (None, "缺少检查项清单")
    if err and not qc_items:
        appended.append(_check(
            "qc_items_available", False, "适用检查项清单不可用：%s" % err,
            {"path": path}, code="GATE-QC-ITEMS"))
        return [], appended, True
    if qc_items:
        sel = [x.strip().upper() for x in qc_items if isinstance(x, str) and x.strip()]
        bad = [x for x in sel if not bc_qc.QC_ID_RE.match(x)]
        if bad:
            appended.append(_check(
                "qc_items_available", False, "--qc-items 含非法检查项：%s" % ", ".join(bad),
                {"bad": bad}, code="GATE-QC-ITEMS"))
            return [], appended, True
        items = sel
    else:
        items = list(all_items or [])
    appended.append(_check(
        "qc_items_available", bool(items), "适用检查项 %d 个（诊断）" % len(items),
        {"items": items, "checklist_total": len(all_items or [])}, code="GATE-QC-ITEMS"))
    appended.append(_check(
        "qc_items_full_scope", True, "诊断模式允许缩小检查项（永不判正式通过）",
        {"selected": len(items), "checklist_total": len(all_items or [])}, code="GATE-QC-SCOPE"))
    return items, appended, False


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

    # 2) 案例范围（显式/报告 expected_cases/报告 actual_cases/实际集合必须一致）
    actual = set(cases)
    scope_ok, scope_detail = _evaluate_scope(actual, summaries, expected_cases,
                                             require_report_actual=(mode == "formal"))
    checks.append(_check("case_scope", scope_ok,
                         "案例范围一致" if scope_ok else
                         "实际案例范围与预期集合不一致或校验报告覆盖异常",
                         scope_detail, code="GATE-SCOPE"))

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

    # 4) 适用检查项（formal 强制权威全量清单；禁止缩减/自定义/截断）
    items, item_checks, items_fatal = _resolve_items(mode, checklist, qc_items)
    checks.extend(item_checks)

    # 5) QC 文件与逐案例逐项核对
    if items_fatal:
        qc = {"counts": {}, "errors": [], "error_count": 0, "missing": [], "duplicates": []}
        checks.append(_check("qc_file_parsed", True,
                             "跳过质量自检核对（适用检查项不可用）", {}, code="GATE-QC-FILE"))
        checks.append(_check("qc_coverage_and_results", False,
                             "适用检查项清单不可用，不能判定正式交付通过",
                             {"reason": "checklist_unavailable"}, code="GATE-QC"))
    else:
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
                             "质量自检逐案例逐项通过" if qc["ok"] else
                             "质量自检存在未通过/缺失/重复/无理由 N/A",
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


def _under_case_dir(target_abs, run_dir):
    for name, p in bc_qc.discover_cases(os.path.abspath(run_dir)).items():
        if _is_within(target_abs, p):
            return name
    return None


def _looks_like_gate_report(path):
    """目标已存在时，只有本闸门此前生成的报告才允许覆盖（避免覆盖其他运行产物）。"""
    try:
        if os.path.getsize(path) > 8 * 1024 * 1024:
            return False
        data, err = _load_json(path)
    except OSError:
        return False
    if err or not isinstance(data, dict):
        return False
    return "formal_pass" in data and "checks" in data


def _check_report_target(out, run_root):
    """报告写入前的确定性安全检查（REG-033）。不安全即抛 ReportPathError。

    - 目标本身不得是符号链接（os.path.islink 对悬空链接同样为真）；
    - 父目录与最终目标 realpath 必须落在本轮运行根内；
    - 目标不得落在任一案例目录内（会覆盖 process/library/reports 产物）；
    - 目标已存在时不得是非普通文件；不得与已有校验报告/运行产物同名；
      也不得覆盖非本闸门生成的其他文件（仅允许重写本闸门此前的报告）。
    """
    out_abs = os.path.abspath(out)
    if os.path.islink(out_abs):
        raise ReportPathError("输出路径是符号链接（含悬空链接），拒绝写入: %s" % out_abs)
    parent = os.path.dirname(out_abs) or "."
    if not _is_within(parent, run_root):
        raise ReportPathError(
            "报告父目录 realpath 越出本轮运行根: %s -> %s" % (parent, os.path.realpath(parent)))
    if not _is_within(out_abs, run_root):
        raise ReportPathError(
            "报告目标 realpath 越出本轮运行根: %s -> %s" % (out_abs, os.path.realpath(out_abs)))
    case_dir = _under_case_dir(out_abs, run_root)
    if case_dir:
        raise ReportPathError(
            "报告目标落在案例目录 %s 内，拒绝覆盖案例产物: %s" % (case_dir, out_abs))
    if os.path.exists(out_abs):
        if not os.path.isfile(out_abs):
            raise ReportPathError("报告目标已存在且不是普通文件（拒绝覆盖）: %s" % out_abs)
        if os.path.basename(out_abs).lower() in PROTECTED_REPORT_NAMES:
            raise ReportPathError(
                "报告目标与已有校验报告/运行产物冲突，拒绝覆盖: %s" % out_abs)
        if not _looks_like_gate_report(out_abs):
            raise ReportPathError(
                "报告目标已存在且不是本闸门此前的报告，拒绝覆盖其他运行产物: %s" % out_abs)
    return out_abs


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 正式交付闸门（V0.1.9.3）")
    ap.add_argument("--run-dir", required=True, help="本轮运行根目录")
    ap.add_argument("--qc-file", required=True, help="质量自检文件（Markdown 表或 JSON）")
    ap.add_argument("--expected-cases", help="显式声明预期案例集合（逗号分隔）；须与校验报告一致")
    ap.add_argument("--qc-items", help="诊断模式可缩小检查项（逗号分隔）；正式模式必须为权威全量清单")
    ap.add_argument("--validate-report", help="运行级校验报告路径；缺省 <run-dir>/reports/validate-all.json 或逐案例报告")
    ap.add_argument("--mode", choices=("formal", "diagnostic"), default="formal",
                    help="formal=正式交付闸门；diagnostic=只诊断，永不判正式通过")
    ap.add_argument("--checklist", help="quality-checklist.md 路径（仅诊断模式可自定义；正式模式强制 Skill 权威清单）")
    ap.add_argument("--out", help="闸门报告输出路径（缺省 <run-dir>/reports/delivery-gate.json，必须位于运行根内）")
    args = ap.parse_args()

    expected = [x.strip() for x in args.expected_cases.split(",") if x.strip()] if args.expected_cases else None
    qc_items = [x.strip() for x in args.qc_items.split(",") if x.strip()] if args.qc_items else None
    run_root = os.path.abspath(args.run_dir)
    result = run_gate(args.run_dir, args.qc_file, expected, qc_items,
                      args.validate_report, args.mode, args.checklist)
    out = args.out or os.path.join(run_root, "reports", "delivery-gate.json")

    write_err = None
    try:
        _check_report_target(out, run_root)
    except ReportPathError as e:
        write_err = str(e)
    if write_err is None:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
            with open(out, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            result["report_path"] = os.path.abspath(out)
        except Exception as e:
            write_err = "写入失败: %s" % e

    if write_err:
        # REG-033：报告未成功写入即视为交付未成功，绝不据此前的 formal_pass 返回 0。
        result["ok"] = False
        result["formal_pass"] = False
        if result.get("release_decision") != "DIAGNOSTIC_ONLY":
            result["release_decision"] = "NOT_ALLOWED"
        errs = result.get("errors")
        if not isinstance(errs, list):
            errs = []
        errs.append("闸门报告写入失败: %s" % write_err)
        result["errors"] = errs
        result["report_write_error"] = write_err

    print(json.dumps({k: result.get(k) for k in
                      ("ok", "formal_pass", "release_decision", "mode", "cases",
                       "qc_counts", "errors", "report_write_error")}, ensure_ascii=False))
    if result.get("formal_pass"):
        return 0
    if write_err:
        return 2
    if args.mode == "diagnostic":
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
