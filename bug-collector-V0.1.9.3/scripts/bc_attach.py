#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bc_attach.py — 附件引用识别与提取（V0.1.9.3，REG-012/013 共享实现）

预处理器（bc_preprocess.py）与校验器（bc_validate.py）共用本模块，避免两套正则漂移。
本模块只识别「引用」是否存在及其原始取值，不判断附件实体是否已取得；附件实体缺失仍由
evidence_gap / ATT-001 留痕。

V0.1.9.3 修正：
  * 去掉「只有键、没有值」也会命中的分支（如 `mediaId=`），空键不再被当作附件引用；
  * 裸 `@媒体ID` 要求前面不是邮箱/账号字符，避免把 `user@verylongdomain` 误识别为附件；
  * 裸 ID 还必须至少含一个数字或大写字母，降低长英文单词/英文人名误判；
  * 键值提取与裸 ID 提取共用同一套取值规则，键值重叠时按 (type, value) 去重。

只依赖 Python 标准库。
"""
import re

# 显式附件键：mediaId / media_id / media id / fileId / file_id / resource_refs /
# attachment_id / attach_id / downloadId / spaceId（大小写不敏感）
ATTACH_KEY = r"(?:media[_ ]?id|file[_ ]?id|resource[_ ]?refs|attach(?:ment)?[_ ]?id|downloadId|spaceId)"
_VALUE = r"[\w+/=\-]{4,}"

# 键值形式：key=value / key：@value；值必须真实存在（>=4 字符），空键不再命中。
# 负向前瞻排除「mediaId= fileId：」这类把下一个键名当成值的情况。
EXTRACT_KEYED = re.compile(
    r"(?P<key>" + ATTACH_KEY + r")\s*[=:：]\s*@?(?!" + ATTACH_KEY + r"\s*[=:：])(?P<val>" + _VALUE + r")",
    re.I)

# 裸 @媒体ID：前面不能是邮箱/账号字符（避免 user@example.com 一类误判），
# 取值至少 12 字符，且后面不能继续是 ID 字符（避免截断匹配）。
_BARE = r"(?<![\w.+\-])@(?P<val>[A-Za-z0-9][A-Za-z0-9+/=\-]{11,})(?![A-Za-z0-9+/=\-])"
EXTRACT_BARE = re.compile(_BARE)

# 仅判定「是否存在引用」时使用的组合正则。注意：裸 @ 的弱命中还要经过
# has_attachment_ref_text() 的强度过滤，不能只用本正则直接下结论。
ATTACH_REF_RE = re.compile(
    r"(?:" + ATTACH_KEY + r")\s*[=:：]\s*@?(?!" + ATTACH_KEY + r"\s*[=:：])" + _VALUE +
    r"|" + _BARE, re.I)

_PLACEHOLDERS = {"", "-", "—", "无", "n/a", "na", "none", "null", "未提供"}


def _strong_bare_value(val):
    """裸 @ 值至少含一个数字或大写字母，降低英文单词/英文人名误判。"""
    return any(ch.isdigit() or ch.isupper() for ch in val or "")


def extract_attachment_refs(text, message_ref=None):
    """把正文中的附件引用提取为 resource_refs 条目（含 type/value/source/raw/message_ref）。

    只提取引用，不据此认定附件实体已获取。返回列表顺序稳定（先键值、后裸 ID），按
    (type, value) 去重。
    """
    refs = []
    seen = set()

    def _add(typ, val, raw):
        key = (typ, val)
        if key in seen:
            return
        seen.add(key)
        refs.append({"type": typ, "value": val, "source": "text_inline",
                     "raw": raw, "message_ref": message_ref})

    text = text or ""
    for m in EXTRACT_KEYED.finditer(text):
        k = m.group("key").lower()
        typ = "fileId" if "file" in k else ("mediaId" if "media" in k else "rawId")
        _add(typ, m.group("val"), m.group(0))
    for m in EXTRACT_BARE.finditer(text):
        val = m.group("val")
        if not _strong_bare_value(val):
            continue
        _add("mediaId", val, m.group(0))
    return refs


def has_attachment_ref_text(text):
    """正文中是否存在可信的附件引用（键值命中，或强度足够的裸 @媒体ID）。"""
    text = text or ""
    if EXTRACT_KEYED.search(text):
        return True
    for m in EXTRACT_BARE.finditer(text):
        if _strong_bare_value(m.group("val")):
            return True
    return False


def has_attachment_ref_record(rec):
    """记录是否存在附件引用：输入自带 resource_refs 非空，或正文命中附件引用。"""
    if not rec:
        return False
    refs = rec.get("resource_refs")
    if isinstance(refs, list) and refs:
        return True
    if isinstance(refs, str) and refs.strip():
        return True
    return has_attachment_ref_text(rec.get("text") or "")
