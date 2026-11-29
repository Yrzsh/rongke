# -*- coding: utf-8 -*-
"""aiwriter · 面向 AI 的全流程写作工作台状态面（`写作台.json`）。

把论文/综述写作从「散落提示词 + 70 步盲目读库 + 一次性重写万字长文」改造成严格八步闭环流水线：
  1. 文献检索与下载（`record_search` / `ingest_docs` / `mark_download`，能下载的下载）
  2. 多模态分析建知识库（`analyze_multimodal` / `add_cards`，文本/表格/图片/指标）
  3. 准则声明与批量筛选（`declare_criteria` / `batch_screen`）
  4. 大纲敲定与冻结（`set_outline` -> `freeze_outline`，每章规定 `required_info`、`doc_ids`、`figure_ids`；冻结后禁止改纲，调纲须先 `unfreeze_outline`）
  5. 先作图（`register_figure`，在分节写作前完成图表登记与图注校验）
  6. 分节增量写作（`evidence_pack` -> `write_section` / `patch_section`，严禁一次出全文 `SINGLE_SHOT_FULLTEXT`）
  7. 学术润色（`polish_section` / `polish_manuscript`）
  8. 拼装与检验（`assemble` / `compile` + `verify` + `render`）

纯标准库、零第三方依赖、不 import rongke.*、零删除调用。
"""
from __future__ import annotations

import copy
import html as _html
import json
import os
import re
from pathlib import Path
from typing import Any

from . import studio as _studio

STATE_NAME = "写作台.json"
SCHEMA_VERSION = 1

OPS = (
    "guide", "status", "describe", "inspect", "query",
    "new", "sync_workspace",
    "record_search", "ingest_docs", "mark_download", "analyze_multimodal",
    "declare_criteria", "batch_screen", "add_cards", "evidence_pack",
    "set_outline", "bind_chapter", "freeze_outline", "unfreeze_outline",
    "register_figure", "register_table", "patch_table",
    "set_front_matter", "write_section", "patch_section",
    "polish_section", "polish_manuscript",
    "diagnose", "tune",
    "assemble", "verify", "compile", "render",
    "snapshot", "restore",
)

_RE_CITE_DOC = re.compile(r"(?:\[|〔)\s*([A-Za-z0-9_.\-/]+)\s*(?:\]|〕)")
_RE_PLACEHOLDER = re.compile(r"(?:TODO|TBD|FIXME|待补充|此处省略|xxx|【待填】)", re.I)
_RE_CLICHE = re.compile(
    r"众所周知|不言而喻|毋庸置疑|显而易见|随着[^，。；]{0,20}(?:不断|飞速|迅猛)发展|"
    r"具有重要(?:的)?意义|综上所述|值得进一步探讨"
)
_RE_ZOMBIE_NOM = re.compile(r"(?:进行|做出|作出|加以|予以)\s*[\u4e00-\u9fff]{2,6}")
_RE_RK_MARKER = re.compile(r"<!--\s*rk:[^>]*?-->")
_RE_DOI_VALID = re.compile(r"^10\.\d{4,9}/\S+$")
_RE_BULLET_LINE = re.compile(r"^\s*(?:[-*+]\s+|\d+\.\s+)", re.M)
_RE_ZERO_INTRO = re.compile(r"^0\s*(引言|绪论|前言|导言)$")
_UNNUMBERED_TITLES = frozenset({"引言", "绪论", "前言", "导言", "introduction"})
_RE_MD_CHAPTER_HEAD = re.compile(r"^\s{0,3}(#{1,2})(?!#)\s+\S+", re.M)
_RE_CN_CHAPTER_LINE = re.compile(r"^\s*第\s*[一二三四五六七八九十百\d]+\s*章(?:\s+\S+|$)", re.M)
_RE_MM_IMG = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_RE_MM_FIG_LINE = re.compile(r"(?m)^\s*(?:Figure|Fig\.?|图)\s*([0-9]+|[一二三四五六七八九十]+)\s*[:：.\s]\s*([^\n]{2,180})")
_RE_MM_METRIC_LINE = re.compile(
    r"(?:±|≥|≤|[<>]=?\s*\d|p\s*[<=>]\s*0\.\d+|\b(?:AUC|RMSE|MAE|R2|IC50|EC50|OR|HR|RR|CI)\b\s*[:=≈]?\s*\d|"
    r"\d+(?:\.\d+)?\s*(?:%|mg/[mLkgL]+|μg/[mL]+|ug/[mL]+|mmol/L|℃|°C))",
    re.I,
)
_RE_MM_XML_TW = re.compile(r"<table-wrap\b[^>]*>(.*?)</table-wrap>", re.S | re.I)
_RE_MM_XML_FIG = re.compile(r"<fig\b[^>]*>(.*?)</fig>", re.S | re.I)
_RE_POLISH_OPENERS = re.compile(r"(?:^|(?<=[。！？\n]))\s*(?:众所周知|不言而喻|毋庸置疑|显而易见|综上所述)[，,]?\s*")

GUIDE = """AI 写作工作台（aiwriter / paper_studio）八步工作流：
阶段 1（建库同步）：sync_workspace（一键同步文献池/图表登记/全文）/ record_search → ingest_docs → mark_download
阶段 2（多模态建库）：analyze_multimodal（抽取文本/表格/图片/指标并建卡）/ add_cards
阶段 3（准则与筛选）：declare_criteria {criteria:[{id,text}]} → batch_screen {decisions}（支持 exclude_rest=true, default_reason="..." 一键留痕排除其余未筛条目）
阶段 4（定纲与冻结）：set_outline（每章写清 required_info、doc_ids、figure_ids）→ bind_chapter（支持 add_doc_ids/add_figure_ids 或 mode="merge" 增量追加）→ freeze_outline
阶段 5（先图后写）：register_figure / register_table / patch_table（三线表结构化登记）
阶段 6（分节写作）：evidence_pack {cid} → write_section / patch_section（逐章增量写，严禁单次出全文）
阶段 7（体检与调修）：diagnose（五维体检）→ tune（安全自动清洗） / polish_section / polish_manuscript
阶段 8（拼装编译）：assemble / compile → verify → render
随时调 status 获取当前进度与下一步建议动作，支持 strict_workflow / snapshot / restore / expected_revision。"""


class WriterError(ValueError):
    """写作动作不合法。"""


def _result(ok: bool, **kw) -> dict:
    return dict({"ok": ok, "advisory": True}, **kw)


def _merge_unique_ids(existing, extra) -> list[str]:
    """按序合并并去重 ID 列表（供 bind_chapter 增量追加使用）。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in list(existing or []) + list(extra or []):
        s = str(raw).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _dup_chapter_heading(raw_body: str, ch_title: str, seq: int | None = None) -> str | None:
    """若分节正文首行是与本章重复的二级标题，返回该标题文本（去编号）；否则 None。"""
    body_lines = raw_body.splitlines()
    if not body_lines:
        return None
    m = re.match(r"^\s{0,3}##\s+(\S.*)$", body_lines[0])
    if not m:
        return None

    def _norm_ch(s: str) -> str:
        s = re.sub(r"^\d+(?:\.\d+)*\s*[、.．]?\s*", "", s.strip())
        return re.sub(r"[\s：:，,。.、—\-–]+", "", s).lower()

    head = m.group(1).strip()
    h_norm = _norm_ch(head)
    t_norm = _norm_ch(ch_title)
    clean = re.sub(r"^\d+(?:\.\d+)*\s*[、.．]?\s*", "", head).strip()
    if h_norm and t_norm and (h_norm == t_norm or h_norm.startswith(t_norm) or t_norm.startswith(h_norm)):
        return clean
    mn = re.match(r"^(\d+)(?!\.\d)\s*[、.．]?\s*\S", head)
    if seq is not None and mn and int(mn.group(1)) == int(seq):
        return clean
    return None


def _strip_dup_chapter_heading(raw_body: str, ch_title: str, seq: int | None = None) -> str:
    """若分节正文首行重复写了本章的二级标题（同名、前缀相关或同章号），剥除该首行并保留 ### 子节。"""
    if _dup_chapter_heading(raw_body, ch_title, seq) is not None:
        return "\n".join(raw_body.splitlines()[1:]).lstrip("\n")
    return raw_body


_RE_TITLE_SUFFIX = re.compile(
    r"\s*[（(【\[]\s*[^）)】\]]*(?:大纲|提纲|冻结稿|草稿|初稿|定稿|修订稿|v\d+)[^）)】\]]*\s*[）)】\]]\s*$",
    re.IGNORECASE,
)


def _clean_doc_title(title: Any) -> str:
    """去掉从 outline.md 导入时带上的《》、（大纲/冻结稿 vN）等后缀，得到论文正题。"""
    t = str(title or "").strip()
    for _ in range(4):
        prev = t
        t = _RE_TITLE_SUFFIX.sub("", t).strip()
        t = re.sub(r"\s*(?:论文|综述)?(?:大纲|提纲)\s*(?:v\d+)?\s*$", "", t, flags=re.IGNORECASE).strip()
        t = re.sub(r"\s*[-—–:：]?\s*v\d+(?:\.\d+)*\s*$", "", t, flags=re.IGNORECASE).strip()
        if t != prev:
            continue
        break
    m = re.fullmatch(r"[《〈]\s*(.+?)\s*[》〉]", t)
    if m:
        t = m.group(1).strip()
    return t or str(title or "").strip()


def _norm_id(s: Any) -> str:
    return str(s or "").strip().lower()


def _expand_multi_cites(text: str) -> str:
    """将 `[kb1, kb2]`、`【18，19】`、`〔kb1；kb2〕` 展开为 `[kb1][kb2]` / `[18][19]`，便于首现重排与替换。"""
    def _spl(m):
        parts = [p.strip() for p in re.split(r"[,，;；、]", m.group(1)) if p.strip()]
        if len(parts) >= 2 and all(re.fullmatch(r"[A-Za-z0-9_.\-:]+", p) for p in parts):
            return "".join(f"[{p}]" for p in parts)
        if len(parts) == 1 and re.fullmatch(r"[A-Za-z0-9_.\-:]+", parts[0]):
            return f"[{parts[0]}]"
        return m.group(0)
    out = re.sub(r"\[([A-Za-z0-9_.\-:]+(?:\s*[,，;；、]\s*[A-Za-z0-9_.\-:]+)+)\]", _spl, str(text or ""))
    # 中文方头括号内纯引注编号或 doc_id 列表（如 【18，19】 / 【kb1,kb2】）一并规整为 [18][19]
    out = re.sub(r"【\s*([A-Za-z0-9_.\-:]+(?:\s*[,，;；、\-]\s*[A-Za-z0-9_.\-:]+)*)\s*】", _spl, out)
    out = re.sub(r"〔\s*([A-Za-z0-9_.\-:]+(?:\s*[,，;；、]\s*[A-Za-z0-9_.\-:]+)+)\s*〕", _spl, out)
    return out


def empty(mode: str = "review") -> dict:
    m = str(mode or "review").strip().lower()
    if m not in ("review", "empirical"):
        m = "review"
    return {
        "schema": SCHEMA_VERSION,
        "mode": m,
        "title": "",
        "style": "journal-cn",
        "target_chars": 4000,
        "strict_workflow": False,
        "require_frozen_outline": False,
        "strict_figure_first": False,
        "criteria": [],
        "criteria_version": 0,
        "queries": [],
        "pool": [],
        "outline": [],
        "outline_frozen": False,
        "outline_frozen_rev": 0,
        "outline_unfreeze_log": [],
        "figures": {},
        "tables": {},
        "sections": {},
        "front_matter": {},
        "polishing": {"manuscript_polished": False, "changes": []},
        "assembled": False,
        "revision": 0,
        "checkpoints": [],
    }


def state_path(path: str | Path = STATE_NAME) -> Path:
    p = Path(path)
    return p if p.is_absolute() else Path.cwd() / p


def save(state: dict, path: str | Path = STATE_NAME) -> dict:
    p = state_path(path)
    payload = json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
        back = p.read_text(encoding="utf-8")
    except OSError as ex:
        return _result(False, error=f"写/读回失败：{type(ex).__name__}: {ex}", path=str(p))
    return _result(back == payload, path=str(p),
                   readback_equal=(back == payload), chars=len(payload))


def load(path: str | Path = STATE_NAME) -> dict:
    p = state_path(path)
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA_VERSION:
        return empty()
    base = empty(obj.get("mode", "review"))
    for k, dv in base.items():
        if k not in obj:
            obj[k] = copy.deepcopy(dv)
    return obj


def _resolve_outline_cid(outline: list[dict], raw_cid: str) -> tuple[dict | None, list[str]]:
    """按精确匹配 → 规范化别名（c4/4/ch04/第4章 → ch4，仅唯一命中时）查找章节。"""
    cids = [str(c.get("cid") or "") for c in (outline or [])]
    rc = str(raw_cid or "").strip()
    if not rc:
        return None, cids
    exact = next((c for c in (outline or []) if str(c.get("cid") or "") == rc), None)
    if exact is not None:
        return exact, cids
    low = rc.lower()
    ci = next((c for c in (outline or []) if str(c.get("cid") or "").strip().lower() == low), None)
    if ci is not None:
        return ci, cids
    m = re.fullmatch(r"(?:ch|c|第)?0*(\d+)(?:章)?", low)
    if m:
        num = m.group(1)
        cands = []
        for c in (outline or []):
            cc = str(c.get("cid") or "").strip().lower()
            mc = re.fullmatch(r"(?:ch|c)?0*(\d+)", cc)
            if mc and mc.group(1) == num:
                cands.append(c)
        if len(cands) == 1:
            return cands[0], cids
    return None, cids


def _parse_md_table(raw_md: str) -> tuple[list[str], list[list[str]]]:
    """从 Markdown 管道表格解析出 (headers, rows)。"""
    lines = [ln.strip() for ln in str(raw_md or "").splitlines() if "|" in ln]
    if len(lines) < 2:
        return [], []
    hdrs = [_clean_cell_text(c) for c in lines[0].strip("|").split("|")]
    start = 2 if re.match(r"^[\s:\-|\+]+$", lines[1].strip("|").replace("|", "")) else 1
    rows: list[list[str]] = []
    for ln in lines[start:]:
        if re.match(r"^[\s:\-|\+]+$", ln.strip("|").replace("|", "")):
            continue
        cells = [_clean_cell_text(c) for c in ln.strip("|").split("|")]
        if len(cells) < len(hdrs):
            cells.extend([""] * (len(hdrs) - len(cells)))
        elif len(cells) > len(hdrs):
            cells = cells[:len(hdrs)]
        rows.append(cells)
    return [h for h in hdrs if h], rows


def _pool_index(state: dict) -> dict[str, dict]:
    return {_norm_id(e.get("doc_id")): e for e in (state.get("pool") or [])}


def _pool_doi_index(state: dict) -> dict[str, dict]:
    idx = _pool_index(state)
    for e in (state.get("pool") or []):
        nd = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(e.get("doi") or "").strip().lower()).rstrip(".")
        if nd and nd not in idx:
            idx[nd] = e
    return idx


def _pool_lookup(pidx: dict[str, dict], raw_id: Any) -> dict | None:
    """按 doc_id 或归一化 DOI 别名查找文献池条目。"""
    did = _norm_id(raw_id)
    if not did:
        return None
    ent = pidx.get(did)
    if ent is not None:
        return ent
    ndoi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", did).rstrip(".")
    return pidx.get(ndoi) if ndoi else None


_LITKB_CACHE: dict[str, Any] = {"sig": None, "items": {}}


def _litkb_library_index() -> dict[str, dict]:
    """读取 litkb 的 library.json（只读），按 id 建索引，用于回填参考文献池中缺失的元数据。"""
    cands = [os.environ.get("RONGKE_LITKB_LIBRARY") or "",
             str(Path.home() / ".dsh" / "papers" / "workbench" / "data" / "litkb" / "library.json")]
    for c in cands:
        if not c:
            continue
        p = Path(c)
        try:
            if not p.is_file():
                continue
            st_ = p.stat()
            sig = (str(p), st_.st_mtime_ns, st_.st_size)
            if _LITKB_CACHE["sig"] == sig:
                return _LITKB_CACHE["items"]
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw = raw.get("items") or raw.get("library") or list(raw.values())
            idx = {_norm_id(d.get("id") or d.get("doc_id")): d for d in (raw or []) if isinstance(d, dict)}
            _LITKB_CACHE["sig"], _LITKB_CACHE["items"] = sig, idx
            return idx
        except Exception:
            continue
    return {}


def _backfill_ref_meta(ent: dict, lib_idx: dict[str, dict] | None = None) -> dict:
    """参考文献条目缺 authors/journal/doi 等字段时，从 litkb 库按 doc_id 回填（不覆盖已有值）。"""
    keys = ("authors", "journal", "doi", "year", "volume", "issue", "pages", "doc_type")
    if all(str(ent.get(k) or "").strip() for k in ("authors", "journal", "year")):
        return ent
    idx = _litkb_library_index() if lib_idx is None else lib_idx
    src = idx.get(_norm_id(ent.get("doc_id"))) if idx else None
    if not src:
        return ent
    out = dict(ent)
    for k in keys:
        if str(out.get(k) or "").strip():
            continue
        v = src.get(k)
        if k == "journal" and not v:
            v = src.get("venue") or src.get("container_title")
        if isinstance(v, (list, tuple)):
            v = ", ".join(str(x).strip() for x in v if str(x).strip())
        if v not in (None, "") and str(v).strip() not in ("0", "None", "null", "-"):
            out[k] = str(v).strip()
    return out


def _detect_multi_chapter(content: str) -> int:
    """检测是否一次性写入多个章级标题（防止单次出全文）。"""
    md_heads = _RE_MD_CHAPTER_HEAD.findall(content or "")
    cn_heads = _RE_CN_CHAPTER_LINE.findall(content or "")
    return max(len(md_heads), len(cn_heads))


def _strip_xml_inline(raw: str) -> str:
    s = re.sub(r"<[^>]+>", " ", str(raw or ""))
    return re.sub(r"\s+", " ", s).strip()


def _extract_multimodal_stdlib(
    text: str,
    *,
    extra_tables: list | None = None,
    extra_figures: list | None = None,
    extra_metrics: list | None = None,
) -> dict[str, Any]:
    """纯标准库多模态知识抽取（章节要点 / 表格 / 图片题注 / 定量指标）。"""
    src = str(text or "")
    lines = src.splitlines()
    sections: list[dict[str, Any]] = []
    cur_heading = "正文"
    cur_buf: list[str] = []
    for ln in lines:
        mh = re.match(r"^\s{0,3}(#{1,4})\s+(.+?)\s*$", ln)
        if mh:
            if cur_buf:
                body = "\n".join(cur_buf).strip()
                if body:
                    sections.append({"heading": cur_heading, "chars": len(body), "snippet": body[:240]})
            cur_heading = mh.group(2).strip()
            cur_buf = []
        else:
            cur_buf.append(ln)
    if cur_buf:
        body = "\n".join(cur_buf).strip()
        if body:
            sections.append({"heading": cur_heading, "chars": len(body), "snippet": body[:240]})
    if not sections and src.strip():
        sections.append({"heading": "正文", "chars": len(src.strip()), "snippet": src.strip()[:240]})

    # Markdown 管线表格
    tables: list[dict[str, Any]] = []
    i = 0
    while i + 1 < len(lines):
        if "|" in lines[i] and re.match(r"^\s*\|?[\s:\-|\+]+\|?\s*$", lines[i + 1]) and "-" in lines[i + 1]:
            hdr = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            rows: list[list[str]] = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            cap = lines[i - 1].strip() if i > 0 and re.search(r"(?:Table|Tab\.?|表)\s*[0-9一二三四五六七八九十]", lines[i - 1], re.I) else ""
            tables.append({"caption": cap, "headers": hdr, "rows": rows[:20], "n_rows": len(rows)})
            i = j
            continue
        i += 1
    for idx_tw, m in enumerate(_RE_MM_XML_TW.finditer(src), 1):
        blk = m.group(1)
        cm = re.search(r"<caption[^>]*>(.*?)</caption>|<label[^>]*>(.*?)</label>", blk, re.S | re.I)
        cap = _strip_xml_inline((cm.group(1) or cm.group(2)) if cm else f"Table {idx_tw}")
        hdr = [_strip_xml_inline(x) for x in re.findall(r"<th\b[^>]*>(.*?)</th>", blk, re.S | re.I)]
        rows_xml = [
            [_strip_xml_inline(td) for td in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S | re.I)]
            for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", blk, re.S | re.I)
        ]
        rows_xml = [r for r in rows_xml if r]
        tables.append({"caption": cap, "headers": hdr, "rows": rows_xml[:20], "n_rows": len(rows_xml)})

    figures: list[dict[str, str]] = []
    seen_fig: set[str] = set()
    for m in _RE_MM_IMG.finditer(src):
        cap = (m.group(1) or m.group(2)).strip()
        if cap and cap not in seen_fig:
            seen_fig.add(cap)
            figures.append({"caption": cap, "source": m.group(2).strip()})
    for m in _RE_MM_FIG_LINE.finditer(src):
        cap = f"图{m.group(1)} {m.group(2).strip()}".strip()
        if cap not in seen_fig:
            seen_fig.add(cap)
            figures.append({"caption": cap, "source": ""})
    for m in _RE_MM_XML_FIG.finditer(src):
        blk = m.group(1)
        cm = re.search(r"<caption[^>]*>(.*?)</caption>|<label[^>]*>(.*?)</label>", blk, re.S | re.I)
        cap = _strip_xml_inline((cm.group(1) or cm.group(2)) if cm else "")
        if cap and cap not in seen_fig:
            seen_fig.add(cap)
            figures.append({"caption": cap, "source": "xml"})

    metrics: list[str] = []
    seen_met: set[str] = set()
    for sent in re.split(r"[。！？\n]+", src):
        s = sent.strip()
        if len(s) >= 6 and _RE_MM_METRIC_LINE.search(s):
            k = s[:140]
            if k not in seen_met:
                seen_met.add(k)
                metrics.append(k)
            if len(metrics) >= 24:
                break

    for t in (extra_tables or []):
        tables.append(dict(t) if isinstance(t, dict) else {"caption": str(t), "headers": [], "rows": []})
    for f in (extra_figures or []):
        figures.append(dict(f) if isinstance(f, dict) else {"caption": str(f), "source": ""})
    for mt in (extra_metrics or []):
        s = str(mt).strip()
        if s and s not in seen_met:
            seen_met.add(s)
            metrics.append(s)

    return {
        "ok": bool(sections or tables or figures or metrics),
        "sections": sections[:20],
        "tables": tables[:20],
        "figures": figures[:20],
        "metrics": metrics[:30],
    }


def _polish_prose(content: str) -> tuple[str, list[str]]:
    """程序化安全润色：去空转起手、清内部标记、统一方头括号引注、精简保守僵尸名词化，保留全部引注与数字。"""
    changes: list[str] = []
    txt = str(content or "")
    cleaned = _RE_POLISH_OPENERS.sub("", txt)
    if cleaned != txt:
        changes.append("去除段落开头空转套话")
        txt = cleaned
    no_rk = _RE_RK_MARKER.sub("", txt)
    if no_rk != txt:
        changes.append("清理内部锚点标记")
        txt = no_rk
    norm_c = _expand_multi_cites(txt)
    if norm_c != txt and ("【" in txt or "〔" in txt):
        changes.append("统一引注括号格式")
        txt = norm_c
    # 保守将「进行了深入的测定/分析/比较/研究/探讨」还原为主动动词
    no_zom = re.sub(
        r"(?:进行|开展|实施)了(?:深入|系统|全面)?(?:的)?(分析|测定|比较|研究|探讨|验证|评估)",
        r"\1了", txt,
    )
    if no_zom != txt:
        changes.append("精简僵尸名词化动词结构")
        txt = no_zom
    # 清理中文标点前多余空格与连续重复句逗
    t2 = re.sub(r"[ \t]+([，。；：、！？])", r"\1", txt)
    t2 = re.sub(r"([，。；、])\1+", r"\1", t2)
    t2 = "\n".join(ln.rstrip() for ln in t2.splitlines())
    t2 = re.sub(r"\n{3,}", "\n\n", t2).strip()
    if t2 != txt:
        changes.append("规整标点空格与空行")
        txt = t2
    return txt, changes


def _check_section_prose(
    cid: str,
    content: str,
    target_chars: int = 0,
    *,
    required_info: list[str] | None = None,
    expected_doc_ids: list[str] | None = None,
) -> dict:
    issues: list[dict] = []
    if _detect_multi_chapter(content) >= 2:
        issues.append({"code": "SINGLE_SHOT_FULLTEXT", "level": "hard", "cid": cid,
                       "detail": "禁止在单章写入中输出多章标题，必须分节写作"})
    if _RE_PLACEHOLDER.search(content):
        issues.append({"code": "PLACEHOLDER", "level": "hard", "cid": cid,
                       "detail": "草稿含占位词（TODO/待补充等）"})
    cliches = _RE_CLICHE.findall(content)
    if cliches:
        issues.append({"code": "CLICHE_HIT", "level": "soft", "cid": cid,
                       "detail": f"检测到空转套话：{cliches[:3]}"})
    if len(_RE_BULLET_LINE.findall(content)) >= 3:
        issues.append({"code": "BULLET_LIST_IN_PROSE", "level": "soft", "cid": cid,
                       "detail": "正文出现多行项目符号列点，建议改写为学术连贯段落"})
    chars = len(content.strip())
    if target_chars > 0 and chars < target_chars * 0.5:
        issues.append({"code": "UNDER_TARGET_CHARS", "level": "soft", "cid": cid,
                       "detail": f"本章 {chars} 字，低于目标 {target_chars} 字的 50%"})

    citations = _RE_CITE_DOC.findall(_expand_multi_cites(content))
    norm_cites = {_norm_id(c) for c in citations if not str(c).strip().isdigit()}
    exp_docs = [_norm_id(d) for d in (expected_doc_ids or []) if str(d).strip()]
    used_bound_docs = [d for d in exp_docs if d in norm_cites]
    missing_bound_docs = [d for d in exp_docs if d not in norm_cites]
    if missing_bound_docs:
        issues.append({"code": "MISSING_BOUND_DOCS", "level": "soft", "cid": cid,
                       "detail": f"大纲为本章绑定的文献尚未全部引用：{missing_bound_docs[:5]}"})

    req_list = [str(x).strip() for x in (required_info or []) if str(x).strip()]
    info_matched: list[str] = []
    info_missing: list[str] = []
    for item in req_list:
        tokens = [t for t in re.split(r"[\s,，、；;：:/（）()]+", item) if len(t) >= 2]
        if item in content or (tokens and any(tk in content for tk in tokens)):
            info_matched.append(item)
        else:
            info_missing.append(item)

    return {
        "chars": chars,
        "citations": citations,
        "issues": issues,
        "used_bound_docs": used_bound_docs,
        "missing_bound_docs": missing_bound_docs,
        "info_coverage": {
            "total": len(req_list),
            "matched": info_matched,
            "missing": info_missing,
        },
    }


def _compute_verify(state: dict) -> dict:
    """五连核对 + 八步工作流一致性校验。"""
    gaps: list[dict] = []
    warnings: list[dict] = []
    criteria = state.get("criteria") or []
    cver = int(state.get("criteria_version") or 0)
    pool = state.get("pool") or []
    pidx = _pool_doi_index(state)
    outline = state.get("outline") or []
    sections = state.get("sections") or {}
    figures = state.get("figures") or {}
    strict = bool(state.get("strict_workflow"))
    req_frozen = strict or bool(state.get("require_frozen_outline"))
    req_fig = strict or bool(state.get("strict_figure_first"))

    def gap(code: str, where: str, detail: str) -> None:
        gaps.append({"code": code, "where": where, "detail": detail})

    # Link 1: 准则
    link1_ok = bool(criteria)
    if not link1_ok:
        gap("CRITERIA_UNDECLARED", "criteria", "尚未声明纳入/排除准则")

    # Link 2: 文献池筛选
    unscreened = [
        e["doc_id"] for e in pool
        if (e.get("screening") or {}).get("verdict") not in ("include", "exclude")
        or int((e.get("screening") or {}).get("criteria_version") or 0) != cver
    ]
    included = [e for e in pool
                if (e.get("screening") or {}).get("verdict") == "include"
                and int((e.get("screening") or {}).get("criteria_version") or 0) == cver]
    if not pool:
        gap("POOL_EMPTY", "pool", "文献池为空")
    elif unscreened:
        gap("UNSCREENED_DOCS", "pool", f"{len(unscreened)} 篇待筛选：{unscreened[:5]}")
    link2_ok = bool(pool) and not unscreened and bool(included)

    # Link 3: 精读卡 / 多模态知识库
    inc_no_card = [e["doc_id"] for e in included if not (e.get("cards") or [])]
    if included and inc_no_card:
        gap("INCLUDED_UNREAD", "evidence", f"{len(inc_no_card)} 篇已纳入文献缺精读卡：{inc_no_card[:5]}")
    link3_ok = bool(included) and not inc_no_card

    # Link 4: 大纲绑定 + 冻结检查
    if not outline:
        gap("OUTLINE_EMPTY", "outline", "尚未设定章节大纲")
    bad_bindings: list[str] = []
    missing_req_info: list[str] = []
    missing_figs: list[str] = []
    for ch in outline:
        cid = ch.get("cid")
        if not (ch.get("required_info") or ch.get("key_points")):
            missing_req_info.append(str(cid))
        for fid in (ch.get("figure_ids") or []):
            if str(fid) and str(fid) not in figures:
                missing_figs.append(f"{cid}:{fid}")
        for did in (ch.get("doc_ids") or []):
            ent = _pool_lookup(pidx, did)
            if ent is None:
                bad_bindings.append(f"{cid}:{did}(池外)")
            elif (ent.get("screening") or {}).get("verdict") != "include":
                bad_bindings.append(f"{cid}:{did}(未纳入)")
            elif not (ent.get("cards") or []):
                bad_bindings.append(f"{cid}:{did}(缺精读卡)")
    if bad_bindings:
        gap("OUTLINE_BINDING_GAP", "outline", f"大纲绑定缺口：{bad_bindings[:6]}")
    if req_frozen and outline and not state.get("outline_frozen"):
        gap("OUTLINE_NOT_FROZEN", "outline", "大纲尚未冻结（freeze_outline）")
    elif outline and not state.get("outline_frozen"):
        warnings.append({"code": "OUTLINE_NOT_FROZEN", "where": "outline", "detail": "建议定稿后执行 freeze_outline 冻结大纲"})
    if strict and outline and missing_req_info:
        gap("OUTLINE_MISSING_INFO", "outline", f"以下章节未声明必写信息 required_info：{missing_req_info}")
    if req_fig and missing_figs:
        gap("FIGURE_NOT_READY", "figure", f"以下先作图计划尚未登记完成：{missing_figs}")
    elif missing_figs:
        warnings.append({"code": "FIGURE_NOT_READY", "where": "figure", "detail": f"尚有未登记图表：{missing_figs}"})
    link4_ok = bool(outline) and not bad_bindings and (not req_frozen or bool(state.get("outline_frozen")))

    # Link 5: 分章草稿与引注
    empty_secs = [ch["cid"] for ch in outline
                  if not str((sections.get(ch["cid"]) or {}).get("content") or "").strip()]
    if outline and empty_secs:
        gap("EMPTY_SECTIONS", "drafting", f"以下章节尚未起草：{empty_secs}")

    orphan_cites: list[str] = []
    prose_issues: list[dict] = []
    total_chars = 0
    for ch in outline:
        cid = ch["cid"]
        txt = str((sections.get(cid) or {}).get("content") or "")
        total_chars += len(txt.strip())
        if txt.strip():
            pr = _check_section_prose(
                cid, txt, int(ch.get("target_chars") or 0),
                required_info=ch.get("required_info") or ch.get("key_points") or [],
                expected_doc_ids=ch.get("doc_ids") or [],
            )
            prose_issues.extend(pr["issues"])
            for raw_c in pr["citations"]:
                if raw_c.isdigit():
                    continue
                if _pool_lookup(pidx, raw_c) is None:
                    orphan_cites.append(f"{cid}:[{raw_c}]")
    if orphan_cites:
        gap("MANUSCRIPT_ORPHAN", "drafting", f"正文引注不在文献池内：{orphan_cites[:6]}")
    for pi in prose_issues:
        if pi["level"] == "hard":
            gap(pi["code"], f"section:{pi['cid']}", pi["detail"])

    all_polished = bool(outline) and all(
        bool((sections.get(ch["cid"]) or {}).get("polished")) for ch in outline
    )
    if strict and outline and not empty_secs and not (
        (state.get("polishing") or {}).get("manuscript_polished") or all_polished
    ):
        gap("MANUSCRIPT_UNPOLISHED", "polish", "尚有章节未完成润色（polish_section / polish_manuscript）")
    if strict and outline and not empty_secs and not state.get("assembled"):
        gap("MANUSCRIPT_UNASSEMBLED", "assemble", "尚未执行成稿拼装（assemble）")

    link5_ok = bool(outline) and not empty_secs and not orphan_cites and not any(
        pi["level"] == "hard" for pi in prose_issues)

    links_ok = sum([link1_ok, link2_ok, link3_ok, link4_ok, link5_ok])
    return {
        "ok": links_ok == 5 and not gaps,
        "n_links_ok": links_ok,
        "links": {
            "criteria": link1_ok, "pool_screening": link2_ok,
            "evidence_cards": link3_ok, "outline_binding": link4_ok,
            "drafting_citations": link5_ok,
        },
        "gaps": gaps,
        "warnings": warnings,
        "prose_issues": prose_issues,
        "total_chars": total_chars,
        "target_chars": int(state.get("target_chars") or 0),
    }


def compute_status(state: dict) -> dict:
    """算出六阶段兼容视图 + 八步理想工作流状态机与最优先下一步动作。"""
    v = _compute_verify(state)
    links = v["links"]
    pool = state.get("pool") or []
    queries = state.get("queries") or []
    outline = state.get("outline") or []
    sections = state.get("sections") or {}
    figures = state.get("figures") or {}
    strict = bool(state.get("strict_workflow"))
    req_frozen = strict or bool(state.get("require_frozen_outline"))
    req_fig = strict or bool(state.get("strict_figure_first"))

    n_dl = sum(1 for e in pool if (e.get("fulltext") or {}).get("download_status") == "downloaded" or (e.get("fulltext") or {}).get("ok"))
    n_pending_dl = sum(1 for e in pool if (e.get("fulltext") or {}).get("download_status", "pending") == "pending")
    n_mm = sum(1 for e in pool if (e.get("multimodal_kb") or {}).get("ok"))
    n_mm_pending = sum(
        1 for e in pool
        if ((e.get("fulltext") or {}).get("ok") or (e.get("fulltext") or {}).get("text"))
        and not (e.get("multimodal_kb") or {}).get("ok")
    )
    planned_figs = [str(fid) for ch in outline for fid in (ch.get("figure_ids") or []) if str(fid).strip()]
    missing_planned_figs = [fid for fid in planned_figs if fid not in figures]
    drafted_cnt = sum(1 for c in outline if str((sections.get(c["cid"]) or {}).get("content") or "").strip())
    all_polished = bool((state.get("polishing") or {}).get("manuscript_polished")) or (
        bool(outline) and drafted_cnt == len(outline)
        and all(bool((sections.get(c["cid"]) or {}).get("polished")) for c in outline)
    )

    stages = [
        {"id": "criteria", "label": "纳入准则", "done": links["criteria"],
         "detail": f"{len(state.get('criteria') or [])} 条"},
        {"id": "pool", "label": "文献筛选", "done": links["pool_screening"],
         "detail": f"{len(pool)} 篇"},
        {"id": "evidence", "label": "精读卡片", "done": links["evidence_cards"],
         "detail": f"{sum(len(e.get('cards') or []) for e in pool)} 张"},
        {"id": "outline", "label": "大纲绑定", "done": links["outline_binding"],
         "detail": f"{len(outline)} 章{' · 已冻结' if state.get('outline_frozen') else ''}"},
        {"id": "drafting", "label": "分章起草", "done": links["drafting_citations"],
         "detail": f"{drafted_cnt}/{len(outline)} 章 · {v['total_chars']} 字"},
        {"id": "compile", "label": "核对编译", "done": bool(v["ok"]),
         "detail": "就绪" if v["ok"] else f"{len(v['gaps'])} 项缺口"},
    ]

    fig_step_done = (not missing_planned_figs and bool(figures)) if (planned_figs or not strict) else False
    if planned_figs:
        fig_step_done = not missing_planned_figs
    else:
        fig_step_done = bool(figures)

    workflow_pipeline = [
        {"id": "search_download", "label": "1.检索与下载",
         "done": bool(pool) and n_dl > 0 and (not strict or n_pending_dl == 0),
         "detail": f"{len(queries)} 检索 · {n_dl}/{len(pool)} 已下载"},
        {"id": "multimodal_kb", "label": "2.多模态建库",
         "done": n_mm > 0 and (not strict or n_mm_pending == 0),
         "detail": f"{n_mm} 篇已建库 · {sum(len(e.get('cards') or []) for e in pool)} 卡"},
        {"id": "outline_freeze", "label": "3.定纲与冻结",
         "done": bool(outline) and bool(state.get("outline_frozen")) and links["outline_binding"],
         "detail": f"{len(outline)} 章 · {'已冻结' if state.get('outline_frozen') else '未冻结'}"},
        {"id": "figure_first", "label": "4.先作图",
         "done": fig_step_done,
         "detail": f"{len(figures)} 个图表" + (f"（待补 {len(missing_planned_figs)}）" if missing_planned_figs else "")},
        {"id": "section_draft", "label": "5.分节写作",
         "done": links["drafting_citations"],
         "detail": f"{drafted_cnt}/{len(outline)} 章 · {v['total_chars']} 字"},
        {"id": "polish", "label": "6.润色",
         "done": all_polished,
         "detail": "已完成" if all_polished else "待润色"},
        {"id": "assemble", "label": "7.拼装",
         "done": bool(state.get("assembled")),
         "detail": "已拼装" if state.get("assembled") else "待拼装"},
        {"id": "verify", "label": "8.检验",
         "done": bool(v["ok"]),
         "detail": "通过" if v["ok"] else f"{len(v['gaps'])} 项缺口"},
    ]

    if strict:
        if not pool and not queries:
            nxt = {"op": "record_search", "reason": "第一步：记录检索策略并录入候选文献（record_search / ingest_docs）"}
        elif not pool:
            nxt = {"op": "ingest_docs", "reason": "将检索到的文献录入文献池"}
        elif n_pending_dl > 0:
            nxt = {"op": "mark_download", "reason": "对候选文献执行能下载的下载并标记状态"}
        elif n_mm_pending > 0:
            nxt = {"op": "analyze_multimodal", "reason": "对已下载文献做多模态分析（文本/表/图/指标）并建知识库"}
        elif not links["criteria"]:
            nxt = {"op": "declare_criteria", "reason": "声明文献纳入/排除准则"}
        elif not links["pool_screening"]:
            nxt = {"op": "batch_screen", "reason": "按准则对文献池做批量筛选（可用 exclude_rest=true + default_reason 一键处理其余条目）"}
        elif not links["evidence_cards"]:
            nxt = {"op": "add_cards", "reason": "补充精读证据卡（claim/page/quote）"}
        elif not outline or any(g["code"] == "OUTLINE_BINDING_GAP" for g in v["gaps"]):
            nxt = {"op": "set_outline", "reason": "依据知识库拟定大纲，每章明确 required_info、doc_ids 与 figure_ids"}
        elif not state.get("outline_frozen"):
            nxt = {"op": "freeze_outline", "reason": "核验每章信息与文献绑定并冻结大纲"}
        elif missing_planned_figs or (req_fig and not figures):
            target_fid = missing_planned_figs[0] if missing_planned_figs else "fig1"
            nxt = {"op": "register_figure", "fig_id": target_fid,
                   "reason": "先作图后写作：请先完成图表登记（register_figure）"}
        elif not links["drafting_citations"]:
            missing_cid = next((c["cid"] for c in outline
                                if not str((sections.get(c["cid"]) or {}).get("content") or "").strip()), "")
            nxt = {"op": "write_section", "cid": missing_cid,
                   "reason": f"可先调 evidence_pack(cid='{missing_cid}') 取本章证据，再逐章起草"}
        elif not all_polished:
            nxt = {"op": "polish_manuscript", "reason": "分节写作完毕，执行全文润色（polish_manuscript）"}
        elif not state.get("assembled"):
            nxt = {"op": "assemble", "reason": "按大纲与图表拼装成稿并重排参考文献（assemble）"}
        elif not v["ok"]:
            nxt = {"op": "verify", "reason": "运行终稿检验解决剩余缺口"}
        else:
            nxt = {"op": "verify", "reason": "全流程八步通过，终稿检验就绪"}
    else:
        if not links["criteria"]:
            nxt = {"op": "declare_criteria", "reason": "先声明文献纳入/排除准则"}
        elif not pool:
            nxt = {"op": "ingest_docs", "reason": "把检索到的文献元数据批量录入文献池"}
        elif not links["pool_screening"]:
            nxt = {"op": "batch_screen", "reason": "对未筛选文献按准则做批量纳入/排除判定（可用 exclude_rest=true + default_reason 一键处理其余条目）"}
        elif not links["evidence_cards"]:
            nxt = {"op": "add_cards", "reason": "为已纳入文献记录精读证据卡（claim/page/quote）"}
        elif not outline or any(g["code"] == "OUTLINE_BINDING_GAP" for g in v["gaps"]):
            nxt = {"op": "set_outline", "reason": "确定大纲章节并绑定已纳入且已精读的 doc_id"}
        elif req_frozen and not state.get("outline_frozen"):
            nxt = {"op": "freeze_outline", "reason": "冻结大纲以锁定每章必写信息与文献绑定"}
        elif req_fig and missing_planned_figs:
            nxt = {"op": "register_figure", "fig_id": missing_planned_figs[0],
                   "reason": "先完成大纲规划图表（register_figure）再分章写正文"}
        elif not links["drafting_citations"]:
            missing_cid = next((c["cid"] for c in outline
                                if not str((sections.get(c["cid"]) or {}).get("content") or "").strip()), "")
            nxt = {"op": "write_section", "cid": missing_cid,
                   "reason": f"可先调 evidence_pack(cid='{missing_cid}') 取本章证据，再增量写章节"}
        else:
            nxt = {"op": "compile", "reason": "五连核对全绿，可编译成稿并按首现序生成参考文献"}

    return {
        "stages": stages,
        "workflow_pipeline": workflow_pipeline,
        "outline_frozen": bool(state.get("outline_frozen")),
        "next_action": nxt,
        "gaps": v["gaps"],
        "links": links,
        "total_chars": v["total_chars"],
        "target_chars": v["target_chars"],
    }


_REF_NON_NAME_WORDS = frozenset({
    "研究", "分析", "综述", "进展", "育种", "方法", "应用", "初探", "培养",
    "制备", "筛选", "鉴定", "调控", "比较", "概述", "技术", "表达", "优化",
    "选育", "实验", "策略", "机制", "现状", "概况", "问题", "探讨", "影响",
    "作用", "特征", "规律", "评价", "测定", "动态", "模型", "体系", "系统",
})


def _clean_en_author(name: str) -> str:
    s = re.sub(r"\s+", " ", str(name or "").strip().strip(".,;"))
    if not s:
        return ""
    if "," in s:
        p0, p1 = [x.strip() for x in s.split(",", 1)]
        inits = " ".join(
            re.sub(r"[^A-Za-z]", "", tk)[0].upper()
            for tk in re.split(r"[\s\-]+", p1) if re.sub(r"[^A-Za-z]", "", tk)
        )
        return f"{p0} {inits}".strip()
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
    core = re.sub(r"[,，、\s]*(?:等|et\s+al\.?)\s*$", "", s, flags=re.I).strip()
    if " and " in core.lower() and not has_cjk:
        raw_parts = [p.strip() for p in re.split(r"\s+and\s+", core, flags=re.I) if p.strip()]
        items = [_clean_en_author(p) for p in raw_parts if p]
    else:
        core = core.replace("、", ",").replace("，", ",").replace("；", ",").replace(";", ",")
        if "," not in core and re.fullmatch(r"[\u4e00-\u9fff]{2,4}(?:\s+[\u4e00-\u9fff]{2,4})+", core):
            raw_parts = core.split()
        else:
            raw_parts = [p.strip() for p in core.split(",") if p.strip()]
        items = [p if has_cjk else _clean_en_author(p) for p in raw_parts if p]
    if not items:
        return ""
    trunc = len(items) > 3 or had_etc
    out = ", ".join(items[:3])
    if trunc:
        out += ", 等" if has_cjk else ", et al"
    return out


def _format_ref_entry(ent: dict) -> str:
    """按 GB/T 7714-2015 格式化单条参考文献（自动剥离题名末尾粘连作者、规范 DOI、绝不输出 doc_id）。"""
    authors = _norm_ref_authors(ent.get("authors") or "")
    title = re.sub(
        r"</?(?:i|em|b|strong|sub|sup|jats:[a-z]+)\b[^>]*>", "",
        _html.unescape(str(ent.get("title") or ent.get("doc_id") or "")), flags=re.I
    ).strip()
    journal = re.sub(
        r"</?(?:i|em|b|strong|sub|sup|jats:[a-z]+)\b[^>]*>", "",
        _html.unescape(str(ent.get("journal") or "")), flags=re.I
    ).strip()
    year = str(ent.get("year") or "").strip()
    volume = str(ent.get("volume") or "").strip()
    issue = str(ent.get("issue") or "").strip()
    pages = str(ent.get("pages") or "").strip()
    doc_type = str(ent.get("doc_type") or "").strip().upper().strip("[]")
    doi = str(ent.get("doi") or "").strip()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I).rstrip(".")

    # 兼容 litkb 等库「题名 末尾中文作者」粘连形态
    if not authors and title:
        m_ta = re.match(r"^(.{6,}?)\s+([\u4e00-\u9fff]{2,4})$", title)
        if m_ta:
            t_cand, a_cand = m_ta.group(1).strip(), m_ta.group(2)
            if a_cand[-2:] not in _REF_NON_NAME_WORDS and not re.search(r"[（(]\d+$", t_cand):
                title = t_cand
                authors = a_cand

    if not doc_type:
        if any(k in (title + journal) for k in ("学位论文", "硕士论文", "博士论文")):
            doc_type = "D"
        elif journal:
            doc_type = "J"

    parts: list[str] = []
    if authors:
        parts.append(authors.rstrip(".") + ".")
    t_clean = title.rstrip(".。")
    # 题名已带 [J]/[D]/... 则不重复添加
    if re.search(r"\[(?:J|D|M|C|P|R|S|EB/OL)\]$", t_clean, re.I):
        parts.append(t_clean + ".")
    elif doc_type:
        parts.append(f"{t_clean}[{doc_type}].")
    else:
        parts.append(f"{t_clean}.")

    venue_parts: list[str] = []
    if journal:
        venue_parts.append(journal.rstrip(".,，"))
    if year:
        if volume and issue:
            vy = f"{year}, {volume}({issue})"
        elif volume:
            vy = f"{year}, {volume}"
        else:
            vy = year
        if pages:
            vy = f"{vy}: {pages}"
        venue_parts.append(vy)
    elif pages:
        venue_parts.append(pages)
    if venue_parts:
        parts.append(", ".join(venue_parts).rstrip(".") + ".")

    if doi:
        parts.append(f"DOI: {doi}")
    return " ".join(parts)


def _chapter_figures(ch: dict, figures: dict) -> list[dict]:
    """按大纲 figure_ids 顺序及章节归属收集已登记图表。"""
    cid = str(ch.get("cid") or "")
    out: list[dict] = []
    seen: set[str] = set()
    for fid in (ch.get("figure_ids") or []):
        f = figures.get(str(fid))
        if f and str(fid) not in seen:
            seen.add(str(fid))
            out.append(f)
    for fid, f in figures.items():
        if str(f.get("cid") or "") == cid and fid not in seen:
            seen.add(fid)
            out.append(f)
    return out


def _fig_already_embedded(fig: dict, raw_body: str) -> bool:
    cap = str(fig.get("caption") or "").strip()
    fpath = str(fig.get("file") or "").strip()
    return bool((cap and cap in raw_body) or (fpath and fpath in raw_body))


def _chapter_tables(ch: dict, tables: dict) -> list[dict]:
    """按章节归属及登记顺序收集结构化三线表。"""
    cid = str(ch.get("cid") or "")
    out: list[dict] = []
    seen: set[str] = set()
    for tid in (ch.get("table_ids") or []):
        t = (tables or {}).get(str(tid))
        if t and str(tid) not in seen:
            seen.add(str(tid))
            out.append(t)
    for tid, t in (tables or {}).items():
        if str(t.get("cid") or "") == cid and str(tid) not in seen:
            seen.add(str(tid))
            out.append(t)
    return out


def _clean_cell_text(val: Any) -> str:
    s = _RE_RK_MARKER.sub("", str(val or ""))
    s = s.replace("\t", " ").replace("\r\n", " ").replace("\n", " ")
    return re.sub(r"\s{2,}", " ", s).strip().replace("|", r"\|")


def _render_table_markdown(tbl: dict, seq: int, *, repl_fn=None, cite_map: dict[str, int] | None = None) -> str:
    """将结构化三线表确定性渲染为洁净 Markdown 表格（绝不输出 rk 注释与孤立 tab）。"""
    rf = repl_fn or (lambda x: x)
    cap_raw = _clean_cell_text(tbl.get("caption") or tbl.get("tab_id") or "")
    cap_text = rf(_expand_multi_cites(cap_raw))
    src_refs = ""
    if tbl.get("doc_ids") and cite_map:
        tags = [f"[{cite_map[_norm_id(d)]}]" for d in tbl["doc_ids"] if _norm_id(d) in cite_map]
        if tags:
            src_refs = f"（来源：{''.join(tags)}）"
    headers = [_clean_cell_text(h) for h in (tbl.get("headers") or [])]
    if not headers:
        return f"表 {seq}　{cap_text}{src_refs}"
    lines = [
        f"表 {seq}　{cap_text}{src_refs}",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in (tbl.get("rows") or []):
        cells = [rf(_expand_multi_cites(_clean_cell_text(c))) for c in list(row)[:len(headers)]]
        while len(cells) < len(headers):
            cells.append("")
        lines.append("| " + " | ".join(cells) + " |")
    notes = rf(_expand_multi_cites(_clean_cell_text(tbl.get("notes") or "")))
    if notes:
        lines.extend(["", f"注：{notes}"])
    return "\n".join(lines)


def _sync_workspace_into_state(draft: dict, root: Path) -> dict[str, Any]:
    """零依赖同步工作区现有 文献池.json / 图表登记.json / fulltext/ / outline.md 到写作台。"""
    summary = {
        "synced_docs": 0, "new_docs": 0,
        "synced_figures": 0, "synced_fulltexts": 0,
        "synced_outline_chapters": 0, "sources": [],
    }
    pidx = _pool_index(draft)

    def _merge_doc(raw: dict, fallback_id: str = "") -> None:
        did = str(raw.get("doc_id") or fallback_id or "").strip()
        if not did:
            return
        nd = _norm_id(did)
        existing = pidx.get(nd)
        if existing is None:
            ent = {
                "doc_id": did,
                "title": str(raw.get("title") or "").strip(),
                "authors": str(raw.get("authors") or "").strip(),
                "year": raw.get("year") or "",
                "journal": str(raw.get("journal") or "").strip(),
                "volume": str(raw.get("volume") or "").strip(),
                "issue": str(raw.get("issue") or "").strip(),
                "pages": str(raw.get("pages") or "").strip(),
                "doi": re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(raw.get("doi") or "").strip(), flags=re.I).rstrip("."),
                "abstract": str(raw.get("abstract") or "").strip(),
                "source": str(raw.get("source") or "workspace").strip(),
                "download_status": str(raw.get("download_status") or ("downloaded" if raw.get("fulltext") else "pending")),
                "fulltext": copy.deepcopy(raw.get("fulltext")) if isinstance(raw.get("fulltext"), dict) else (
                    {"ok": True, "text": str(raw["fulltext"])} if isinstance(raw.get("fulltext"), str) and raw.get("fulltext") else None
                ),
                "multimodal_kb": copy.deepcopy(raw.get("multimodal_kb")) if isinstance(raw.get("multimodal_kb"), dict) else None,
                "screening": copy.deepcopy(raw.get("screening")) if isinstance(raw.get("screening"), dict) else None,
                "cards": list(copy.deepcopy(raw.get("cards") or [])),
            }
            draft["pool"].append(ent)
            pidx[nd] = ent
            summary["new_docs"] += 1
        else:
            for fk in ("title", "authors", "year", "journal", "volume", "issue", "pages", "doc_type", "abstract"):
                if not existing.get(fk) and raw.get(fk):
                    existing[fk] = str(raw[fk]).strip() if fk != "year" else raw[fk]
            if not existing.get("doi") and raw.get("doi"):
                existing["doi"] = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(raw["doi"]).strip(), flags=re.I).rstrip(".")
            if not existing.get("screening") and isinstance(raw.get("screening"), dict):
                existing["screening"] = copy.deepcopy(raw["screening"])
            if not existing.get("cards") and isinstance(raw.get("cards"), list) and raw.get("cards"):
                existing["cards"] = copy.deepcopy(raw["cards"])
            raw_ft = raw.get("fulltext")
            cur_ft = existing.get("fulltext") if isinstance(existing.get("fulltext"), dict) else {}
            if raw_ft and (not cur_ft or (not cur_ft.get("ok") and not cur_ft.get("text"))):
                existing["fulltext"] = copy.deepcopy(raw_ft) if isinstance(raw_ft, dict) else {"ok": True, "text": str(raw_ft)}
        # 仅本地只读回填 litkb 缺失元数据（无库时静默返回原样）
        try:
            tgt = existing if existing is not None else ent
            bf = _backfill_ref_meta(tgt, lib_idx)
            if bf is not tgt:
                tgt.update(bf)
        except Exception:
            pass
        summary["synced_docs"] += 1

    lib_idx = _litkb_library_index()

    # 1. 文献池.json
    pool_file = root / "文献池.json"
    if pool_file.is_file():
        try:
            pdata = json.loads(pool_file.read_text(encoding="utf-8"))
            summary["sources"].append("文献池.json")
            entries = pdata.get("entries") if isinstance(pdata, dict) else pdata
            if isinstance(entries, dict):
                for k, v in entries.items():
                    if isinstance(v, dict):
                        _merge_doc(v, fallback_id=str(k))
            elif isinstance(entries, list):
                for v in entries:
                    if isinstance(v, dict):
                        _merge_doc(v)
            if isinstance(pdata, dict):
                if not draft.get("criteria") and isinstance(pdata.get("criteria"), list):
                    draft["criteria"] = copy.deepcopy(pdata["criteria"])
                    if draft["criteria"] and not draft.get("criteria_version"):
                        draft["criteria_version"] = 1
                if isinstance(pdata.get("queries"), list):
                    have_q = {str(q.get("query") or q) for q in (draft.get("queries") or [])}
                    for q in pdata["queries"]:
                        qs = str(q.get("query") if isinstance(q, dict) else q).strip()
                        if qs and qs not in have_q:
                            draft.setdefault("queries", []).append(q if isinstance(q, dict) else {"query": qs, "source": "workspace"})
                            have_q.add(qs)
        except (OSError, ValueError):
            pass

    # 2. 图表登记.json
    fig_file = root / "图表登记.json"
    if fig_file.is_file():
        try:
            fdata = json.loads(fig_file.read_text(encoding="utf-8"))
            summary["sources"].append("图表登记.json")
            fentries = fdata.get("entries") if isinstance(fdata, dict) else fdata
            items = list(fentries.items()) if isinstance(fentries, dict) else [
                (str(x.get("fig_id") or x.get("id") or f"fig{i}"), x)
                for i, x in enumerate(fentries or [], 1) if isinstance(x, dict)
            ]
            figs = draft.setdefault("figures", {})
            for fk, fv in items:
                if not isinstance(fv, dict):
                    continue
                fid = str(fv.get("fig_id") or fv.get("id") or fk).strip()
                cap = str(fv.get("caption") or fv.get("title") or "").strip()
                fpath = str(fv.get("file") or fv.get("path") or fv.get("svg") or "").strip()
                if not fid or (not cap and not fpath):
                    continue
                cur = figs.get(fid)
                if cur is None:
                    figs[fid] = {
                        "fig_id": fid,
                        "cid": str(fv.get("cid") or fv.get("chapter") or "").strip(),
                        "kind": str(fv.get("kind") or "figure").strip().lower(),
                        "caption": cap or fid,
                        "file": fpath,
                        "markdown": str(fv.get("markdown") or "").strip(),
                        "doc_ids": [str(x) for x in (fv.get("doc_ids") or [])],
                    }
                    summary["synced_figures"] += 1
                else:
                    if not cur.get("file") and fpath:
                        cur["file"] = fpath
                    if not cur.get("caption") and cap:
                        cur["caption"] = cap
        except (OSError, ValueError):
            pass

    # 3. fulltext/
    ft_dir = root / "fulltext"
    if ft_dir.is_dir():
        matched_any = False
        for fp in sorted(ft_dir.iterdir()):
            if not fp.is_file() or fp.suffix.lower() not in (".md", ".txt", ".xml"):
                continue
            ent = pidx.get(_norm_id(fp.stem))
            if ent is None or ((ent.get("fulltext") or {}).get("ok") and (ent.get("fulltext") or {}).get("text")):
                continue
            try:
                txt = fp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if txt.strip():
                ent["fulltext"] = {"ok": True, "text": txt, "path": f"fulltext/{fp.name}", "chars": len(txt)}
                ent["download_status"] = "downloaded"
                summary["synced_fulltexts"] += 1
                matched_any = True
        if matched_any:
            summary["sources"].append("fulltext/")

    # 4. outline.md（仅在尚未设定 outline 时温和导入骨架）
    ol_file = root / "outline.md"
    if ol_file.is_file() and not (draft.get("outline") or []):
        try:
            ol_txt = ol_file.read_text(encoding="utf-8")
            chs: list[dict[str, Any]] = []
            cur_ch: dict[str, Any] | None = None
            for ln in ol_txt.splitlines():
                mh = re.match(r"^\s*(#{1,2})\s+(.+?)\s*$", ln)
                if mh:
                    hashes, t = mh.group(1), mh.group(2).strip()
                    if hashes == "#" and not chs:
                        if not draft.get("title"):
                            t = _clean_doc_title(t)
                            draft["title"] = t
                            draft.setdefault("front_matter", {})["title"] = t
                        continue
                    idx = len(chs) + 1
                    ct = _RE_ZERO_INTRO.sub(r"\1", t)
                    unnum = ct.lower() in _UNNUMBERED_TITLES
                    cur_ch = {
                        "cid": f"ch{idx}",
                        "title": ct,
                        "target_chars": 800,
                        "doc_ids": [],
                        "figure_ids": [],
                        "required_info": [],
                        "key_points": [],
                        "unnumbered": unnum,
                        "allow_no_docs": False,
                    }
                    chs.append(cur_ch)
                elif cur_ch is not None:
                    mb = re.match(r"^\s*[-*+]\s+(.+?)\s*$", ln)
                    if mb and len(cur_ch["required_info"]) < 8:
                        pt = mb.group(1).strip()
                        if pt:
                            cur_ch["required_info"].append(pt)
                            cur_ch["key_points"].append(pt)
            if chs:
                draft["outline"] = chs
                summary["synced_outline_chapters"] = len(chs)
                summary["sources"].append("outline.md")
        except OSError:
            pass
    return summary


def _compute_diagnose(state: dict) -> dict[str, Any]:
    """五维非侵入式文稿与结构体检（prose_style / format_structure / citations / visuals / coverage）。"""
    findings: list[dict[str, Any]] = []
    outline = state.get("outline") or []
    sections = state.get("sections") or {}
    figures = state.get("figures") or {}
    tables = state.get("tables") or {}
    pool = state.get("pool") or []
    pidx = _pool_index(state)

    def add_f(dim: str, sev: str, code: str, loc: str, detail: str, fix: str, action_hint: str) -> None:
        findings.append({
            "dimension": dim,
            "severity": sev,
            "code": code,
            "location": loc,
            "detail": detail,
            "fix": fix,
            "action_hint": action_hint,
        })

    # 预计算全稿图表全局序号，供引用核对
    fig_seq_map: dict[str, int] = {}
    tbl_seq_map: dict[str, int] = {}
    f_seq = 0
    t_seq = 0
    for ch in outline:
        for fig in _chapter_figures(ch, figures):
            fid = str(fig.get("fig_id") or "")
            if str(fig.get("kind") or "figure").lower() == "table":
                t_seq += 1
                tbl_seq_map[fid] = t_seq
            else:
                f_seq += 1
                fig_seq_map[fid] = f_seq
        for tbl in _chapter_tables(ch, tables):
            t_seq += 1
            tbl_seq_map[str(tbl.get("tab_id") or "")] = t_seq

    max_num_cite = 0
    for ch in outline:
        cid = str(ch.get("cid") or "")
        ctitle = str(ch.get("title") or cid).strip()
        if _RE_ZERO_INTRO.match(ctitle):
            add_f("format_structure", "major", "ZERO_CHAPTER", f"outline:{cid}",
                  f"引言章标题带零号 `{ctitle}`", "改为不编号的 `引言`",
                  "tune 或 set_outline 去掉 `0 `")

        sec = sections.get(cid) or {}
        raw_txt = str(sec.get("content") or "")
        if not raw_txt.strip():
            add_f("coverage", "major", "EMPTY_SECTION", f"section:{cid}",
                  f"章节 `{cid}`（{ctitle}）尚未起草正文",
                  "先取 evidence_pack 再调 write_section 起草本章",
                  f"write_section(cid='{cid}')")
            continue

        # Dimension 1: prose_style
        if _RE_PLACEHOLDER.search(raw_txt):
            add_f("prose_style", "critical", "PLACEHOLDER", f"section:{cid}",
                  "正文含占位符（TODO/TBD/待补充等）", "替换为真实论证内容与引注",
                  f"patch_section(cid='{cid}')")
        if _RE_RK_MARKER.search(raw_txt) or re.search(r"表\s*\d+[^\n]*\t", raw_txt):
            add_f("prose_style", "major", "MARKUP_OR_TAB_LEAK", f"section:{cid}",
                  "正文混入 `<!--rk:...-->` 内部标记或题注末尾 tab 空白",
                  "运行 tune 清除内部标记与多余 tab", "tune")
        long_sents = [s.strip() for s in re.split(r"[。！？\n]+", raw_txt) if len(s.strip()) > 120]
        if long_sents:
            add_f("prose_style", "minor", "LONG_SENTENCE", f"section:{cid}",
                  f"检测到 {len(long_sents)} 句超过 120 字（首句 {len(long_sents[0])} 字：`{long_sents[0][:28]}…`）",
                  "按主谓宾与因果分句拆短句", f"patch_section(cid='{cid}')")
        cliches = _RE_CLICHE.findall(raw_txt)
        if cliches:
            add_f("prose_style", "minor", "CLICHE_HIT", f"section:{cid}",
                  f"检测到空转套话：{cliches[:3]}", "删去起手空话，直入实证对比或机制结论",
                  f"tune / patch_section(cid='{cid}')")
        zombies = _RE_ZOMBIE_NOM.findall(raw_txt)
        if len(zombies) >= 2:
            add_f("prose_style", "minor", "ZOMBIE_NOMINALIZATION", f"section:{cid}",
                  f"高频抽象动词搭配 {zombies[:3]}", "将 `进行/做出+名词` 改为直接主动动词",
                  f"patch_section(cid='{cid}')")
        if len(_RE_BULLET_LINE.findall(raw_txt)) >= 3:
            add_f("prose_style", "major", "BULLET_LIST_IN_PROSE", f"section:{cid}",
                  "正文连续出现多行项目符号列表", "改写为连贯学术对比段落或使用 register_table 建三线表",
                  f"patch_section(cid='{cid}')")
        paras = [re.sub(r"[，。；、！？\s]+$", "", p.strip()) for p in re.split(r"\n\s*\n", raw_txt) if p.strip()]
        for pi_idx in range(len(paras) - 1):
            p1, p2 = paras[pi_idx], paras[pi_idx + 1]
            if len(p1) >= 18 and len(p2) >= 18 and p1[-12:] == p2[-12:]:
                add_f("prose_style", "minor", "TAIL_REPEAT", f"section:{cid}",
                      f"相邻两段结尾高度雷同（`…{p1[-12:]}`）", "改写衔接句避免模板化收束",
                      f"patch_section(cid='{cid}')")
                break

        # Dimension 3: citations
        exp_txt = _expand_multi_cites(raw_txt)
        if exp_txt != raw_txt and "【" in raw_txt:
            add_f("format_structure", "minor", "BRACKET_STYLE_MIX", f"section:{cid}",
                  "正文含 `【...】` 引注，可能导致前端未识别为上标", "运行 tune 统一转换为标准 `[doc_id]` / `[N]`",
                  "tune")
        unbound: list[str] = []
        exp_docs = {_norm_id(d) for d in (ch.get("doc_ids") or []) if str(d).strip()}
        for m_c in _RE_CITE_DOC.finditer(exp_txt):
            tok = m_c.group(1).strip()
            if tok.isdigit():
                num_v = int(tok)
                if num_v > max_num_cite + 1:
                    add_f("citations", "minor", "NUMERIC_CITE_ORDER", f"section:{cid}",
                          f"数字引注 `[{num_v}]` 跳跃出现（当前最大顺延号应为 {max_num_cite + 1}）",
                          "改用 `[doc_id]` 由 compile 按首现序自动重排，或核对引注顺序",
                          f"patch_section(cid='{cid}')")
                if num_v > max_num_cite:
                    max_num_cite = num_v
            else:
                nt = _norm_id(tok)
                if nt not in pidx:
                    add_f("citations", "critical", "ORPHAN_CITE", f"section:{cid}",
                          f"引注 `[{tok}]` 不在文献池内", "补录文献到文献池或删去未核验引注",
                          "ingest_docs 或 patch_section")
                elif exp_docs and nt not in exp_docs:
                    unbound.append(tok)
        if unbound:
            add_f("citations", "minor", "UNBOUND_CITE", f"section:{cid}",
                  f"引注 {unbound[:4]} 不在本章大纲 doc_ids 绑定列表内",
                  "确认归属章节或补充 bind_chapter", f"bind_chapter(cid='{cid}')")

        # Dimension 4: visuals
        for fig in _chapter_figures(ch, figures):
            fid = str(fig.get("fig_id") or "")
            fkind = str(fig.get("kind") or "figure").lower()
            cap = str(fig.get("caption") or "").strip()
            prefix = f"表 {tbl_seq_map.get(fid, '')}".strip() if fkind == "table" else f"图 {fig_seq_map.get(fid, '')}".strip()
            if (fid not in raw_txt) and (prefix not in raw_txt) and (prefix.replace(" ", "") not in raw_txt) and (not cap or cap[:10] not in raw_txt):
                add_f("visuals", "major", "UNREFERENCED_VISUAL", f"section:{cid}:{fid}",
                      f"已登记图表 `{fid}`（{prefix or cap[:16]}）未在本章正文中被呼应提及",
                      f"在 `{cid}` 正文适当位置加入 `（见{prefix or fid}）` 论证呼应",
                      f"patch_section(cid='{cid}')")
        for tbl in _chapter_tables(ch, tables):
            tid = str(tbl.get("tab_id") or "")
            tseq = tbl_seq_map.get(tid, "")
            tlabel = f"表 {tseq}".strip()
            if (tid not in raw_txt) and (tlabel not in raw_txt) and (tlabel.replace(" ", "") not in raw_txt):
                add_f("visuals", "major", "UNREFERENCED_VISUAL", f"section:{cid}:{tid}",
                      f"已登记三线表 `{tid}`（{tlabel}）未在本章正文中被提及",
                      f"在 `{cid}` 正文中引用 `（见{tlabel}）` 并讨论核心差异",
                      f"patch_section(cid='{cid}')")

        # Dimension 5: coverage
        sec_rep = _check_section_prose(
            cid, raw_txt, int(ch.get("target_chars") or 0),
            required_info=ch.get("required_info") or ch.get("key_points") or [],
            expected_doc_ids=ch.get("doc_ids") or [],
        )
        miss_info = (sec_rep.get("info_coverage") or {}).get("missing") or []
        if miss_info:
            add_f("coverage", "major", "REQUIRED_INFO_GAP", f"section:{cid}",
                  f"大纲规定要点尚缺：{miss_info[:4]}",
                  "调用 evidence_pack 补足上述要点的文献证据",
                  f"patch_section(cid='{cid}')")
        t_chars = int(ch.get("target_chars") or 0)
        if t_chars > 0 and sec_rep["chars"] < t_chars * 0.6:
            add_f("coverage", "minor", "UNDER_TARGET_CHARS", f"section:{cid}",
                  f"本章 {sec_rep['chars']} 字，低于目标 {t_chars} 字的 60%",
                  "深化机制比较与定量证据讨论", f"patch_section(cid='{cid}')")
        if sec_rep.get("missing_bound_docs"):
            add_f("citations", "minor", "MISSING_BOUND_DOCS", f"section:{cid}",
                  f"大纲绑定文献尚未全部引用：{sec_rep['missing_bound_docs'][:5]}",
                  "确认是否在本章补引或调纲移除", f"patch_section(cid='{cid}')")

    # Dimension 2: bibliography / table structural integrity
    for ent in pool:
        if (ent.get("screening") or {}).get("verdict") == "include":
            did = str(ent.get("doc_id") or "")
            doi = str(ent.get("doi") or "").strip()
            norm_d = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I).rstrip(".")
            if doi and not _RE_DOI_VALID.match(norm_d):
                add_f("format_structure", "major", "BROKEN_DOI", f"pool:{did}",
                      f"文献 `{did}` 的 DOI 格式异常：`{doi}`", "核对并修正 DOI 或清空无效值",
                      "ingest_docs")
            if not str(ent.get("year") or "").strip():
                add_f("format_structure", "minor", "MISSING_REF_YEAR", f"pool:{did}",
                      f"已纳入文献 `{did}` 缺发表年份 year", "补全年份以满足 GB/T 7714 体例",
                      "ingest_docs")

    for tid, tbl in (tables or {}).items():
        hdr = tbl.get("headers") or []
        bad_r = [i + 1 for i, r in enumerate(tbl.get("rows") or []) if len(list(r)) != len(hdr)]
        if not hdr or bad_r:
            add_f("visuals", "critical", "TABLE_COL_MISMATCH", f"table:{tid}",
                  f"三线表 `{tid}` 表头或第 {bad_r} 行列数与表头不一致",
                  "使用 patch_table 对齐表头与每行列数", f"patch_table(tab_id='{tid}')")

    counts = {
        "critical": sum(1 for x in findings if x["severity"] == "critical"),
        "major": sum(1 for x in findings if x["severity"] == "major"),
        "minor": sum(1 for x in findings if x["severity"] == "minor"),
        "total": len(findings),
    }
    by_dim: dict[str, int] = {}
    for x in findings:
        by_dim[x["dimension"]] = by_dim.get(x["dimension"], 0) + 1
    nxt = {"op": "compile", "reason": "体检无严重项，可直接编译成稿"}
    if findings:
        if any(x["action_hint"] == "tune" or "tune" in x["action_hint"] for x in findings):
            nxt = {"op": "tune", "reason": f"发现 {counts['total']} 项可调修点（先跑 tune 自动清洗，再按 findings 逐项精修）"}
        else:
            top = findings[0]
            nxt = {"op": "patch_section", "reason": f"[{top['severity']}] {top['location']}: {top['fix']}"}
    return {
        "ok": counts["critical"] == 0,
        "counts": counts,
        "by_dimension": by_dim,
        "findings": findings,
        "next_action": nxt,
    }


def _apply_safe_tune(draft: dict) -> dict[str, Any]:
    """确定性安全清洗：移除 rk 内部注释/多余 tab、展开【18，19】引注、去引言零号、清洗套话与 DOI。"""
    changes: list[str] = []
    # 1. 大纲引言去零号
    for ch in (draft.get("outline") or []):
        t = str(ch.get("title") or "").strip()
        if _RE_ZERO_INTRO.match(t):
            ch["title"] = _RE_ZERO_INTRO.sub(r"\1", t)
            ch["unnumbered"] = True
            changes.append(f"大纲 `{ch.get('cid')}` 标题 `{t}` 去零号")

    # 2. 正文与章节清洗
    sections = draft.get("sections") or {}
    for ch in (draft.get("outline") or []):
        cid = str(ch.get("cid") or "")
        sec = sections.get(cid)
        if not sec or not str(sec.get("content") or "").strip():
            continue
        orig = str(sec["content"])
        cleaned = _RE_RK_MARKER.sub("", orig)
        cleaned = re.sub(r"[ \t]+(\n|$)", r"\1", cleaned)
        cleaned = _expand_multi_cites(cleaned)
        polished, p_chgs = _polish_prose(cleaned)
        if polished != orig:
            sec_rep = _check_section_prose(
                cid, polished, int(ch.get("target_chars") or 0),
                required_info=ch.get("required_info") or ch.get("key_points") or [],
                expected_doc_ids=ch.get("doc_ids") or [],
            )
            sections[cid] = {
                "content": polished,
                "chars": sec_rep["chars"],
                "citations": sec_rep["citations"],
                "issues": sec_rep["issues"],
                "polished": True,
                "polish_changes": p_chgs,
            }
            changes.append(f"清洗并润色章节 `{cid}`" + (f"（{'；'.join(p_chgs)}）" if p_chgs else ""))
            draft["assembled"] = False

    # 3. 图表与三线表清理 rk 标记与 tab
    for fid, fig in (draft.get("figures") or {}).items():
        for k in ("caption", "markdown"):
            v = str(fig.get(k) or "")
            nv = _RE_RK_MARKER.sub("", v).replace("\t", " ").strip()
            if nv != v:
                fig[k] = nv
                changes.append(f"清理图表 `{fid}` {k} 内部标记/空白")
    for tid, tbl in (draft.get("tables") or {}).items():
        cap = str(tbl.get("caption") or "")
        ncap = _clean_cell_text(cap)
        if ncap != cap:
            tbl["caption"] = ncap
            changes.append(f"清理三线表 `{tid}` 题注空白")

    # 4. 文献池 DOI 规范化
    for ent in (draft.get("pool") or []):
        doi = str(ent.get("doi") or "").strip()
        if doi:
            ndoi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I).rstrip(".")
            if ndoi != doi:
                ent["doi"] = ndoi
                changes.append(f"规范化 `{ent.get('doc_id')}` DOI")

    diag_after = _compute_diagnose(draft)
    return {
        "n_changes": len(changes),
        "changes": changes,
        "diagnose": diag_after,
    }


def export_outline_markdown(state: dict) -> str:
    """将写作台结构化大纲投影为标准 `outline.md`（含核心要点、绑定文献/DOI、目标字数与图表规划）。"""
    outline = state.get("outline") or []
    if not outline:
        return ""
    fm = state.get("front_matter") or {}
    title = _clean_doc_title(fm.get("title") or state.get("title") or "论文").strip()
    pidx = _pool_index(state)
    figures = state.get("figures") or {}
    tables = state.get("tables") or {}
    lines: list[str] = [f"# {title}（大纲）", ""]
    body_seq = 0
    for ch in outline:
        cid = str(ch.get("cid") or "")
        ctitle = _RE_ZERO_INTRO.sub(r"\1", str(ch.get("title") or cid).strip())
        if ctitle.lower() in _UNNUMBERED_TITLES or ch.get("unnumbered"):
            lines.append(f"## {ctitle}")
        else:
            body_seq += 1
            clean_t = re.sub(r"^\d+(?:\.\d+)*\s*[、.．]?\s*", "", ctitle)
            lines.append(f"## {body_seq} {clean_t}")
        req_pts = ch.get("required_info") or ch.get("key_points") or []
        lines.append(f"- ① 核心要点：{'；'.join(str(x) for x in req_pts) if req_pts else '围绕本章主题展开论证'}")
        doc_tags: list[str] = []
        for did in (ch.get("doc_ids") or []):
            sd = str(did).strip()
            if not sd:
                continue
            ent = pidx.get(_norm_id(sd))
            doi = str((ent or {}).get("doi") or "").strip()
            doc_tags.append(f"{sd} ({doi})" if doi else sd)
        if doc_tags:
            lines.append(f"- ② 绑定文献：{', '.join(doc_tags)}")
        elif ch.get("allow_no_docs"):
            lines.append("- ② 绑定文献：本章为结构/过渡说明，不引文献")
        else:
            lines.append("- ② 绑定文献：待补绑定 doc_id")
        tgt = int(ch.get("target_chars") or 0)
        lines.append(f"- ③ 目标字数：{tgt if tgt > 0 else 800} 字")
        ch_figs = [str(f.get("fig_id") or "") for f in _chapter_figures(ch, figures)]
        ch_tbls = [str(t.get("tab_id") or "") for t in _chapter_tables(ch, tables)]
        vis_all = [x for x in ch_figs + ch_tbls if x]
        lines.append(f"- ④ 图表：{'、'.join(vis_all) if vis_all else '本章不配图'}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def compile_manuscript(state: dict, out_md: str | Path = _studio.MANUSCRIPT_NAME) -> dict:
    """把分章草稿、先导图表与结构化三线表按大纲拼装成出版态 Markdown（引注按首现序重排为 [1..N]）。"""
    fm = state.get("front_matter") or {}
    title = _clean_doc_title(fm.get("title") or state.get("title") or "未命名论文")
    outline = state.get("outline") or []
    sections = state.get("sections") or {}
    figures = state.get("figures") or {}
    tables = state.get("tables") or {}
    pidx = _pool_doi_index(state)
    if not outline:
        raise WriterError("尚未设定大纲（set_outline），无法编译。")

    # 1. 按章节顺序扫描正文、未内嵌图表与三线表中的 [doc_id]，建立首现顺序编号表
    cite_order: list[str] = []
    canonical_map: dict[str, dict] = {}

    def _canon_doc_key(raw_tok: str) -> str | None:
        ent = _pool_lookup(pidx, raw_tok)
        if ent is None:
            return None
        ck = _norm_id(ent.get("doc_id") or raw_tok)
        if ck:
            canonical_map[ck] = ent
        return ck or None

    def _scan_cites(text_chunk: str) -> None:
        for m in _RE_CITE_DOC.finditer(text_chunk or ""):
            nt = _canon_doc_key(m.group(1).strip())
            if nt and nt not in cite_order:
                cite_order.append(nt)

    for ch in outline:
        cid = str(ch.get("cid") or "")
        txt = _expand_multi_cites(str((sections.get(cid) or {}).get("content") or ""))
        _scan_cites(txt)
        for fig in _chapter_figures(ch, figures):
            if not _fig_already_embedded(fig, txt):
                _scan_cites(str(fig.get("caption") or ""))
                _scan_cites(str(fig.get("markdown") or ""))
                for ds in (fig.get("doc_ids") or []):
                    nt = _canon_doc_key(str(ds))
                    if nt and nt not in cite_order:
                        cite_order.append(nt)
        for tbl in _chapter_tables(ch, tables):
            if not _fig_already_embedded(tbl, txt):
                _scan_cites(str(tbl.get("caption") or ""))
                _scan_cites(str(tbl.get("notes") or ""))
                for r in (tbl.get("rows") or []):
                    for c in r:
                        _scan_cites(str(c))
                for ds in (tbl.get("doc_ids") or []):
                    nt = _canon_doc_key(str(ds))
                    if nt and nt not in cite_order:
                        cite_order.append(nt)

    doc_to_n = {did: i + 1 for i, did in enumerate(cite_order)}

    def _repl_cites(s: str) -> str:
        def _repl(m):
            nt = _canon_doc_key(m.group(1).strip())
            if nt and nt in doc_to_n:
                return f"[{doc_to_n[nt]}]"
            return m.group(0)
        return _RE_CITE_DOC.sub(_repl, s)

    # 2. 组装文稿
    lines: list[str] = [f"# {title}", ""]
    if fm.get("authors"):
        lines.extend([f"作者：{fm['authors']}", ""])
    if fm.get("affiliation"):
        lines.extend([f"单位：{fm['affiliation']}", ""])
    if fm.get("abstract"):
        lines.extend([f"摘要：{fm['abstract']}", ""])
    if fm.get("keywords"):
        lines.extend([f"关键词：{fm['keywords']}", ""])

    body_seq = 0
    fig_seq = 0
    tbl_seq = 0
    n_figures_embedded = 0
    for ch in outline:
        cid = str(ch.get("cid") or "")
        ctitle = str(ch.get("title") or cid).strip()
        ctitle = _RE_ZERO_INTRO.sub(r"\1", ctitle)
        raw_body = _expand_multi_cites(_RE_RK_MARKER.sub("", str((sections.get(cid) or {}).get("content") or "")).strip())
        unnum_ch = ctitle.lower() in _UNNUMBERED_TITLES or bool(ch.get("unnumbered"))
        dup_head = _dup_chapter_heading(raw_body, ctitle, None if unnum_ch else body_seq + 1)
        if dup_head is not None:
            raw_body = "\n".join(raw_body.splitlines()[1:]).lstrip("\n")
            base_t = re.sub(r"^\d+(?:\.\d+)*\s*[、.．]?\s*", "", ctitle).strip()
            if not unnum_ch and len(dup_head) > len(base_t) and dup_head.startswith(base_t):
                ctitle = dup_head
        if unnum_ch:
            lines.append(f"## {ctitle}")
        else:
            body_seq += 1
            clean_t = re.sub(r"^\d+(?:\.\d+)*\s*[、.．]?\s*", "", ctitle)
            lines.append(f"## {body_seq} {clean_t}")
        lines.append("")
        if raw_body:
            lines.extend([_repl_cites(raw_body), ""])
        for fig in _chapter_figures(ch, figures):
            if _fig_already_embedded(fig, raw_body):
                n_figures_embedded += 1
                continue
            kind = str(fig.get("kind") or "figure").lower()
            cap_text = _repl_cites(_clean_cell_text(fig.get("caption") or fig.get("fig_id") or ""))
            src_refs = ""
            if fig.get("doc_ids"):
                tags = []
                for d in fig["doc_ids"]:
                    ck = _canon_doc_key(str(d))
                    if ck and ck in doc_to_n:
                        tags.append(f"[{doc_to_n[ck]}]")
                if tags:
                    src_refs = f"（来源：{''.join(tags)}）"
            fpath = str(fig.get("file") or "").strip()
            fmd = _repl_cites(_RE_RK_MARKER.sub("", str(fig.get("markdown") or "")).strip())
            n_figures_embedded += 1
            if kind == "table":
                tbl_seq += 1
                lines.append(f"表 {tbl_seq}　{cap_text}{src_refs}")
                if fmd:
                    lines.append(fmd)
                elif fpath:
                    lines.append(f"[{cap_text}]({fpath})")
                lines.append("")
            else:
                fig_seq += 1
                if fpath:
                    lines.append(f"![{cap_text}]({fpath})")
                elif fmd:
                    lines.append(fmd)
                lines.append(f"图 {fig_seq}　{cap_text}{src_refs}")
                lines.append("")
        for tbl in _chapter_tables(ch, tables):
            if _fig_already_embedded(tbl, raw_body):
                n_figures_embedded += 1
                continue
            tbl_seq += 1
            n_figures_embedded += 1
            lines.append(_render_table_markdown(tbl, tbl_seq, repl_fn=_repl_cites, cite_map=doc_to_n))
            lines.append("")

    if cite_order:
        lines.extend(["## 参考文献", ""])
        lib_idx = _litkb_library_index()
        for did in cite_order:
            n = doc_to_n[did]
            ent = _backfill_ref_meta(canonical_map.get(did) or pidx[did], lib_idx)
            lines.append(f"[{n}] {_format_ref_entry(ent)}")
        lines.append("")

    md_text = "\n".join(lines).strip() + "\n"
    p = Path(out_md)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(md_text, encoding="utf-8", newline="\n")
    back = p.read_text(encoding="utf-8")
    return {
        "ok": back == md_text,
        "md": str(p),
        "bytes": p.stat().st_size,
        "chars": len(md_text),
        "n_citations": len(cite_order),
        "n_figures": n_figures_embedded,
        "citation_map": doc_to_n,
        "readback_equal": back == md_text,
        "markdown": md_text,
    }


def _parse(action) -> dict:
    if isinstance(action, str):
        try:
            action = json.loads(action)
        except ValueError as ex:
            raise WriterError(f"action 不是合法 JSON：{ex}") from ex
    if not isinstance(action, dict):
        raise WriterError("action 必须是对象或 JSON 字符串。")
    return copy.deepcopy(action)


def apply(action, path: str | Path = STATE_NAME, *,
          out_md: str | Path | None = None,
          out_html: str | Path | None = None) -> dict:
    p = state_path(path)
    try:
        a = _parse(action)
    except WriterError as ex:
        return _result(False, error=str(ex), next="发 {\"op\":\"guide\"} 查看工作流指令。")
    op = str(a.pop("op", "") or "").strip()
    if op not in OPS:
        return _result(False, error=f"未知动作 `{op}`（支持：{'、'.join(OPS)}）",
                       ops=list(OPS))
    if a.get("state_path"):
        p = state_path(a.pop("state_path"))
    else:
        a.pop("state_path", None)

    present = p.exists()
    state = load(p)

    exp = a.pop("expected_revision", None)
    if exp is not None and present:
        try:
            exp_i = int(exp)
        except (TypeError, ValueError):
            return _result(False, op=op, error="expected_revision 不是整数",
                           revision=state.get("revision", 0))
        if exp_i != int(state.get("revision", 0)):
            return _result(False, op=op, error="REVISION_CONFLICT：写作台状态已被改动",
                           current_revision=state.get("revision", 0),
                           expected_revision=exp_i)

    if op == "guide":
        return _result(True, op=op, guide=GUIDE, ops=list(OPS),
                       revision=state.get("revision", 0))
    if op == "status":
        st_rep = compute_status(state)
        return _result(True, op=op, present=present, revision=state.get("revision", 0),
                       **st_rep)
    if op == "describe":
        st_rep = compute_status(state)
        return _result(True, op=op, present=present, revision=state.get("revision", 0),
                       title=state.get("title") or "未命名写作项目",
                       stages=st_rep["stages"], next_action=st_rep["next_action"],
                       total_chars=st_rep["total_chars"])
    if op == "inspect":
        cid = str(a.get("cid") or "").strip()
        if cid:
            ch = next((c for c in state["outline"] if str(c.get("cid")) == cid), None)
            sec = state["sections"].get(cid)
            return _result(ch is not None or sec is not None, op=op, cid=cid,
                           chapter=copy.deepcopy(ch), section=copy.deepcopy(sec))
        did = _norm_id(a.get("doc_id"))
        if did:
            ent = _pool_index(state).get(did)
            return _result(ent is not None, op=op, doc_id=did, entry=copy.deepcopy(ent))
        return _result(False, op=op, error="inspect 需传 cid 或 doc_id。")
    if op == "query":
        return _result(True, op=op, present=present, state=copy.deepcopy(state),
                       state_path=str(p), revision=state.get("revision", 0),
                       status=compute_status(state))
    if op == "evidence_pack":
        cid = str(a.get("cid") or "").strip()
        ch, valid_cids = _resolve_outline_cid(state.get("outline") or [], cid)
        if ch is None:
            return _result(False, op=op, error=f"大纲里找不到章节 `{cid}`（可用章节 cid：{valid_cids}）")
        cid = str(ch.get("cid") or cid)
        pidx = _pool_doi_index(state)
        lib_idx = _litkb_library_index()
        docs_pack = []
        seen_pack: set[str] = set()
        for did in (ch.get("doc_ids") or []):
            ent = _pool_lookup(pidx, did)
            if ent:
                ed = _norm_id(ent.get("doc_id"))
                if ed in seen_pack:
                    continue
                seen_pack.add(ed)
                ent_full = _backfill_ref_meta(ent, lib_idx)
                mm = ent.get("multimodal_kb") or {}
                docs_pack.append({
                    "doc_id": ent["doc_id"],
                    "doi": ent_full.get("doi", ""),
                    "title": ent_full.get("title", ""),
                    "authors": ent_full.get("authors", ""),
                    "journal": ent_full.get("journal", ""),
                    "year": ent_full.get("year", ""),
                    "verdict": (ent.get("screening") or {}).get("verdict"),
                    "cards": copy.deepcopy(ent.get("cards") or []),
                    "multimodal_summary": {
                        "n_tables": len(mm.get("tables") or []),
                        "n_figures": len(mm.get("figures") or []),
                        "n_metrics": len(mm.get("metrics") or []),
                    },
                })
        ch_figs = copy.deepcopy(_chapter_figures(ch, state.get("figures") or {}))
        return _result(True, op=op, cid=cid, chapter_title=ch.get("title"),
                       required_info=ch.get("required_info") or ch.get("key_points") or [],
                       key_points=ch.get("key_points") or ch.get("required_info") or [],
                       figure_ids=ch.get("figure_ids") or [],
                       registered_figures=ch_figs,
                       target_chars=ch.get("target_chars") or 0,
                       evidence=docs_pack,
                       next=f"直接用上述精读卡与先导图表起草本章：write_section(cid='{cid}', content=...)。")
    if op == "diagnose":
        diag = _compute_diagnose(state)
        d_ok = bool(diag.pop("ok", False))
        return _result(d_ok, op=op, present=present, revision=state.get("revision", 0), **diag)
    if op == "verify":
        v = _compute_verify(state)
        v_ok = bool(v.pop("ok", False))
        return _result(v_ok, op=op, present=present, revision=state.get("revision", 0), **v)

    if op == "compile":
        try:
            if a.get("out"):
                cand = Path(str(a["out"]))
                dest_md = cand if cand.is_absolute() else p.parent / cand
            elif out_md:
                dest_md = Path(out_md)
            else:
                dest_md = p.with_name(_studio.MANUSCRIPT_NAME)
            comp = compile_manuscript(state, dest_md)
        except WriterError as ex:
            return _result(False, op=op, error=str(ex))
        v = _compute_verify(state)
        diag = _compute_diagnose(state)
        st_rep = compute_status(state)
        dest_html = Path(out_html) if out_html else p.with_name(_studio.HTML_NAME)
        sh = _studio.render_html(state, st_rep, verify_rep=v, diag_rep=diag, out_html=dest_html,
                                 compiled_md=comp["markdown"])
        comp_ok = bool(comp.pop("ok", False))
        return _result(comp_ok, op=op, revision=state.get("revision", 0),
                       verify=v, diagnose=diag, studio_html=sh.get("html"), **comp)

    if op == "render":
        st_rep = compute_status(state)
        v = _compute_verify(state)
        diag = _compute_diagnose(state)
        dest_html = Path(out_html) if out_html else p.with_name(_studio.HTML_NAME)
        sh = _studio.render_html(state, st_rep, verify_rep=v, diag_rep=diag, out_html=dest_html)
        sh_ok = bool(sh.pop("ok", False))
        return _result(sh_ok, op=op, revision=state.get("revision", 0), **sh)

    if op == "snapshot":
        label = str(a.get("label") or f"cp{len(state.get('checkpoints') or []) + 1}")
        draft = copy.deepcopy(state)
        draft["checkpoints"] = list(draft.get("checkpoints") or [])[-4:] + [{
            "id": label, "at_revision": int(draft.get("revision", 0)),
            "state": {k: copy.deepcopy(v) for k, v in draft.items() if k != "checkpoints"},
        }]
        draft["revision"] = int(state.get("revision", 0)) + 1
        rep = save(draft, p)
        if not rep.get("readback_equal"):
            return _result(False, op=op, error="快照写后读回不一致")
        return _result(True, op=op, checkpoint=label, revision=draft["revision"])

    if op == "restore":
        cid = str(a.get("id") or "").strip()
        cps = state.get("checkpoints") or []
        hit = next((c for c in cps if str(c.get("id")) == cid), None)
        if hit is None:
            return _result(False, op=op, error=f"找不到检查点 `{cid}`")
        base = copy.deepcopy(hit.get("state") or empty())
        base["checkpoints"] = copy.deepcopy(cps)
        base["revision"] = int(state.get("revision", 0)) + 1
        rep = save(base, p)
        if not rep.get("readback_equal"):
            return _result(False, op=op, error="回滚写后读回不一致")
        return _result(True, op=op, restored=cid, revision=base["revision"],
                       status=compute_status(base))

    # 写入类操作（事务落盘）
    draft = empty(a.get("mode", "review")) if op == "new" else copy.deepcopy(state)
    extra: dict[str, Any] = {}
    try:
        if op == "new":
            for k in ("title", "style", "target_chars",
                      "strict_workflow", "require_frozen_outline", "strict_figure_first"):
                if k in a:
                    draft[k] = bool(a[k]) if k.startswith(("strict_", "require_")) else a[k]
            if draft.get("strict_workflow"):
                draft["require_frozen_outline"] = True
                draft["strict_figure_first"] = True
            if a.get("title"):
                draft["front_matter"]["title"] = str(a["title"])
            if a.get("sync"):
                extra["sync"] = _sync_workspace_into_state(draft, p.parent)
        elif op == "sync_workspace":
            sync_root = Path(str(a["root"])) if a.get("root") else p.parent
            extra["sync"] = _sync_workspace_into_state(draft, sync_root)
        elif op == "record_search":
            q_val = a.get("query")
            if isinstance(q_val, str):
                q_str = q_val.strip()
                q_src = str(a.get("source") or "").strip()
                q_hits = int(a.get("n_hits") or len(a.get("hits") or []))
            elif isinstance(q_val, dict):
                q_str = str(q_val.get("query") or q_val.get("term") or "").strip()
                q_src = str(q_val.get("source") or a.get("source") or "").strip()
                q_hits = int(q_val.get("n_hits") or len(a.get("hits") or []))
            else:
                q_str = ""
                q_src = ""
                q_hits = 0
            if not q_str:
                raise WriterError("record_search 需给非空 query。")
            draft.setdefault("queries", []).append({
                "query": q_str, "source": q_src, "n_hits": q_hits,
                "at_revision": int(state.get("revision", 0)) + 1,
            })
            hits = a.get("hits")
            if isinstance(hits, list) and hits:
                pidx = _pool_index(draft)
                n_new = n_dup = 0
                for d in hits:
                    if not isinstance(d, dict) or not str(d.get("doc_id") or "").strip():
                        continue
                    did = str(d["doc_id"]).strip()
                    nd = _norm_id(did)
                    if nd in pidx:
                        n_dup += 1
                    else:
                        n_new += 1
                        ft = str(d.get("fulltext") or "")
                        ent = {
                            "doc_id": did,
                            "title": str(d.get("title") or ""),
                            "year": d.get("year") or "",
                            "doi": str(d.get("doi") or ""),
                            "authors": str(d.get("authors") or ""),
                            "journal": str(d.get("journal") or ""),
                            "volume": str(d.get("volume") or ""),
                            "issue": str(d.get("issue") or ""),
                            "pages": str(d.get("pages") or ""),
                            "doc_type": str(d.get("doc_type") or ""),
                            "fulltext": {
                                "ok": bool(ft),
                                "downloaded": bool(ft),
                                "download_status": "downloaded" if ft else "pending",
                                "chars": len(ft),
                                "text": ft,
                            },
                            "screening": {"verdict": "unscreened", "reason": "", "criteria_version": 0},
                            "cards": [],
                        }
                        draft["pool"].append(ent)
                        pidx[nd] = ent
                extra.update({"n_new": n_new, "n_dup": n_dup})
            extra["n_queries"] = len(draft["queries"])
        elif op == "declare_criteria":
            crit = a.get("criteria") or a.get("rules")
            if isinstance(crit, str) and crit.strip():
                crit = [{"id": "c1", "text": crit.strip()}]
            if not crit:
                # 兼容模型常见的 {include: [...], exclude: [...], target: ...} 传参
                synth: list[dict] = []
                for idx_inc, raw_inc in enumerate(
                    ([a["include"]] if isinstance(a.get("include"), str) else (a.get("include") or [])), 1
                ):
                    s = str(raw_inc or "").strip()
                    if s:
                        synth.append({"id": f"inc{idx_inc}", "text": f"纳入：{s}"})
                for idx_exc, raw_exc in enumerate(
                    ([a["exclude"]] if isinstance(a.get("exclude"), str) else (a.get("exclude") or [])), 1
                ):
                    s = str(raw_exc or "").strip()
                    if s:
                        synth.append({"id": f"exc{idx_exc}", "text": f"排除：{s}"})
                if synth:
                    crit = synth
            if not isinstance(crit, list) or not crit:
                raise WriterError("declare_criteria 需给非空 criteria 数组（也兼容 include/exclude）。")
            norm_c = []
            for idx, c in enumerate(crit, 1):
                if isinstance(c, dict):
                    norm_c.append({"id": str(c.get("id") or f"c{idx}"),
                                   "text": str(c.get("text") or c.get("rule") or "").strip()})
                else:
                    norm_c.append({"id": f"c{idx}", "text": str(c).strip()})
            if any(not x["text"] for x in norm_c):
                raise WriterError("每条准则都需要非空 text。")
            draft["criteria"] = norm_c
            draft["criteria_version"] = int(draft.get("criteria_version") or 0) + 1
        elif op == "ingest_docs":
            docs = a.get("docs")
            if not isinstance(docs, list) or not docs:
                raise WriterError("ingest_docs 需给非空 docs 数组。")
            pidx = _pool_index(draft)
            n_new = n_dup = 0
            for d in docs:
                if not isinstance(d, dict) or not str(d.get("doc_id") or "").strip():
                    raise WriterError("每条 doc 必须有 doc_id。")
                did = str(d["doc_id"]).strip()
                nd = _norm_id(did)
                if nd in pidx:
                    n_dup += 1
                    ent = pidx[nd]
                    for fk in ("title", "year", "doi", "authors", "journal",
                               "volume", "issue", "pages", "doc_type"):
                        if d.get(fk) and not ent.get(fk):
                            ent[fk] = d[fk]
                    if d.get("fulltext") and not (ent.get("fulltext") or {}).get("text"):
                        ft = str(d["fulltext"])
                        ent["fulltext"] = {
                            "ok": True, "downloaded": True, "download_status": "downloaded",
                            "chars": len(ft), "text": ft,
                        }
                else:
                    n_new += 1
                    ft = str(d.get("fulltext") or "")
                    fpath = str(d.get("file") or "")
                    dl_flag = bool(d.get("downloaded", bool(ft or fpath)))
                    status_str = str(d.get("download_status") or ("downloaded" if dl_flag else "pending"))
                    ent = {
                        "doc_id": did,
                        "title": str(d.get("title") or ""),
                        "year": d.get("year") or "",
                        "doi": str(d.get("doi") or ""),
                        "authors": str(d.get("authors") or ""),
                        "journal": str(d.get("journal") or ""),
                        "volume": str(d.get("volume") or ""),
                        "issue": str(d.get("issue") or ""),
                        "pages": str(d.get("pages") or ""),
                        "doc_type": str(d.get("doc_type") or ""),
                        "fulltext": {
                            "ok": bool(ft or fpath or d.get("bytes")),
                            "downloaded": dl_flag,
                            "download_status": status_str,
                            "chars": len(ft),
                            "file": fpath,
                            "text": ft,
                        },
                        "screening": {"verdict": "unscreened", "reason": "", "criteria_version": 0},
                        "cards": [],
                    }
                    draft["pool"].append(ent)
                    pidx[nd] = ent
            extra.update({"n_new": n_new, "n_dup": n_dup})
        elif op == "mark_download":
            items = a.get("downloads")
            if items is None and a.get("doc_id"):
                items = [a]
            if not isinstance(items, list) or not items:
                raise WriterError("mark_download 需给非空 downloads 数组或单篇 doc_id。")
            pidx = _pool_index(draft)
            n_dl = n_unavail = 0
            for d in items:
                did = _norm_id(d.get("doc_id"))
                ent = pidx.get(did)
                if ent is None:
                    raise WriterError(f"文献 `{d.get('doc_id')}` 不在文献池内。")
                ft_text = str(d.get("text") or d.get("fulltext") or (ent.get("fulltext") or {}).get("text") or "")
                fpath = str(d.get("file") or (ent.get("fulltext") or {}).get("file") or "")
                n_bytes = int(d.get("bytes") or (ent.get("fulltext") or {}).get("bytes") or 0)
                downloaded = bool(d.get("downloaded", bool(ft_text or fpath or n_bytes > 0)))
                if downloaded:
                    n_dl += 1
                    st_val = str(d.get("download_status") or "downloaded")
                else:
                    n_unavail += 1
                    st_val = str(d.get("download_status") or "unavailable")
                ent["fulltext"] = {
                    "ok": bool(downloaded and (ft_text or fpath or n_bytes > 0)),
                    "downloaded": downloaded,
                    "download_status": st_val,
                    "chars": len(ft_text) if ft_text else int(d.get("chars") or 0),
                    "bytes": n_bytes,
                    "file": fpath,
                    "route": str(d.get("route") or ""),
                    "text": ft_text,
                    "error": str(d.get("error") or ""),
                }
            extra.update({"n_downloaded": n_dl, "n_unavailable": n_unavail})
        elif op == "analyze_multimodal":
            items = a.get("docs")
            if items is None and a.get("doc_id"):
                items = [a]
            if not isinstance(items, list) or not items:
                raise WriterError("analyze_multimodal 需给 doc_id 或 docs 数组。")
            pidx = _pool_index(draft)
            auto_cards = bool(a.get("auto_cards", True))
            n_analyzed = 0
            n_cards_added = 0
            summaries: list[dict] = []
            for item in items:
                did = _norm_id(item.get("doc_id"))
                ent = pidx.get(did)
                if ent is None:
                    raise WriterError(f"文献 `{item.get('doc_id')}` 不在文献池内。")
                ft_text = str(item.get("text") or (ent.get("fulltext") or {}).get("text") or "")
                ex_t = item.get("tables")
                ex_f = item.get("figures")
                ex_m = item.get("metrics")
                if not ft_text.strip() and not (ex_t or ex_f or ex_m):
                    raise WriterError(f"文献 `{ent['doc_id']}` 既无已下载全文文本，也未提供 tables/figures/metrics。")
                mm = _extract_multimodal_stdlib(
                    ft_text, extra_tables=ex_t, extra_figures=ex_f, extra_metrics=ex_m,
                )
                ent["multimodal_kb"] = mm
                n_analyzed += 1
                if auto_cards:
                    existing_keys = {
                        (str(c.get("claim") or ""), str(c.get("modality") or ""))
                        for c in (ent.get("cards") or [])
                    }
                    new_cards: list[dict] = []
                    for sec in mm["sections"][:5]:
                        sn = str(sec.get("snippet") or "").strip()
                        if sn:
                            new_cards.append({
                                "claim": f"[{sec['heading']}] {sn[:100]}",
                                "page": 1,
                                "quote": sn[:120],
                                "modality": "text",
                                "info_tag": sec["heading"],
                                "quote_in_fulltext": bool(ft_text and sn[:40] in ft_text),
                                "chapter_hint": str(item.get("chapter_hint") or ""),
                            })
                    for tbl in mm["tables"][:4]:
                        cap = str(tbl.get("caption") or "数据表").strip()
                        hdr = ", ".join(tbl.get("headers") or [])
                        new_cards.append({
                            "claim": f"[表] {cap}" + (f"（字段：{hdr}）" if hdr else ""),
                            "page": 1,
                            "quote": cap[:100],
                            "modality": "table",
                            "info_tag": "table",
                            "quote_in_fulltext": bool(ft_text and cap and cap in ft_text),
                            "chapter_hint": str(item.get("chapter_hint") or ""),
                        })
                    for fig in mm["figures"][:4]:
                        cap = str(fig.get("caption") or "图表").strip()
                        new_cards.append({
                            "claim": f"[图] {cap}",
                            "page": 1,
                            "quote": cap[:100],
                            "modality": "figure",
                            "info_tag": "figure",
                            "quote_in_fulltext": bool(ft_text and cap and cap in ft_text),
                            "chapter_hint": str(item.get("chapter_hint") or ""),
                        })
                    for met in mm["metrics"][:4]:
                        new_cards.append({
                            "claim": f"[指标] {met[:110]}",
                            "page": 1,
                            "quote": met[:100],
                            "modality": "metric",
                            "info_tag": "metric",
                            "quote_in_fulltext": bool(ft_text and met[:30] in ft_text),
                            "chapter_hint": str(item.get("chapter_hint") or ""),
                        })
                    for nc in new_cards:
                        k = (nc["claim"], nc["modality"])
                        if k not in existing_keys:
                            existing_keys.add(k)
                            ent.setdefault("cards", []).append(nc)
                            n_cards_added += 1
                summaries.append({
                    "doc_id": ent["doc_id"],
                    "n_sections": len(mm["sections"]),
                    "n_tables": len(mm["tables"]),
                    "n_figures": len(mm["figures"]),
                    "n_metrics": len(mm["metrics"]),
                })
            extra.update({"n_analyzed": n_analyzed, "n_cards_added": n_cards_added, "kb_summary": summaries})
        elif op == "batch_screen":
            if not draft.get("criteria"):
                raise WriterError("请先 declare_criteria 再执行筛选。")
            decs = a.get("decisions")
            # 兼容 {doc_ids: [...], decision/verdict/status: "include"|"exclude", reason: "..."} 批量写法
            if not decs and a.get("doc_ids"):
                raw_dids = a.get("doc_ids")
                if isinstance(raw_dids, str):
                    raw_dids = [x.strip() for x in re.split(r"[,;\s]+", raw_dids) if x.strip()]
                blk_v = str(a.get("verdict") or a.get("decision") or a.get("status") or "").strip().lower()
                blk_r = str(a.get("reason") or "").strip()
                blk_m = a.get("criteria_met")
                decs = [
                    {"doc_id": d, "verdict": blk_v, "reason": blk_r, "criteria_met": blk_m}
                    for d in (raw_dids or []) if str(d).strip()
                ]
            exclude_rest = bool(a.get("exclude_rest"))
            default_verdict = str(a.get("default_verdict") or ("exclude" if exclude_rest else "")).strip().lower()
            default_reason = str(a.get("default_reason") or a.get("rest_reason") or "").strip()
            if not decs and not (exclude_rest or default_verdict):
                raise WriterError("batch_screen 需给非空 decisions 数组（或 doc_ids + decision + reason）。")
            pidx = _pool_doi_index(draft)
            cids_req = {str(c["id"]) for c in draft["criteria"]}
            cver = int(draft.get("criteria_version") or 1)
            for dec in (decs or []):
                raw_did = str(dec.get("doc_id") or "").strip()
                did = _norm_id(raw_did)
                ndoi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", did).rstrip(".")
                ent = pidx.get(did) or (pidx.get(ndoi) if ndoi else None)
                if ent is None:
                    raise WriterError(f"文献 `{dec.get('doc_id')}` 不在文献池内。")
                verdict = str(
                    dec.get("verdict") or dec.get("decision") or dec.get("status") or ""
                ).strip().lower()
                if verdict not in ("include", "exclude"):
                    raise WriterError(f"verdict 必须为 include 或 exclude，收到 `{verdict}`。")
                reason = str(dec.get("reason") or "").strip()
                if not reason:
                    raise WriterError(f"文献 `{did}` 筛选缺少理由 reason。")
                met = dec.get("criteria_met")
                if met is not None and not cids_req <= {str(x) for x in met}:
                    raise WriterError(f"文献 `{did}` 未覆盖全部声明准则 {sorted(cids_req)}。")
                ent["screening"] = {
                    "verdict": verdict, "reason": reason,
                    "criteria_version": cver,
                    "criteria_met": list(met) if met is not None else sorted(cids_req),
                }
            if exclude_rest or default_verdict:
                if default_verdict not in ("include", "exclude"):
                    raise WriterError(f"default_verdict 必须为 include 或 exclude，收到 `{default_verdict}`。")
                if not default_reason:
                    raise WriterError("使用 exclude_rest / default_verdict 批量处理剩余未筛选文献时，必须提供非空 default_reason 留痕。")
                n_rest = 0
                for ent in (draft.get("pool") or []):
                    cur_v = str((ent.get("screening") or {}).get("verdict") or "unscreened").lower()
                    if cur_v == "unscreened":
                        ent["screening"] = {
                            "verdict": default_verdict,
                            "reason": default_reason,
                            "criteria_version": cver,
                            "criteria_met": sorted(cids_req) if default_verdict == "include" else [],
                        }
                        n_rest += 1
                extra["n_rest_screened"] = n_rest
        elif op == "add_cards":
            cards = a.get("cards")
            if not isinstance(cards, list) or not cards:
                raise WriterError("add_cards 需给非空 cards 数组。")
            pidx = _pool_doi_index(draft)
            n_verified = 0
            for c in cards:
                ent = _pool_lookup(pidx, c.get("doc_id"))
                if ent is None:
                    raise WriterError(f"文献 `{c.get('doc_id')}` 不在文献池内。")
                did = _norm_id(ent.get("doc_id") or c.get("doc_id"))
                claim = str(c.get("claim") or "").strip()
                quote = str(c.get("quote") or "").strip()
                if not claim:
                    raise WriterError(f"精读卡缺 claim（{did}）。")
                ft_text = str((ent.get("fulltext") or {}).get("text") or "")
                q_ok = bool(quote and ft_text and quote in ft_text)
                if q_ok:
                    n_verified += 1
                ent.setdefault("cards", []).append({
                    "claim": claim,
                    "page": int(c.get("page") or 1),
                    "quote": quote,
                    "modality": str(c.get("modality") or "text"),
                    "info_tag": str(c.get("info_tag") or ""),
                    "quote_in_fulltext": q_ok,
                    "chapter_hint": str(c.get("chapter_hint") or ""),
                })
            extra["n_verified"] = n_verified
        elif op == "set_outline":
            if draft.get("outline_frozen"):
                raise WriterError("OUTLINE_FROZEN：大纲已冻结，禁止修改大纲结构；如确需调整请先调 unfreeze_outline(reason=...)。")
            chs = a.get("chapters")
            if not isinstance(chs, list) or not chs:
                raise WriterError("set_outline 需给非空 chapters 数组。")
            norm_chs = []
            seen_c: set[str] = set()
            for idx, ch in enumerate(chs, 1):
                cid = str(ch.get("cid") or ch.get("id") or f"ch{idx}").strip()
                if cid in seen_c:
                    raise WriterError(f"章节 cid 重复：`{cid}`")
                seen_c.add(cid)
                raw_req = ch.get("required_info") if ch.get("required_info") is not None else ch.get("key_points")
                req_info = [str(x).strip() for x in (raw_req or []) if str(x).strip()]
                kpts = [str(x).strip() for x in (ch.get("key_points") or req_info) if str(x).strip()]
                norm_chs.append({
                    "cid": cid,
                    "title": str(ch.get("title") or cid).strip(),
                    "target_chars": int(ch.get("target_chars") or 0),
                    "doc_ids": [str(x) for x in (ch.get("doc_ids") or [])],
                    "figure_ids": [str(x) for x in (ch.get("figure_ids") or [])],
                    "required_info": req_info,
                    "key_points": kpts,
                    "unnumbered": bool(ch.get("unnumbered", False)),
                    "allow_no_docs": bool(ch.get("allow_no_docs", False)),
                })
            draft["outline"] = norm_chs
            ol_title = str(a.get("title") or "").strip()
            if ol_title:
                draft["title"] = ol_title
                fm = dict(draft.get("front_matter") or {})
                if not str(fm.get("title") or "").strip():
                    fm["title"] = ol_title
                    draft["front_matter"] = fm
        elif op == "bind_chapter":
            cid = str(a.get("cid") or "").strip()
            ch, valid_cids = _resolve_outline_cid(draft.get("outline") or [], cid)
            if ch is None:
                raise WriterError(f"找不到章节 `{cid}`（可用章节 cid：{valid_cids}）。")
            cid = str(ch.get("cid") or cid)
            mode = str(a.get("mode") or "replace").strip().lower()
            if draft.get("outline_frozen"):
                additive = not any(k in a for k in ("required_info", "key_points"))
                if additive and "doc_ids" in a and mode != "merge":
                    inc = {_norm_id(x) for x in (a["doc_ids"] or [])}
                    additive = all(_norm_id(x) in inc for x in (ch.get("doc_ids") or []))
                if additive and "figure_ids" in a and mode != "merge":
                    inc_f = {str(x).strip() for x in (a["figure_ids"] or [])}
                    additive = all(str(x).strip() in inc_f for x in (ch.get("figure_ids") or []))
                if not additive:
                    raise WriterError("OUTLINE_FROZEN：大纲已冻结，禁止删减章节文献/图表绑定或改写要点；"
                                      "纯追加请用 add_doc_ids/add_figure_ids 或 mode=\"merge\"（冻结时允许）；"
                                      "如确需删改请先调 unfreeze_outline(reason=...)。")
            dropped: list[str] = []
            if "doc_ids" in a:
                incoming_docs = [str(x).strip() for x in (a["doc_ids"] or []) if str(x).strip()]
                if mode != "merge":
                    inc_n = {_norm_id(x) for x in incoming_docs}
                    dropped = [str(x) for x in (ch.get("doc_ids") or []) if _norm_id(x) not in inc_n]
                ch["doc_ids"] = (_merge_unique_ids(ch.get("doc_ids"), incoming_docs)
                                 if mode == "merge" else incoming_docs)
            if dropped:
                extra["bind_warning"] = (f"mode=replace 已移除本章原有绑定 {dropped}；"
                                         "若只想追加，请改用 add_doc_ids 或 mode=\"merge\"。")
            if a.get("add_doc_ids"):
                ch["doc_ids"] = _merge_unique_ids(ch.get("doc_ids"), a["add_doc_ids"])
            if "figure_ids" in a:
                incoming_figs = [str(x).strip() for x in (a["figure_ids"] or []) if str(x).strip()]
                ch["figure_ids"] = (_merge_unique_ids(ch.get("figure_ids"), incoming_figs)
                                    if mode == "merge" else incoming_figs)
            if a.get("add_figure_ids"):
                ch["figure_ids"] = _merge_unique_ids(ch.get("figure_ids"), a["add_figure_ids"])
            if "required_info" in a:
                ch["required_info"] = [str(x).strip() for x in (a["required_info"] or []) if str(x).strip()]
                if not ch.get("key_points"):
                    ch["key_points"] = list(ch["required_info"])
            if "key_points" in a:
                ch["key_points"] = [str(x).strip() for x in (a["key_points"] or []) if str(x).strip()]
                if not ch.get("required_info"):
                    ch["required_info"] = list(ch["key_points"])
        elif op == "freeze_outline":
            outline_chs = draft.get("outline") or []
            if not outline_chs:
                raise WriterError("尚未设定大纲（set_outline），无法冻结。")
            pidx = _pool_doi_index(draft)
            problems: list[str] = []
            for ch in outline_chs:
                cid = str(ch.get("cid") or "")
                req_info = ch.get("required_info") or ch.get("key_points") or []
                if not req_info:
                    problems.append(f"{cid}(缺 required_info/key_points)")
                dids = ch.get("doc_ids") or []
                if not dids and not ch.get("allow_no_docs"):
                    problems.append(f"{cid}(未规定引用文献 doc_ids)")
                for did in dids:
                    ent = _pool_lookup(pidx, did)
                    if ent is None:
                        problems.append(f"{cid}:{did}(池外)")
                    elif (ent.get("screening") or {}).get("verdict") != "include":
                        problems.append(f"{cid}:{did}(未纳入)")
                    elif not (ent.get("cards") or []) and not (ent.get("multimodal_kb") or {}).get("ok"):
                        problems.append(f"{cid}:{did}(未建知识库/缺精读卡)")
            if problems:
                raise WriterError(f"冻结大纲前必须确保每章规定信息与合法文献：{problems[:6]}")
            draft["outline_frozen"] = True
            draft["outline_frozen_rev"] = int(state.get("revision", 0)) + 1
            extra["outline_frozen"] = True
            extra["outline_frozen_rev"] = draft["outline_frozen_rev"]
        elif op == "unfreeze_outline":
            reason = str(a.get("reason") or "").strip()
            if not reason:
                raise WriterError("unfreeze_outline 必须说明调整原因 reason。")
            draft.setdefault("outline_unfreeze_log", []).append({
                "reason": reason,
                "at_revision": int(state.get("revision", 0)),
            })
            draft["outline_frozen"] = False
            extra["outline_frozen"] = False
        elif op == "register_figure":
            fig_id = str(a.get("fig_id") or a.get("id") or a.get("figure_id") or "").strip()
            cid = str(a.get("cid") or "").strip()
            caption = str(a.get("caption") or a.get("title") or a.get("label") or "").strip()
            kind = str(a.get("kind") or "figure").strip().lower()
            if kind not in ("figure", "table"):
                raise WriterError("register_figure 的 kind 必须为 figure 或 table。")
            if not fig_id or not caption:
                raise WriterError("register_figure 需给非空 fig_id 与 caption。")
            ch_hit, valid_cids = _resolve_outline_cid(draft.get("outline") or [], cid)
            if ch_hit is None:
                raise WriterError(f"找不到章节 `{cid}`，无法登记图表（可用章节 cid：{valid_cids}）。")
            cid = str(ch_hit.get("cid") or cid)
            draft.setdefault("figures", {})[fig_id] = {
                "fig_id": fig_id,
                "cid": cid,
                "kind": kind,
                "caption": caption,
                "file": str(a.get("file") or a.get("path") or "").strip(),
                "markdown": str(a.get("markdown") or "").strip(),
                "doc_ids": [str(x) for x in (a.get("doc_ids") or [])],
            }
            extra.update({"fig_id": fig_id, "cid": cid, "n_figures": len(draft["figures"])})
        elif op == "register_table":
            tab_id = str(a.get("tab_id") or a.get("id") or a.get("table_id") or a.get("fig_id") or "").strip()
            cid = str(a.get("cid") or "").strip()
            caption = _clean_cell_text(a.get("caption") or a.get("title") or a.get("label") or "")
            headers = a.get("headers")
            rows = a.get("rows")
            if (not headers) and a.get("markdown"):
                md_hdrs, md_rows = _parse_md_table(str(a.get("markdown") or ""))
                if md_hdrs:
                    headers = md_hdrs
                    if rows is None:
                        rows = md_rows
            if rows is None:
                rows = []
            if not tab_id or not caption:
                raise WriterError("register_table 需给非空 tab_id 与 caption。")
            ch_hit, valid_cids = _resolve_outline_cid(draft.get("outline") or [], cid)
            if ch_hit is None:
                raise WriterError(f"找不到章节 `{cid}`，无法登记三线表（可用章节 cid：{valid_cids}）。")
            cid = str(ch_hit.get("cid") or cid)
            if not isinstance(headers, list) or not headers:
                raise WriterError("register_table 需给非空 headers 表头数组（或传 markdown 管道表格）。")
            if not isinstance(rows, list):
                raise WriterError("register_table 的 rows 必须为二维数组。")
            hdr_clean = [_clean_cell_text(h) for h in headers]
            rows_clean: list[list[str]] = []
            for ridx, r in enumerate(rows, 1):
                if not isinstance(r, list) or len(r) != len(hdr_clean):
                    raise WriterError(
                        f"register_table `{tab_id}` 第 {ridx} 行列数（{len(r) if isinstance(r, list) else '?'}）"
                        f"与表头列数（{len(hdr_clean)}）不一致。"
                    )
                rows_clean.append([_clean_cell_text(c) for c in r])
            draft.setdefault("tables", {})[tab_id] = {
                "tab_id": tab_id,
                "cid": cid,
                "caption": caption,
                "headers": hdr_clean,
                "rows": rows_clean,
                "notes": _clean_cell_text(a.get("notes") or ""),
                "doc_ids": [str(x) for x in (a.get("doc_ids") or [])],
            }
            draft["assembled"] = False
            extra.update({"tab_id": tab_id, "cid": cid, "n_tables": len(draft["tables"])})
        elif op == "patch_table":
            tab_id = str(a.get("tab_id") or a.get("id") or "").strip()
            tbl = (draft.get("tables") or {}).get(tab_id)
            if tbl is None:
                raise WriterError(f"三线表 `{tab_id}` 尚未登记，先 register_table。")
            if "cid" in a:
                ncid = str(a["cid"] or "").strip()
                ch_hit, valid_cids = _resolve_outline_cid(draft.get("outline") or [], ncid)
                if ch_hit is None:
                    raise WriterError(f"找不到章节 `{ncid}`，无法转移三线表归属（可用章节 cid：{valid_cids}）。")
                tbl["cid"] = str(ch_hit.get("cid") or ncid)
            if "caption" in a:
                ncap = _clean_cell_text(a["caption"])
                if not ncap:
                    raise WriterError("patch_table 的 caption 不能为空。")
                tbl["caption"] = ncap
            if "headers" in a:
                hdrs = a["headers"]
                if not isinstance(hdrs, list) or not hdrs:
                    raise WriterError("patch_table 的 headers 必须为非空数组。")
                tbl["headers"] = [_clean_cell_text(h) for h in hdrs]
            if "rows" in a:
                if not isinstance(a["rows"], list):
                    raise WriterError("patch_table 的 rows 必须为二维数组。")
                tbl["rows"] = [[_clean_cell_text(c) for c in list(r)] for r in a["rows"]]
            hdr_len = len(tbl.get("headers") or [])
            for ridx, r in enumerate(tbl.get("rows") or [], 1):
                if len(r) != hdr_len:
                    raise WriterError(f"patch_table `{tab_id}` 第 {ridx} 行列数（{len(r)}）与表头列数（{hdr_len}）不一致。")
            if "notes" in a:
                tbl["notes"] = _clean_cell_text(a["notes"])
            if "doc_ids" in a:
                tbl["doc_ids"] = [str(x) for x in (a["doc_ids"] or [])]
            draft["assembled"] = False
            extra.update({"tab_id": tab_id, "cid": tbl["cid"], "n_rows": len(tbl.get("rows") or [])})
        elif op == "set_front_matter":
            fm = dict(draft.get("front_matter") or {})
            for k in ("title", "authors", "affiliation", "abstract", "keywords"):
                if k in a:
                    fm[k] = str(a[k])
            draft["front_matter"] = fm
            if "title" in a:
                draft["title"] = str(a["title"])
        elif op == "write_section":
            cid = str(a.get("cid") or "").strip()
            ch, valid_cids = _resolve_outline_cid(draft.get("outline") or [], cid)
            if ch is None:
                raise WriterError(f"章节 `{cid}` 不在大纲里，先 set_outline（可用章节 cid：{valid_cids}）。")
            cid = str(ch.get("cid") or cid)
            content = str(a.get("content") or "")
            if not content.strip():
                raise WriterError("write_section 的 content 不能为空。")
            n_heads = _detect_multi_chapter(content)
            if n_heads >= 2:
                raise WriterError(f"SINGLE_SHOT_FULLTEXT：禁止一次输出多章全文（检测到 {n_heads} 个章级标题），请按章分节调用 write_section。")
            if (draft.get("strict_workflow") or draft.get("require_frozen_outline")) and not draft.get("outline_frozen"):
                raise WriterError("OUTLINE_NOT_FROZEN：请先调用 freeze_outline 冻结大纲，再分节起草正文。")
            if draft.get("strict_workflow") or draft.get("strict_figure_first"):
                figs = draft.get("figures") or {}
                missing_f = [str(f) for f in (ch.get("figure_ids") or []) if str(f) and str(f) not in figs]
                if missing_f:
                    raise WriterError(f"FIGURE_NOT_READY：必须先作图再写作，章节 `{cid}` 尚缺已登记图表 {missing_f}（请先调 register_figure）。")
            sec_rep = _check_section_prose(
                cid, content, int(ch.get("target_chars") or 0),
                required_info=ch.get("required_info") or ch.get("key_points") or [],
                expected_doc_ids=ch.get("doc_ids") or [],
            )
            draft["sections"][cid] = {
                "content": content,
                "chars": sec_rep["chars"],
                "citations": sec_rep["citations"],
                "issues": sec_rep["issues"],
                "polished": False,
            }
            draft["assembled"] = False
            extra["section_report"] = sec_rep
        elif op == "patch_section":
            cid = str(a.get("cid") or "").strip()
            ch, valid_cids = _resolve_outline_cid(draft.get("outline") or [], cid)
            if ch is not None:
                cid = str(ch.get("cid") or cid)
            sec = draft["sections"].get(cid)
            if not sec:
                raise WriterError(f"章节 `{cid}` 尚未起草（可用章节 cid：{valid_cids}）。")
            content = str(sec.get("content") or "")
            find_s = next((a[k] for k in ("find", "old_text", "old") if k in a), None)
            repl_s = next((a[k] for k in ("replace", "new_text", "new") if k in a), None)
            if find_s is not None and repl_s is not None:
                if str(find_s) not in content:
                    raise WriterError(f"章节 `{cid}` 中找不到 `{find_s}`。")
                content = content.replace(str(find_s), str(repl_s), 1)
            elif "append" in a:
                content = content.rstrip() + "\n\n" + str(a["append"]).strip()
            else:
                raise WriterError("patch_section 需给 find+replace（或 old_text+new_text）或 append。")
            n_heads = _detect_multi_chapter(content)
            if n_heads >= 2:
                raise WriterError(f"SINGLE_SHOT_FULLTEXT：禁止在 patch_section 中写入多章全文（检测到 {n_heads} 个章级标题）。")
            ch = next((c for c in draft["outline"] if str(c.get("cid")) == cid), {})
            sec_rep = _check_section_prose(
                cid, content, int(ch.get("target_chars") or 0),
                required_info=ch.get("required_info") or ch.get("key_points") or [],
                expected_doc_ids=ch.get("doc_ids") or [],
            )
            draft["sections"][cid] = {
                "content": content,
                "chars": sec_rep["chars"],
                "citations": sec_rep["citations"],
                "issues": sec_rep["issues"],
                "polished": False,
            }
            draft["assembled"] = False
            extra["section_report"] = sec_rep
        elif op == "polish_section":
            cid = str(a.get("cid") or "").strip()
            ch, valid_cids = _resolve_outline_cid(draft.get("outline") or [], cid)
            if ch is None:
                raise WriterError(f"章节 `{cid}` 不在大纲里（可用章节 cid：{valid_cids}）。")
            cid = str(ch.get("cid") or cid)
            raw = str(a.get("content") or (draft["sections"].get(cid) or {}).get("content") or "")
            if not raw.strip():
                raise WriterError(f"章节 `{cid}` 尚未起草，无法润色。")
            n_heads = _detect_multi_chapter(raw)
            if n_heads >= 2:
                raise WriterError(f"SINGLE_SHOT_FULLTEXT：polish_section 不允许传入多章全文。")
            polished_text, chgs = _polish_prose(raw)
            sec_rep = _check_section_prose(
                cid, polished_text, int(ch.get("target_chars") or 0),
                required_info=ch.get("required_info") or ch.get("key_points") or [],
                expected_doc_ids=ch.get("doc_ids") or [],
            )
            draft["sections"][cid] = {
                "content": polished_text,
                "chars": sec_rep["chars"],
                "citations": sec_rep["citations"],
                "issues": sec_rep["issues"],
                "polished": True,
                "polish_changes": chgs,
            }
            draft["assembled"] = False
            extra.update({"cid": cid, "changes": chgs, "section_report": sec_rep})
        elif op == "polish_manuscript":
            if not draft.get("outline"):
                raise WriterError("尚未设定大纲。")
            override_secs = a.get("sections") if isinstance(a.get("sections"), dict) else {}
            all_chgs: list[dict] = []
            remaining_issues: list[dict] = []
            n_sec = 0
            for ch in draft["outline"]:
                cid = str(ch.get("cid") or "")
                sec = draft["sections"].get(cid)
                raw = str(override_secs.get(cid) if cid in override_secs else ((sec or {}).get("content") or ""))
                if not raw.strip():
                    continue
                if cid in override_secs and _detect_multi_chapter(raw) >= 2:
                    raise WriterError(f"SINGLE_SHOT_FULLTEXT：polish_manuscript 中 `{cid}` 不允许包含多章标题。")
                n_sec += 1
                polished_text, chgs = _polish_prose(raw)
                if cid in override_secs and raw != str((sec or {}).get("content") or ""):
                    chgs = ["更新润色精修正文"] + chgs
                sec_rep = _check_section_prose(
                    cid, polished_text, int(ch.get("target_chars") or 0),
                    required_info=ch.get("required_info") or ch.get("key_points") or [],
                    expected_doc_ids=ch.get("doc_ids") or [],
                )
                draft["sections"][cid] = {
                    "content": polished_text,
                    "chars": sec_rep["chars"],
                    "citations": sec_rep["citations"],
                    "issues": sec_rep["issues"],
                    "polished": True,
                    "polish_changes": chgs,
                }
                if chgs:
                    all_chgs.append({"cid": cid, "changes": chgs})
                for iss in sec_rep.get("issues") or []:
                    remaining_issues.append(iss)
            if not n_sec:
                raise WriterError("尚无已起草章节，无法全文润色。")
            # 补充结构性文风残留扫描（长句 / 僵尸名词化 / 结尾同构），防止无参调用掩盖需改写的句子
            diag_after_p = _compute_diagnose(draft)
            prose_rem = [
                f for f in (diag_after_p.get("findings") or [])
                if f.get("dimension") == "prose_style"
            ]
            draft["polishing"] = {
                "manuscript_polished": True,
                "changes": all_chgs,
                "n_sections": n_sec,
            }
            draft["assembled"] = False
            extra.update({
                "n_sections_polished": n_sec,
                "changes": all_chgs,
                "remaining_prose_issues": prose_rem or remaining_issues,
                "polish_hint": (
                    f"机械清洗已完成，但仍检出 {len(prose_rem)} 项结构/文风问题（长句/同构/名词化等），"
                    "请调 patch_section 或 polish_section(cid, content=...) 实质改写后再 assemble。"
                    if prose_rem else "文风润色与边界校验已清零，可执行 assemble。"
                ),
            })
        elif op == "tune":
            tune_rep = _apply_safe_tune(draft)
            extra.update(tune_rep)
        elif op == "assemble":
            if a.get("out"):
                cand = Path(str(a["out"]))
                dest_md = cand if cand.is_absolute() else p.parent / cand
            elif out_md:
                dest_md = Path(out_md)
            else:
                dest_md = p.with_name(_studio.MANUSCRIPT_NAME)
            comp = compile_manuscript(draft, dest_md)
            if not comp.get("ok"):
                raise WriterError("成稿拼装读回校验失败。")
            draft["assembled"] = True
            extra.update(comp)
            extra.pop("ok", None)
            extra.pop("readback_equal", None)
    except WriterError as ex:
        return _result(False, op=op, error=str(ex), present=present, state_path=str(p))

    draft["revision"] = int(state.get("revision", 0)) + 1 if present else 1
    rep = save(draft, p)
    if not rep.get("ok") or not rep.get("readback_equal"):
        return _result(False, op=op, error="写后读回不一致", save=rep)
    back = load(p)
    st_rep = compute_status(back)
    if op == "assemble":
        v = _compute_verify(back)
        diag = _compute_diagnose(back)
        dest_html = Path(out_html) if out_html else p.with_name(_studio.HTML_NAME)
        sh = _studio.render_html(back, st_rep, verify_rep=v, diag_rep=diag, out_html=dest_html,
                                 compiled_md=str(extra.get("markdown") or ""))
        extra["verify"] = v
        extra["diagnose"] = diag
        extra["studio_html"] = sh.get("html")
    nxt_out = (extra.get("diagnose") or {}).get("next_action") if op == "tune" else st_rep["next_action"]
    return _result(True, op=op, present=present, state_path=str(p),
                   revision=back["revision"], readback_equal=True,
                   status=st_rep, next_action=nxt_out, **extra)


class Writer:
    """面向对象封装（绑定工作目录）。"""

    def __init__(self, root: str | Path = ".", state_name: str = STATE_NAME):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / state_name

    def apply(self, action: dict | str, *, out_md: str | Path | None = None) -> dict:
        return apply(
            action, self.state_path,
            out_md=out_md,
            out_html=self.root / _studio.HTML_NAME,
        )

    @property
    def state(self) -> dict:
        return load(self.state_path)
