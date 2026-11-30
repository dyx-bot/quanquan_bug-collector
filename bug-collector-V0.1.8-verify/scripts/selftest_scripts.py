#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest_scripts.py — 校验脚本、组装器与汇总视图自测（V0.1.8）

clean / offline-clean 必须 0 FAIL；defective / offline-defective 必须命中指定缺陷码；
bc_run_summary.py 必须在 offline-clean 上生成行数与案例数一致、且不写回案例文件的视图。
"""
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable or "python3"


def run(cmd):
    p = subprocess.run([PY, "-I"] + cmd, cwd=BASE, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def codes_of(rep):
    out = {}
    for c in rep["checks"]:
        if c["severity"] == "FAIL":
            out[c["code"]] = out.get(c["code"], 0) + 1
    return out


def warn_codes_of(rep):
    out = {}
    for c in rep["checks"]:
        if c["severity"] == "WARN":
            out[c["code"]] = out.get(c["code"], 0) + 1
    return out


def main():
    out = {}
    rc, so, se = run(["scripts/bc_validate.py", "--index", "fixtures/index", "--runs-root", "fixtures/clean",
                      "--out", "verify/clean-report.json"])
    clean_rep = json.load(open(os.path.join(BASE, "verify", "clean-report.json"), encoding="utf-8"))
    out["clean"] = {"exit": rc, "stdout": so, "stderr": se, "report": clean_rep["summary"]}

    rc2, so2, se2 = run(["scripts/bc_validate.py", "--index", "fixtures/index", "--runs-root", "fixtures/defective",
                         "--out", "verify/defective-report.json"])
    rep = json.load(open(os.path.join(BASE, "verify", "defective-report.json"), encoding="utf-8"))
    out["defective"] = {"exit": rc2, "stdout": so2, "stderr": se2, "report": rep["summary"]}

    rc3, so3, se3 = run(["scripts/bc_validate.py", "--index", "fixtures/offline-index", "--runs-root",
                         "fixtures/offline-clean", "--out", "verify/offline-clean-report.json"])
    off_clean = json.load(open(os.path.join(BASE, "verify", "offline-clean-report.json"), encoding="utf-8"))
    out["offline_clean"] = {"exit": rc3, "stdout": so3, "stderr": se3, "report": off_clean["summary"]}

    rc4, so4, se4 = run(["scripts/bc_validate.py", "--index", "fixtures/offline-index", "--runs-root",
                         "fixtures/offline-defective", "--out", "verify/offline-defective-report.json"])
    off_def = json.load(open(os.path.join(BASE, "verify", "offline-defective-report.json"), encoding="utf-8"))
    out["offline_defective"] = {"exit": rc4, "stdout": so4, "stderr": se4, "report": off_def["summary"]}

    codes = codes_of(rep)
    off_codes = codes_of(off_def)
    off_warns = warn_codes_of(off_def)
    clean_warns = warn_codes_of(clean_rep)
    off_clean_warns = warn_codes_of(off_clean)
    expectations = {
        "ID-002": 6,       # DEF-001 六条消息身份被补造
        "TIME-001": 1,     # DEF-002 时间错误
        "ISO-003": 1,      # DEF-003 事实挂错证据
        "ISO-002": 1,      # DEF-003 跨案例上下文污染
        "OCC-001": 1,      # TC-007 虚构 occurrence
        "OCC-008": 1,      # V0.1.8：虚构 occurrence 未回填到 Bug.occurrence_ids
        "CTX-001": 2,      # 非缺陷事件未结构化保留
        "STAT-002": 6,     # actual_counts 与底层记录重算不一致（含事件计数）
    }
    off_expectations = {
        "ZEN-001": 1,      # 禅道快照缺 status
        "ZEN-002": 1,      # snapshot_at 用 collected_at 顶替
        "ZEN-003": 1,      # 禅道 bug_id 补造
        "OFF-001": 2,      # 临时键前缀不合规
        "OFF-002": 1,      # 跨案例临时键重复
        "OFF-003": 1,      # 正式形态编号
        "MRV-001": 1,      # 未核实 MR 引用无留痕
        "FIX-001": 1,      # 有修复证据却写 fix_actions=0
        "STAT-008": 1,     # coverage 缺要素
    }
    # V0.1.7 汇总视图：生成 + 行数 + 只读（不改 actual_counts）
    off_root = os.path.join(BASE, "fixtures", "offline-clean")
    ac_path = os.path.join(off_root, "TC-OFF", "reports", "actual_counts.json")
    before = open(ac_path, "rb").read()
    summary_out = os.path.join(BASE, "verify", "offline-clean-run-summary.md")
    rc5, so5, se5 = run(["scripts/bc_run_summary.py", "--run-dir", "fixtures/offline-clean",
                         "--out", summary_out])
    after = open(ac_path, "rb").read()
    case_dirs = [n for n in os.listdir(off_root) if os.path.isdir(os.path.join(off_root, n))]
    summary_text = open(summary_out, encoding="utf-8").read() if os.path.exists(summary_out) else ""
    summary_rows = len([l for l in summary_text.split("\n") if l.startswith("| TC-")])
    out["run_summary"] = {"exit": rc5, "stdout": so5, "stderr": se5,
                          "cases": len(case_dirs), "rows": summary_rows,
                          "readonly": before == after}

    # V0.1.8：脚本级单元测试（含 REG-011/021/022 正反例）
    rc6, so6, se6 = run(["-m", "unittest", "discover", "-s", "tests", "-v"])
    unit_tail = "\n".join((so6 + "\n" + se6).split("\n")[-12:])
    out["unit_tests"] = {"exit": rc6, "tail": unit_tail}
    checks = []
    checks.append({"name": "run_summary_exit_zero", "pass": rc5 == 0})
    checks.append({"name": "run_summary_rows_equal_cases",
                   "pass": summary_rows == len(case_dirs), "rows": summary_rows, "cases": len(case_dirs)})
    checks.append({"name": "run_summary_readonly", "pass": before == after})
    checks.append({"name": "unit_tests_exit_zero", "pass": rc6 == 0})
    checks.append({"name": "clean_exit_zero", "pass": rc == 0})
    checks.append({"name": "offline_clean_exit_zero", "pass": rc3 == 0})
    checks.append({"name": "defective_exit_two", "pass": rc2 == 2})
    checks.append({"name": "offline_defective_exit_two", "pass": rc4 == 2})
    for code, min_count in expectations.items():
        got = codes.get(code, 0)
        checks.append({"name": "defective_%s>=%d" % (code, min_count), "pass": got >= min_count, "got": got})
    for code, min_count in off_expectations.items():
        got = off_codes.get(code, 0)
        checks.append({"name": "offline_defective_%s>=%d" % (code, min_count), "pass": got >= min_count, "got": got})
    # V0.1.7：ATT 为 WARN 级；缺陷夹具必须命中，正确夹具不得误报
    for code in ("ATT-001", "ATT-002"):
        checks.append({"name": "offline_defective_%s>=1" % code, "pass": off_warns.get(code, 0) >= 1,
                       "got": off_warns.get(code, 0)})
        checks.append({"name": "clean_no_%s" % code, "pass": clean_warns.get(code, 0) == 0,
                       "got": clean_warns.get(code, 0)})
        checks.append({"name": "offline_clean_no_%s" % code, "pass": off_clean_warns.get(code, 0) == 0,
                       "got": off_clean_warns.get(code, 0)})
    out["codes"] = codes
    out["offline_codes"] = off_codes
    out["offline_warn_codes"] = off_warns
    out["checks"] = checks
    out["ok"] = all(c["pass"] for c in checks)
    with open(os.path.join(BASE, "verify", "selftest.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps({"ok": out["ok"], "clean_exit": rc, "offline_clean_exit": rc3,
                      "defective_exit": rc2, "offline_defective_exit": rc4,
                      "unit_tests_exit": rc6,
                      "codes": codes, "offline_codes": off_codes}, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
