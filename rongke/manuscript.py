# -*- coding: utf-8 -*-
"""中文期刊综述稿件体例检查、确定性规范化与稿件台视图渲染（纯领域模块）。

本模块承载原 `caps_ext/manuscript_desk.py` 中的纯计算与视图渲染逻辑，
供 `caps_ext/manuscript_desk.py`、`typeset.py`、`readiness.py` 等直接导入，
不再经由 `sys.modules` 扫描外部常驻插件。

三条不许破：
  1. 格式判据只有一份：章节识别复刻 `web/static/reader.js` 的 `deskTocOf`，
     稿面指标取 `writing.lint()` 的实测值。
  2. 规范化是确定性的：只改无争议的格式（零号章、内部标注、过程说明），
     不重排编号、不删正文、不改引注。
  3. 只给信息，不加门：体例检查是过程反馈，不进交付硬门。
"""
from __future__ import annotations

import html
import re
from pathlib import Path

from rongke.state_store import atomic_write_text

VOICE = """【中文期刊综述 · 稿件体例（常驻插件 · 稿件台）】
交稿前按这份体例自查，改不动的如实说明，不要为了过检查改坏内容：
1. 标题层级：稿名用一级标题；各章用二级标题；小节用三级。不跳级。
2. **引言不编号**：写「## 引言」，不要写「## 0 引言」；正文各章从 1 起连续编号
   （1、2、3…），章号与大纲一致。零号章、跳号、重复号都算体例错误。
3. 稿名之下依次给「摘要：」「关键词：」；关键词用中文分号分隔，5–8 个。
4. 表题在表上方、图题在图下方，统一写「表 1　题名」「图 1　题名」；
   正文里必须各有一次呼应。图表编号连续，不重号。
5. 引注用 [n]，首现顺序递增、编号连续；参考文献表条目与正文编号一一对应，
   没有表外条目、没有漏列条目。
6. **参考文献表是给审稿人看的**：不写「以下 N 条取自本地文献库」这类过程说明，
   不在条目末尾留〔库·kb…〕等内部标注，不写检索日志；DOI 只在核验一致时填。
7. 检索范围、DOI 核验说明等过程材料另放附录文件或文末「附录」，不与正文各章同级。
8. 写完调 `manuscript_check` 看体例报告；写改、规整落盘与稿件台刷新统一走 `paper_studio`。
   以上工具只给信息，不是交付门。
"""

#: 与 reader.js:deskTocOf 同一套标题识别（本项目稿件台的唯一读法）。
_RE_MD_HEAD = re.compile(r"^(#{1,5})\s+(.+?)\s*#*$")
_RE_BRACKET_HEAD = re.compile(r"^【(.{1,28})】\s*$")
_RE_CN_CHAPTER = re.compile(r"^第[一二三四五六七八九十百]+[章节部编]")
_RE_CN_NUM = re.compile(r"^[一二三四五六七八九十]{1,3}\s*[、.．]\s*\S")
_RE_MULTI_NUM = re.compile(r"^(\d+(?:\.\d+){1,4})[\s、.．]")
_RE_PLAIN_NUM = re.compile(r"^\d{1,3}\s*[、.．]\s*\S")

_RE_CHAPTER = re.compile(r"^\s{0,3}(##)\s+(\d+)(?!\.\d)\s*[、.．]?\s*(\S.*)$")
_RE_CITE = re.compile(r"[〔\[]\s*(\d+)\s*[〕\]]")
_RE_CITE_GROUP = re.compile(
    r"[\[［〔【]\s*(\d{1,3}(?:\s*[-–—－,，、～~至]\s*\d{1,3})*)\s*[\]］〕】]"
)


def _extract_cite_nums(text: str) -> list[int]:
    """提取正文引注编号，支持 [1]、[18,19]、[18-20]、【18，19】、〔18〕 等组合形式。"""
    out: list[int] = []
    for m in _RE_CITE_GROUP.finditer(str(text or "")):
        # 跳过 markdown 链接 [1](url)
        if m.end() < len(text) and text[m.end():m.end() + 1] == "(":
            continue
        for part in re.split(r"[,，、]", m.group(1)):
            part = part.strip()
            if not part:
                continue
            rng = re.split(r"[-–—－～~至]", part)
            if len(rng) == 2 and rng[0].strip().isdigit() and rng[1].strip().isdigit():
                a, b = int(rng[0].strip()), int(rng[1].strip())
                if 0 < a <= b <= 999 and b - a <= 50:
                    out.extend(range(a, b + 1))
                else:
                    out.extend(x for x in (a, b) if 0 < x <= 999)
            elif part.isdigit() and 0 < int(part) <= 999:
                out.append(int(part))
    return out


_RE_CAPTION_LINE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(\*\*)?(表|图)\s*(\d+)\s*([　:：.．、]?)(.*)$"
)
_RE_BODY_PROSE_AFTER_FIG = re.compile(
    r"^(?:把|是|中|里|的|在|将|被|已|可|能|与|和|对|比|较|显|表|说|给|汇|列|呈|展|反|提|指|证|将|用)"
)


def _extract_captions(text: str) -> list[tuple[str, int]]:
    """识别图表题注行，排除「图 1 把这四项变化……」这类以图号开头的正文叙述句。"""
    out: list[tuple[str, int]] = []
    for ln in str(text or "").splitlines():
        m = _RE_CAPTION_LINE.match(ln)
        if not m:
            continue
        bold, kind, num, sep, rest = m.group(1), m.group(2), int(m.group(3)), m.group(4), m.group(5).strip()
        # 显式题注特征：全角空格/冒号/点/顿号分隔、或整行加粗/标题格式
        has_explicit_sep = bool(sep or bold or ln.lstrip().startswith("#"))
        if not has_explicit_sep:
            if not rest:
                continue
            if _RE_BODY_PROSE_AFTER_FIG.match(rest):
                continue
            if len(rest) > 70 and rest.endswith("。"):
                continue
        out.append((kind, num))
    return out
_RE_REF_ENTRY = re.compile(r"^[ \t]*(?:[\[［〔]\s*(\d+)\s*[\]］〕]\s*|(\d{1,3})\s*[.)）、]\s+(?!\d))\S", re.M)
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
    r"^[ \t]*(?:"
    r"说明[:：].{0,60}(?:文献库|litkb|核验|检索|doc_id)"
    r"|>[ \t]*[^\n]*(?:首次出现顺序|doc_id|litkb|verify_citation|kb_bibtex|kb_read|核验|文献库|本地库)"
    r"|(?:本综述|全部\s*\d+\s*条|每条均附).{0,60}(?:参考文献表|doc_id|kb_bibtex|kb_read|verify_citation|litkb)"
    r")[ \t]*[^\n]*$\n?",
    re.M | re.I,
)
_RE_REFS_HEAD = re.compile(
    r"^([ \t]{0,3}#{1,4}[ \t]*参考文献)[ \t]*(?:[（(][^）)\n]{1,80}[）)])?[ \t]*$",
    re.M,
)
_RE_ZERO_HEAD = re.compile(r"^(\s{0,3}#{2,4}\s+)0\s*(引言|绪论|前言|导言)\s*$", re.M)
_RE_REF_LETTER_SUFFIX = re.compile(r"[\[［〔]\s*(\d{1,3})([a-z])\s*[\]］〕]")
_DEGENERATE_MARKERS = re.compile(
    r"退化行|退化_fix|退化退化|Word Extract|_file_keys\s*=|\bdegenerate\b",
    re.I,
)
_REF_NON_NAME_SUFFIX = frozenset({
    "研究", "分析", "综述", "进展", "育种", "方法", "应用", "初探", "培养",
    "制备", "筛选", "鉴定", "调控", "比较", "概述", "技术", "表达", "优化",
    "选育", "实验", "策略", "机制", "现状", "概况", "问题", "探讨", "影响",
    "作用", "特征", "规律", "评价", "测定", "动态", "模型", "体系", "系统",
})


def _ref_block(text: str) -> tuple[list[str], int | None]:
    """定位参考文献表正文行区间，复用 `check()` 的同一套边界判定。"""
    lines = str(text or "").splitlines()
    ref_at = next((i for i, l in enumerate(lines) if _RE_REFS_HEAD.match(l)), None)
    if ref_at is None:
        return [], None
    after_refs = lines[ref_at + 1:]
    next_sec = next(
        (idx for idx, l in enumerate(after_refs)
         if re.match(r"^\s{0,3}#{1,4}\s+\S", l)),
        len(after_refs),
    )
    return after_refs[:next_sec], ref_at


def detect_degenerate_refs(text: str) -> list[str]:
    """参考文献表**坏文本**检测：不是「格式不规范」，是编辑反复失控产生的乱码。

    三类已实测出现过的退化特征：
      1. 同一条目编号上堆叠字母后缀（如 [33a]…[33z]）—— `edit_file` 对参考文献表
         反复自我修复时，模型把失败重试当成了"新条目"接着编号。
      2. 条目文本里混入「退化行/退化_fix/Word Extract」等自我标注词或代码残片——
         这些词不在本仓源码里，是模型在生成过程中自行吐出、又被当正文落盘的。
      3. 条目区域出现连续多行完全重复——同样是自我修复死循环的痕迹。
    命中任意一条即视为**不可交付**：这不是体例问题，是文献表已经不是人类语言。
    """
    ref_lines, ref_at = _ref_block(text)
    if ref_at is None:
        return []
    ref_text = "\n".join(ref_lines)
    issues: list[str] = []

    letter_suffixes: dict[str, set[str]] = {}
    for m in _RE_REF_LETTER_SUFFIX.finditer(ref_text):
        letter_suffixes.setdefault(m.group(1), set()).add(m.group(2))
    bad_bases = sorted(b for b, s in letter_suffixes.items() if len(s) >= 3)
    if bad_bases:
        issues.append(
            f"参考文献条目 {bad_bases} 出现字母后缀堆叠（如 [{bad_bases[0]}a]…[{bad_bases[0]}z]），"
            "这是编辑反复失控产生的退化文本，不是正常编号，必须删除重写。")

    if _DEGENERATE_MARKERS.search(ref_text):
        issues.append(
            "参考文献表混入了「退化行/退化_fix/Word Extract」等自我标注词或代码残片，"
            "不是真实文献条目，必须删除重写。")

    prev = None
    run = 0
    max_run = 0
    for ln in ref_text.split("\n"):
        s = ln.strip()
        if s and s == prev:
            run += 1
            max_run = max(max_run, run)
        else:
            run = 0
        prev = s
    if max_run >= 3:
        issues.append(
            f"参考文献表中有连续 {max_run + 1} 行完全重复，是生成退化导致的乱码，必须删除重写。")

    return issues


_RE_SUSPECT_GENERIC_AUTHOR = re.compile(
    r"^\s*[\[［〔]\s*(\d+)\s*[\]］〕]\s*"
    r"((?:Zhang|Wang|Li|Liu|Chen|Hu|Yang|Wu|Zhao|Zhou|Sun|Xu|Ma|Guo|He|Lin|Huang)\s+[A-Z],\s*et al\.?)"
    r"(.*)$"
)
_RE_ANONYMOUS_REF = re.compile(r"^\s*[\[［〔]\s*(\d+)\s*[\]］〕]\s*佚名\s*[.。]")
_RE_EN_REF_LINE = re.compile(r"^\s*[\[［〔]\s*(\d+)\s*[\]］〕]\s*[A-Z][A-Za-z\-]+")


def detect_suspect_authors(text: str) -> dict:
    """检测参考文献表中的批量通用单字母占位假作者（如 `Wang Y, et al.`）与集中匿名条目。"""
    ref_lines, ref_at = _ref_block(text)
    if ref_at is None:
        return {}
    en_total = 0
    suspect_nums: list[int] = []
    generic_all_nums: list[int] = []
    anonymous_nums: list[int] = []
    samples: list[str] = []
    for ln in ref_lines:
        s = ln.strip()
        if not s:
            continue
        ma = _RE_ANONYMOUS_REF.match(s)
        if ma:
            anonymous_nums.append(int(ma.group(1)))
        if _RE_EN_REF_LINE.match(s):
            en_total += 1
        mg = _RE_SUSPECT_GENERIC_AUTHOR.match(s)
        if mg:
            num = int(mg.group(1))
            rest = mg.group(3) or ""
            generic_all_nums.append(num)
            has_doi = bool(re.search(r"\b10\.\d{4,9}/", rest))
            has_vol_pages = bool(re.search(r",\s*(?:19|20)\d{2}\s*[,;:]\s*\d+", rest))
            if not has_doi and not has_vol_pages:
                suspect_nums.append(num)
                if len(samples) < 5:
                    samples.append(f"[{num}] {mg.group(2)}")
    ratio_all = (len(generic_all_nums) / en_total) if en_total else 0.0
    if len(generic_all_nums) >= 4 and ratio_all >= 0.25:
        flagged = sorted(set(suspect_nums) | set(generic_all_nums))
    elif len(suspect_nums) >= 4:
        flagged = suspect_nums
    else:
        flagged = []
    if not flagged:
        return {}
    return {
        "suspect_nums": flagged,
        "anonymous_nums": anonymous_nums,
        "en_total": en_total,
        "samples": samples,
        "message": (
            f"参考文献表检出 {len(flagged)} 条批量通用单字母占位作者"
            f"（如 {'、'.join(samples[:4]) or f'[{flagged[0]}]'}，缺真实第二/三作者及期刊卷期/DOI），"
            "疑似模型凭记忆编造；请调 `kb_bibtex`（已自动剥离摘要）或 `verify_citation(dois=...)` "
            "或 `kb_read(page_from=1, page_to=1)` 回填真实作者，严禁编造 Zhang Y / Wang Y 等占位姓名。"
        ),
    }


def toc_of(line: str):
    """复刻 reader.js 的 deskTocOf：返回 (层级, 标题) 或 None。"""
    s = str(line or "").strip()
    m = _RE_MD_HEAD.match(s)
    if m:
        return min(len(m.group(1)), 4), m.group(2).strip()
    m = _RE_BRACKET_HEAD.match(s)
    if m:
        return 1, m.group(1)
    if len(s) <= 40 and _RE_CN_CHAPTER.match(s):
        return 1, s
    if len(s) <= 40 and _RE_CN_NUM.match(s):
        return 1, s
    if len(s) <= 50:
        m = _RE_MULTI_NUM.match(s)
        if m:
            return min(len(m.group(1).split(".")), 4), s
    if len(s) <= 50 and _RE_PLAIN_NUM.match(s):
        return 1, s
    return None


def _lint_metrics(text: str) -> dict:
    """稿面指标只取 writing.lint() —— 与交付门同一份数据源。"""
    try:
        from rongke.writing import lint
        rep = lint(text)
        m = rep.to_dict().get("metrics") or {}
        return {k: m.get(k) for k in
                ("chars", "chars_eq", "paragraphs", "sentences", "citations",
                 "cite_numbers", "refs_n", "has_refs", "cliche_hits")
                if k in m}
    except Exception:  # noqa: BLE001 - 拿不到就如实留空，不假装算过
        return {}


def check(text: str) -> dict:
    """读回一份体例报告。**只判格式，不判科学结论、不改稿**。"""
    t = str(text or "")
    lines = t.splitlines()
    issues: list[dict] = []

    def add(code, level, line, detail):
        issues.append({"code": code, "level": level, "line": line,
                       "detail": detail})

    chapters: list[dict] = []
    for i, line in enumerate(lines, 1):
        h = toc_of(line)
        if h:
            chapters.append({"line": i, "level": h[0], "title": h[1]})
        m = _RE_ZERO_HEAD.match(line)
        if m:
            add("ZERO_CHAPTER", "hard", i,
                f"引言不该编零号：{line.strip()!r} → 改成「{m.group(1).strip()} {m.group(2)}」")

    if not re.search(r"^\s*(?:\*\*)?摘要(?:\*\*)?\s*[:：]", t, re.M):
        add("MISSING_ABSTRACT", "soft", 0, "缺「摘要：」")
    if not re.search(r"^\s*(?:\*\*)?关键词(?:\*\*)?\s*[:：]", t, re.M):
        add("MISSING_KEYWORDS", "soft", 0, "缺「关键词：」")

    heads = [c for c in chapters if c["level"] == 2]
    nums = [int(m.group(2)) for c in heads
            for m in [_RE_CHAPTER.match(lines[c["line"] - 1])] if m]
    if nums:
        expect = list(range(1, len(nums) + 1))
        if nums != expect:
            add("CHAPTER_NUMBER", "hard", 0,
                f"正文章号应从 1 起连续，实测 {nums} → 期望 {expect}")
    for i in range(1, len(chapters)):
        if chapters[i]["level"] - chapters[i - 1]["level"] > 1:
            add("LEVEL_JUMP", "soft", chapters[i]["line"],
                f"标题层级从 {chapters[i-1]['level']} 跳到 {chapters[i]['level']}")

    ref_at = next((i for i, l in enumerate(lines)
                   if _RE_REFS_HEAD.match(l)), None)
    if ref_at is None:
        add("MISSING_REFS", "hard", 0, "缺「## 参考文献」表")
        ref_text = ""
    else:
        after_refs = lines[ref_at + 1:]
        next_sec = next(
            (idx for idx, l in enumerate(after_refs)
             if re.match(r"^\s{0,3}#{1,4}\s+\S", l)),
            len(after_refs),
        )
        ref_lines = after_refs[:next_sec]
        ref_text = "\n".join(ref_lines)
        if _RE_PROCESS_NOTE.search(ref_text):
            add("PROCESS_NOTE_IN_REFS", "hard", ref_at + 1,
                "参考文献表里混入了「说明：…文献库/核验」过程说明，不该给审稿人看")
        if _RE_INTERNAL_DOCID.search(ref_text):
            add("INTERNAL_DOCID", "hard", ref_at + 1,
                "文献条目混入〔库·kb…〕/ doc_id 等内部标注，投稿前应去掉")
        for _msg in detect_degenerate_refs(t):
            add("DEGENERATE_REFS", "hard", ref_at + 1, _msg)
        _susp = detect_suspect_authors(t)
        if _susp:
            add("SUSPECT_FABRICATED_AUTHORS", "hard", ref_at + 1, _susp["message"])
        entries = [
            int(m.group(1) or m.group(2))
            for m in _RE_REF_ENTRY.finditer(ref_text)
        ]
        if entries and entries != list(range(1, len(entries) + 1)):
            add("REF_NUMBER", "hard", ref_at + 1,
                f"参考文献表编号不连续：{entries[:12]}…")
        bad_fmt = 0
        for ln in ref_lines:
            s_ln = ln.strip()
            if not s_ln or not _RE_REF_ENTRY.match(s_ln):
                continue
            if (re.match(r"^\s*(?:\d+[.)）、]|[［〔]\d+[］〕])", s_ln)
                    or "．" in s_ln
                    or re.search(r"^[\[［〔]\s*\d+\s*[\]］〕]\s*[^.]{1,40}[、，][^.]*\.\s+", s_ln)
                    or re.search(r"DOI:\s*10\.\S+\.$", s_ln, re.I)):
                bad_fmt += 1
        if bad_fmt:
            add("REF_FORMAT", "soft", ref_at + 1,
                f"参考文献表中有 {bad_fmt} 条未统一为 GB/T 7714 格式（如 [n] 编号、半角标点、作者分隔或 DOI 尾点）")
        body_text = "\n".join(lines[:ref_at])
        used = _extract_cite_nums(body_text)
        uniq = sorted(set(used))
        if entries:
            out_of_range = [n for n in uniq if n > len(entries)]
            if out_of_range:
                add("CITE_OUT_OF_RANGE", "hard", 0,
                    f"正文引注编号 {out_of_range[:8]} 超出文献表 {len(entries)} 条")
            if uniq and uniq != list(range(1, max(uniq) + 1)):
                add("CITE_GAP", "soft", 0, f"正文引注编号有断档：{uniq[:12]}…")
            unused = [n for n in range(1, len(entries) + 1) if n not in uniq]
            if unused:
                add("UNUSED_REF", "soft", 0, f"文献表里正文未引用：{unused[:8]}…")

    cap_tables = _extract_captions(t)
    for kind, group in (("表", [n for k, n in cap_tables if k == "表"]),
                        ("图", [n for k, n in cap_tables if k == "图"])):
        if group and group != list(range(1, len(group) + 1)):
            add("CAPTION_NUMBER", "soft", 0, f"{kind}题注编号不连续：{group}")
    if re.search(r"^\s*\*\*(?:表|图)\s*\d+", t, re.M):
        add("CAPTION_BOLD", "soft", 0, "图表题注用粗体包裹，建议统一为「表 1　题名」")

    return {
        "issues": issues,
        "chapters": chapters,
        "metrics": _lint_metrics(t),
        "citation_numbers": sorted(set(_extract_cite_nums(t))),
        "ref_entries": len(_RE_REF_ENTRY.findall(ref_text)),
        "captions": {"table": sum(1 for k, _ in cap_tables if k == "表"),
                     "figure": sum(1 for k, _ in cap_tables if k == "图")},
        "hard": sum(1 for x in issues if x["level"] == "hard"),
        "soft": sum(1 for x in issues if x["level"] == "soft"),
    }


def _format_en_author(raw_name: str) -> str:
    """将 BibTeX 常见 'Li-Qun Jin' 或已规范的 'Jin L Q' 统一成 GB/T 7714 英文姓名。"""
    s = re.sub(r"\s+", " ", str(raw_name or "").strip().strip(".,;"))
    if not s:
        return ""
    if "," in s:
        # "Jin, Li-Qun" or "Jin, L. Q."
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


def _normalize_authors(raw: str) -> str:
    """按 GB/T 7714-2015 统一作者分隔（, ）与 3 人截断（, 等 / , et al）。"""
    s = str(raw or "").strip().rstrip(".。")
    if not s:
        return ""
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", s))
    had_etc = bool(re.search(r"(?:^|[,，、\s]|(?<=[\u4e00-\u9fff]))(?:等|et\s+al\.?)$", s, re.I))
    s_clean = re.sub(r"[,，、\s]*(?:等|et\s+al\.?)\s*$", "", s, flags=re.I).strip()
    if " and " in s_clean.lower() and not has_cjk:
        parts = [p.strip() for p in re.split(r"\s+and\s+", s_clean, flags=re.I) if p.strip()]
        norm_parts = [_format_en_author(p) for p in parts if p]
    else:
        s_clean = s_clean.replace("、", ",").replace("，", ",").replace("；", ",").replace(";", ",")
        # "李敏 沈佳" 或单个逗号串
        if "," not in s_clean and re.fullmatch(r"[\u4e00-\u9fff]{2,4}(?:\s+[\u4e00-\u9fff]{2,4})+", s_clean):
            parts = s_clean.split()
        else:
            parts = [p.strip() for p in s_clean.split(",") if p.strip()]
        norm_parts = [p if has_cjk else _format_en_author(p) for p in parts if p]
    if not norm_parts:
        return ""
    truncated = len(norm_parts) > 3 or had_etc
    kept = norm_parts[:3]
    out = ", ".join(kept)
    if truncated:
        out += ", 等" if has_cjk else ", et al"
    return out


def normalize_ref_entry(body: str) -> str:
    """把单条参考文献正文（不含 [n] 前缀）规范为 GB/T 7714-2015 形态（幂等）。"""
    t = str(body or "").strip()
    if not t:
        return ""
    t = html.unescape(t)
    t = re.sub(r"</?(?:i|em|b|strong|sub|sup|jats:[a-z]+)\b[^>]*>", "", t, flags=re.I)
    t = _RE_INTERNAL_DOCID.sub("", t).strip()
    # 剥除残余结尾句点/空括号
    t = re.sub(r"[（(]\s*[)）]", "", t).strip()

    # 抽离 DOI，避免内部点号受标点替换影响（支持 Elsevier PII 中成对括号如 (00)00100-9）
    doi_str = ""
    m_doi = re.search(
        r"(?:(?:\bdoi\s*[:：]\s*)?https?://(?:dx\.)?doi\.org/|\bdoi\s*[:：]\s*)"
        r"(10\.\d{4,9}/(?:[^\s,，;；()（）\]】]|\([^\s()]*\))+)",
        t, re.I,
    )
    if m_doi:
        doi_str = m_doi.group(1).rstrip(".,;；。)")
        t = (t[:m_doi.start()] + " " + t[m_doi.end():]).strip()

    # 统一条目内部标点为半角 + 标准空格
    t = re.sub(r"\s*．\s*", ". ", t)
    t = re.sub(r"\s*，\s*", ", ", t)
    t = re.sub(r"\s*：\s*", ": ", t)
    t = re.sub(r"\s*。\s*", ". ", t)
    t = re.sub(r"\s*\.\s*,\s*", ". ", t)
    t = re.sub(r"\s*[\[［](J|D|M|C|P|R|S|EB/OL)[\]］]", r"[\1]", t, flags=re.I)
    t = re.sub(r"\[(J|D|M|C|P|R|S|EB/OL)\]\s*\.\s*\.+", r"[\1].", t, flags=re.I)
    t = re.sub(r"\s{2,}", " ", t).strip()

    # 检查是否存在「题名 + 空格 + 中文作者名」粘连（典型于 litkb 题录）
    m_first_dot = re.match(r"^([^.\[\]]+?)\.\s+(.+)$", t)
    prefix_looks_like_title_with_author = bool(
        m_first_dot
        and len(m_first_dot.group(1).strip()) >= 12
        and "," not in m_first_dot.group(1)
        and " and " not in m_first_dot.group(1).lower()
        and re.search(r"\s+[\u4e00-\u9fff]{2,4}$", m_first_dot.group(1).strip())
    )
    has_prefix_author = bool(
        m_first_dot
        and len(m_first_dot.group(1).strip()) <= 80
        and not prefix_looks_like_title_with_author
        and re.match(r"^[A-Za-z\u4e00-\u9fff*「\"“]", m_first_dot.group(2))
    )
    if not has_prefix_author:
        m_tail_auth = re.match(
            r"^(.{6,}?)\s+([\u4e00-\u9fff]{2,4})"
            r"(\[(?:J|D|M|C|P|R)\])?((?:\.\s*|\s*,\s*).*)?$",
            t,
        )
        if m_tail_auth:
            title_head, cand_auth = m_tail_auth.group(1).strip(), m_tail_auth.group(2)
            tail_tag = m_tail_auth.group(3) or ""
            rest_tail = (m_tail_auth.group(4) or "").strip()
            if cand_auth[-2:] not in _REF_NON_NAME_SUFFIX and not re.search(r"[（(]\d+$", title_head):
                if "学位论文" in rest_tail or "硕士" in rest_tail or "博士" in rest_tail or "大学" in rest_tail:
                    tail_tag = tail_tag or "[D]"
                if rest_tail.startswith(","):
                    rest_tail = ". " + rest_tail[1:].lstrip()
                t = f"{cand_auth}. {title_head}{tail_tag}{rest_tail}"

    # 学位论文修正：含「学位论文」但标成 [J] 或缺 [D]
    if ("学位论文" in t or "硕士论文" in t or "博士论文" in t) and "[D]" not in t:
        if "[J]" in t:
            t = t.replace("[J]", "[D]", 1)
        else:
            t = re.sub(r"\.\s+([^\.]*(?:大学|学院|研究院)[^\.]*?(?:硕士|博士)?学位论文)", r"[D]. \1", t, count=1)

    # 悬空 [J]（无期刊名直接接年份）清理
    t = re.sub(r"\[J\]\.\s*(?=(?:19|20)\d{2}\b)", ". ", t)

    # 规范化前导作者段
    m_head = re.match(r"^([^.\[\]]{2,100}?)\.\s+(.+)$", t)
    if m_head:
        auth_part, rest_part = m_head.group(1), m_head.group(2)
        if not any(w in auth_part for w in ("研究", "进展", "分析", "综述", "制备", "育种", "Characterization", "Genome", "Isolation", "Enhancement")):
            norm_a = _normalize_authors(auth_part)
            if norm_a:
                t = f"{norm_a}. {rest_part}"

    t = re.sub(r"\.{2,}", ".", t).strip()
    if t and not t.endswith((".", "!", "?")):
        t += "."
    if doi_str:
        t = f"{t} DOI: {doi_str}"
    return t


def normalize(text: str) -> tuple[str, list[str]]:
    """确定性规范化。**只改无争议的格式**，不动编号、正文与引注。"""
    t = str(text or "")
    changes: list[str] = []

    def sub(pattern, repl, label, flags=0):
        nonlocal t
        # 编译过的 pattern 不能再接 flags（re.subn 会当场抛 ValueError）；
        # 编译时的 re.M 已生效，直接走 pattern.subn。
        if hasattr(pattern, "subn"):
            new, n = pattern.subn(repl, t)
        else:
            new, n = re.subn(pattern, repl, t, flags=flags)
        if n:
            t = new
            changes.append(f"{label} ×{n}")

    # ① 用户点名的「引言前面不用写零」以及「引言不用编 1 号」
    sub(_RE_ZERO_HEAD, lambda m: f"{m.group(1)}{m.group(2)}", "引言去零号", re.M)
    sub(r"^([ \t]{0,3}#{1,4}[ \t]+)1(?:[ \t、.．]+)(引言|绪论|前言|导言)([ \t]*)$",
        lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}", "引言去一号", re.M)
    # ①b 正文章号若恰好从 2 起连续（[2, 3, ..., k]，常见于把「1 引言」改为不编号「引言」后），顺移归 1 并联动三级/四级子节
    _ref_head_m = re.search(r"^[ \t]{0,3}#{1,4}[ \t]*参考文献(?=[ \t（(\r\n]|$)", t, re.M)
    _body_end = _ref_head_m.start() if _ref_head_m else len(t)
    _body_txt = t[:_body_end]
    _lvl2_nums = [int(m.group(2)) for ln in _body_txt.splitlines() for m in [_RE_CHAPTER.match(ln)] if m]
    if _lvl2_nums and _lvl2_nums == list(range(2, len(_lvl2_nums) + 2)):
        _max_shift = _lvl2_nums[-1]
        _shifted_lines: list[str] = []
        _shift_cnt = 0
        for _ln in _body_txt.splitlines(keepends=True):
            _m2 = re.match(r"^([ \t]{0,3}##[ \t]+)(\d+)(?!\.\d)([ \t、.．]*\S.*)$", _ln)
            if _m2 and 2 <= int(_m2.group(2)) <= _max_shift:
                _new_n = int(_m2.group(2)) - 1
                _shifted_lines.append(f"{_m2.group(1)}{_new_n}{_m2.group(3)}" + ("\n" if _ln.endswith("\n") and not _m2.group(3).endswith("\n") else ""))
                _shift_cnt += 1
                continue
            _m3 = re.match(r"^([ \t]{0,3}#{3,4}[ \t]+)(\d+)(\.\d+.*)$", _ln)
            if _m3 and 2 <= int(_m3.group(2)) <= _max_shift:
                _new_n = int(_m3.group(2)) - 1
                _shifted_lines.append(f"{_m3.group(1)}{_new_n}{_m3.group(3)}" + ("\n" if _ln.endswith("\n") and not _m3.group(3).endswith("\n") else ""))
                _shift_cnt += 1
                continue
            _shifted_lines.append(_ln)
        if _shift_cnt:
            t = "".join(_shifted_lines) + t[_body_end:]
            changes.append(f"正文章号顺移归 1 ×{_shift_cnt}")
    # ② 摘要/关键词：去掉粗体包裹与多余空格，并将独立标题「## 摘要\n正文」折叠为「摘要：正文」
    sub(r"^\s*\*\*(摘要|关键词)\*\*\s*[:：]\s*", lambda m: f"{m.group(1)}：",
        "前置字段统一", re.M)
    sub(r"^[ \t]{0,3}#{2,4}[ \t]*(摘要|关键词)[ \t]*\n+([^\n#][^\n]*)",
        lambda m: f"{m.group(1)}：{m.group(2).strip()}",
        "标题式摘要/关键词转前置字段", re.M)
    # ②b 正文中文方头括号数字引注 【18，19】 统一规范为 [18, 19]（避免上标失效与风格混用）
    def _norm_cn_cite(m: re.Match) -> str:
        inner = re.sub(r"\s*[，、；;]\s*", ", ", m.group(1).strip())
        inner = re.sub(r"\s*[–—－～~至]\s*", "-", inner)
        return f"[{inner}]"
    sub(r"【\s*(\d{1,3}(?:\s*[,，、；;\-–—－～~至]\s*\d{1,3})*)\s*】", _norm_cn_cite,
        "方头括号引注规范化")
    # ③ 参考文献表标题 + 过程说明 + 条目内部标注 + GB/T 7714 格式规范化（只在文献表区块内）
    idx = next(
        (m.start() for m in re.finditer(r"^[ \t]{0,3}#{1,4}[ \t]*参考文献(?=[ \t（(\r\n]|$)", t, re.M)),
        None,
    )
    if idx is not None:
        head, raw_tail = t[:idx], t[idx:]
        tail_lines = raw_tail.splitlines(keepends=True)
        # 仅作用于参考文献块本身，遇到后续 ## 致谢 / ## 附录 / ## 备检材料 即停
        end_i = len(tail_lines)
        for li in range(1, len(tail_lines)):
            if re.match(r"^[ \t]{0,3}#{1,4}[ \t]+\S", tail_lines[li]):
                end_i = li
                break
        ref_sec = "".join(tail_lines[:end_i])
        post_sec = "".join(tail_lines[end_i:])

        ref_sec, n_hd = _RE_REFS_HEAD.subn(r"\1", ref_sec)
        if n_hd and ref_sec != "".join(tail_lines[:end_i]):
            changes.append("参考文献标题去过程备注 ×1")
        ref_sec, n_pn = _RE_PROCESS_NOTE.subn("", ref_sec)
        if n_pn:
            changes.append(f"移除文献表过程说明 ×{n_pn}")

        out_ref: list[str] = []
        n_docid = 0
        n_gbt = 0
        seq_fallback = 0
        for line in ref_sec.splitlines(keepends=True):
            nl = "\n" if line.endswith("\n") else ""
            raw_ln = line.rstrip("\r\n")
            if _RE_INTERNAL_DOCID.search(raw_ln):
                n_docid += 1
            m_ent = re.match(r"^[ \t]*(?:[\[［〔]\s*(\d+)\s*[\]］〕]\s*|(\d{1,3})\s*[.)）、]\s+(?!\d))(.+)$", raw_ln)
            if m_ent:
                seq_fallback += 1
                num = m_ent.group(1) or m_ent.group(2)
                body_old = m_ent.group(3).strip()
                body_no_id = _RE_INTERNAL_DOCID.sub("", body_old).strip()
                body_new = normalize_ref_entry(body_no_id)
                rebuilt = f"[{num}] {body_new}"
                if body_new != body_no_id or raw_ln != f"[{num}] {body_old}":
                    n_gbt += 1
                out_ref.append(rebuilt + nl)
            else:
                cleaned = _RE_INTERNAL_DOCID.sub("", raw_ln)
                out_ref.append(cleaned + nl)
        if n_docid:
            changes.append(f"移除文献条目内部标注 ×{n_docid}")
        if n_gbt:
            changes.append(f"参考文献 GB/T 7714 规范化 ×{n_gbt}")
        t = head + "".join(out_ref) + post_sec

    # ④ 清理图表题注行尾残留的内部锚点（如 <!--rk:tab:...--> / <!--rk:fig:...-->）与孤立粗体尾 **
    sub(r"<!--\s*rk:[^>]*?-->", "", "清理残余图表锚点")
    sub(r"^(\s*(?:表|图)\s*\d+\s*[　:：.．、]?[^\n*]+?)\*\*([ \t]*)$",
        lambda m: m.group(1).rstrip() + m.group(2), "清理题注残余粗体标记", re.M)
    sub(r"^(\s*(?:表|图)\s*\d+[^\n]*?)\t+", lambda m: m.group(1).rstrip(),
        "清理题注末尾制表符", re.M)
    # ⑤ 行尾空白
    sub(r"[ \t]+$", "", "清理行尾空白", re.M)
    return t, changes


def desk_data(text: str, title: str = "") -> dict:
    """稿件台视图的**唯一数据源**：体例报告 + 章节树 + 正文分块。"""
    report = check(text)
    if not title:
        for line in str(text or "").splitlines():
            h = _RE_MD_HEAD.match(line.strip())
            if h and len(h.group(1)) == 1:
                title = h.group(2).strip()
                break
    blocks, cur = [], None
    for line in str(text or "").splitlines():
        h = toc_of(line)
        if h and h[0] <= 2:
            cur = {"level": h[0], "title": h[1], "lines": []}
            blocks.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
    for b in blocks:
        b["text"] = "\n".join(b["lines"]).strip()
        b["chars"] = len(b["text"])
        del b["lines"]
    return {"title": title or "未命名稿件", "report": report,
            "blocks": blocks, "source": "writing.lint + manuscript_desk.check"}


_CSS = """
:root{--paper:#fdfaf3;--ink:#3c484a;--mute:#8b9490;--qing:#5b8890;
--qing-l:#dceae8;--zhu:#c0705a;--line:#ece5d8;--amber:#b08a4a;}
*{box-sizing:border-box}
body{margin:0;background:#f4f0e7;color:var(--ink);line-height:1.7;
font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",system-ui,sans-serif;}
#bar{position:fixed;top:0;left:0;height:3px;background:var(--zhu);width:0;z-index:9}
.wrap{max-width:1180px;margin:0 auto;padding:26px 20px 60px;}
header.top{border-bottom:1px solid var(--line);padding-bottom:14px;margin-bottom:18px;
display:flex;justify-content:space-between;align-items:flex-end;gap:14px;flex-wrap:wrap}
h1{font-size:23px;font-weight:500;letter-spacing:2px;margin:0}
.sub{color:var(--mute);font-size:12px;margin-top:4px}
.stats{display:flex;gap:18px;font-size:11px;color:var(--mute)}
.stats b{display:block;font-size:19px;color:var(--qing);font-weight:500;text-align:center}
.grid{display:grid;grid-template-columns:250px minmax(0,1fr);gap:18px}
.card{background:var(--paper);border:1px solid var(--line);border-radius:14px;
padding:16px 18px;margin-bottom:16px}
.card h2{font-size:13px;letter-spacing:1px;font-weight:500;margin:0 0 10px;
color:var(--qing);border-bottom:1px solid var(--line);padding-bottom:7px}
.toc a{display:block;color:var(--ink);text-decoration:none;font-size:12px;
padding:4px 6px;border-left:2px solid transparent;white-space:nowrap;
overflow:hidden;text-overflow:ellipsis}
.toc a:hover{border-left-color:var(--zhu);background:#faf5ec}
.toc a.lv3{padding-left:20px;color:var(--mute)}
.issue{border-left:3px solid var(--zhu);background:#fbeee9;border-radius:0 8px 8px 0;
padding:7px 11px;margin-bottom:7px;font-size:12px}
.issue.soft{border-left-color:var(--amber);background:#faf1e2}
.issue code{color:var(--zhu);font-size:11px}
.ok{color:var(--qing);font-size:12px;padding:6px 0}
.kv{display:flex;justify-content:space-between;font-size:12px;padding:4px 0;
border-bottom:1px dashed var(--line)}
.kv b{font-weight:500;color:var(--qing)}
.chap{margin-bottom:22px;scroll-margin-top:16px}
.chap h3{font-size:15px;font-weight:500;letter-spacing:1px;margin:0 0 8px;
color:var(--ink);border-bottom:1px solid var(--line);padding-bottom:5px}
.chap .body{font-size:13px;white-space:pre-wrap;word-break:break-word}
.chap .len{font-size:11px;color:var(--mute);float:right}
"""


def render_html(data: dict) -> str:
    """自包含稿件台视图（绢青陈墨 + 朱砂）。零外部依赖，可直接内联打开。"""
    e = html.escape
    rep = data.get("report") or {}
    blocks = data.get("blocks") or []
    m = rep.get("metrics") or {}
    toc = "".join(
        f'<a class="lv{min(b.get("level", 2), 3)}" href="#c{i}">{e(b.get("title", ""))}</a>'
        for i, b in enumerate(blocks))
    issues = "".join(
        f'<div class="issue {e(x.get("level", "soft"))}"><code>{e(x.get("code", ""))}</code>'
        f'{" · 第 " + str(x["line"]) + " 行" if x.get("line") else ""}<br>{e(x.get("detail", ""))}</div>'
        for x in (rep.get("issues") or [])) or '<div class="ok">体例检查通过，没有发现格式问题。</div>'
    kvs = [("字数（chars_eq）", m.get("chars_eq")), ("段落", m.get("paragraphs")),
           ("句子", m.get("sentences")), ("引注数", m.get("cite_numbers")),
           ("文献表条数", m.get("refs_n")), ("章节数", len(blocks)),
           ("表 / 图", f'{(rep.get("captions") or {}).get("table", 0)} / '
                       f'{(rep.get("captions") or {}).get("figure", 0)}'),
           ("体例硬问题 / 提示", f'{rep.get("hard", 0)} / {rep.get("soft", 0)}')]
    kv = "".join(f'<div class="kv"><span>{e(str(k))}</span><b>{e(str(v if v is not None else "—"))}</b></div>'
                 for k, v in kvs)
    chaps = "".join(
        f'<section class="chap" id="c{i}"><h3>{e(b.get("title", ""))}'
        f'<span class="len">{b.get("chars", 0)} 字</span></h3>'
        f'<div class="body">{e(b.get("text", ""))}</div></section>'
        for i, b in enumerate(blocks))
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(data.get("title", "稿件台"))} · 稿件台</title><style>{_CSS}</style></head>
<body><div id="bar"></div><div class="wrap">
<header class="top"><div><h1>{e(data.get("title", "稿件台"))}</h1>
<div class="sub">荣珂 · 稿件台视图 · 数据源 writing.lint + manuscript_desk.check</div></div>
<div class="stats"><div><b>{len(blocks)}</b>章节</div><div><b>{m.get("cite_numbers", "—")}</b>引注</div>
<div><b>{m.get("refs_n", "—")}</b>文献</div><div><b>{rep.get("hard", 0)}</b>体例硬问题</div></div>
</header><div class="grid"><aside>
<div class="card toc"><h2>章节</h2>{toc or '<div class="ok">未识别到章节标题</div>'}</div>
<div class="card"><h2>稿面</h2>{kv}</div></aside><main>
<div class="card"><h2>体例检查</h2>{issues}</div>{chaps}</main></div></div>
<script>addEventListener('scroll',function(){{var h=document.documentElement;
document.getElementById('bar').style.width=
(100*h.scrollTop/(h.scrollHeight-h.clientHeight||1))+'%';}});</script></body></html>"""


def _write_back(path: Path, text: str) -> bool:
    """写后读回：原子写盘，写成功不算数，读回一致才算数。"""
    try:
        return bool(atomic_write_text(path, text)["ok"])
    except OSError:
        return False
