#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_preprocess.py — Bug Collector 确定性预处理（V0.1.6；V0.1.5 逻辑不变，仅版本对齐）

用途：在语义处理之前，把原始输入中的“来源身份 / 时间 / 正文 / 内容哈希”确定性抽取为
records_index.jsonl。后续筛选、证据、缺陷、发生记录中的 source_key、source_time、
quote 必须从本索引复制，禁止由 Agent 重写、补造或推测。

只依赖 Python 标准库。单次运行在毫秒级完成。

支持输入：
  1) --inputs <离线输入 JSON> [--casebook <可选案例/群映射文件>]
  2) --records records.json      # {"records":[{...}]}

输出（--out 目录）：
  records_index.jsonl  一行一条原始记录（同一 source_key 多案例合并，cases 列出全部）
  case_scopes.json     case_id -> [source_key]
  summary.json         统计、无法解析身份的记录、发送人字段异常等

source_key 口径（collection-rules §6.1）：
  钉钉        dingtalk:<conversationId>:<messageId>
  禅道        zentao:<实例标识>:<bugId>
  GitLab      gitlab:<项目ID>:<SHA>
  GitLab MR   gitlab:<项目ID>:mr:<iid>
  构造事件    synthetic:<case_id>:<ref>       （仅离线测试，verifiable=false）
  其他文件    file:<case_id>:<ref>            （仅离线测试，verifiable=false）

时间语义（V0.1.5）：
  source_time_raw / source_time_iso / time_precision / time_source_field
  source_time_iso 统一为 Asia/Shanghai（+08:00）；原始精度保留：
    seconds / minutes / date / unknown
  不补造时分秒；原文只有日期时 precision=date。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# V0.1.9.3（REG-012/013）：附件引用识别/提取与校验器共用 bc_attach 单一实现，避免两套正则漂移。
from bc_attach import ATTACH_REF_RE, extract_attachment_refs  # noqa: E402,F401

CST = timezone(timedelta(hours=8))

# 群名 -> openConversationId 的默认映射为空：正式包不携带任何具体群的 ID/名称，
# 需要按群名解析离线输入时由调用方用 --conversation-map 显式提供。
DEFAULT_CONVERSATION_MAP = {}

TIME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?")
ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})$")


def norm_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_time(raw):
    """返回 (iso, precision, error). iso 带 +08:00；无法解析返回 (None, 'unknown', reason)。"""
    if raw is None:
        return None, "unknown", "missing"
    s = str(raw).strip()
    if not s:
        return None, "unknown", "empty"
    m = ISO_RE.match(s)
    if m:
        y, mo, d, hh, mm, ss, tz = m.groups()
        dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss))
        if tz == "Z":
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            sign = 1 if tz[0] == "+" else -1
            tz = tz.replace(":", "")
            off = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * sign
            dt = dt.replace(tzinfo=timezone(off))
        return dt.astimezone(CST).isoformat(), "seconds", None
    m = TIME_RE.match(s)
    if m:
        y, mo, d, hh, mm, ss = m.groups()
        if ss is not None:
            dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss), tzinfo=CST)
            return dt.isoformat(), "seconds", None
        if hh is not None:
            dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), tzinfo=CST)
            return dt.isoformat(), "minutes", None
        dt = datetime(int(y), int(mo), int(d), tzinfo=CST)
        return dt.isoformat(), "date", None
    # 只有日期片段（如 2026-11-25）也被 TIME_RE 覆盖；其余无法确定性解析
    return None, "unknown", "unparsed_time:%s" % s[:40]


def extract_sender(raw_sender, time_raw):
    """发送人只从显式姓名或 time 尾部的姓名读取；sender 等于 messageId 时标记 invalid。"""
    sender = None
    quality = "missing"
    if isinstance(raw_sender, str) and raw_sender.strip():
        sender = raw_sender.strip()
        quality = "declared"
    # time 形如 "2026-11-18 10:46:25 陈昔"
    if isinstance(time_raw, str):
        m = re.search(r"\d{2}:\d{2}(?::\d{2})?\s+([^\s]+)\s*$", time_raw)
        if m:
            tail = m.group(1).strip()
            if tail and not tail.startswith("msg") and tail not in ("(北京时间)",):
                if sender is None:
                    sender = tail
                    quality = "parsed_from_time"
    return sender, quality


def build_record(case_id, item, conversation_map):
    kind = item.get("kind") or item.get("source") or "unknown"
    ref = str(item.get("ref") or item.get("id") or "")
    source = "unknown"
    identity = {}
    text = ""
    time_raw = None
    time_field = None
    verifiable = True
    notes = []

    if kind in ("dingtalk_message", "message", "dingtalk"):
        source = "dingtalk"
        mid = item.get("message_id") or item.get("messageId") or item.get("msg_id")
        group = item.get("group") or item.get("conversation_name") or ""
        cid = item.get("conversation_id") or item.get("conversationId")
        if cid:
            notes.append("conversation_id_from_input")
        elif conversation_map.get(group):
            cid = conversation_map.get(group)
            notes.append("conversation_id_from_mapping")
        text = norm_text(item.get("text") or item.get("content") or item.get("full_text"))
        time_raw = item.get("time") or item.get("send_time") or item.get("create_time")
        time_field = "time"
        identity = {"conversation_id": cid, "message_id": mid, "group": group}
        if not mid:
            notes.append("missing_message_id")
        if not cid:
            notes.append("missing_conversation_id")
        if mid and isinstance(item.get("sender"), str) and item.get("sender") == mid:
            notes.append("sender_equals_message_id")
        source_key = "dingtalk:%s:%s" % (cid, mid) if (cid and mid) else None

    elif kind in ("git_commit", "commit"):
        source = "gitlab"
        sha = item.get("sha") or item.get("id")
        project = item.get("project_id") or item.get("repo") or item.get("project")
        text = "\n".join([norm_text(item.get("subject")), norm_text(item.get("body"))]).strip()
        time_raw = item.get("CommitDate") or item.get("committed_date") or item.get("time")
        time_field = "CommitDate"
        identity = {"project": project, "sha": sha, "parents": item.get("parents") or []}
        if not sha:
            notes.append("missing_sha")
        if item.get("project_id") is None:
            notes.append("project_scope_is_repo_name")
        source_key = "gitlab:%s:%s" % (project, sha) if (project and sha) else None

    elif kind in ("git_mr", "mr", "merge_request"):
        source = "gitlab"
        iid = item.get("iid") or item.get("mr_iid")
        project = item.get("project_id") or item.get("repo") or item.get("project")
        text = "\n".join([norm_text(item.get("title")), norm_text(item.get("description") or item.get("body"))]).strip()
        time_raw = item.get("created_at") or item.get("time")
        time_field = "created_at"
        identity = {"project": project, "iid": iid}
        source_key = "gitlab:%s:mr:%s" % (project, iid) if (project and iid) else None

    elif kind in ("zentao_bug", "zentao"):
        source = "zentao"
        bug_id = item.get("bug_id") or item.get("id")
        instance = item.get("instance") or "zentao-main"
        snapshot = item.get("snapshot") or {}
        text = norm_text(snapshot) if snapshot else norm_text(item.get("title") or item.get("steps"))
        time_raw = snapshot.get("openedDate") or item.get("opened_at") or item.get("time")
        time_field = "snapshot.openedDate"
        identity = {"instance": instance, "bug_id": str(bug_id) if bug_id is not None else None}
        if not bug_id:
            notes.append("missing_bug_id")
        source_key = "zentao:%s:%s" % (instance, bug_id) if bug_id is not None else None

    elif kind == "synthetic_event":
        source = "synthetic"
        text = norm_text(item.get("content"))
        time_raw = item.get("time")
        time_field = "time"
        identity = {"case_id": case_id, "ref": ref}
        verifiable = False
        source_key = "synthetic:%s:%s" % (case_id, ref)

    else:
        source = "file"
        text = norm_text(item.get("text") or item.get("content") or item)
        time_raw = item.get("time")
        time_field = "time"
        identity = {"case_id": case_id, "ref": ref}
        verifiable = False
        source_key = "file:%s:%s" % (case_id, ref)

    iso, precision, terr = parse_time(time_raw)
    if terr:
        notes.append(terr)
    sender, sender_quality = extract_sender(item.get("sender"), time_raw)
    if sender_quality == "declared" and identity.get("message_id") and sender == identity.get("message_id"):
        sender_quality = "invalid_equals_message_id"

    # V0.1.7 / V0.1.9.2（REG-012/013）：附件引用真实提取写入 resource_refs（不推断、不补造附件内容）。
    # 输入自带的 resource_refs 原样保留；正文中的 mediaId/fileId/@媒体ID 等按同一正则提取并去重。
    provided = item.get("resource_refs")
    if provided is None:
        provided = item.get("resourceRefs")
    if provided is None:
        provided = []
    if not isinstance(provided, list):
        provided = [provided]
    message_ref = identity.get("message_id") or ref
    extracted = extract_attachment_refs(text, message_ref=message_ref)
    merged = []
    seen_keys = set()
    for r in list(provided) + list(extracted):
        if isinstance(r, dict):
            k = (str(r.get("type")), str(r.get("value")))
            if r.get("value") is not None:
                if k in seen_keys:
                    continue
                seen_keys.add(k)
        merged.append(r)
    resource_refs = merged
    if resource_refs:
        notes.append("attachment_refs_present")
    if extracted:
        notes.append("attachment_ref_in_text")

    return {
        "case_ids": [case_id],
        "refs": [ref],
        "source": source,
        "source_key": source_key,
        "identity": identity,
        "text": text,
        "content_sha256": sha256_text(text),
        "source_time_raw": time_raw,
        "source_time_iso": iso,
        "time_precision": precision,
        "time_source_field": time_field,
        "sender": sender,
        "sender_quality": sender_quality,
        "resource_refs": resource_refs,
        "verifiable": verifiable,
        "notes": sorted(set(notes)),
    }


def load_records(args, conversation_map):
    records = []
    if args.test_inputs:
        with open(args.test_inputs, encoding="utf-8") as f:
            data = json.load(f)
        for section in ("real_inputs", "synthetic_inputs"):
            for case in data.get(section, []) or []:
                case_id = case.get("case_id")
                for item in case.get("inputs", []) or []:
                    records.append(build_record(case_id, item, conversation_map))
        return records
    with open(args.records, encoding="utf-8") as f:
        data = json.load(f)
    for item in data.get("records", []) or []:
        case_id = item.get("case_id")
        records.append(build_record(case_id, item, conversation_map))
    return records


def merge_by_source_key(records):
    merged = {}
    order = []
    for r in records:
        sk = r.get("source_key")
        if not sk:
            key = "UNRESOLVED:%s:%s" % (r["case_ids"][0], r["refs"][0])
            r["unresolved_key"] = key
            merged[key] = r
            order.append(key)
            continue
        if sk in merged:
            m = merged[sk]
            for c in r["case_ids"]:
                if c not in m["case_ids"]:
                    m["case_ids"].append(c)
            for ref in r["refs"]:
                if ref not in m["refs"]:
                    m["refs"].append(ref)
            m["notes"] = sorted(set(m["notes"]) | set(r["notes"]))
        else:
            merged[sk] = r
            order.append(sk)
    return [merged[k] for k in order]


def _safe_output_dir(out, allow_overwrite=False):
    """V0.1.9.3（REG-033-b 同类入口排查）：输出目录及其三个固定目标不得是符号链接/非普通文件。

    只约束「本轮自己写出的目标」，不做跨目录隔离（输出根由调用方显式指定）；每次运行应使用
    独立目录，不得覆盖其他运行结果。目标已存在时默认拒绝，确需重跑用 --allow-overwrite。
    """
    out = os.path.abspath(out)
    if os.path.islink(out):
        raise ValueError("输出目录是符号链接（可能越界写入，拒绝执行）：%s" % out)
    if os.path.exists(out) and not os.path.isdir(out):
        raise ValueError("输出路径已存在且不是目录：%s" % out)
    for fname in ("records_index.jsonl", "case_scopes.json", "summary.json"):
        p = os.path.join(out, fname)
        if os.path.islink(p):
            raise ValueError("输出目标是符号链接（可能越界写入，拒绝执行）：%s" % p)
        if os.path.exists(p) and not os.path.isfile(p):
            raise ValueError("输出目标已存在且不是普通文件：%s" % p)
        if os.path.exists(p) and not allow_overwrite:
            raise ValueError("输出目标已存在，拒绝覆盖其他运行结果；请使用新的隔离目录，"
                             "或显式 --allow-overwrite：%s" % p)
    return out


def main():
    ap = argparse.ArgumentParser(description="Bug Collector 确定性预处理")
    ap.add_argument("--test-inputs", "--inputs", dest="test_inputs",
                    help="离线输入 JSON（记录/案例结构由调用方提供；通用 Skill 包不内置测试输入）")
    ap.add_argument("--records", help="通用 records.json")
    ap.add_argument("--casebook", help="可选的案例/群映射补充文件")
    ap.add_argument("--conversation-map", help='群名到 openConversationId 的 JSON 文件或内联映射，如 {"群名":"cid..."}')
    ap.add_argument("--out", required=True, help="输出目录（每次运行使用独立目录）")
    ap.add_argument("--allow-overwrite", action="store_true",
                    help="允许覆盖同一输出目录中已有结果（默认拒绝，保护其他运行结果）")
    args = ap.parse_args()
    if not args.test_inputs and not args.records:
        ap.error("必须提供 --test-inputs（或 --inputs）或 --records")

    conversation_map = dict(DEFAULT_CONVERSATION_MAP)
    if args.conversation_map:
        raw = args.conversation_map
        try:
            if os.path.exists(raw):
                with open(raw, encoding="utf-8") as f:
                    conversation_map.update(json.load(f))
            else:
                conversation_map.update(json.loads(raw))
        except Exception as e:
            print(json.dumps({"ok": False, "error": "conversation-map 读取失败: %s" % e,
                              "written": False}, ensure_ascii=False))
            return 2

    try:
        out_dir = _safe_output_dir(args.out, args.allow_overwrite)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": str(e), "written": False}, ensure_ascii=False))
        return 1
    try:
        records = merge_by_source_key(load_records(args, conversation_map))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "输入读取失败（来源不可访问或格式错误）: %s" % e,
                          "written": False}, ensure_ascii=False))
        return 2
    os.makedirs(out_dir, exist_ok=True)

    scopes = {}
    unresolved = []
    with open(os.path.join(out_dir, "records_index.jsonl"), "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            for c in r["case_ids"]:
                scopes.setdefault(c, []).append(r.get("source_key") or r.get("unresolved_key"))
            if r.get("unresolved_key"):
                unresolved.append(r["unresolved_key"])

    with open(os.path.join(out_dir, "case_scopes.json"), "w", encoding="utf-8") as f:
        json.dump(scopes, f, ensure_ascii=False, indent=2, sort_keys=True)

    summary = {
        "generated_at": datetime.now(CST).isoformat(),
        "record_count": len(records),
        "case_count": len(scopes),
        "unresolved_identity_count": len(unresolved),
        "unresolved_keys": unresolved,
        "by_source": {},
        "by_precision": {},
        "sender_quality": {},
        "notes": {},
    }
    for r in records:
        summary["by_source"][r["source"]] = summary["by_source"].get(r["source"], 0) + 1
        summary["by_precision"][r["time_precision"]] = summary["by_precision"].get(r["time_precision"], 0) + 1
        summary["sender_quality"][r["sender_quality"]] = summary["sender_quality"].get(r["sender_quality"], 0) + 1
        for n in r["notes"]:
            summary["notes"][n] = summary["notes"].get(n, 0) + 1
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2, sort_keys=True)

    print(json.dumps({"ok": True, "records": len(records), "cases": len(scopes),
                      "unresolved": len(unresolved), "out": out_dir},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
