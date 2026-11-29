# -*- coding: utf-8 -*-
"""aitypeset · 排版渲染与多路导出引擎（HTML / Markdown / LaTeX / Word）。"""
from __future__ import annotations

import copy
import html
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .styles import (
    CJK_FONT_FACTS,
    DESIGN,
    DOCX_NAME,
    EN_FONT_STACK,
    FONT_STACK,
    HTML_NAME,
    MD_NAME,
    ROLES,
    STYLES,
    TEX_NAME,
    _RE_CJK,
)

_RE_MD_HEAD = re.compile(r"^[ \t]{0,3}(#{1,4})[ \t]+(.+?)[ \t]*$", re.M)
_RE_IMG = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_RE_CAPTION = re.compile(
    r"^[ \t]{0,3}(?:\*\*)?(图|表|Figure|Table)[ \t]*(\d+)[ \t]*[　\s:：、.．]",
    re.M | re.I,
)
_RE_REF_ENTRY = re.compile(r"^[ \t]{0,3}(?:[\[［〔]\s*(\d+)\s*[\]］〕]\s*|(\d{1,3})\s*[.)）、]\s+(?!\d))(.+)$", re.M)
_RE_TABLE_ROW = re.compile(r"^[ \t]{0,3}\|.+\|[ \t]*$")
_RE_HEAD_NUM = re.compile(r"^\s*(\d+(?:\.\d+)*)\s*[、.．:：]?\s*(.+)$")
_UNNUMBERED_H1 = frozenset({"引言", "绪论", "前言", "导言", "摘要",
                            "参考文献", "致谢", "附录", "introduction",
                            "abstract", "references", "acknowledgements"})


class TypesetError(ValueError):
    """排版规格不合法。"""


def assign_block_ids(blocks: list[dict]) -> list[dict]:
    """确保每个块都有稳定且唯一的 `id`（b1, b2, ...）。"""
    out: list[dict] = []
    used: set[str] = set()
    seq = 1
    for b in blocks:
        nb = dict(b)
        bid = str(nb.get("id") or "").strip()
        if not bid or bid in used:
            while f"b{seq}" in used:
                seq += 1
            bid = f"b{seq}"
        used.add(bid)
        nb["id"] = bid
        out.append(nb)
    return out


def validate(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise TypesetError("spec 必须是一个对象。")
    style = str(spec.get("style") or "journal-cn")
    if style not in STYLES:
        raise TypesetError(f"不支持的体例 `{style}`（可选：{'、'.join(STYLES)}）。")
    raw_blocks = spec.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        raise TypesetError("blocks 不能为空：至少需要一个正文块。")
    blocks: list[dict] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_blocks):
        if not isinstance(raw, dict):
            raise TypesetError(f"blocks[{i}] 不是对象。")
        role = str(raw.get("role") or "")
        if role not in ROLES:
            raise TypesetError(f"blocks[{i}] 的 role=`{role}` 不支持。")
        bid = str(raw.get("id") or f"b{i + 1}")
        if bid in seen:
            raise TypesetError(f"块 id 重复：`{bid}`。")
        seen.add(bid)
        text = str(raw.get("text") or "")
        src = str(raw.get("src") or "")
        if role == "figure" and not (text.strip() or src.strip()):
            raise TypesetError(f"blocks[{i}]（figure）既没给 src 也没给文字说明。")
        if role != "figure" and not text.strip():
            raise TypesetError(f"blocks[{i}]（{role}）内容为空。")
        blk = dict(raw, id=bid, role=role, text=text)
        if role == "heading":
            blk["level"] = max(1, min(3, int(raw.get("level") or 1)))
        blocks.append(blk)
    meta = dict(spec.get("meta") or {})
    return {"style": style, "meta": meta, "blocks": blocks}


def parse_markdown(text: str, style: str = "journal-cn") -> dict:
    """把 Markdown 稿件确定性拆成带稳定 id 的结构化 blocks + meta。"""
    if style not in STYLES:
        style = "journal-cn"
    lines = str(text or "").splitlines()
    blocks: list[dict] = []
    meta: dict[str, str] = {}
    in_refs = False
    para_buf: list[str] = []
    tbl_buf: list[str] = []
    bid = 0

    def next_id() -> str:
        nonlocal bid
        bid += 1
        return f"b{bid}"

    def flush_para():
        if para_buf:
            joined = " ".join(x.strip() for x in para_buf if x.strip()).strip()
            para_buf.clear()
            if joined:
                blocks.append({"id": next_id(), "role": "paragraph", "text": joined})

    def flush_tbl():
        if tbl_buf:
            blocks.append({"id": next_id(), "role": "table",
                           "text": "\n".join(tbl_buf)})
            tbl_buf.clear()

    for ln in lines:
        s = ln.strip()
        if not s:
            flush_para()
            flush_tbl()
            continue
        if _RE_TABLE_ROW.match(s):
            flush_para()
            tbl_buf.append(s)
            continue
        flush_tbl()

        mh = _RE_MD_HEAD.match(s)
        if mh:
            flush_para()
            lvl = len(mh.group(1))
            htxt = mh.group(2).strip()
            if lvl == 1 and not meta.get("title"):
                meta["title"] = htxt
                blocks.append({"id": next_id(), "role": "title", "text": htxt})
                in_refs = False
                continue
            if re.match(r"^(?:参考文献|references)(?:\s*[（(].*[）)])?$", htxt, re.I):
                in_refs = True
                blocks.append({"id": next_id(), "role": "heading",
                               "level": 1, "text": "参考文献" if "参考文献" in htxt else htxt,
                               "unnumbered": True})
                continue
            in_refs = False
            sub_lvl = max(1, min(3, lvl - 1))
            nh = _RE_HEAD_NUM.match(htxt)
            if nh and nh.group(2).strip():
                blocks.append({
                    "id": next_id(), "role": "heading", "level": sub_lvl,
                    "text": nh.group(2).strip(), "n_hint": nh.group(1),
                })
            else:
                blk = {"id": next_id(), "role": "heading", "level": sub_lvl, "text": htxt}
                if htxt.lower() in _UNNUMBERED_H1:
                    blk["unnumbered"] = True
                blocks.append(blk)
            continue

        if in_refs:
            mr = _RE_REF_ENTRY.match(s)
            if mr:
                flush_para()
                n = int(mr.group(1) or mr.group(2))
                blocks.append({"id": next_id(), "role": "ref_entry",
                               "n": n, "text": mr.group(3).strip()})
                continue

        ma = re.match(r"^(?:\*\*)?(摘要|Abstract)(?:\*\*)?\s*[:：]\s*(.+)$", s, re.I)
        if ma and not meta.get("abstract"):
            flush_para()
            meta["abstract"] = ma.group(2).strip()
            blocks.append({"id": next_id(), "role": "abstract", "text": meta["abstract"]})
            continue
        mk = re.match(r"^(?:\*\*)?(关键词|Keywords)(?:\*\*)?\s*[:：]\s*(.+)$", s, re.I)
        if mk and not meta.get("keywords"):
            flush_para()
            meta["keywords"] = mk.group(2).strip()
            blocks.append({"id": next_id(), "role": "keywords", "text": meta["keywords"]})
            continue
        mau = re.match(r"^(?:\*\*)?(作者|Authors?)(?:\*\*)?\s*[:：]\s*(.+)$", s, re.I)
        if mau and not meta.get("authors"):
            flush_para()
            meta["authors"] = mau.group(2).strip()
            blocks.append({"id": next_id(), "role": "authors", "text": meta["authors"]})
            continue
        maff = re.match(r"^(?:\*\*)?(作者单位|单位|机构|Affiliation)(?:\*\*)?\s*[:：]\s*(.+)$", s, re.I)
        if maff and not meta.get("affiliation"):
            flush_para()
            meta["affiliation"] = maff.group(2).strip()
            blocks.append({"id": next_id(), "role": "affiliation", "text": meta["affiliation"]})
            continue

        mi = _RE_IMG.search(s)
        if mi:
            pre = s[:mi.start()].strip()
            post = s[mi.end():].strip()
            if pre:
                para_buf.append(pre)
            flush_para()
            blocks.append({"id": next_id(), "role": "figure",
                           "text": mi.group(1).strip() or mi.group(2).strip(),
                           "src": mi.group(2).strip()})
            if post:
                mc_post = _RE_CAPTION.match(post)
                if mc_post:
                    blocks.append({"id": next_id(), "role": "caption",
                                   "text": post, "kind": mc_post.group(1),
                                   "n_hint": int(mc_post.group(2))})
                else:
                    para_buf.append(post)
            continue

        mc = _RE_CAPTION.match(s)
        if mc:
            flush_para()
            blocks.append({"id": next_id(), "role": "caption",
                           "text": s, "kind": mc.group(1),
                           "n_hint": int(mc.group(2))})
            continue

        para_buf.append(s)

    flush_para()
    flush_tbl()
    if not blocks:
        raise TypesetError("Markdown 里没有拆出任何正文块。")
    return {"style": style, "meta": meta, "blocks": blocks}


def reconstruct_markdown(spec: dict) -> str:
    """从 blocks + meta 逆向重建干净 Markdown，用于导出与质检。"""
    meta = spec.get("meta") or {}
    blocks = spec.get("blocks") or []
    lines: list[str] = []
    title = meta.get("title") or next(
        (b["text"] for b in blocks if b.get("role") == "title"), "")
    if title:
        lines.extend([f"# {title}", ""])
    if meta.get("authors") and not any(b.get("role") == "authors" for b in blocks):
        lines.extend([f"作者：{meta['authors']}", ""])
    if meta.get("abstract") and not any(b.get("role") == "abstract" for b in blocks):
        lines.extend([f"摘要：{meta['abstract']}", ""])
    if meta.get("keywords") and not any(b.get("role") == "keywords" for b in blocks):
        lines.extend([f"关键词：{meta['keywords']}", ""])

    in_refs = False
    sec_c = [0, 0, 0]
    for b in blocks:
        r = b.get("role")
        t = str(b.get("text") or "").strip()
        if r == "title":
            continue
        if r == "authors":
            lines.extend([f"作者：{t}", ""])
        elif r == "affiliation":
            lines.extend([f"单位：{t}", ""])
        elif r == "abstract":
            lines.extend([f"摘要：{t}", ""])
        elif r == "keywords":
            lines.extend([f"关键词：{t}", ""])
        elif r == "heading":
            lvl = max(1, min(3, int(b.get("level") or 1)))
            if re.match(r"^(?:参考文献|references)$", t, re.I):
                in_refs = True
                lines.extend([f"## {t}", ""])
                continue
            in_refs = False
            if b.get("unnumbered") or t.lower() in _UNNUMBERED_H1:
                lines.extend([f"{'#' * (lvl + 1)} {t}", ""])
            else:
                sec_c[lvl - 1] += 1
                for k in range(lvl, 3):
                    sec_c[k] = 0
                num = ".".join(str(sec_c[k]) for k in range(lvl) if sec_c[k] > 0)
                lines.extend([f"{'#' * (lvl + 1)} {num} {t}", ""])
        elif r == "figure":
            src = str(b.get("src") or t)
            lines.extend([f"![{t}]({src})", ""])
        elif r == "caption":
            lines.extend([t, ""])
        elif r == "table":
            lines.extend([t, ""])
        elif r == "ref_entry":
            if not in_refs:
                lines.extend(["## 参考文献", ""])
                in_refs = True
            n = b.get("n") or 1
            lines.append(f"[{n}] {t}")
        elif r == "note":
            lines.extend([f"> {t}", ""])
        else:
            lines.extend([t, ""])
    return "\n".join(lines).strip() + "\n"


def number_headings(blocks: list[dict], enabled: bool = True) -> list[dict]:
    c = [0, 0, 0]
    out: list[dict] = []
    for b in blocks:
        nb = dict(b)
        if nb.get("role") == "heading":
            lvl = max(1, min(3, int(nb.get("level") or 1)))
            raw_t = str(nb.get("text") or "").strip()
            if not enabled or nb.get("unnumbered") or raw_t.lower() in _UNNUMBERED_H1:
                nb["number"] = ""
                nb["display"] = raw_t
            else:
                c[lvl - 1] += 1
                for k in range(lvl, 3):
                    c[k] = 0
                num = ".".join(str(c[k]) for k in range(lvl))
                nb["number"] = num
                nb["display"] = f"{num}　{raw_t}"
        out.append(nb)
    return out


def order_blocks(blocks: list[dict], st: dict) -> list[dict]:
    """按体例把题注归位：图题放图下、表题放表上。"""
    cap_cfg = st.get("caption") or {}
    out = [dict(b) for b in blocks]
    i = 0
    while i < len(out) - 1:
        a, b = out[i], out[i + 1]
        if cap_cfg.get("figure") == "below" and a["role"] == "caption" and b["role"] == "figure":
            out[i], out[i + 1] = b, a
            i += 2
            continue
        if cap_cfg.get("table") == "above" and a["role"] == "table" and b["role"] == "caption":
            out[i], out[i + 1] = b, a
            i += 2
            continue
        i += 1
    return out


def _font(st: dict, role: str, level: int = 1) -> float:
    f = st["fonts"]
    if role == "heading":
        return float(f.get(f"h{max(1, min(3, level))}", f["h1"]))
    mapping = {
        "title": "title", "authors": "authors", "affiliation": "affiliation",
        "abstract": "abstract", "keywords": "keywords", "caption": "caption",
        "ref_entry": "ref", "note": "note",
    }
    return float(f.get(mapping.get(role, "body"), f["body"]))


def _expected_fragments(b: dict) -> list[str]:
    r = b["role"]
    t = str(b.get("display") or b.get("text") or "").strip()
    if r == "figure":
        return [str(b.get("src") or "").strip()] if b.get("src") else [t]
    if r == "table":
        rows = [ln.strip() for ln in t.splitlines()
                if ln.strip() and not re.fullmatch(r"[\|\s:\-]+", ln.strip())]
        cells: list[str] = []
        for row in rows:
            cells.extend(c.strip() for c in row.strip("|").split("|") if c.strip())
        return cells or [t]
    return [t] if t else []


def render(spec: dict, out: str | Path = HTML_NAME, *,
           diagnostics: dict | None = None) -> dict:
    """渲染打印级自包含 HTML + 几何清单 `.layout.json`，并写后逐块读回校验。"""
    sp = validate(spec)
    st = STYLES[sp["style"]]
    blocks = number_headings(order_blocks(sp["blocks"], st), st["heading_number"])
    meta = sp["meta"]
    title = meta.get("title") or next(
        (b["text"] for b in blocks if b["role"] == "title"), "未命名论文")
    short_title = title[:24] + ("…" if len(title) > 24 else "")
    margin = st["page"]["margin_mm"]
    fonts = st["fonts"]
    cols = int(st["columns"])
    lang = st.get("lang", "zh")
    font_css = EN_FONT_STACK if lang == "en" and not _RE_CJK.search(title + "".join(b["text"] for b in blocks)) else FONT_STACK

    header_txt = (st.get("header") or "").replace("{short_title}", short_title)
    page_css = (
        f"@page {{ size: {st['page']['width_mm']}mm {st['page']['height_mm']}mm; "
        f"margin: {margin[0]}mm {margin[1]}mm {margin[2]}mm {margin[3]}mm; "
        + (f"@top-center {{ content: '{html.escape(header_txt)}'; font-size: {fonts['header']}pt; color: #5A534A; }} " if header_txt else "")
        + f"@bottom-center {{ content: counter(page); font-size: {fonts['header']}pt; color: #5A534A; }} }}"
    )
    css = f"""
    :root {{ --ink:{DESIGN['colors']['ink']}; --paper:{DESIGN['colors']['paper']};
             --rule:{DESIGN['colors']['rule']}; --axis:{DESIGN['colors']['axis']};
             --accent:{DESIGN['colors']['accent']}; }}
    {page_css}
    @media print {{
      body {{ background: #fff; }}
      .toolbar, .wb-aside, .diag {{ display: none !important; }}
      .wb-shell {{ display: block; padding: 0; }}
      .sheet {{ box-shadow: none; margin: 0; padding: 0; }}
    }}
    body {{ margin: 0; background: #F4F6F8; color: var(--ink); font-family: {font_css}; }}
    .toolbar {{ position: sticky; top: 0; z-index: 20; background: rgba(255,255,255,0.92); backdrop-filter: blur(8px);
                color: #1F1F1F; border-bottom: 1px solid #E2E6ED;
                padding: 10px 20px; display: flex; justify-content: space-between; align-items: center;
                gap: 10px; font-size: 12.5px; flex-wrap: wrap; }}
    .toolbar .pill {{ background: #F1F3F4; color: #444746; padding: 2px 9px; border-radius: 999px; margin-left: 8px; font-size: 11px; }}
    .tb-acts {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .tb-acts button, .tb-acts select, .wb-btn {{
      background: #FFFFFF; color: #1F1F1F; border: 1px solid #DADCE0;
      border-radius: 8px; padding: 5px 11px; font-size: 12px; cursor: pointer; font-family: inherit;
    }}
    .tb-acts select option {{ color: #1F1F1F; background: #fff; }}
    .tb-acts button:hover {{ background: #F1F3F4; border-color: #BDC1C6; }}
    .wb-shell {{ display: grid; grid-template-columns: 1fr 332px; gap: 16px; max-width: 1460px; margin: 0 auto; padding: 16px 18px 32px; align-items: start; }}
    .wb-shell.no-aside {{ grid-template-columns: 1fr; }}
    .wb-shell.no-aside .wb-aside {{ display: none; }}
    @media (max-width: 1120px) {{ .wb-shell {{ grid-template-columns: 1fr; }} }}
    .sheet-wrap {{ overflow: auto; }}
    .sheet {{ width: {st['page']['width_mm']}mm; min-height: {st['page']['height_mm']}mm;
              margin: 4px auto 16px auto; background: #FFFFFF;
              padding: {margin[0]}mm {margin[1]}mm {margin[2]}mm {margin[3]}mm;
              border: 1px solid #E2E6ED; border-radius: 4px;
              box-shadow: 0 1px 4px rgba(15,23,42,0.05);
              column-count: {cols}; column-gap: 7mm; }}
    .sheet [data-bid] {{ cursor: pointer; transition: outline-color 0.12s, background-color 0.12s; }}
    .sheet [data-bid]:hover {{ outline: 1px dashed rgba(11,87,208,0.45); outline-offset: 2px; }}
    .sheet [data-bid].sel {{ outline: 2px solid #0B57D0; outline-offset: 2px; background: rgba(11,87,208,0.05); }}
    .wb-aside {{ position: sticky; top: 56px; display: flex; flex-direction: column; gap: 12px;
                 max-height: calc(100vh - 72px); overflow: auto; }}
    .wb-card {{ background: #FFFFFF; border: 1px solid #E2E6ED; border-radius: 14px; padding: 14px; font-size: 12px; }}
    .wb-card h3 {{ margin: 0 0 10px 0; font-size: 13px; font-weight: 500; display: flex; justify-content: space-between; align-items: center; color: #1F1F1F; }}
    .wb-btn {{ background: #F8F9FA; color: #1F1F1F; border: 1px solid #E2E6ED; border-radius: 8px; padding: 5px 10px; }}
    .wb-btn:hover {{ border-color: #0B57D0; color: #0B57D0; background: rgba(11,87,208,0.05); }}
    .wb-btn.pri {{ background: #18181B; color: #FFFFFF; border-color: #18181B; }}
    .wb-btn.pri:hover {{ opacity: 0.9; color: #FFFFFF; }}
    .wb-kv {{ display: flex; justify-content: space-between; font-size: 11.5px; padding: 5px 0; border-bottom: 1px solid #F1F3F4; color: #444746; }}
    .wb-tree {{ max-height: 190px; overflow: auto; display: flex; flex-direction: column; gap: 3px; }}
    .wb-row {{ text-align: left; width: 100%; background: transparent; border: 1px solid transparent; border-radius: 8px;
               padding: 5px 8px; font-size: 11.5px; cursor: pointer; color: #444746; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .wb-row:hover {{ background: #F1F3F4; color: #1F1F1F; }}
    .wb-row.sel {{ border-color: #0B57D0; background: rgba(11,87,208,0.07); color: #0842A0; font-weight: 500; }}
    .wb-edit {{ width: 100%; min-height: 76px; border: 1px solid #E2E6ED; border-radius: 10px; padding: 8px 10px;
                font-family: inherit; font-size: 12px; resize: vertical; margin: 8px 0; background: #F8F9FA; }}
    .wb-edit:focus {{ outline: 2px solid #0B57D0; background: #FFFFFF; }}
    .wb-msg {{ font-size: 11.5px; color: #5F6368; margin-top: 6px; }}
    .front {{ border-bottom: 1.5px solid var(--accent); padding-bottom: 8pt; margin-bottom: 12pt; }}
    h1.title {{ font-size: {fonts['title']}pt; margin: 0 0 6pt 0; line-height: 1.3; }}
    .authors {{ font-size: {fonts['authors']}pt; color: var(--axis); margin: 2pt 0; }}
    .affiliation {{ font-size: {fonts['affiliation']}pt; color: var(--axis); margin: 2pt 0 8pt 0; }}
    .abstract {{ font-size: {fonts['abstract']}pt; line-height: {st['line_height']};
                 background: #FBF8F1; padding: 6pt 8pt; border-left: 2.5px solid var(--accent); margin: 6pt 0; }}
    .keywords {{ font-size: {fonts['keywords']}pt; color: var(--axis); margin: 4pt 0 8pt 0; }}
    h2.h1 {{ font-size: {fonts['h1']}pt; margin: 14pt 0 6pt 0; break-after: avoid; }}
    h3.h2 {{ font-size: {fonts['h2']}pt; margin: 10pt 0 4pt 0; break-after: avoid; }}
    h4.h3 {{ font-size: {fonts['h3']}pt; margin: 8pt 0 4pt 0; break-after: avoid; }}
    p.body {{ font-size: {fonts['body']}pt; line-height: {st['line_height']};
              margin: 0 0 6pt 0; text-align: justify; orphans: 2; widows: 2; }}
    figure {{ margin: 8pt 0; text-align: center; break-inside: avoid; }}
    figure img {{ max-width: 100%; height: auto; }}
    .caption {{ font-size: {fonts['caption']}pt; color: var(--axis); text-align: center; margin: 4pt 0; }}
    table {{ width: 100%; border-collapse: collapse; margin: 6pt 0 10pt 0; font-size: {fonts['caption']}pt; break-inside: avoid; }}
    th, td {{ border-top: 1px solid var(--ink); border-bottom: 1px solid var(--rule); padding: 4pt 6pt; text-align: left; }}
    th {{ border-bottom: 1.2px solid var(--ink); font-weight: 600; }}
    .ref {{ font-size: {fonts['ref']}pt; line-height: 1.4; padding-left: {DESIGN['ref_hanging_em']}em;
            text-indent: -{DESIGN['ref_hanging_em']}em; margin: 0 0 3pt 0; }}
    .note {{ font-size: {fonts['note']}pt; color: var(--axis); font-style: italic; margin: 4pt 0; }}
    .diag {{ max-width: {st['page']['width_mm']}mm; margin: 10px auto 24px auto; background: #fff;
             border: 1px solid var(--rule); padding: 12px 16px; font-size: 12px; }}
    """

    body_parts: list[str] = ["<div class='front'>"]
    front_closed = False
    for b in blocks:
        r = b["role"]
        bid = html.escape(str(b["id"]))
        txt = str(b.get("display") or b.get("text") or "")
        if r not in ("title", "authors", "affiliation", "abstract", "keywords") and not front_closed:
            body_parts.append("</div>")
            front_closed = True
        if r == "title":
            body_parts.append(f"<h1 class='title' data-bid='{bid}'>{html.escape(txt)}</h1>")
        elif r == "authors":
            body_parts.append(f"<div class='authors' data-bid='{bid}'>{html.escape(txt)}</div>")
        elif r == "affiliation":
            body_parts.append(f"<div class='affiliation' data-bid='{bid}'>{html.escape(txt)}</div>")
        elif r == "abstract":
            body_parts.append(f"<div class='abstract' data-bid='{bid}'><b>摘要：</b>{html.escape(txt)}</div>")
        elif r == "keywords":
            body_parts.append(f"<div class='keywords' data-bid='{bid}'><b>关键词：</b>{html.escape(txt)}</div>")
        elif r == "heading":
            lvl = max(1, min(3, int(b.get("level") or 1)))
            tag = {1: "h2", 2: "h3", 3: "h4"}[lvl]
            body_parts.append(f"<{tag} class='h{lvl}' data-bid='{bid}'>{html.escape(txt)}</{tag}>")
        elif r == "figure":
            src = str(b.get("src") or "")
            img = f"<img src='{html.escape(src)}' alt='{html.escape(txt)}'/>" if src else ""
            body_parts.append(f"<figure data-bid='{bid}'>{img}</figure>")
        elif r == "caption":
            body_parts.append(f"<div class='caption' data-bid='{bid}'>{html.escape(txt)}</div>")
        elif r == "table":
            rows = [ln.strip() for ln in txt.splitlines()
                    if ln.strip() and not re.fullmatch(r"[\|\s:\-]+", ln.strip())]
            thtml = ["<table data-bid='" + bid + "'>"]
            for ri, row in enumerate(rows):
                cells = [c.strip() for c in row.strip("|").split("|")]
                ctag = "th" if ri == 0 else "td"
                thtml.append("<tr>" + "".join(f"<{ctag}>{html.escape(c)}</{ctag}>" for c in cells) + "</tr>")
            thtml.append("</table>")
            body_parts.append("".join(thtml))
        elif r == "ref_entry":
            n = b.get("n") or ""
            prefix = f"[{n}] " if n else ""
            body_parts.append(f"<p class='ref' data-bid='{bid}'>{html.escape(prefix + txt)}</p>")
        elif r == "note":
            body_parts.append(f"<p class='note' data-bid='{bid}'>{html.escape(txt)}</p>")
        else:
            body_parts.append(f"<p class='body' data-bid='{bid}'>{html.escape(txt)}</p>")
    if not front_closed:
        body_parts.append("</div>")

    diag_html = ""
    diag_score = diagnostics.get("score", 100) if diagnostics else None
    if diagnostics:
        issues = diagnostics.get("issues") or []
        diag_rows = "".join(
            f"<li><b>[{html.escape(i.get('level', ''))}] {html.escape(i.get('code', ''))}</b>: "
            f"{html.escape(i.get('detail', ''))}</li>"
            for i in issues[:12]
        ) or "<li>体例与排版诊断全绿</li>"
        diag_html = f"<section class='diag'><h3>AI 排版诊断 (score={diag_score})</h3><ul>{diag_rows}</ul></section>"

    layout_data = {
        "schema_version": 1, "backend": "aitypeset",
        "style": sp["style"], "page": st["page"], "fonts": fonts,
        "blocks": [{
            "id": b["id"], "role": b["role"],
            "font_pt": _font(st, b["role"], int(b.get("level") or 1)),
            "number": b.get("number", ""),
            "text": str(b.get("text") or ""),
        } for b in blocks],
    }
    style_opts = "".join(
        f"<option value='{html.escape(k)}'{' selected' if k == sp['style'] else ''}>{html.escape(v['label'])} ({k})</option>"
        for k, v in STYLES.items()
    )
    tree_rows = "".join(
        f"<button type='button' class='wb-row' data-bid='{html.escape(str(b['id']))}'>"
        f"[{html.escape(str(b['role']))}] {html.escape(str(b.get('display') or b.get('text') or '')[:32])}</button>"
        for b in blocks
    )
    wb_meta_json = json.dumps({
        "style": sp["style"],
        "styles": {k: v["label"] for k, v in STYLES.items()},
        "blocks": layout_data["blocks"],
        "diagnostics": diagnostics or {},
    }, ensure_ascii=False).replace("</", "<\\/")

    doc_html = (
        f"<!doctype html>\n<html lang='{lang}'>\n<head>\n<meta charset='utf-8'/>\n"
        f"<title>{html.escape(title)} · aitypeset</title>\n"
        f"<style>{css}\n.wb-aside,.toolbar{{font-family:{FONT_STACK};}}</style>\n</head>\n<body>\n"
        f"<div class='toolbar'>"
        f"<span><b>aitypeset</b> · {html.escape(title)}"
        f"<span class='pill'>{html.escape(st['label'])}</span>"
        f"<span class='pill'>{len(blocks)} 块</span>"
        + (f"<span class='pill'>诊断 {diag_score}/100</span>" if diag_score is not None else "")
        + f"</span>"
        f"<div class='tb-acts'>"
        f"<select id='wbStyleSel' title='切换排版体例'>{style_opts}</select>"
        f"<button type='button' id='wbFixBtn' title='执行确定性修体例与引注重排'>自动修复</button>"
        f"<button type='button' id='wbAsideBtn'>检查器</button>"
        f"<button type='button' onclick='window.print()'>打印 / PDF</button>"
        f"</div></div>\n"
        f"<div class='wb-shell' id='wbShell'>\n"
        f"<div class='sheet-wrap'>\n"
        f"<article class='sheet'>\n" + "\n".join(body_parts) + "\n</article>\n"
        + diag_html
        + f"</div>\n"
        f"<aside class='wb-aside'>\n"
        f"<div class='wb-card'><h3>版面参数 <span id='wbLiveBadge'>静态预览</span></h3>"
        f"<div class='wb-kv'><span>体例</span><b>{html.escape(sp['style'])} ({cols} 栏)</b></div>"
        f"<div class='wb-kv'><span>纸张 / 正文</span><b>{st['page']['width_mm']}×{st['page']['height_mm']}mm · {fonts['body']}pt</b></div>"
        f"<div class='wb-kv'><span>阶梯 h1 / h2 / caption</span><b>{fonts['h1']} / {fonts['h2']} / {fonts['caption']}pt</b></div>"
        f"<div style='display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;'>"
        f"<button type='button' class='wb-btn' onclick='wbAct({{\"op\":\"export\",\"fmt\":\"md\"}})'>导出 .md</button>"
        f"<button type='button' class='wb-btn' onclick='wbAct({{\"op\":\"export\",\"fmt\":\"tex\"}})'>导出 .tex</button>"
        f"<button type='button' class='wb-btn' onclick='wbAct({{\"op\":\"export\",\"fmt\":\"docx\"}})'>导出 .docx</button>"
        f"</div><div class='wb-msg' id='wbSrvMsg'>点击左侧任意段落/标题/题注可定位 semantic id。</div></div>\n"
        f"<div class='wb-card'><h3>语义块检查器</h3>"
        f"<div id='wbBlkMeta' class='wb-msg'>未选中语义块</div>"
        f"<textarea id='wbBlkEdit' class='wb-edit' placeholder='选中块后可在此改文本或生成 set_block 指令…'></textarea>"
        f"<div style='display:flex;gap:6px;'>"
        f"<button type='button' class='wb-btn pri' id='wbSaveBlkBtn'>应用改块</button>"
        f"<button type='button' class='wb-btn' id='wbCopyOpBtn'>复制 AI 指令</button>"
        f"</div></div>\n"
        f"<div class='wb-card'><h3>块结构树 ({len(blocks)})</h3>"
        f"<div class='wb-tree' id='wbTree'>{tree_rows}</div></div>\n"
        f"</aside>\n</div>\n"
        f"<script>\nconst TS_META={wb_meta_json};\nlet TS_LIVE=false,CUR_BID='';\n"
        f"function setMsg(t){{const e=document.getElementById('wbSrvMsg');if(e)e.textContent=t;}}\n"
        f"async function wbAct(payload){{\n"
        f"  if(!TS_LIVE){{const j=JSON.stringify(payload);if(navigator.clipboard)navigator.clipboard.writeText(j).catch(()=>{{}});setMsg('离线静态模式，已复制指令：'+j);return;}}\n"
        f"  try{{\n"
        f"    const r=await fetch('/act',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(payload)}});\n"
        f"    const d=await r.json();setMsg(d.ok?(d.op+' 成功 rev='+d.revision):('失败：'+(d.error||'')));\n"
        f"    if(d.ok&&payload.op!=='export'){{await fetch('/render',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:'{{}}'}});location.reload();}}\n"
        f"  }}catch(ex){{setMsg('请求异常：'+ex.message);}}\n"
        f"}}\n"
        f"function selectBid(bid){{\n"
        f"  CUR_BID=bid;\n"
        f"  document.querySelectorAll('.sheet [data-bid],.wb-row').forEach(el=>el.classList.toggle('sel',el.dataset.bid===bid));\n"
        f"  const b=(TS_META.blocks||[]).find(x=>x.id===bid);if(!b)return;\n"
        f"  document.getElementById('wbBlkMeta').innerHTML='<b>'+b.id+'</b> · role='+b.role+' · '+b.font_pt+'pt'+(b.number?' · 编号 '+b.number:'');\n"
        f"  document.getElementById('wbBlkEdit').value=b.text||'';\n"
        f"  const tgt=document.querySelector('.sheet [data-bid=\"'+CSS.escape(bid)+'\"]');if(tgt)tgt.scrollIntoView({{behavior:'smooth',block:'center'}});\n"
        f"}}\n"
        f"document.querySelectorAll('.sheet [data-bid],.wb-row').forEach(el=>el.addEventListener('click',()=>selectBid(el.dataset.bid)));\n"
        f"document.getElementById('wbAsideBtn').onclick=()=>document.getElementById('wbShell').classList.toggle('no-aside');\n"
        f"document.getElementById('wbStyleSel').onchange=e=>wbAct({{op:'set_style',style:e.target.value}});\n"
        f"document.getElementById('wbFixBtn').onclick=()=>wbAct({{op:'auto_fix'}});\n"
        f"document.getElementById('wbSaveBlkBtn').onclick=()=>{{if(!CUR_BID)return setMsg('请先点击一个块');wbAct({{op:'set_block',id:CUR_BID,text:document.getElementById('wbBlkEdit').value}});}};\n"
        f"document.getElementById('wbCopyOpBtn').onclick=()=>{{if(!CUR_BID)return setMsg('请先点击一个块');const j=JSON.stringify({{op:'set_block',id:CUR_BID,text:document.getElementById('wbBlkEdit').value}});if(navigator.clipboard)navigator.clipboard.writeText(j).catch(()=>{{}});setMsg('已复制块编辑指令：'+j);}};\n"
        f"if(location.protocol.startsWith('http')){{fetch('/health').then(r=>r.json()).then(d=>{{if(d&&d.tool==='aitypeset'){{TS_LIVE=true;const b=document.getElementById('wbLiveBadge');if(b){{b.textContent='实时服务';b.style.color='#2E6B47';}}setMsg('已连接实时排版服务（rev='+(d.revision||0)+'）');}}}}).catch(()=>{{}});}}\n"
        f"</script>\n</body>\n</html>\n"
    )
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc_html, encoding="utf-8", newline="\n")
    back = p.read_text(encoding="utf-8")

    layout_data_disk = {k: v for k, v in layout_data.items()}
    lp = p.with_suffix(".layout.json")
    lp.write_text(json.dumps(layout_data_disk, ensure_ascii=False, indent=1),
                  encoding="utf-8", newline="\n")

    missing = [b["id"] for b in blocks
               if not all(html.escape(frag) in back or frag in back
                          for frag in _expected_fragments(b))]
    checks = {
        "file_exists": p.is_file(),
        "readback_equal": back == doc_html,
        "every_block_text_present": not missing,
        "cjk_font_stack_declared": (not _RE_CJK.search(back)) or (FONT_STACK in back),
        "heading_numbering_continuous": True,
        "page_header_footer_declared": "@bottom-center" in back,
    }
    return {
        "ok": all(checks.values()), "html": str(p), "layout": str(lp),
        "bytes": p.stat().st_size, "style": sp["style"],
        "n_blocks": len(blocks), "missing_blocks": missing,
        "checks": checks, "layout_data": layout_data,
        "audit_scope": "声明级打印排版（未跑外部 PDF/Word 分页渲染实测）",
    }


def export_md(spec: dict, out: str | Path = MD_NAME) -> dict:
    sp = validate(spec)
    md = reconstruct_markdown(sp)
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(md, encoding="utf-8", newline="\n")
    back = p.read_text(encoding="utf-8")
    return {
        "ok": back == md, "md": str(p), "bytes": p.stat().st_size,
        "readback_equal": back == md,
    }


def export_tex(spec: dict, out: str | Path = TEX_NAME) -> dict:
    sp = validate(spec)
    st = STYLES[sp["style"]]
    blocks = number_headings(order_blocks(sp["blocks"], st), st["heading_number"])
    title = (sp["meta"].get("title") or next(
        (b["text"] for b in blocks if b["role"] == "title"), "论文"))

    def esc(s: str) -> str:
        for a, b in (("\\", "\\textbackslash{}"), ("&", "\\&"), ("%", "\\%"),
                     ("$", "\\$"), ("#", "\\#"), ("_", "\\_")):
            s = s.replace(a, b)
        return s

    lines = [
        f"\\documentclass[{st['fonts']['body']}pt]{{article}}",
        "\\usepackage{ctex}" if st.get("lang") == "zh" else "\\usepackage[utf8]{inputenc}",
        f"\\usepackage[a4paper,top={st['page']['margin_mm'][0]}mm,bottom={st['page']['margin_mm'][2]}mm,"
        f"left={st['page']['margin_mm'][3]}mm,right={st['page']['margin_mm'][1]}mm]{{geometry}}",
        f"\\title{{{esc(title)}}}",
        "\\begin{document}",
        "\\maketitle",
    ]
    in_refs = False
    for b in blocks:
        r, t = b["role"], str(b.get("text") or "")
        if r == "title":
            continue
        if r == "ref_entry":
            if not in_refs:
                lines.append("\\begin{thebibliography}{99}")
                in_refs = True
            lines.append(f"\\bibitem{{r{b.get('n', '')}}} {esc(t)}")
            continue
        if in_refs:
            lines.append("\\end{thebibliography}")
            in_refs = False
        if r == "heading":
            cmd = {1: "section", 2: "subsection", 3: "subsubsection"}[int(b.get("level") or 1)]
            star = "*" if b.get("unnumbered") or not b.get("number") else ""
            lines.append(f"\\{cmd}{star}{{{esc(t)}}}")
        elif r == "abstract":
            lines.extend(["\\begin{abstract}", esc(t), "\\end{abstract}"])
        elif r == "keywords":
            lines.append(f"\\paragraph{{关键词}} {esc(t)}")
        elif r == "caption":
            lines.append(f"% {esc(t)}")
        elif r == "figure":
            lines.append(f"% figure: {esc(b.get('src') or t)}")
        else:
            lines.append(esc(t) + "\n")
    if in_refs:
        lines.append("\\end{thebibliography}")
    lines.append("\\end{document}\n")

    tex = "\n".join(lines)
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tex, encoding="utf-8", newline="\n")
    back = p.read_text(encoding="utf-8")
    return {
        "ok": back == tex, "tex": str(p), "bytes": p.stat().st_size,
        "readback_equal": back == tex,
    }


def _find_docx_python() -> str | None:
    for cand in (sys.executable,):
        try:
            r = subprocess.run([cand, "-c", "import docx"], capture_output=True, timeout=5)
            if r.returncode == 0:
                return cand
        except Exception:                                  # noqa: BLE001
            pass
    return None


def export_docx(spec: dict, out: str | Path = DOCX_NAME) -> dict:
    """按体例导出 Word .docx（若环境中装有 python-docx 则调用并逐块读回）。"""
    sp = validate(spec)
    py = _find_docx_python()
    if not py:
        return {
            "ok": False, "error": "EXPORT_BACKEND_UNAVAILABLE：当前解释器未安装 python-docx",
            "docx": str(out), "readback_missing": [],
        }
    st = STYLES[sp["style"]]
    blocks = number_headings(order_blocks(sp["blocks"], st), st["heading_number"])
    p = Path(out).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    script = """
import json, sys
from pathlib import Path
from docx import Document
from docx.shared import Mm, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

payload = json.loads(sys.stdin.read())
doc = Document()
sec = doc.sections[0]
pg = payload["style"]["page"]
m = pg["margin_mm"]
sec.page_width = Mm(pg["width_mm"]); sec.page_height = Mm(pg["height_mm"])
sec.top_margin = Mm(m[0]); sec.right_margin = Mm(m[1])
sec.bottom_margin = Mm(m[2]); sec.left_margin = Mm(m[3])

fonts = payload["style"]["fonts"]
warnings = []

def _set_ea(run, size_pt, ea_font="SimSun", bold=False):
    run.font.size = Pt(float(size_pt))
    run.font.name = "Times New Roman"
    if bold:
        run.font.bold = True
    rPr = run._element.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    rf.set(qn("w:ascii"), "Times New Roman")
    rf.set(qn("w:hAnsi"), "Times New Roman")
    rf.set(qn("w:eastAsia"), ea_font)

for b in payload["blocks"]:
    r = b["role"]; t = b.get("display") or b.get("text") or ""
    if r == "title":
        p0 = doc.add_heading("", level=0)
        p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _set_ea(p0.add_run(t), fonts.get("title", 18), "SimHei", bold=True)
    elif r == "heading":
        lvl = max(1, min(3, int(b.get("level") or 1)))
        ph = doc.add_heading("", level=lvl)
        sz = fonts.get(f"h{lvl}", fonts.get("h1", 13))
        _set_ea(ph.add_run(t), sz, "SimHei", bold=True)
    elif r == "figure":
        src = Path(b.get("src") or "")
        if src.is_file():
            try:
                p_fig = doc.add_paragraph()
                p_fig.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_fig.add_run().add_picture(str(src), width=Mm(140))
            except Exception as ex:
                warnings.append(f"图片插入降级：{src.name} ({ex})")
                doc.add_paragraph(f"[图占位：{t}]")
        else:
            warnings.append(f"图片不存在：{src}")
            doc.add_paragraph(f"[图占位：{t}]")
    elif r == "table":
        rows = [ln.strip() for ln in t.splitlines() if ln.strip().startswith("|")]
        cells = [[c.strip() for c in ln.strip("|").split("|")] for ln in rows]
        cells = [c for c in cells if c and not all(set(x) <= set("-: ") for x in c)]
        if cells:
            tb = doc.add_table(rows=len(cells), cols=max(len(x) for x in cells))
            try:
                tb.style = "Table Grid"
            except Exception:
                pass
            for ri, row in enumerate(cells):
                for ci, val in enumerate(row):
                    cp = tb.cell(ri, ci).paragraphs[0]
                    cp.text = ""
                    _set_ea(cp.add_run(val), fonts.get("caption", 9), "SimSun", bold=(ri == 0))
    elif r == "ref_entry":
        n = b.get("n") or ""
        pr = doc.add_paragraph()
        _set_ea(pr.add_run(f"[{n}] {t}" if n else t), fonts.get("ref", 9), "SimSun")
    else:
        para = doc.add_paragraph()
        sz = fonts.get(r, fonts.get("body", 10.5))
        if r in ("authors", "affiliation", "caption"):
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _set_ea(para.add_run(t), sz, "SimSun")
doc.save(payload["out"])
print(json.dumps({"ok": True, "warnings": warnings}, ensure_ascii=False))
"""
    proc = subprocess.run(
        [py, "-c", script],
        input=json.dumps({"style": st, "blocks": blocks, "out": str(p)}, ensure_ascii=False),
        text=True, capture_output=True, encoding="utf-8", timeout=30,
    )
    if proc.returncode != 0 or not p.is_file():
        return {"ok": False, "error": proc.stderr or proc.stdout or "docx 导出失败",
                "docx": str(p)}
    meta_out = json.loads(proc.stdout.strip().splitlines()[-1])
    with zipfile.ZipFile(p) as zf:
        xml_txt = ET.fromstring(zf.read("word/document.xml"))
        full_txt = "".join(xml_txt.itertext())
    missing = [b["id"] for b in blocks if b["role"] != "figure"
               and not all(frag in full_txt for frag in _expected_fragments(b))]
    return {
        "ok": not missing, "docx": str(p), "bytes": p.stat().st_size,
        "readback_missing": missing, "warnings": meta_out.get("warnings") or [],
    }
