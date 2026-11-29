# -*- coding: utf-8 -*-
"""AI 机制图独立包 · 分层网络与插图模式 SVG 引擎（零第三方依赖）。

核心纪律：AI 声明语义规格（nodes / edges / groups / legend / panels / hints），
所有坐标、换行、层序、虚节点避让、细胞膜包裹、图例排版与物理量纲全由本模块确定性计算。
"""
from __future__ import annotations

import json
import math
import re
from collections import deque
from pathlib import Path
from typing import Any

from . import bio as _bio
from .svg import (
    FONT_STACK,
    _AXIS,
    _Canvas,
    _INK,
    _MM_TO_PX,
    _PAPER,
    inspect_svg,
    text_advance_em,
)

NODE_KINDS = (
    "process", "decision", "terminator", "entity",
    "database", "circle", "hexagon", "subroutine", "stadium", "cylinder",
)
NODE_SHAPE_DESC = {
    "process": "圆角矩形（步骤）",
    "decision": "菱形（判断）",
    "terminator": "胶囊（起止）",
    "entity": "直角矩形（实体）",
    "database": "竖立圆柱（数据集 / 数据库）",
    "circle": "正圆（分子 / 实体）",
    "hexagon": "六边形（预处理）",
    "subroutine": "双竖线矩形（子流程）",
    "stadium": "跑道形双框（阶段）",
    "cylinder": "横放圆柱（样本 / 存储）",
}
EDGE_KINDS = (
    "arrow", "inhibit", "dashed", "phospho",
    "bind", "cleave", "secrete", "degrade",
)
EDGE_KIND_DESC = {
    "arrow": "激活 / 流向（实心小三角）",
    "inhibit": "抑制（T 形横杠）",
    "dashed": "间接 / 假设（虚线 + 三角）",
    "phospho": "磷酸化 / 修饰（三角 + 实心圆点）",
    "bind": "结合 / 相互作用（双向三角）",
    "cleave": "剪切 / 加工（三角 + 双横杠）",
    "secrete": "分泌 / 释放（三角 + 囊泡点）",
    "degrade": "降解 / 清除（叉号）",
}
DIRECTIONS = ("LR", "TB")

NODE_SIZE = 10.0
EDGE_SIZE = 8.5
GROUP_SIZE = 8.5
TITLE_SIZE = 11.0
LEGEND_SIZE = 9.0
LEGEND_H = 24.0
LEGEND_GAP = 18.0

_NODE_STROKE_W = 1.2
_EDGE_STROKE_W = 1.1
_PAD_X = 12.0
_PAD_Y = 8.0
_LINE_H = 1.45
_NODE_GAP = 20.0
_MIN_LAYER_GAP = 48.0
_EDGE_PAD = 8.0
_LABEL_PAD = 4.0
_WIDTH_SAFETY = 1.06
_MARGIN = 18.0
_MAX_NODE_W = 170.0
_ARROW_LEN = 7.0
_ARROW_HALF = 3.2
_GROUP_PAD = 12.0
_GROUP_HEAD = GROUP_SIZE * 1.5 + _GROUP_PAD

_GROUP_TINTS = ("#2E5A63", "#4C6B52", "#7A5A8E", "#3E6C8C", "#B0813E")
_NODE_INK = "#3C4A52"
_DECISION_TINT = "#B23A2E"

_CIRCLE_MAX_D = 78.0
_HEX_MAX_W = 150.0
_DEC_MAX_W = 208.0
_TEXT_LIMITS = (170.0, 140.0, 120.0, 100.0, 84.0, 70.0, 58.0)
_AVOID_STEPS = (0, 1, -1, 2, -2, 3, -3)

_CJK = re.compile(r"[\u4e00-\u9fff]")
_TEXT_EM_SAFETY = 1.12
_HEX_INSET = 0.22
_CIRCLE_K = (1.0 - 2 ** -0.5) / 2
_CIRCLE_INNER = 1.0 - 2 * _CIRCLE_K
_HEX_INNER = 1.0 - 2 * _HEX_INSET

_ORGANELLE_PAD = 22.0
_CELL_MIN_RATIO = 0.56
_CELL_SCALE_ICONS = (
    "cell", "cell_t", "cell_b", "cell_cd4", "dendritic",
    "macrophage", "tumor", "tissue", "organ", "mouse",
)
_ORGANELLE_ANGLES = (-140, -40, 140, 40, 180, 0, -90, 90, -160, -20, 160, 20)


def _ascii_share(text: str) -> float:
    t = [c for c in str(text) if not c.isspace()]
    if not t:
        return 0.0
    return sum(1 for c in t if c.isascii()) / len(t)


def _label_em(text: str) -> float:
    return text_advance_em(text) * (1.0 + 0.25 * _ascii_share(text))


def _soften(hex_col: str, f: float = 0.9) -> str:
    h = hex_col.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    f = max(0.0, min(0.96, f))
    return "#%02X%02X%02X" % (
        round(r + (255 - r) * f),
        round(g + (255 - g) * f),
        round(b + (255 - b) * f),
    )


class DiagramError(ValueError):
    """规格不合法。说清楚原因，不静默画别的东西。"""


def _validate(spec: dict) -> tuple[list[dict], list[dict], list[dict], str, str, float]:
    if not isinstance(spec, dict):
        raise DiagramError("规格必须是一个对象（含 nodes / edges）。")
    raw_nodes = spec.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise DiagramError("nodes 不能为空：机制图至少要有一个节点。")
    nodes: list[dict] = []
    seen: set[str] = set()
    for i, n in enumerate(raw_nodes):
        if not isinstance(n, dict):
            raise DiagramError(f"nodes[{i}] 不是对象。")
        nid = str(n.get("id") or "").strip()
        if not nid:
            raise DiagramError(f"nodes[{i}] 缺 id。边要靠 id 指过来，不能没有。")
        if nid in seen:
            raise DiagramError(f"节点 id 重复：`{nid}`。")
        seen.add(nid)
        kind = str(n.get("kind") or "process")
        if kind not in NODE_KINDS:
            raise DiagramError(
                f"节点 `{nid}` 的 kind=`{kind}` 不支持（支持：{'、'.join(NODE_KINDS)}）。")
        icon = str(n.get("icon") or "").strip()
        if icon and icon not in _bio.ICONS:
            raise DiagramError(
                f"节点 `{nid}` 的 icon=`{icon}` 不在图元库里"
                f"（可选：{'、'.join(sorted(_bio.ICONS))}）。")
        nodes.append({
            "id": nid,
            "label": str(n["label"]) if "label" in n else nid,
            "kind": kind,
            "group": str(n.get("group") or "").strip(),
            "icon": icon,
        })
    edges: list[dict] = []
    for i, e in enumerate(spec.get("edges") or []):
        if not isinstance(e, dict):
            raise DiagramError(f"edges[{i}] 不是对象。")
        f, t = str(e.get("from") or "").strip(), str(e.get("to") or "").strip()
        if f not in seen or t not in seen:
            raise DiagramError(
                f"edges[{i}] 是 `{f}`→`{t}`，但有不存在的节点。"
                f"现有 id：{'、'.join(sorted(seen))}")
        if f == t:
            raise DiagramError(
                f"edges[{i}] 是自环（`{f}`→`{f}`）。请加中间节点表达回路。")
        kind = str(e.get("kind") or "arrow")
        if kind not in EDGE_KINDS:
            raise DiagramError(
                f"edges[{i}] 的 kind=`{kind}` 不支持（支持：{'、'.join(EDGE_KINDS)}）。")
        edges.append({
            "from": f, "to": t,
            "label": str(e.get("label") or ""),
            "kind": kind,
        })
    groups: list[dict] = []
    gseen: set[str] = set()
    for g in spec.get("groups") or []:
        gid = str((g or {}).get("id") if isinstance(g, dict) else g or "").strip()
        if gid and gid not in gseen:
            gseen.add(gid)
            groups.append({
                "id": gid,
                "label": str(g.get("label", "")) if isinstance(g, dict) else gid,
                "kind": str((g or {}).get("kind") or "box")
                if isinstance(g, dict) else "box",
            })
    for n in nodes:
        if n["group"] and n["group"] not in gseen:
            gseen.add(n["group"])
            groups.append({"id": n["group"], "label": n["group"], "kind": "box"})
    direction = str(spec.get("direction") or "LR").upper()
    if direction not in DIRECTIONS:
        raise DiagramError(f"direction=`{direction}` 不支持（支持：LR、TB）。")
    title = str(spec.get("title") or "")
    raw_w = spec.get("width_mm")
    if raw_w is None or raw_w == "":
        width_mm = 180.0
    else:
        try:
            width_mm = float(raw_w)
        except (TypeError, ValueError):
            raise DiagramError(f"width_mm 不是数：{raw_w!r}")
    if width_mm <= 0:
        raise DiagramError("width_mm 必须为正。")
    return nodes, edges, groups, direction, title, width_mm


def _tokens(para: str) -> list[str]:
    toks: list[str] = []
    i, n = 0, len(para)
    while i < n:
        ch = para[i]
        if ch.isascii() and (ch.isalnum() or ch in "-_/.%"):
            j = i
            while j < n and para[j].isascii() and (
                    para[j].isalnum() or para[j] in "-_/.%"):
                j += 1
            toks.append(para[i:j])
            i = j
        elif _CJK.match(ch):
            j = i
            while j < n and _CJK.match(para[j]):
                j += 1
            toks.append(para[i:j])
            i = j
        else:
            toks.append(ch)
            i += 1
    return toks


def _em(s: str) -> float:
    return sum(text_advance_em(c) for c in s)


def _wrap_para(para: str, max_em: float) -> list[str]:
    toks = _tokens(para)
    lines: list[str] = []
    cur, em = "", 0.0
    for tk in toks:
        w = _em(tk)
        if cur and em + w > max_em:
            lines.append(cur.rstrip())
            cur, em = "", 0.0
            if tk == " ":
                continue
        if w > max_em and cur == "":
            piece = ""
            for ch in tk:
                if piece and _em(piece) + _em(ch) > max_em:
                    lines.append(piece)
                    piece = ""
                piece += ch
            cur, em = piece, _em(piece)
            continue
        cur += tk
        em += w
    lines.append(cur.rstrip())
    if len(lines) >= 2:
        prev = lines[-2]
        if lines[-1] and _em(lines[-1]) < max_em * 0.35 and len(prev) > 1:
            for cut in range(len(prev) - 1, 0, -1):
                rest, moved = prev[:cut].rstrip(), prev[cut:].lstrip()
                if not rest or not moved:
                    continue
                a, b = prev[cut - 1], prev[cut]
                if a.isascii() and b.isascii() and (a.isalnum() or a in "/.%-+") \
                        and (b.isalnum() or b in "/.%-+"):
                    continue
                if _em(rest) <= max_em and _em(moved + lines[-1]) <= max_em:
                    lines[-2] = rest
                    lines[-1] = (moved + lines[-1]).strip()
                    break
            a, b = lines[-2], lines[-1]
            if len(lines) == 2 and " " not in a and " " not in b \
                    and len(a) >= len(b) + 2:
                whole = a + b
                cut = (len(whole) + 1) // 2
                if _em(whole[:cut]) <= max_em and _em(whole[cut:]) <= max_em:
                    lines[-2], lines[-1] = whole[:cut], whole[cut:]
    return [l for l in lines if l] or [""]


def _wrap(label: str, max_em: float) -> list[str]:
    out: list[str] = []
    for para in str(label).split("\n"):
        out.extend(_wrap_para(para, max_em))
    return out or [""]


def _shape_box(tw: float, th: float, kind: str) -> tuple[float, float]:
    if kind == "circle":
        need = max(tw * _TEXT_EM_SAFETY, th)
        d = need / _CIRCLE_INNER + _PAD_X * 2
        return max(d, 56.0), max(d, 56.0)
    if kind == "hexagon":
        h = max(th + 10.0, 30.0)
        w = (tw * _TEXT_EM_SAFETY + _PAD_X * 2) / _HEX_INNER
        return max(w, 56.0), h
    if kind == "decision":
        return tw * 2 + _PAD_X * 2, th * 2 + _PAD_Y * 2
    h = max(th + _PAD_Y * 2, 30.0)
    w = tw + _PAD_X * 2
    if kind in ("terminator", "stadium"):
        w += h
    elif kind == "cylinder":
        w += h * 0.5
    elif kind == "subroutine":
        w += 18.0
    elif kind == "database":
        h += h * 0.28
    return max(w, 56.0), h


def _node_size(label: str, kind: str, icon: str = "") -> tuple[float, float, list[str]]:
    if icon:
        iw, ih = _bio.ICON_SIZE.get(icon, (48.0, 48.0))
        lines = _wrap(label, max(iw, 96.0) / NODE_SIZE) if label.strip() else []
        tw = max((text_advance_em(x) for x in lines), default=0.0) * NODE_SIZE
        th = len(lines) * NODE_SIZE * _LINE_H
        return max(iw, tw + 8.0), ih + (6.0 + th if lines else 0.0), lines or [""]
    cap = {"circle": _CIRCLE_MAX_D, "hexagon": _HEX_MAX_W,
           "decision": _DEC_MAX_W}.get(kind)
    lines = _wrap(label, _MAX_NODE_W / NODE_SIZE)
    box = _shape_box(max(text_advance_em(x) for x in lines) * NODE_SIZE,
                     len(lines) * NODE_SIZE * _LINE_H, kind)
    if cap is None:
        return box[0], box[1], lines
    for limit in _TEXT_LIMITS:
        lines = _wrap(label, limit / NODE_SIZE)
        tw = max(text_advance_em(x) for x in lines) * NODE_SIZE
        th = len(lines) * NODE_SIZE * _LINE_H
        box = _shape_box(tw, th, kind)
        if box[0] <= cap and (kind != "circle" or box[1] <= cap):
            return box[0], box[1], lines
    return box[0], box[1], lines


def _text_box(x: float, y: float, w: float, h: float,
              kind: str) -> tuple[float, float, float, float]:
    if kind == "decision":
        return x + w / 4, y + h / 4, x + w * 3 / 4, y + h * 3 / 4
    if kind in ("terminator", "stadium"):
        return x + h / 2, y + 2.0, x + w - h / 2, y + h - 2.0
    if kind == "circle":
        return (x + w * _CIRCLE_K, y + h * _CIRCLE_K,
                x + w * (1 - _CIRCLE_K), y + h * (1 - _CIRCLE_K))
    if kind == "hexagon":
        return (x + w * _HEX_INSET, y + 2.0,
                x + w * (1 - _HEX_INSET), y + h - 2.0)
    if kind == "cylinder":
        return x + h * 0.26, y + 2.0, x + w - h * 0.26, y + h - 2.0
    if kind == "subroutine":
        return x + 12.0, y + 2.0, x + w - 12.0, y + h - 2.0
    if kind == "database":
        return x + 4.0, y + h * 0.14, x + w - 4.0, y + h * 0.86
    return x + 3.0, y + 2.0, x + w - 3.0, y + h - 2.0


def _break_cycles(ids: list[str], edges: list[dict]) -> set[int]:
    adj: dict[str, list[tuple[str, int]]] = {i: [] for i in ids}
    for k, e in enumerate(edges):
        adj[e["from"]].append((e["to"], k))
    state = dict.fromkeys(ids, 0)
    back: set[int] = set()
    for root in ids:
        if state[root]:
            continue
        stack: list[tuple[str, int]] = [(root, 0)]
        state[root] = 1
        while stack:
            u, pi = stack[-1]
            if pi < len(adj[u]):
                stack[-1] = (u, pi + 1)
                v, k = adj[u][pi]
                if state[v] == 1:
                    back.add(k)
                elif state[v] == 0:
                    state[v] = 1
                    stack.append((v, 0))
            else:
                state[u] = 2
                stack.pop()
    return back


def _layout(nodes: list[dict], edges: list[dict], direction: str,
            edge_label_em: dict[int, float],
            hints: dict | None = None) -> dict[str, Any]:
    route = (hints or {}).get("route") or {}
    align_groups = (hints or {}).get("align") or []
    ids = [n["id"] for n in nodes]
    node_groups = {n["id"]: str(n.get("group") or "") for n in nodes}
    back = _break_cycles(ids, edges)
    pair_edges: dict[tuple[str, str], list[int]] = {}
    for k, e in enumerate(edges):
        pair = tuple(sorted((e["from"], e["to"])))
        pair_edges.setdefault(pair, []).append(k)
    edge_port_off: dict[int, float] = {}
    edge_tie_rank: dict[int, float] = {}
    for _pair, eks in pair_edges.items():
        if len(eks) >= 2:
            m = len(eks)
            for idx, k in enumerate(eks):
                edge_port_off[k] = (idx - (m - 1) / 2.0) * 12.0
                edge_tie_rank[k] = idx * 1e-3
    dag: list[tuple[str, str, int]] = []
    for k, e in enumerate(edges):
        f, t = ((e["to"], e["from"]) if k in back else (e["from"], e["to"]))
        dag.append((f, t, k))
    indeg = dict.fromkeys(ids, 0)
    out: dict[str, list[str]] = {i: [] for i in ids}
    for f, t, _k in dag:
        out[f].append(t)
        indeg[t] += 1
    q = deque(i for i in ids if indeg[i] == 0)
    layer = dict.fromkeys(ids, 0)
    topo: list[str] = []
    while q:
        u = q.popleft()
        topo.append(u)
        for v in out[u]:
            layer[v] = max(layer[v], layer[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    if len(topo) != len(ids):
        raise DiagramError("环没拆干净（内部布局缺陷）。")

    size: dict[str, tuple[float, float]] = {}
    lines: dict[str, list[str]] = {}
    for n in nodes:
        w, h, ls = _node_size(n["label"], n["kind"], n.get("icon", ""))
        size[n["id"]] = (w, h)
        lines[n["id"]] = ls
    lchain: dict[int, list[str]] = {}
    chain: dict[int, list[str]] = {}
    dummy_layer: dict[str, int] = {}
    dummy_owner: dict[str, int] = {}
    for f, t, k in dag:
        span = layer[t] - layer[f]
        ch = [f]
        for j in range(1, span):
            did = f"__d{k}_{j}"
            dummy_owner[did] = k
            dummy_layer[did] = layer[f] + j
            size[did] = (0.0, 12.0)
            ch.append(did)
        ch.append(t)
        lchain[k] = ch
        chain[k] = ch[::-1] if k in back else ch

    all_ids = ids + list(dummy_layer)
    lay_of = dict(layer)
    lay_of.update(dummy_layer)
    layers: dict[int, list[str]] = {}
    for i in all_ids:
        layers.setdefault(lay_of[i], []).append(i)
    preds: dict[str, list[str]] = {i: [] for i in all_ids}
    succs: dict[str, list[str]] = {i: [] for i in all_ids}
    for ch in lchain.values():
        for a, b in zip(ch, ch[1:]):
            succs[a].append(b)
            preds[b].append(a)

    order = {L: list(v) for L, v in layers.items()}
    pos: dict[str, int] = {}
    for L in sorted(order):
        for j, i in enumerate(order[L]):
            pos[i] = j
    for it in range(8):
        down = it % 2 == 0
        nb = preds if down else succs
        for L in (sorted(order) if down else sorted(order, reverse=True)):
            def bary(i: str) -> float:
                ns = nb[i]
                return sum(pos[v] for v in ns) / len(ns) if ns else float(pos[i])

            def rank(i: str) -> float:
                k = dummy_owner.get(i)
                if k is not None and k in back:
                    r = route.get(str(k)) or route.get(k)
                    base = -1e9 if r == "top" else 1e9
                    return base + edge_tie_rank.get(k, 0.0)
                return bary(i) + (edge_tie_rank.get(k, 0.0) if k is not None else 0.0)

            order[L] = sorted(order[L], key=lambda i: (rank(i), pos[i]))
            for j, i in enumerate(order[L]):
                pos[i] = j

    # 同层交错区室聚拢：仅在同一区室同层内不连续时把该区室节点靠拢，避免虚线框相互吞并
    for L in sorted(order):
        real_idx = [idx for idx, i in enumerate(order[L]) if i in node_groups]
        real_nodes = [order[L][idx] for idx in real_idx]
        seen_span: dict[str, list[int]] = {}
        for r_pos, nid in enumerate(real_nodes):
            g = node_groups.get(nid, "")
            if g:
                seen_span.setdefault(g, []).append(r_pos)
        interleaved = any(
            len(ps) >= 2 and (ps[-1] - ps[0] + 1) > len(ps)
            for ps in seen_span.values()
        )
        if interleaved:
            g_anchor = {g: sum(ps) / len(ps) for g, ps in seen_span.items()}
            reordered = sorted(
                enumerate(real_nodes),
                key=lambda item: (
                    g_anchor[node_groups[item[1]]] if node_groups.get(item[1]) else float(item[0]),
                    item[0],
                ),
            )
            for idx, (_old_p, nid) in zip(real_idx, reordered):
                order[L][idx] = nid
            for j, i in enumerate(order[L]):
                pos[i] = j

    for grp in align_groups:
        want = [str(x) for x in grp]
        for L in sorted(order):
            present = [i for i in order[L] if i in want]
            if len(present) < 2:
                continue
            anchor = min(order[L].index(i) for i in present)
            rest = [i for i in order[L] if i not in want]
            before_n = sum(1 for i in order[L][:anchor] if i not in want)
            block = [i for i in want if i in order[L]]
            order[L] = rest[:before_n] + block + rest[before_n:]
    for L in sorted(order):
        for j, i in enumerate(order[L]):
            pos[i] = j

    lr = direction == "LR"

    def fs(i: str) -> float:
        return size[i][0 if lr else 1]

    def cs(i: str) -> float:
        return size[i][1 if lr else 0]

    maxL = max(order)
    colw = {L: max((fs(i) for i in order[L]), default=0.0) for L in order}
    gap_need: dict[int, float] = {}
    for k, ch in lchain.items():
        L = lay_of[ch[0]]
        need = (edge_label_em.get(k, 0.0) * EDGE_SIZE if lr
                else EDGE_SIZE * _LINE_H)
        gap_need[L] = max(gap_need.get(L, 0.0), need)
    res_lo = _GROUP_PAD + 2.0
    res_hi = (_GROUP_PAD if lr else _GROUP_HEAD) + 2.0
    gaps: dict[int, float] = {}
    for L in range(maxL):
        need = gap_need.get(L, 0.0) + res_lo + res_hi + _EDGE_PAD
        gaps[L] = max(_MIN_LAYER_GAP, need)
    flow0: dict[int, float] = {}
    cur = _MARGIN
    for L in range(maxL + 1):
        flow0[L] = cur
        cur += colw[L] + gaps.get(L, 0.0)
    total_flow = cur - gaps.get(maxL, 0.0) + _MARGIN

    colh = {L: (sum(cs(i) for i in order[L]) + _NODE_GAP * (len(order[L]) - 1))
            for L in order}
    max_cross = max(colh.values())
    center: dict[str, tuple[float, float]] = {}
    for L in sorted(order):
        c = _MARGIN + (max_cross - colh[L]) / 2
        for i in order[L]:
            center[i] = (flow0[L] + colw[L] / 2, c + cs(i) / 2)
            c += cs(i) + _NODE_GAP
    total_cross = max_cross + _MARGIN * 2

    polys: dict[int, list[tuple[float, float]]] = {}
    for k, ch in chain.items():
        pts: list[tuple[float, float]] = []
        raw_off = edge_port_off.get(k, 0.0)
        for j, i in enumerate(ch):
            fc, cc = center[i]
            if j == 0:
                if raw_off:
                    lim = max(4.0, min(16.0, cs(i) * 0.34))
                    cc = cc + max(-lim, min(lim, raw_off))
                pts.append((fc + fs(i) / 2, cc) if lr else (cc, fc + fs(i) / 2))
            elif j == len(ch) - 1:
                if raw_off:
                    lim = max(4.0, min(16.0, cs(i) * 0.34))
                    cc = cc + max(-lim, min(lim, raw_off))
                pts.append((fc - fs(i) / 2, cc) if lr else (cc, fc - fs(i) / 2))
            else:
                pts.append((fc, cc) if lr else (cc, fc))
        polys[k] = pts

    w = total_flow if lr else total_cross
    h = total_cross if lr else total_flow
    return {
        "center": center, "size": size, "lines": lines, "polys": polys,
        "chain": chain, "layer": lay_of, "flow0": flow0, "colw": colw,
        "gaps": gaps, "res_lo": res_lo, "res_hi": res_hi,
        "natural_w": w, "natural_h": h, "lr": lr,
        "back": back, "nodes": ids, "lchain": lchain,
    }


def _arrowhead(pts: list[tuple[float, float]], kind: str) -> list[tuple[float, float]]:
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    if kind == "inhibit":
        bx, by = x1 - ux * 2.0, y1 - uy * 2.0
        return [
            (bx + px * _ARROW_HALF, by + py * _ARROW_HALF),
            (bx - px * _ARROW_HALF, by - py * _ARROW_HALF),
            (bx - px * _ARROW_HALF - ux * 2.0, by - py * _ARROW_HALF - uy * 2.0),
            (bx + px * _ARROW_HALF - ux * 2.0, by + py * _ARROW_HALF - uy * 2.0),
        ]
    bx, by = x1 - ux * _ARROW_LEN, y1 - uy * _ARROW_LEN
    return [
        (x1, y1),
        (bx + px * _ARROW_HALF, by + py * _ARROW_HALF),
        (bx - px * _ARROW_HALF, by - py * _ARROW_HALF),
    ]


def _edge_color(kind: str) -> str:
    if kind == "inhibit":
        return _DECISION_TINT
    if kind == "phospho":
        return "#3A5F8A"
    if kind == "degrade":
        return "#8C4A3E"
    return _AXIS


def _legend_width(items: list[dict]) -> float:
    total = 0.0
    for it in items:
        if it.get("icon"):
            total += LEGEND_H + 6.0
        elif it.get("edge_kind"):
            total += 24.0 + 6.0
        elif it.get("color"):
            total += 19.0 + 6.0
        total += text_advance_em(str(it.get("label") or "")) * LEGEND_SIZE + 20.0
    return total


def _draw_legend(C: _Canvas, items: list[dict], x: float, y: float) -> None:
    if any(it.get("icon") for it in items):
        C.add_def(_bio.defs())
    cursor = x
    mid_y = y + LEGEND_H / 2
    for it in items:
        icon = it.get("icon")
        ek = str(it.get("edge_kind") or "").strip()
        gk = str(it.get("group_kind") or "").strip()
        if icon:
            iw, ih = _bio.ICON_SIZE.get(icon, (LEGEND_H, LEGEND_H))
            k = LEGEND_H / max(iw, ih)
            C.fragment(_bio.draw_icon(
                icon, cursor + (LEGEND_H - iw * k) / 2,
                y + (LEGEND_H - ih * k) / 2, iw * k, ih * k, ""))
            cursor += LEGEND_H + 6.0
        elif ek:
            col = _edge_color(ek)
            pts = [(cursor, mid_y), (cursor + 22.0, mid_y)]
            C.polyline(pts, col, 1.3, dash=("4,3" if ek == "dashed" else ""))
            _draw_edge_end(C, pts, ek, "", color=col)
            cursor += 24.0 + 6.0
        elif gk == "cell" and it.get("color"):
            col = str(it["color"])
            C.ellipse(cursor + 9.5, mid_y, 9.5, 6.2, _soften(col, 0.90),
                      stroke=col, stroke_width=1.0)
            C.ellipse(cursor + 9.5, mid_y, 7.0, 4.2, "none",
                      stroke=col, stroke_width=0.6, opacity=0.7)
            cursor += 19.0 + 6.0
        elif it.get("color"):
            col = str(it["color"])
            C.rect(cursor + 1.0, y + 5.0, 17.0, LEGEND_H - 10.0,
                   _soften(col, 0.86), stroke=col,
                   stroke_width=_NODE_STROKE_W, rx=3.0)
            cursor += 19.0 + 6.0
        label = str(it.get("label") or "")
        lw = text_advance_em(label) * LEGEND_SIZE
        C.text(cursor, mid_y + LEGEND_SIZE * 0.32, label,
               size=LEGEND_SIZE, anchor="start", fill=_INK,
               box=(cursor - 2.0, y + 1.0, cursor + lw + 6.0, y + LEGEND_H - 1.0))
        cursor += lw + 20.0


def _draw_edge_end(C: _Canvas, pts: list[tuple[float, float]], kind: str, tip: str,
                   color: str | None = None) -> None:
    col = color or _edge_color(kind)
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    px, py = -uy, ux

    def bar(bx: float, by: float, half: float, w: float) -> list:
        return [
            (bx + px * half, by + py * half),
            (bx + px * half + ux * w, by + py * half + uy * w),
            (bx - px * half + ux * w, by - py * half + uy * w),
            (bx - px * half, by - py * half),
        ]

    if kind == "inhibit":
        C.polygon(_arrowhead(pts, "inhibit"), col, cls="arrow", tip=tip)
        return
    if kind == "degrade":
        bx, by = x1 - ux * 4.0, y1 - uy * 4.0
        nx, ny = (ux - px) / 1.4142, (uy - py) / 1.4142
        for sg in (1, -1):
            a = (bx + sg * (px * 3.4 + ux * 3.4), by + sg * (py * 3.4 + uy * 3.4))
            b = (bx - sg * (px * 3.4 + ux * 3.4), by - sg * (py * 3.4 + uy * 3.4))
            C.polygon([
                (a[0] + nx * 1.0, a[1] + ny * 1.0),
                (b[0] + nx * 1.0, b[1] + ny * 1.0),
                (b[0] - nx * 1.0, b[1] - ny * 1.0),
                (a[0] - nx * 1.0, a[1] - ny * 1.0),
            ], col, cls="arrow", tip=tip)
        return
    if kind == "bind":
        C.polygon(_arrowhead(pts, "arrow"), col, cls="arrow", tip=tip)
        C.polygon(_arrowhead(list(reversed(pts)), "arrow"), col,
                  cls="arrow", tip=tip)
        return

    C.polygon(_arrowhead(pts, "arrow"), col, cls="arrow", tip=tip)
    if kind == "phospho":
        C.circle(x1 - ux * 11.5, y1 - uy * 11.5, 3.2, "#D99B26", cls="arrow", tip=tip)
    elif kind == "cleave":
        for off in (6.0, 10.0):
            C.polygon(bar(x1 - ux * off, y1 - uy * off, 4.2, 1.4),
                      col, cls="arrow", tip=tip)
    elif kind == "secrete":
        for sg in (1, -1):
            C.circle(x1 - ux * 7.0 + px * 5.4 * sg,
                     y1 - uy * 7.0 + py * 5.4 * sg, 2.1, col, cls="arrow", tip=tip)


def _node_color(nodes: list[dict], groups: list[dict]) -> dict[str, str]:
    tint = {g["id"]: _GROUP_TINTS[i % len(_GROUP_TINTS)]
            for i, g in enumerate(groups)}
    return {
        n["id"]: (_DECISION_TINT if n["kind"] == "decision"
                  else tint.get(n["group"], _NODE_INK))
        for n in nodes
    }


def _seg_hit(p, q, r) -> bool:
    x0, y0 = p
    dx, dy = q[0] - x0, q[1] - y0
    t0, t1 = 0.0, 1.0
    for pn, qn in ((-dx, x0 - r[0]), (dx, r[2] - x0),
                   (-dy, y0 - r[1]), (dy, r[3] - y0)):
        if pn == 0:
            if qn < 0:
                return False
            continue
        t = qn / pn
        if pn < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _rect_ov(a, b) -> bool:
    return (min(a[2], b[2]) - max(a[0], b[0]) > 0
            and min(a[3], b[3]) - max(a[1], b[1]) > 0)


def _scatter_organelles(center: dict[str, tuple[float, float]],
                        size: dict[str, tuple[float, float]],
                        nodes: list[dict], groups: list[dict],
                        edges: list[dict]) -> None:
    deg = {n["id"]: 0 for n in nodes}
    for e in edges:
        if e["from"] in deg:
            deg[e["from"]] += 1
        if e["to"] in deg:
            deg[e["to"]] += 1
    icon_of = {n["id"]: n.get("icon", "") for n in nodes}

    def box4(i: str) -> tuple[float, float, float, float]:
        fc, cc = center[i]
        sw, sh = size[i]
        return (fc - sw / 2, cc - sh / 2, fc + sw / 2, cc + sh / 2)

    for g in groups:
        if str(g.get("kind") or "") != "cell":
            continue
        mem = [n["id"] for n in nodes if n["group"] == g["id"]]
        free = [i for i in mem if deg[i] == 0 and icon_of.get(i)]
        anchor = [i for i in mem if i not in free]
        if not free or not anchor:
            continue
        rb = [box4(i) for i in anchor]
        x0, y0 = min(r[0] for r in rb), min(r[1] for r in rb)
        x1, y1 = max(r[2] for r in rb), max(r[3] for r in rb)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx = (x1 - x0) / 2 + _ORGANELLE_PAD
        ry = max((y1 - y0) / 2 + _ORGANELLE_PAD, rx * _CELL_MIN_RATIO)
        blocked = [box4(i) for i in center if i not in free]
        for e in edges:
            a, b = center.get(e["from"]), center.get(e["to"])
            if not a or not b:
                continue
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            blocked.append((mx - 40.0, my - 14.0, mx + 40.0, my + 14.0))
        placed: list[tuple[float, float, float, float]] = []
        for i in free:
            sw, sh = size[i]
            got = None
            for ang in _ORGANELLE_ANGLES:
                th = math.radians(ang)
                px = cx + rx * 0.74 * math.cos(th) - sw / 2
                py = cy + ry * 0.74 * math.sin(th) - sh / 2
                cand = (px, py, px + sw, py + sh)
                if any(_rect_ov(cand, b) for b in blocked):
                    continue
                if any(_rect_ov(cand, b) for b in placed):
                    continue
                got = cand
                break
            if got is None:
                continue
            center[i] = ((got[0] + got[2]) / 2, (got[1] + got[3]) / 2)
            placed.append(got)


def _settle_compartments(boxes: list[dict], lr: bool) -> None:
    lo_i, hi_i = (1, 3) if lr else (0, 2)
    fl = (0, 2) if lr else (1, 3)

    def span(r) -> tuple[float, float]:
        return (r[1], r[1] + r[3]) if lr else (r[0], r[0] + r[2])

    for i, b in enumerate(boxes):
        for a in boxes[:i]:
            if min(b["rect"][fl[1]], a["rect"][fl[1]]) - max(
                    b["rect"][fl[0]], a["rect"][fl[0]]) <= 1.0:
                continue
            if min(b["rect"][hi_i], a["rect"][hi_i]) - max(
                    b["rect"][lo_i], a["rect"][lo_i]) <= 1.0:
                continue
            bl = [span(r) for r in b["members"]]
            al = [span(r) for r in a["members"]]
            alo, ahi = min(p[0] for p in al), max(p[1] for p in al)
            blo, bhi = min(p[0] for p in bl), max(p[1] for p in bl)
            if min(bhi, ahi) - max(blo, alo) > -2.0:
                continue
            if blo >= ahi:
                cut = (ahi + blo) / 2
                a["rect"][hi_i] = min(a["rect"][hi_i], cut - 0.5)
                b["rect"][lo_i] = max(b["rect"][lo_i], cut + 0.5)
                b["cut_lo"] = True
                a["rect"][hi_i] = max(a["rect"][hi_i], ahi)
                b["rect"][lo_i] = min(b["rect"][lo_i], blo)
            elif bhi <= alo:
                cut = (bhi + alo) / 2
                b["rect"][hi_i] = min(b["rect"][hi_i], cut - 0.5)
                a["rect"][lo_i] = max(a["rect"][lo_i], cut + 0.5)
                b["rect"][hi_i] = max(b["rect"][hi_i], bhi)
                a["rect"][lo_i] = min(a["rect"][lo_i], alo)


def _fit_report(nodes: list[dict], edges: list[dict], direction: str,
                label_em: dict[int, float], hints: dict | None,
                width_mm: float, L: dict) -> dict:
    def pack(lay: dict, wmm: float) -> dict:
        w = lay["natural_w"]
        h = lay["natural_h"]
        pt = NODE_SIZE * (wmm / w) * 2.8346
        return {
            "required_1to1_mm": [
                round(lay["natural_w"] * 25.4 / 96.0, 1),
                round(h * 25.4 / 96.0, 1),
            ],
            "body_pt_if_placed": round(pt, 2),
            "width_px": round(w, 1),
        }

    other = "TB" if direction == "LR" else "LR"
    try:
        LO = _layout(nodes, edges, other, label_em, hints)
    except DiagramError:
        LO = None
    out = {
        "direction": direction, "declared_width_mm": width_mm,
        "placed": pack(L, width_mm), "alternatives": [],
    }
    if LO is not None:
        out["alternatives"].append(dict(pack(LO, width_mm), direction=other))
    return out


def _assemble(spec: dict, hints: dict | None = None) -> dict:
    """在内存里完整计算几何、绘制元素与清单，供出图与 diagnose/tune 共用。"""
    nodes, edges, groups, direction, title, width_mm = _validate(spec)
    label_em = {k: _label_em(e["label"])
                for k, e in enumerate(edges) if e["label"]}
    L = _layout(nodes, edges, direction, label_em, hints)
    lr = L["lr"]
    center, size, lines = L["center"], L["size"], L["lines"]

    target_w = width_mm * _MM_TO_PX
    legend = [x for x in (spec.get("legend") or []) if isinstance(x, dict)
              and str(x.get("label") or "").strip()]
    legend_w = _legend_width(legend) if legend else 0.0
    legend_h = (LEGEND_H + LEGEND_GAP) if legend else 0.0
    w = max(L["natural_w"], 2 * _MARGIN + legend_w)
    h = L["natural_h"] + (TITLE_SIZE * 1.6 if title else 0.0) + legend_h
    top = TITLE_SIZE * 1.6 if title else 0.0
    dx, dy = 0.0, top
    C = _Canvas(w, h)
    warnings: list[str] = []
    fit = _fit_report(nodes, edges, direction, label_em, hints, width_mm, L)
    if L["natural_w"] > target_w + 0.5:
        suggest = width_mm * (L["natural_w"] / target_w) if target_w > 0 else width_mm
        alt = (fit["alternatives"] or [{}])[0]
        alt_txt = ""
        if alt:
            alt_txt = (
                f"换 direction={alt['direction']} 后 1:1 物理尺寸 "
                f"{alt['required_1to1_mm'][0]:g}×{alt['required_1to1_mm'][1]:g}mm，"
                f"按 {width_mm:g}mm 宽摆放正文 ≈{alt['body_pt_if_placed']:g}pt。")
        warnings.append(
            f"图按 1:1 物理宽度 {w * 25.4 / 96.0:.0f}mm 出（声明 {width_mm:g}mm，"
            f"内容 {L['natural_w']:.0f}px 装不下）。摆进 {width_mm:g}mm 版面时整体缩小，"
            f"正文折合 {fit['placed']['body_pt_if_placed']:g}pt。{alt_txt}"
            f"建议：把 width_mm 改成 ≥{suggest:.0f}mm，或改 direction / 缩短标签。")
    elif L["natural_w"] < target_w - 0.5:
        warnings.append(
            f"图按内容宽度 {w * 25.4 / 96.0:.0f}mm 出（声明 {width_mm:g}mm）："
            f"可把 width_mm 改成 ≈{w * 25.4 / 96.0:.0f}mm，让声明与实际一致。")

    def P(i: str) -> tuple[float, float, float, float]:
        fc, cc = center[i]
        sw, sh = size[i]
        x = (fc - sw / 2 + dx) if lr else (cc - sw / 2 + dx)
        y = (cc - sh / 2 + dy) if lr else (fc - sh / 2 + dy)
        return x, y, sw, sh

    _scatter_organelles(center, size, nodes, groups, edges)

    edge_pts_all = [[(x + dx, y + dy) for x, y in L["polys"][k]] for k in range(len(edges))]
    all_node_rects = [
        (r[0], r[1], r[0] + r[2], r[1] + r[3])
        for r in (P(n["id"]) for n in nodes)
    ]

    boxes: list[dict] = []
    gbox: dict[str, tuple[float, float, float, float]] = {}
    for g in groups:
        mem_nodes = [n for n in nodes if n["group"] == g["id"]]
        mem = [n["id"] for n in mem_nodes]
        if not mem:
            continue
        if g.get("kind") == "cell":
            _inner = [n.get("icon") for n in mem_nodes if n.get("icon")]
            if _inner and all(ic in _CELL_SCALE_ICONS for ic in _inner):
                continue
            rects = [P(i) for i in mem]
            x0 = min(r[0] for r in rects) - 18.0
            y0 = min(r[1] for r in rects) - 18.0
            x1 = max(r[0] + r[2] for r in rects) + 18.0
            y1 = max(r[1] + r[3] for r in rects) + 18.0
            hh, ww = y1 - y0, x1 - x0
            if hh < ww * _CELL_MIN_RATIO:
                cy = (y0 + y1) / 2
                grow = (ww * _CELL_MIN_RATIO - hh) / 2
                ny0 = max(cy - hh / 2 - grow, top + 3.0)
                ny1 = cy + hh / 2 + grow
                probe = (x0, ny0, x1, ny1)
                outsider = [P(n["id"]) for n in nodes if n["group"] != g["id"]]
                if not any(_rect_ov(probe, (r[0], r[1], r[0] + r[2],
                                            r[1] + r[3])) for r in outsider):
                    y0, y1 = ny0, ny1
            C.add_def(_bio.defs())
            tint = _GROUP_TINTS[groups.index(g) % len(_GROUP_TINTS)]
            C.fragment(_bio.membrane(x0, y0, x1 - x0, y1 - y0, tint))
            gbox[g["id"]] = (x0, y0, x1, y1)
            if g["label"]:
                lw_g = text_advance_em(g["label"]) * GROUP_SIZE + 8.0
                cx_g = (x0 + x1) / 2.0
                cands = [
                    (cx_g, y0 + GROUP_SIZE + 8.0, "middle",
                     (cx_g - lw_g / 2, y0 + 5.0, cx_g + lw_g / 2, y0 + GROUP_SIZE + 12.0)),
                    (cx_g, y1 - 10.0, "middle",
                     (cx_g - lw_g / 2, y1 - GROUP_SIZE - 14.0, cx_g + lw_g / 2, y1 - 6.0)),
                    (x0 + ww * 0.22, y1 - 12.0, "start",
                     (x0 + ww * 0.22 - 3.0, y1 - GROUP_SIZE - 16.0, x0 + ww * 0.22 + lw_g, y1 - 8.0)),
                    (x0 + ww * 0.22, y0 + GROUP_SIZE + 10.0, "start",
                     (x0 + ww * 0.22 - 3.0, y0 + 7.0, x0 + ww * 0.22 + lw_g, y0 + GROUP_SIZE + 14.0)),
                ]
                chosen = cands[0]
                for cand in cands:
                    cb = cand[3]
                    if any(_rect_ov(cb, nr) for nr in all_node_rects):
                        continue
                    if any(_seg_hit(ep[ii], ep[ii + 1], cb)
                           for ep in edge_pts_all for ii in range(len(ep) - 1)):
                        continue
                    chosen = cand
                    break
                C.text(chosen[0], chosen[1], g["label"], size=GROUP_SIZE,
                       anchor=chosen[2], fill=tint, box=chosen[3])
            continue
        runs: list[list[int]] = []
        for lv in sorted({L["layer"][i] for i in mem}):
            if runs and lv == runs[-1][-1] + 1:
                runs[-1].append(lv)
            else:
                runs.append([lv])
        for ri, run in enumerate(runs):
            rects = [P(i) for i in mem if L["layer"][i] in run]
            x0 = min(r[0] for r in rects) - _GROUP_PAD
            y0 = max(min(r[1] for r in rects) - _GROUP_PAD - GROUP_SIZE * 1.5,
                     top + 2.0)
            x1 = max(r[0] + r[2] for r in rects) + _GROUP_PAD
            y1 = max(r[1] + r[3] for r in rects) + _GROUP_PAD
            boxes.append({
                "gid": g["id"], "label": g["label"], "ri": ri,
                "rect": [x0, y0, x1, y1], "members": rects,
            })
    _settle_compartments(boxes, lr)
    tint_of = {g["id"]: _GROUP_TINTS[i % len(_GROUP_TINTS)]
               for i, g in enumerate(groups)}
    for b in boxes:
        others = [P(n["id"]) for n in nodes
                  if n["group"] != b["gid"] and n["group"]]
        b["light"] = any(_rect_ov(b["rect"], (r[0], r[1], r[0] + r[2],
                                             r[1] + r[3])) for r in others)
    for b in boxes:
        x0, y0, x1, y1 = b["rect"]
        C.rect(x0, y0, x1 - x0, y1 - y0,
               _soften(tint_of.get(b["gid"], _NODE_INK),
                       0.94 if b["light"] else 0.88),
               stroke="none", cls="compartment", rx=8, tip=b["gid"])
        if b["ri"] == 0:
            if b.get("cut_lo") and lr:
                ly = y1 - 3.0
                C.text(x0 + 8, ly, b["label"], size=GROUP_SIZE,
                       anchor="start", fill=tint_of.get(b["gid"], _AXIS),
                       box=(x0 + 2, ly - GROUP_SIZE * 1.5, x1 - 2, ly + 2))
            else:
                C.text(x0 + 8, y0 + GROUP_SIZE + 3, b["label"], size=GROUP_SIZE,
                       anchor="start", fill=tint_of.get(b["gid"], _AXIS),
                       box=(x0 + 2, y0, x1 - 2, y0 + GROUP_SIZE * 1.5 + 3))
        if b["gid"] in gbox:
            ox, oy, px, py = gbox[b["gid"]]
            gbox[b["gid"]] = (min(ox, x0), min(oy, y0), max(px, x1), max(py, y1))
        else:
            gbox[b["gid"]] = (x0, y0, x1, y1)

    label_slots: dict[int, list[tuple[int, float]]] = {}
    polys: list[list[tuple[float, float]]] = []
    for k, e in enumerate(edges):
        pts = [(x + dx, y + dy) for x, y in L["polys"][k]]
        polys.append(pts)
        ecol = _edge_color(e["kind"])
        dash = "5,4" if e["kind"] == "dashed" else ""
        C.polyline(pts, ecol, _EDGE_STROKE_W, dash=dash)
        tip = f'{e["from"]} → {e["to"]}（{e["kind"]}）'
        _draw_edge_end(C, pts, e["kind"], tip, color=ecol)
        if e["label"]:
            ch = L["chain"][k]
            m = (len(ch) - 1) // 2 if len(pts) >= 3 else 0
            gi = min(L["layer"][ch[m]], L["layer"][ch[m + 1]])
            label_slots.setdefault(gi, []).append(
                (k, (pts[m][1] + pts[m + 1][1]) / 2 if lr
                 else (pts[m][0] + pts[m + 1][0]) / 2))

    strokes = _node_color(nodes, groups)
    for n in nodes:
        i = n["id"]
        x, y, sw, sh = P(i)
        col = strokes[i]
        kind = n["kind"]
        tip = (f'{i}：{n["label"]}（{NODE_SHAPE_DESC.get(kind, kind)}）'
               + (f'｜区室 {n["group"]}' if n["group"] else ""))
        if n.get("icon"):
            iw, ih = _bio.ICON_SIZE.get(n["icon"], (48.0, 48.0))
            C.add_def(_bio.defs())
            C.rect(x, y, sw, sh, "none", tip=tip)
            C.fragment(_bio.draw_icon(n["icon"], x + (sw - iw) / 2, y, iw, ih, col))
            ly = y + ih + 6.0
            ls = lines[i] if n["label"].strip() else []
            lh = NODE_SIZE * _LINE_H
            for j, ln in enumerate(ls):
                C.text(x + sw / 2, ly + lh * (j + 0.5) + NODE_SIZE * 0.2, ln,
                       size=NODE_SIZE, fill=_INK,
                       box=(x, ly, x + sw, ly + len(ls) * lh))
            continue
        if kind == "decision":
            C.polygon([(x + sw / 2, y), (x + sw, y + sh / 2),
                       (x + sw / 2, y + sh), (x, y + sh / 2)],
                      _PAPER, stroke=col, tip=tip, stroke_width=_NODE_STROKE_W)
        elif kind == "terminator":
            C.rect(x, y, sw, sh, _PAPER, stroke=col, tip=tip, rx=sh / 2,
                   stroke_width=_NODE_STROKE_W)
        elif kind == "circle":
            r = min(sw, sh) / 2
            C.circle(x + sw / 2, y + sh / 2, r, col, cls="frame")
            C.circle(x + sw / 2, y + sh / 2, max(r - 1.6, 1.0), _PAPER, tip=tip)
        elif kind == "hexagon":
            C.polygon([(x + sw * 0.22, y), (x + sw * 0.78, y),
                       (x + sw, y + sh / 2), (x + sw * 0.78, y + sh),
                       (x + sw * 0.22, y + sh), (x, y + sh / 2)],
                      _PAPER, stroke=col, tip=tip, stroke_width=_NODE_STROKE_W)
        elif kind == "database":
            eh = sh * 0.14
            C.rect(x, y + eh / 2, sw, sh - eh, _PAPER, stroke=col,
                   tip=tip, stroke_width=_NODE_STROKE_W)
            C.polygon([(x, y + eh), (x + sw * 0.25, y),
                       (x + sw * 0.75, y), (x + sw, y + eh),
                       (x + sw * 0.75, y + eh * 2),
                       (x + sw * 0.25, y + eh * 2)],
                      _PAPER, stroke=col, cls="frame", stroke_width=_NODE_STROKE_W)
            C.polygon([(x, y + sh - eh), (x + sw * 0.25, y + sh - eh * 2),
                       (x + sw * 0.75, y + sh - eh * 2),
                       (x + sw, y + sh - eh),
                       (x + sw * 0.75, y + sh), (x + sw * 0.25, y + sh)],
                      _PAPER, stroke=col, cls="frame", stroke_width=_NODE_STROKE_W)
        elif kind == "cylinder":
            ew = min(sh * 0.22, sw * 0.18)
            C.rect(x + ew / 2, y, sw - ew, sh, _PAPER, stroke=col,
                   tip=tip, stroke_width=_NODE_STROKE_W)
            C.polygon([(x, y + sh / 2), (x + ew, y),
                       (x + ew * 2, y + sh / 2), (x + ew, y + sh)],
                      _PAPER, stroke=col, cls="frame", stroke_width=_NODE_STROKE_W)
            C.polygon([(x + sw, y + sh / 2), (x + sw - ew, y),
                       (x + sw - ew * 2, y + sh / 2),
                       (x + sw - ew, y + sh)],
                      _PAPER, stroke=col, cls="frame", stroke_width=_NODE_STROKE_W)
        elif kind == "subroutine":
            C.rect(x, y, sw, sh, _PAPER, stroke=col, tip=tip,
                   stroke_width=_NODE_STROKE_W)
            C.line(x + 7, y + 3, x + 7, y + sh - 3, col, 1.2)
            C.line(x + sw - 7, y + 3, x + sw - 7, y + sh - 3, col, 1.2)
        elif kind == "stadium":
            C.rect(x, y, sw, sh, _PAPER, stroke=col, tip=tip, rx=sh / 2,
                   stroke_width=_NODE_STROKE_W)
            C.rect(x + 3, y + 3, sw - 6, sh - 6, "none", stroke=col,
                   rx=max(sh / 2 - 3, 1), cls="frame", stroke_width=0.8)
        else:
            C.rect(x, y, sw, sh, _PAPER, stroke=col, tip=tip,
                   rx=4.0 if kind == "process" else 0.0, stroke_width=_NODE_STROKE_W)
        bx0, by0, bx1, by1 = _text_box(x, y, sw, sh, kind)
        ls = lines[i]
        lh = NODE_SIZE * _LINE_H
        ybase = y + sh / 2 - (len(ls) - 1) * lh / 2 + NODE_SIZE * 0.35
        for j, ln in enumerate(ls):
            C.text(x + sw / 2, ybase + j * lh, ln, size=NODE_SIZE,
                   fill=_INK, box=(bx0, by0, bx1, by1))

    def half(k: int) -> float:
        return (EDGE_SIZE * _LINE_H / 2 if lr
                else label_em[k] * EDGE_SIZE * _WIDTH_SAFETY / 2)

    bound = h if lr else w
    label_boxes: dict[int, tuple[float, float, float, float]] = {}
    for gi, items in label_slots.items():
        items.sort(key=lambda t: t[1])
        off = L["flow0"][gi] + L["colw"][gi] + (dx if lr else dy)
        span = L["gaps"][gi]
        mid = off + L["res_lo"] + (span - L["res_lo"] - L["res_hi"]) / 2
        placed: list[tuple[int, float, float]] = []
        taken: list[tuple[float, float, float, float]] = []
        prev = -1e9

        def lab_box(k: int, c: float,
                    moff: float = 0.0) -> tuple[float, float, float, float]:
            mx, my = (mid + moff, c) if lr else (c, mid + moff)
            w_l = label_em.get(k, 0.0) * EDGE_SIZE * _WIDTH_SAFETY
            if lr:
                w_l = min(w_l, max(span - 2 * _LABEL_PAD, 8.0))
            return (mx - (w_l + 4.0) / 2, my - 5.0,
                    mx + (w_l + 4.0) / 2, my - 5.0 + EDGE_SIZE * _LINE_H + 2.0)

        def avoid(k: int, c: float) -> tuple[float, float]:
            step = (EDGE_SIZE * _LINE_H + 6.0) if lr else (
                label_em.get(k, 0.0) * EDGE_SIZE * _WIDTH_SAFETY + 10.0)
            main_steps = (0.0,) if lr else (0.0, -7.0, 7.0, -14.0, 14.0)
            for moff in main_steps:
                for m in _AVOID_STEPS:
                    cc = c + m * step
                    b = lab_box(k, cc, moff)
                    if lr:
                        if b[1] < 2.0 or b[3] > bound - 2.0:
                            continue
                    elif b[0] < 2.0 or b[2] > bound - 2.0:
                        continue
                    hit = any(_seg_hit(pts[i], pts[i + 1], b)
                              for kk, pts in enumerate(polys) if kk != k
                              for i in range(len(pts) - 1))
                    if hit or any(_rect_ov(b, tb) for tb in taken):
                        continue
                    return cc, moff
            return c, 0.0

        for k, cross in items:
            c = max(cross, prev + half(k) + _LABEL_PAD)
            c, moff = avoid(k, c)
            placed.append((k, c, moff))
            taken.append(lab_box(k, c, moff))
            prev = c + half(k)
        over = placed[-1][1] + half(placed[-1][0]) + 4.0 - bound
        if over > 0:
            placed = [(k, c - over, mo) for k, c, mo in placed]
            if placed[0][1] - half(placed[0][0]) < 4.0:
                warnings.append(
                    f"第 {gi + 1} 个层间空档里有 {len(placed)} 条带标签的边，"
                    f"沿{'竖直' if lr else '水平'}方向排不开"
                    f"（画布{'高' if lr else '宽'}只有 {bound:.0f}px）。")
        for k, cross, moff in placed:
            mx, my = (mid + moff, cross) if lr else (cross, mid + moff)
            box = ((off, 0.0, off + span, h) if lr
                   else (0.0, off, w, off + span))
            lab_w = label_em.get(k, 0.0) * EDGE_SIZE * _WIDTH_SAFETY
            if lr:
                lab_w = min(lab_w, max(span - 2 * _LABEL_PAD, 8.0))
            C.rect(mx - (lab_w + 4.0) / 2, my - 5.0, lab_w + 4.0,
                   EDGE_SIZE * _LINE_H + 2.0, _PAPER, cls="frame")
            label_boxes[k] = (
                mx - (lab_w + 4.0) / 2, my - 5.0,
                mx + (lab_w + 4.0) / 2, my - 5.0 + EDGE_SIZE * _LINE_H + 2.0,
            )
            C.text(mx, my + EDGE_SIZE * 0.35, edges[k]["label"], size=EDGE_SIZE,
                   fill=_AXIS, box=box)

    if title:
        C.text(w / 2, TITLE_SIZE + 2, title, size=TITLE_SIZE, weight="bold")
    if legend:
        _draw_legend(C, legend, _MARGIN, h - _MARGIN - LEGEND_H)

    n_marks = len(nodes) + len(edges)
    manifest = {
        "schema_version": 1, "backend": "aidiagram-engine",
        "hints": dict(hints or {}),
        "figure": {
            "width_mm": width_mm, "height_mm": h * 25.4 / 96.0,
            "width_px": w, "height_px": h, "mm_per_px": width_mm / w,
            "intrinsic_width_mm": w * 25.4 / 96.0,
            "placed_width_mm": width_mm, "clamped": False,
        },
        "kind": "diagram", "direction": direction,
        "n_nodes": len(nodes), "n_edges": len(edges), "n_groups": len(gbox),
        "n_marks": n_marks, "n_text": C.n_text,
        "texts": C.text_specs, "marks": [list(b) for b in C.mark_boxes],
        "reversed_for_layout": sorted(L["back"]),
        "nodes": [{
            "id": n["id"], "kind": n["kind"], "label": n["label"],
            "group": n["group"], "icon": n.get("icon", ""),
            "box": [round(v, 2) for v in P(n["id"])],
            "lines": lines[n["id"]], "layer": L["layer"][n["id"]],
            "stroke": strokes[n["id"]],
        } for n in nodes],
        "edges": [{
            "k": k, "from": e["from"], "to": e["to"],
            "kind": e["kind"], "label": e["label"],
            "reversed": k in L["back"],
            "label_box": [round(v, 2) for v in label_boxes[k]]
            if k in label_boxes else None,
            "points": [[round(x, 2), round(y, 2)] for x, y in polys[k]],
        } for k, e in enumerate(edges)],
        "compartments": [{
            "id": b["gid"], "run": b["ri"],
            "box": [round(v, 2) for v in b["rect"]],
        } for b in boxes],
        "legend": legend,
        "fit": fit,
    }
    return {
        "canvas": C, "manifest": manifest, "warnings": warnings,
        "fit": fit, "L": L, "nodes": nodes, "edges": edges,
        "groups": groups, "gbox": gbox, "lines": lines,
        "direction": direction, "title": title, "width_mm": width_mm,
        "w": w, "h": h, "n_marks": n_marks,
    }


def preview_layout(spec: dict, hints: dict | None = None) -> dict:
    """不落盘、纯内存计算布局清单与 fit，供 diagnose / tune 快速评估候选方案。"""
    if "panels" in spec:
        panels = spec.get("panels") or []
        cols = max(1, min(int(spec.get("cols") or (2 if len(panels) > 1 else 1)), max(1, len(panels))))
        sub_manifests = []
        for idx, pn in enumerate(panels):
            pid = str(pn.get("id") or chr(65 + idx))
            sub = dict(pn.get("spec") or {})
            sub.setdefault("direction", spec.get("direction") or "LR")
            sub.setdefault("width_mm", float(spec.get("width_mm") or 180.0) / cols)
            asm = _assemble(sub, hints)
            sub_manifests.append({"id": pid, "label": str(pn.get("label") or ""),
                                  "manifest": asm["manifest"], "warnings": asm["warnings"]})
        return {"panels": sub_manifests, "kind": "diagram-panels"}
    asm = _assemble(spec, hints)
    return {
        "kind": "diagram",
        "manifest": asm["manifest"],
        "warnings": asm["warnings"],
        "fit": asm["fit"],
        "reversed_for_layout": sorted(asm["L"]["back"]),
    }


def _render_panels(spec: dict, out: str | Path) -> dict:
    out = Path(out)
    panels = spec.get("panels")
    if not isinstance(panels, list) or not panels:
        raise DiagramError("panels 要给非空数组：[{id?, label?, spec:{...}}]。")
    if not all(isinstance(pn, dict) and isinstance(pn.get("spec"), dict)
               for pn in panels):
        raise DiagramError("每个 panel 必须是 {id?, label?, spec:{...}}，spec 为对象。")
    cols = int(spec.get("cols") or (2 if len(panels) > 1 else 1))
    cols = max(1, min(cols, len(panels)))
    rows = math.ceil(len(panels) / cols)
    direction = str(spec.get("direction") or "LR").upper()
    title = str(spec.get("title") or "")
    width_mm = float(spec.get("width_mm") or 180.0)
    tmpdir = out.parent / f".{out.stem}_panels"
    tmpdir.mkdir(parents=True, exist_ok=True)

    subs: list[dict] = []
    for i, pn in enumerate(panels):
        pid = str(pn.get("id") or chr(65 + i)).strip() or chr(65 + i)
        sub = dict(pn["spec"])
        sub.setdefault("direction", direction)
        sub["title"] = ""
        sub.setdefault("width_mm", width_mm / cols)
        tmp = tmpdir / f"panel_{i}_{pid}.svg"
        rep = render_diagram(sub, tmp)
        txt = tmp.read_text(encoding="utf-8")
        m = re.search(r"<svg\b[^>]*>(.*)</svg>", txt, re.S)
        inner = m.group(1) if m else ""
        for _id in set(re.findall(r'id="([^"]+)"', inner)):
            inner = (inner.replace(f'id="{_id}"', f'id="{pid}_{_id}"')
                          .replace(f'url(#{_id})', f'url(#{pid}_{_id})'))
        subs.append({
            "id": pid, "label": str(pn.get("label") or ""),
            "inner": inner, "w": float(rep["width_px"]),
            "h": float(rep["height_px"]), "rep": rep,
            "layout": str(tmp.with_suffix(".layout.json")),
            "ok": bool(rep.get("ok")), "checks": rep.get("checks"),
        })

    gap = 26.0
    band = 16.0
    top = (TITLE_SIZE + 10.0) if title else 0.0
    legend = [x for x in (spec.get("legend") or []) if isinstance(x, dict)
              and str(x.get("label") or "").strip()]
    legend_w = _legend_width(legend) if legend else 0.0
    legend_h = (LEGEND_H + LEGEND_GAP) if legend else 0.0
    cell_w = [max(s["w"] for s in subs[c::cols]) for c in range(cols)]
    cell_h = [max(s["h"] for s in subs[r * cols:(r + 1) * cols])
              for r in range(rows)]
    W = max(2 * _MARGIN + sum(cell_w) + gap * (cols - 1),
            2 * _MARGIN + legend_w)
    H = (2 * _MARGIN + top + sum(cell_h) + band * rows + gap * (rows - 1)
         + legend_h)
    C = _Canvas(W, H)
    if title:
        C.text(W / 2, TITLE_SIZE + 2, title, size=TITLE_SIZE, weight="bold")
    row_y: list[float] = []
    yy = _MARGIN + top
    for r in range(rows):
        row_y.append(yy)
        yy += band + cell_h[r] + gap
    boxes: list[list[float]] = []
    for idx, s in enumerate(subs):
        r, c = divmod(idx, cols)
        col_x = _MARGIN + sum(cell_w[:c]) + gap * c
        x = col_x + (cell_w[c] - s["w"]) / 2
        y = row_y[r] + band
        C.text(col_x + 2, row_y[r] + TITLE_SIZE, s["id"], size=TITLE_SIZE,
               weight="bold", anchor="start")
        if s["label"]:
            C.text(col_x + 2 + TITLE_SIZE * 0.92, row_y[r] + TITLE_SIZE,
                   s["label"], size=GROUP_SIZE, anchor="start", fill=_AXIS)
        C.fragment(f'<g transform="translate({x:.2f},{y:.2f})">{s["inner"]}</g>')
        boxes.append([round(x, 2), round(y, 2),
                      round(x + s["w"], 2), round(y + s["h"], 2)])

    if legend:
        _draw_legend(C, legend, _MARGIN, H - _MARGIN - LEGEND_H)

    desc = (f"AI 机制图独立原生 SVG 后端（零第三方依赖）| 多 panel {cols}×{rows} | "
            f"panel {len(subs)} 个 | 预览级产物")
    svg = C.to_svg(title or "机制图（多 panel）", desc)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8", newline="\n")

    checks = inspect_svg(out)
    checks["has_text"] = C.n_text >= len(subs)
    checks["readback_nonempty"] = len(svg) > 400
    checks["panels_ok"] = all(s["ok"] for s in subs)
    ok = all(bool(v) for v in checks.values())
    manifest = {
        "schema_version": 1, "backend": "aidiagram-engine",
        "kind": "diagram-panels", "direction": direction,
        "figure": {
            "width_mm": width_mm, "height_mm": H * 25.4 / 96.0,
            "width_px": W, "height_px": H, "mm_per_px": width_mm / W,
            "intrinsic_width_mm": W * 25.4 / 96.0,
            "placed_width_mm": width_mm, "clamped": False,
        },
        "cols": cols, "rows": rows,
        "panels": [{
            "id": s["id"], "label": s["label"], "box": boxes[i],
            "layout": s["layout"], "ok": s["ok"], "checks": s["checks"],
            "n_nodes": s["rep"].get("n_nodes", 0),
            "n_edges": s["rep"].get("n_edges", 0),
        } for i, s in enumerate(subs)],
        "nodes": [], "edges": [], "compartments": [],
        "legend": legend,
    }
    mp = out.with_suffix(".layout.json")
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                  encoding="utf-8", newline="\n")
    warnings = [f"panel {s['id']}：{rep_w}" for s in subs
                for rep_w in (s["rep"].get("warnings") or [])]
    return {
        "ok": ok, "svg": str(out), "layout": str(mp), "bytes": out.stat().st_size,
        "backend": "aidiagram-engine", "scope": "preview",
        "kind": "diagram-panels", "direction": direction,
        "n_nodes": sum(s["rep"].get("n_nodes", 0) for s in subs),
        "n_edges": sum(s["rep"].get("n_edges", 0) for s in subs),
        "n_groups": sum(s["rep"].get("n_groups", 0) for s in subs),
        "n_marks": C.n_mark, "n_text": C.n_text,
        "width_px": W, "height_px": H,
        "width_mm": width_mm, "height_mm": H * 25.4 / 96.0,
        "checks": checks, "warnings": warnings,
        "panels": [{"id": s["id"], "box": boxes[i], "layout": s["layout"]}
                   for i, s in enumerate(subs)],
        "layout_manifest": manifest,
        "note": "" if ok else "结构自检有未通过项（见 checks）。",
    }


def render_diagram(spec: dict, out: str | Path,
                   hints: dict | None = None) -> dict:
    """按规格画机制图，写后读回自检并返回结构清单。"""
    if "panels" in spec and spec.get("panels"):
        return _render_panels(spec, out)
    asm = _assemble(spec, hints)
    C = asm["canvas"]
    nodes, edges = asm["nodes"], asm["edges"]
    lines = asm["lines"]
    L = asm["L"]
    desc = (f"AI 机制图独立原生 SVG 后端（零第三方依赖）| {asm['direction']} | "
            f"节点 {len(nodes)} 边 {len(edges)} 区室 {len(asm['gbox'])}")
    svg = C.to_svg(asm["title"] or "机制图", desc)
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(svg, encoding="utf-8", newline="\n")

    manifest = asm["manifest"]
    mp = p.with_suffix(".layout.json")
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                  encoding="utf-8", newline="\n")

    readback = p.read_text(encoding="utf-8")
    checks = inspect_svg(p)
    checks["has_text"] = C.n_text >= len(nodes)
    checks["readback_nonempty"] = len(readback) > 400
    checks["cjk_preserved"] = "AI 机制图独立原生 SVG 后端" in readback
    checks["marks_rendered"] = C.n_mark >= asm["n_marks"]
    checks["every_node_labelled"] = all(
        any(t["text"] == ls[0] for t in C.text_specs)
        for n in nodes for ls in [lines[n["id"]]] if n["label"].strip())
    ok = all(bool(v) for v in checks.values())
    return {
        "ok": ok, "svg": str(p), "layout": str(mp), "bytes": p.stat().st_size,
        "backend": "aidiagram-engine", "scope": "preview", "kind": "diagram",
        "direction": asm["direction"], "n_nodes": len(nodes), "n_edges": len(edges),
        "n_groups": len(asm["gbox"]), "n_marks": C.n_mark, "n_text": C.n_text,
        "width_px": asm["w"], "height_px": asm["h"], "width_mm": asm["width_mm"],
        "natural_w": round(L["natural_w"], 1), "natural_h": round(L["natural_h"], 1),
        "font_stack": FONT_STACK, "checks": checks, "warnings": asm["warnings"],
        "fit": asm["fit"],
        "reversed_for_layout": sorted(L["back"]),
        "layout_manifest": manifest,
        "note": "" if ok else "结构自检有未通过项（见 checks）。",
    }
