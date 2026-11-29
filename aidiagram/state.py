# -*- coding: utf-8 -*-
"""AI 机制图独立包 · 图元级状态面与 AI 语义操作协议（`机制图.json`）。

专为 AI 设计的机制图操作面：
  · 坐标不进状态（`FORBIDDEN_GEOMETRY_KEYS` 结构拦截），AI 只操作语义与意图；
  · 支持双引擎模式（`diagram` 分层网络/图元/多 panel，`pathway` 生物区室插图）；
  · 内置高层语义快捷指令（`chain` 链式语法、`apply_pattern` SmartArt 模板、`auto_legend`）；
  · 内置诊断与自调优闭环（`diagnose` 给出可执行 `suggested_ops`，`tune` 自动评估并择优）；
  · 真原子事务（`.tx.json` + `os.replace`，零删除调用）+ 写后逐字节读回 + 乐观锁 + 快照回滚。
"""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
from pathlib import Path
from typing import Any

from . import bio as _bio
from . import craft as _craft
from . import engine as _engine
from . import pathway as _pathway
from . import patterns as _patterns
from . import studio as _studio

STATE_NAME = "机制图.json"
SCHEMA_VERSION = 2

OPS = (
    # 发现与渐进披露
    "guide", "catalog", "patterns",
    # 分层读取
    "describe", "inspect", "query",
    # 原子编辑
    "new", "add_node", "add_edge", "add_group", "set_node", "set_edge",
    "set_canvas", "remove",
    # pathway 模式元素操作
    "add_element", "set_element", "add_relation",
    # 图例与多 panel
    "set_legend", "auto_legend", "add_panel", "set_panel", "remove_panel",
    # 高层语义与事务
    "compose", "chain", "apply_pattern", "group", "relabel", "connect", "batch",
    # 布局意图与自调优
    "layout", "align", "route", "diagnose", "tune",
    # 版本与出图
    "snapshot", "restore", "render",
)

COMPOUND_OPS = ("group", "relabel", "connect", "batch")
META_OPS = ("guide", "catalog", "patterns", "describe", "inspect", "query", "diagnose")

FORBIDDEN_GEOMETRY_KEYS = (
    "x", "y", "bbox", "box", "cx", "cy", "width_px", "height_px",
    "left", "top", "pos", "coords", "polys", "center", "size", "layer",
)

_ID_RE = re.compile(r"^[A-Za-z0-9_.\-\u4e00-\u9fff]+$")

_CHAIN_OP_MAP = (
    ("*->", "phospho"),
    ("<->", "bind"),
    ("o->", "secrete"),
    ("x->", "degrade"),
    ("-|", "inhibit"),
    ("~>", "dashed"),
    ("//", "cleave"),
    ("->", "arrow"),
)
_INLINE_OP_RULES = (
    (re.compile(r"^--\[([^\]]+)\]-->"), "dashed"),
    (re.compile(r"^<-\[([^\]]+)\]->"), "bind"),
    (re.compile(r"^//-\[([^\]]+)\]->"), "cleave"),
    (re.compile(r"^o-\[([^\]]+)\]->"), "secrete"),
    (re.compile(r"^\*\[([^\]]+)\]->"), "phospho"),
    (re.compile(r"^\*->\[([^\]]+)\]"), "phospho"),
    (re.compile(r"^-\[([^\]]+)\]\|"), "inhibit"),
    (re.compile(r"^-\|\[([^\]]+)\]"), "inhibit"),
    (re.compile(r"^-\[([^\]]+)\]x"), "degrade"),
    (re.compile(r"^-\[([^\]]+)\]->"), "arrow"),
    (re.compile(r"^-\.\s*([^.\n]+?)\s*\.->"), "dashed"),
    (re.compile(r"^--\s+([^>\n-]+?)\s+-->"), "arrow"),
)
_CHAIN_TOKEN_RE = re.compile(
    r"("
    r"--\[[^\]]+\]-->"
    r"|<-\[[^\]]+\]->"
    r"|//-\[[^\]]+\]->"
    r"|o-\[[^\]]+\]->"
    r"|\*\[[^\]]+\]->|\*->\[[^\]]+\]"
    r"|-\[[^\]]+\]\||-\|\[[^\]]+\]"
    r"|-\[[^\]]+\]x"
    r"|-\[[^\]]+\]->"
    r"|-\.\s*[^.\n]+?\s*\.->"
    r"|--\s+[^>\n-]+?\s+-->"
    r"|\*->|<->|o->|x->|-\||~>|//|->"
    r")"
)


class StateError(ValueError):
    """动作不合法。明确给出修法，不静默执行别的事。"""


def _result(ok: bool, **kw) -> dict:
    return dict({"ok": ok, "advisory": True}, **kw)


def empty(mode: str = "diagram") -> dict:
    m = str(mode or "diagram").strip().lower()
    if m not in ("diagram", "pathway"):
        m = "diagram"
    return {
        "schema": SCHEMA_VERSION,
        "mode": m,
        "title": "",
        "direction": "LR",
        "width_mm": 260.0 if m == "pathway" else 180.0,
        "cols": 2,
        "nodes": [],
        "edges": [],
        "groups": [],
        "legend": [],
        "panels": [],
        "elements": [],
        "relations": [],
        "revision": 0,
        "checkpoints": [],
        "hints": {},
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
        return _result(False, error=f"写/读回失败：{type(ex).__name__}: {ex}",
                       path=str(p))
    return _result(back == payload, path=str(p),
                   readback_equal=(back == payload), chars=len(payload))


def load(path: str | Path = STATE_NAME) -> dict:
    p = state_path(path)
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    if not isinstance(obj, dict) or obj.get("schema") not in (1, SCHEMA_VERSION):
        return empty()
    base = empty(obj.get("mode", "diagram"))
    for k, dv in base.items():
        if k not in obj:
            obj[k] = copy.deepcopy(dv)
    obj["schema"] = SCHEMA_VERSION
    for k in ("nodes", "edges", "groups", "legend", "panels",
              "elements", "relations", "checkpoints"):
        if not isinstance(obj.get(k), list):
            obj[k] = []
    if not isinstance(obj.get("hints"), dict):
        obj["hints"] = {}
    return obj


def _new_id(prefix: str, used: set[str]) -> str:
    i = 1
    while f"{prefix}{i}" in used:
        i += 1
    return f"{prefix}{i}"


def _gap(level: str, code: str, detail: str, fix: str) -> dict:
    return {"level": level, "code": code, "detail": detail, "action": fix}


def gaps(state: dict) -> list[dict]:
    """结构缺口。`hard` 拦出图；`soft` 只提示，不拦增量编辑。"""
    out: list[dict] = []
    mode = str(state.get("mode") or "diagram")
    if mode == "pathway":
        panels = state.get("panels") or []
        elems = state.get("elements") or []
        rels = state.get("relations") or []
        if not panels:
            out.append(_gap("hard", "EMPTY_PANELS", "pathway 模式至少需要 1 个 panel",
                            "用 add_panel 或 apply_pattern(pattern='bio_pathway') 建面板。"))
        pids = {str(p.get("id") or "") for p in panels}
        eids = [str(e.get("id") or "") for e in elems]
        eset = set(eids)
        if not eids:
            out.append(_gap("hard", "EMPTY_DIAGRAM", "一个图元都没有",
                            "先 add_element 或 apply_pattern(pattern='bio_pathway')。"))
        for eid in sorted({x for x in eids if eids.count(x) > 1}):
            out.append(_gap("hard", "DUP_ELEMENT_ID", f"图元 id 重复：{eid}",
                            "换一个 id 或用 set_element。"))
        for e in elems:
            if str(e.get("kind") or "") not in _pathway.GLYPHS or e.get("kind") == "panel":
                out.append(_gap("hard", "BAD_GLYPH_KIND",
                                f"图元 {e.get('id')} 的 kind={e.get('kind')} 不支持",
                                "改用 pathway.GLYPHS 里的合法图元。"))
            if str(e.get("panel") or "") not in pids:
                out.append(_gap("hard", "DANGLING_PANEL",
                                f"图元 {e.get('id')} 指向不存在的 panel={e.get('panel')}",
                                "先 add_panel 或改 panel。"))
            if e.get("region") and str(e["region"]) not in _pathway.BANDS:
                out.append(_gap("hard", "BAD_REGION",
                                f"图元 {e.get('id')} 的 region={e.get('region')} 不支持",
                                f"改成 {'/'.join(_pathway.BANDS)}。"))
            if e.get("host") and str(e["host"]) not in eset:
                out.append(_gap("hard", "DANGLING_HOST",
                                f"图元 {e.get('id')} 的 host={e.get('host')} 不存在",
                                "改成同一场景内的有效图元 id。"))
        for r in rels:
            if str(r.get("from")) not in eset or str(r.get("to")) not in eset:
                out.append(_gap("hard", "DANGLING_RELATION",
                                f"关系 {r.get('from')}→{r.get('to')} 指向不存在的图元",
                                "修正端点或删除关系。"))
            if str(r.get("kind") or "activate") not in _pathway.RELATIONS:
                out.append(_gap("hard", "BAD_RELATION_KIND",
                                f"关系 {r.get('from')}→{r.get('to')} 的 kind={r.get('kind')} 不支持",
                                f"改成 {'/'.join(_pathway.RELATIONS)}。"))
        return out

    panels = state.get("panels") or []
    nodes = state.get("nodes") or []
    edges = state.get("edges") or []
    groups = state.get("groups") or []
    if panels and not nodes:
        for i, pn in enumerate(panels):
            sub = pn.get("spec")
            if not isinstance(sub, dict) or not (sub.get("nodes")):
                out.append(_gap("hard", "EMPTY_PANEL", f"panel {pn.get('id', i)} 没有节点",
                                "往该 panel 补节点。"))
    else:
        nids = [str(n.get("id") or "") for n in nodes]
        nid_set = set(nids)
        gids = {str(g.get("id") or "") for g in groups}
        if not nids:
            out.append(_gap("hard", "EMPTY_DIAGRAM", "一个节点都没有",
                            "用 add_node / chain / apply_pattern 建节点。"))
        for nid in sorted({x for x in nids if nids.count(x) > 1}):
            out.append(_gap("hard", "DUP_NODE_ID", f"节点 id 重复：{nid}",
                            "换一个 id，或用 set_node 修改已有节点。"))
        eids = [str(e.get("eid") or "") for e in edges]
        for eid in sorted({x for x in eids if eids.count(x) > 1}):
            out.append(_gap("hard", "DUP_EDGE_ID", f"边 eid 重复：{eid}",
                            "换一个 eid，或用 set_edge 修改已有边。"))
        gids_list = [str(g.get("id") or "") for g in groups]
        for gid in sorted({x for x in gids_list if gids_list.count(x) > 1}):
            out.append(_gap("hard", "DUP_GROUP_ID", f"区室 id 重复：{gid}",
                            "换一个 id，或删除重复区室。"))
        for n in nodes:
            if str(n.get("kind") or "") not in _engine.NODE_KINDS:
                out.append(_gap("hard", "BAD_NODE_KIND",
                                f"节点 {n.get('id')} 的 kind={n.get('kind')}",
                                "改成 NODE_KINDS 里的一种。"))
            if n.get("group") and str(n["group"]) not in gids:
                out.append(_gap("soft", "UNDECLARED_GROUP",
                                f"节点 {n.get('id')} 的区室 {n.get('group')} 未声明",
                                "add_group 声明区室标签（不声明引擎也会按 id 补框）。"))
        used: set[str] = set()
        for e in edges:
            f, t = str(e.get("from") or ""), str(e.get("to") or "")
            used.add(f)
            used.add(t)
            if f not in nid_set or t not in nid_set:
                out.append(_gap("hard", "DANGLING_EDGE",
                                f"边 {e.get('eid')} 指向不存在的节点：{f}→{t}",
                                "改端点，或 remove 这条边。"))
            elif f == t:
                out.append(_gap("hard", "SELF_LOOP", f"边 {e.get('eid')} 是自环",
                                "加一个中间节点把回路表达出来。"))
            if str(e.get("kind") or "") not in _engine.EDGE_KINDS:
                out.append(_gap("hard", "BAD_EDGE_KIND",
                                f"边 {e.get('eid')} 的 kind={e.get('kind')}",
                                "改成 EDGE_KINDS 里的一种。"))
        for nid in nids:
            if nids and nid not in used:
                out.append(_gap("soft", "ISOLATED_NODE", f"节点 {nid} 没有连线",
                                "确认是否该孤立存在；加边用 add_edge 或 connect。"))

    if str(state.get("direction") or "").upper() not in _engine.DIRECTIONS:
        out.append(_gap("hard", "BAD_DIRECTION", f"direction={state.get('direction')}",
                        "改成 LR 或 TB。"))
    try:
        if float(state.get("width_mm") or 0) <= 0:
            raise ValueError
    except (TypeError, ValueError):
        out.append(_gap("hard", "BAD_WIDTH", f"width_mm={state.get('width_mm')!r}",
                        "给一个正数（物理宽度，单位 mm）。"))
    return out


def hard_gaps(state: dict) -> list[dict]:
    return [g for g in gaps(state) if g["level"] == "hard"]


def project_spec(state: dict) -> dict:
    """状态 → 后端渲染规格。剥掉内部字段（eid/revision/schema/checkpoints）。"""
    mode = str(state.get("mode") or "diagram")
    if mode == "pathway":
        out = {
            "title": state.get("title", "机制通路示意"),
            "width_mm": float(state.get("width_mm") or 190.0),
            "panels": copy.deepcopy(state.get("panels") or []),
            "elements": copy.deepcopy(state.get("elements") or []),
            "relations": copy.deepcopy(state.get("relations") or []),
        }
        if state.get("legend"):
            out["legend"] = copy.deepcopy(state["legend"])
        return out
    if state.get("panels") and not (state.get("nodes")):
        out = {
            "title": state.get("title", ""),
            "direction": state.get("direction", "LR"),
            "width_mm": float(state.get("width_mm") or 180.0),
            "cols": int(state.get("cols") or 2),
            "panels": copy.deepcopy(state.get("panels") or []),
        }
        if state.get("legend"):
            out["legend"] = copy.deepcopy(state["legend"])
        return out
    out = {
        "nodes": [{
            "id": str(n.get("id") or ""),
            "label": str(n.get("label") or n.get("id") or ""),
            "kind": str(n.get("kind") or "process"),
            "group": str(n.get("group") or ""),
            "icon": str(n.get("icon") or ""),
        } for n in (state.get("nodes") or [])],
        "edges": [{
            "from": str(e.get("from") or ""),
            "to": str(e.get("to") or ""),
            "label": str(e.get("label") or ""),
            "kind": str(e.get("kind") or "arrow"),
        } for e in (state.get("edges") or [])],
        "groups": [{
            "id": str(g.get("id") or ""),
            "label": str(g.get("label") or g.get("id") or ""),
            "kind": str(g.get("kind") or "box"),
        } for g in (state.get("groups") or [])],
        "direction": state.get("direction", "LR"),
        "title": state.get("title", ""),
        "width_mm": float(state.get("width_mm") or 180.0),
    }
    if state.get("legend"):
        out["legend"] = copy.deepcopy(state["legend"])
    return out


def assert_no_geometry(state: dict) -> None:
    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in FORBIDDEN_GEOMETRY_KEYS:
                    raise StateError(f"状态里混进了几何字段 `{k}`：几何必须由工具算。")
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    walk(state)


def catalog() -> dict:
    """AI 可用语汇单源目录（形状 / 生物图元 / 边语义 / pathway 图元 / 色板）。"""
    return {
        "modes": {
            "diagram": "分层机制网络 + 生物图元 + 细胞膜区室 + 多 panel + 图例",
            "pathway": "生物细胞区室通路插图（磷脂双层膜 / 核轮廓 / 波浪 mRNA / m6A / 转运弧）",
        },
        "diagram": {
            "node_kinds": dict(_engine.NODE_SHAPE_DESC),
            "edge_kinds": dict(_engine.EDGE_KIND_DESC),
            "directions": list(_engine.DIRECTIONS),
            "group_kinds": {"box": "浅色背景区室块", "cell": "细胞膜双层椭圆轮廓"},
            "bio_icons": {k: dict(_bio.ICONS_META.get(k, {}), size=list(_bio.ICON_SIZE.get(k, (48, 48))))
                          for k in sorted(_bio.ICONS)},
        },
        "pathway": {
            "glyphs": dict(_pathway.GLYPH_DESC),
            "relations": dict(_pathway.RELATION_DESC),
            "palette": dict(_pathway.PALETTE),
        },
        "chain_syntax": {
            "operators": {op: kind for op, kind in _CHAIN_OP_MAP},
            "inline_labels": [
                "A -[结合]-> B *[磷酸化]-> C -[抑制]| D",
                "A -- 激活 --> B -. 间接 .-> C",
            ],
            "node_format": "id|label|group|icon|kind（支持只写 label 或 id|label）",
            "example": [
                "TGF-β|TGF-β 配体|胞外 -> TβRII|TβRII 受体|膜 -[磷酸化]-> SMAD2/3|SMAD2/3|胞质",
                "SMAD7|SMAD7|胞质 -| TβRII : 负反馈",
            ],
        },
    }


def describe_scene(state: dict, *, detailed: bool = False) -> str:
    mode = str(state.get("mode") or "diagram")
    title = state.get("title") or "未命名机制图"
    soft = sorted({g["code"] for g in gaps(state) if g["level"] == "soft"})
    if mode == "pathway":
        head = (f"{title} · pathway · rev {state.get('revision', 0)} · "
                f"{len(state.get('panels') or [])} 面板 / "
                f"{len(state.get('elements') or [])} 图元 / "
                f"{len(state.get('relations') or [])} 关系")
        if not detailed:
            return head
        lines = [head]
        for e in (state.get("elements") or [])[:10]:
            lines.append(f"  [{e.get('panel')}] {e.get('id')}({e.get('kind')})={e.get('label', '')}")
        return "\n".join(lines)
    nodes = state.get("nodes") or []
    edges = state.get("edges") or []
    groups = state.get("groups") or []
    panels = state.get("panels") or []
    head = (f"{title} · {state.get('direction', 'LR')} · "
            f"rev {state.get('revision', 0)} · "
            + (f"{len(panels)} 面板 / " if panels and not nodes else "")
            + f"{len(nodes)} 节点 / {len(edges)} 边 / {len(groups)} 区室"
            + (f" / {len(state.get('legend') or [])} 图例" if state.get("legend") else ""))
    if soft:
        head += f" · {len(soft)} 处 soft 缺口（{'、'.join(soft)}）"
    if not detailed:
        return head
    by_group: dict[str, list[str]] = {}
    for n in nodes:
        by_group.setdefault(str(n.get("group") or "未分组"), []).append(
            f"{n.get('id')}={n.get('label')}")
    lines = [head]
    for g, names in by_group.items():
        lines.append(f"  [{g}] " + "；".join(names[:6]) + ("…" if len(names) > 6 else ""))
    if edges:
        lines.append("  边: " + "；".join(
            f"{e.get('eid')}:{e.get('from')}→{e.get('to')}({e.get('label') or e.get('kind')})"
            for e in edges[:8]) + ("…" if len(edges) > 8 else ""))
    return "\n".join(lines)


def _scene_view(state: dict) -> dict:
    return {
        "mode": state.get("mode", "diagram"),
        "summary": describe_scene(state),
        "node_ids": [str(n.get("id")) for n in state.get("nodes", [])],
        "edge_ids": [str(e.get("eid")) for e in state.get("edges", [])],
        "group_ids": [str(g.get("id")) for g in state.get("groups", [])],
        "panel_ids": [str(p.get("id")) for p in state.get("panels", [])],
        "element_ids": [str(e.get("id")) for e in state.get("elements", [])],
        "revision": int(state.get("revision", 0)),
    }


def compile_hints(state: dict) -> dict:
    h = state.get("hints") or {}
    idx = {str(e.get("eid")): k for k, e in enumerate(state.get("edges") or [])}
    route: dict[str, str] = {}
    unresolved: list[str] = []
    for eid, via in (h.get("route") or {}).items():
        eid = str(eid)
        if eid not in idx or via not in ("top", "bottom"):
            unresolved.append(eid)
            continue
        route[str(idx[eid])] = via
    align = [list(g) for g in (h.get("align") or [])]
    order = [str(x) for x in (h.get("order") or [])]
    if order:
        align.insert(0, order)
    return {
        "route": route, "align": align,
        "route_by_eid": dict(h.get("route") or {}),
        "unresolved": unresolved,
    }


def _diff(before: dict, after: dict) -> list[dict]:
    out: list[dict] = []
    for bucket, key in (("nodes", "id"), ("edges", "eid"), ("groups", "id"),
                        ("panels", "id"), ("elements", "id")):
        b = {str(o.get(key, "")): o for o in (before.get(bucket) or [])}
        a = {str(o.get(key, "")): o for o in (after.get(bucket) or [])}
        for k in sorted(set(b) | set(a)):
            if k not in b:
                out.append({"type": bucket, "id": k, "change": "added", "after": a[k]})
            elif k not in a:
                out.append({"type": bucket, "id": k, "change": "removed", "before": b[k]})
            else:
                for f in sorted(set(b[k]) | set(a[k])):
                    if f in ("id", "eid"):
                        continue
                    if b[k].get(f) != a[k].get(f):
                        out.append({"type": bucket, "id": k, "field": f,
                                    "before": b[k].get(f), "after": a[k].get(f)})
    for f in ("mode", "title", "direction", "width_mm", "cols", "legend", "hints", "relations"):
        if before.get(f) != after.get(f):
            out.append({"type": "canvas", "id": "canvas", "field": f,
                        "before": before.get(f), "after": after.get(f)})
    return out


def _affected(diff: list[dict]) -> dict:
    out: dict[str, list[str]] = {
        "nodes": [], "edges": [], "groups": [], "panels": [],
        "elements": [], "canvas": [],
    }
    for d in diff:
        k = d.get("type")
        if k in out and d.get("id") not in out[k]:
            out[k].append(d["id"])
    return out


def _synthesize_legend(state: dict) -> list[dict]:
    """根据图里实际用到的图元、区室颜色与特殊边语义自动合成去重图例。"""
    items: list[dict] = []
    seen_labels: set[str] = set()

    def push(entry: dict) -> None:
        lbl = str(entry.get("label") or "").strip()
        if lbl and lbl not in seen_labels:
            seen_labels.add(lbl)
            items.append(entry)

    if str(state.get("mode") or "diagram") == "pathway":
        elems = state.get("elements") or []
        rels = state.get("relations") or []
        glyph_labels = {
            "receptor": "跨膜受体",
            "protein": "信号蛋白 / 激酶",
            "complex": "多亚基复合物",
            "mito": "线粒体",
            "dna": "靶基因 / 启动子",
            "mrna": "mRNA 转录本",
            "vesicle": "囊泡 / 外泌体",
        }
        for e in elems:
            gk = str(e.get("kind") or "")
            if gk == "mod":
                ml = str(e.get("label") or "修饰")
                push({"glyph": "mod", "label": f"{ml} 修饰"})
            elif gk in glyph_labels:
                push({"glyph": gk, "tone": e.get("tone") or "blue", "label": glyph_labels[gk]})
        rel_labels = {
            "activate": "激活 / 促进",
            "inhibit": "抑制 / 阻断",
            "phospho": "磷酸化修饰",
            "indirect": "间接 / 假设",
            "transport": "跨区室转运",
            "bind": "相互作用 / 结合",
            "degrade": "降解 / 清除",
        }
        used_rels = {str(r.get("kind") or "activate") for r in rels}
        for rk in ("activate", "phospho", "inhibit", "transport", "indirect", "bind", "degrade"):
            if rk in used_rels:
                push({"relation": rk, "label": rel_labels[rk]})
        return items[:7]

    nodes = state.get("nodes") or []
    edges = state.get("edges") or []
    groups = state.get("groups") or []

    # 1. 生物图元（用图元元数据中文名）
    for n in nodes:
        ic = str(n.get("icon") or "").strip()
        if ic and ic in _bio.ICONS:
            zh = (_bio.ICONS_META.get(ic) or {}).get("zh", ic).split("（")[0]
            push({"icon": ic, "label": zh})

    # 2. 区室颜色语义
    for i, g in enumerate(groups):
        lbl = str(g.get("label") or g.get("id") or "").strip()
        if not lbl:
            continue
        col = _engine._GROUP_TINTS[i % len(_engine._GROUP_TINTS)]
        if g.get("kind") == "cell":
            push({"color": col, "group_kind": "cell", "label": f"{lbl}（细胞膜）"})
        else:
            push({"color": col, "label": lbl})

    # 3. 边语义（若存在非默认 arrow 的特殊边，则补充读图契约）
    used_edges = {str(e.get("kind") or "arrow") for e in edges}
    if used_edges - {"arrow"}:
        for ek in ("arrow", "inhibit", "phospho", "dashed", "bind",
                   "cleave", "secrete", "degrade"):
            if ek in used_edges:
                zh = _engine.EDGE_KIND_DESC.get(ek, ek).split("（")[0]
                col = "#B23A2E" if ek == "inhibit" else _engine._NODE_INK
                push({"color": col, "edge_kind": ek, "label": zh})
    return items[:7]


_GREEK_ASCII = {
    "α": "a", "β": "b", "γ": "g", "δ": "d", "κ": "k",
    "λ": "l", "μ": "u", "σ": "s", "ω": "w",
}


def _safe_chain_id(raw: str, used_ids: set[str]) -> str:
    """把含希腊字母/斜杠/加号的生物名称规整成稳定合法 id，同时避免撞名。"""
    s = "".join(_GREEK_ASCII.get(ch, ch) for ch in str(raw or "").strip())
    s = re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]+", "_", s).strip("_")
    if not s or not _ID_RE.match(s):
        return _new_id("n", used_ids)
    if s not in used_ids:
        return s
    i = 2
    while f"{s}_{i}" in used_ids:
        i += 1
    return f"{s}_{i}"


def _parse_chain_node(token: str, used_ids: set[str],
                      existing_by_label: dict[str, str],
                      alias_map: dict[str, str] | None = None) -> dict:
    parts = [p.strip() for p in token.split("|")]
    raw_first = parts[0]
    aliases = alias_map if alias_map is not None else {}
    if len(parts) == 1:
        if raw_first in aliases:
            return {"id": aliases[raw_first], "exists": True}
        if raw_first in used_ids:
            return {"id": raw_first, "exists": True}
        if raw_first in existing_by_label:
            return {"id": existing_by_label[raw_first], "exists": True}
        nid = (raw_first if (_ID_RE.match(raw_first) and len(raw_first) <= 24)
               else _safe_chain_id(raw_first, used_ids))
        used_ids.add(nid)
        aliases[raw_first] = nid
        return {"id": nid, "label": raw_first, "kind": "process", "group": "", "icon": "", "exists": False}
    if raw_first in aliases:
        return {"id": aliases[raw_first], "exists": True}
    if raw_first in used_ids:
        return {"id": raw_first, "exists": True}
    nid = (raw_first if _ID_RE.match(raw_first)
           else _safe_chain_id(raw_first, used_ids))
    used_ids.add(nid)
    aliases[raw_first] = nid
    label = parts[1] if len(parts) >= 2 and parts[1] else raw_first
    group = parts[2] if len(parts) >= 3 else ""
    icon = parts[3] if len(parts) >= 4 else ""
    kind = parts[4] if len(parts) >= 5 and parts[4] else "process"
    return {"id": nid, "label": label, "kind": kind, "group": group, "icon": icon, "exists": False}


def _split_trailing_label(line: str) -> tuple[str, str]:
    """仅把不在 `[...]` 括号内的末尾 `: 标签` 拆出来，避免误截行内标签中的冒号。"""
    depth = 0
    for idx, ch in enumerate(line):
        if ch == "[":
            depth += 1
        elif ch == "]" and depth > 0:
            depth -= 1
        elif ch == ":" and depth == 0:
            return line[:idx], line[idx + 1:].strip()
    return line, ""


def _parse_chain_op(op_sym: str) -> tuple[str, str]:
    """解析链式操作符，返回 `(edge_kind, inline_label)`。"""
    for pat, kind in _INLINE_OP_RULES:
        m = pat.match(op_sym)
        if m:
            return kind, m.group(1).strip()
    return dict(_CHAIN_OP_MAP).get(op_sym, "arrow"), ""


_PW_EDGE_MAP = {
    "arrow": "activate",
    "inhibit": "inhibit",
    "dashed": "indirect",
    "phospho": "phospho",
    "bind": "bind",
    "secrete": "transport",
    "degrade": "degrade",
    "cleave": "inhibit",
}
_PW_PANEL_META = {
    "A": ("细胞", "sand"),
    "C": ("细胞质", "sand"),
    "E": ("胞外微环境", "cyan"),
    "N": ("细胞核", "blue"),
    "M": ("线粒体 / 代谢", "blush"),
}


def _infer_pathway_element(token: str, default_panel: str) -> dict:
    parts = [p.strip() for p in token.split("|")]
    raw = parts[0]
    label = parts[1] if len(parts) >= 2 and parts[1] else raw
    panel = (parts[2] if len(parts) >= 3 and parts[2] else default_panel) or "A"
    kind = parts[3] if len(parts) >= 4 and parts[3] else ""
    region = parts[4] if len(parts) >= 5 and parts[4] else ""
    low = f"{raw} {label}".lower()
    if not kind:
        if any(k in low for k in ("受体", "receptor", "rtk", "egfr", "tbr")):
            kind = "receptor"
        elif any(k in low for k in ("复合物", "complex", "risc")):
            kind = "complex"
        elif any(k in low for k in ("线粒体", "mito")):
            kind = "mito"
        elif any(k in low for k in ("启动子", "dna", "基因", "promoter")):
            kind = "dna"
        elif "mrna" in low or "转录本" in low:
            kind = "mrna"
        elif any(k in low for k in ("囊泡", "外泌体", "vesicle", "exosome")):
            kind = "vesicle"
        else:
            kind = "protein"
    if kind == "receptor" and not region:
        region = "membrane"
    if kind == "dna" and len(parts) < 3 and panel == default_panel:
        panel = "N"
    tone = "blue" if kind == "receptor" else ("clay" if kind == "complex" else "cyan")
    out = {"raw": raw, "label": label, "panel": panel, "kind": kind, "tone": tone}
    if region in _pathway.BANDS:
        out["region"] = region
    return out


def _apply_chain_to_pathway(draft: dict, a: dict) -> list[str]:
    if "title" in a:
        draft["title"] = str(a["title"])
    if "width_mm" in a:
        draft["width_mm"] = float(a["width_mm"])
    if isinstance(a.get("panels"), list):
        p_map = {str(p.get("id")): p for p in draft["panels"] if p.get("id")}
        for pn in a["panels"]:
            if isinstance(pn, dict) and pn.get("id"):
                pid = str(pn["id"])
                if pid in p_map:
                    p_map[pid].update(pn)
                else:
                    draft["panels"].append(copy.deepcopy(pn))
    known_panels = {str(p.get("id")) for p in draft["panels"]}
    default_panel = next(iter(known_panels), "A")

    def ensure_panel(pid: str) -> None:
        if pid not in known_panels:
            known_panels.add(pid)
            title, tone = _PW_PANEL_META.get(pid.upper(), (pid, "sand"))
            draft["panels"].append({"id": pid, "label": title, "title": title, "tone": tone})

    used_ids = {str(e.get("id")) for e in draft["elements"]}
    by_label = {str(e.get("label")): str(e.get("id")) for e in draft["elements"] if e.get("label")}
    aliases: dict[str, str] = {}
    touched: list[str] = []

    def ensure_el(tok: str) -> str:
        parts = [p.strip() for p in tok.split("|")]
        raw = parts[0]
        if len(parts) == 1:
            if raw in aliases:
                return aliases[raw]
            if raw in used_ids:
                return raw
            if raw in by_label:
                return by_label[raw]
        if raw in aliases and len(parts) > 1:
            return aliases[raw]
        info = _infer_pathway_element(tok, default_panel)
        ensure_panel(info["panel"])
        eid = raw if (raw not in used_ids and _ID_RE.match(raw) and len(raw) <= 24) else _safe_chain_id(raw, used_ids)
        used_ids.add(eid)
        aliases[raw] = eid
        by_label[info["label"]] = eid
        el = {"id": eid, "kind": info["kind"], "label": info["label"],
              "panel": info["panel"], "tone": info["tone"]}
        if info.get("region"):
            el["region"] = info["region"]
        draft["elements"].append(el)
        touched.append(eid)
        return eid

    links = a.get("links")
    if isinstance(links, str):
        links = [ln.strip() for ln in re.split(r"[\n;；]+", links) if ln.strip()]
    if isinstance(a.get("steps"), list) and a["steps"]:
        seq = [ensure_el(str(s if not isinstance(s, dict) else s.get("id") or s.get("label")))
               for s in a["steps"]]
        ek = _PW_EDGE_MAP.get(str(a.get("edge_kind") or "arrow"), "activate")
        ll = a.get("link_labels") or []
        for i in range(len(seq) - 1):
            draft["relations"].append({
                "from": seq[i], "to": seq[i + 1], "kind": ek,
                **({"label": str(ll[i])} if i < len(ll) and ll[i] else {}),
            })
            touched.append(f"{seq[i]}->{seq[i+1]}")
    if isinstance(links, list):
        for item in links:
            if isinstance(item, dict):
                f = ensure_el(str(item.get("from") or ""))
                t = ensure_el(str(item.get("to") or ""))
                rk = str(item.get("kind") or "activate")
                rk = _PW_EDGE_MAP.get(rk, rk)
                draft["relations"].append({
                    "from": f, "to": t, "kind": rk,
                    **({"label": str(item["label"])} if item.get("label") else {}),
                })
                touched.append(f"{f}->{t}")
            else:
                line = str(item or "").strip()
                body, elab = _split_trailing_label(line)
                parts = _CHAIN_TOKEN_RE.split(body)
                if len(parts) < 3 or len(parts) % 2 == 0:
                    raise StateError(f"pathway chain 语法无法解析：`{line}`")
                prev_id = ensure_el(parts[0].strip())
                for idx in range(1, len(parts), 2):
                    ek_raw, hop_lab = _parse_chain_op(parts[idx])
                    rk = _PW_EDGE_MAP.get(ek_raw, "activate")
                    nxt_id = ensure_el(parts[idx + 1].strip())
                    is_last = idx + 2 >= len(parts)
                    edge_lab = hop_lab or (elab if is_last else "")
                    draft["relations"].append({
                        "from": prev_id, "to": nxt_id, "kind": rk,
                        **({"label": edge_lab} if edge_lab else {}),
                    })
                    touched.append(f"{prev_id}->{nxt_id}")
                    prev_id = nxt_id
    if not touched:
        raise StateError("chain 需要提供非空的 steps 或 links。")
    return touched


def _apply_chain_to_draft(draft: dict, a: dict) -> list[str]:
    """把链式 DSL（links 字符串/数组 或 steps 数组）展开并合入 draft，返回受影响 id。"""
    if str(draft.get("mode") or "diagram") == "pathway":
        return _apply_chain_to_pathway(draft, a)
    if "title" in a:
        draft["title"] = str(a["title"])
    if "direction" in a:
        draft["direction"] = str(a["direction"]).upper()
    if "width_mm" in a:
        draft["width_mm"] = float(a["width_mm"])
    if isinstance(a.get("groups"), list):
        gmap = {str(g.get("id")): g for g in draft["groups"] if g.get("id")}
        for g in a["groups"]:
            if isinstance(g, dict):
                gid = str(g.get("id") or "").strip()
                if not gid:
                    continue
                if gid in gmap:
                    if "label" in g:
                        gmap[gid]["label"] = str(g["label"])
                    if "kind" in g:
                        gmap[gid]["kind"] = str(g["kind"])
                else:
                    ng = {"id": gid, "label": str(g.get("label") or gid),
                          "kind": str(g.get("kind") or "box")}
                    draft["groups"].append(ng)
                    gmap[gid] = ng
            elif str(g).strip():
                gid = str(g).strip()
                if gid not in gmap:
                    ng = {"id": gid, "label": gid, "kind": "box"}
                    draft["groups"].append(ng)
                    gmap[gid] = ng

    used_ids = {str(n.get("id")) for n in draft["nodes"]}
    by_label = {str(n.get("label")): str(n.get("id")) for n in draft["nodes"] if n.get("label")}
    aliases: dict[str, str] = {}
    used_eids = {str(e.get("eid")) for e in draft["edges"]}
    known_groups = {str(g.get("id")) for g in draft["groups"]}
    touched: list[str] = []

    def ensure_node(spec_n: dict) -> str:
        if spec_n.get("exists"):
            return spec_n["id"]
        nid = spec_n["id"]
        if not _ID_RE.match(nid):
            raise StateError(f"节点 id `{nid}` 不合法。")
        icon = str(spec_n.get("icon") or "").strip()
        if icon and icon not in _bio.ICONS:
            raise StateError(f"icon=`{icon}` 不在图元库里。")
        kind = str(spec_n.get("kind") or "process")
        if kind not in _engine.NODE_KINDS:
            raise StateError(f"kind=`{kind}` 不在节点形状库里。")
        grp = str(spec_n.get("group") or "").strip()
        if grp and grp not in known_groups:
            known_groups.add(grp)
            draft["groups"].append({"id": grp, "label": grp, "kind": "box"})
        draft["nodes"].append({
            "id": nid, "label": str(spec_n.get("label") or nid),
            "kind": kind, "group": grp, "icon": icon,
        })
        by_label[str(spec_n.get("label") or nid)] = nid
        touched.append(nid)
        return nid

    steps = a.get("steps")
    links = a.get("links")
    if isinstance(links, str):
        links = [ln.strip() for ln in re.split(r"[\n;；]+", links) if ln.strip()]

    if isinstance(steps, list) and steps:
        seq_ids: list[str] = []
        for s in steps:
            if isinstance(s, dict):
                nid = str(s.get("id") or "").strip()
                if nid and nid in used_ids:
                    seq_ids.append(nid)
                    continue
                nid = nid or _new_id("n", used_ids)
                used_ids.add(nid)
                seq_ids.append(ensure_node({
                    "id": nid, "label": s.get("label") or nid,
                    "kind": s.get("kind") or "process",
                    "group": s.get("group") or "",
                    "icon": s.get("icon") or "",
                    "exists": False,
                }))
            else:
                parsed = _parse_chain_node(str(s), used_ids, by_label, aliases)
                seq_ids.append(ensure_node(parsed))
        edge_kind = str(a.get("edge_kind") or "arrow")
        link_labels = a.get("link_labels") or []
        for i in range(len(seq_ids) - 1):
            eid = _new_id("e", used_eids)
            used_eids.add(eid)
            draft["edges"].append({
                "eid": eid, "from": seq_ids[i], "to": seq_ids[i + 1],
                "label": str(link_labels[i]) if i < len(link_labels) else "",
                "kind": edge_kind,
            })
            touched.append(eid)

    if isinstance(links, list) and links:
        for item in links:
            if isinstance(item, dict):
                f = str(item.get("from") or "").strip()
                t = str(item.get("to") or "").strip()
                if not f or not t:
                    raise StateError("chain.links 对象需要 from 与 to。")
                if f not in used_ids:
                    f = ensure_node(_parse_chain_node(f, used_ids, by_label, aliases))
                if t not in used_ids:
                    t = ensure_node(_parse_chain_node(t, used_ids, by_label, aliases))
                eid = str(item.get("eid") or "").strip() or _new_id("e", used_eids)
                used_eids.add(eid)
                draft["edges"].append({
                    "eid": eid, "from": f, "to": t,
                    "label": str(item.get("label") or ""),
                    "kind": str(item.get("kind") or "arrow"),
                })
                touched.append(eid)
            else:
                line = str(item or "").strip()
                body, elab = _split_trailing_label(line)
                parts = _CHAIN_TOKEN_RE.split(body)
                if len(parts) < 3 or len(parts) % 2 == 0:
                    raise StateError(
                        f"chain 语法无法解析：`{line}`。示例：`A -> B -| C : 抑制` 或 `A -[结合]-> B`")
                prev_id = ensure_node(_parse_chain_node(parts[0].strip(), used_ids, by_label, aliases))
                for idx in range(1, len(parts), 2):
                    op_sym = parts[idx]
                    nxt_tok = parts[idx + 1].strip()
                    ekind, hop_lab = _parse_chain_op(op_sym)
                    nxt_id = ensure_node(_parse_chain_node(nxt_tok, used_ids, by_label, aliases))
                    eid = _new_id("e", used_eids)
                    used_eids.add(eid)
                    is_last = idx + 2 >= len(parts)
                    edge_lab = hop_lab or (elab if is_last else "")
                    draft["edges"].append({
                        "eid": eid, "from": prev_id, "to": nxt_id,
                        "label": edge_lab,
                        "kind": ekind,
                    })
                    touched.append(eid)
                    prev_id = nxt_id

    if not touched:
        raise StateError("chain 需要提供非空的 steps 或 links。")
    return touched


def _diagnose_state(state: dict) -> dict:
    """纯内存诊断当前状态：运行布局 + 工艺审计 + 版面账，给出可执行建议。"""
    gs = gaps(state)
    if hard_gaps(state):
        return {
            "ok": False, "gaps": gs,
            "craft": None, "fit": None, "warnings": [],
            "suggested_ops": [{"op": "describe", "reason": "先修复 hard 结构缺口"}],
            "score": 0,
        }
    mode = str(state.get("mode") or "diagram")
    if mode == "pathway":
        spec = project_spec(state)
        prev = _pathway.preview_layout(spec)
        man = prev["manifest"]
        craft = _craft.audit(man)
        n_fail = sum(1 for i in craft.get("items", []) if i.get("level") == "FAIL")
        n_warn = sum(1 for i in craft.get("items", []) if i.get("level") == "WARN")
        min_pt = float((craft.get("metrics") or {}).get("min_body_pt") or 10.0)
        score = max(0, 100 - n_fail * 25 - n_warn * 8)
        L = prev["L"]
        return {
            "ok": bool(craft.get("ok")) and min_pt >= 5.0,
            "score": score,
            "gaps": gs,
            "craft": craft,
            "fit": {"width_mm": spec["width_mm"], "W": L["W"], "H": L["H"],
                    "placed": {"body_pt_if_placed": min_pt}},
            "warnings": [],
            "suggested_ops": craft.get("suggested_ops") or [],
        }
    spec = project_spec(state)
    hints = compile_hints(state)
    prev = _engine.preview_layout(spec, hints)
    if prev.get("kind") == "diagram-panels":
        craft = _craft.audit({"panels": prev["panels"]})
        warnings = [w for pn in prev["panels"] for w in (pn.get("warnings") or [])]
        panel_pts = [
            float((((pn.get("manifest") or {}).get("fit") or {}).get("placed") or {}).get("body_pt_if_placed") or 10.0)
            for pn in prev["panels"]
        ]
        pt = min(panel_pts) if panel_pts else 10.0
        fit = {"placed": {"body_pt_if_placed": pt}}
    else:
        edge_eids = [str(e.get("eid") or "") for e in (state.get("edges") or [])]
        craft = _craft.audit(prev["manifest"], edge_eids=edge_eids)
        warnings = prev.get("warnings") or []
        fit = prev.get("fit")
        pt = float(((fit or {}).get("placed") or {}).get("body_pt_if_placed") or 10.0)
    n_fail = sum(1 for i in craft.get("items", []) if i.get("level") == "FAIL")
    n_warn = sum(1 for i in craft.get("items", []) if i.get("level") == "WARN")
    score = max(0, 100 - n_fail * 25 - n_warn * 8 - (15 if pt < 5.0 else 0)
                - (5 if warnings else 0))
    return {
        "ok": bool(craft.get("ok")) and pt >= 5.0,
        "score": score,
        "gaps": gs,
        "craft": craft,
        "fit": fit,
        "warnings": warnings,
        "suggested_ops": craft.get("suggested_ops") or [],
    }


def _score_candidate(diag: dict) -> tuple:
    craft = diag.get("craft") or {}
    items = craft.get("items") or []
    n_fail = sum(1 for i in items if i.get("level") == "FAIL")
    n_warn = sum(1 for i in items if i.get("level") == "WARN")
    fit = diag.get("fit") or {}
    pt = float((fit.get("placed") or {}).get("body_pt_if_placed") or 10.0)
    pt_ok = 1 if pt >= 5.5 else 0
    no_warn = 1 if not (diag.get("warnings") or []) else 0
    return (-n_fail, pt_ok, -n_warn, no_warn, round(pt, 2))


def _tune_report(state: dict, best_state: dict, base_diag: dict, best_diag: dict) -> dict:
    return {
        "changed": (_diff(state, best_state) != []),
        "before_score": base_diag.get("score"),
        "after_score": best_diag.get("score"),
        "before_ok": base_diag.get("ok"),
        "after_ok": best_diag.get("ok"),
        "remaining_issues": [
            i for i in (best_diag.get("craft") or {}).get("items", [])
            if i.get("level") in ("FAIL", "WARN")
        ],
        "suggested_ops": best_diag.get("suggested_ops") or [],
    }


def _tune_pathway(state: dict, opts: dict) -> tuple[dict, dict]:
    base_diag = _diagnose_state(state)
    best_state = copy.deepcopy(state)
    best_diag = base_diag
    best_score = _score_candidate(base_diag)
    allow_width = opts.get("allow_width", True)

    cand = copy.deepcopy(state)
    if allow_width:
        for op in (base_diag.get("suggested_ops") or []):
            if op.get("op") == "set_canvas" and op.get("width_mm"):
                cand["width_mm"] = float(op["width_mm"])
                d1 = _diagnose_state(cand)
                sc = _score_candidate(d1)
                if sc > best_score:
                    best_score, best_state, best_diag = sc, copy.deepcopy(cand), d1

    # 若 PW1 仍有前景互压，尝试温和拉开碰撞图元相对坐标
    for _ in range(3):
        items = (best_diag.get("craft") or {}).get("items") or []
        pw1 = next((i for i in items if i.get("id") == "PW1" and i.get("level") == "FAIL"), None)
        if pw1 is None:
            break
        cand = copy.deepcopy(best_state)
        prev = _pathway.preview_layout(project_spec(cand))
        man = prev["manifest"]
        fg = [e for e in (man.get("elements") or [])
              if e.get("layer") != "background" and not e.get("attach")]
        moved = False
        by_id = {str(el.get("id")): el for el in (cand.get("elements") or [])}
        for i in range(len(fg)):
            for j in range(i + 1, len(fg)):
                a, b = fg[i]["box"], fg[j]["box"]
                if min(a[2], b[2]) - max(a[0], b[0]) > 2.0 and min(a[3], b[3]) - max(a[1], b[1]) > 2.0:
                    el_b = by_id.get(str(fg[j]["id"]))
                    if el_b and isinstance(el_b.get("at"), list) and len(el_b["at"]) == 2:
                        u, vv = float(el_b["at"][0]), float(el_b["at"][1])
                        el_b["at"] = [round(u, 3), round(min(0.94, max(0.06, vv + (0.09 if vv < 0.8 else -0.09))), 3)]
                        moved = True
                        break
            if moved:
                break
        if not moved:
            break
        d2 = _diagnose_state(cand)
        sc2 = _score_candidate(d2)
        if sc2 > best_score:
            best_score, best_state, best_diag = sc2, cand, d2
        else:
            break
    return best_state, _tune_report(state, best_state, base_diag, best_diag)


def _tune_panels(state: dict, opts: dict) -> tuple[dict, dict]:
    base_diag = _diagnose_state(state)
    best_state = copy.deepcopy(state)
    best_diag = base_diag
    best_score = _score_candidate(base_diag)
    allow_dir = opts.get("allow_direction", True)
    allow_width = opts.get("allow_width", True)
    panels = state.get("panels") or []
    dirs = ("LR", "TB") if allow_dir else (state.get("direction", "LR"),)
    cols_cands = sorted({max(1, min(int(state.get("cols") or 2), len(panels))),
                         1, min(2, len(panels))})
    for d in dirs:
        for cols in cols_cands:
            cand = copy.deepcopy(state)
            cand["direction"] = d
            cand["cols"] = cols
            for pn in (cand.get("panels") or []):
                if isinstance(pn.get("spec"), dict):
                    pn["spec"]["direction"] = d
            diag = _diagnose_state(cand)
            pt = float(((diag.get("fit") or {}).get("placed") or {}).get("body_pt_if_placed") or 10.0)
            if allow_width and pt < 5.5 and pt > 0.2:
                cur_w = float(cand.get("width_mm") or 180.0)
                cand["width_mm"] = round(max(60.0, cur_w * (5.8 / pt)), 0)
                diag = _diagnose_state(cand)
            sc = _score_candidate(diag)
            if sc > best_score:
                best_score, best_state, best_diag = sc, cand, diag
    return best_state, _tune_report(state, best_state, base_diag, best_diag)


def _tune_draft(state: dict, opts: dict) -> tuple[dict, dict]:
    """在允许范围内尝试 LR/TB、回边 top/bottom、多面板 cols 与 width_mm 贴合，返回 (best_state, report)。"""
    mode = str(state.get("mode") or "diagram")
    if mode == "pathway":
        return _tune_pathway(state, opts)
    if state.get("panels") and not state.get("nodes"):
        return _tune_panels(state, opts)

    base_diag = _diagnose_state(state)
    best_state = copy.deepcopy(state)
    best_diag = base_diag
    best_score = _score_candidate(base_diag)

    allow_dir = opts.get("allow_direction", True)
    allow_width = opts.get("allow_width", True)
    dirs = ("LR", "TB") if allow_dir else (state.get("direction", "LR"),)
    rev_indices = []
    try:
        prev = _engine.preview_layout(project_spec(state), compile_hints(state))
        rev_indices = prev.get("reversed_for_layout") or []
    except Exception:                                      # noqa: BLE001
        pass
    rev_eids = [str(state["edges"][k]["eid"]) for k in rev_indices
                if k < len(state.get("edges") or [])]

    base_route = dict((state.get("hints") or {}).get("route") or {})
    route_variants: list[dict[str, str]] = [base_route]
    if 1 <= len(rev_eids) <= 3:
        for combo in itertools.product(("top", "bottom"), repeat=len(rev_eids)):
            rv = dict(base_route)
            for eid, via in zip(rev_eids, combo):
                rv[eid] = via
            if rv not in route_variants:
                route_variants.append(rv)
    elif len(rev_eids) > 3:
        for via in ("top", "bottom"):
            rv = dict(base_route)
            for eid in rev_eids:
                rv[eid] = via
            if rv not in route_variants:
                route_variants.append(rv)

    for d in dirs:
        for rv in route_variants:
            cand = copy.deepcopy(state)
            cand["direction"] = d
            cand.setdefault("hints", {})["route"] = rv
            diag = _diagnose_state(cand)
            if allow_width and diag.get("fit"):
                req_w = float((diag["fit"]["placed"]["required_1to1_mm"])[0])
                cur_w = float(cand.get("width_mm") or 180.0)
                pt = float(diag["fit"]["placed"]["body_pt_if_placed"])
                if pt < 5.5 or abs(req_w - cur_w) > 15.0:
                    cand["width_mm"] = round(max(60.0, req_w), 0)
                    diag = _diagnose_state(cand)
            sc = _score_candidate(diag)
            if sc > best_score:
                best_score = sc
                best_state = cand
                best_diag = diag

    return best_state, _tune_report(state, best_state, base_diag, best_diag)


GUIDE = """AI 机制图独立操作面（aidiagram）：
1. 发现：catalog 查形状/25种生物图元/8种边语义/pathway图元；patterns 查 10 类 SmartArt 模板。
2. 一站成图与快捷建模：
   - compose {pattern?, params?, mode?, links?, steps?, title?, auto_legend?, auto_tune?, render?}：1 次调用完成建模+图例+调优+出图（支持 pathway 模式 links 自动拓扑排布）。
   - apply_pattern {pattern, params}：实例化经典机制模板（cascade / feedback_loop / cell_signaling / crosstalk / ab_comparison / bio_pathway / pipeline_arch / multiscale / branch_decision / closed_loop）。
   - chain {links:["A -[结合]-> B *[磷酸化]-> C", "C -| A : 抑制"]} 或 {steps:[...]}：一句话建整条通路（支持行内标签与 Mermaid 箭头；pathway 省略 at 时按区带与拓扑自动排布）。
3. 增量编辑：add_node / add_edge / add_group / set_node / set_edge / set_canvas / remove /
   add_element / set_element / add_relation / set_legend / auto_legend / add_panel / set_panel / remove_panel / group / relabel / connect / batch。
4. 视觉诊断与自动调优：
   - diagnose：纯内存跑布局 + 工艺审计（diagram P1~P7 / pathway PW1~PW5），给出 executable suggested_ops。
   - tune：自动评估 LR↔TB、多回边 top/bottom 通道、多面板 cols 与 width_mm 并择优落盘。
5. 读取与出图：describe / inspect / query；snapshot / restore；render 出 SVG + 交互工作台 机制图.html。"""


def _expand(a: dict) -> list[dict] | None:
    op = a.get("op")
    if op == "batch":
        ops = a.get("ops")
        if not isinstance(ops, list) or not ops:
            raise StateError("batch 要给非空 ops 数组。")
        return [dict(o) for o in ops]
    if op == "group":
        ids, gid = a.get("ids"), str(a.get("group") or "").strip()
        if not isinstance(ids, list) or not ids or not gid:
            raise StateError("group 要给 ids 数组与 group 名。")
        return [{"op": "set_node", "id": str(i), "group": gid} for i in ids]
    if op == "relabel":
        targets = a.get("targets")
        if not isinstance(targets, dict) or not targets:
            raise StateError("relabel 要给 targets 对象（id → 新标签）。")
        return [{"op": "set_node", "id": str(k), "label": v}
                for k, v in targets.items()]
    if op == "connect":
        return [{"op": "add_edge", "from": a.get("from"), "to": a.get("to"),
                 "label": a.get("label"), "kind": a.get("kind") or "arrow"}]
    return None


def _parse(action) -> dict:
    if isinstance(action, str):
        try:
            action = json.loads(action)
        except ValueError as ex:
            raise StateError(f"action 不是合法 JSON：{ex}") from ex
    if not isinstance(action, dict):
        raise StateError("action 必须是对象或 JSON 字符串。")
    return copy.deepcopy(action)


def _render_artifacts(state: dict, p: Path, *, out_svg=None, out_html=None,
                      out_arg=None, measure_browser: bool = False) -> dict:
    """统一出图执行器：render 与 compose(render=True) 共用单源。"""
    svg_dest = Path(out_svg) if out_svg else (
        Path(out_arg) if out_arg else p.with_name(_studio.SVG_NAME)
    )
    if svg_dest.suffix.lower() != ".svg":
        svg_dest = svg_dest.with_suffix(".svg")
    spec = project_spec(state)
    mode = str(state.get("mode") or "diagram")
    if mode == "pathway":
        hints: dict = {}
        rep = _pathway.render_pathway(spec, svg_dest)
        craft_rep = _craft.audit(rep.get("layout_manifest") or {})
    else:
        hints = compile_hints(state)
        rep = _engine.render_diagram(spec, svg_dest, hints)
        edge_eids = [str(e.get("eid") or "") for e in (state.get("edges") or [])]
        craft_rep = _craft.audit(rep.get("layout_manifest") or {}, edge_eids=edge_eids)
    gate_rep = _studio.audit_svg_gates(
        svg_dest, layout=rep.get("layout_manifest"),
        try_browser=measure_browser,
    )
    html_dest = Path(out_html) if out_html else svg_dest.with_name(_studio.HTML_NAME)
    st_rep = _studio.render_html(
        state, svg_dest, html_dest,
        craft_rep=craft_rep, gate_rep=gate_rep, render_rep=rep,
    )
    rep_clean = {k: v for k, v in rep.items() if k != "layout_manifest"}
    return {
        "ok": bool(rep.get("ok")),
        "svg": rep.get("svg"),
        "layout": rep.get("layout"),
        "studio_html": st_rep.get("html"),
        "bytes": rep.get("bytes"),
        "checks": rep.get("checks"),
        "warnings": rep.get("warnings") or [],
        "fit": rep.get("fit"),
        "craft": craft_rep,
        "quality": gate_rep,
        "spec": spec,
        "hints": hints,
        "render_report": rep_clean,
    }


def _build_compose_draft(state: dict, a: dict) -> dict:
    """根据 compose 动作参数构建初始语义草稿（支持模板、链式叠加与 pathway 模式）。"""
    pat_name = str(a.get("pattern") or "").strip()
    if pat_name:
        try:
            pat = _patterns.instantiate(pat_name, dict(a.get("params") or {}))
        except _patterns.PatternError as ex:
            raise StateError(str(ex)) from ex
        draft = empty(pat.get("mode", "diagram"))
        draft["checkpoints"] = copy.deepcopy(state.get("checkpoints") or [])
        for k, v in pat.items():
            draft[k] = copy.deepcopy(v)
    elif str(a.get("mode") or "").lower() == "pathway" or a.get("elements"):
        draft = empty("pathway")
        draft["checkpoints"] = copy.deepcopy(state.get("checkpoints") or [])
        if isinstance(a.get("panels"), list):
            draft["panels"] = copy.deepcopy(a["panels"])
        if isinstance(a.get("elements"), list):
            draft["elements"] = copy.deepcopy(a["elements"])
        if isinstance(a.get("relations"), list):
            draft["relations"] = copy.deepcopy(a["relations"])
    else:
        draft = empty("diagram")
        draft["checkpoints"] = copy.deepcopy(state.get("checkpoints") or [])

    for k in ("title", "direction", "width_mm", "cols"):
        if k in a and a[k] not in (None, ""):
            draft[k] = a[k]
    if a.get("direction"):
        draft["direction"] = str(a["direction"]).upper()
    if isinstance(a.get("groups"), list) and draft["mode"] == "diagram":
        gmap = {str(g.get("id")): g for g in draft["groups"] if g.get("id")}
        for g in a["groups"]:
            if isinstance(g, dict) and g.get("id"):
                gid = str(g["id"])
                if gid in gmap:
                    for fk in ("label", "kind"):
                        if fk in g:
                            gmap[gid][fk] = g[fk]
                else:
                    ng = {"id": gid, "label": str(g.get("label") or gid),
                          "kind": str(g.get("kind") or "box")}
                    draft["groups"].append(ng)
                    gmap[gid] = ng
    if isinstance(a.get("legend"), list):
        draft["legend"] = [dict(x) for x in a["legend"] if isinstance(x, dict)]
    if a.get("links") or a.get("steps"):
        _apply_chain_to_draft(
            draft,
            {k: v for k, v in a.items()
             if k in ("links", "steps", "edge_kind", "link_labels", "groups", "panels")},
        )
    if a.get("auto_legend", True) and not draft.get("legend"):
        if draft["mode"] == "pathway":
            if draft.get("elements"):
                draft["legend"] = _synthesize_legend(draft)
        else:
            has_icons = any(n.get("icon") for n in (draft.get("nodes") or []))
            has_special = any(e.get("kind") not in ("arrow", None, "") for e in (draft.get("edges") or []))
            if (has_icons or has_special) and not (draft.get("panels") and not draft.get("nodes")):
                draft["legend"] = _synthesize_legend(draft)
    return draft


def apply(action, path: str | Path = STATE_NAME, *,
          out_svg: str | Path | None = None,
          out_html: str | Path | None = None) -> dict:
    """统一入口：执行任意 AI 机制图动作并返回结构化回执。"""
    p = state_path(path)
    try:
        a = _parse(action)
    except StateError as ex:
        return _result(False, error=str(ex), next="发 {\"op\":\"guide\"} 查看完整参数口径。")
    op = str(a.pop("op") or "").strip()
    if op not in OPS:
        return _result(False, error=f"未知动作 `{op}`（支持：{'、'.join(OPS)}）",
                       ops=list(OPS), next="发 {\"op\":\"guide\"} 查看可用指令。")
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
            return _result(False, op=op, error="REVISION_CONFLICT：状态已被改动",
                           current_revision=state.get("revision", 0),
                           expected_revision=exp_i,
                           next="先 describe / inspect 读新 revision 再重发。")

    # 只读元操作
    if op == "guide":
        return _result(True, op=op, guide=GUIDE, ops=list(OPS),
                       compound_ops=list(COMPOUND_OPS),
                       revision=state.get("revision", 0),
                       next="挑一个 op 发；推荐用 patterns / apply_pattern 或 chain 快速起稿。")
    if op == "catalog":
        return _result(True, op=op, catalog=catalog(),
                       revision=state.get("revision", 0),
                       next="用 add_node(icon=...) / apply_pattern / chain 建模。")
    if op == "patterns":
        return _result(True, op=op, patterns=_patterns.list_patterns(),
                       revision=state.get("revision", 0),
                       next="用 apply_pattern(pattern=..., params=...) 一键实例化。")
    if op == "describe":
        return _result(True, op=op, present=present,
                       revision=state.get("revision", 0),
                       summary=describe_scene(state),
                       detail=describe_scene(state, detailed=True),
                       gaps=gaps(state), scene=_scene_view(state),
                       next="看细节发 inspect(ids=[...])；诊断发 diagnose；出图发 render。")
    if op == "inspect":
        ids = {str(x) for x in (a.get("ids") or [])}
        if not ids:
            return _result(False, op=op, error="inspect 要给 ids 数组。")
        elems = []
        for bucket, key in (("nodes", "id"), ("edges", "eid"), ("groups", "id"),
                            ("panels", "id"), ("elements", "id")):
            for o in state.get(bucket, []):
                if str(o.get(key)) in ids:
                    elems.append({"type": bucket[:-1], "id": o.get(key),
                                  "revision": state.get("revision", 0),
                                  "data": copy.deepcopy(o)})
        found = {str(e["id"]) for e in elems}
        return _result(True, op=op, elements=elems, missing=sorted(ids - found),
                       revision=state.get("revision", 0),
                       next="拿 id 后用 set_node / set_edge / remove 增量修改。")
    if op == "query":
        gs = gaps(state)
        fmt = str(a.pop("response_format", "concise") or "concise")
        return _result(True, op=op, present=present, state=copy.deepcopy(state),
                       state_path=str(p), revision=state.get("revision", 0),
                       gaps=gs, summary=describe_scene(state, detailed=(fmt == "detailed")),
                       response_format=fmt, scene=_scene_view(state),
                       next="改图元用 set_node / set_edge / chain；调优用 tune；出图用 render。")
    if op == "diagnose":
        diag = _diagnose_state(state)
        diag_ok = bool(diag.pop("ok", False))
        return _result(diag_ok, op=op, present=present,
                       revision=state.get("revision", 0), **diag,
                       next="有 suggested_ops 可直接执行，或发 {\"op\":\"tune\"} 自动择优。")

    # 出图
    if op == "render":
        if hard_gaps(state):
            return _result(False, op=op, present=present, state_path=str(p),
                           gaps=gaps(state),
                           error="状态有 hard 缺口，不出图。",
                           next="先按 gaps[].action 修掉 hard 缺口。")
        r_info = _render_artifacts(
            state, p, out_svg=out_svg, out_html=out_html,
            out_arg=a.get("out"),
            measure_browser=bool(a.get("measure_browser", False)),
        )
        r_ok = bool(r_info.pop("ok", False))
        craft_rep = r_info.get("craft") or {}
        sc_sum = describe_scene(state)
        return _result(
            r_ok,
            op=op, present=present, state_path=str(p),
            revision=state.get("revision", 0),
            status=sc_sum,
            summary=sc_sum,
            scene=_scene_view(state),
            receipt={"revision": state.get("revision", 0),
                     "affected": {}, "diff": [], "summary": sc_sum},
            **r_info,
            next=("工艺审计通过，工作台已更新。可用 query 查看当前状态，或用 set_node / set_edge 微调单个图元。"
                  if craft_rep.get("ok")
                  else "工艺审计存在建议项：发 {\"op\":\"tune\"} 自动优化，用 query 查看现状，或用 set_node / set_edge 修改单个图元。"),
        )

    # 版本快照/回滚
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
        back = load(p)
        return _result(True, op=op, checkpoint=label,
                       revision=back.get("revision", 0),
                       checkpoints=[c["id"] for c in back["checkpoints"]],
                       summary=describe_scene(back),
                       next="改坏了发 restore(id=...) 回滚。")

    if op == "restore":
        cid = str(a.get("id") or "").strip()
        cps = state.get("checkpoints") or []
        hit = next((c for c in cps if str(c.get("id")) == cid), None)
        if hit is None:
            return _result(False, op=op, error=f"找不到检查点 `{cid}`",
                           checkpoints=[c.get("id") for c in cps])
        base = copy.deepcopy(hit.get("state") or empty())
        base["checkpoints"] = copy.deepcopy(cps)
        base["revision"] = int(state.get("revision", 0)) + 1
        rep = save(base, p)
        if not rep.get("readback_equal"):
            return _result(False, op=op, error="回滚写后读回不一致")
        back = load(p)
        d = _diff(state, back)
        return _result(True, op=op, restored=cid, revision=back.get("revision", 0),
                       summary=describe_scene(back), diff=d, affected=_affected(d),
                       next="已回滚。")

    # 真原子复合事务
    if op in COMPOUND_OPS:
        try:
            subs = _expand({"op": op, **a}) or []
        except StateError as ex:
            return _result(False, op=op, error=str(ex))
        base = copy.deepcopy(state)
        tmp = p.with_name(p.stem + ".tx" + p.suffix)
        parking = p.with_name(p.stem + ".tx.last" + p.suffix)
        try:
            save(base, tmp)
            for sub in subs:
                r = apply(sub, tmp)
                if not r.get("ok"):
                    return _result(False, op=op, error="事务失败，盘上未变动",
                                   failed_op=sub.get("op"), reason=r.get("error"),
                                   rolled_back=True, revision=base.get("revision", 0))
            final = load(tmp)
            final["revision"] = int(base.get("revision", 0)) + 1
            w = save(final, tmp)
            if not w.get("readback_equal"):
                return _result(False, op=op, error="事务提交前读回不一致",
                               revision=base.get("revision", 0))
            os.replace(tmp, p)
            back = load(p)
        finally:
            if tmp.exists():
                try:
                    os.replace(tmp, parking)
                except OSError:
                    pass
        d = _diff(base, back)
        return _result(True, op=op, revision=back.get("revision", 0),
                       ops_executed=len(subs), affected=_affected(d),
                       diff=d, summary=describe_scene(back),
                       gaps=gaps(back), scene=_scene_view(back),
                       next="事务已提交；发 diagnose 或 render。")

    # 单次修改操作（先在 draft 上修改，检验无硬伤后再落盘）
    bootstrapped = False
    cascade: list[str] = []
    tune_rep: dict | None = None
    try:
        if op == "compose":
            draft = _build_compose_draft(state, a)
            bootstrapped = not present
            if a.get("auto_tune", True) and not hard_gaps(draft):
                draft, tune_rep = _tune_draft(draft, a)
        elif op == "new":
            draft = empty(a.get("mode", "diagram"))
            for k in ("title", "direction", "width_mm", "cols"):
                if k in a:
                    draft[k] = a[k]
            if a.get("panels"):
                draft["panels"] = copy.deepcopy(a["panels"])
            bootstrapped = True
        elif op == "apply_pattern":
            try:
                pat = _patterns.instantiate(a.get("pattern", ""), a.get("params") or {})
            except _patterns.PatternError as ex:
                return _result(False, op=op, error=str(ex),
                               patterns=[x["pattern"] for x in _patterns.list_patterns()])
            draft = empty(pat.get("mode", "diagram"))
            draft["checkpoints"] = copy.deepcopy(state.get("checkpoints") or [])
            for k, v in pat.items():
                draft[k] = copy.deepcopy(v)
            bootstrapped = not present
        else:
            draft = copy.deepcopy(state)
            if not present:
                bootstrapped = True

        if op in ("new", "apply_pattern", "compose"):
            pass
        elif op == "tune":
            if hard_gaps(draft):
                raise StateError("存在 hard 结构缺口，先修好再调优。")
            draft, tune_rep = _tune_draft(draft, a)
            if not tune_rep.get("changed"):
                diag = _diagnose_state(draft)
                return _result(True, op=op, present=present, state_path=str(p),
                               revision=state.get("revision", 0),
                               changed=False, tune=tune_rep,
                               remaining_issues=tune_rep.get("remaining_issues", []),
                               suggested_ops=diag.get("suggested_ops", []),
                               summary=describe_scene(state),
                               next="当前布局已是最优或需改语义标签（见 remaining_issues / suggested_ops）。")
        elif op == "chain":
            _apply_chain_to_draft(draft, a)
        elif op == "add_node":
            used = {str(n.get("id")) for n in draft["nodes"]}
            nid = str(a.get("id") or "").strip() or _new_id("n", used)
            if not _ID_RE.match(nid):
                raise StateError(f"节点 id `{nid}` 含非法字符。")
            icon = str(a.get("icon") or "").strip()
            if icon and icon not in _bio.ICONS:
                raise StateError(
                    f"icon=`{icon}` 不在图元库里（可选：{'、'.join(sorted(_bio.ICONS))}）。")
            draft["nodes"].append({
                "id": nid, "label": str(a.get("label") or nid),
                "kind": str(a.get("kind") or "process"),
                "group": str(a.get("group") or ""), "icon": icon,
            })
        elif op == "add_edge":
            used = {str(e.get("eid")) for e in draft["edges"]}
            eid = str(a.get("eid") or "").strip() or _new_id("e", used)
            draft["edges"].append({
                "eid": eid,
                "from": str(a.get("from") or "").strip(),
                "to": str(a.get("to") or "").strip(),
                "label": str(a.get("label") or ""),
                "kind": str(a.get("kind") or "arrow"),
            })
        elif op == "add_group":
            gid = str(a.get("id") or "").strip()
            if not gid:
                raise StateError("add_group 要给 id。")
            draft["groups"].append({
                "id": gid, "label": str(a.get("label") or gid),
                "kind": str(a.get("kind") or "box"),
            })
        elif op in ("set_node", "set_edge"):
            key, bucket, allowed = (
                ("id", draft["nodes"], ("label", "kind", "group", "icon"))
                if op == "set_node" else
                ("eid", draft["edges"], ("from", "to", "label", "kind")))
            target = str(a.get(key) or "").strip()
            hit = next((o for o in bucket if str(o.get(key)) == target), None)
            if hit is None:
                return _result(False, op=op, error=f"找不到 {key}=`{target}`",
                               present=present, state_path=str(p),
                               next="先 describe / query 拿到真实 id 再改。")
            for k in allowed:
                if k in a:
                    if k == "icon" and str(a[k] or "").strip():
                        if str(a[k]).strip() not in _bio.ICONS:
                            raise StateError(f"icon=`{a[k]}` 不在图元库里。")
                    hit[k] = a[k]
        elif op == "set_canvas":
            for k in ("mode", "title", "direction", "width_mm", "cols"):
                if k in a:
                    draft[k] = a[k]
        elif op == "set_legend":
            items = a.get("legend")
            if not isinstance(items, list):
                raise StateError("set_legend 需要 legend 数组。")
            draft["legend"] = [dict(x) for x in items if isinstance(x, dict)]
        elif op == "auto_legend":
            draft["legend"] = _synthesize_legend(draft)
        elif op == "add_panel":
            pid = str(a.get("id") or _new_id("P", {str(x.get("id")) for x in draft["panels"]})).strip()
            pn = {"id": pid, "label": str(a.get("label") or a.get("title") or pid)}
            if a.get("title"):
                pn["title"] = str(a["title"])
            if a.get("tone"):
                pn["tone"] = str(a["tone"])
            if isinstance(a.get("spec"), dict):
                pn["spec"] = copy.deepcopy(a["spec"])
            draft["panels"].append(pn)
        elif op == "set_panel":
            pid = str(a.get("id") or "").strip()
            hit = next((x for x in draft["panels"] if str(x.get("id")) == pid), None)
            if hit is None:
                raise StateError(f"找不到 panel `{pid}`。")
            for k in ("label", "title", "tone", "spec"):
                if k in a:
                    hit[k] = copy.deepcopy(a[k])
        elif op == "remove_panel":
            pid = str(a.get("id") or "").strip()
            kept = [x for x in draft["panels"] if str(x.get("id")) != pid]
            if len(kept) == len(draft["panels"]):
                raise StateError(f"找不到 panel `{pid}`。")
            draft["panels"] = kept
        elif op == "add_element":
            eid = str(a.get("id") or _new_id("el", {str(e.get("id")) for e in draft["elements"]})).strip()
            draft["elements"].append({
                "id": eid, "kind": str(a.get("kind") or "protein"),
                "label": str(a.get("label") or ""),
                "panel": str(a.get("panel") or ""),
                **({"at": list(a["at"])} if a.get("at") is not None else {}),
                **({"region": str(a["region"])} if a.get("region") else {}),
                **({"host": str(a["host"])} if a.get("host") else {}),
                **({"site": float(a["site"])} if "site" in a else {}),
                **({"tone": a["tone"]} if a.get("tone") else {}),
                **({"variant": a["variant"]} if a.get("variant") else {}),
            })
        elif op == "set_element":
            eid = str(a.get("id") or "").strip()
            hit = next((e for e in draft["elements"] if str(e.get("id")) == eid), None)
            if hit is None:
                raise StateError(f"找不到 element `{eid}`。")
            for k in ("kind", "label", "panel", "at", "region", "host", "site", "tone", "variant"):
                if k in a:
                    hit[k] = a[k]
        elif op == "add_relation":
            draft["relations"].append({
                "from": str(a.get("from") or ""),
                "to": str(a.get("to") or ""),
                "kind": str(a.get("kind") or "activate"),
                **({"label": str(a["label"])} if a.get("label") else {}),
                **({"bend": float(a["bend"])} if "bend" in a else {}),
            })
        elif op == "layout":
            if "direction" in a:
                draft["direction"] = str(a["direction"]).upper()
            hints = dict(draft.get("hints") or {})
            if "order" in a:
                if not isinstance(a["order"], list):
                    raise StateError("layout.order 要给 id 数组")
                hints["order"] = [str(x) for x in a["order"]]
            draft["hints"] = hints
        elif op == "align":
            ids = a.get("ids")
            if not isinstance(ids, list) or len(ids) < 2:
                raise StateError("align 要给至少两个 ids")
            hints = dict(draft.get("hints") or {})
            groups = [list(g) for g in (hints.get("align") or [])]
            groups.append([str(x) for x in ids])
            hints["align"] = groups
            draft["hints"] = hints
        elif op == "route":
            eid = str(a.get("id") or a.get("eid") or "").strip()
            via = str(a.get("via") or "").strip()
            if not eid or via not in ("top", "bottom"):
                raise StateError("route 要给 id（边 eid）与 via ∈ top/bottom")
            if not any(str(e.get("eid")) == eid for e in draft["edges"]):
                raise StateError(f"route 指向不存在的边 `{eid}`")
            hints = dict(draft.get("hints") or {})
            rt = dict(hints.get("route") or {})
            rt[eid] = via
            hints["route"] = rt
            draft["hints"] = hints
        elif op == "remove":
            what = str(a.get("target") or "").strip()
            key, bucket = {
                "node": ("id", draft["nodes"]),
                "edge": ("eid", draft["edges"]),
                "group": ("id", draft["groups"]),
                "element": ("id", draft["elements"]),
            }.get(what, ("", []))
            if not key:
                raise StateError("remove 要给 target ∈ node / edge / group / element。")
            target = str(a.get("id") or a.get("eid") or "").strip()
            kept = [o for o in bucket if str(o.get(key)) != target]
            if len(kept) == len(bucket):
                return _result(False, op=op, error=f"找不到 {what} id=`{target}`",
                               present=present, state_path=str(p))
            bucket_name = {"node": "nodes", "edge": "edges",
                           "group": "groups", "element": "elements"}[what]
            draft[bucket_name] = kept
            if what == "node":
                cascade = [e["eid"] for e in draft["edges"] if target in (e["from"], e["to"])]
                draft["edges"] = [e for e in draft["edges"]
                                  if target not in (e["from"], e["to"])]
            elif what == "group":
                for n in draft["nodes"]:
                    if n.get("group") == target:
                        n["group"] = ""
            elif what == "element":
                draft["relations"] = [r for r in draft["relations"]
                                      if target not in (r.get("from"), r.get("to"))]
    except StateError as ex:
        return _result(False, op=op, error=str(ex), present=present,
                       state_path=str(p))

    gs = gaps(draft)
    blockers = [
        g for g in gs if g["level"] == "hard"
        and (op == "compose" or g["code"] not in ("EMPTY_DIAGRAM", "EMPTY_PANELS"))
    ]
    if blockers:
        return _result(False, op=op, error="动作会造成 hard 结构缺口，整笔未落盘",
                       gaps=gs, present=present, state_path=str(p),
                       revision=state.get("revision", 0),
                       next="盘上状态未被改坏；按 gaps[].action 修正后重发。")
    assert_no_geometry(draft)
    draft["revision"] = int(state.get("revision", 0)) + 1 if present else 1
    rep = save(draft, p)
    if not rep.get("ok") or not rep.get("readback_equal"):
        return _result(False, op=op, error="状态写后读回不一致，已判失败",
                       present=present, state_path=str(p), save=rep)
    back = load(p)
    d = _diff(state, back)
    sc_sum = describe_scene(back)
    aff = _affected(d)
    if op == "compose" and a.get("render", True):
        r_info = _render_artifacts(
            back, p, out_svg=out_svg, out_html=out_html,
            out_arg=a.get("out"),
            measure_browser=bool(a.get("measure_browser", False)),
        )
        r_ok = bool(r_info.pop("ok", False))
        craft_rep = r_info.get("craft") or {}
        return _result(
            r_ok, op=op, present=present, bootstrapped=bootstrapped,
            state_path=str(p), revision=back.get("revision", 0),
            status=sc_sum, summary=sc_sum, gaps=gs, scene=_scene_view(back),
            readback_equal=True, affected=aff, diff=d,
            tune=tune_rep,
            receipt={"revision": back.get("revision", 0),
                     "affected": aff, "diff": d, "summary": sc_sum},
            **r_info,
            next=("一站成图与工艺审计通过，工作台已更新；微调用 set_node / set_edge，查看状态发 query。"
                  if craft_rep.get("ok")
                  else "已生成草稿与工作台，工艺审计尚有建议项：可用 query / set_node / set_edge 或 tune 继续细化。"),
        )
    res = _result(
        True, op=op, present=present, bootstrapped=bootstrapped,
        state_path=str(p), revision=back.get("revision", 0),
        state=back, gaps=gs, cascade_edges=cascade,
        readback_equal=True, affected=aff, diff=d,
        summary=sc_sum, status=sc_sum, scene=_scene_view(back),
        next="可继续增量修改，发 diagnose 检查工艺，或发 render 出图。",
    )
    if tune_rep is not None:
        res["tune"] = tune_rep
        res["changed"] = tune_rep.get("changed", True)
    return res


class Diagram:
    """面向 Python / Agent SDK 的机制图会话封装（绑定工作目录）。"""

    def __init__(self, root: str | Path = ".", state_name: str = STATE_NAME):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / state_name

    def apply(self, action: dict | str) -> dict:
        return apply(
            action, self.state_path,
            out_svg=self.root / _studio.SVG_NAME,
            out_html=self.root / _studio.HTML_NAME,
        )

    @property
    def state(self) -> dict:
        return load(self.state_path)
