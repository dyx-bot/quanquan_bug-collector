#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_validate.py — Bug Collector 确定性校验（V0.1.9.2）

V0.1.9.2 定向补强：
  REG-026  事件去重：independent 作为持续阻断条件、顺序无关；显式 event_group_id/same_event 不得绕过
           必要条件（时间/现象报告证据交集/环境版本）；待复核簇不计入已确认合并组（correctness）；
  REG-027  verified_environments 由流转+引用证据派生，支持环境注册表别名归一（load_env_registry）；
  REG-033  输出路径预检覆盖中间目录/目标文件/报告目标的符号链接与越界，写阶段二次核验。
V0.1.9.1 补丁（独立审查 1805 复核后 P0+P1 批次）：
  REG-023  引用身份键与旧 ID 别名分命名空间；对象间身份/别名碰撞按歧义报错（ASM-AMBIG）
  REG-026  事件去重：字符串环境归一；组内两两反证；Agent 判断结构化载体 event_judgement /
           event_group_id；歧义时 independent_occurrences 必须为 null；--timezone 非法报错不静默回退
  REG-032  合法零缺陷案例 bug_ids:[] 通过（仅当本案例确无缺陷时合法）
  REG-033  符号链接越界拒绝；报告路径写前预检；fix_actions 负数 FAIL
  REG-034  suspect_defects / independent_occurrences 允许 undetermined_until_evidence；汇总不把 null 回落为确定数
  REG-035  candidate_snapshot.candidate_id 引用存在性（RV-007）；offline 禁止人工结论（RV-006）
  REG-037  更正链反向 superseded_by→supersedes 同样双向核对（EV-006）
  REG-012/013  附件引用正则支持 @ 前缀与原文内联提取（ATT-001/002 同口径）
  REG-014  仅凭修复/状态类证据生成的 occurrence 判 FAIL（REC-003）
  REG-018  分环境 lifecycle 与末次流转一致性做确定性下限核对（LC-001，WARN 起步）
V0.1.9 新增（问题跟踪清单 20261130）：
  SCOPE-001/002/003  案例范围：预期集合与实际集合核对（空运行/未知案例/缺失/额外一律 FAIL）
  LIB-000            九个必需输出文件齐全；缺失与合法空文件/合法空数组区分
  REC-001/002        事件去重待复核（recurrence_check）：有歧义时必须披露且不得强给确定数
  STAT-009           counts.verified_environments 为必需正式字段，按验证流转派生核对
  STAT-010/KEEP-001  actual_counts.bug_ids/evidence_ids 必须存在、唯一且与案例实际范围相符
  OCC-010            无发生记录的缺陷也必须显式写 occurrence_ids: []
  RV-001~004         人工复核任务结构、引用、人工专属字段保护、规则可确定复核任务缺失
  EV-006             更正链双向一致、存在性、无环
  GATE-001           组装失败（ASSEMBLY_FAILED.json）的产物不得作为有效交付
  时区               compare after normalization to config timezone（--timezone，默认 Asia/Shanghai）
V0.1.8 既有（REG-011/021/022，确定性结构违规一律 FAIL）：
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
  python3 bc_validate.py --index <preprocess_out> --run-dir <case_run> --case-id CASE-A --out r.json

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

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# V0.1.9.3（REG-012/013）：附件引用识别与预处理器共用 bc_attach 单一实现。
from bc_attach import ATTACH_REF_RE, has_attachment_ref_record  # noqa: E402,F401

CST = timezone(timedelta(hours=8))
TZ_NAME = "Asia/Shanghai"
_TZ = CST
VERSION = "V0.1.9.3"

# 九个必需输出文件（REG-024：区分「文件不存在」与「合法空文件/空数组」）
REQUIRED_FILES = [
    ("process/filter_results.jsonl", "jsonl"),
    ("process/candidates.jsonl", "jsonl"),
    ("process/match_results.json", "json"),
    ("process/context_events.jsonl", "jsonl"),
    ("library/bugs.json", "json"),
    ("library/evidence.json", "json"),
    ("library/occurrences.json", "json"),
    ("library/transitions.jsonl", "jsonl"),
    ("library/review_queue.json", "json"),
    ("reports/actual_counts.json", "json"),
]
GATE_FILE = "ASSEMBLY_FAILED.json"


class TimezoneError(ValueError):
    pass


def set_timezone(name):
    """按项目配置时区归一（REG-026）。

    V0.1.9.1：无效时区必须显式报错，不再静默回退 UTC+8（实际配置必须可追溯）。
    无 zoneinfo/tzdata 的环境只接受固定的默认时区；其余名字一律报错。
    """
    global _TZ, TZ_NAME
    TZ_NAME = name or "Asia/Shanghai"
    try:
        from zoneinfo import ZoneInfo
    except Exception:
        if TZ_NAME not in ("Asia/Shanghai", "Asia/Chongqing"):
            raise TimezoneError("当前环境无 zoneinfo，无法解析时区 %r（仅支持默认 Asia/Shanghai）" % TZ_NAME)
        _TZ = CST
        return _TZ
    try:
        _TZ = ZoneInfo(TZ_NAME)
    except Exception as e:
        raise TimezoneError("无效时区 %r：%s（不得静默回退，请修正项目 timezone 配置）" % (TZ_NAME, e))
    return _TZ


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
    "review_type": {"merge_candidate", "suspect_bug", "field_verify", "recurrence_check", "other"},
    "event_decision": {"same_event", "independent", "undetermined"},
    "decided_by": {"agent", "human"},
}

MR_REF_RE = re.compile(r"(?<![A-Za-z0-9_])!(\d{1,6})(?!\d)|/merge_requests/(\d{1,6})(?!\d)")
# V0.1.9.3：附件引用识别已统一到 scripts/bc_attach.py（ATTACH_REF_RE / has_attachment_ref_record）；
# 本文件不再维护第二套正则，避免预处理与校验口径漂移。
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
        return datetime(int(y), int(mo), int(d), tzinfo=_TZ), "date"
    dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss or 0))
    prec = "seconds" if ss is not None else "minutes"
    if tz in (None, ""):
        dt = dt.replace(tzinfo=_TZ)
    elif tz == "Z":
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        t = tz.replace(":", "")
        sign = 1 if t[0] == "+" else -1
        dt = dt.replace(tzinfo=timezone(timedelta(hours=int(t[1:3]), minutes=int(t[3:5])) * sign))
    return dt.astimezone(_TZ), prec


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


QUALIFYING_ROLES = ("report",)
NON_QUALIFYING_ROLES = ("primary_fix", "related_fix", "status_evidence", "background")


def resolve_main_bug(bug_id, bug_by_id):
    """REG-025：解析 merge.merged_into 得到缺陷主记录。返回 (main_id, error)。

    error: None / ("unknown", id) / ("dangling", target) / ("cycle", id)
    """
    if bug_id not in bug_by_id:
        return None, ("unknown", bug_id)
    seen = []
    cur = bug_id
    while True:
        if cur in seen:
            return None, ("cycle", cur)
        seen.append(cur)
        b = bug_by_id.get(cur)
        if b is None:
            return None, ("dangling", cur)
        nxt = (b.get("merge") or {}).get("merged_into")
        if not nxt:
            return cur, None
        cur = nxt


def _time_relation(a, b):
    """返回 same / same_day / diff / unknown（REG-026：按项目时区归一后比较，保留原始精度语义）。"""
    da, pa = parse_iso(a)
    db, pb = parse_iso(b)
    if da is None or db is None:
        return "unknown"
    if pa == "date" or pb == "date":
        return "same_day" if da.date() == db.date() else "diff"
    return "same" if da == db else "diff"


def _env_of(o):
    """归一 environment：dict 原样；字符串按 canonical_name 处理（REG-026 字符串环境不得被当作空对象）。"""
    if not isinstance(o, dict):
        return {}
    env = o.get("environment")
    if isinstance(env, dict):
        return env
    if isinstance(env, str) and env.strip():
        return {"canonical_name": env.strip()}
    return {}


def _event_judgement(o):
    jd = o.get("event_judgement")
    return jd if isinstance(jd, dict) else {}


def _env_conflict(a, b):
    ea, eb = _env_of(a), _env_of(b)
    env_conflict = bool(ea.get("canonical_name") and eb.get("canonical_name")
                        and ea.get("canonical_name") != eb.get("canonical_name"))
    ver_conflict = bool(ea.get("version") and eb.get("version")
                        and ea.get("version") != eb.get("version"))
    return env_conflict or ver_conflict


def _contradicts(a, b):
    """存在反证：independent_evidence 或环境/版本冲突 —— 不得合并。"""
    return bool(a.get("independent_evidence")) or bool(b.get("independent_evidence")) or _env_conflict(a, b)


def _is_independent(o):
    """Agent 是否将该 occurrence 明确判为独立发生（REG-026-a 的持续阻断条件）。"""
    return _event_judgement(o).get("decision") == "independent"


def _shared_report_evidence(o, member, evidence_by_id, main_id, qualifying):
    """两条 occurrence 之间是否存在现象报告类（role=report）证据交集。"""
    inter = set(o.get("evidence_ids") or []) & set(member.get("evidence_ids") or [])
    return any(role_of_evidence(evidence_by_id, eid, main_id) in qualifying for eid in inter)


def _same_event_necessary(o, members, evidence_by_id, main_id, qualifying):
    """REG-026-b：判定「同一次具体发生」的确定性必要条件。

    返回 (ok, reason)：ok=True 可合并；否则 reason ∈
      independent / contradict / time / no_evidence。
    语义判断（event_group_id / same_event）**不能绕过**本函数——只有必要条件全部满足才允许合并。
    """
    if any(_is_independent(m) for m in members):
        return False, "independent"
    if any(_contradicts(o, m) for m in members):
        return False, "contradict"
    rels = [_time_relation(o.get("observed_at"), m.get("observed_at")) for m in members]
    if any(r == "diff" for r in rels):
        return False, "time"
    if not any(_shared_report_evidence(o, m, evidence_by_id, main_id, qualifying) for m in members):
        return False, "no_evidence"
    return True, ""


def dedupe_occurrences(occs, evidence_by_id, bug_by_id=None, qualifying_roles=None):
    """按 recurrence-rules §3.8（唯一权威定义）聚合与事件去重。返回结构化结果：

    {"kept": [...], "merged_groups": [[occurrence_id...]], "pending": [...], "main_map": {...},
     "errors": [...]}

    V0.1.9.2（REG-026 定向补强）：
    - 先按主记录聚合（merge.merged_into），再在同主记录内判「同一次具体发生」；
    - 处理顺序按 (observed_at, occurrence_id) 确定性排序，**合并结果不依赖输入记录顺序**（REG-026-a）；
    - `decision=independent` 是**持续有效**的阻断条件：独立的 occurrence 永不与他人合并，
      且含独立成员的簇不再吸收后续记录（修复「O1 独立在前、O2 被错误并入」）；
    - 显式 `event_group_id` / `same_event` **不得绕过必要条件**（时间兼容 + 现象报告类证据交集 +
      无环境/版本/独立反证）；显式判断与必要条件冲突时进 recurrence_check，不静默合并（REG-026-b）；
    - **待复核簇与已确认合并组严格互斥**：待复核簇不得同时计入 merged_groups，
      避免 coverage.event_dedupe.confirmed_merged 虚增（REG-026-c）；
    - 同时间/同日但无可判定交集且无硬反证 → recurrence_check（pending），不强给确定统计；
    - 原始 occurrence 记录一律保留，本函数不修改任何输入对象。
    """
    qualifying = set(qualifying_roles or QUALIFYING_ROLES)
    valid = [o for o in occs if o.get("kind") in ENUMS["occurrence_kind"]]
    bug_by_id = bug_by_id or {}
    main_map = {}
    errors = []
    by_main = {}
    for o in valid:
        bid = o.get("bug_id")
        main, err = resolve_main_bug(bid, bug_by_id) if bug_by_id else (bid, None)
        if err:
            errors.append({"occurrence_id": o.get("occurrence_id"), "bug_id": bid, "error": err[0], "detail": err[1]})
            main = bid
        main_map[o.get("occurrence_id")] = main
        by_main.setdefault(main, []).append(o)

    kept = []
    merged_groups = []
    pending = []
    for main_id, group in by_main.items():
        clusters = []  # {"members": [o...], "pending": bool, "reason": str|None}
        # 确定性顺序：先 observed_at 再 occurrence_id，保证合并与输入顺序无关（REG-026-a）
        ordered = sorted(group, key=lambda x: (str(x.get("observed_at") or ""),
                                               str(x.get("occurrence_id") or "")))
        for o in ordered:
            jd = _event_judgement(o)
            decision = jd.get("decision")
            gid = o.get("event_group_id")
            if decision == "independent":
                # Agent 明确判为独立发生：独立成簇，永不与其他合并（持续阻断条件）
                clusters.append({"members": [o], "pending": False, "reason": None})
                continue
            if decision == "undetermined":
                # Agent 无法判定：进 recurrence_check，不合并、不硬判
                clusters.append({"members": [o], "pending": True,
                                 "reason": "Agent 判定事件独立性为 undetermined（需人工复核）"})
                continue
            placed = False
            for cl in clusters:
                if cl["pending"]:
                    continue  # 待复核簇不再吸收记录，避免把歧义当确定合并（REG-026-c）
                members = cl["members"]
                if any(_is_independent(m) for m in members):
                    continue  # 含明确独立成员的簇不得被后续记录合并（REG-026-a）
                explicit_same = (bool(gid) and any(m.get("event_group_id") == gid for m in members)) \
                    or decision == "same_event"
                ok, reason = _same_event_necessary(o, members, evidence_by_id, main_id, qualifying)
                if explicit_same:
                    if ok:
                        members.append(o)
                        placed = True
                        break
                    if reason in ("independent", "contradict"):
                        continue  # 硬反证：拒绝合并，尝试其他簇/新建
                    # 显式同事件/同组判断与必要条件（时间/证据交集）冲突 → recurrence_check，不得静默合并
                    cl["pending"] = True
                    cl["reason"] = ("显式同事件/同组判断与必要条件冲突（%s），"
                                    "进 recurrence_check 待人工复核" % reason)
                    members.append(o)
                    placed = True
                    break
                if ok:
                    # 无显式判断：时间兼容 + 现象报告类证据交集才合并
                    members.append(o)
                    placed = True
                    break
                rels = [_time_relation(o.get("observed_at"), m.get("observed_at")) for m in members]
                if reason not in ("independent", "contradict") and \
                        any(r in ("same", "same_day") for r in rels):
                    # 同时间/同日但无现象报告类证据交集 → recurrence_check，不静默合并
                    cl["pending"] = True
                    cl["reason"] = ("时间相同或同日但缺少现象报告类（role=report）证据交集，"
                                    "无法确定是否同一次发生")
                    members.append(o)
                    placed = True
                    break
            if not placed:
                clusters.append({"members": [o], "pending": False, "reason": None})
        for cl in clusters:
            members = cl["members"]
            kept.append(members[0])
            if cl["pending"]:
                # 待复核：单独披露，**不**计入已确认合并组（REG-026-c）
                pending.append({
                    "bug_id": main_id,
                    "occurrence_ids": [m.get("occurrence_id") for m in members],
                    "reason": cl.get("reason"),
                })
            elif len(members) > 1:
                merged_groups.append([m.get("occurrence_id") for m in members])
    return {"kept": kept, "merged_groups": merged_groups, "pending": pending,
            "main_map": main_map, "errors": errors,
            "raw": len(valid), "deduped": len(kept)}


def _norm_env_name(name, env_registry):
    """REG-027：按项目环境注册表归一环境名（canonical_name 精确→别名→无法归一返回 None）。"""
    if name is None:
        return None
    name = str(name).strip()
    if not name:
        return None
    if not env_registry:
        # 未提供注册表时沿用既有口径：原样保留（保持对旧调用方/测试的兼容）
        return name
    envs = env_registry.get("environments") or []
    for e in envs:
        if e.get("canonical_name") == name:
            return name
    for e in envs:
        if name in (e.get("aliases") or []):
            return e.get("canonical_name")
    return None


def _env_name_from(obj):
    """从 transition.environment / evidence.environment 取候选环境名。

    dict 依次取 canonical_name / name / raw_text（schema 兼容），str 取原文；
    没有可识别名称返回 None。调用方再做注册表归一。
    """
    if isinstance(obj, dict):
        for key in ("canonical_name", "name", "raw_text"):
            n = obj.get(key)
            if n is not None and str(n).strip():
                return str(n).strip()
        return None
    if isinstance(obj, str) and obj.strip():
        return obj.strip()
    return None


def _verification_env_sources(transition, evidence_by_id):
    """收集单条验证流转的候选环境来源：流转自身 + 其引用证据（保持来源可追溯）。"""
    sources = []
    name = _env_name_from(transition.get("environment"))
    if name:
        sources.append({"source": "transition", "name": name})
    for eid in transition.get("evidence_ids") or []:
        ev = evidence_by_id.get(eid) or {}
        cand = _env_name_from(ev.get("environment"))
        if cand:
            sources.append({"source": "evidence:%s" % eid, "name": cand})
    return sources


def _resolve_verification_env(transition, evidence_by_id, env_registry=None):
    """REG-027/035（V0.1.9.3）：统一「确定 / 冲突 / 未知」三态解析验证环境。

    返回 (status, value, sources)：
      status = resolved   唯一可归一环境，value 为该 canonical_name；
      status = conflict   多个来源归一后指向不同环境，value=None；
      status = unknown    没有环境信息、或存在无法归一的名称、或来源不足，value=None。
    只有 resolved 才能计入 verified_environments；conflict/unknown 必须由 RV-004 复核，
    不得把某一来源（流转或证据）单方面当作已验证环境。
    """
    sources = _verification_env_sources(transition, evidence_by_id)
    for s in sources:
        s["normalized"] = _norm_env_name(s["name"], env_registry)
    names = [s["name"] for s in sources]
    if not names:
        return "unknown", None, sources
    if not env_registry:
        # 无注册表：保持既有「原样保留」口径，取流转优先的第一个名称（不猜、不合并）。
        return "resolved", names[0], sources
    resolved = sorted({s["normalized"] for s in sources if s["normalized"]})
    unresolved = sorted({s["name"] for s in sources if not s["normalized"]})
    if len(resolved) > 1:
        return "conflict", None, sources
    if len(resolved) == 1 and not unresolved:
        return "resolved", resolved[0], sources
    # 有未归一名称（即使另有唯一可归一值）或完全没有可归一值：都按未知处理，交人工核实。
    return "unknown", None, sources


def _derive_verified_env_detail(transitions, evidence_by_id, env_registry=None):
    """返回 (verified_environments, issues)。issues 记录每条冲突/未知验证流转及来源。"""
    verified = set()
    issues = []
    evidence_by_id = evidence_by_id or {}
    for t in transitions:
        if t.get("field") != "lifecycle" or t.get("to") not in ("verified_fixed", "closed"):
            continue
        status, value, sources = _resolve_verification_env(t, evidence_by_id, env_registry)
        if status == "resolved":
            verified.add(value)
        else:
            issues.append({
                "transition_id": t.get("transition_id"),
                "bug_id": t.get("bug_id"),
                "status": status,
                "sources": sources,
                "resolved_values": sorted({s["normalized"] for s in sources if s.get("normalized")}),
                "unresolved_names": sorted({s["name"] for s in sources if not s.get("normalized")}),
            })
    return sorted(verified), issues


def _derive_verified_environments(transitions, evidence_by_id, env_registry=None):
    """REG-027：从合规验证流转及其引用证据派生已验证环境集合（仅 resolved 三态）。"""
    return _derive_verified_env_detail(transitions, evidence_by_id, env_registry)[0]


def load_env_registry(default_path=None, project_path=None):
    """REG-027：读取默认/项目配置中的 environment_registry（按 canonical_name 合并）。

    返回 None 表示没有可用的环境注册表（调用方据此保持原有「原样保留」口径）。
    """
    registry = {"environments": []}
    seen = set()

    def _merge(path):
        if not path or not os.path.exists(path):
            return
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            return
        er = d.get("environment_registry")
        if not isinstance(er, dict):
            er = (d.get("recurrence") or {}).get("environment_registry")
        if not isinstance(er, dict):
            return
        for e in er.get("environments") or []:
            if isinstance(e, dict) and e.get("canonical_name") and e["canonical_name"] not in seen:
                seen.add(e["canonical_name"])
                registry["environments"].append(e)

    _merge(default_path)
    _merge(project_path)
    return registry if registry["environments"] else None


def compute_counts(bugs, evidence, occurrences, transitions, context_events, evidence_by_id=None,
                   bug_ids=None, evidence_ids=None, env_registry=None):
    """13 项案例计数（确定性复算）。返回 (counts, missing_bug_ids, missing_evidence_ids, dedupe)。

    V0.1.9：先按缺陷主记录聚合（REG-025），再按 §3.8 事件去重（REG-026）。
    V0.1.9.2：verified_environments 由流转及其引用证据派生，并可按环境注册表别名归一（REG-027）。
    counts 中的 `_` 前缀键为内部派生信息，不写入正式契约字段。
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
    dedupe = dedupe_occurrences(occurrences, evidence_by_id, bug_by_id)
    # 归并图本身必须合法（无效目标/环），即使没有 occurrence 也要检出
    merge_errors = []
    for b in target:
        _, err = resolve_main_bug(b.get("bug_id"), bug_by_id)
        if err and err not in merge_errors:
            merge_errors.append(err)
    if merge_errors:
        dedupe["errors"] = list(dedupe["errors"]) + [
            {"bug_id": e[1], "error": e[0]} for e in merge_errors]
    main_map = dedupe["main_map"]
    target_mains = {b.get("bug_id") for b in target}
    deduped = [o for o in dedupe["kept"] if main_map.get(o.get("occurrence_id")) in target_mains]
    by_kind = {}
    for o in deduped:
        by_kind[o.get("kind")] = by_kind.get(o.get("kind"), 0) + 1
    related = sum(1 for b in main_bugs for r in (b.get("related") or []) if r.get("kind") == "similar_class")
    open_bugs = sum(1 for b in main_bugs if b.get("lifecycle") in ("open", "fixing"))
    # REG-025：主记录自身没有 occurrence、但别名记录有时，不得计为 bugs_without_occurrence
    without_occ = sum(1 for b in main_bugs
                      if not any(main_map.get(o.get("occurrence_id")) == b.get("bug_id") for o in deduped))
    # V0.1.9.2/0.1.9.3（REG-027）：流转 + 引用证据派生；V0.1.9.3 改为「确定/冲突/未知」三态解析
    verified, env_issues = _derive_verified_env_detail(transitions, evidence_by_id, env_registry)
    verified = set(verified)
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
        "_env_issues": env_issues,
        "_event_counts": ctx,
        "_dedupe": {"raw": dedupe["raw"], "deduped": dedupe["deduped"],
                    "merged_groups": len(dedupe["merged_groups"]),
                    "pending": len(dedupe["pending"]), "errors": dedupe["errors"]},
        "_pending_recurrence": dedupe["pending"],
        "_main_map": main_map,
    }
    return counts, missing_bug_ids, missing_ev_ids, dedupe


class Checker:
    def __init__(self, index_dir, raw_root=None, contamination_min_len=10, expected_cases=None,
                 env_registry=None):
        self.index_dir = index_dir
        self.env_registry = env_registry
        self.index_path = index_dir if index_dir.endswith(".jsonl") else os.path.join(index_dir, "records_index.jsonl")
        self.expected_cases = list(expected_cases) if expected_cases else None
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
        file_errors = []  # REG-024（V0.1.9.1）：区分「文件不存在 / 合法空 / null / 非法 JSON / 类型错误」

        def _j(rel, default, expect):
            p = os.path.join(root, rel)
            if not os.path.exists(p):
                return default  # 缺失由 missing 列表统一报 LIB-000
            try:
                with open(p, encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception as e:
                file_errors.append({"file": rel, "error": "invalid_json: %s" % e})
                return default
            if raw is None:
                file_errors.append({"file": rel, "error": "null_content"})
                return default
            if not isinstance(raw, expect):
                file_errors.append({"file": rel, "error": "wrong_type: %s（应为 %s）" % (
                    type(raw).__name__, "object" if expect is dict else "array")})
                return default
            return raw

        data = {
            "case_id": case_id, "root": root,
            "filters": load_jsonl(os.path.join(proc, "filter_results.jsonl")),
            "candidates": load_jsonl(os.path.join(proc, "candidates.jsonl")),
            "match_results": _j("process/match_results.json", {}, dict),
            "context_events": load_jsonl(os.path.join(proc, "context_events.jsonl")),
            "bugs": _j("library/bugs.json", [], list),
            "evidence": _j("library/evidence.json", [], list),
            "occurrences": _j("library/occurrences.json", [], list),
            "transitions": load_jsonl(os.path.join(lib, "transitions.jsonl")),
            "review": _j("library/review_queue.json", [], list),
            "actual_counts": _j("reports/actual_counts.json", {}, dict),
            "file_errors": file_errors,
        }
        ac = data["actual_counts"] or {}
        data["mode"] = ac.get("mode") or ac.get("run_mode")
        data["generated_at"] = ac.get("generated_at") or ac.get("reported_at")
        # REG-024：九个必需文件必须齐全；「文件不存在」与「合法空文件/空数组」分开处理
        data["missing"] = [os.path.join(root, rel) for rel, _ in REQUIRED_FILES
                           if not os.path.exists(os.path.join(root, rel))]
        run_root = os.path.dirname(os.path.abspath(root.rstrip(os.sep)))
        data["gate_failed"] = (os.path.exists(os.path.join(rep, GATE_FILE))
                               or os.path.exists(os.path.join(root, GATE_FILE))
                               or os.path.exists(os.path.join(run_root, "reports", GATE_FILE)))
        data["evidence_by_id"] = {e.get("evidence_id"): e for e in data["evidence"] if e.get("evidence_id")}
        data["bug_by_id"] = {b.get("bug_id"): b for b in data["bugs"] if b.get("bug_id")}
        data["occ_by_id"] = {o.get("occurrence_id"): o for o in data["occurrences"] if o.get("occurrence_id")}
        return data

    # ---------- 单个案例 ----------
    def check_case(self, d):
        case = d["case_id"]
        for p in d["missing"]:
            self.fail(case, "LIB-000", "缺少必需输出文件", {"path": p})
        for fe in d.get("file_errors") or []:
            self.fail(case, "JSON-000", "必需 JSON 文件内容为 null/非法 JSON/类型错误（空数组/空对象合法，null 不合法）", fe)
        if d.get("gate_failed"):
            self.fail(case, "GATE-001", "组装失败标记存在：本案例产物仅作诊断，不得作为有效交付",
                      {"path": os.path.join(d["root"], "reports", GATE_FILE)})
        for name, key in (("filter_results.jsonl", "filters"), ("candidates.jsonl", "candidates"),
                          ("context_events.jsonl", "context_events")):
            for row in d.get(key) or []:
                if "__parse_error__" in row:
                    self.fail(case, "JSON-000", "%s 行无法解析（空文件合法，坏行不合法）" % name,
                              row["__parse_error__"])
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
        dup_cand = []
        for c in d["candidates"]:
            cid = c.get("candidate_id")
            if not cid:
                self.fail(case, "CAND-001", "候选缺少 candidate_id", {"candidate": c})
                continue
            if cid in cand_by_id:
                # REG-029：同案例重复 candidate_id 必须 FAIL，不得被映射覆盖后自洽通过
                dup_cand.append(cid)
                self.fail(case, "CAND-011", "同一案例内 candidate_id 重复（映射会被覆盖）", {"candidate_id": cid})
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

        # REG-035：人工复核闭环
        self.check_review_queue(case, d)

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


    def check_review_queue(self, case, d):
        """REG-035：复核任务结构、引用、人工专属字段保护，以及规则可确定的必需复核任务。

        能力边界：本检查只覆盖规则可确定的情形（medium 归并、未核实 MR、事件去重歧义、
        未知环境、suspect 待确认）；`review.needed=true` 但无可确定触发条件时只给 WARN，
        不机械要求一一对应。
        """
        reviews = d["review"]
        by_bug = {}
        by_candidate = {}
        by_occurrence = {}
        cand_ids = {c.get("candidate_id") for c in d["candidates"] if isinstance(c, dict) and c.get("candidate_id")}
        offline_mode = str(d.get("mode") or "").lower() == "offline" or any(
            str(x).startswith("offline-") for x in
            [b.get("bug_id") for b in d["bugs"]] + [e.get("evidence_id") for e in d["evidence"]])
        for r in reviews:
            if not isinstance(r, dict):
                self.fail(case, "RV-001", "复核任务不是对象", {"value": r})
                continue
            rid = r.get("review_id")
            if not rid:
                self.fail(case, "RV-001", "复核任务缺少 review_id", {"review": r})
            self.check_enum(case, "review_type", r.get("type"), "review_queue", rid)
            if not r.get("reason"):
                self.fail(case, "RV-001", "复核任务缺少 reason（待确认事项与依据）", {"review_id": rid})
            if r.get("bug_id"):
                if r["bug_id"] not in d["bug_by_id"]:
                    self.fail(case, "RV-002", "复核任务指向不存在的缺陷", {"review_id": rid, "bug_id": r["bug_id"]})
                else:
                    by_bug.setdefault(r["bug_id"], []).append(r)
            if r.get("occurrence_id"):
                if r["occurrence_id"] not in d["occ_by_id"]:
                    self.fail(case, "RV-002", "复核任务指向不存在的 occurrence", {"review_id": rid})
                else:
                    o = d["occ_by_id"][r["occurrence_id"]]
                    by_occurrence.setdefault(r["occurrence_id"], []).append(r)
                    if o.get("bug_id"):
                        by_bug.setdefault(o["bug_id"], []).append(r)
            snap = r.get("candidate_snapshot")
            if isinstance(snap, dict) and snap.get("candidate_id"):
                by_candidate.setdefault(snap["candidate_id"], []).append(r)
                # V0.1.9.1（REG-035）：candidate_snapshot.candidate_id 必须指向本案例真实候选
                if snap["candidate_id"] not in cand_ids:
                    self.fail(case, "RV-007", "复核任务的 candidate_snapshot.candidate_id 指向不存在的候选", {
                        "review_id": rid, "candidate_id": snap["candidate_id"]})
            # 人工专属字段：不得由 AI 预填
            human = [f for f in ("resolution", "resolved_by", "resolved_at") if r.get(f) is not None]
            if human and r.get("resolution_source") != "human":
                self.fail(case, "RV-003", "resolution/resolved_by/resolved_at 只能由人工填写（需 resolution_source=human）", {
                    "review_id": rid, "fields": human})
            # V0.1.9.1（REG-035）：offline 产物不得自行声明人工结论（Agent 无法自证真的有人复核）
            if offline_mode and (human or r.get("resolution_source") == "human"):
                self.fail(case, "RV-006", "offline 测试产物不得写入/声明人工结论（resolution* 或 resolution_source=human）", {
                    "review_id": rid, "fields": human, "resolution_source": r.get("resolution_source")})

        def has_task(bug_id=None, cand_id=None, types=None):
            pool = []
            if bug_id:
                pool += by_bug.get(bug_id, [])
            if cand_id:
                pool += by_candidate.get(cand_id, [])
            return [x for x in pool if not types or x.get("type") in types]

        # 1) medium 置信度的归并判断
        for item in (d["match_results"].get("items") or []):
            if not isinstance(item, dict):
                continue
            if item.get("match_result") == "merge_into" and item.get("confidence") == "medium":
                cid = item.get("candidate_id")
                bug = item.get("target_bug_id")
                if not has_task(bug_id=bug, cand_id=cid, types=("merge_candidate", "other")):
                    self.fail(case, "RV-004", "medium 置信度的归并判断缺少复核任务", {
                        "candidate_id": cid, "target_bug_id": bug})
        # 2) 影响判断的未核实 MR 引用
        for b in d["bugs"]:
            for t in b.get("mr_refs") or []:
                if isinstance(t, dict) and t.get("status") == "unverified":
                    if not has_task(bug_id=b.get("bug_id"), types=("field_verify", "other")):
                        self.fail(case, "RV-004", "未核实的 MR 引用影响缺陷判断，缺少复核任务", {
                            "bug_id": b.get("bug_id"), "iid": t.get("iid")})
        # 3) 事件去重歧义
        dedupe = self.deduped_occurrences(d)
        for p in dedupe.get("pending") or []:
            if not has_task(bug_id=p.get("bug_id"), types=("recurrence_check", "other")):
                self.fail(case, "RV-004", "事件去重歧义缺少 recurrence_check 复核任务", {"bug_id": p.get("bug_id")})
        # 4) 验证环境冲突/未知（V0.1.9.3：统一三态解析；只有 resolved 才计入 verified_environments）
        _, env_issues = _derive_verified_env_detail(d["transitions"], d.get("evidence_by_id"), self.env_registry)
        for issue in env_issues:
            if not has_task(bug_id=issue.get("bug_id"), types=("field_verify", "other")):
                self.fail(case, "RV-004", "验证环境冲突或无法归一，需要人工确认却无复核任务", {
                    "transition_id": issue.get("transition_id"), "bug_id": issue.get("bug_id"),
                    "status": issue.get("status"), "sources": issue.get("sources")})
        # 5) suspect 待确认
        for b in d["bugs"]:
            if b.get("category") == "suspect" and (b.get("review") or {}).get("needed"):
                if not has_task(bug_id=b.get("bug_id"), types=("suspect_bug", "other")):
                    self.fail(case, "RV-004", "待确认的疑似缺陷缺少 suspect_bug 复核任务", {"bug_id": b.get("bug_id")})
        # 6) 其余 review.needed=true：不强制一一对应，只提示
        for b in d["bugs"]:
            if (b.get("review") or {}).get("needed") and not has_task(bug_id=b.get("bug_id")):
                self.warn(case, "RV-005", "缺陷标记需要人工复核，但未形成复核任务（如属规则未确定事项可保留）", {
                    "bug_id": b.get("bug_id"), "reason": (b.get("review") or {}).get("reason")})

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
        # V0.1.9.1（REG-018）：lifecycle 与流转记录一致性——确定性下限，分环境不硬判（WARN）
        if b.get("lifecycle") in ("verified_fixed", "closed"):
            has = any(t.get("bug_id") == bid and t.get("field") == "lifecycle" and t.get("to") == b.get("lifecycle")
                      for t in d["transitions"])
            if not has:
                self.warn(case, "LC-001", "lifecycle 为 verified_fixed/closed 但缺少对应 lifecycle 流转记录"
                          "（分环境情形请以该环境流转为准，不得跨环境外推）", {"bug_id": bid})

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
        # V0.1.9.1（REG-014）：至少一条现象报告类（role=report）证据；禁止仅凭修复/状态类证据生成发生
        roles = [r for r in (role_of_evidence(d["evidence_by_id"], eid, bid) for eid in ev_ids) if r]
        if roles and not any(r == "report" for r in roles):
            self.fail(case, "REC-003",
                      "occurrence 仅有修复/状态类证据，缺少现象报告类（role=report）证据（禁止仅凭修复提交生成发生）",
                      {"occurrence_id": oid, "bug_id": bid, "roles": roles})
        # V0.1.9.1（REG-026）：Agent 事件判断结构化载体 event_judgement / event_group_id 校验
        jd = o.get("event_judgement")
        if jd is not None:
            if not isinstance(jd, dict):
                self.fail(case, "OCC-012", "event_judgement 必须是对象", {"occurrence_id": oid})
            else:
                self.check_enum(case, "event_decision", jd.get("decision"), "occurrence.event_judgement", oid)
                if jd.get("decided_by") is not None:
                    self.check_enum(case, "decided_by", jd.get("decided_by"), "occurrence.event_judgement", oid)
                if jd.get("decision") and not jd.get("basis"):
                    self.fail(case, "OCC-012", "event_judgement 给出判断时必须写 basis（依据）", {"occurrence_id": oid})
        gid = o.get("event_group_id")
        if gid is not None and not isinstance(gid, str):
            self.fail(case, "OCC-012", "event_group_id 必须是字符串", {"occurrence_id": oid})

    def check_occurrence_links(self, case, d):
        """REG-021：bugs.occurrence_ids ⇄ occurrences.bug_id 双向一致（FAIL）。

        能力边界：本检查不判定 kind / observed_at / evidence_ids 是否正确，也不判断
        两条 occurrence 是否同一事件（事件去重语义见 recurrence-rules §3.8）。
        """
        occ_ids = {o.get("occurrence_id"): o for o in d["occurrences"] if o.get("occurrence_id")}
        for b in d["bugs"]:
            bid = b.get("bug_id")
            has_occ = any(o.get("bug_id") == bid for o in d["occurrences"])
            if "occurrence_ids" not in b or b.get("occurrence_ids") is None:
                # REG-030：字段始终为数组，无发生写 []
                self.fail(case, "OCC-010", "缺陷缺少 occurrence_ids 字段或为 null（无发生也必须写 []）", {
                    "bug_id": bid, "has_occurrence": has_occ})
                continue
            ids = b.get("occurrence_ids")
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
        # 主键唯一（REG-029：TR/RV/CAND 一并核查，不只看 bugs/evidence/occurrences）
        for name, items, key in (("bugs", d["bugs"], "bug_id"), ("evidence", d["evidence"], "evidence_id"),
                                 ("occurrences", d["occurrences"], "occurrence_id"),
                                 ("transitions", d["transitions"], "transition_id"),
                                 ("review_queue", d["review"], "review_id"),
                                 ("candidates", d["candidates"], "candidate_id")):
            ids = [x.get(key) for x in items if x.get(key)]
            if len(ids) != len(set(ids)):
                self.fail(case, "REF-003", "%s 主键重复" % name)
        # 更正链（REG-037 / EV-006）：存在性、双向一致、无环
        chain = {}
        for e in d["evidence"]:
            eid = e.get("evidence_id")
            for field in ("supersedes", "superseded_by"):
                tgt = e.get(field)
                if tgt and tgt not in d["evidence_by_id"]:
                    self.fail(case, "EV-005", "%s 指向不存在的证据" % field, {"evidence_id": eid, "target": tgt})
            if e.get("supersedes"):
                chain.setdefault(eid, set()).add(e["supersedes"])
        for e in d["evidence"]:
            eid, old = e.get("evidence_id"), e.get("supersedes")
            if old and old in d["evidence_by_id"]:
                back = (d["evidence_by_id"].get(old) or {}).get("superseded_by")
                if back != eid:
                    self.fail(case, "EV-006", "更正链未双向建立（supersedes 缺少对端 superseded_by）", {
                        "evidence_id": eid, "supersedes": old, "back_reference": back})
        # V0.1.9.1（REG-037）：反向 superseded_by→supersedes 同样双向核对（只删一侧 supersedes 即可检出）
        for e in d["evidence"]:
            eid, new = e.get("evidence_id"), e.get("superseded_by")
            if new and new in d["evidence_by_id"]:
                fwd = (d["evidence_by_id"].get(new) or {}).get("supersedes")
                if fwd != eid:
                    self.fail(case, "EV-006", "更正链未双向建立（superseded_by 缺少对端 supersedes）", {
                        "evidence_id": eid, "superseded_by": new, "forward_reference": fwd})
        for start in chain:
            seen, cur = [], start
            while cur in chain and chain[cur]:
                if cur in seen:
                    self.fail(case, "EV-006", "更正链成环", {"chain": seen + [cur]})
                    break
                seen.append(cur)
                nxt = sorted(chain[cur])[0]
                cur = nxt
        # 去重事件提醒
        deduped = self.deduped_occurrences(d)
        valid = [o for o in d["occurrences"] if o.get("kind") in ENUMS["occurrence_kind"]]
        if len(deduped["kept"]) < len(valid):
            self.warn(case, "OCC-003", "存在同缺陷同一事件的重复 occurrence 记录；统计已按 §3.8 去重，原始记录保留", {
                "raw": len(valid), "deduped": len(deduped["kept"])})
        if deduped.get("pending"):
            self.warn(case, "OCC-011", "存在无法确定是否同一事件的 occurrence，已进 recurrence_check", {
                "pending": len(deduped["pending"])})
        for err in deduped.get("errors") or []:
            if err.get("error") in ("cycle", "dangling"):
                self.fail(case, "REF-002", "归并目标无效或成环（无法确定主记录）", err)
        for b in d["bugs"]:
            tgt = (b.get("merge") or {}).get("merged_into")
            if tgt and tgt not in d["bug_by_id"]:
                self.fail(case, "REF-002", "merge.merged_into 指向不存在的缺陷", {"bug_id": b.get("bug_id"), "target": tgt})

    def deduped_occurrences(self, d):
        return dedupe_occurrences(d["occurrences"], d["evidence_by_id"], d["bug_by_id"])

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
        computed, missing_bug_ids, missing_ev_ids, _dedupe = compute_counts(
            d["bugs"], d["evidence"], d["occurrences"], d["transitions"], d["context_events"],
            evidence_by_id=d["evidence_by_id"], bug_ids=bug_ids, evidence_ids=entry.get("evidence_ids"),
            env_registry=self.env_registry)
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
        pending0 = computed.get("_pending_recurrence") or []
        for f in STAT_FIELDS:
            if f == "recurrence_by_subtype":
                continue
            if f not in declared:
                self.fail(case, "STAT-001", "actual_counts 缺少字段", {"field": f})
                continue
            v = declared.get(f)
            # REG-034：规则允许 suspect_defects / independent_occurrences 为未知；
            # independent_occurrences 仅在存在事件去重歧义时才可未定，否则必须给整数。
            if v == "undetermined_until_evidence":
                if f == "suspect_defects":
                    continue
                if f == "independent_occurrences":
                    if pending0:
                        continue
                    self.fail(case, "STAT-002",
                              "无事件去重歧义时 independent_occurrences 不得声明 undetermined_until_evidence",
                              {"field": f})
                    continue
                self.fail(case, "STAT-002", "该指标不允许 undetermined_until_evidence", {"field": f})
                continue
            if v is None:
                if f == "suspect_defects":
                    continue  # 允许未知（须在 coverage/复核中披露）
                if f == "independent_occurrences":
                    if pending0:
                        continue  # 存在歧义，允许 null
                    self.fail(case, "STAT-002", "无事件去重歧义时 independent_occurrences 不得为 null", {"field": f})
                    continue
                self.fail(case, "STAT-002", "actual_counts 字段为 null 但该指标不允许缺省", {"field": f})
                continue
            if v != computed[f]:
                self.fail(case, "STAT-002", "actual_counts 与输出记录重算不一致", {
                    "field": f, "declared": v, "computed": computed[f]})
        sub = declared.get("recurrence_by_subtype")
        if sub is None:
            self.fail(case, "STAT-003", "缺少 recurrence_by_subtype", {})
        else:
            if sub != computed["recurrence_by_subtype"]:
                self.fail(case, "STAT-003", "复发子类型分布与重算不一致", {"declared": sub, "computed": computed["recurrence_by_subtype"]})
            if sum(v for v in sub.values() if isinstance(v, int)) != computed["recurrence_events"]:
                self.fail(case, "STAT-003", "复发子类型合计不等于 recurrence_events", {"subtype": sub, "computed": computed["recurrence_events"]})
        # V0.1.9.3（REG-008/034/035）：仅辅助统计允许未知，但必须保留原因；
        # suspect_defects 为 null/undetermined 时，coverage.unknown_counts 应能说明哪些疑似项未知。
        sv = declared.get("suspect_defects")
        if sv is None or sv == "undetermined_until_evidence":
            cov0 = declared.get("coverage")
            uc = cov0.get("unknown_counts") if isinstance(cov0, dict) else cov0
            reason_text = json.dumps(uc, ensure_ascii=False) if isinstance(uc, (dict, list)) else str(uc or "")
            if not re.search(r"疑似|suspect", reason_text, re.I):
                self.warn(case, "STAT-012",
                          "suspect_defects 声明为未知，但 coverage.unknown_counts 未说明疑似缺陷的未知范围",
                          {"declared": sv, "unknown_counts": uc})
        # REG-027：verified_environments 是必需正式字段，不得缺省、不得由 coverage 同名字段替代
        if "verified_environments" not in declared:
            self.fail(case, "STAT-009", "actual_counts 缺少必需字段 verified_environments（不得由 coverage 同名字段替代）", {
                "coverage_has_same_field": isinstance(declared.get("coverage"), dict)
                and "verified_environments" in declared.get("coverage")})
        else:
            dv = declared["verified_environments"]
            derived = computed["_verified_environments"]
            if derived:
                if isinstance(dv, str):
                    self.fail(case, "STAT-006", "存在可归一的验证环境，却写成未知字符串", {
                        "declared": dv, "computed": derived})
                elif set(dv or []) != set(derived):
                    self.fail(case, "STAT-006", "verified_environments 与流转记录不一致", {
                        "declared": dv, "computed": derived})
            else:
                if not (isinstance(dv, str) and ("未知" in dv or "unknown" in dv.lower())):
                    self.fail(case, "STAT-006", "无可归一环境时必须报未知，不得写 0 或空", {"declared": dv})
        # REG-026：事件去重歧义必须披露，且不得强给确定统计
        pending = computed.get("_pending_recurrence") or []
        dd = computed.get("_dedupe") or {}
        cov = declared.get("coverage")
        cov_ed = cov.get("event_dedupe") if isinstance(cov, dict) else None
        if pending:
            if declared.get("independent_occurrences") is not None:
                self.fail(case, "REC-001", "存在待复核的事件去重歧义，不得给出确定的 independent_occurrences", {
                    "pending": len(pending), "declared": declared.get("independent_occurrences")})
            if not isinstance(cov_ed, dict) or cov_ed.get("pending_review") != len(pending):
                self.fail(case, "REC-002", "coverage.event_dedupe.pending_review 未按事件去重歧义数量披露", {
                    "expected": len(pending), "declared": cov_ed.get("pending_review") if isinstance(cov_ed, dict) else None})
        elif isinstance(cov_ed, dict) and cov_ed.get("pending_review") not in (None, 0):
            self.fail(case, "REC-002", "无事件去重歧义时 pending_review 应为 0", {"declared": cov_ed.get("pending_review")})
        if isinstance(cov_ed, dict) and cov_ed.get("confirmed_merged") is not None:
            if cov_ed.get("confirmed_merged") != dd.get("merged_groups", 0):
                self.fail(case, "REC-002", "coverage.event_dedupe.confirmed_merged 与实际合并组数不一致", {
                    "declared": cov_ed.get("confirmed_merged"), "computed": dd.get("merged_groups", 0)})
        # REG-032 / V0.1.9.1：统计对象范围必须存在、唯一且完整；合法零缺陷案例允许 bug_ids:[]
        bug_ids = entry.get("bug_ids")
        all_bugs = [b.get("bug_id") for b in d["bugs"] if b.get("bug_id")]
        if not isinstance(bug_ids, list):
            self.fail(case, "STAT-010", "actual_counts.bug_ids 缺失或不是数组", {"actual": len(all_bugs)})
        elif not bug_ids and all_bugs:
            # 本案例确有缺陷却给空清单 = 漏列
            self.fail(case, "STAT-010", "actual_counts.bug_ids 为空但本案例存在缺陷（漏列统计对象）", {
                "actual": len(all_bugs)})
        else:
            if len(bug_ids) != len(set(bug_ids)):
                self.fail(case, "STAT-010", "actual_counts.bug_ids 存在重复（会导致统计膨胀）", {"bug_ids": bug_ids})
            missing_ids = sorted(set(all_bugs) - set(bug_ids))
            extra_ids = sorted(set(bug_ids) - set(all_bugs))
            if missing_ids:
                self.fail(case, "STAT-010", "actual_counts.bug_ids 漏列本案例缺陷（删除统计对象）", {"missing": missing_ids})
            if extra_ids:
                self.fail(case, "STAT-010", "actual_counts.bug_ids 含本案例不存在的缺陷", {"extra": extra_ids})
        ev_ids = entry.get("evidence_ids")
        expected_ev = []
        for b in d["bugs"]:
            for eid in b.get("evidence_ids") or []:
                if eid and eid not in expected_ev:
                    expected_ev.append(eid)
        if not isinstance(ev_ids, list):
            self.fail(case, "STAT-010", "actual_counts.evidence_ids 缺失（必须存在且与缺陷关联证据并集一致）", {})
        else:
            if len(ev_ids) != len(set(ev_ids)):
                self.fail(case, "STAT-010", "actual_counts.evidence_ids 存在重复", {"evidence_ids": ev_ids})
            miss_ev = sorted(set(expected_ev) - set(ev_ids))
            extra_ev = sorted(set(ev_ids) - set(expected_ev))
            if miss_ev:
                self.fail(case, "STAT-010", "actual_counts.evidence_ids 漏列缺陷关联证据", {"missing": miss_ev})
            if extra_ev:
                self.fail(case, "STAT-010", "actual_counts.evidence_ids 含未关联到缺陷的证据（背景材料不得计入）", {"extra": extra_ev})
        # REG-034：规则允许的未知值不得被降格成确定数字或数值字符串
        for f in STAT_FIELDS:
            v = declared.get(f)
            if isinstance(v, bool):
                self.fail(case, "STAT-011", "计数字段不得为布尔值", {"field": f, "value": v})
            elif isinstance(v, float):
                self.fail(case, "STAT-011", "计数字段不得为浮点数", {"field": f, "value": v})
            elif isinstance(v, str) and v != "undetermined_until_evidence":
                self.fail(case, "STAT-011", "计数字段不得为字符串（未知写 null，已确定写整数）", {"field": f, "value": v})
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
        elif isinstance(fa, int) and not isinstance(fa, bool) and fa < 0:
            # V0.1.9.1（REG-034）：负数不是合法的修复动作次数
            self.fail(case, "STAT-007", "fix_actions 不能为负数（已知无动作为 0，未知为 null+说明）", {"declared": fa})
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
        """V0.1.7 / V0.1.9.3：记录是否存在附件引用（自带 resource_refs 或正文命中，统一走 bc_attach）。"""
        return has_attachment_ref_record(rec)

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
    def run(self, runs_root, only_cases=None, single=None, expected_cases=None, partial=None):
        """REG-024：预期案例集合 ⇄ 实际案例集合核对。

        - 完整运行（默认）：预期 = 输入索引冻结的案例范围（case_scopes.json 的全部键）。
        - 部分运行：由 --expected-cases 或 --only 显式声明目标集合。
        - 空运行、未知案例、缺少指定案例、非法额外案例一律 FAIL，并披露预期/实际/缺失/额外。
        """
        self.check_index()
        case_roots = {}
        if single:
            case_roots[single[0]] = single[1]
        else:
            if not runs_root or not os.path.isdir(runs_root):
                self.fail("*", "SCOPE-000", "运行根目录不存在或为空（拒绝空运行）", {"runs_root": runs_root})
                return self._result(case_roots, set(), set(expected_cases or []), True)
            reserved = {"reports", "runs", "process", "library", "logs", "preprocess-index",
                        "index", "tmp", "fixtures"}
            for name in sorted(os.listdir(runs_root)):
                root = os.path.join(runs_root, name)
                if not os.path.isdir(root) or name.startswith(".") or name in reserved:
                    continue
                # 只有含 process/ 或 library/（或 reports/actual_counts.json）的目录才是案例目录
                if not any(os.path.isdir(os.path.join(root, x)) for x in ("process", "library")):
                    if not os.path.exists(os.path.join(root, "reports", "actual_counts.json")):
                        continue
                case_roots[name] = root
        scopes = set(self.scopes.keys())
        if expected_cases:
            expected = set(expected_cases)
            if partial is None:
                partial = True
        elif only_cases:
            expected = set(only_cases)
            partial = True
        elif single:
            expected = {single[0]}
            partial = True
        else:
            expected = set(scopes)
            partial = False
        unknown = sorted(expected - scopes) if scopes else []
        if unknown:
            self.fail("*", "SCOPE-003", "声明/指定的案例不在输入索引冻结范围内（未知案例）", {"cases": unknown})
            for c in unknown:
                case_roots.pop(c, None)
                expected.discard(c)
        if partial and only_cases:
            case_roots = {k: v for k, v in case_roots.items() if k in set(only_cases)}
        if not expected:
            self.fail("*", "SCOPE-000", "预期案例集合为空（拒绝空运行）", {"scopes": sorted(scopes)})
        actual = set(case_roots)
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        if not actual:
            self.fail("*", "SCOPE-000", "实际没有任何案例产物（空运行不得视为通过）", {"expected": sorted(expected)})
        for c in missing:
            self.fail(c, "SCOPE-001", "预期案例缺少产物目录（完整/声明的运行范围未覆盖）", {
                "case_id": c, "expected": sorted(expected), "actual": sorted(actual)})
        for c in extra:
            self.fail(c, "SCOPE-002", "存在不在预期范围内的额外案例目录（非法额外案例）", {
                "case_id": c, "expected": sorted(expected), "actual": sorted(actual)})
        if not scopes:
            self.fail("*", "SCOPE-000", "输入索引缺少 case_scopes.json，无法确定预期案例集合", {})
        self.expected = expected
        self.actual = actual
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
        return self._result(case_roots, expected, expected, bool(partial))

    def _result(self, case_roots, actual, expected, partial):
        fails = [r for r in self.results if r["severity"] == "FAIL"]
        warns = [r for r in self.results if r["severity"] == "WARN"]
        summary = {
            "ok": len(fails) == 0,
            "version": VERSION,
            "timezone": TZ_NAME,
            "partial_run": bool(partial),
            "expected_cases": sorted(expected or []),
            "actual_cases": sorted(case_roots),
            "missing_cases": sorted(set(expected or []) - set(case_roots)),
            "extra_cases": sorted(set(case_roots) - set(expected or [])),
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
    ap.add_argument("--only", nargs="*", help="只校验指定案例（部分运行，需显式声明目标集合）")
    ap.add_argument("--expected-cases", help="显式声明本次运行的预期案例集合（逗号分隔）；默认取索引冻结范围")
    ap.add_argument("--timezone", default="Asia/Shanghai", help="项目时区（事件去重时间归一，默认 Asia/Shanghai）")
    ap.add_argument("--raw-root", help="raw_pointer.path 的解析根目录")
    ap.add_argument("--contamination-min-len", type=int, default=10)
    ap.add_argument("--config", help="默认配置 config/default.json（含 environment_registry，用于 verified_environments 别名归一）")
    ap.add_argument("--project", help="项目配置 config/projects/<p>.json（环境注册表与默认合并）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not args.runs_root and not (args.run_dir and args.case_id):
        ap.error("必须提供 --runs-root 或 --run-dir + --case-id")
    try:
        set_timezone(args.timezone)
    except TimezoneError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1
    expected = [x.strip() for x in args.expected_cases.split(",") if x.strip()] if args.expected_cases else None
    env_registry = load_env_registry(args.config, args.project)
    ck = Checker(args.index, args.raw_root, args.contamination_min_len, expected, env_registry=env_registry)
    result = ck.run(args.runs_root, args.only, (args.case_id, args.run_dir) if args.run_dir else None,
                    expected_cases=expected)
    # V0.1.9.3（REG-033-b 同类入口排查）：校验报告目标不得是符号链接（含悬空链接）或非普通文件。
    out_abs = os.path.abspath(args.out)
    if os.path.islink(out_abs):
        print(json.dumps({"ok": False, "error": "报告路径是符号链接（拒绝写入）: %s" % out_abs},
                         ensure_ascii=False))
        return 1
    if os.path.exists(out_abs) and not os.path.isfile(out_abs):
        print(json.dumps({"ok": False, "error": "报告路径不是普通文件（拒绝写入）: %s" % out_abs},
                         ensure_ascii=False))
        return 1
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0 if result["summary"]["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
