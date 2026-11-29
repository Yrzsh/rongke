# -*- coding: utf-8 -*-
"""AI 机制图独立包 · 原生 SVG 原语与结构自检（零第三方依赖，不 import rongke.*）。

包含 `_Canvas`、物理量纲常量、标准字体栈、`text_advance_em` 与 `inspect_svg()`。
写出的 SVG 产物可离线打开、可被标准库 XML 解析器逐点读回，也可直接交给浏览器实测。
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

FONT_STACK = (
    "Microsoft YaHei, SimHei, Noto Sans CJK SC, "
    "WenQuanYi Micro Hei, Arial, sans-serif"
)
_CJK = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")
_MM_TO_PX = 96.0 / 25.4

#: 绢青陈墨体系（默认期刊/学术浅纸配色）
_INK = "#2B2723"
_PAPER = "#FBF8F1"
_GRID = "#D9D2C4"
_AXIS = "#5A534A"
_PALETTE = ("#2E5A63", "#B23A2E", "#C08A3E", "#4C6B52", "#7A5A8E", "#3E6C8C")


def _esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def text_advance_em(txt: str) -> float:
    """文本前进宽度（em）：全角 1.0 em、ASCII 0.55 em。"""
    return sum(0.55 if ord(ch) < 0x2E80 else 1.0 for ch in str(txt))


class _Canvas:
    """收集 SVG 元素与结构清单（texts / marks），供工艺审计与质量门消费。"""

    def __init__(self, w: float, h: float, paper: str = _PAPER,
                 transparent: bool = False):
        self.w, self.h = w, h
        self.paper = paper
        self.transparent = transparent
        self.body: list[str] = []
        self.defs: list[str] = []
        self.n_text = 0
        self.n_mark = 0
        self.text_specs: list[dict] = []
        self.mark_boxes: list[tuple[float, float, float, float]] = []

    def add_def(self, fragment: str) -> None:
        if fragment and fragment not in self.defs:
            self.defs.append(fragment)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, fill: str, *,
                stroke: str = "", cls: str = "frame", tip: str = "",
                stroke_width: float = 0.8, opacity: float = 1.0) -> None:
        if cls == "mark":
            self.n_mark += 1
            self.mark_boxes.append((cx - rx, cy - ry, cx + rx, cy + ry))
        sw = (f' stroke="{_esc(stroke)}" stroke-width="{stroke_width:.2f}"'
              if stroke else "")
        op = f' fill-opacity="{opacity:.2f}"' if opacity < 1.0 else ""
        t = f"<title>{_esc(tip)}</title>" if tip else ""
        base = (f'<ellipse cx="{cx:.2f}" cy="{cy:.2f}" rx="{rx:.2f}" ry="{ry:.2f}" '
                f'fill="{_esc(fill)}" class="{cls}"{sw}{op}')
        self.body.append(base + f'>{t}</ellipse>' if t else base + '/>')

    def path(self, d: str, fill: str, *, stroke: str = "", cls: str = "frame",
             box: tuple | None = None, tip: str = "", stroke_width: float = 0.8,
             opacity: float = 1.0) -> None:
        if cls == "mark":
            self.n_mark += 1
            if box:
                self.mark_boxes.append(tuple(box))
        sw = (f' stroke="{_esc(stroke)}" stroke-width="{stroke_width:.2f}"'
              if stroke else "")
        op = f' fill-opacity="{opacity:.2f}"' if opacity < 1.0 else ""
        t = f"<title>{_esc(tip)}</title>" if tip else ""
        base = f'<path d="{d}" fill="{_esc(fill)}" class="{cls}"{sw}{op}'
        self.body.append(base + f'>{t}</path>' if t else base + '/>')

    def fragment(self, svg: str) -> None:
        if svg:
            self.body.append(svg)

    def text(self, x: float, y: float, s: Any, *, size: float = 10,
             anchor: str = "middle", fill: str = _INK,
             weight: str = "", rotate: str = "",
             box: tuple | None = None) -> None:
        tid = f"t{self.n_text}"
        self.n_text += 1
        self.text_specs.append({
            "id": tid, "x": float(x), "y": float(y), "size": float(size),
            "anchor": anchor, "rotate": float(rotate) if rotate else 0.0,
            "fill": fill, "text": str(s),
            "box": [float(v) for v in box] if box else None,
        })
        extra = (f' font-weight="{weight}"' if weight else "") \
            + (f' transform="rotate({rotate} {x:.1f} {y:.1f})"' if rotate else "")
        self.body.append(
            f'<text id="{tid}" x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" '
            f'text-anchor="{anchor}" fill="{fill}"{extra}>{_esc(s)}</text>')

    def rect(self, x: float, y: float, w: float, h: float, fill: str,
             *, stroke: str = "", cls: str = "mark", tip: str = "",
             opacity: float = 1.0, rx: float = 0.0,
             stroke_width: float = 0.8, dash: str = "") -> None:
        if cls == "mark":
            self.n_mark += 1
            self.mark_boxes.append((x, y, x + w, y + h))
        sw = (f' stroke="{_esc(stroke)}" stroke-width="{stroke_width:.2f}"'
              if stroke else "")
        da = f' stroke-dasharray="{dash}"' if dash else ""
        op = f' fill-opacity="{opacity:.2f}"' if opacity < 1.0 else ""
        rxa = f' rx="{rx:.2f}"' if rx > 0 else ""
        t = f"<title>{_esc(tip)}</title>" if tip else ""
        base = (f'<rect x="{x:.2f}" y="{y:.2f}" width="{max(w, 0):.2f}" '
                f'height="{max(h, 0):.2f}" fill="{_esc(fill)}" '
                f'class="{cls}"{sw}{da}{op}{rxa}')
        self.body.append(base + f'>{t}</rect>' if t else base + '/>')

    def polygon(self, pts: Iterable[tuple[float, float]], fill: str, *,
                stroke: str = "", cls: str = "mark", tip: str = "",
                stroke_width: float = 0.8, opacity: float = 1.0) -> None:
        p = list(pts)
        if len(p) < 3:
            return
        xs = [q[0] for q in p]
        ys = [q[1] for q in p]
        if cls == "mark":
            self.n_mark += 1
            self.mark_boxes.append((min(xs), min(ys), max(xs), max(ys)))
        sw = (f' stroke="{_esc(stroke)}" stroke-width="{stroke_width:.2f}"'
              if stroke else "")
        op = f' fill-opacity="{opacity:.2f}"' if opacity < 1.0 else ""
        t = f"<title>{_esc(tip)}</title>" if tip else ""
        d = " ".join(f"{x:.2f},{y:.2f}" for x, y in p)
        base = (f'<polygon points="{d}" fill="{_esc(fill)}" '
                f'class="{cls}"{sw}{op}')
        self.body.append(base + f'>{t}</polygon>' if t else base + '/>')

    def circle(self, cx: float, cy: float, r: float, fill: str, *, tip: str = "",
               cls: str = "mark") -> None:
        if cls == "mark":
            self.n_mark += 1
            self.mark_boxes.append((cx - r, cy - r, cx + r, cy + r))
        t = f"<title>{_esc(tip)}</title>" if tip else ""
        if t:
            self.body.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" '
                             f'fill="{_esc(fill)}" class="{cls}">{t}</circle>')
        else:
            self.body.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" '
                             f'fill="{_esc(fill)}" class="{cls}"/>')

    def line(self, x1: float, y1: float, x2: float, y2: float,
             stroke: str, width: float = 1.0, *, cls: str = "",
             dash: str = "") -> None:
        c = f' class="{cls}"' if cls else ""
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.body.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" '
                         f'y2="{y2:.2f}" stroke="{_esc(stroke)}" '
                         f'stroke-width="{width:.2f}"{c}{da}/>')

    def polyline(self, pts: Iterable[tuple[float, float]], stroke: str,
                 width: float = 1.8, *, dash: str = "") -> None:
        p = list(pts)
        if len(p) < 2:
            return
        self.n_mark += 1
        xs = [q[0] for q in p]
        ys = [q[1] for q in p]
        self.mark_boxes.append((min(xs), min(ys), max(xs), max(ys)))
        d = " ".join(f"{x:.2f},{y:.2f}" for x, y in p)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.body.append(f'<polyline points="{d}" fill="none" '
                         f'stroke="{_esc(stroke)}" stroke-width="{width:.2f}" '
                         f'stroke-linejoin="round" class="mark"{da}/>')

    def to_svg(self, title: str, desc: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
            f'width="{self.w:.0f}px" height="{self.h:.0f}px" '
            f'viewBox="0 0 {self.w:.0f} {self.h:.0f}" role="img" '
            f'aria-labelledby="aid-title aid-desc">\n'
            f'  <title id="aid-title">{_esc(title)}</title>\n'
            f'  <desc id="aid-desc">{_esc(desc)}</desc>\n'
            f'  <style>text {{ font-family: {FONT_STACK}; }}</style>\n'
            + (f'  <defs>{"".join(self.defs)}</defs>\n' if self.defs else "")
            + f'  <g id="diagram" font-family="{_esc(FONT_STACK)}">\n'
            f'    <rect x="0" y="0" width="{self.w:.0f}" height="{self.h:.0f}" '
            f'fill="{self.paper}" class="paper"'
            + (' fill-opacity="0"/>\n' if self.transparent else '/>\n')
            + "\n".join("    " + b for b in self.body)
            + "\n  </g>\n</svg>\n")


def inspect_svg(path: str | Path) -> dict[str, bool]:
    """纯标准库解析写出的 SVG，逐项跑结构自检。"""
    p = Path(path)
    out: dict[str, bool] = {"file_exists": p.is_file()}
    if not p.is_file():
        return out
    try:
        raw = p.read_text(encoding="utf-8")
        root = ET.fromstring(raw)
    except Exception:
        out.update({"xml_parsable": False, "has_viewbox": False,
                    "has_title": False, "has_text": False, "has_marks": False,
                    "marks_in_viewbox": False, "cjk_font_stack_ok": False,
                    "no_external_refs": False})
        return out
    ns = "{http://www.w3.org/2000/svg}"
    tag = lambda e: e.tag.replace(ns, "")                    # noqa: E731
    out["xml_parsable"] = tag(root) == "svg"
    vb = (root.get("viewBox") or "").split()
    out["has_viewbox"] = len(vb) == 4 and float(vb[2]) > 0 and float(vb[3]) > 0
    W, H = (float(vb[2]), float(vb[3])) if out["has_viewbox"] else (0.0, 0.0)
    texts = [e for e in root.iter() if tag(e) == "text"]
    out["has_title"] = any(tag(e) == "title" and (e.text or "") for e in root.iter())
    out["has_text"] = len(texts) >= 1
    marks = [e for e in root.iter() if e.get("class") == "mark"]
    out["has_marks"] = len(marks) > 0

    def inside(x: float, yy: float) -> bool:
        return -1 <= x <= W + 1 and -1 <= yy <= H + 1

    def rect_inside(e) -> bool:
        x, yy = float(e.get("x", 0)), float(e.get("y", 0))
        return (inside(x, yy) and
                inside(x + float(e.get("width", 0)), yy + float(e.get("height", 0))))

    out["marks_in_viewbox"] = bool(marks) and all(
        rect_inside(e) if tag(e) == "rect" else
        inside(float(e.get("cx", 0)), float(e.get("cy", 0)))
        if tag(e) == "circle" else
        all(inside(*map(float, pair.split(",")))
            for pair in (e.get("points") or "").split() if "," in pair)
        for e in marks)
    out["texts_in_viewbox"] = (not texts) or all(
        inside(float(e.get("x", 0)), float(e.get("y", 0))) for e in texts)
    has_cjk = any(_CJK.search("".join(e.itertext())) for e in root.iter())
    fam_parts = [e.get("font-family") or "" for e in root.iter()]
    fam_parts += ["".join(e.itertext()) for e in root.iter() if tag(e) == "style"]
    fam = " ".join(fam_parts)
    out["cjk_font_stack_ok"] = (not has_cjk) or (
        "Microsoft YaHei" in fam and "SimHei" in fam and FONT_STACK in fam)
    out["no_external_refs"] = not any(
        tag(e) in ("image", "script", "foreignObject") or
        any(k.endswith("href") for k in e.attrib)
        for e in root.iter())
    return out
