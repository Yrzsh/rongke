# -*- coding: utf-8 -*-
"""aidiagram —— 专门面向 AI 的机制图独立工具包（零第三方依赖）。

核心能力：
  · `Diagram` / `apply`：图元级状态面（`机制图.json`），零像素坐标、真原子事务、写后读回；
  · SmartArt 机制模板（`patterns`）与链式 DSL（`chain`）：一句话建立完整通路；
  · 双渲染引擎：分层机制网络/生物图元（`engine`）+ 生物区室插图（`pathway`）；
  · 诊断与自调优闭环（`diagnose` / `tune`）：自动计算可执行修正并择优；
  · 交互式可视化工作台（`studio` → `机制图.html`）与独立 HTTP 服务（`serve`）。
"""
from __future__ import annotations

from . import bio, craft, engine, pathway, patterns, state, studio, svg
from .craft import audit as audit_craft
from .engine import render_diagram
from .pathway import render_pathway
from .patterns import instantiate as instantiate_pattern, list_patterns
from .state import Diagram, OPS, STATE_NAME, apply, catalog, empty, load, save
from .studio import audit_svg_gates, render_html

__all__ = [
    "Diagram",
    "OPS",
    "STATE_NAME",
    "apply",
    "audit_craft",
    "audit_svg_gates",
    "bio",
    "catalog",
    "craft",
    "empty",
    "engine",
    "instantiate_pattern",
    "list_patterns",
    "load",
    "pathway",
    "patterns",
    "render_diagram",
    "render_html",
    "render_pathway",
    "save",
    "state",
    "studio",
    "svg",
]
