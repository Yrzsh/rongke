# -*- coding: utf-8 -*-
"""aiwriter —— 专门面向 AI 的增量全流程写作工作台（零第三方依赖）。"""
from __future__ import annotations

from . import state, studio
from .state import (
    GUIDE,
    OPS,
    STATE_NAME,
    Writer,
    apply,
    compile_manuscript,
    compute_status,
    empty,
    export_outline_markdown,
    load,
    save,
)

__all__ = [
    "GUIDE",
    "OPS",
    "STATE_NAME",
    "Writer",
    "apply",
    "compile_manuscript",
    "compute_status",
    "empty",
    "export_outline_markdown",
    "load",
    "save",
    "state",
    "studio",
]
