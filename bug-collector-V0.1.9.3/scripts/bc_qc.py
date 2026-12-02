#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_qc.py — Bug Collector 质量自检文件的严格解析与覆盖校验（V0.1.9.3，REG-037）

本模块只做确定性解析与核对，不判断业务语义。供以下入口共用：
  * scripts/bc_delivery_gate.py  正式交付闸门（主入口）
  * scripts/bc_run_summary.py    --qc-file 兼容入口

严格口径（REG-037-a/b/c）：
  1. 每个案例、每个适用检查项必须有一条**精确匹配**的记录；案例 ID 与检查项 ID 均按
     单元格整体匹配，不做子字符串匹配（TC-1 不能代表 TC-10，QC-42 不能代表 QC-420）。
  2. 同一 (案例, 检查项) 出现多条记录一律判失败，避免后一条 PASS 掩盖前一条 FAIL。
  3. 只有 PASS 能通过；FAIL、PENDING、缺失、无理由 N/A 均不得通过正式交付闸门。
  4. N/A 必须在「发现的问题或限制」/「修正/复查结果」/「检查依据」中给出非占位理由。
  5. 运行级 `*` 记录不能代替逐案例覆盖。

支持两种 QC 文件：
  A. Markdown 表（推荐），表头至少包含「案例」「检查 ID/检查项」「结论/结果」三列：
     | 案例 | 检查 ID | 结论 | 检查依据/范围 | 发现的问题或限制 | 修正/复查结果 |
     |---|---|---|---|---|---|
     | CASE-A | QC-42 | PASS | validate-report.json | - | - |
  B. JSON（便于机器生成）：
     {"cases": {"CASE-A": {"QC-42": {"result": "PASS", "reason": "..."}}}}
     或 {"records": [{"case": "...", "item": "QC-42", "result": "PASS", "reason": "..."}]}

只依赖 Python 标准库。
"""
import json
import os
import re

QC_RESULTS = ("PASS", "FAIL", "PENDING", "N/A")
QC_ID_RE = re.compile(r"^QC-\d{1,3}$")
CHECKLIST_ITEM_RE = re.compile(r"^\|\s*(QC-\d{1,3})\s*\|", re.M)

CASE_HEADERS = {"案例", "case", "case_id", "caseid", "案例id", "案例编号"}
ITEM_HEADERS = {"检查 id", "检查id", "检查项", "检查项id", "检查编号", "qc", "qc id", "qcid"}
RESULT_HEADERS = {"结论", "结果", "result", "verdict", "判定"}
BASIS_HEADERS = {"检查依据/范围", "检查依据", "依据/范围", "依据", "basis", "scope"}
ISSUE_HEADERS = {"发现的问题或限制", "问题或限制", "问题", "限制", "说明", "issue", "reason"}
FIX_HEADERS = {"修正/复查结果", "修正结果", "复查结果", "修正/复查", "fix", "recheck"}

PLACEHOLDERS = {"", "-", "—", "无", "n/a", "na", "none", "null", "nil", "未提供", "不适用"}


def _clean_cell(cell):
    s = (cell or "").strip()
    s = s.replace("**", "").replace("`", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _header_key(cell):
    return _clean_cell(cell).lower()


def _find_col(headers, names):
    for i, h in enumerate(headers):
        if h in names:
            return i
    return None


def _split_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c for c in s.split("|")]


def _is_separator(cells):
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", _clean_cell(c)) for c in cells)


def _norm_item(cell):
    item = _clean_cell(cell).upper()
    item = item.replace(" ", "")
    return item


def _reason_text(row):
    # N/A 理由只认「发现的问题或限制」「修正/复查结果」；「检查依据/范围」是检查范围，不是理由。
    parts = [row.get("issue") or "", row.get("fix") or ""]
    text = " ".join(p.strip() for p in parts if p and p.strip())
    return text.strip()


def _has_reason(row):
    text = _reason_text(row)
    if not text:
        return False
    if text.lower() in PLACEHOLDERS:
        return False
    # 只有占位词/标点/单个符号不算理由
    if len(re.sub(r"[\s\-—_.。;；,，/]+", "", text)) < 2:
        return False
    return True


def _row(case, item, result, basis="", issue="", fix="", source="", line=0):
    return {"case": _clean_cell(case), "item": _norm_item(item),
            "result": _clean_cell(result).upper(), "basis": _clean_cell(basis),
            "issue": _clean_cell(issue), "fix": _clean_cell(fix),
            "source": source, "line": line}


def parse_markdown(text, source="<qc>"):
    rows, errors = [], []
    lines = (text or "").splitlines()
    found_table = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip().startswith("|"):
            i += 1
            continue
        headers = [_header_key(c) for c in _split_row(line)]
        c_case = _find_col(headers, CASE_HEADERS)
        c_item = _find_col(headers, ITEM_HEADERS)
        c_result = _find_col(headers, RESULT_HEADERS)
        if c_case is None or c_item is None or c_result is None:
            i += 1
            continue
        found_table = True
        c_basis = _find_col(headers, BASIS_HEADERS)
        c_issue = _find_col(headers, ISSUE_HEADERS)
        c_fix = _find_col(headers, FIX_HEADERS)
        i += 1
        while i < len(lines) and lines[i].strip().startswith("|"):
            cells = _split_row(lines[i])
            if _is_separator(cells):
                i += 1
                continue
            need = max(c_case, c_item, c_result) + 1
            if len(cells) < need:
                errors.append({"code": "QC-FORMAT", "message": "QC 表行列数不足，无法解析",
                               "detail": {"source": source, "line": i + 1, "cells": cells}})
                i += 1
                continue
            def cell(idx):
                return cells[idx] if idx is not None and idx < len(cells) else ""
            row = _row(cell(c_case), cell(c_item), cell(c_result),
                       cell(c_basis), cell(c_issue), cell(c_fix), source, i + 1)
            if not row["case"]:
                errors.append({"code": "QC-FORMAT", "message": "QC 行缺少案例 ID",
                               "detail": {"source": source, "line": i + 1}})
            elif not row["item"] or not QC_ID_RE.match(row["item"]):
                errors.append({"code": "QC-FORMAT", "message": "检查项 ID 必须是完整的 QC-<数字>，不接受子串或附加文字",
                               "detail": {"source": source, "line": i + 1, "item": row["item"]}})
            elif row["result"] not in QC_RESULTS:
                errors.append({"code": "QC-FORMAT", "message": "结论必须是 PASS/FAIL/PENDING/N/A 之一",
                               "detail": {"source": source, "line": i + 1, "result": row["result"]}})
            else:
                rows.append(row)
            i += 1
        continue
    if not found_table:
        # 兼容历史写法：无表头的「| 案例 | QC-xx | 结论 |」逐行记录。仍然要求案例与检查项
        # 单元格整体匹配；不因为缺少表头就放宽为子串匹配。
        for i, line in enumerate(lines):
            if not line.strip().startswith("|"):
                continue
            cells = [_clean_cell(c) for c in _split_row(line)]
            if len(cells) < 3 or _is_separator(cells):
                continue
            item = _norm_item(cells[1])
            if not QC_ID_RE.match(item):
                continue
            row = _row(cells[0], item, cells[2], source=source, line=i + 1)
            if not row["case"]:
                errors.append({"code": "QC-FORMAT", "message": "QC 行缺少案例 ID",
                               "detail": {"source": source, "line": i + 1}})
            elif row["result"] not in QC_RESULTS:
                errors.append({"code": "QC-FORMAT", "message": "结论必须是 PASS/FAIL/PENDING/N/A 之一",
                               "detail": {"source": source, "line": i + 1, "result": row["result"]}})
            else:
                rows.append(row)
                found_table = True
    if not found_table:
        errors.append({"code": "QC-FORMAT",
                       "message": "未找到包含「案例 / 检查 ID(检查项) / 结论(结果)」三列的 Markdown 表",
                       "detail": {"source": source}})
    return {"rows": rows, "errors": errors, "format": "markdown"}


def parse_json_qc(text, source="<qc>"):
    rows, errors = [], []
    try:
        data = json.loads(text)
    except Exception as e:
        return {"rows": [], "errors": [{"code": "QC-FORMAT", "message": "QC JSON 解析失败: %s" % e,
                                        "detail": {"source": source}}], "format": "json"}
    records = []
    if isinstance(data, dict) and isinstance(data.get("records"), list):
        records = data["records"]
    elif isinstance(data, dict) and isinstance(data.get("cases"), dict):
        for case, items in data["cases"].items():
            if not isinstance(items, dict):
                errors.append({"code": "QC-FORMAT", "message": "cases.<case> 必须是对象",
                               "detail": {"source": source, "case": case}})
                continue
            for item, val in items.items():
                rec = {"case": case, "item": item}
                if isinstance(val, dict):
                    rec.update(val)
                else:
                    rec["result"] = val
                records.append(rec)
    else:
        errors.append({"code": "QC-FORMAT",
                       "message": "QC JSON 必须是 {cases:{...}} 或 {records:[...]}",
                       "detail": {"source": source}})
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            errors.append({"code": "QC-FORMAT", "message": "records[%d] 不是对象" % idx,
                           "detail": {"source": source}})
            continue
        case = rec.get("case") or rec.get("case_id") or rec.get("caseId")
        item = rec.get("item") or rec.get("qc") or rec.get("qc_id") or rec.get("check_id")
        result = rec.get("result") or rec.get("conclusion") or rec.get("verdict")
        row = _row(case, item, result,
                   rec.get("basis") or rec.get("scope") or "",
                   rec.get("issue") or rec.get("reason") or rec.get("note") or "",
                   rec.get("fix") or rec.get("recheck") or "",
                   source, idx + 1)
        if not row["case"]:
            errors.append({"code": "QC-FORMAT", "message": "records[%d] 缺少案例 ID" % idx,
                           "detail": {"source": source}})
        elif not row["item"] or not QC_ID_RE.match(row["item"]):
            errors.append({"code": "QC-FORMAT", "message": "records[%d] 检查项 ID 非法" % idx,
                           "detail": {"source": source, "item": row["item"]}})
        elif row["result"] not in QC_RESULTS:
            errors.append({"code": "QC-FORMAT", "message": "records[%d] 结论非法" % idx,
                           "detail": {"source": source, "result": row["result"]}})
        else:
            rows.append(row)
    return {"rows": rows, "errors": errors, "format": "json"}


def parse_qc_text(text, source="<qc>"):
    stripped = (text or "").lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return parse_json_qc(text, source)
    return parse_markdown(text, source)


def parse_qc_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except Exception as e:
        return {"rows": [], "errors": [{"code": "QC-FILE",
                                        "message": "质量自检文件读取失败: %s" % e,
                                        "detail": {"path": path}}], "format": None}
    return parse_qc_text(text, source=path)


def parse_checklist_items(path):
    """从 quality-checklist.md 读取全部 QC-xx 编号（去重、按数字排序）。"""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except Exception as e:
        return None, "适用检查项清单读取失败: %s" % e
    ids = sorted(set(CHECKLIST_ITEM_RE.findall(text)), key=lambda x: int(x.split("-")[1]))
    if not ids:
        return None, "适用检查项清单中没有解析到任何 QC-xx（文件格式可能已变化）"
    return ids, None


def discover_cases(run_dir):
    """发现运行根下的案例目录（与 bc_run_summary / 校验器的目录约定一致）。"""
    def is_case_dir(p):
        return os.path.isdir(p) and (
            os.path.exists(os.path.join(p, "library", "bugs.json"))
            or os.path.exists(os.path.join(p, "reports", "actual_counts.json")))

    cases = {}
    if not os.path.isdir(run_dir):
        return cases
    for name in sorted(os.listdir(run_dir)):
        p = os.path.join(run_dir, name)
        if name in ("reports", "runs", "process", "library") or name.startswith("."):
            continue
        if is_case_dir(p):
            cases[name] = p
    if not cases:
        for name in sorted(os.listdir(run_dir)):
            p = os.path.join(run_dir, name)
            if not os.path.isdir(p):
                continue
            for sub in sorted(os.listdir(p)):
                q = os.path.join(p, sub)
                if is_case_dir(q):
                    cases[sub] = q
    return cases


def check_rows(rows, cases, items, parse_errors=None, max_errors=200):
    """按「实际案例集合 × 适用检查项集合」核对 QC 记录。

    返回 {"ok","errors","error_count","counts","missing","duplicates"}。
    """
    errors = list(parse_errors or [])
    cases = set(cases or [])
    items = list(items or [])
    item_set = set(items)
    seen = {}
    counts = {"rows": len(rows), "pass": 0, "fail": 0, "pending": 0, "na": 0,
              "missing_pairs": 0, "duplicate_pairs": 0}
    for row in rows:
        case, item, result = row.get("case"), row.get("item"), row.get("result")
        if case == "*":
            errors.append({"code": "QC-SCOPE",
                           "message": "运行级记录（案例=*）不能代替逐案例覆盖",
                           "detail": {"item": item, "line": row.get("line")}})
            continue
        if case not in cases:
            errors.append({"code": "QC-UNKNOWN-CASE",
                           "message": "QC 记录引用了本轮不存在的案例（禁止跨案例借用）",
                           "detail": {"case": case, "item": item, "line": row.get("line")}})
            continue
        if item not in item_set:
            errors.append({"code": "QC-UNKNOWN-ITEM",
                           "message": "QC 记录引用了不在适用检查项集合中的检查项",
                           "detail": {"case": case, "item": item, "line": row.get("line")}})
            continue
        seen.setdefault((case, item), []).append(row)
        if result == "PASS":
            counts["pass"] += 1
        elif result == "FAIL":
            counts["fail"] += 1
        elif result == "PENDING":
            counts["pending"] += 1
        elif result == "N/A":
            counts["na"] += 1

    duplicates = []
    for key, group in seen.items():
        if len(group) > 1:
            counts["duplicate_pairs"] += 1
            rows_desc = [{"result": r.get("result"), "line": r.get("line")} for r in group]
            duplicates.append({"case": key[0], "item": key[1], "rows": rows_desc})
            errors.append({"code": "QC-DUP",
                           "message": "同一案例同一检查项出现多条记录（不得用后一条覆盖前一条）",
                           "detail": {"case": key[0], "item": key[1], "rows": rows_desc}})

    missing = []
    for case in sorted(cases):
        miss = [it for it in items if (case, it) not in seen]
        if miss:
            counts["missing_pairs"] += len(miss)
            missing.append({"case": case, "items": miss})
            errors.append({"code": "QC-MISSING",
                           "message": "案例缺少适用检查项自检记录（不得用其他案例或整体 PASS 代替）",
                           "detail": {"case": case, "missing_items": miss}})

    for (case, item), group in sorted(seen.items()):
        if len(group) != 1:
            continue  # 重复已单独报错
        row = group[0]
        result = row.get("result")
        if result == "FAIL":
            errors.append({"code": "QC-FAIL", "message": "自检结论为 FAIL，未解决的失败不得通过正式交付",
                           "detail": {"case": case, "item": item, "issue": row.get("issue"),
                                      "line": row.get("line")}})
        elif result == "PENDING":
            errors.append({"code": "QC-PENDING", "message": "自检结论为 PENDING，不得通过正式交付",
                           "detail": {"case": case, "item": item, "issue": row.get("issue"),
                                      "line": row.get("line")}})
        elif result == "N/A":
            if not _has_reason(row):
                errors.append({"code": "QC-NA-NOREASON",
                               "message": "N/A 必须说明不适用的具体理由（不得只写 -/无/不适用）",
                               "detail": {"case": case, "item": item, "line": row.get("line")}})

    error_count = len(errors)
    shown = errors[:max_errors]
    if error_count > max_errors:
        shown.append({"code": "QC-TRUNCATED",
                      "message": "错误明细超过 %d 条，仅展示前 %d 条" % (max_errors, max_errors),
                      "detail": {"total": error_count}})
    return {"ok": error_count == 0, "errors": shown, "error_count": error_count,
            "counts": counts, "missing": missing, "duplicates": duplicates}
