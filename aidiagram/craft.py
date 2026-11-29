# -*- coding: utf-8 -*-
"""AI 机制图独立包 · 工艺审计与可执行修法生成器（零第三方依赖）。

不仅告诉 AI「哪里有问题」，还直接产出**可执行的操作指令 (`suggested_ops`)**，
让 AI 或自动调优器（`tune`）能一键修正方向、宽度、回边通道与缺失图例。
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .svg import text_advance_em

_MAX_W_RATIO = 3.4
_MAX_H_RATIO = 3.0
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-_/.%]*")


def _rect_hit(a, b, tol: float = 0.5) -> tuple[float, float]:
    ox = min(a[2], b[2]) - max(a[0], b[0]) - 2 * tol
    oy = min(a[3], b[3]) - max(a[1], b[1]) - 2 * tol
    return ox, oy


def _node_rect(n: dict) -> tuple[float, float, float, float]:
    x, y, w, h = (float(v) for v in n["box"][:4])
    return x, y, x + w, y + h


def _pt_seg_dist(pt: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    vx, vy = b[0] - a[0], b[1] - a[1]
    l2 = vx * vx + vy * vy
    if l2 <= 1e-9:
        return math.hypot(pt[0] - a[0], pt[1] - a[1])
    t = max(0.0, min(1.0, ((pt[0] - a[0]) * vx + (pt[1] - a[1]) * vy) / l2))
    return math.hypot(pt[0] - (a[0] + t * vx), pt[1] - (a[1] + t * vy))


def _seg_rect(p, q, r) -> bool:
    x0, y0 = p
    dx, dy = q[0] - x0, q[1] - y0
    t0, t1 = 0.0, 1.0
    for pn, qn in ((-dx, x0 - r[0]), (dx, r[2] - x0),
                   (-dy, y0 - r[1]), (dy, r[3] - y0)):
        if pn == 0:
            if qn < 0:
                return False
        else:
            t = qn / pn
            if pn < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def _audit_pathway(man: dict) -> dict:
    """pathway 科研通路模式几何工艺审计（PW1~PW4）。"""
    elems = man.get("elements") or []
    rels = man.get("relations") or []
    texts = man.get("texts") or []
    fig = man.get("figure") or {}
    items: list[dict] = []
    suggested_ops: list[dict] = []

    def add(cid: str, name: str, level: str, detail: str, fix: str = "") -> None:
        items.append({"id": cid, "name": name, "level": level,
                      "detail": detail, "fix": fix})

    eb = {str(e.get("id")): [float(v) for v in (e.get("box") or [0, 0, 0, 0])]
          for e in elems if e.get("id")}
    layers = {
        str(e.get("id")): str(
            e.get("layer") or ("background" if e.get("kind") in ("membrane", "organelle", "mito") else "entity")
        )
        for e in elems if e.get("id")
    }
    attaches = {
        str(e.get("id")) for e in elems
        if e.get("attach") or e.get("kind") == "mod"
    }

    # PW1 前景实体互压检查
    fg_ids = [
        str(e.get("id")) for e in elems
        if e.get("id") and layers.get(str(e["id"])) != "background"
        and str(e["id"]) not in attaches
    ]
    pw1_hits: list[str] = []
    for i in range(len(fg_ids)):
        for j in range(i + 1, len(fg_ids)):
            ia, ib = fg_ids[i], fg_ids[j]
            ox, oy = _rect_hit(eb[ia], eb[ib], tol=0.0)
            if ox > 2.0 and oy > 2.0:
                pw1_hits.append(f"{ia} 与 {ib} 重叠 {ox:.0f}×{oy:.0f}px")
    if pw1_hits:
        add("PW1", "前景实体互斥", "FAIL", "；".join(pw1_hits[:4]),
            "拉大拥挤图元的 at 相对坐标间距，或运行 tune 自动微调")
        suggested_ops.append({"op": "tune", "reason": "微调拥挤前景图元间距以消除重叠"})
    else:
        add("PW1", "前景实体互斥", "PASS", f"{len(fg_ids)} 个前景图元无实质重叠")

    # PW2 文字互压与胶囊容纳检查
    pw2_hits: list[str] = []
    tbox_by_id: dict[str, tuple[float, float, float, float]] = {}
    for t in texts:
        tb = t.get("box")
        if tb and len(tb) == 4:
            tbox_by_id[str(t.get("id") or "")] = tuple(float(v) for v in tb)
    t_list = list(texts)
    for i in range(len(t_list)):
        tb1 = t_list[i].get("box")
        if not tb1 or len(tb1) != 4:
            continue
        for j in range(i + 1, len(t_list)):
            tb2 = t_list[j].get("box")
            if not tb2 or len(tb2) != 4:
                continue
            ox, oy = _rect_hit(tb1, tb2, tol=0.0)
            if ox > 2.0 and oy > 2.0:
                pw2_hits.append(
                    f"「{str(t_list[i].get('text') or '')[:10]}」与「{str(t_list[j].get('text') or '')[:10]}」重叠 {ox:.0f}×{oy:.0f}px"
                )
    for e in elems:
        if e.get("text_inside") or e.get("kind") in ("protein", "receptor", "complex"):
            eid = str(e.get("id") or "")
            t = next((x for x in texts if str(x.get("id")) == f"t-{eid}"), None)
            if t and eid in eb:
                adv = text_advance_em(str(t.get("text") or "")) * float(t.get("size") or 10.0)
                cap_w = eb[eid][2] - eb[eid][0] - 8.0
                if adv > cap_w + 2.0:
                    pw2_hits.append(f"胶囊 {eid} 文字宽 {adv:.0f}px > 框容 {cap_w:.0f}px")
    if pw2_hits:
        add("PW2", "文字容纳与互不重叠", "FAIL", "；".join(pw2_hits[:4]),
            "缩短胶囊标签文字或拉大图元间距")
    else:
        add("PW2", "文字容纳与互不重叠", "PASS", f"{len(texts)} 段文字未互压、胶囊装得下")

    # PW3 关系线避障检查
    pw3_hits: list[str] = []
    obstacles = {eid: [b[0] + 2.0, b[1] + 2.0, b[2] - 2.0, b[3] - 2.0]
                 for eid, b in eb.items()
                 if layers.get(eid) != "background" and b[2] - b[0] > 4 and b[3] - b[1] > 4}
    for rk, r in enumerate(rels):
        pts = r.get("points") or []
        ends = {str(r.get("from") or ""), str(r.get("to") or "")}
        for i in range(len(pts) - 1):
            p, q = tuple(pts[i]), tuple(pts[i + 1])
            for eid, ob in obstacles.items():
                if eid in ends:
                    continue
                if _seg_rect(p, q, ob):
                    pw3_hits.append(f"{r.get('from')}→{r.get('to')} 穿过 {eid}")
                    break
        lb = r.get("label_box")
        if lb and len(lb) == 4:
            for j in range(rk + 1, len(rels)):
                lb2 = rels[j].get("label_box")
                if lb2 and len(lb2) == 4:
                    ox, oy = _rect_hit(lb, lb2, tol=0.5)
                    if ox > 0 and oy > 0:
                        pw3_hits.append(f"关系标签「{r.get('label')}」与「{rels[j].get('label')}」互压")
    if not rels:
        add("PW3", "关系线避障", "SKIP", "暂无关系线")
    elif pw3_hits:
        add("PW3", "关系线避障", "FAIL", "；".join(pw3_hits[:4]),
            "调整阻塞节点坐标或调整弧线 bend 使连线绕开无关图元")
    else:
        add("PW3", "关系线避障", "PASS", f"{len(rels)} 条关系线已绕开非端点图元")

    # PW4 物理字号下限 (>= 5.0 pt)
    mm_per_px = float(fig.get("mm_per_px") or 0.0)
    width_mm = float(fig.get("width_mm") or 260.0)
    if not mm_per_px and float(fig.get("width_px") or 0.0) > 0:
        mm_per_px = width_mm / float(fig["width_px"])
    min_pt = 10.0
    if mm_per_px > 0 and texts:
        min_pt = min(float(t.get("size") or 9.0) * mm_per_px * 72.0 / 25.4 for t in texts)
    if min_pt < 5.0:
        need_w = math.ceil(width_mm * (5.5 / max(min_pt, 0.5)))
        add("PW4", "物理字号下限", "FAIL",
            f"按 width_mm={width_mm:g}mm 摆放时最小文字约 {min_pt:.2f}pt < 5.0pt",
            f"把 width_mm 放宽到 ≥{need_w}mm")
        suggested_ops.append({
            "op": "set_canvas", "width_mm": need_w,
            "reason": f"将 width_mm 提高到 {need_w}mm 使最小字号达到 ≥5.5pt",
        })
    else:
        add("PW4", "物理字号下限", "PASS", f"最小物理字号 {min_pt:.2f}pt ≥ 5.0pt")

    # PW5 构图均衡与连通性提示（仅告警 WARN，不阻塞局部草稿）
    pw5_warns: list[str] = []
    if rels:
        deg = {eid: 0 for eid in fg_ids}
        for r in rels:
            if str(r.get("from")) in deg:
                deg[str(r["from"])] += 1
            if str(r.get("to")) in deg:
                deg[str(r["to"])] += 1
        iso = [eid for eid, d in deg.items() if d == 0]
        if iso:
            pw5_warns.append(f"孤立前景元素未接入通路：{', '.join(iso[:4])}")
    if len(fg_ids) >= 4:
        ys = [(eb[eid][1] + eb[eid][3]) / 2 for eid in fg_ids]
        xs = [(eb[eid][0] + eb[eid][2]) / 2 for eid in fg_ids]
        if (max(ys) - min(ys)) < 8.0 and (max(xs) - min(xs)) > 320.0:
            pw5_warns.append(f"{len(fg_ids)} 个前景图元压在同一水平线（y 跨度 {max(ys) - min(ys):.0f}px）")
    if pw5_warns:
        add("PW5", "构图均衡与连通", "WARN", "；".join(pw5_warns),
            "建议用 add_relation 连接孤立元素，或省略 at 改按 region / 拓扑自动分层摆位")
    else:
        add("PW5", "构图均衡与连通", "PASS", f"{len(fg_ids)} 个前景图元连通且空间分布均衡")

    fails = [i for i in items if i["level"] == "FAIL"]
    return {
        "ok": not fails,
        "items": items,
        "must_fix": [i["fix"] for i in fails if i.get("fix")],
        "warns": [i for i in items if i["level"] == "WARN"],
        "suggested_ops": suggested_ops,
        "metrics": {
            "elements": len(elems),
            "relations": len(rels),
            "min_body_pt": round(min_pt, 2),
        },
        "scope": "geometry",
        "honest_limit": "几何口径（PW1~PW5），实测字形与美观度仍结合浏览器实测与审阅",
    }


def audit(layout: str | Path | dict, edge_eids: list[str] | None = None) -> dict:
    """量六条工艺规则 + 版面适配 + 图例契约，并给出机器可执行 `suggested_ops`。"""
    if isinstance(layout, dict):
        man = layout
    else:
        man = json.loads(Path(layout).read_text("utf-8"))
    if man.get("kind") == "pathway":
        return _audit_pathway(man)
    if man.get("panels"):
        items: list[dict] = []
        suggested_ops: list[dict] = []
        for pn in man["panels"]:
            sub = pn.get("manifest")
            if sub is None:
                lp = pn.get("layout") or ""
                sub = (json.loads(Path(lp).read_text("utf-8"))
                       if lp and Path(lp).exists() else None)
            if sub is None:
                items.append({"id": "P0", "name": "panel 清单缺失",
                              "level": "FAIL",
                              "detail": f"panel {pn.get('id')} 的 layout 不在盘上",
                              "fix": "重跑 render。"})
                continue
            sub_res = audit(sub)
            for it in sub_res["items"]:
                it = dict(it)
                it["id"] = f"{pn['id']}/{it['id']}"
                items.append(it)
            suggested_ops.extend(sub_res.get("suggested_ops") or [])
        bad = [i for i in items if i["level"] == "FAIL"]
        return {
            "ok": not bad, "items": items,
            "metrics": {"panels": len(man["panels"])},
            "must_fix": [i["fix"] for i in bad if i.get("fix")],
            "warns": [i for i in items if i["level"] == "WARN"],
            "suggested_ops": suggested_ops,
            "scope": "geometry",
            "honest_limit": "几何口径，未替代浏览器实拍与审美判断",
        }

    nodes = man.get("nodes") or []
    edges = man.get("edges") or []
    comps = man.get("compartments") or []
    direction = str(man.get("direction") or "LR")
    items: list[dict] = []
    suggested_ops: list[dict] = []

    def add(cid: str, name: str, level: str, detail: str, fix: str = "") -> None:
        items.append({"id": cid, "name": name, "level": level,
                      "detail": detail, "fix": fix})

    # P1 配色语义
    by_group: dict[str, set] = {}
    ungrouped: set = set()
    for n in nodes:
        if n.get("group"):
            by_group.setdefault(str(n["group"]), set()).add(str(n["stroke"]))
        else:
            ungrouped.add(str(n["stroke"]))
    bad_g = {g: s for g, s in by_group.items() if len(s) > 1}
    tints = {c for s in by_group.values() for c in s} | ungrouped
    cap = len(by_group) + 2
    if bad_g:
        add("P1", "配色语义", "FAIL",
            f"同一区室出现了多种描边色：{bad_g}",
            "同区室必须同色 —— 颜色表达「在哪」，不表达「第几个」")
    elif len(tints) > cap:
        add("P1", "配色语义", "FAIL",
            f"{len(tints)} 种描边色 > 区室 {len(by_group)} 个 + 2",
            "去掉按序号轮色：未分组节点统一墨色")
    else:
        add("P1", "配色语义", "PASS",
            f"{len(by_group)} 个区室各一色（共 {len(tints)} 色），未分组回落墨色")

    # P2 尺度均衡
    if len(nodes) >= 2:
        ws = [float(n["box"][2]) for n in nodes]
        hs = [float(n["box"][3]) for n in nodes
              if n["kind"] not in ("circle", "decision")]
        wr = max(ws) / min(ws)
        hr = (max(hs) / min(hs)) if len(hs) >= 2 else 1.0
        big = max(nodes, key=lambda n: float(n["box"][2]))
        if wr > _MAX_W_RATIO or hr > _MAX_H_RATIO:
            add("P2", "尺度均衡", "FAIL",
                f"节点宽相差 {wr:.1f} 倍、方框高相差 {hr:.1f} 倍（上限 "
                f"{_MAX_W_RATIO:g}/{_MAX_H_RATIO:g}）；最大的是 "
                f"{big['id']}「{big['label']}」{big['box'][2]:.0f}px",
                "折行或缩短这个标签；必要时拆成两个节点")
            suggested_ops.append({
                "op": "set_node", "id": big["id"],
                "label": str(big["label"])[:12],
                "reason": "缩短过宽节点标签以恢复尺度均衡",
            })
        else:
            add("P2", "尺度均衡", "PASS",
                f"宽 {min(ws):.0f}–{max(ws):.0f}px（{wr:.1f} 倍）、"
                f"方框高 {min(hs):.0f}–{max(hs):.0f}px（{hr:.1f} 倍）"
                if hs else f"宽 {min(ws):.0f}–{max(ws):.0f}px（{wr:.1f} 倍）")

    # P3 折行质量
    bad_wrap: list[str] = []
    for n in nodes:
        lines = [str(x) for x in (n.get("lines") or [])]
        label = str(n.get("label") or "")
        if len(lines) < 2:
            continue
        joined = "".join(lines)
        for w in set(_WORD.findall(label)):
            if w and w not in joined:
                bad_wrap.append(f"{n['id']} 的「{w}」被拆断")
        if len(lines[-1]) == 1 and len(label) > 1:
            bad_wrap.append(f"{n['id']} 末行孤字「{lines[-1]}」")
    if bad_wrap:
        add("P3", "折行质量", "FAIL", "；".join(bad_wrap[:4]),
            "换行要在词与短语边界断，末行不留孤字")
    else:
        add("P3", "折行质量", "PASS",
            f"{sum(1 for n in nodes if len(n.get('lines') or []) > 1)} 个节点折行，"
            "英文词完整、无孤字行")

    # P4 标签压线与归属贴近度
    hits: list[str] = []
    for e in edges:
        lb = e.get("label_box")
        if not lb:
            continue
        self_pts = [tuple(p) for p in (e.get("points") or [])]
        if len(self_pts) >= 2:
            lc = ((lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0)
            md = min(_pt_seg_dist(lc, self_pts[i], self_pts[i + 1])
                     for i in range(len(self_pts) - 1))
            if md > 28.0:
                hits.append(f"「{e['label']}」偏离自身连线 {e['from']}→{e['to']} 达 {md:.0f}px")
        for o in edges:
            if o["k"] == e["k"]:
                continue
            pts = o.get("points") or []
            if any(_seg_rect(tuple(pts[i]), tuple(pts[i + 1]), lb)
                   for i in range(len(pts) - 1)):
                hits.append(f"「{e['label']}」压在 {o['from']}→{o['to']} 的线上")
                break
        for n in nodes:
            ox, oy = _rect_hit(lb, _node_rect(n))
            if ox > 0 and oy > 0:
                hits.append(f"「{e['label']}」压进节点 {n['id']} 框")
                break
    _GROUP_COLOR_SET = {"#2E5A63", "#4C6B52", "#7A5A8E", "#3E6C8C", "#B0813E"}
    for t in (man.get("texts") or []):
        if str(t.get("fill") or "") not in _GROUP_COLOR_SET:
            continue
        sz = float(t.get("size") or 8.5)
        tx = float(t.get("x") or 0.0)
        ty = float(t.get("y") or 0.0)
        tw = text_advance_em(str(t.get("text") or "")) * sz
        anc = str(t.get("anchor") or "middle")
        tx0 = tx - tw / 2 if anc == "middle" else (tx - tw if anc == "end" else tx)
        tb = (tx0, ty - sz * 0.9, tx0 + tw, ty + sz * 0.3)
        for o in edges:
            pts = o.get("points") or []
            if any(_seg_rect(tuple(pts[i]), tuple(pts[i + 1]), tb)
                   for i in range(len(pts) - 1)):
                hits.append(f"区室标题「{t.get('text')}」被 {o['from']}→{o['to']} 穿过")
                break
    for i in range(len(edges)):
        a = edges[i].get("label_box")
        if not a:
            continue
        for j in range(i + 1, len(edges)):
            b = edges[j].get("label_box")
            if not b:
                continue
            ox, oy = _rect_hit(a, b, tol=1.0)
            if ox > 0 and oy > 0:
                hits.append(f"「{edges[i]['label']}」与「{edges[j]['label']}」标签互压 "
                            f"{ox:.0f}×{oy:.0f}px")
    if hits:
        add("P4", "标签压线", "FAIL", "；".join(hits[:4]),
            "缩短这条边标签，或切换 direction（LR↔TB）")
        suggested_ops.append({
            "op": "set_canvas",
            "direction": "TB" if direction == "LR" else "LR",
            "reason": "切换方向以消除边标签碰撞",
        })
    else:
        add("P4", "标签压线", "PASS",
            f"{sum(1 for e in edges if e.get('label_box'))} 个边标签都落在净空里")

    # P5 区室不嵌套
    nests: list[str] = []
    interleaved: list[str] = []
    glayers: dict[str, set] = {}
    for n in nodes:
        if n.get("group") and n.get("layer") is not None:
            glayers.setdefault(str(n["group"]), set()).add(int(n["layer"]))
    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            a, b = comps[i]["box"], comps[j]["box"]
            ox, oy = _rect_hit(a, b, tol=1.0)
            if ox <= 0 or oy <= 0:
                continue
            small = min((a[2] - a[0]) * (a[3] - a[1]),
                        (b[2] - b[0]) * (b[3] - b[1]))
            if small <= 0 or ox * oy / small <= 0.06:
                continue
            ga, gb = comps[i]["id"], comps[j]["id"]
            if glayers.get(ga, set()) & glayers.get(gb, set()):
                interleaved.append(
                    f"{ga} 与 {gb} 共占第 {sorted(glayers[ga] & glayers[gb])[0] + 1} 层"
                    f"（重叠 {ox*oy/small:.0%}）")
            else:
                nests.append(f"{ga} 与 {gb} 重叠 {ox:.0f}×{oy:.0f}px（{ox*oy/small:.0%}）")
    if nests:
        add("P5", "区室不嵌套", "FAIL", "；".join(nests[:3]),
            "同层撞上的两块框需调整成员分组或切换方向")
    elif interleaved:
        add("P5", "区室不嵌套", "WARN", "；".join(interleaved[:3]),
            "区室层序交错：建议调整节点分组或拆成多 panel")
    else:
        add("P5", "区室不嵌套", "PASS", f"{len(comps)} 个区室框无实质重叠")

    # P6 回边不穿节点
    cross_hits: list[str] = []
    cross_eids: list[str] = []
    for e in edges:
        if not e.get("reversed"):
            continue
        pts = [tuple(p) for p in (e.get("points") or [])]
        for n in nodes:
            if n["id"] in (e["from"], e["to"]):
                continue
            if any(_seg_rect(pts[i], pts[i + 1], _node_rect(n))
                   for i in range(len(pts) - 1)):
                cross_hits.append(f"{e['from']}→{e['to']} 穿过节点 {n['id']}")
                if edge_eids and e["k"] < len(edge_eids):
                    cross_eids.append(edge_eids[e["k"]])
                break
    if cross_hits:
        add("P6", "回边不穿节点", "FAIL", "；".join(cross_hits[:3]),
            "给回边设置 route=top 或切换 direction")
        for eid in cross_eids:
            suggested_ops.append({
                "op": "route", "id": eid, "via": "top",
                "reason": "让回边改走上方通道避开节点",
            })
    elif any(e.get("reversed") for e in edges):
        add("P6", "回边不穿节点", "PASS",
            f"{sum(1 for e in edges if e.get('reversed'))} 条回边都不穿节点框")
    else:
        add("P6", "回边不穿节点", "SKIP", "没有回边，这一条无处可量")

    # P7 同对多边平行分离
    pair_map: dict[tuple[str, str], list[dict]] = {}
    for e in edges:
        pair = tuple(sorted((str(e.get("from") or ""), str(e.get("to") or ""))))
        pair_map.setdefault(pair, []).append(e)
    multi_pairs = [es for es in pair_map.values() if len(es) >= 2]
    coincident: list[str] = []
    for es in multi_pairs:
        for i in range(len(es)):
            pi = es[i].get("points") or []
            for j in range(i + 1, len(es)):
                pj = es[j].get("points") or []
                if len(pi) == len(pj) and len(pi) >= 2:
                    max_d = max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(pi, pj))
                    if max_d < 1.5:
                        coincident.append(f"{es[i]['from']}↔{es[i]['to']} 两条边完全重合")
    if coincident:
        add("P7", "多边分离", "FAIL", "；".join(coincident[:3]),
            "同对节点间的多条边需要端口分流，避免线条完全重合")
        suggested_ops.append({"op": "tune", "reason": "分离同对节点上的重合边"})
    elif multi_pairs:
        add("P7", "多边分离", "PASS", f"{len(multi_pairs)} 组同对多边已按端口分流")
    else:
        add("P7", "多边分离", "SKIP", "无同对多边，这一条无需度量")

    # 版面适配合同 & 图例契约（advisory）
    fit = man.get("fit") or {}
    placed_pt = float((fit.get("placed") or {}).get("body_pt_if_placed") or 10.0)
    if placed_pt < 5.2:
        req_mm = (fit.get("placed") or {}).get("required_1to1_mm") or [180.0, 100.0]
        alt = (fit.get("alternatives") or [{}])[0]
        if alt and float(alt.get("body_pt_if_placed") or 0) >= 6.0:
            suggested_ops.append({
                "op": "set_canvas", "direction": alt["direction"],
                "reason": f"切换为 {alt['direction']} 可把摆入字号从 {placed_pt:.1f}pt 提到 {alt['body_pt_if_placed']:.1f}pt",
            })
        else:
            suggested_ops.append({
                "op": "set_canvas", "width_mm": round(float(req_mm[0]), 0),
                "reason": f"把 width_mm 放宽到 {req_mm[0]}mm 避免文字缩到 5pt 以下",
            })
    has_icons = any(n.get("icon") for n in nodes)
    has_special_edges = any(e.get("kind") not in ("arrow", None, "") for e in edges)
    if (has_icons or has_special_edges) and not (man.get("legend") or []):
        suggested_ops.append({
            "op": "auto_legend",
            "reason": "图中使用了生物图元或特殊边语义，建议生成图例交代读图契约",
        })

    fails = [i for i in items if i["level"] == "FAIL"]
    metrics = {
        "colors": len(tints),
        "groups": len(by_group),
        "w_ratio": round(max(float(n["box"][2]) for n in nodes)
                         / min(float(n["box"][2]) for n in nodes), 2) if nodes else 1.0,
        "n_wrapped": sum(1 for n in nodes if len(n.get("lines") or []) > 1),
        "n_reversed": sum(1 for e in edges if e.get("reversed")),
        "body_pt_if_placed": round(placed_pt, 2),
    }
    return {
        "ok": not fails,
        "items": items,
        "must_fix": [i["fix"] for i in fails if i["fix"]],
        "warns": [i for i in items if i["level"] == "WARN"],
        "suggested_ops": suggested_ops,
        "metrics": metrics,
        "scope": "geometry",
        "honest_limit": "几何口径，未替代浏览器实拍与审美判断",
    }
