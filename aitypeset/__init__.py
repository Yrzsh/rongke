# -*- coding: utf-8 -*-
"""aitypeset —— 专门面向 AI 的增量结构化排版工作台（零第三方依赖）。"""
from __future__ import annotations

from . import engine, fixer, state, styles
from .engine import export_docx, export_md, export_tex, parse_markdown, render
from .fixer import auto_fix, diagnose
from .state import OPS, STATE_NAME, Typesetter, apply, catalog, empty, load, save
from .styles import ROLES, STYLES

__all__ = [
    "OPS",
    "ROLES",
    "STATE_NAME",
    "STYLES",
    "Typesetter",
    "apply",
    "auto_fix",
    "catalog",
    "diagnose",
    "empty",
    "engine",
    "export_docx",
    "export_md",
    "export_tex",
    "fixer",
    "load",
    "parse_markdown",
    "render",
    "save",
    "state",
    "styles",
]
