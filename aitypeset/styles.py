# -*- coding: utf-8 -*-
"""aitypeset · 体例与版面设计单源（零第三方依赖，不 import rongke.*）。

包含 4 档内置学术排版体例（journal-cn / journal-en / thesis / preprint）、
标准中文字体栈（防豆腐块）与统一物理量纲（页面 mm、字号 pt）。
"""
from __future__ import annotations

import re

FONT_STACK = (
    "Microsoft YaHei, SimHei, Noto Sans CJK SC, "
    "WenQuanYi Micro Hei, Arial, sans-serif"
)
EN_FONT_STACK = "Times New Roman, Georgia, Liberation Serif, Noto Serif, serif"

CJK_FONT_FACTS = frozenset({
    "SimSun", "NSimSun", "Microsoft YaHei", "SimHei", "KaiTi", "FangSong",
    "STSong", "Noto Sans CJK SC", "WenQuanYi Micro Hei", "Source Han Serif SC",
})

DESIGN = {
    "colors": {
        "ink": "#2B2723",
        "paper": "#FFFFFF",
        "rule": "#D9D2C4",
        "axis": "#5A534A",
        "accent": "#B23A2E",
    },
    "font_stack_css": FONT_STACK,
    "cjk": {"body": "SimSun", "head": "Microsoft YaHei", "caption": "SimSun"},
    "latin": "Arial",
    "numbering": "1 / 1.1 / 1.1.1",
    "caption": {"figure": "below", "table": "above"},
    "min_font_pt": 8.5,
    "ref_hanging_em": 2.0,
}

ROLES = (
    "title", "authors", "affiliation", "abstract", "keywords",
    "heading", "paragraph", "figure", "table", "caption",
    "ref_entry", "note",
)

STYLES: dict[str, dict] = {
    "journal-cn": {
        "label": "中文期刊（单栏 · GB/T 7714 编号制）",
        "lang": "zh",
        "page": {"width_mm": 210, "height_mm": 297, "margin_mm": [25, 25, 25, 25]},
        "fonts": {
            "title": 16, "authors": 10.5, "affiliation": 9,
            "abstract": 9, "keywords": 9, "h1": 14, "h2": 12,
            "h3": 10.5, "body": 10.5, "caption": 9, "ref": 9,
            "note": 9, "header": 8,
        },
        "line_height": 1.5, "columns": 1,
        "caption": {"figure": "below", "table": "above"},
        "refs": "numeric", "heading_number": True,
        "header": "{short_title}", "footer": "{page}",
        "page_break_before": ("heading",), "abstract": True,
    },
    "journal-en": {
        "label": "英文期刊（单栏 · IMRaD · Times/Serif）",
        "lang": "en",
        "page": {"width_mm": 210, "height_mm": 297, "margin_mm": [25, 25, 25, 25]},
        "fonts": {
            "title": 17, "authors": 10.5, "affiliation": 9,
            "abstract": 9.5, "keywords": 9, "h1": 13, "h2": 11.5,
            "h3": 10.5, "body": 10.5, "caption": 9, "ref": 9,
            "note": 9, "header": 8,
        },
        "line_height": 1.45, "columns": 1,
        "caption": {"figure": "below", "table": "above"},
        "refs": "numeric", "heading_number": True,
        "header": "{short_title}", "footer": "{page}",
        "page_break_before": ("heading",), "abstract": True,
    },
    "thesis": {
        "label": "学位论文（章起新页 · 宋体阶梯）",
        "lang": "zh",
        "page": {"width_mm": 210, "height_mm": 297, "margin_mm": [30, 25, 25, 30]},
        "fonts": {
            "title": 22, "authors": 12, "affiliation": 12,
            "abstract": 12, "keywords": 12, "h1": 16, "h2": 14,
            "h3": 12, "body": 12, "caption": 10.5, "ref": 10.5,
            "note": 10.5, "header": 9,
        },
        "line_height": 1.6, "columns": 1,
        "caption": {"figure": "below", "table": "above"},
        "refs": "numeric", "heading_number": True,
        "header": "{short_title}", "footer": "{page}",
        "page_break_before": ("heading",), "abstract": True,
    },
    "preprint": {
        "label": "预印本（双栏 · 无页眉）",
        "lang": "zh",
        "page": {"width_mm": 210, "height_mm": 297, "margin_mm": [20, 20, 20, 20]},
        "fonts": {
            "title": 18, "authors": 11, "affiliation": 9,
            "abstract": 10, "keywords": 10, "h1": 13, "h2": 11,
            "h3": 10, "body": 10, "caption": 8.5, "ref": 8.5,
            "note": 9, "header": 8,
        },
        "line_height": 1.4, "columns": 2,
        "caption": {"figure": "below", "table": "above"},
        "refs": "numeric", "heading_number": True,
        "header": "", "footer": "{page}",
        "page_break_before": (), "abstract": True,
    },
}

SPEC_GUIDE = (
    "aitypeset 规格：style ∈ journal-cn / journal-en / thesis / preprint；"
    "meta={title, authors, affiliation, abstract, keywords}；"
    "blocks=[{id, role, text, level?, src?, n?}]（role ∈ title/authors/affiliation/"
    "abstract/keywords/heading/paragraph/figure/table/caption/ref_entry/note）。"
    "AI 可用增量指令：describe / inspect / query / new / import_markdown / "
    "set_style / set_meta / add_block / insert_block / set_block / move_block / "
    "remove_block / diagnose / auto_fix / render / export / snapshot / restore。"
)

STATE_NAME = "排版台.json"
HTML_NAME = "排版台.html"
DOCX_NAME = "论文.docx"
TEX_NAME = "论文.tex"
MD_NAME = "论文_排版.md"

_RE_CJK = re.compile(r"[\u4e00-\u9fff]")
