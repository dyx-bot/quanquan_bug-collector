#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_run_summary.py — Bug Collector 跨案例汇总视图生成器（V0.1.7）

用途：一次 offline 运行会有「案例数 × 十几张表」的产物，逐案例可追溯但缺少一眼看完的视图。
本脚本把各案例折叠成 `reports/run-summary.md`：一行一案例的总表 + 合计行 + WARN 聚类 + 口径异常。

边界（重要）：
  * 只读派生视图：只读各案例的 reports/actual_counts.json、library/*.json、reports/validate-report.json
    （或运行级 reports/validate-all.json），**只写 run-summary.md**，不改动任何案例文件、不改契约字段。
  * 数字一律取自实际文件；取不到就写「—」并在「口径异常」说明，不得手填、不得估算。
  * 视图存在不等于案例通过：结论仍以 actual_counts + bc_validate.py 报告为准。

只依赖 Python 标准库。

用法：
  python3 -I scripts/bc_run_summary.py --run-dir <运行根> [--out <运行根>/reports/run-summary.md]
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bc_qc  # noqa: E402  REG-037：QC 文件严格解析与覆盖校验（与交付闸门共用）

CST = timezone(timedelta(hours=8))
DASH = "—"


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def load_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    out.append({"__parse_error__": line[:200]})
    except Exception:
        return []
    return out


def is_case_dir(p):
    return os.path.isdir(p) and (
        os.path.exists(os.path.join(p, "library", "bugs.json"))
        or os.path.exists(os.path.join(p, "reports", "actual_counts.json")))


def discover_cases(run_dir):
    cases = {}
    for name in sorted(os.listdir(run_dir)):
        p = os.path.join(run_dir, name)
        if name in ("reports", "runs", "process", "library") or name.startswith("."):
            continue
        if is_case_dir(p):
            cases[name] = p
    if not cases:
        # 兼容 <run_id>/<case> 或 cases/<case> 一层嵌套
        for name in sorted(os.listdir(run_dir)):
            p = os.path.join(run_dir, name)
            if not os.path.isdir(p):
                continue
            for sub in sorted(os.listdir(p)):
                q = os.path.join(p, sub)
                if is_case_dir(q):
                    cases[sub] = q
    return cases


def counts_of(ac, case):
    if not isinstance(ac, dict):
        return {}
    cases = ac.get("cases")
    if isinstance(cases, dict) and isinstance(cases.get(case), dict):
        return cases[case].get("counts") or {}
    if isinstance(ac.get("counts"), dict):
        return ac["counts"]
    return {}


INDEX_SCOPE = "*"


def _warn_codes(checks, include_index=False, case_filter=None):
    out = {}
    for c in checks or []:
        if c.get("severity") != "WARN":
            continue
        if case_filter is not None and c.get("case") != case_filter:
            continue
        is_index = c.get("case") == INDEX_SCOPE
        if is_index and not include_index:
            continue
        code = c.get("code")
        if code:
            out[code] = out.get(code, 0) + 1
    return out


def collect_validation(run_dir, cases):
    """REG-036：区分索引/运行级告警与案例级告警，全局只累计一次。

    V0.1.9.1 补强（REG-036）：
      * 运行级 validate-all.json 必须核对**覆盖案例集合**是否与本轮一致；
        不一致时标记 coverage_mismatch，不把该报告当作可信聚合来源（避免运行级 FAIL 被吞掉）。
      * case="*" 的运行级 FAIL 单独计数并回传，不再只统计案例级 FAIL（修复「汇总 FAIL 合计 0 / ok:true」）。
    返回 (per_case {case: (fail, warn) 及可选的 "*": {...}}, warn_by_code, source, scope_note)。
    """
    per_case = {}
    allrep = load_json(os.path.join(run_dir, "reports", "validate-all.json"))
    if isinstance(allrep, dict) and (allrep.get("summary") or allrep.get("checks")):
        summary = allrep.get("summary") or {}
        checks = allrep.get("checks") or []
        warn_by_code = _warn_codes(checks, include_index=True)
        if not warn_by_code and isinstance(summary.get("by_code"), dict):
            for k, v in summary["by_code"].items():
                if k.endswith(":WARN"):
                    warn_by_code[k.rsplit(":", 1)[0]] = v
        if not warn_by_code and isinstance(summary.get("warn_codes"), dict):
            warn_by_code = dict(summary["warn_codes"])
        # 覆盖集合核对
        covered = set()
        for key in ("cases", "actual_cases"):
            v = summary.get(key)
            if isinstance(v, list):
                covered |= {x for x in v if isinstance(x, str)}
        for c in checks:
            if c.get("case") and c.get("case") != INDEX_SCOPE:
                covered.add(c["case"])
        expected = set(cases)
        extra_cov = covered - expected
        miss_cov = expected - covered if covered else set()
        cov_mismatch = bool(extra_cov) or bool(miss_cov)
        # 逐案例 FAIL/WARN
        for case in cases:
            fails = [c for c in checks if c.get("severity") == "FAIL" and c.get("case") == case]
            warns = [c for c in checks if c.get("severity") == "WARN" and c.get("case") == case]
            if checks:
                per_case[case] = (len(fails), len(warns))
        if not checks and isinstance(summary.get("cases"), dict):
            blk = summary["cases"]
            for case in cases:
                item = blk.get(case) or {}
                per_case[case] = (item.get("fail_count"), item.get("warn_count"))
        # 运行级（case="*"）FAIL 单独计数：不得被「案例级合计」吞掉
        run_fails = [c for c in checks if c.get("severity") == "FAIL" and c.get("case") == INDEX_SCOPE]
        run_fail_n = len(run_fails)
        if not checks and isinstance(summary.get("fail_count"), int):
            run_fail_n = max(run_fail_n, summary.get("fail_count") - sum(
                (v[0] or 0) for v in per_case.values() if isinstance(v, tuple)))
        if run_fail_n or cov_mismatch:
            per_case[INDEX_SCOPE] = {
                "run_fail": run_fail_n,
                "coverage_mismatch": cov_mismatch,
                "expected": sorted(expected),
                "covered": sorted(covered),
                "run_fail_codes": sorted({c.get("code") for c in run_fails if c.get("code")}),
            }
        note = "覆盖本轮全部案例（含索引级告警一次计入）"
        if cov_mismatch:
            note = "validate-all.json 覆盖范围与本轮案例不一致，聚合不可作为可信来源"
        return per_case, warn_by_code, "运行级 validate-all.json", note
    # 逐案例报告
    index_codes = {}
    index_taken = False
    seen = set()
    for case in sorted(cases):
        rep = load_json(os.path.join(cases[case], "reports", "validate-report.json"))
        if not isinstance(rep, dict):
            per_case[case] = (None, None)
            continue
        s = rep.get("summary") or {}
        checks = rep.get("checks") or []
        case_warn = _warn_codes(checks, include_index=False)
        per_case[case] = (s.get("fail_count"), len([c for c in checks
                                                    if c.get("severity") == "WARN" and c.get("case") != INDEX_SCOPE])
                          if checks else s.get("warn_count"))
        for code, n in case_warn.items():
            key = ("case", case, code)
            if key in seen:
                continue
            seen.add(key)
            index_codes[code] = index_codes.get(code, 0) + n
        if not index_taken:
            for code, n in _warn_codes(checks, include_index=True).items():
                if code in _warn_codes(checks, include_index=False):
                    continue
                index_codes[code] = index_codes.get(code, 0) + n
            index_taken = True
    return per_case, index_codes, "各案例 validate-report.json", "案例级告警逐案例统计；索引/运行级告警只取一次"


def check_qc_coverage(text, cases, qc_ids=("QC-42",)):
    """REG-037：质量自检必须逐案例、逐检查项精确覆盖（V0.1.9.3 严格解析）。

    返回 {"ok", "missing_cases", "missing_qc", "errors", "counts"}。
    约定：自检报告以「| 案例 | 检查 ID | 结论 | ... |」表格或 JSON 记录；案例 ID 与检查项
    ID 均按单元格整体匹配，不做子字符串匹配；FAIL/PENDING/缺失/无理由 N/A/重复记录均不通过。
    """
    parsed = bc_qc.parse_qc_text(text or "")
    res = bc_qc.check_rows(parsed["rows"], cases, qc_ids, parse_errors=parsed["errors"])
    missing_cases = sorted({m["case"] for m in res["missing"]})
    missing_qc = [{"case": m["case"], "qc": it} for m in res["missing"] for it in m["items"]]
    return {"ok": res["ok"], "missing_cases": missing_cases, "missing_qc": missing_qc,
            "errors": res["errors"], "counts": res["counts"]}


def num(v):
    if v is None or v == "":
        return DASH
    return str(v)


def build(run_dir, out_path):
    cases = discover_cases(run_dir)
    rows = []
    anomalies = []
    warn_codes = {}
    run_ids = set()
    modes = set()
    total = {"records": 0, "confirmed": 0, "suspect": 0, "evidence": 0,
             "occurrences": 0, "recurrence": 0, "fix": 0, "fail": 0, "warn": 0}
    unknown = {}  # V0.1.9.3（REG-008/034/035）：未知值不计入合计，并明确汇总范围
    numeric_any = False

    per_case, warn_codes, warn_source, warn_scope = collect_validation(run_dir, cases)
    for case in sorted(cases):
        root = cases[case]
        ac = load_json(os.path.join(root, "reports", "actual_counts.json"), {}) or {}
        if isinstance(ac, dict):
            for k in ("run_id", "runId"):
                if ac.get(k):
                    run_ids.add(str(ac[k]))
            if ac.get("mode"):
                modes.add(str(ac["mode"]))
        counts = counts_of(ac, case)
        bugs = load_json(os.path.join(root, "library", "bugs.json"), []) or []
        evidence = load_json(os.path.join(root, "library", "evidence.json"), []) or []
        filters = load_jsonl(os.path.join(root, "process", "filter_results.jsonl"))
        records = len({r.get("source_key") for r in filters if r.get("source_key")})

        MISSING = object()
        # V0.1.9.1（REG-034）：显式 null（未知）不得回落成确定数字；仅「字段缺省」才回落并标注
        confirmed = counts.get("confirmed_defects", MISSING)
        suspect = counts.get("suspect_defects", MISSING)
        if confirmed is MISSING and isinstance(bugs, list) and bugs:
            confirmed = len([b for b in bugs if b.get("category") == "defect"
                             and not (b.get("merge") or {}).get("merged_into")])
        elif confirmed is None:
            anomalies.append("%s：confirmed_defects 声明为未知（null），不回落为确定数" % case)
        if suspect is MISSING and isinstance(bugs, list) and bugs:
            suspect = len([b for b in bugs if b.get("category") == "suspect"])
        elif suspect is None:
            anomalies.append("%s：suspect_defects 声明为未知（null/undetermined），不回落为确定数" % case)
        if confirmed is MISSING:
            confirmed = None
        if suspect is MISSING:
            suspect = None
        ev_items = counts.get("evidence_items", MISSING)
        if ev_items is MISSING and isinstance(evidence, list):
            ev_items = len(evidence)
        if ev_items is MISSING:
            ev_items = None
        occ = counts.get("independent_occurrences")
        if occ is None and "independent_occurrences" in counts:
            anomalies.append("%s：independent_occurrences 声明为未知（null，事件去重待复核），保留空值" % case)
        rec = counts.get("recurrence_events")
        fix = counts.get("fix_actions")
        fix_note = counts.get("fix_actions_note")
        fail, warn = per_case.get(case, (None, None))

        if not counts:
            anomalies.append("%s：缺少可解析的 reports/actual_counts.json（计数列不可采信）" % case)
        if fix is None and not fix_note:
            anomalies.append("%s：fix_actions=null 但无 fix_actions_note" % case)
        if fail is None and warn is None:
            anomalies.append("%s：无校验报告（fail/warn 未判定）" % case)
        elif (fail or 0) > 0:
            anomalies.append("%s：校验 FAIL=%s，结论不可采信（先修输出）" % (case, fail))

        rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            case, records if records else DASH, num(confirmed), num(suspect), num(ev_items),
            num(occ), num(rec), num(fix), num(fail), num(warn)))

        for key, val in (("records", records), ("confirmed", confirmed), ("suspect", suspect),
                         ("evidence", ev_items), ("occurrences", occ), ("recurrence", rec),
                         ("fix", fix), ("fail", fail), ("warn", warn)):
            if isinstance(val, int):
                total[key] += val
                if key != "records":
                    numeric_any = True
            elif val is None or val == "undetermined_until_evidence":
                if key not in ("records",):
                    unknown.setdefault(key, []).append(case)

    # V0.1.9.1（REG-036）：运行级（case="*"）FAIL 与覆盖范围不一致必须披露，不得被案例级合计吞掉
    run_info = per_case.get(INDEX_SCOPE)
    run_fail_total = 0
    if isinstance(run_info, dict):
        run_fail_total = run_info.get("run_fail") or 0
        if run_fail_total:
            total["fail"] += run_fail_total
            anomalies.append("运行级校验存在 %d 条 FAIL（case=*：%s）；不得以案例级合计为 0 判通过" % (
                run_fail_total, "、".join(run_info.get("run_fail_codes") or []) or "见 validate-all.json"))
        if run_info.get("coverage_mismatch"):
            anomalies.append("validate-all.json 覆盖范围与本轮案例不一致（expected=%s；covered=%s），"
                             "聚合不可作为唯一依据，已回退案例级口径" % (
                                 run_info.get("expected"), run_info.get("covered")))

    run_id = sorted(run_ids)[0] if run_ids else os.path.basename(os.path.normpath(run_dir))
    now = datetime.now(CST).isoformat(timespec="seconds")

    lines = []
    lines.append("# 运行汇总 · %s" % run_id)
    lines.append("")
    lines.append("> 生成方式：`python3 -I scripts/bc_run_summary.py --run-dir <运行根>`（V0.1.7 只读派生视图）")
    lines.append("> 生成时间：%s；案例数：%d；模式：%s" % (now, len(cases), "、".join(sorted(modes)) if modes else DASH))
    lines.append("> 口径：数字取自各案例 `reports/actual_counts.json`；**声明为 null/未知的值保留为空（—），"
                 "不回落成确定数字**，仅「字段缺省」才回落实际记录并标注；"
                 "校验列取自 `reports/validate-report.json` 或运行级 `validate-all.json`。")
    lines.append("> 注意：本视图存在与数字一致**不等于**案例通过；结论以各案例 `actual_counts` + 校验报告为准。")
    lines.append("")
    lines.append("## 一、案例总表")
    lines.append("")
    lines.append("| 案例 | 输入记录 | 确认缺陷 | 疑似缺陷 | 证据 | 独立发生 | 复发 | fix_actions | 校验 FAIL | 校验 WARN |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    lines.extend(rows if rows else ["| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % ((DASH,) * 10)])
    lines.append("| **合计** | %d | %s | %s | %s | %s | %s | %s | %d | %d |" % (
        total["records"], total["confirmed"], total["suspect"], total["evidence"],
        total["occurrences"], total["recurrence"], total["fix"], total["fail"], total["warn"]))
    lines.append("")
    lines.append("- 合计列对 `null`/未知值不计入（不把未知当 0）；`—` 表示该案例取不到对应值。")
    if unknown:
        scope = "；".join("%s：%d 个案例（%s）" % (k, len(v), "、".join(sorted(v)))
                         for k, v in sorted(unknown.items()))
        lines.append("- **未知值汇总范围**：%s；这些值未计入合计，也不代表 0，需在交付说明中披露。" % scope)
    else:
        lines.append("- **未知值汇总范围**：本轮各案例未声明未知统计值（null/undetermined_until_evidence）。")
    lines.append("- 口径提示：总表「校验 FAIL」已计入案例级 FAIL%s；总表「校验 WARN」仅累计案例级告警，"
                 "与下方「WARN 聚类」（含索引/运行级告警，只计一次）口径不同，两数可能不相等。" % (
                     "与运行级（case=*）FAIL" if run_fail_total else ""))
    lines.append("")
    lines.append("## 二、WARN 聚类")
    lines.append("")
    lines.append("> 统计口径：%s（来源：%s）。索引/运行级告警只计一次，案例级告警逐案例保留；不按校验码简单去重。" % (warn_scope, warn_source))
    lines.append("")
    if warn_codes:
        lines.append("| 校验码 | 条数 |")
        lines.append("|---|---|")
        for code in sorted(warn_codes):
            lines.append("| %s | %d |" % (code, warn_codes[code]))
        lines.append("")
        lines.append("- WARN 说明输入或口径不完整，不等于 FAIL；不得为消除 WARN 而补造证据。")
        lines.append("- WARN 合计：%d 条（按上述作用域口径，不重复累计）。" % sum(warn_codes.values()))
    else:
        lines.append("无 WARN（或未提供可解析的校验报告，见「口径异常」）。")
    lines.append("")
    lines.append("## 三、口径异常")
    lines.append("")
    if anomalies:
        for a in anomalies:
            lines.append("- %s" % a)
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 四、视图自检")
    lines.append("")
    lines.append("- 行数：%d（案例目录 %d 个）%s" % (len(rows), len(cases), "，一致" if len(rows) == len(cases) else "，**不一致**"))
    lines.append("- 只读校验：本文件不写回 `actual_counts.json` / `library/`，不新增契约字段。")
    lines.append("")

    out_abs = os.path.abspath(out_path)
    # V0.1.9.3（REG-033-b 同类入口排查）：目标本身是符号链接（含悬空链接）拒绝写入，
    # 避免通过链接把汇总写到本轮输出之外。
    if os.path.islink(out_abs):
        raise ValueError("输出路径是符号链接（可能越界写入，拒绝执行）：%s" % out_abs)
    if os.path.exists(out_abs) and not os.path.isfile(out_abs):
        raise ValueError("输出路径不是普通文件（拒绝执行）：%s" % out_abs)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return {"ok": len(rows) == len(cases), "cases": len(cases), "out": out_path,
            "run_id": run_id, "warn_codes": warn_codes, "anomalies": len(anomalies)}


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 跨案例汇总视图（V0.1.7）")
    ap.add_argument("--run-dir", required=True, help="本轮运行根目录（含各案例目录）")
    ap.add_argument("--out", default=None, help="输出路径，默认 <run-dir>/reports/run-summary.md")
    ap.add_argument("--qc-file", help="质量自检报告（可选）：核对 QC-42 等自检项是否逐案例覆盖")
    ap.add_argument("--qc-id", action="append", default=None, help="需要覆盖的自检项编号，可重复（默认 QC-42）")
    args = ap.parse_args()
    run_dir = os.path.abspath(args.run_dir)
    if not os.path.isdir(run_dir):
        print(json.dumps({"ok": False, "error": "run-dir 不存在: %s" % run_dir}, ensure_ascii=False))
        return 1
    out = args.out or os.path.join(run_dir, "reports", "run-summary.md")
    try:
        res = build(run_dir, out)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1
    if args.qc_file:
        cases = sorted(discover_cases(run_dir))
        try:
            with open(args.qc_file, encoding="utf-8") as f:
                text = f.read()
        except Exception as e:
            print(json.dumps({"ok": False, "error": "qc-file 读取失败: %s" % e}, ensure_ascii=False))
            return 1
        qc = check_qc_coverage(text, cases, tuple(args.qc_id or ["QC-42"]))
        res["qc_coverage"] = qc
        res["ok"] = res["ok"] and qc["ok"]
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
