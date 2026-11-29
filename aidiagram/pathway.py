# -*- coding: utf-8 -*-
"""AI 机制图独立包 · 科研通路插图引擎（pathway 模式，零第三方依赖）。

面向分子/细胞机制通路插图：
  · 背景层：磷脂双层膜（membrane）、细胞器/细胞核轮廓（organelle）、线粒体（mito）；
  · 实体层：蛋白胶囊（protein）、跨膜双亚基受体（receptor）、多蛋白复合物（complex）、
            波浪线 mRNA（mrna）、DNA/启动子双链与 TSS（dna）、囊泡/外泌体（vesicle）、小分子点簇（molecule）；
  · 注释层：m6A / 磷酸化 / 泛素化等修饰点（mod，支持 host 宿主自动吸附）、文字标注（label）；
  · 路由与避障：A* 网格避障圆角折线、多入边端口分流、转运弧线自动避碰、多候选位边标签避让。

AI 只声明构图意图与区室/相对位置 `at=[u, v]`（或语义带 `region` + 宿主 `host`），
像素尺寸、碰撞避让与路由全由工具确定性计算。
"""
from __future__ import annotations

import heapq
import json
import math
from pathlib import Path

from .svg import FONT_STACK, _esc, text_advance_em

PALETTE = {
    "sand": "#F6F4D7",
    "blush": "#EAD1D0",
    "blue": "#A9B9E6",
    "clay": "#DACBC5",
    "cyan": "#8ED3EC",
    "violet": "#B899CA",
}
_INK = "#2E3A45"
_AXIS = "#7A8894"
_PAPER = "#FFFFFF"
_AMBER = "#E8B23A"
_M6A = "#4C7FD1"
_INHIBIT = "#B4433E"
_PHOSPHO = "#325886"
_MUTED = "#5B6B79"


def _soften(hex_col: str, f: float = 0.78) -> str:
    h = str(hex_col).lstrip("#")
    if len(h) != 6:
        return "#F8F9FA"
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    f = max(0.0, min(0.96, f))
    return "#%02X%02X%02X" % (
        round(r + (255 - r) * f),
        round(g + (255 - g) * f),
        round(b + (255 - b) * f),
    )

BANDS = {
    "extracellular": (0.04, 0.16),
    "membrane": (0.20, 0.28),
    "cytosol": (0.33, 0.78),
    "nucleus": (0.62, 0.90),
    "basal": (0.85, 0.96),
}

GLYPHS = (
    "panel", "membrane", "organelle", "mito",
    "protein", "receptor", "complex", "mrna", "dna", "vesicle",
    "mod", "molecule", "label",
)
GLYPH_DESC = {
    "membrane": "磷脂双层膜（横跨区室，background 层）",
    "organelle": "细胞器 / 细胞核虚线双层轮廓（background 层）",
    "mito": "线粒体双层膜与内膜嵴（background 层）",
    "protein": "蛋白胶囊（自动按字宽扩展；variant=receptor 带跨膜脚）",
    "receptor": "跨膜双亚基受体（胞外配体槽 + 跨膜柱 + 胞内域）",
    "complex": "多亚基蛋白复合物（双层叠合胶囊）",
    "mrna": "波浪线 mRNA",
    "dna": "DNA 双链与转录起始位点（TSS）",
    "vesicle": "囊泡 / 外泌体（双圈膜与内含颗粒）",
    "mod": "修饰点（m6A / P / Ub，支持 host 宿主吸附）",
    "molecule": "小分子 / 代谢物点簇",
    "label": "文字标注",
}

_BG_GLYPHS = frozenset({"membrane", "organelle", "mito"})
_INSIDE_TEXT_GLYPHS = frozenset({"protein", "receptor", "complex"})
_ATTACH_GLYPHS = frozenset({"mod"})

RELATIONS = (
    "activate", "inhibit", "indirect", "transport",
    "bind", "phospho", "degrade",
)
RELATION_DESC = {
    "activate": "激活 / 促进（实线箭头）",
    "inhibit": "抑制（红色 T 形横杠）",
    "indirect": "间接 / 假设（虚线箭头）",
    "transport": "转运 / 跨区室弧线",
    "bind": "结合 / 相互作用（双向箭头）",
    "phospho": "磷酸化 / 修饰（箭头 + 修饰圆点）",
    "degrade": "降解 / 清除（叉号）",
}

_SIZE = {
    "membrane": (380, 22),
    "organelle": (190, 136),
    "mito": (148, 68),
    "protein": (108, 30),
    "receptor": (104, 44),
    "complex": (124, 34),
    "mrna": (156, 20),
    "dna": (166, 26),
    "vesicle": (56, 56),
    "mod": (13, 13),
    "molecule": (42, 24),
    "label": (100, 18),
}

SPEC_GUIDE = (
    "pathway 模式规格：panels=[{id,title,tone}]（tone ∈ sand/blush/blue/clay/cyan/violet）；"
    "elements=[{id,kind,label?,tone?,panel,at?:[u,v],region?,host?,site?,variant?}]"
    "（kind ∈ membrane/organelle/mito/protein/receptor/complex/mrna/dna/vesicle/mod/molecule/label；"
    "region ∈ extracellular/membrane/cytosol/nucleus/basal；mod 可填 host 吸附到宿主）；"
    "relations=[{from,to,kind,label?,bend?}]"
    "（kind ∈ activate/inhibit/indirect/transport/bind/phospho/degrade）。"
)


class PathwayError(ValueError):
    """pathway 规格不合法。"""


class _C:
    def __init__(self, w: float, h: float):
        self.w, self.h = w, h
        self.body: list[str] = []
        self.texts: list[dict] = []
        self.marks: list[list[float]] = []

    def _a(self, s: str) -> None:
        self.body.append(s)

    def rect(self, x, y, w, h, fill="none", stroke="", sw=0.8,
             rx=0, dash="", cls="", mark=False):
        if mark:
            self.marks.append([x, y, x + w, y + h])
        sa = f' stroke="{stroke}" stroke-width="{sw:.2f}"' if stroke else ""
        da = f' stroke-dasharray="{dash}"' if dash else ""
        ra = f' rx="{rx:.1f}"' if rx else ""
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" '
                f'height="{max(h, 0):.1f}" fill="{fill}"{sa}{da}{ra}{ca}/>')

    def ellipse(self, cx, cy, rx, ry, fill="none", stroke="", sw=0.8,
                dash="", cls=""):
        sa = f' stroke="{stroke}" stroke-width="{sw:.2f}"' if stroke else ""
        da = f' stroke-dasharray="{dash}"' if dash else ""
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" '
                f'ry="{ry:.1f}" fill="{fill}"{sa}{da}{ca}/>')

    def circle(self, cx, cy, r, fill, stroke="", sw=0.8, cls="", mark=False):
        if mark:
            self.marks.append([cx - r, cy - r, cx + r, cy + r])
        sa = f' stroke="{stroke}" stroke-width="{sw:.2f}"' if stroke else ""
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
                f'fill="{fill}"{sa}{ca}/>')

    def line(self, x1, y1, x2, y2, stroke, sw=1.0, dash="", cls=""):
        da = f' stroke-dasharray="{dash}"' if dash else ""
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" '
                f'y2="{y2:.1f}" stroke="{stroke}" stroke-width="{sw:.2f}"{da}{ca}/>')

    def poly(self, pts, fill="none", stroke="", sw=1.0, dash="",
             closed=False, cls="", mark=False):
        tag = "polygon" if closed else "polyline"
        if mark and pts:
            xs = [q[0] for q in pts]
            ys = [q[1] for q in pts]
            self.marks.append([min(xs), min(ys), max(xs), max(ys)])
        p = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        sa = f' stroke="{stroke}" stroke-width="{sw:.2f}"' if stroke else ""
        da = f' stroke-dasharray="{dash}"' if dash else ""
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<{tag} points="{p}" fill="{fill}"{sa}{da}{ca}/>')

    def path(self, d: str, stroke, sw=1.0, dash="", fill="none", cls=""):
        da = f' stroke-dasharray="{dash}"' if dash else ""
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<path d="{d}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="{sw:.2f}"{da}{ca}/>')

    def text(self, tid, x, y, s, size=10, anchor="middle", fill=_INK,
             box=None, cls=""):
        bw = max(10.0, text_advance_em(str(s)) * size)
        if anchor == "middle":
            bx0 = x - bw / 2
        elif anchor == "end":
            bx0 = x - bw
        else:
            bx0 = x
        bb = box or [bx0, y - size * 0.9, bx0 + bw, y + size * 0.3]
        self.texts.append({"id": tid, "text": str(s), "box": list(bb),
                           "size": size, "anchor": anchor})
        ca = f' class="{cls}"' if cls else ""
        self._a(f'<text id="{tid}" x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" '
                f'text-anchor="{anchor}" fill="{fill}"{ca}>{_esc(str(s))}</text>')

    def to_svg(self, title: str) -> str:
        head = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
            f'width="{self.w:.0f}px" height="{self.h:.0f}px" '
            f'viewBox="0 0 {self.w:.0f} {self.h:.0f}" role="img" '
            f'aria-labelledby="aid-title aid-desc">\n'
            f'<title id="aid-title">{_esc(title)}</title>\n'
            f'<desc id="aid-desc">AI 机制图独立科研通路后端</desc>\n'
            f'<style>text {{ font-family: {FONT_STACK}; }}</style>\n'
            f'<g id="pathway" font-family="{_esc(FONT_STACK)}">\n'
        )
        return head + "\n".join(self.body) + "\n</g>\n</svg>\n"


# ── 纯标准库几何原语 ─────────────────────────────────────────────────

def _rect_hit(a, b, pad: float = 0.0) -> bool:
    return (min(a[2] + pad, b[2] + pad) > max(a[0] - pad, b[0] - pad)
            and min(a[3] + pad, b[3] + pad) > max(a[1] - pad, b[1] - pad))


def _cross(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _seg_inter(p, q, r, s) -> bool:
    d1, d2 = _cross(p, q, r), _cross(p, q, s)
    d3, d4 = _cross(r, s, p), _cross(r, s, q)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True
    eps = 1e-9
    for a, b, c in ((r, p, q), (s, p, q), (p, r, s), (q, r, s)):
        if (abs(_cross(a, b, c)) < eps
                and min(a[0], b[0]) - eps <= c[0] <= max(a[0], b[0]) + eps
                and min(a[1], b[1]) - eps <= c[1] <= max(a[1], b[1]) + eps):
            return True
    return False


def _seg_rect(p, q, rect, pad: float = 0.0) -> bool:
    x0, y0, x1, y1 = rect
    r = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    if (r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]) or \
       (r[0] <= q[0] <= r[2] and r[1] <= q[1] <= r[3]):
        return True
    cs = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
    return any(_seg_inter(p, q, cs[i], cs[(i + 1) % 4]) for i in range(4))


# ── 校验与自适应布局 ─────────────────────────────────────────────────

def validate(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise PathwayError("规格必须是一个对象。")
    panels = spec.get("panels")
    if not isinstance(panels, list) or not panels:
        raise PathwayError("panels 不能为空：至少要一个区室面板。")
    pids = set()
    for i, p in enumerate(panels):
        if not isinstance(p, dict) or not str(p.get("id") or "").strip():
            raise PathwayError(f"panels[{i}] 缺 id。")
        pids.add(str(p["id"]))
    elems = spec.get("elements")
    if not isinstance(elems, list):
        raise PathwayError("elements 必须是数组。")
    seen = {str(e.get("id") or "").strip() for e in elems if isinstance(e, dict)}
    seen_dup = set()
    for i, e in enumerate(elems):
        if not isinstance(e, dict):
            raise PathwayError(f"elements[{i}] 不是对象。")
        eid = str(e.get("id") or "").strip()
        if not eid or eid in seen_dup:
            raise PathwayError(f"elements[{i}] 的 id 缺失或重复：`{eid}`。")
        seen_dup.add(eid)
        kind = str(e.get("kind") or "")
        if kind not in GLYPHS or kind == "panel":
            raise PathwayError(
                f"元素 {eid} 的 kind=`{kind}` 不支持（支持："
                f"{'、'.join(k for k in GLYPHS if k != 'panel')}）。")
        if str(e.get("panel")) not in pids:
            raise PathwayError(f"元素 {eid} 指向不存在的面板 {e.get('panel')}。")
        reg = e.get("region")
        if reg and str(reg) not in BANDS:
            raise PathwayError(
                f"元素 {eid} 的 region=`{reg}` 不支持（支持：{'、'.join(BANDS)}）。")
        host = e.get("host")
        if host and str(host) not in seen:
            raise PathwayError(f"元素 {eid} 的 host=`{host}` 指向不存在的元素。")
        at = e.get("at")
        if at is not None:
            if (not isinstance(at, list) or len(at) != 2
                    or any(not isinstance(v, (int, float)) or not 0 <= v <= 1
                           for v in at)):
                raise PathwayError(f"元素 {eid} 的 at 要给两个 0..1 的相对位置。")
        if e.get("tone") and e["tone"] not in PALETTE:
            raise PathwayError(f"元素 {eid} 的 tone=`{e['tone']}` 不在色板里。")
    rels = spec.get("relations") or []
    for i, r in enumerate(rels):
        if not isinstance(r, dict):
            raise PathwayError(f"relations[{i}] 不是对象。")
        if str(r.get("from")) not in seen_dup or str(r.get("to")) not in seen_dup:
            raise PathwayError(f"relations[{i}] 指向不存在的元素。")
        if str(r.get("kind") or "activate") not in RELATIONS:
            raise PathwayError(
                f"relations[{i}] 的 kind=`{r.get('kind')}` 不支持"
                f"（支持：{'、'.join(RELATIONS)}）。")
    return {
        "panels": panels, "elements": elems, "relations": rels,
        "legend": list(spec.get("legend") or []),
        "title": str(spec.get("title") or "机制通路示意"),
        "width_mm": float(spec.get("width_mm") or 190.0),
    }


def _elem_size(e: dict, pb: list[float]) -> tuple[float, float]:
    kind = e["kind"]
    bw, bh = _SIZE.get(kind, (100.0, 24.0))
    if kind == "membrane":
        bw = (pb[2] - pb[0]) * 0.84
    elif kind == "organelle":
        bw, bh = 190.0, 136.0
    elif kind in _INSIDE_TEXT_GLYPHS or kind == "label":
        lbl = str(e.get("label") or "")
        if lbl:
            adv = text_advance_em(lbl) * 10.5
            bw = max(bw, min(240.0, adv + 30.0))
    return float(bw), float(bh)


def _infer_band(e: dict) -> tuple[float, float]:
    reg = str(e.get("region") or "").strip()
    if reg in BANDS:
        return BANDS[reg]
    kind = str(e.get("kind") or "")
    lbl = str(e.get("label") or "").lower()
    if kind in ("membrane", "receptor"):
        return BANDS["membrane"]
    if kind in ("mito", "vesicle"):
        return (0.68, 0.86)
    if kind == "dna":
        return (0.44, 0.62)
    if kind == "mrna":
        return (0.58, 0.72)
    if any(k in lbl for k in ("胞外", "配体", "extracellular", "ligand")):
        return BANDS["extracellular"]
    if any(k in lbl for k in ("核", "启动子", "转录", "nucleus", "promoter")):
        return BANDS["nucleus"]
    return BANDS["cytosol"]


def _auto_assign_positions(v: dict) -> dict[str, list[float]]:
    """对缺省 `at` 的前景/背景元素按区室拓扑与生物区带自动分配 `[u, v]` 坐标。"""
    elems = v["elements"]
    rels = v["relations"]
    panel_idx = {str(p["id"]): idx for idx, p in enumerate(v["panels"])}
    by_id = {str(e["id"]): e for e in elems}
    auto_at: dict[str, list[float]] = {}

    for p in v["panels"]:
        pid = str(p["id"])
        p_idx = panel_idx[pid]
        p_elems = [e for e in elems if str(e["panel"]) == pid
                   and not (e["kind"] in _ATTACH_GLYPHS and e.get("host"))]
        if not p_elems:
            continue
        p_ids = [str(e["id"]) for e in p_elems]
        p_set = set(p_ids)
        adj: dict[str, list[str]] = {eid: [] for eid in p_ids}
        indeg: dict[str, int] = {eid: 0 for eid in p_ids}
        ext_in = {eid: 0 for eid in p_ids}
        ext_out = {eid: 0 for eid in p_ids}
        for r in rels:
            f, t = str(r["from"]), str(r["to"])
            if f in p_set and t in p_set and f != t:
                adj[f].append(t)
                indeg[t] += 1
            elif f in by_id and t in by_id:
                fi = panel_idx.get(str(by_id[f]["panel"]), 0)
                ti = panel_idx.get(str(by_id[t]["panel"]), 0)
                if t in p_set and fi < p_idx:
                    ext_in[t] += 1
                if f in p_set and ti > p_idx:
                    ext_out[f] += 1

        # Kahn 最长层序，遇环按声明顺序打断
        rank: dict[str, int] = {eid: (0 if ext_in[eid] else 0) for eid in p_ids}
        rem = dict(indeg)
        visited: set[str] = set()
        queue = [eid for eid in p_ids if rem[eid] == 0]
        while len(visited) < len(p_ids):
            if not queue:
                cand = next(eid for eid in p_ids if eid not in visited)
                queue.append(cand)
            u_id = queue.pop(0)
            if u_id in visited:
                continue
            visited.add(u_id)
            for w_id in adj[u_id]:
                rank[w_id] = max(rank[w_id], rank[u_id] + 1)
                rem[w_id] -= 1
                if rem[w_id] <= 0 and w_id not in visited:
                    queue.append(w_id)

        max_r = max(rank.values()) if rank else 0
        layers: dict[int, list[str]] = {}
        for eid in p_ids:
            layers.setdefault(rank[eid], []).append(eid)

        for rk, eids_in_r in layers.items():
            if max_r == 0:
                u_val = 0.50
                if ext_in.get(eids_in_r[0], 0) and not ext_out.get(eids_in_r[0], 0):
                    u_val = 0.48
            else:
                u_val = 0.20 + 0.60 * (rk / max_r)
            m = len(eids_in_r)
            for slot, eid in enumerate(eids_in_r):
                el = by_id[eid]
                if el.get("at") is not None:
                    continue
                if el["kind"] == "membrane":
                    auto_at[eid] = [0.50, 0.22]
                    continue
                b0, b1 = _infer_band(el)
                if el.get("region") in BANDS:
                    vv = 0.50 if m == 1 else (0.2 + 0.6 * slot / max(1, m - 1))
                else:
                    vv = b0 + (b1 - b0) * (0.45 if m == 1 else (0.18 + 0.64 * slot / max(1, m - 1)))
                uu = u_val
                if m > 1 and max_r == 0:
                    uu = 0.28 + 0.44 * (slot / max(1, m - 1))
                auto_at[eid] = [round(max(0.14, min(0.86, uu)), 3),
                                round(max(0.10, min(0.88, vv)), 3)]
    return auto_at


def _anchor_mod(e: dict, boxes: dict[str, list[float]], pb: list[float]) -> list[float] | None:
    host = str(e.get("host") or "").strip()
    if e["kind"] not in _ATTACH_GLYPHS or not host or host not in boxes:
        return None
    w, h = _elem_size(e, pb)
    hb = boxes[host]
    site = float(e.get("site") if e.get("site") is not None else 0.5)
    site = max(0.08, min(0.92, site))
    cx = hb[0] + site * (hb[2] - hb[0])
    cy = (hb[1] - 10.0) if hb[1] > pb[1] + 50.0 else (hb[3] + 10.0)
    return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]


def layout(spec: dict) -> dict:
    v = validate(spec)
    n_p = len(v["panels"])
    n_fg = sum(1 for e in v["elements"]
               if e["kind"] not in _BG_GLYPHS and e["kind"] not in _ATTACH_GLYPHS)
    W = round(min(1140.0, max(760.0, 480.0 + n_p * 200.0 + max(0, n_fg - 3) * 32.0)))
    title_h = 44.0
    gap = 16.0
    header_h = 36.0
    avail_w = W - gap * (n_p + 1)

    # 按每块面板内有效元素数量按权分配宽度，避免孤立单图元面板空旷浪费
    raw_weights = []
    for p in v["panels"]:
        pid = str(p["id"])
        cnt = sum(1 for e in v["elements"]
                  if str(e["panel"]) == pid and e["kind"] not in _ATTACH_GLYPHS)
        wt = float(p.get("weight") or max(1.0, max(1, cnt) ** 0.58))
        raw_weights.append(wt)
    min_pw = min(240.0, avail_w / max(1, n_p))
    extra_w = max(0.0, avail_w - min_pw * n_p)
    w_sum = sum(raw_weights) or 1.0

    ref_ph = 440.0
    panel_box: dict[str, list[float]] = {}
    cur_x = gap
    for k, p in enumerate(v["panels"]):
        pw = min_pw + extra_w * (raw_weights[k] / w_sum)
        py = title_h + gap
        panel_box[str(p["id"])] = [cur_x, py, cur_x + pw, py + ref_ph]
        cur_x += pw + gap

    auto_at = _auto_assign_positions(v)
    main_elems = [e for e in v["elements"]
                  if not (e["kind"] in _ATTACH_GLYPHS and e.get("host"))]
    attach_elems = [e for e in v["elements"]
                    if e["kind"] in _ATTACH_GLYPHS and e.get("host")]

    boxes: dict[str, list[float]] = {}
    placed: list[list[float]] = []

    for e in main_elems:
        eid = str(e["id"])
        kind = e["kind"]
        pb = panel_box[str(e["panel"])]
        w, h = _elem_size(e, pb)
        at = e.get("at") or auto_at.get(eid) or [0.5, 0.5]
        u, vv = float(at[0]), float(at[1])
        reg = str(e.get("region") or "").strip()
        if reg in BANDS:
            b0, b1 = BANDS[reg]
            vv_eff = b0 + vv * (b1 - b0)
        else:
            vv_eff = vv
        cx = pb[0] + max(w / 2 + 12.0, 24.0) + u * max(40.0, (pb[2] - pb[0]) - 2 * max(w / 2 + 12.0, 24.0))
        cy = pb[1] + header_h + 24.0 + vv_eff * (ref_ph - header_h - 48.0)
        if kind == "membrane":
            cx = (pb[0] + pb[2]) / 2
        b = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
        if kind not in _BG_GLYPHS:
            for _ in range(8):
                hit = next((o for o in placed if _rect_hit(b, o, pad=6.0)), None)
                if hit is None:
                    break
                shift_dn = hit[3] - b[1] + 12.0
                if b[3] + shift_dn <= pb[3] - 14.0:
                    b = [b[0], b[1] + shift_dn, b[2], b[3] + shift_dn]
                else:
                    shift_up = b[3] - hit[1] + 12.0
                    if b[1] - shift_up >= pb[1] + header_h + 12.0:
                        b = [b[0], b[1] - shift_up, b[2], b[3] - shift_up]
                    else:
                        b = [b[0], b[1] + shift_dn, b[2], b[3] + shift_dn]

        b = [max(pb[0] + 6, b[0]), max(pb[1] + header_h + 8, b[1]),
             min(pb[2] - 6, b[2]), min(pb[3] - 8, b[3])]
        boxes[eid] = b
        if kind not in _BG_GLYPHS:
            placed.append(b)

    # 先按 host 暂算高度范围，便于整体紧凑裁切与垂直居中
    for e in attach_elems:
        mb = _anchor_mod(e, boxes, panel_box[str(e["panel"])])
        if mb is not None:
            boxes[str(e["id"])] = mb

    all_b = list(boxes.values())
    if all_b:
        y_min = min(b[1] for b in all_b) - 14.0
        y_max = max(b[3] for b in all_b) + 18.0
        inner_h = max(170.0, y_max - y_min + 28.0)
        ph = round(min(480.0, header_h + inner_h))
        content_mid = (y_min + y_max) / 2.0
        target_mid = (title_h + gap) + header_h + (ph - header_h) / 2.0
        dy = target_mid - content_mid
    else:
        ph = 260.0
        dy = 0.0

    for pid, pb in panel_box.items():
        pb[3] = pb[1] + ph

    for e in main_elems:
        eid = str(e["id"])
        pb = panel_box[str(e["panel"])]
        b = boxes[eid]
        w, h = b[2] - b[0], b[3] - b[1]
        ny0 = max(pb[1] + header_h + 10.0, min(pb[3] - 16.0 - h, b[1] + dy))
        boxes[eid] = [b[0], ny0, b[0] + w, ny0 + h]

    # 位移落定后重新贴附修饰点，保证始终紧贴宿主边缘
    for e in attach_elems:
        eid = str(e["id"])
        pb = panel_box[str(e["panel"])]
        mb = _anchor_mod(e, boxes, pb)
        if mb is not None:
            boxes[eid] = [max(pb[0] + 6, mb[0]), max(pb[1] + header_h + 4, mb[1]),
                          min(pb[2] - 6, mb[2]), min(pb[3] - 6, mb[3])]
        else:
            boxes[eid] = [pb[0] + 20, pb[1] + header_h + 20,
                          pb[0] + 33, pb[1] + header_h + 33]

    legend_h = 40.0 if v.get("legend") else 0.0
    H = round(title_h + gap * 2 + ph + legend_h)
    return {
        "W": W, "H": H, "title_h": title_h, "gap": gap,
        "header_h": header_h, "legend_h": legend_h,
        "panel_box": panel_box, "boxes": boxes, "validated": v,
    }


# ── 图元绘制（严格对齐 svgq marks 保真纪律）───────────────────────────

def _draw_panel(c: _C, p: dict, b: list[float], header_h: float = 36.0) -> None:
    raw_tone = PALETTE.get(str(p.get("tone") or "sand"), PALETTE["sand"])
    fill_body = _soften(raw_tone, 0.78)
    fill_head = _soften(raw_tone, 0.60)
    fill_badge = _soften(raw_tone, 0.42)
    border_col = _soften(raw_tone, 0.18)
    bw = b[2] - b[0]
    bh = b[3] - b[1]
    c.rect(b[0], b[1], bw, bh, fill=fill_body,
           stroke=border_col, sw=1.1, rx=10, cls="panel")
    c.rect(b[0] + 1, b[1] + 1, max(0.0, bw - 2), header_h - 2,
           fill=fill_head, stroke="", rx=9, cls="panel-head")
    c.line(b[0] + 1, b[1] + header_h, b[2] - 1, b[1] + header_h,
           border_col, 0.8)
    c.rect(b[0] + 12, b[1] + 7, 24, 22, fill=fill_badge,
           stroke=border_col, sw=0.8, rx=6, cls="panel-badge")
    c.text(f"pn-{p['id']}", b[0] + 24, b[1] + 22.5, str(p["id"]), size=12.5,
           anchor="middle", box=[b[0] + 10, b[1] + 4, b[0] + 38, b[1] + 31])
    c.text(f"pt-{p['id']}", b[0] + 44, b[1] + 22.5,
           str(p.get("title") or ""), size=12.5, anchor="start",
           box=[b[0] + 41, b[1] + 4, min(b[2] - 8, b[0] + 320), b[1] + 31])


def _draw_implicit_membrane(c: _C, x0: float, x1: float, cy: float) -> None:
    """当面板有跨膜受体/membrane区带且无显式膜图元时，补一条淡色磷脂双层膜带。"""
    n = max(12, int((x1 - x0) / 14))
    y_top, y_bot = cy - 7.0, cy + 7.0
    c.rect(x0, y_top, x1 - x0, 14.0, fill="#EDF3FA", stroke="", cls="bg-membrane")
    for row_y, tail_d in ((y_top, 5.5), (y_bot, -5.5)):
        for i in range(n):
            xx = x0 + (i + 0.5) * (x1 - x0) / n
            c.line(xx - 1.1, row_y, xx - 1.1, row_y + tail_d, "#A3B4C6", 0.7)
            c.line(xx + 1.1, row_y, xx + 1.1, row_y + tail_d, "#A3B4C6", 0.7)
            c.circle(xx, row_y, 2.5, fill="#D5E3F2", stroke="#8EA4BC", sw=0.5)


def _draw_element(c: _C, e: dict, b: list[float], tid: str,
                  boxes: dict[str, list[float]] | None = None) -> None:
    kind, x0, y0, x1, y1 = e["kind"], *b
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    tone = PALETTE.get(str(e.get("tone") or "blue"), PALETTE["blue"])
    soft_tone = _soften(tone, 0.30)
    label = str(e.get("label") or "")

    if kind == "membrane":
        n = max(10, int((x1 - x0) / 15))
        for row, yy in enumerate((y0 + 5, y1 - 5)):
            for i in range(n):
                xx = x0 + (i + 0.5) * (x1 - x0) / n
                c.circle(xx, yy, 3.0, fill=soft_tone, stroke=_AXIS, sw=0.5)
                d = 6.0 if row == 0 else -6.0
                c.line(xx - 1.2, yy + d * 0.3, xx - 1.2, yy + d, _AXIS, 0.75)
                c.line(xx + 1.2, yy + d * 0.3, xx + 1.2, yy + d, _AXIS, 0.75)
        c.rect(x0, y0 + 8, x1 - x0, max(2.0, y1 - y0 - 16),
               fill=_PAPER, stroke="", cls="mark", mark=True)
        if label:
            c.text(tid, cx, y0 - 4, label, size=9.5,
                   box=[x0 - 10, y0 - 19, x1 + 10, y0 + 1])
    elif kind == "organelle":
        c.ellipse(cx, cy, (x1 - x0) / 2, (y1 - y0) / 2,
                  fill="#F8FAFE", stroke="#8296B8", sw=1.4, dash="7,5")
        c.ellipse(cx, cy, (x1 - x0) / 2 - 6, (y1 - y0) / 2 - 6,
                  fill="none", stroke="#9FB0CC", sw=0.8)
        if label:
            c.text(tid, cx, y0 + 18, label, size=10,
                   box=[x0 + 8, y0 + 2, x1 - 8, y0 + 25])
    elif kind == "mito":
        rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
        c.ellipse(cx, cy, rx, ry, fill="#FCEFEF", stroke="#BA7278", sw=1.4)
        c.ellipse(cx, cy, max(rx - 4.5, 8), max(ry - 4.5, 6),
                  fill="#FFF7F7", stroke="#C98A8F", sw=0.9)
        # 内膜折叠嵴曲线（多折嵴）
        ix0, ix1 = x0 + 12, x1 - 12
        iy_lo, iy_hi = y0 + 11, y1 - 11
        span = max(20.0, ix1 - ix0)
        cr = (
            f"M{ix0:.1f},{cy:.1f} "
            f"C{ix0 + span * 0.10:.1f},{iy_lo:.1f} {ix0 + span * 0.18:.1f},{iy_lo:.1f} {ix0 + span * 0.25:.1f},{cy + 5:.1f} "
            f"C{ix0 + span * 0.32:.1f},{iy_hi:.1f} {ix0 + span * 0.42:.1f},{iy_hi:.1f} {ix0 + span * 0.50:.1f},{cy - 4:.1f} "
            f"C{ix0 + span * 0.58:.1f},{iy_lo:.1f} {ix0 + span * 0.68:.1f},{iy_lo:.1f} {ix0 + span * 0.75:.1f},{cy + 5:.1f} "
            f"C{ix0 + span * 0.84:.1f},{iy_hi:.1f} {ix0 + span * 0.92:.1f},{iy_hi:.1f} {ix1:.1f},{cy:.1f}"
        )
        c.path(cr, "#C0767D", sw=1.5)
        if label:
            c.text(tid, cx, y1 + 12.5, label, size=9.5,
                   box=[x0 - 10, y1 - 1, x1 + 10, y1 + 18])
    elif kind == "protein":
        h = y1 - y0
        c.rect(x0, y0, x1 - x0, h, fill=soft_tone, stroke=_INK, sw=1.0,
               rx=min(h / 2, 14), cls="mark", mark=True)
        if str(e.get("variant")) == "receptor":
            c.line(cx - 10, y1, cx - 10, y1 + 14, _INK, 1.3)
            c.line(cx + 10, y1, cx + 10, y1 + 14, _INK, 1.3)
        if label:
            c.text(tid, cx, cy + 3.6, label, size=10.5,
                   box=[x0 + 3, y0 + 1, x1 - 3, y1 - 1])
    elif kind == "receptor":
        h = y1 - y0
        cap_h = min(27.0, h * 0.62)
        c.line(cx - 10, y0, cx - 15, y0 - 8, _INK, 1.4)
        c.line(cx + 10, y0, cx + 15, y0 - 8, _INK, 1.4)
        c.rect(cx - 10, y0 + cap_h - 1, 5.0, max(6.0, h - cap_h - 1),
               fill=soft_tone, stroke=_INK, sw=0.85, rx=2.0)
        c.rect(cx + 5, y0 + cap_h - 1, 5.0, max(6.0, h - cap_h - 1),
               fill=soft_tone, stroke=_INK, sw=0.85, rx=2.0)
        c.rect(x0, y0, x1 - x0, cap_h, fill=soft_tone, stroke=_INK, sw=1.0,
               rx=min(cap_h / 2, 13), cls="mark", mark=True)
        c.circle(cx - 7.5, y1 - 2.0, 2.8, fill=soft_tone, stroke=_INK, sw=0.8)
        c.circle(cx + 7.5, y1 - 2.0, 2.8, fill=soft_tone, stroke=_INK, sw=0.8)
        if label:
            c.text(tid, cx, y0 + cap_h / 2 + 3.6, label, size=10.5,
                   box=[x0 + 3, y0 + 1, x1 - 3, y0 + cap_h - 1])
    elif kind == "complex":
        h = y1 - y0
        c.rect(x0 + 5, y0 - 4, max(12.0, x1 - x0 - 10), h - 4,
               fill=_soften(tone, 0.72), stroke=_AXIS, sw=0.9, rx=min(h / 2, 13))
        c.rect(x0, y0 + 2, x1 - x0, h - 4, fill=soft_tone, stroke=_INK,
               sw=1.0, rx=min(h / 2, 14), cls="mark", mark=True)
        if label:
            c.text(tid, cx, y0 + 2 + (h - 4) / 2 + 3.6, label, size=10.5,
                   box=[x0 + 3, y0 + 3, x1 - 3, y1 - 3])
    elif kind == "mrna":
        pts = [(x0 + (x1 - x0) * i / 36,
                cy + 4.2 * math.sin(i * math.pi / 6)) for i in range(37)]
        c.poly(pts, stroke=_INK, sw=1.7, closed=False)
        c.rect(x0, y0, x1 - x0, y1 - y0, fill="none", stroke="", cls="mark",
               mark=True)
        if label:
            c.text(tid, cx, y1 + 12.5, label, size=9.5,
                   box=[x0 - 14, y1 - 1, x1 + 14, y1 + 19])
    elif kind == "dna":
        pts1 = [(x0 + (x1 - x0) * i / 32,
                 cy + 5.2 * math.sin(i * math.pi / 5)) for i in range(33)]
        pts2 = [(x0 + (x1 - x0) * i / 32,
                 cy + 5.2 * math.sin(i * math.pi / 5 + math.pi)) for i in range(33)]
        c.poly(pts1, stroke=_INK, sw=1.55, closed=False)
        c.poly(pts2, stroke="#4C7FD1", sw=1.45, closed=False)
        for i in range(2, 32, 4):
            c.line(pts1[i][0], pts1[i][1], pts2[i][0], pts2[i][1], "#8A99A8", 0.75)
        # 转录起始位点折角箭头（TSS）
        tss_x, tss_y = x0 + 18, y0 - 9
        c.line(tss_x, cy - 5, tss_x, tss_y, _INK, 1.2)
        c.line(tss_x, tss_y, tss_x + 22, tss_y, _INK, 1.2)
        c.poly([(tss_x + 25, tss_y), (tss_x + 19, tss_y - 3), (tss_x + 19, tss_y + 3)],
               fill=_INK, closed=True)
        c.rect(x0, y0, x1 - x0, y1 - y0, fill="none", stroke="", cls="mark", mark=True)
        if label:
            c.text(tid, cx, y1 + 12.5, label, size=9.5,
                   box=[x0 - 14, y1 - 1, x1 + 14, y1 + 19])
    elif kind == "vesicle":
        r = min(x1 - x0, y1 - y0) / 2
        c.ellipse(cx, cy, r, r, fill=soft_tone, stroke=_INK, sw=1.0)
        c.ellipse(cx, cy, max(r - 4.5, 4), max(r - 4.5, 4),
                  fill=_PAPER, stroke=_AXIS, sw=0.8, dash="3,2")
        for dx, dy in ((-6, -4), (5, -3), (0, 5)):
            c.circle(cx + dx, cy + dy, 2.3, fill=soft_tone, stroke=_INK, sw=0.5)
        c.rect(x0, y0, x1 - x0, y1 - y0, fill="none", stroke="", cls="mark", mark=True)
        if label:
            c.text(tid, cx, y1 + 13, label, size=9.5,
                   box=[x0 - 24, y1 - 1, x1 + 24, y1 + 19])
    elif kind == "mod":
        col = _M6A if "m6A" in label else _AMBER
        host = str(e.get("host") or "").strip()
        if host and boxes and host in boxes:
            hb = boxes[host]
            hx = max(hb[0] + 4, min(hb[2] - 4, cx))
            hy = hb[1] if cy < (hb[1] + hb[3]) / 2 else hb[3]
            c.line(cx, cy, hx, hy, _INK, 1.1)
        c.circle(cx, cy, 6.2, fill=col, stroke=_INK, sw=0.75, cls="mark", mark=True)
        if label:
            c.text(tid, cx + 10, cy + 3.2, label, size=9.5, anchor="start",
                   box=[cx + 7, cy - 11, cx + 78, cy + 9])
    elif kind == "molecule":
        for i in range(7):
            a = i * 2 * math.pi / 7
            c.circle(cx + 11 * math.cos(a), cy + 7.5 * math.sin(a), 3.0,
                     fill=soft_tone, stroke=_AXIS, sw=0.55)
        c.rect(x0, y0, x1 - x0, y1 - y0, fill="none", stroke="", cls="mark", mark=True)
        if label:
            c.text(tid, cx, y1 + 12, label, size=9.5,
                   box=[x0 - 20, y1 - 1, x1 + 20, y1 + 20])
    elif kind == "label":
        c.text(tid, cx, cy + 3.2, label, size=10.5,
               box=[x0 - 4, y0 - 2, x1 + 4, y1 + 2])


# ── A* 网格避障连线 + 多入边分流 + 边标签避让 ────────────────────────

_GRID = 14.0
_DIRS = ((1, 0), (0, 1), (-1, 0), (0, -1))


def _edge_anchor(b: list[float], toward: list[float]) -> tuple[tuple[float, float], str]:
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    tx, ty = (toward[0] + toward[2]) / 2, (toward[1] + toward[3]) / 2
    dx, dy = tx - cx, ty - cy
    if abs(dx) > 1.15 * abs(dy):
        return ((b[2] + 3 if dx > 0 else b[0] - 3, cy), "h")
    return ((cx, b[3] + 3 if dy > 0 else b[1] - 3), "v")


def _astar(p0: tuple[float, float], p1: tuple[float, float],
           blocked: list[list[float]], bounds: list[float]):
    x0, y0, x1, y1 = bounds
    sx, sy = round((p0[0] - x0) / _GRID), round((p0[1] - y0) / _GRID)
    tx, ty = round((p1[0] - x0) / _GRID), round((p1[1] - y0) / _GRID)
    nx, ny = int((x1 - x0) / _GRID) + 1, int((y1 - y0) / _GRID) + 1
    forced = {(sx + a, sy + b) for a in (-1, 0, 1) for b in (-1, 0, 1)}
    forced |= {(tx + a, ty + b) for a in (-1, 0, 1) for b in (-1, 0, 1)}
    vx, vy = p1[0] - p0[0], p1[1] - p0[1]
    linelen = math.hypot(vx, vy) or 1.0

    def off_line(px, py):
        return abs(vx * (py - p0[1]) - vy * (px - p0[0])) / linelen

    def free(i, j):
        if not (0 <= i < nx and 0 <= j < ny):
            return False
        if (i, j) in forced:
            return True
        px, py = x0 + i * _GRID, y0 + j * _GRID
        cell = [px - _GRID / 2, py - _GRID / 2, px + _GRID / 2, py + _GRID / 2]
        return not any(min(cell[2], r[2]) > max(cell[0], r[0])
                       and min(cell[3], r[3]) > max(cell[1], r[1])
                       for r in blocked)

    start, goal = (sx, sy), (tx, ty)
    heap = [(0.0, 0.0, start, -1)]
    best = {(start, -1): 0.0}
    parent = {}
    iters = 0
    while heap and iters < 6000:
        iters += 1
        _f, g, (i, j), d = heapq.heappop(heap)
        if (i, j) == goal:
            path, cur = [(i, j)], ((i, j), d)
            while cur in parent:
                cur = parent[cur]
                path.append(cur[0])
            path.reverse()
            return [(x0 + a * _GRID, y0 + b * _GRID) for a, b in path]
        if g > best.get(((i, j), d), 1e18):
            continue
        for nd, (di, dj) in enumerate(_DIRS):
            ni, nj = i + di, j + dj
            if not free(ni, nj) and (ni, nj) != goal:
                continue
            ng = (g + 1.0 + (0.0 if nd == d else 1.8)
                  + 0.08 * off_line(x0 + ni * _GRID, y0 + nj * _GRID) / _GRID)
            key = ((ni, nj), nd)
            if ng < best.get(key, 1e18):
                best[key] = ng
                parent[key] = ((i, j), d)
                heapq.heappush(heap, (ng + abs(ni - tx) + abs(nj - ty),
                                      ng, (ni, nj), nd))
    return None


def _pull(pts: list[tuple[float, float]], blocked: list[list[float]]):
    if len(pts) <= 2:
        return pts
    out, i = [pts[0]], 0
    while i < len(pts) - 1:
        j = len(pts) - 1
        while j > i + 1:
            if not any(_seg_rect(pts[i], pts[j], r, pad=2.0) for r in blocked):
                break
            j -= 1
        out.append(pts[j])
        i = j
    return out


def _round_path(pts: list[tuple[float, float]], r: float = 9.0) -> str:
    if len(pts) == 2:
        return f"M{pts[0][0]:.1f},{pts[0][1]:.1f} L{pts[1][0]:.1f},{pts[1][1]:.1f}"
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for k in range(1, len(pts) - 1):
        p, q, n = pts[k - 1], pts[k], pts[k + 1]

        def unit(a, b):
            dx, dy = b[0] - a[0], b[1] - a[1]
            m = math.hypot(dx, dy) or 1.0
            return dx / m, dy / m

        u1, u2 = unit(p, q), unit(q, n)
        rr = min(r, math.dist(p, q) / 2.2, math.dist(q, n) / 2.2)
        a = (q[0] - rr * u1[0], q[1] - rr * u1[1])
        b = (q[0] + rr * u2[0], q[1] + rr * u2[1])
        d += f" L{a[0]:.1f},{a[1]:.1f} Q{q[0]:.1f},{q[1]:.1f} {b[0]:.1f},{b[1]:.1f}"
    e = pts[-1]
    return d + f" L{e[0]:.1f},{e[1]:.1f}"


def _curve_pts(p0, ctrl, p1, n: int = 12):
    return [(
        (1 - k / n) ** 2 * p0[0] + 2 * (1 - k / n) * (k / n) * ctrl[0] + (k / n) ** 2 * p1[0],
        (1 - k / n) ** 2 * p0[1] + 2 * (1 - k / n) * (k / n) * ctrl[1] + (k / n) ** 2 * p1[1],
    ) for k in range(n + 1)]


def _arrow(c: _C, tip, prev, color) -> None:
    dx, dy = tip[0] - prev[0], tip[1] - prev[1]
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    c.poly([tip, (tip[0] - 8.5 * ux + 3.6 * px, tip[1] - 8.5 * uy + 3.6 * py),
            (tip[0] - 8.5 * ux - 3.6 * px, tip[1] - 8.5 * uy - 3.6 * py)],
           fill=color, closed=True)


def _draw_end_marker(c: _C, kind: str, tip, prev, src, nxt, color) -> None:
    if kind == "inhibit":
        dx, dy = tip[0] - prev[0], tip[1] - prev[1]
        n = math.hypot(dx, dy) or 1.0
        px, py = -dy / n, dx / n
        c.line(tip[0] + 7 * px, tip[1] + 7 * py,
               tip[0] - 7 * px, tip[1] - 7 * py, color, 2.2)
        return
    if kind == "degrade":
        dx, dy = tip[0] - prev[0], tip[1] - prev[1]
        n = math.hypot(dx, dy) or 1.0
        ux, uy, px, py = dx / n, dy / n, -dy / n, dx / n
        bx, by = tip[0] - 4 * ux, tip[1] - 4 * uy
        c.line(bx - 4 * (px + ux), by - 4 * (py + uy),
               bx + 4 * (px + ux), by + 4 * (py + uy), color, 1.8)
        c.line(bx + 4 * (px - ux), by + 4 * (py - uy),
               bx - 4 * (px - ux), by - 4 * (py - uy), color, 1.8)
        return
    if kind == "bind":
        _arrow(c, tip, prev, color)
        _arrow(c, src, nxt, color)
        return
    _arrow(c, tip, prev, color)
    if kind == "phospho":
        dx, dy = tip[0] - prev[0], tip[1] - prev[1]
        n = math.hypot(dx, dy) or 1.0
        ux, uy = dx / n, dy / n
        c.circle(tip[0] - 13.5 * ux, tip[1] - 13.5 * uy, 3.4,
                 fill=_AMBER, stroke=_INK, sw=0.7)


def _place_rel_label(c: _C, tid: str, lab: str, anchor: tuple[float, float],
                     other_segs: list[tuple], avoid_rects: list[list[float]],
                     bounds: list[float]) -> list[float]:
    size = 9.5
    adv = text_advance_em(lab) * size
    tries = [
        (0, 0), (0, -14), (0, 16), (24, 0), (-24, 0),
        (0, -26), (0, 28), (36, -14), (-36, -14),
        (56, -16), (-56, -16), (36, 20), (-36, 20),
        (0, -40), (0, 40), (76, 0), (-76, 0),
    ]
    bx0, by0, bx1, by1 = bounds
    best_xy = anchor
    best_bb = [anchor[0] - adv / 2 - 7, anchor[1] - size * 1.35 + 3.2,
               anchor[0] + adv / 2 + 7, anchor[1] + size * 0.48 + 3.2]
    for dx, dy in tries:
        xx = anchor[0] + dx
        yy_base = anchor[1] + dy + 3.2
        bb = [xx - adv / 2 - 7, yy_base - size * 1.35,
              xx + adv / 2 + 7, yy_base + size * 0.48]
        if bb[0] < bx0 + 2 or bb[2] > bx1 - 2 or bb[1] < by0 + 2 or bb[3] > by1 - 2:
            continue
        if any(_seg_rect(a, b, bb, pad=1.5) for a, b in other_segs):
            continue
        if any(_rect_hit(bb, t["box"], pad=1.5) for t in c.texts):
            continue
        if any(_rect_hit(bb, r, pad=2.0) for r in avoid_rects):
            continue
        best_xy, best_bb = (xx, yy_base), bb
        break
    if best_xy == anchor:
        best_xy = (anchor[0], anchor[1] + 3.2)
    c.rect(best_bb[0], best_bb[1], best_bb[2] - best_bb[0],
           best_bb[3] - best_bb[1], fill=_PAPER, stroke="#CBD5E1",
           sw=0.7, rx=5.5, cls="frame")
    c.text(tid, best_xy[0], best_xy[1], lab, size=size, box=best_bb, cls="edge-label")
    return best_bb


def _draw_relation(c: _C, r: dict, fb: list[float], tb: list[float],
                   tid: str, in_slot: tuple[int, int],
                   obstacles: list[list[float]],
                   bounds: list[float],
                   other_segs: list[tuple]) -> dict:
    kind = str(r.get("kind") or "activate")
    p0, _ = _edge_anchor(fb, tb)
    p1, p1_side = _edge_anchor(tb, fb)

    # 同靶点多入边端口分流
    j, n_in = in_slot
    if n_in > 1:
        off = (j - (n_in - 1) / 2.0) * 18.0
        if p1_side == "h":
            p1 = (p1[0], min(max(p1[1] + off, tb[1] + 6), tb[3] - 6))
        else:
            p1 = (min(max(p1[0] + off, tb[0] + 8), tb[2] - 8), p1[1])

    color = (
        _INHIBIT if kind == "inhibit"
        else (_PHOSPHO if kind in ("phospho", "transport")
              else (_MUTED if kind == "indirect" else _INK))
    )
    dash = "5,4" if kind == "indirect" else ""

    pts: list[tuple[float, float]] = [p0, p1]
    label_anchor = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    segs: list[tuple] = [(p0, p1)]
    used_curve = False

    if kind == "transport":
        pref = float(r.get("bend")) if "bend" in r else -70.0
        dist = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        mag = min(140.0, max(45.0, dist * 0.28))
        cands = [pref, -mag, mag, -mag * 1.4, mag * 1.4]
        best_c = None
        for bend in cands:
            ctrl = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2 + bend)
            cpts = _curve_pts(p0, ctrl, p1, n=12)
            csegs = [(cpts[i], cpts[i + 1]) for i in range(len(cpts) - 1)]
            hits = sum(1 for a, b in csegs for ob in obstacles if _seg_rect(a, b, ob))
            score = (hits, 0 if bend == pref else 1, abs(bend))
            if best_c is None or score < best_c[0]:
                best_c = (score, ctrl, cpts, csegs, bend)
            if hits == 0:
                break
        _, ctrl, cpts, csegs, bend = best_c
        if best_c[0][0] == 0 or "bend" in r:
            c.path(f"M{p0[0]:.1f},{p0[1]:.1f} Q{ctrl[0]:.1f},{ctrl[1]:.1f} "
                   f"{p1[0]:.1f},{p1[1]:.1f}", color, 1.5, dash,
                   cls=f"rel rel-{kind}")
            _draw_end_marker(c, kind, p1, ctrl, p0, ctrl, color)
            pts, segs = cpts, csegs
            label_anchor = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2 + bend / 2)
            used_curve = True

    if not used_curve:
        if any(_seg_rect(p0, p1, ob) for ob in obstacles):
            raw = _astar(p0, p1, obstacles, bounds)
            if raw:
                pts = _pull([p0] + raw[1:-1] + [p1], obstacles)
        segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        c.path(_round_path(pts), color, 1.5, dash, cls=f"rel rel-{kind}")
        prev_pt = pts[-2] if len(pts) > 1 else p0
        nxt_pt = pts[1] if len(pts) > 1 else p1
        _draw_end_marker(c, kind, p1, prev_pt, p0, nxt_pt, color)
        longest = max(segs, key=lambda s: math.dist(s[0], s[1]))
        label_anchor = ((longest[0][0] + longest[1][0]) / 2,
                        (longest[0][1] + longest[1][1]) / 2)

    lab = str(r.get("label") or "")
    label_box = None
    if lab:
        label_box = _place_rel_label(c, tid, lab, label_anchor, other_segs, obstacles, bounds)
    return {
        "points": [[round(x, 2), round(y, 2)] for x, y in pts],
        "segs": segs,
        "label_box": [round(v, 2) for v in label_box] if label_box else None,
    }


def _draw_pathway_legend(c: _C, legend: list[dict], W: float, y: float) -> None:
    if not legend:
        return
    size = 9.5
    items = [x for x in legend if isinstance(x, dict) and str(x.get("label") or "").strip()]
    if not items:
        return
    widths = []
    for it in items:
        widths.append(26.0 + text_advance_em(str(it["label"])) * size + 14.0)
    total = sum(widths)
    cur = max(22.0, (W - total) / 2.0)
    cy = y + 14.0
    for idx, (it, iw) in enumerate(zip(items, widths)):
        if cur + iw > W - 16.0:
            break
        rk = str(it.get("relation") or "").strip()
        gk = str(it.get("glyph") or "").strip()
        if rk:
            col = _INHIBIT if rk == "inhibit" else (_PHOSPHO if rk in ("phospho", "transport") else (_MUTED if rk == "indirect" else _INK))
            dash = "4,3" if rk == "indirect" else ""
            c.line(cur, cy, cur + 20.0, cy, col, 1.5, dash=dash)
            _draw_end_marker(c, rk, (cur + 20.0, cy), (cur, cy), (cur, cy), (cur + 20.0, cy), col)
        elif gk == "mod":
            col = _M6A if "m6A" in str(it["label"]) else _AMBER
            c.circle(cur + 10.0, cy, 5.2, fill=col, stroke=_INK, sw=0.7)
        elif gk in ("protein", "receptor", "complex"):
            col = _soften(PALETTE.get(str(it.get("tone") or "blue"), PALETTE["blue"]), 0.30)
            c.rect(cur + 1.0, cy - 6.0, 20.0, 12.0, fill=col, stroke=_INK, sw=0.8, rx=6.0)
        elif gk == "mito":
            c.ellipse(cur + 11.0, cy, 10.0, 6.0, fill="#FCEFEF", stroke="#BA7278", sw=1.0)
        elif gk == "dna":
            c.line(cur + 1.0, cy - 2.0, cur + 20.0, cy - 2.0, _INK, 1.3)
            c.line(cur + 1.0, cy + 2.0, cur + 20.0, cy + 2.0, _M6A, 1.3)
        elif gk == "mrna":
            pts = [(cur + 1 + 19 * k / 6, cy + 2.5 * math.sin(k * math.pi / 2)) for k in range(7)]
            c.poly(pts, stroke=_INK, sw=1.3, closed=False)
        else:
            col = _soften(str(it.get("color") or "#3E6C8C"), 0.55)
            c.rect(cur + 3.0, cy - 5.5, 16.0, 11.0, fill=col, stroke=_INK, sw=0.8, rx=3.0)
        tx = cur + 25.0
        adv = text_advance_em(str(it["label"])) * size
        c.text(f"leg-{idx}", tx, cy + 3.2, str(it["label"]), size=size, anchor="start",
               box=[tx - 2, cy - size * 1.35 + 3.2, tx + adv + 6, cy + size * 0.48 + 3.2])
        cur += iw


def _assemble(spec: dict) -> dict:
    """在内存里完整计算科研通路几何、路由与清单，供出图与 diagnose/tune 共用。"""
    L = layout(spec)
    v = L["validated"]
    c = _C(L["W"], L["H"])
    c.rect(0, 0, L["W"], L["H"], fill=_PAPER, cls="paper")
    t_adv = text_advance_em(v["title"]) * 15.5
    c.text("title", L["W"] / 2, 28, v["title"], size=15.5,
           box=[max(10.0, L["W"] / 2 - t_adv / 2 - 14), 8,
                min(L["W"] - 10.0, L["W"] / 2 + t_adv / 2 + 14), 38])
    for p in v["panels"]:
        pid = str(p["id"])
        pb = L["panel_box"][pid]
        _draw_panel(c, p, pb, header_h=L.get("header_h", 36.0))
        # 细胞核面板若未显式放 organelle，补隐式核膜虚线边界强化区室语义
        has_org = any(str(e["panel"]) == pid and e["kind"] == "organelle" for e in v["elements"])
        pt_txt = str(p.get("title") or "").lower()
        is_nuc_panel = (
            pid.upper() in ("N", "NUC", "NUCLEUS")
            or (("细胞核" in pt_txt or "nucleus" in pt_txt) and "质" not in pt_txt)
        )
        if not has_org and is_nuc_panel:
            c.rect(pb[0] + 10, pb[1] + L.get("header_h", 36.0) + 8,
                   max(20.0, pb[2] - pb[0] - 20),
                   max(20.0, pb[3] - pb[1] - L.get("header_h", 36.0) - 18),
                   fill="#F6F8FD", stroke="#8EA2C8", sw=1.0, dash="7,4", rx=10, cls="bg-nucleus")
        # 若面板含跨膜受体或 membrane 区带且无显式膜图元，自动渲染淡色磷脂双层膜带
        has_mem = any(str(e["panel"]) == pid and e["kind"] == "membrane" for e in v["elements"])
        if not has_mem:
            mem_recs = [
                e for e in v["elements"]
                if str(e["panel"]) == pid and (
                    str(e.get("region") or "") == "membrane"
                    or (e["kind"] == "receptor" and L["boxes"][str(e["id"])][1] < pb[1] + (pb[3] - pb[1]) * 0.45)
                )
            ]
            if mem_recs:
                rb = L["boxes"][str(mem_recs[0]["id"])]
                cap_h = min(27.0, (rb[3] - rb[1]) * 0.62)
                mem_cy = rb[1] + cap_h + max(4.0, (rb[3] - rb[1] - cap_h) * 0.45)
                _draw_implicit_membrane(c, pb[0] + 14, pb[2] - 14, mem_cy)

    rank = {
        "organelle": 0, "mito": 0, "membrane": 0,
        "dna": 1, "mrna": 1, "vesicle": 1, "molecule": 1,
        "protein": 2, "receptor": 2, "complex": 2,
        "mod": 3, "label": 4,
    }
    elems = sorted(v["elements"], key=lambda e: rank.get(e["kind"], 2))
    for e in elems:
        _draw_element(c, e, L["boxes"][str(e["id"])], f"t-{e['id']}", boxes=L["boxes"])

    indeg: dict[str, int] = {}
    for r in v["relations"]:
        t = str(r["to"])
        indeg[t] = indeg.get(t, 0) + 1
    seen_in: dict[str, int] = {}
    leg_h = float(L.get("legend_h") or 0.0)
    bounds = [18.0, L["title_h"] + L.get("header_h", 36.0) + 14.0,
              L["W"] - 18.0, L["H"] - leg_h - 14.0]
    fg_boxes = {
        str(e["id"]): L["boxes"][str(e["id"])]
        for e in v["elements"] if e["kind"] not in _BG_GLYPHS
    }

    rel_meta: list[dict] = []
    drawn_segs: list[tuple] = []
    for k, r in enumerate(v["relations"]):
        fid, tid_e = str(r["from"]), str(r["to"])
        j = seen_in.get(tid_e, 0)
        seen_in[tid_e] = j + 1
        obs = [[b[0] - 5, b[1] - 5, b[2] + 5, b[3] + 5]
               for eid, b in fg_boxes.items() if eid not in (fid, tid_e)]
        routed = _draw_relation(
            c, r, L["boxes"][fid], L["boxes"][tid_e], f"r-{k}",
            (j, indeg.get(tid_e, 1)), obs, bounds, drawn_segs,
        )
        drawn_segs.extend(routed.get("segs") or [])
        rel_meta.append({
            "from": fid, "to": tid_e,
            "kind": r.get("kind", "activate"),
            "label": str(r.get("label") or ""),
            "points": routed["points"],
            "label_box": routed["label_box"],
        })

    if v.get("legend"):
        _draw_pathway_legend(c, v["legend"], L["W"], L["H"] - leg_h + 4.0)

    manifest = {
        "schema_version": 1, "backend": "aidiagram-pathway",
        "kind": "pathway", "n_marks": len(c.marks),
        "figure": {
            "width_mm": v["width_mm"],
            "height_mm": L["H"] * v["width_mm"] / L["W"],
            "width_px": L["W"], "height_px": L["H"],
            "mm_per_px": v["width_mm"] / L["W"],
            "intrinsic_width_mm": L["W"] * 25.4 / 96.0,
            "clamped": False,
        },
        "texts": c.texts, "marks": c.marks,
        "elements": [{
            "id": str(e["id"]),
            "kind": e["kind"],
            "layer": ("background" if e["kind"] in _BG_GLYPHS
                      else ("annotation" if e["kind"] in _ATTACH_GLYPHS else "entity")),
            "text_inside": e["kind"] in _INSIDE_TEXT_GLYPHS,
            "attach": e["kind"] in _ATTACH_GLYPHS,
            "box": [round(val, 2) for val in L["boxes"][str(e["id"])]],
        } for e in v["elements"]],
        "relations": rel_meta,
        "palette": PALETTE,
    }
    return {"L": L, "validated": v, "canvas": c, "manifest": manifest}


def preview_layout(spec: dict) -> dict:
    """不落盘、纯内存计算通路布局清单，供 diagnose / tune 评估。"""
    asm = _assemble(spec)
    return {"kind": "pathway", "manifest": asm["manifest"], "L": asm["L"]}


def render_pathway(spec: dict, out: str | Path) -> dict:
    """把科研通路构图意图渲染成 SVG，写后读回自检。"""
    asm = _assemble(spec)
    L, v, c, manifest = asm["L"], asm["validated"], asm["canvas"], asm["manifest"]

    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    svg = c.to_svg(v["title"])
    p.write_text(svg, encoding="utf-8", newline="\n")
    mp = p.with_suffix(".layout.json")
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                  encoding="utf-8", newline="\n")
    back = p.read_text(encoding="utf-8")
    checks = {
        "readback_equal": back == svg,
        "cjk_preserved": "AI 机制图独立科研通路后端" in back,
        "font_stack": FONT_STACK in back,
        "every_element_rendered": all(f'id="t-{e["id"]}"' in back
                                      for e in v["elements"] if e.get("label")),
        "every_relation_drawn": all(f'id="r-{k}"' in back
                                    for k, r in enumerate(v["relations"])
                                    if r.get("label")),
        "no_nan": "nan" not in back.lower(),
        "panels_drawn": back.count('class="panel"') == len(v["panels"]),
    }
    ok = all(bool(x) for x in checks.values())
    return {
        "ok": ok, "svg": str(p), "layout": str(mp), "bytes": p.stat().st_size,
        "backend": "aidiagram-pathway", "scope": "preview", "kind": "pathway",
        "width_px": L["W"], "height_px": L["H"], "width_mm": v["width_mm"],
        "n_elements": len(v["elements"]), "n_relations": len(v["relations"]),
        "n_texts": len(c.texts), "checks": checks,
        "layout_manifest": manifest,
        "spec_guide": SPEC_GUIDE,
        "note": "" if ok else "结构自检有未通过项（见 checks）。",
    }
