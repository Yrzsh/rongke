# -*- coding: utf-8 -*-
"""aitypeset · AI 格式诊断与确定性自修复引擎（零第三方依赖）。

解决 AI 写完稿件后最易卡壳的格式化问题：
  · 零号引言（## 0 引言）、章号断档（1 → 3）、标题跳级；
  · 引注编号未按首现顺序（[3] 先于 [1]）与参考文献条目错位；
  · 文献表混入过程说明或〔库·kb...〕内部标注；
  · 图题在图前 / 表题在表后、粗体题注、图表编号跳号。
"""
from __future__ import annotations

import copy
import html as _html
import re
from typing import Any

from . import engine as _eng
from .styles import STYLES

_RE_CITE_BRACKET = re.compile(r"(\[|〔)\s*(\d+(?:\s*[-,，]\s*\d+)*)\s*(\]|〕)")
_RE_INTERNAL_DOCID = re.compile(
    r"[ \t]*(?:"
    r"〔(?:本)?库[·\s]*[A-Za-z0-9_.\-]+(?:\s+p\.?\s*[\d,\-–\s]+)?〕"
    r"|[（(](?:本机|本地)?库(?:内条目)?[·\s:：]*kb[0-9a-z]+(?:[,，\s]*p\.?\s*[\d,\-–\s]+)?[)）]"
    r"|[（(]?\bdoc_id\s*[:：]\s*kb[0-9a-z]+\b[)）]?"
    r"|[\[〔]kb[0-9a-z]{6,}[\]〕]"
    r")[ \t]*[。.]?",
    re.I,
)
_RE_PROCESS_NOTE = re.compile(
    r"(?:说明[:：].{0,60}(?:文献库|litkb|核验|检索|doc_id)"
    r"|^[ \t]*>[ \t]*[^\n]*(?:首次出现顺序|doc_id|litkb|verify_citation|kb_bibtex|kb_read|核验|文献库|本地库)"
    r"|(?:本综述|全部\s*\d+\s*条|每条均附).{0,60}(?:参考文献表|doc_id|kb_bibtex|kb_read|verify_citation|litkb))",
    re.I | re.M,
)
_REF_NON_NAME_SUFFIX = frozenset({
    "研究", "分析", "综述", "进展", "育种", "方法", "应用", "初探", "培养",
    "制备", "筛选", "鉴定", "调控", "比较", "概述", "技术", "表达", "优化",
    "选育", "实验", "策略", "机制", "现状", "概况", "问题", "探讨", "影响",
    "作用", "特征", "规律", "评价", "测定", "动态", "模型", "体系", "系统",
})


def _fmt_en_author(raw_name: str) -> str:
    s = re.sub(r"\s+", " ", str(raw_name or "").strip().strip(".,;"))
    if not s:
        return ""
    if "," in s:
        parts = [p.strip() for p in s.split(",", 1)]
        surname = parts[0]
        given = parts[1] if len(parts) > 1 else ""
        inits = " ".join(
            re.sub(r"[^A-Za-z]", "", tk)[0].upper()
            for tk in re.split(r"[\s\-]+", given) if re.sub(r"[^A-Za-z]", "", tk)
        )
        return f"{surname} {inits}".strip()
    tokens = s.split()
    if len(tokens) >= 2 and all(len(re.sub(r"[^A-Za-z]", "", t)) <= 2 and t.replace(".", "").isupper() for t in tokens[1:]):
        inits = " ".join(t.replace(".", "").upper() for t in tokens[1:])
        return f"{tokens[0]} {inits}".strip()
    if len(tokens) >= 2 and "-" not in tokens[-1]:
        surname = tokens[-1]
        inits = " ".join(
            re.sub(r"[^A-Za-z]", "", tk)[0].upper()
            for part in tokens[:-1] for tk in re.split(r"[\-]+", part)
            if re.sub(r"[^A-Za-z]", "", tk)
        )
        return f"{surname} {inits}".strip() if inits else s
    return s


def _norm_ref_authors(raw: str) -> str:
    s = str(raw or "").strip().rstrip(".。")
    if not s:
        return ""
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", s))
    had_etc = bool(re.search(r"(?:^|[,，、\s]|(?<=[\u4e00-\u9fff]))(?:等|et\s+al\.?)$", s, re.I))
    s_clean = re.sub(r"[,，、\s]*(?:等|et\s+al\.?)\s*$", "", s, flags=re.I).strip()
    if " and " in s_clean.lower() and not has_cjk:
        parts = [p.strip() for p in re.split(r"\s+and\s+", s_clean, flags=re.I) if p.strip()]
        norm_parts = [_fmt_en_author(p) for p in parts if p]
    else:
        s_clean = s_clean.replace("、", ",").replace("，", ",").replace("；", ",").replace(";", ",")
        if "," not in s_clean and re.fullmatch(r"[\u4e00-\u9fff]{2,4}(?:\s+[\u4e00-\u9fff]{2,4})+", s_clean):
            parts = s_clean.split()
        else:
            parts = [p.strip() for p in s_clean.split(",") if p.strip()]
        norm_parts = [p if has_cjk else _fmt_en_author(p) for p in parts if p]
    if not norm_parts:
        return ""
    truncated = len(norm_parts) > 3 or had_etc
    out = ", ".join(norm_parts[:3])
    if truncated:
        out += ", 等" if has_cjk else ", et al"
    return out


def _norm_gbt_ref(body: str) -> str:
    t = str(body or "").strip()
    if not t:
        return ""
    t = _html.unescape(t)
    t = re.sub(r"</?(?:i|em|b|strong|sub|sup|jats:[a-z]+)\b[^>]*>", "", t, flags=re.I)
    t = _RE_INTERNAL_DOCID.sub("", t).strip()
    t = re.sub(r"[（(]\s*[)）]", "", t).strip()
    doi_str = ""
    m_doi = re.search(
        r"(?:(?:\bdoi\s*[:：]\s*)?https?://(?:dx\.)?doi\.org/|\bdoi\s*[:：]\s*)(10\.\d{4,9}/[^\s,，;；)）\]】]+)",
        t, re.I,
    )
    if m_doi:
        doi_str = m_doi.group(1).rstrip(".,;；。)")
        t = (t[:m_doi.start()] + " " + t[m_doi.end():]).strip()
    t = re.sub(r"\s*．\s*", ". ", t)
    t = re.sub(r"\s*，\s*", ", ", t)
    t = re.sub(r"\s*：\s*", ": ", t)
    t = re.sub(r"\s*。\s*", ". ", t)
    t = re.sub(r"\s*\.\s*,\s*", ". ", t)
    t = re.sub(r"\s*[\[［](J|D|M|C|P|R|S|EB/OL)[\]］]", r"[\1]", t, flags=re.I)
    t = re.sub(r"\[(J|D|M|C|P|R|S|EB/OL)\]\s*\.\s*\.+", r"[\1].", t, flags=re.I)
    t = re.sub(r"\s{2,}", " ", t).strip()

    m_first_dot = re.match(r"^([^.\[\]]+?)\.\s+(.+)$", t)
    looks_title_auth = bool(
        m_first_dot
        and len(m_first_dot.group(1).strip()) >= 12
        and "," not in m_first_dot.group(1)
        and " and " not in m_first_dot.group(1).lower()
        and re.search(r"\s+[\u4e00-\u9fff]{2,4}$", m_first_dot.group(1).strip())
    )
    has_prefix_author = bool(
        m_first_dot
        and len(m_first_dot.group(1).strip()) <= 80
        and not looks_title_auth
        and re.match(r"^[A-Za-z\u4e00-\u9fff*「\"“]", m_first_dot.group(2))
    )
    if not has_prefix_author:
        m_tail = re.match(
            r"^(.{6,}?)\s+([\u4e00-\u9fff]{2,4})(\[(?:J|D|M|C|P|R)\])?((?:\.\s*|\s*,\s*).*)?$",
            t,
        )
        if m_tail:
            th, ca = m_tail.group(1).strip(), m_tail.group(2)
            tag, rt = m_tail.group(3) or "", (m_tail.group(4) or "").strip()
            if ca[-2:] not in _REF_NON_NAME_SUFFIX and not re.search(r"[（(]\d+$", th):
                if any(k in rt for k in ("学位论文", "硕士", "博士", "大学")):
                    tag = tag or "[D]"
                if rt.startswith(","):
                    rt = ". " + rt[1:].lstrip()
                t = f"{ca}. {th}{tag}{rt}"

    if ("学位论文" in t or "硕士论文" in t or "博士论文" in t) and "[D]" not in t:
        if "[J]" in t:
            t = t.replace("[J]", "[D]", 1)
        else:
            t = re.sub(r"\.\s+([^\.]*(?:大学|学院|研究院)[^\.]*?(?:硕士|博士)?学位论文)", r"[D]. \1", t, count=1)
    t = re.sub(r"\[J\]\.\s*(?=(?:19|20)\d{2}\b)", ". ", t)

    mh = re.match(r"^([^.\[\]]{2,100}?)\.\s+(.+)$", t)
    if mh:
        ap, rp = mh.group(1), mh.group(2)
        if not any(w in ap for w in ("研究", "进展", "分析", "综述", "制备", "育种", "Characterization", "Genome", "Isolation", "Enhancement")):
            na = _norm_ref_authors(ap)
            if na:
                t = f"{na}. {rp}"
    t = re.sub(r"\.{2,}", ".", t).strip()
    if t and not t.endswith((".", "!", "?")):
        t += "."
    if doi_str:
        t = f"{t} DOI: {doi_str}"
    return t
_RE_CAP_START = re.compile(
    r"^\s*(?:\*\*)?(图|表|Figure|Table)\s*(\d+)(\*\*)?([\s　:：、.．]*)(.*?)\s*$",
    re.I,
)
_RE_ZERO_TEXT = re.compile(r"^0\s*(引言|绪论|前言|导言)\s*$")


def _expand_nums(spec: str) -> list[int]:
    out: list[int] = []
    for part in re.split(r"[,，]", spec):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b and b - a <= 50:
                out.extend(range(a, b + 1))
            else:
                out.append(a)
        elif part.isdigit():
            out.append(int(part))
    return out


def _format_nums(nums: list[int]) -> str:
    """把 [1, 2, 3, 5] 压缩成 '1-3,5'，保持学术习惯。"""
    if not nums:
        return ""
    uniq = sorted(set(nums))
    runs: list[list[int]] = []
    for n in uniq:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    parts = [f"{r[0]}-{r[-1]}" if len(r) >= 3 else ",".join(str(x) for x in r)
             for r in runs]
    return ",".join(parts)


def diagnose(state: dict) -> dict[str, Any]:
    """只读诊断排版与体例状态，返回结构化 issues 与可执行 `suggested_ops`。"""
    blocks = state.get("blocks") or []
    meta = state.get("meta") or {}
    style = str(state.get("style") or "journal-cn")
    st = STYLES.get(style, STYLES["journal-cn"])

    issues: list[dict] = []
    suggested_ops: list[dict] = []

    def add(code: str, level: str, detail: str, bid: str = "", fix: str = "") -> None:
        issues.append({"code": code, "level": level, "bid": bid,
                       "detail": detail, "fix": fix})

    # 1. 前置字段
    has_abs = bool(meta.get("abstract")) or any(b.get("role") == "abstract" for b in blocks)
    has_kw = bool(meta.get("keywords")) or any(b.get("role") == "keywords" for b in blocks)
    if not has_abs:
        add("MISSING_ABSTRACT", "soft", "缺少摘要（meta.abstract 或 abstract 块）",
            fix="用 set_meta 补充 abstract")
        suggested_ops.append({"op": "set_meta", "abstract": "<补充论文摘要>",
                              "reason": "补全论文摘要"})
    if not has_kw:
        add("MISSING_KEYWORDS", "soft", "缺少关键词（meta.keywords 或 keywords 块）",
            fix="用 set_meta 补充 keywords")

    # 2. 标题与章号
    headings = [b for b in blocks if b.get("role") == "heading"]
    prev_lvl = 0
    h1_hints: list[int] = []
    for b in headings:
        lvl = int(b.get("level") or 1)
        txt = str(b.get("text") or "").strip()
        nh = str(b.get("n_hint") or "").strip()
        if nh == "0" or _RE_ZERO_TEXT.match(txt):
            add("ZERO_CHAPTER", "hard", f"引言不该编零号：`{nh + ' ' if nh else ''}{txt}`",
                bid=str(b.get("id") or ""), fix="去掉 0 号，保留不编号引言")
        if prev_lvl and lvl - prev_lvl > 1:
            add("LEVEL_JUMP", "soft", f"标题 `{txt}` 从 H{prev_lvl} 跳到 H{lvl}",
                bid=str(b.get("id") or ""), fix="调整 heading.level")
        prev_lvl = lvl
        if lvl == 1 and nh.isdigit() and nh != "0":
            h1_hints.append(int(nh))
    if h1_hints and h1_hints != list(range(1, len(h1_hints) + 1)):
        add("CHAPTER_NUMBER", "hard", f"正文章号不连续：{h1_hints}",
            fix="执行 auto_fix 重排章号为连续 1..N")

    # 3. 参考文献与正文引注
    refs = [b for b in blocks if b.get("role") == "ref_entry"]
    body_blocks = [b for b in blocks if b.get("role") not in ("ref_entry", "note")]
    seen_cites: list[int] = []
    for b in body_blocks:
        txt = str(b.get("text") or "")
        for m in _RE_CITE_BRACKET.finditer(txt):
            for n in _expand_nums(m.group(2)):
                if n not in seen_cites:
                    seen_cites.append(n)
    if not refs and seen_cites:
        add("MISSING_REFS", "hard", "正文有引注但缺少参考文献条目（ref_entry）",
            fix="补充 ref_entry 参考文献条目")
    if refs:
        ref_nums = [int(r.get("n") or (idx + 1)) for idx, r in enumerate(refs)]
        if ref_nums != list(range(1, len(refs) + 1)):
            add("REF_NUMBER", "hard", f"参考文献条目编号不连续：{ref_nums[:10]}",
                fix="执行 auto_fix 统一参考文献编号")
        for r in refs:
            rt = str(r.get("text") or "")
            if _RE_INTERNAL_DOCID.search(rt):
                add("INTERNAL_DOCID", "hard", f"文献条目含内部标注：`{rt[:40]}`",
                    bid=str(r.get("id") or ""), fix="执行 auto_fix 清除〔库·...〕内部标注")
            if _RE_PROCESS_NOTE.search(rt):
                add("PROCESS_NOTE_IN_REFS", "hard", f"文献表混入过程说明：`{rt[:40]}`",
                    bid=str(r.get("id") or ""), fix="执行 auto_fix 移除过程说明")
        out_range = [n for n in seen_cites if n > len(refs) or n <= 0]
        if out_range:
            add("CITE_OUT_OF_RANGE", "hard", f"正文引注编号 {out_range} 超出参考文献总数 {len(refs)}",
                fix="核对引注编号或补全参考文献")
        valid_cites = [n for n in seen_cites if 1 <= n <= len(refs)]
        if valid_cites and valid_cites != list(range(1, len(valid_cites) + 1)):
            add("CITE_UNORDERED", "hard",
                f"引注未按首现顺序连续递增：首现序 {valid_cites[:12]}",
                fix="执行 auto_fix 按首现顺序重排引注并同步参考文献序")
        unused = [n for n in range(1, len(refs) + 1) if n not in set(valid_cites)]
        if unused:
            add("UNUSED_REF", "soft", f"参考文献未被正文引用：{unused[:8]}",
                fix="确认是否漏引或移除冗余条目")

    for b in blocks:
        if b.get("role") in ("paragraph", "note") and _RE_PROCESS_NOTE.search(str(b.get("text") or "")):
            add("PROCESS_NOTE_IN_REFS", "hard", "正文中混入文献库过程说明段落",
                bid=str(b.get("id") or ""), fix="执行 auto_fix 清除过程说明")

    # 4. 题注位置与编号
    cap_cfg = st.get("caption") or {}
    for i in range(len(blocks) - 1):
        a, b = blocks[i], blocks[i + 1]
        if cap_cfg.get("figure") == "below" and a["role"] == "caption" and b["role"] == "figure":
            add("CAPTION_ORDER", "soft", "图题注排在图前，按体例应置于图下",
                bid=str(a.get("id") or ""), fix="执行 auto_fix 自动归位")
        if cap_cfg.get("table") == "above" and a["role"] == "table" and b["role"] == "caption":
            add("CAPTION_ORDER", "soft", "表题注排在表后，按体例应置于表上",
                bid=str(b.get("id") or ""), fix="执行 auto_fix 自动归位")

    fig_nums: list[int] = []
    tab_nums: list[int] = []
    for b in blocks:
        if b.get("role") == "caption":
            t = str(b.get("text") or "")
            if t.strip().startswith("**"):
                add("CAPTION_BOLD", "soft", f"题注含粗体包裹：`{t[:30]}`",
                    bid=str(b.get("id") or ""), fix="执行 auto_fix 去掉粗体")
            mc = _RE_CAP_START.match(t)
            if mc:
                k, num = mc.group(1), int(mc.group(2))
                if k in ("图", "Figure", "figure"):
                    fig_nums.append(num)
                else:
                    tab_nums.append(num)
    if fig_nums and fig_nums != list(range(1, len(fig_nums) + 1)):
        add("CAPTION_NUMBER", "soft", f"图题编号不连续：{fig_nums}",
            fix="执行 auto_fix 重排图号")
    if tab_nums and tab_nums != list(range(1, len(tab_nums) + 1)):
        add("CAPTION_NUMBER", "soft", f"表题编号不连续：{tab_nums}",
            fix="执行 auto_fix 重排表号")

    hard = sum(1 for i in issues if i["level"] == "hard")
    soft = sum(1 for i in issues if i["level"] == "soft")
    fixable_codes = {
        "ZERO_CHAPTER", "CHAPTER_NUMBER", "REF_NUMBER", "INTERNAL_DOCID",
        "PROCESS_NOTE_IN_REFS", "CITE_UNORDERED", "CAPTION_ORDER",
        "CAPTION_BOLD", "CAPTION_NUMBER",
    }
    if any(i["code"] in fixable_codes for i in issues):
        suggested_ops.insert(0, {
            "op": "auto_fix",
            "reason": "一键确定性修复章号/零号引言/引注首现顺序/题注顺序与内部标注",
        })
    score = max(0, 100 - hard * 20 - soft * 5)
    return {
        "ok": hard == 0,
        "score": score,
        "hard": hard,
        "soft": soft,
        "issues": issues,
        "suggested_ops": suggested_ops,
    }


def auto_fix(state: dict, *, fix_citations: bool = True,
             fix_chapters: bool = True, fix_captions: bool = True,
             fix_refs: bool = True) -> tuple[dict, list[str]]:
    """确定性无损修复格式化与编号问题，幂等、不虚构正文。"""
    draft = copy.deepcopy(state)
    blocks = draft.get("blocks") or []
    style = str(draft.get("style") or "journal-cn")
    st = STYLES.get(style, STYLES["journal-cn"])
    changes: list[str] = []

    # 1. 清除过程说明块 & 条目内部标注 & GB/T 7714 条目规范化
    if fix_refs:
        kept: list[dict] = []
        rm_note = 0
        strip_id = 0
        gbt_n = 0
        for b in blocks:
            txt = str(b.get("text") or "")
            if b.get("role") in ("paragraph", "ref_entry", "note") and _RE_PROCESS_NOTE.search(txt):
                rm_note += 1
                continue
            if b.get("role") == "ref_entry":
                cleaned, k = _RE_INTERNAL_DOCID.subn("", txt)
                if k:
                    strip_id += k
                normed = _norm_gbt_ref(cleaned.strip())
                if normed and normed != cleaned.strip():
                    gbt_n += 1
                if k or (normed and normed != cleaned.strip()):
                    b = dict(b, text=normed or cleaned.strip())
            kept.append(b)
        if rm_note:
            changes.append(f"移除文献库过程说明 ×{rm_note}")
        if strip_id:
            changes.append(f"清除文献条目内部标注 ×{strip_id}")
        if gbt_n:
            changes.append(f"参考文献 GB/T 7714 规范化 ×{gbt_n}")
        blocks = kept

    # 2. 引言去零号 & 章号连续化
    if fix_chapters:
        zero_cnt = 0
        chap_cnt = 0
        h1_seq = 0
        for b in blocks:
            if b.get("role") != "heading":
                continue
            txt = str(b.get("text") or "").strip()
            nh = str(b.get("n_hint") or "").strip()
            if nh == "0" or _RE_ZERO_TEXT.match(txt):
                b.pop("n_hint", None)
                b["text"] = _RE_ZERO_TEXT.sub(r"\1", txt)
                b["unnumbered"] = True
                zero_cnt += 1
                continue
            if int(b.get("level") or 1) == 1 and not b.get("unnumbered") \
                    and txt.lower() not in _eng._UNNUMBERED_H1:
                h1_seq += 1
                if nh and nh != str(h1_seq):
                    b["n_hint"] = str(h1_seq)
                    chap_cnt += 1
        if zero_cnt:
            changes.append(f"引言去零号 ×{zero_cnt}")
        if chap_cnt:
            changes.append(f"章号连续重排 ×{chap_cnt}")

    # 3. 题注位置归位、去粗体、编号连续（同步替换正文呼应）
    if fix_captions:
        ordered = _eng.order_blocks(blocks, st)
        if [b.get("id") for b in ordered] != [b.get("id") for b in blocks]:
            changes.append("按体例归位图表题注顺序")
            blocks = ordered
        fig_i = 0
        tab_i = 0
        fig_map: dict[int, int] = {}
        tab_map: dict[int, int] = {}
        cap_bold_n = 0
        for b in blocks:
            if b.get("role") != "caption":
                continue
            t = str(b.get("text") or "").strip()
            if t.startswith("**") and "**" in t[2:]:
                t = re.sub(r"\*\*(.+?)\*\*", r"\1", t).strip()
                cap_bold_n += 1
            mc = _RE_CAP_START.match(t)
            if mc:
                k, old_n, title_tail = mc.group(1), int(mc.group(2)), mc.group(5).strip()
                is_fig = k.lower() in ("图", "figure")
                if is_fig:
                    fig_i += 1
                    new_n = fig_i
                    if old_n != new_n:
                        fig_map[old_n] = new_n
                    prefix = "Figure" if k.lower() == "figure" else "图"
                else:
                    tab_i += 1
                    new_n = tab_i
                    if old_n != new_n:
                        tab_map[old_n] = new_n
                    prefix = "Table" if k.lower() == "table" else "表"
                sep = " " if prefix in ("Figure", "Table") else "　"
                new_t = f"{prefix} {new_n}{sep}{title_tail}" if title_tail else f"{prefix} {new_n}"
                if new_t != b.get("text"):
                    b["text"] = new_t
                    b["n_hint"] = new_n
        if cap_bold_n:
            changes.append(f"去掉题注粗体 ×{cap_bold_n}")
        if fig_map or tab_map:
            changes.append(f"重排图表编号（图×{len(fig_map)} 表×{len(tab_map)}）")
            for b in blocks:
                if b.get("role") == "paragraph":
                    pt = str(b.get("text") or "")
                    if fig_map:
                        pt = re.sub(r"(图|Figure)\s*(\d+)",
                                    lambda m: f"{m.group(1)}{' ' if m.group(1) == 'Figure' else ' '}{fig_map.get(int(m.group(2)), int(m.group(2)))}",
                                    pt)
                    if tab_map:
                        pt = re.sub(r"(表|Table)\s*(\d+)",
                                    lambda m: f"{m.group(1)} {tab_map.get(int(m.group(2)), int(m.group(2)))}",
                                    pt)
                    b["text"] = pt

    # 4. 正文引注按首现顺序重排 + 同步重排 ref_entry
    if fix_citations:
        refs = [b for b in blocks if b.get("role") == "ref_entry"]
        ref_by_n: dict[int, dict] = {}
        for idx, r in enumerate(refs):
            rn = int(r.get("n") or (idx + 1))
            ref_by_n[rn] = r
        order_seen: list[int] = []
        for b in blocks:
            if b.get("role") in ("ref_entry", "note"):
                continue
            for m in _RE_CITE_BRACKET.finditer(str(b.get("text") or "")):
                for n in _expand_nums(m.group(2)):
                    if n in ref_by_n and n not in order_seen:
                        order_seen.append(n)
        for rn in sorted(ref_by_n):
            if rn not in order_seen:
                order_seen.append(rn)
        cite_map = {old_n: new_n for new_n, old_n in enumerate(order_seen, 1)}
        need_remap = any(k != v for k, v in cite_map.items())
        if need_remap and refs:
            for b in blocks:
                if b.get("role") in ("ref_entry", "note"):
                    continue
                txt = str(b.get("text") or "")

                def repl_cite(m):
                    nums = _expand_nums(m.group(2))
                    mapped = [cite_map.get(n, n) for n in nums]
                    return f"[{_format_nums(mapped)}]"

                b["text"] = _RE_CITE_BRACKET.sub(repl_cite, txt)

            non_refs = [b for b in blocks if b.get("role") != "ref_entry"]
            new_refs = []
            for new_n, old_n in enumerate(order_seen, 1):
                rb = dict(ref_by_n[old_n])
                rb["n"] = new_n
                new_refs.append(rb)
            first_ref_idx = next((i for i, b in enumerate(blocks)
                                  if b.get("role") == "ref_entry"), len(non_refs))
            # 保持 ref_entry 放在原来参考文献标题之后
            prefix_non = [b for i, b in enumerate(blocks)
                          if b.get("role") != "ref_entry" and i < first_ref_idx]
            suffix_non = [b for i, b in enumerate(blocks)
                          if b.get("role") != "ref_entry" and i > first_ref_idx]
            blocks = prefix_non + new_refs + suffix_non
            changes.append(f"按首现顺序重排引注并同步文献表（{len(new_refs)} 条）")
        elif refs:
            # 即使无需换序，也确保 ref_entry 的 n 从 1 连续
            ren_n = 0
            for idx, b in enumerate(b for b in blocks if b.get("role") == "ref_entry"):
                if b.get("n") != idx + 1:
                    b["n"] = idx + 1
                    ren_n += 1
            if ren_n:
                changes.append(f"补齐参考文献连续编号 ×{ren_n}")

    # 5. 清理行尾空白
    ws_n = 0
    for b in blocks:
        old_t = str(b.get("text") or "")
        new_t = "\n".join(ln.rstrip() for ln in old_t.splitlines()).strip()
        if new_t != old_t and new_t:
            b["text"] = new_t
            ws_n += 1
    if ws_n:
        changes.append(f"清理块空白 ×{ws_n}")

    draft["blocks"] = _eng.assign_block_ids(blocks)
    return draft, changes
