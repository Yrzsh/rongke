# -*- coding: utf-8 -*-
"""AI 机制图独立包 · SmartArt 机制图模板库（patterns）。

人类做 PPT 时不从空白画布一个个拖矩形，而是先选 SmartArt 结构模板再填语义内容。
本模块把常见科研机制图拓扑抽象成参数化模板，AI 一句话即可实例化完整可编辑场景，
随后再用 `set_node` / `set_edge` / `chain` / `tune` 增量微调。
"""
from __future__ import annotations

from typing import Any


class PatternError(ValueError):
    """模板参数不合法。"""


def _norm_step(item: Any, idx: int, default_group: str = "") -> dict:
    if isinstance(item, dict):
        nid = str(item.get("id") or f"s{idx}").strip()
        return {
            "id": nid,
            "label": str(item.get("label") or nid),
            "kind": str(item.get("kind") or "process"),
            "group": str(item.get("group") if "group" in item else default_group),
            "icon": str(item.get("icon") or ""),
        }
    txt = str(item or f"s{idx}").strip()
    return {
        "id": f"s{idx}",
        "label": txt,
        "kind": "process",
        "group": default_group,
        "icon": "",
    }


def _build_cascade(params: dict) -> dict:
    steps = params.get("steps")
    if not isinstance(steps, list) or len(steps) < 2:
        raise PatternError("cascade 模板需要 steps 数组（至少 2 步）。")
    edge_kind = str(params.get("edge_kind") or "arrow")
    link_labels = params.get("link_labels") or []
    nodes = [_norm_step(s, i + 1) for i, s in enumerate(steps)]
    edges = []
    for i in range(len(nodes) - 1):
        lbl = str(link_labels[i]) if i < len(link_labels) else ""
        edges.append({
            "eid": f"e{i + 1}",
            "from": nodes[i]["id"],
            "to": nodes[i + 1]["id"],
            "label": lbl,
            "kind": edge_kind,
        })
    groups = []
    seen_g: set[str] = set()
    for n in nodes:
        g = n["group"]
        if g and g not in seen_g:
            seen_g.add(g)
            groups.append({"id": g, "label": g, "kind": "box"})
    for g in (params.get("groups") or []):
        if isinstance(g, dict) and g.get("id") and g["id"] not in seen_g:
            seen_g.add(g["id"])
            groups.append({"id": g["id"], "label": g.get("label") or g["id"],
                           "kind": g.get("kind") or "box"})
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "信号级联通路"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 180.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {},
    }


def _build_feedback_loop(params: dict) -> dict:
    axis = params.get("axis")
    if not isinstance(axis, list) or len(axis) < 3:
        raise PatternError("feedback_loop 模板需要 axis 数组（至少 3 个主轴节点）。")
    nodes = [_norm_step(s, i + 1) for i, s in enumerate(axis)]
    edges = []
    axis_labels = params.get("axis_labels") or []
    for i in range(len(nodes) - 1):
        edges.append({
            "eid": f"e{i + 1}",
            "from": nodes[i]["id"],
            "to": nodes[i + 1]["id"],
            "label": str(axis_labels[i]) if i < len(axis_labels) else "",
            "kind": "arrow",
        })
    fb_src = str(params.get("feedback_from") or nodes[-1]["id"])
    fb_dst = str(params.get("feedback_to") or nodes[1]["id"])
    fb_reg = params.get("regulator")
    if fb_reg:
        reg_node = _norm_step(fb_reg, len(nodes) + 1)
        nodes.append(reg_node)
        edges.append({
            "eid": f"e{len(edges) + 1}",
            "from": fb_src,
            "to": reg_node["id"],
            "label": str(params.get("induce_label") or "诱导"),
            "kind": str(params.get("induce_kind") or "dashed"),
        })
        fb_src = reg_node["id"]
    fb_eid = f"e{len(edges) + 1}"
    edges.append({
        "eid": fb_eid,
        "from": fb_src,
        "to": fb_dst,
        "label": str(params.get("feedback_label") or "负反馈"),
        "kind": str(params.get("feedback_kind") or "inhibit"),
    })
    via = str(params.get("route_via") or "top")
    if via not in ("top", "bottom"):
        via = "top"
    groups = []
    seen_g: set[str] = set()
    for n in nodes:
        if n["group"] and n["group"] not in seen_g:
            seen_g.add(n["group"])
            groups.append({"id": n["group"], "label": n["group"], "kind": "box"})
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "反馈调控环路"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 220.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {"route": {fb_eid: via}},
    }


def _build_cell_signaling(params: dict) -> dict:
    ligand = params.get("ligand")
    receptor = params.get("receptor")
    cytosol = params.get("cytosol") or []
    nucleus = params.get("nucleus") or []
    if not ligand or not receptor:
        raise PatternError("cell_signaling 模板至少需要 ligand 与 receptor。")
    nodes: list[dict] = []
    groups = [
        {"id": "ext", "label": "胞外区", "kind": "box"},
        {"id": "mem", "label": "细胞膜", "kind": "box"},
        {"id": "cyto", "label": "细胞质",
         "kind": "cell" if params.get("cell_membrane") else "box"},
        {"id": "nuc", "label": "细胞核", "kind": "box"},
    ]
    n_lig = _norm_step(ligand, 1, "ext")
    if not isinstance(ligand, dict):
        n_lig["id"] = "ligand"
        n_lig["kind"] = "terminator"
    n_rec = _norm_step(receptor, 2, "mem")
    if not isinstance(receptor, dict):
        n_rec["id"] = "receptor"
        n_rec["kind"] = "subroutine"
    nodes.extend([n_lig, n_rec])
    cyto_nodes = []
    for i, item in enumerate(cytosol, 1):
        nd = _norm_step(item, i, "cyto")
        if not isinstance(item, dict):
            nd["id"] = f"cyto_{i}"
        cyto_nodes.append(nd)
    nuc_nodes = []
    for i, item in enumerate(nucleus, 1):
        nd = _norm_step(item, i, "nuc")
        if not isinstance(item, dict):
            nd["id"] = f"nuc_{i}"
            nd["kind"] = "stadium"
        nuc_nodes.append(nd)
    nodes.extend(cyto_nodes)
    nodes.extend(nuc_nodes)
    chain_nodes = [n_lig, n_rec] + cyto_nodes + nuc_nodes
    edges = []
    for i in range(len(chain_nodes) - 1):
        kind = "phospho" if (i == 1 and cyto_nodes) else "arrow"
        lbl = "结合" if i == 0 else ("磷酸化" if kind == "phospho" else "")
        edges.append({
            "eid": f"e{i + 1}",
            "from": chain_nodes[i]["id"],
            "to": chain_nodes[i + 1]["id"],
            "label": lbl,
            "kind": kind,
        })
    hints: dict[str, Any] = {}
    fb = params.get("feedback")
    if isinstance(fb, dict) and fb.get("label"):
        fb_id = str(fb.get("id") or "fb_reg")
        nodes.append({
            "id": fb_id, "label": str(fb["label"]),
            "kind": str(fb.get("kind") or "hexagon"),
            "group": "cyto", "icon": str(fb.get("icon") or ""),
        })
        if nuc_nodes:
            edges.append({
                "eid": f"e{len(edges) + 1}",
                "from": nuc_nodes[-1]["id"], "to": fb_id,
                "label": str(fb.get("induce_label") or "诱导"),
                "kind": "dashed",
            })
        fb_eid = f"e{len(edges) + 1}"
        edges.append({
            "eid": fb_eid,
            "from": fb_id, "to": n_rec["id"],
            "label": str(fb.get("effect_label") or "抑制"),
            "kind": str(fb.get("effect_kind") or "inhibit"),
        })
        hints["route"] = {fb_eid: "top"}
    used_groups = {n["group"] for n in nodes if n["group"]}
    groups = [g for g in groups if g["id"] in used_groups]
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "跨膜信号转导机制"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 240.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": hints,
    }


def _build_crosstalk(params: dict) -> dict:
    pa = params.get("pathway_a")
    pb = params.get("pathway_b")
    if not isinstance(pa, list) or len(pa) < 2 or not isinstance(pb, list) or len(pb) < 2:
        raise PatternError("crosstalk 模板需要 pathway_a 与 pathway_b（各至少 2 个节点）。")
    ga = str(params.get("group_a") or "通路 A")
    gb = str(params.get("group_b") or "通路 B")
    nodes_a = [_norm_step(s, i + 1, ga) for i, s in enumerate(pa)]
    for i, n in enumerate(nodes_a):
        if not isinstance(pa[i], dict):
            n["id"] = f"a{i + 1}"
    nodes_b = [_norm_step(s, i + 1, gb) for i, s in enumerate(pb)]
    for i, n in enumerate(nodes_b):
        if not isinstance(pb[i], dict):
            n["id"] = f"b{i + 1}"
    nodes = nodes_a + nodes_b
    edges = []
    for seq in (nodes_a, nodes_b):
        for i in range(len(seq) - 1):
            edges.append({
                "eid": f"e{len(edges) + 1}",
                "from": seq[i]["id"], "to": seq[i + 1]["id"],
                "label": "", "kind": "arrow",
            })
    outcome = params.get("outcome")
    if outcome:
        out_node = _norm_step(outcome, 1, "")
        if not isinstance(outcome, dict):
            out_node["id"] = "outcome"
            out_node["kind"] = "stadium"
        nodes.append(out_node)
        edges.append({"eid": f"e{len(edges) + 1}", "from": nodes_a[-1]["id"],
                      "to": out_node["id"], "label": "", "kind": "arrow"})
        edges.append({"eid": f"e{len(edges) + 1}", "from": nodes_b[-1]["id"],
                      "to": out_node["id"], "label": "", "kind": "arrow"})
    for ct in (params.get("crosstalks") or []):
        if isinstance(ct, dict) and ct.get("from") and ct.get("to"):
            edges.append({
                "eid": f"e{len(edges) + 1}",
                "from": str(ct["from"]), "to": str(ct["to"]),
                "label": str(ct.get("label") or ""),
                "kind": str(ct.get("kind") or "dashed"),
            })
    groups = [{"id": ga, "label": ga, "kind": "box"},
              {"id": gb, "label": gb, "kind": "box"}]
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "双通路交叉调控"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 220.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {},
    }


def _build_ab_comparison(params: dict) -> dict:
    pa = params.get("panel_a")
    pb = params.get("panel_b")
    if not isinstance(pa, dict) or not isinstance(pb, dict):
        raise PatternError("ab_comparison 模板需要 panel_a 与 panel_b 对象。")
    panels = []
    for pid, pn in (("A", pa), ("B", pb)):
        spec = dict(pn.get("spec") or {})
        if not spec.get("nodes"):
            steps = pn.get("steps") or []
            if not steps:
                raise PatternError(f"panel_{pid.lower()} 需提供 spec 或 steps。")
            sub = _build_cascade({
                "steps": steps,
                "edge_kind": pn.get("edge_kind") or "arrow",
                "link_labels": pn.get("link_labels") or [],
                "direction": params.get("direction") or "TB",
            })
            spec = {"nodes": sub["nodes"],
                    "edges": [{k: v for k, v in e.items() if k != "eid"}
                              for e in sub["edges"]],
                    "groups": sub["groups"]}
        panels.append({
            "id": str(pn.get("id") or pid),
            "label": str(pn.get("label") or f"组 {pid}"),
            "spec": spec,
        })
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "对照组与处理组机制比较"),
        "direction": str(params.get("direction") or "TB").upper(),
        "width_mm": float(params.get("width_mm") or 240.0),
        "cols": int(params.get("cols") or 2),
        "nodes": [],
        "edges": [],
        "groups": [],
        "panels": panels,
        "legend": list(params.get("legend") or []),
        "hints": {},
    }


def _build_bio_pathway(params: dict) -> dict:
    panel_title = str(params.get("panel_title") or "细胞与膜信号")
    nuc_title = str(params.get("nuclear_title") or "细胞核转录调控")
    tone = str(params.get("tone") or "sand")
    receptor = str(params.get("receptor") or "RTK 膜受体")
    cyto_protein = str(params.get("cytosol_protein") or "效应激酶")
    complex_label = str(params.get("complex") or "甲基化复合物")
    mrna_label = str(params.get("mrna") or "靶基因 mRNA")
    mod_label = str(params.get("mod") or "m6A")
    nuc_protein = str(params.get("nuclear_protein") or "靶基因启动子")
    elements = [
        {"id": "rec", "kind": "receptor", "panel": "A", "region": "membrane",
         "at": [0.18, 0.25], "tone": "blue", "label": receptor},
        {"id": "eff", "kind": "protein", "panel": "A", "region": "cytosol",
         "at": [0.46, 0.34], "tone": "cyan", "label": cyto_protein},
        {"id": "cpx", "kind": "complex", "panel": "A", "region": "cytosol",
         "at": [0.76, 0.40], "tone": "clay", "label": complex_label},
        {"id": "mod1", "kind": "mod", "panel": "A", "host": "cpx",
         "site": 0.5, "label": mod_label},
        {"id": "rna", "kind": "mrna", "panel": "A", "region": "cytosol",
         "at": [0.76, 0.84], "label": mrna_label},
        {"id": "mito1", "kind": "mito", "panel": "A",
         "at": [0.22, 0.76], "label": "线粒体代谢"},
        {"id": "dna1", "kind": "dna", "panel": "N",
         "at": [0.50, 0.48], "label": nuc_protein},
    ]
    relations = [
        {"from": "rec", "to": "eff", "kind": "activate", "label": "磷酸化激活"},
        {"from": "eff", "to": "cpx", "kind": "phospho", "label": "修饰调控"},
        {"from": "cpx", "to": "rna", "kind": "bind", "label": "m6A 识别"},
        {"from": "mito1", "to": "eff", "kind": "inhibit", "label": "ROS 抑制"},
        {"from": "eff", "to": "dna1", "kind": "transport", "bend": -55, "label": "入核激活"},
    ]
    legend = [
        {"glyph": "receptor", "tone": "blue", "label": "跨膜受体"},
        {"glyph": "complex", "tone": "clay", "label": "蛋白复合物"},
        {"glyph": "mod", "label": f"{mod_label} 修饰"},
        {"relation": "activate", "label": "激活"},
        {"relation": "phospho", "label": "磷酸化"},
        {"relation": "inhibit", "label": "抑制"},
        {"relation": "transport", "label": "入核转运"},
    ]
    return {
        "mode": "pathway",
        "title": str(params.get("title") or "细胞机制通路插图"),
        "width_mm": float(params.get("width_mm") or 200.0),
        "panels": [
            {"id": "A", "title": panel_title, "tone": tone},
            {"id": "N", "title": nuc_title, "tone": "blue"},
        ],
        "elements": elements,
        "relations": relations,
        "nodes": [],
        "edges": [],
        "groups": [],
        "legend": legend,
        "hints": {},
    }


def _build_pipeline_arch(params: dict) -> dict:
    inputs = params.get("inputs") or ["多组学输入"]
    modules = params.get("modules") or []
    outputs = params.get("outputs") or ["机理预测 / 评估"]
    if not isinstance(modules, list) or not modules:
        raise PatternError("pipeline_arch 模板需要非空 modules 数组。")
    if not isinstance(inputs, list):
        inputs = [inputs]
    if not isinstance(outputs, list):
        outputs = [outputs]
    prep = params.get("preprocess")
    core_grp = str(params.get("core_group") or "核心机制模块")
    nodes: list[dict] = []
    edges: list[dict] = []
    in_nodes: list[dict] = []
    for i, item in enumerate(inputs, 1):
        nd = _norm_step(item, i, "输入与表征")
        if not isinstance(item, dict):
            nd["id"] = f"in_{i}"
            nd["kind"] = "database"
        in_nodes.append(nd)
        nodes.append(nd)
    prev_anchor = in_nodes[0]["id"]
    if prep:
        p_node = _norm_step(prep, 1, "输入与表征")
        if not isinstance(prep, dict):
            p_node["id"] = "prep"
            p_node["kind"] = "hexagon"
        nodes.append(p_node)
        for nd in in_nodes:
            edges.append({"eid": f"e{len(edges) + 1}", "from": nd["id"],
                          "to": p_node["id"], "label": "", "kind": "arrow"})
        prev_anchor = p_node["id"]
    mod_nodes: list[dict] = []
    for i, item in enumerate(modules, 1):
        nd = _norm_step(item, i, core_grp)
        if not isinstance(item, dict):
            nd["id"] = f"mod_{i}"
            nd["kind"] = "subroutine" if i == 1 else "process"
        mod_nodes.append(nd)
        nodes.append(nd)
    if prep:
        edges.append({"eid": f"e{len(edges) + 1}", "from": prev_anchor,
                      "to": mod_nodes[0]["id"], "label": "", "kind": "arrow"})
    else:
        for nd in in_nodes:
            edges.append({"eid": f"e{len(edges) + 1}", "from": nd["id"],
                          "to": mod_nodes[0]["id"], "label": "", "kind": "arrow"})
    for i in range(len(mod_nodes) - 1):
        edges.append({"eid": f"e{len(edges) + 1}", "from": mod_nodes[i]["id"],
                      "to": mod_nodes[i + 1]["id"], "label": "", "kind": "arrow"})
    out_nodes: list[dict] = []
    for i, item in enumerate(outputs, 1):
        nd = _norm_step(item, i, "输出与验证")
        if not isinstance(item, dict):
            nd["id"] = f"out_{i}"
            nd["kind"] = "stadium"
        out_nodes.append(nd)
        nodes.append(nd)
        edges.append({"eid": f"e{len(edges) + 1}", "from": mod_nodes[-1]["id"],
                      "to": nd["id"], "label": "", "kind": "arrow"})
    for sk in (params.get("skip_links") or []):
        if isinstance(sk, dict) and sk.get("from") and sk.get("to"):
            edges.append({
                "eid": f"e{len(edges) + 1}",
                "from": str(sk["from"]), "to": str(sk["to"]),
                "label": str(sk.get("label") or "残差/跨层"),
                "kind": str(sk.get("kind") or "dashed"),
            })
    groups = []
    seen_g: set[str] = set()
    for n in nodes:
        if n["group"] and n["group"] not in seen_g:
            seen_g.add(n["group"])
            groups.append({"id": n["group"], "label": n["group"], "kind": "box"})
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "方法与系统架构流程"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 240.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {},
    }


def _build_multiscale(params: dict) -> dict:
    scales = params.get("scales")
    if isinstance(scales, list) and len(scales) >= 2:
        items = scales
    else:
        items = []
        for key, def_icon, def_grp in (
            ("nano_or_mol", "liposome", "分子 / 纳米尺度"),
            ("organelle", "nucleus", "细胞器尺度"),
            ("cellular", "cell_t", "细胞免疫尺度"),
            ("tissue_or_invivo", "tumor", "组织 / 活体表型"),
        ):
            val = params.get(key)
            if not val:
                continue
            nd = _norm_step(val, len(items) + 1, def_grp)
            if not isinstance(val, dict):
                nd["id"] = key.split("_")[0]
                nd["icon"] = def_icon
            elif not nd.get("icon"):
                nd["icon"] = def_icon
            items.append(nd)
    if len(items) < 2:
        raise PatternError("multiscale 模板至少需要 2 个尺度阶段（scales[] 或 nano_or_mol/organelle/cellular/tissue_or_invivo）。")
    nodes = [_norm_step(it, i + 1) if not (isinstance(it, dict) and "id" in it) else {
        "id": str(it["id"]), "label": str(it.get("label") or it["id"]),
        "kind": str(it.get("kind") or "process"),
        "group": str(it.get("group") or ""), "icon": str(it.get("icon") or ""),
    } for i, it in enumerate(items)]
    link_labels = params.get("link_labels") or []
    edges = [{
        "eid": f"e{i + 1}",
        "from": nodes[i]["id"], "to": nodes[i + 1]["id"],
        "label": str(link_labels[i]) if i < len(link_labels) else "",
        "kind": str(params.get("edge_kind") or "arrow"),
    } for i in range(len(nodes) - 1)]
    groups = []
    seen_g: set[str] = set()
    for n in nodes:
        if n["group"] and n["group"] not in seen_g:
            seen_g.add(n["group"])
            groups.append({"id": n["group"], "label": n["group"], "kind": "box"})
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "跨尺度递进机制"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 240.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {},
    }


def _build_branch_decision(params: dict) -> dict:
    switch = params.get("switch")
    branches = params.get("branches")
    if not switch or not isinstance(branches, list) or len(branches) < 2:
        raise PatternError("branch_decision 模板需要 switch 与至少 2 条 branches。")
    nodes: list[dict] = []
    edges: list[dict] = []
    sw_node = _norm_step(switch, 1)
    if not isinstance(switch, dict):
        sw_node["id"] = "switch"
        sw_node["kind"] = "decision"
    elif "kind" not in switch:
        sw_node["kind"] = "decision"
    up = params.get("upstream")
    if up:
        up_list = up if isinstance(up, list) else [up]
        up_nodes = []
        for i, it in enumerate(up_list, 1):
            nd = _norm_step(it, i)
            if not isinstance(it, dict):
                nd["id"] = f"up_{i}"
                nd["kind"] = "terminator" if i == 1 else "process"
            up_nodes.append(nd)
            nodes.append(nd)
        for i in range(len(up_nodes) - 1):
            edges.append({"eid": f"e{len(edges) + 1}", "from": up_nodes[i]["id"],
                          "to": up_nodes[i + 1]["id"], "label": "", "kind": "arrow"})
        edges.append({"eid": f"e{len(edges) + 1}", "from": up_nodes[-1]["id"],
                      "to": sw_node["id"], "label": str(params.get("entry_label") or ""),
                      "kind": "arrow"})
    nodes.append(sw_node)
    for i, br in enumerate(branches, 1):
        if isinstance(br, dict) and "target" in br:
            tgt = _norm_step(br["target"], i)
            if not isinstance(br["target"], dict):
                tgt["id"] = f"br_{i}"
                tgt["kind"] = "stadium"
            cond = str(br.get("condition") or br.get("edge_label") or "")
            ek = str(br.get("edge_kind") or br.get("kind") or "arrow")
            if isinstance(br["target"], dict) and br.get("kind") and "edge_kind" not in br:
                ek = "arrow"
        elif isinstance(br, dict):
            tgt = _norm_step(br, i)
            cond = str(br.get("condition") or br.get("edge_label") or "")
            ek = str(br.get("edge_kind") or "arrow")
        else:
            tgt = _norm_step(br, i)
            tgt["id"] = f"br_{i}"
            tgt["kind"] = "stadium"
            cond, ek = "", "arrow"
        nodes.append(tgt)
        edges.append({"eid": f"e{len(edges) + 1}", "from": sw_node["id"],
                      "to": tgt["id"], "label": cond, "kind": ek})
    groups = []
    seen_g: set[str] = set()
    for n in nodes:
        if n["group"] and n["group"] not in seen_g:
            seen_g.add(n["group"])
            groups.append({"id": n["group"], "label": n["group"], "kind": "box"})
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "分叉判断与调控路径"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 220.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {},
    }


def _build_closed_loop(params: dict) -> dict:
    stages = params.get("stages") or params.get("steps")
    if not isinstance(stages, list) or len(stages) < 2:
        raise PatternError("closed_loop 模板需要 stages 数组（至少 2 个节点）。")
    nodes = [_norm_step(s, i + 1) for i, s in enumerate(stages)]
    stage_labels = params.get("stage_labels") or []
    edges = [{
        "eid": f"e{i + 1}",
        "from": nodes[i]["id"], "to": nodes[i + 1]["id"],
        "label": str(stage_labels[i]) if i < len(stage_labels) else "",
        "kind": str(params.get("forward_kind") or "arrow"),
    } for i in range(len(nodes) - 1)]
    fb_eid = f"e{len(edges) + 1}"
    edges.append({
        "eid": fb_eid,
        "from": nodes[-1]["id"],
        "to": str(params.get("return_to") or nodes[0]["id"]),
        "label": str(params.get("loop_label") or "闭环回授"),
        "kind": str(params.get("loop_kind") or "dashed"),
    })
    via = str(params.get("route_via") or "top")
    if via not in ("top", "bottom"):
        via = "top"
    groups = []
    seen_g: set[str] = set()
    for n in nodes:
        if n["group"] and n["group"] not in seen_g:
            seen_g.add(n["group"])
            groups.append({"id": n["group"], "label": n["group"], "kind": "box"})
    return {
        "mode": "diagram",
        "title": str(params.get("title") or "闭环调节机制"),
        "direction": str(params.get("direction") or "LR").upper(),
        "width_mm": float(params.get("width_mm") or 220.0),
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "legend": list(params.get("legend") or []),
        "hints": {"route": {fb_eid: via}},
    }


PATTERNS = {
    "cascade": {
        "zh": "线性/分支级联通路",
        "mode": "diagram",
        "description": "多步顺序因果/代谢级联（支持各步自定义形状、区室与图元）",
        "params": ["steps(必填数组)", "edge_kind?", "link_labels?", "direction?", "title?"],
        "example": {"op": "apply_pattern", "pattern": "cascade",
                    "params": {"title": "经典级联", "steps": ["刺激", "信号传递", "效应表达"]}},
        "builder": _build_cascade,
    },
    "feedback_loop": {
        "zh": "带反馈环路的调控轴",
        "mode": "diagram",
        "description": "主轴激活 + 下游诱导调节因子 + 顶部/底部通道反馈回溯",
        "params": ["axis(必填≥3步)", "regulator?", "feedback_label?", "feedback_kind?", "route_via?"],
        "example": {"op": "apply_pattern", "pattern": "feedback_loop",
                    "params": {"axis": ["配体", "受体", "激酶", "靶基因"],
                               "regulator": {"id": "inh", "label": "抑制因子", "kind": "hexagon"},
                               "feedback_kind": "inhibit"}},
        "builder": _build_feedback_loop,
    },
    "cell_signaling": {
        "zh": "跨膜细胞信号转导",
        "mode": "diagram",
        "description": "胞外配体 → 膜受体 → 胞质级联（可选细胞膜）→ 核内转录（可选负反馈）",
        "params": ["ligand(必填)", "receptor(必填)", "cytosol[]", "nucleus[]", "cell_membrane?", "feedback?"],
        "example": {"op": "apply_pattern", "pattern": "cell_signaling",
                    "params": {"ligand": "TGF-β", "receptor": "TβRII/I",
                               "cytosol": ["SMAD2/3"], "nucleus": ["靶基因"]}},
        "builder": _build_cell_signaling,
    },
    "crosstalk": {
        "zh": "双通路交叉调控",
        "mode": "diagram",
        "description": "两条平行通路并排 + 跨通路 crosstalk 关系 + 可选共同下游结局",
        "params": ["pathway_a(必填)", "pathway_b(必填)", "crosstalks?", "outcome?"],
        "example": {"op": "apply_pattern", "pattern": "crosstalk",
                    "params": {"pathway_a": ["A1", "A2"], "pathway_b": ["B1", "B2"],
                               "crosstalks": [{"from": "a1", "to": "b2", "kind": "inhibit"}]}},
        "builder": _build_crosstalk,
    },
    "ab_comparison": {
        "zh": "A/B 多面板对照机制图",
        "mode": "diagram",
        "description": "多 panel（如正常 vs 疾病、对照 vs 给药）并排组图",
        "params": ["panel_a(必填)", "panel_b(必填)", "cols?", "direction?", "title?"],
        "example": {"op": "apply_pattern", "pattern": "ab_comparison",
                    "params": {"panel_a": {"label": "对照组", "steps": ["正常信号", "稳态"]},
                               "panel_b": {"label": "处理组", "steps": ["药物干预", "表型改善"]}}},
        "builder": _build_ab_comparison,
    },
    "bio_pathway": {
        "zh": "细胞区室插图（pathway 模式）",
        "mode": "pathway",
        "description": "磷脂双层膜 + 跨膜受体 + 细胞核虚线轮廓 + mRNA/修饰点 + 转运弧线",
        "params": ["receptor?", "cytosol_protein?", "mrna?", "mod?", "nuclear_protein?", "tone?"],
        "example": {"op": "apply_pattern", "pattern": "bio_pathway",
                    "params": {"receptor": "METTL3/受体", "mrna": "SLC7A11 mRNA"}},
        "builder": _build_bio_pathway,
    },
    "pipeline_arch": {
        "zh": "方法与系统架构流程",
        "mode": "diagram",
        "description": "多输入数据 → 预处理 → 核心模块区室 → 输出验证 + 残差/跨层跳跃连线",
        "params": ["inputs?", "preprocess?", "modules(必填)", "outputs?", "skip_links?", "core_group?"],
        "example": {"op": "apply_pattern", "pattern": "pipeline_arch",
                    "params": {"inputs": ["转录组", "临床表型"], "preprocess": "特征归一化",
                               "modules": ["编码器", "融合推理"], "outputs": ["预后风险"]}},
        "builder": _build_pipeline_arch,
    },
    "multiscale": {
        "zh": "跨尺度递进机制",
        "mode": "diagram",
        "description": "纳米/分子 → 细胞器 → 细胞免疫 → 组织/活体表型（自动配生物图元与分区）",
        "params": ["scales[] 或 nano_or_mol / organelle / cellular / tissue_or_invivo", "link_labels?"],
        "example": {"op": "apply_pattern", "pattern": "multiscale",
                    "params": {"nano_or_mol": "LNP-mRNA", "organelle": "细胞核转录",
                               "cellular": "CD8+ T 活化", "tissue_or_invivo": "抑瘤效应"}},
        "builder": _build_multiscale,
    },
    "branch_decision": {
        "zh": "分叉判断与调控路径",
        "mode": "diagram",
        "description": "上游信号 → 菱形条件开关 → 多分支结局表型与边标签",
        "params": ["upstream?", "switch(必填)", "branches(必填≥2)", "entry_label?"],
        "example": {"op": "apply_pattern", "pattern": "branch_decision",
                    "params": {"upstream": "应激刺激", "switch": "p53 激活水平",
                               "branches": [{"condition": "低", "target": "周期阻滞"},
                                            {"condition": "高", "target": "细胞凋亡"}]}},
        "builder": _build_branch_decision,
    },
    "closed_loop": {
        "zh": "闭环调节机制",
        "mode": "diagram",
        "description": "主轴周期阶段 + 末级经上方/下方通道闭合回授到起点",
        "params": ["stages(必填≥2)", "stage_labels?", "loop_label?", "loop_kind?", "route_via?"],
        "example": {"op": "apply_pattern", "pattern": "closed_loop",
                    "params": {"stages": ["状态感知", "控制律", "执行器"],
                               "loop_label": "测量反馈"}},
        "builder": _build_closed_loop,
    },
}


def list_patterns() -> list[dict]:
    """返回给 AI 看的模板清单（含参数口径与调用示例，不含内部 builder 函数）。"""
    return [{
        "pattern": k,
        "zh": v["zh"],
        "mode": v["mode"],
        "description": v["description"],
        "params": v["params"],
        "example": v["example"],
    } for k, v in PATTERNS.items()]


def instantiate(name: str, params: dict | None = None) -> dict:
    """实例化模板为完整可编辑场景字典。"""
    key = str(name or "").strip()
    meta = PATTERNS.get(key)
    if meta is None:
        raise PatternError(
            f"未知模板 `{key}`（可选：{'、'.join(sorted(PATTERNS))}）。")
    return meta["builder"](dict(params or {}))
