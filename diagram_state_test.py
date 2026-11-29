# -*- coding: utf-8 -*-
"""机制图状态面判据 —— 状态单源 / 稳定 id / 可增量 / 默认路径零副作用。

口径同 `litpool_test.py` / `figure_registry_test.py`：真造状态、真落盘、真读回、
真调 `ToolRegistry.call`；短路走模块级单源函数，try/finally 还原。

刻意用**结构判据**（键集合 / 逐字节 diff / 真调后端），不用「在文案里找词」
冒充结构。少数文案判据只量反馈闭环可读性，明说不冒充质量结论。
"""
from __future__ import annotations

import ast
import inspect
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import diagram_state as S                        # noqa: E402
from rongke import svgdiagram as D                           # noqa: E402

_fail = 0


def ok(m):
    print(f"[PASS] {m}")


def bad(m):
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label):
    ok(label) if got == want else bad(f"{label}：期望 {want!r}，实际 {got!r}")


def truth(got, label):
    ok(label) if got else bad(label)


def has(rep, code, label):
    got = [g["code"] for g in rep.get("gaps", [])]
    ok(label) if code in got else bad(f"{label}：期望含 {code}，实际 {got}")


def rev_of(p: pathlib.Path):
    return json.loads(p.read_text(encoding="utf-8"))["revision"]


def disk(p: pathlib.Path):
    return json.loads(p.read_text(encoding="utf-8"))


def keys_deep(obj):
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            out |= keys_deep(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= keys_deep(v)
    return out


with tempfile.TemporaryDirectory(prefix="rk_dstate_") as _td:
    TD = pathlib.Path(_td)
    P = TD / "机制图.json"

    # ══ A 状态单源 / 写后读回 ═════════════════════════════════
    print("\n── A 状态单源与写后逐字节读回 ──")
    e = S.empty()
    eq(set(e), {"schema", "title", "direction", "width_mm", "nodes", "edges",
                "groups", "revision", "checkpoints", "hints"},
       "A1 空状态键集合精确（含 checkpoints 与布局意图 hints；仍不是靠文案找词）")
    eq(e["revision"], 0, "A2 空状态 revision=0")
    truth(keys_deep(e).isdisjoint(set(S.FORBIDDEN_GEOMETRY_KEYS)),
          "A3 状态里一个几何键都没有")
    r = S.save(e, P)
    eq((r["ok"], r.get("readback_equal")), (True, True),
       "A4 save 写后读回一致（不认「写成功」）")
    eq(disk(P), e, "A5 盘上真读回 == 状态对象")
    _o_save = S.save

    def _failed_save(state, path=None):
        """模拟「写后读回不一致」。真负控：apply 必须当场判失败。"""
        return {"ok": False, "readback_equal": False,
                "error": "模拟：盘上内容与状态不符"}
    try:
        S.save = _failed_save
        rr = S.apply({"op": "add_node", "id": "z", "label": "Z"}, P)
        eq(rr["ok"], False,
           "A6 ★ 写后读回不一致 ⇒ apply 判失败（不认「写成功」）")
        truth("save" in rr, "A6b 失败回包保留落盘诊断（结构字段，不靠文案）")
    finally:
        S.save = _o_save
    eq(rev_of(P), 0, "A6c 读回失败的那一笔没改动盘上 revision")
    P.write_text("{broken json", encoding="utf-8")
    eq(S.load(P), S.empty(), "A7 负控 盘上是坏 JSON ⇒ 空状态（读不到≠不符合）")
    P.unlink()

    try:
        S.assert_no_geometry(e)
        ok("A8 正控 干净状态过几何禁入检查")
    except S.StateError:
        bad("A8 正控 干净状态被误拦")
    for k in ("bbox", "x"):
        probe = {"nodes": [{"id": "a", k: 12}]}
        try:
            S.assert_no_geometry(probe)
            bad(f"A9 负控 状态里混进 `{k}` 竟未拦（判据无牙）")
        except S.StateError:
            ok(f"A9 负控 状态里混进 `{k}` 当场被拦")

    # ══ B 稳定 id / 增量 ═════════════════════════════════════
    print("\n── B 稳定 id 与「只改一个图元」 ──")
    r = S.apply({"op": "new", "title": "测试通路"}, P)
    eq((r["ok"], r["revision"], rev_of(P)), (True, 1, 1),
       "B1 new 建空图合法落盘（空图是中间态，不是错误）")
    r1 = S.apply({"op": "add_node", "label": "受体"}, P)
    r2 = S.apply({"op": "add_node", "label": "SMAD7", "kind": "circle"}, P)
    nid1 = r1["state"]["nodes"][0]["id"]
    nid2 = r2["state"]["nodes"][1]["id"]
    eq((nid1, nid2), ("n1", "n2"), "B2 不传 id 时工具自动发稳定 id")
    truth(nid1 != nid2, "B3 两个自动 id 不撞")
    r3 = S.apply({"op": "add_edge", "from": nid1, "to": nid2,
                  "kind": "inhibit", "label": "抑制"}, P)
    eid = r3["state"]["edges"][0]["eid"]
    eq(eid, "e1", "B4 边自动 eid，供单条增删改")
    eq(S.apply({"op": "add_edge", "from": nid2, "to": nid1}, P)
       ["state"]["edges"][1]["eid"], "e2", "B5 第二条边 eid 不撞")

    before = disk(P)
    r = S.apply({"op": "set_node", "id": nid2, "label": "SMAD7 磷酸化"}, P)
    after = disk(P)
    eq(after["nodes"][1]["label"], "SMAD7 磷酸化", "B6 set_node 只改目标 label")
    eq({k: v for k, v in before.items() if k not in ("revision", "nodes")},
       {k: v for k, v in after.items() if k not in ("revision", "nodes")},
       "B7 其余顶层字段逐字节不变（真增量，不是整份重写）")
    eq(before["nodes"][0], after["nodes"][0], "B8 未碰的节点对象完全不变")
    eq(before["edges"], after["edges"], "B9 未碰的边完全不变")
    eq(after["revision"], before["revision"] + 1, "B10 每次写动作 revision +1")
    eq(S.apply({"op": "set_node", "id": "ghost", "label": "X"}, P)["ok"], False,
       "B11 负控 set_node 指向不存在的 id ⇒ 不落盘")
    eq(rev_of(P), after["revision"], "B12 负控之后盘上 revision 没被写坏")
    r = S.apply({"op": "set_edge", "eid": eid, "kind": "dashed"}, P)
    eq((r["state"]["edges"][0]["kind"], r["state"]["edges"][0]["from"]),
       ("dashed", nid1), "B13 set_edge 只改边语义，端点不动")
    r = S.apply({"op": "set_canvas", "direction": "TB", "width_mm": 160}, P)
    eq((r["state"]["direction"], S.project_spec(r["state"])["direction"]),
       ("TB", "TB"), "B14 set_canvas 改的版式进投影 spec")

    # ══ C query / present / gaps ══════════════════════════════
    print("\n── C 「现在有什么」与质量/放行分离 ──")
    q = S.apply({"op": "query"}, P)
    eq((q["ok"], q["present"], q["advisory"]), (True, True, True),
       "C1 query 成功且 advisory（读数不是质量结论）")
    eq({n["id"] for n in q["state"]["nodes"]}, {nid1, nid2},
       "C2 query 回答所有稳定 id")
    eq({x["eid"] for x in q["state"]["edges"]}, {"e1", "e2"},
       "C3 query 回答所有边 id")
    truth("status" in q and "next" in q and "state_path" in q,
          "C4 query 带 status / next / state_path（反馈闭环）")
    S.apply({"op": "add_node", "id": "lonely", "label": "孤立"}, P)
    q2 = S.apply({"op": "query"}, P)
    soft = [g["code"] for g in q2["gaps"] if g["level"] == "soft"]
    truth("ISOLATED_NODE" in soft, "C5 孤立节点报 soft 缺口")
    eq(q2["ok"], True, "C6 ★ soft 缺口不把 query 判失败（质量与放行分离）")
    Q = TD / "另一张图.json"
    qa = S.apply({"op": "query"}, Q)
    eq((qa["present"], Q.exists()), (False, False),
       "C7 没建过状态时 query 如实说 absent，且不偷偷建文件")
    truth("new" in qa["next"], "C8 absent 时 next 给「怎么开始」的指引")

    # ══ D 事务性 / 负控（状态不被写坏）════════════════════════
    print("\n── D 硬伤整笔不落盘 ──")
    base_rev = rev_of(P)

    def rejected(a, code, label):
        r = S.apply(a, P)
        eq(r["ok"], False, f"{label} ⇒ ok=False")
        has(r, code, f"{label} ⇒ 报 {code}")
        eq(rev_of(P), base_rev, f"{label} ⇒ 盘上 revision 未变")
        eq(disk(P), before_disk, f"{label} ⇒ 盘上状态逐字节未变")
        return r

    before_disk = disk(P)
    rejected({"op": "add_edge", "from": nid1, "to": "ghost"},
             "DANGLING_EDGE", "D1 悬空边")
    rejected({"op": "add_node", "id": nid1, "label": "重复"},
             "DUP_NODE_ID", "D2 重复节点 id")
    rejected({"op": "add_edge", "from": nid1, "to": nid1},
             "SELF_LOOP", "D3 自环")
    rejected({"op": "set_node", "id": nid2, "kind": "ghost_shape"},
             "BAD_NODE_KIND", "D4 非法节点形状")
    rejected({"op": "set_canvas", "direction": "DIAGONAL"},
             "BAD_DIRECTION", "D5 非法 direction")
    rejected({"op": "set_canvas", "width_mm": -3},
             "BAD_WIDTH", "D6 非法 width_mm")
    r = S.apply({"op": "render"}, Q)
    eq((r["ok"], [g["code"] for g in r["gaps"] if g["level"] == "hard"]),
       (False, ["EMPTY_DIAGRAM"]), "D7 空图 render 被拦，不投影也不出图")
    truth("spec" not in r, "D8 被拦的 render 回包不带 spec")
    r = S.apply({"op": "fly"}, P)
    eq(r["ok"], False, "D9 未知 op 被拦")
    eq(set(r.get("ops", [])), set(S.OPS), "D10 报错把动作集单源列全")
    r = S.apply("{not json", P)
    eq(r["ok"], False, "D11 坏 JSON 字符串动作被拦")
    eq(S.apply({"op": "remove", "target": "node", "id": "ghost"}, P)["ok"],
       False, "D12 remove 不存在的 id 被拦")

    # ══ E 级联删除 ═══════════════════════════════════════════
    print("\n── E 删一个图元的连带后果 ──")
    S.apply({"op": "add_group", "id": "g1", "label": "胞质"}, P)
    S.apply({"op": "set_node", "id": nid2, "group": "g1"}, P)
    r = S.apply({"op": "remove", "target": "group", "id": "g1"}, P)
    eq([n["group"] for n in r["state"]["nodes"] if n["id"] == nid2], [""],
       "E1 删区室 ⇒ 成员的 group 清空，不留悬空引用")
    r = S.apply({"op": "remove", "target": "node", "id": nid1}, P)
    truth(set(r["cascade_edges"]) == {"e1", "e2"},
          "E2 删节点 ⇒ 关联边按 eid 级联点名")
    truth(all(e["from"] != nid1 and e["to"] != nid1
              for e in r["state"]["edges"]),
          "E3 删节点后盘上无残留悬空边")
    # 补两条新边再测「只删一条」——上面级联把边删空了，
    # 直接拿空表比长度会变成「没测到伪装成绿」。
    S.apply({"op": "add_node", "id": "c", "label": "C"}, P)
    S.apply({"op": "add_node", "id": "d", "label": "D"}, P)
    ra = S.apply({"op": "add_edge", "from": "c", "to": "d"}, P)
    rb = S.apply({"op": "add_edge", "from": "d", "to": "c"}, P)
    ea, eb = ra["state"]["edges"][0]["eid"], rb["state"]["edges"][1]["eid"]
    n_before = len(S.load(P)["edges"])
    r = S.apply({"op": "remove", "target": "edge", "eid": ea}, P)
    eq((len(r["state"]["edges"]), [x["eid"] for x in r["state"]["edges"]]),
       (n_before - 1, [eb]), "E4 remove edge 只删那一条，另一条原样保留")
    r = S.apply({"op": "remove", "target": "edge", "id": eb}, P)
    eq((r["ok"], len(r["state"]["edges"])), (True, 0),
       "E5 remove 也认 id= 写法（键名与 query 回包对齐，AI 不用猜）")

    # ══ F 投影与后端（真调）══════════════════════════════════
    print("\n── F 状态 → spec → 真出图 ──")
    P2 = TD / "干净图.json"
    S.apply({"op": "new", "title": "通路", "direction": "LR"}, P2)
    S.apply({"op": "add_node", "id": "a", "label": "受体"}, P2)
    S.apply({"op": "add_node", "id": "b", "label": "SMAD7", "kind": "circle",
             "group": "胞质"}, P2)
    S.apply({"op": "add_group", "id": "胞质", "label": "胞质"}, P2)
    S.apply({"op": "add_edge", "from": "a", "to": "b", "kind": "inhibit",
             "label": "抑制"}, P2)
    st = S.load(P2)
    spec = S.project_spec(st)
    eq(set(spec), {"nodes", "edges", "groups", "direction", "title",
                   "width_mm"}, "F1 投影 spec 顶层键集合精确")
    eq(set(spec["edges"][0]), {"from", "to", "label", "kind"},
       "F2 ★ 投影剥掉 eid（后端零改动）")
    eq(set(spec["nodes"][0]), {"id", "label", "kind", "group", "icon"},
       "F3 投影节点键集合精确（icon 是插图模式的图元名）")
    eq(set(spec["groups"][0]), {"id", "label", "kind"},
       "F3b 投影区室键集合精确（kind=box/cell 决定膜还是背景块）")
    # F3c–e 插图模式字段走状态面：icon 落盘、投影不丢、写错名字当场报错
    r_icon = S.apply({"op": "add_node", "id": "cd8", "label": "CD8⁺ T cell",
                      "icon": "cell_t"}, P2)
    truth(r_icon["ok"], "F3c add_node 接受 icon（插图模式）")
    truth(any(n.get("icon") == "cell_t" for n in S.load(P2)["nodes"]),
          "F3d icon 落盘并随投影保留")
    r_bad = S.apply({"op": "add_node", "id": "bad", "label": "x",
                     "icon": "cell_ttt"}, P2)
    truth(not r_bad["ok"] and "icon" in str(r_bad.get("error") or ""),
          "F3e 负控 未知 icon 在状态面就报错，不许静默落盘")
    truth(keys_deep(spec).isdisjoint({"schema", "revision", "eid"}),
          "F4 投影不含任何状态内部字段")
    truth(keys_deep(st).isdisjoint(set(S.FORBIDDEN_GEOMETRY_KEYS)),
          "F5 ★ 建完图后状态仍无几何键（几何只在渲染产物里）")
    nodes, edges, groups, direction, title, width = D._validate(spec)
    eq((len(nodes), len(edges), len(groups), direction, title),
       (2, 1, 1, "LR", "通路"), "F6 投影 spec 被真 _validate 接受")
    rr = S.apply({"op": "render"}, P2)
    eq(rr["ok"], True, "F7 render 投影成功")
    out = TD / "clean.svg"
    rep = D.render_diagram(rr["spec"], out)
    eq(rep["ok"], True, "F8 投影 spec 真出 SVG 且结构自检通过")
    truth(out.exists() and (TD / "clean.layout.json").exists(),
          "F9 SVG 与 .layout.json 都真落盘")
    truth(keys_deep(S.load(P2)).isdisjoint(set(S.FORBIDDEN_GEOMETRY_KEYS)),
          "F10 出图后状态仍没被几何污染（layout.json 是旁产物）")

    # ══ G 工具层：真注册 + 真调 ══════════════════════════════
    print("\n── G 在册可见 / 两条入口 / 默认路径零副作用 ──")
    from rongke import caps                                  # noqa: E402
    from rongke.tools import ToolRegistry                   # noqa: E402
    reg = ToolRegistry()
    # ★ 只从**真挂载的活对象**读，绝不 `from rongke.caps_ext import x`：
    # `caps.register` 对同名注册会抛 ValueError，加载器把它记进
    # `_EXTERNAL_ERRORS` ⇒ 该能力静默从常驻名单消失（`typeset.py:976`
    # 已记过这个已知坑，本轮在判据里再踩一次）。读活对象才不认「配置在场」。
    caps.load_capability_preset("baseline", ctx={"registry": reg})
    live = caps.resolve("@external/svg-diagram")
    t = reg.get("diagram_svg")
    truth(t is not None and "diagram_svg" in caps.always_on_tool_names(),
          "G1 diagram_svg 仍是常驻在册工具（没新开工具）")
    truth(live is not None and getattr(live, "ALWAYS_ON", False) is True,
          "G1b 真挂载的类对象也确实是常驻（读回活对象，不认配置在场）")
    eq(tuple(live.ESSENTIAL_TOOLS), ("diagram_svg",),
       "G2 ESSENTIAL_TOOLS 仍恰好 1 个、名字没变")
    eq(len(live.SECTION_TEXTS), 1,
       "G3 SYSTEM 段没多出一段（ACTION_GUIDE 只进工具 schema）")
    sec_text = next(iter(live.SECTION_TEXTS.values()))
    eq(t.parameters["properties"]["spec"]["description"], sec_text,
       "G4 工具 spec 口径 == 挂载段的规格口径（原有段一字未动）")
    truth(all(k in sec_text for k in D.NODE_KINDS),
          "G4b 规格口径仍覆盖全部真实节点形状（单源，不是另抄）")
    eq(set(t.parameters["properties"]), {"spec", "action", "out"},
       "G5 工具 schema 真有 action 入口（结构判据）")
    eq(t.parameters["required"], [],
       "G6 required 不再钉死 spec（否则 action 会被 _missing_required 拦）")
    eq(set(inspect.signature(t.fn).parameters), {"spec", "out", "action"},
       "G7 fn 参数链真读到 action（读回运行时对象，不是扫字符串）")
    act_desc = t.parameters["properties"]["action"]["description"]
    truth(all(op in act_desc for op in S.OPS),
          "G8 动作口径覆盖全部 op（单源，不是另抄一份）")
    eq(act_desc in t.description, True,
       "G8b 工具描述与 action 参数共用同一份口径")
    try:
        t.parameters["properties"]["action"]["description"] = (
            act_desc.replace("set_node", ""))
        truth(not all(op in t.parameters["properties"]["action"]["description"]
                      for op in S.OPS),
              "G9 ★ 从口径里抹掉一个动作 ⇒ 覆盖判据当场翻红（不是恒真）")
    finally:
        t.parameters["properties"]["action"]["description"] = act_desc
    eq(all(op in t.description for op in ("query", "render", "set_node")),
       True, "G10 AI 在工具描述里看得见三个关键动作")

    # 默认路径零副作用：切进一个**空的**隔离子目录，
    # 判「状态文件根本没被创建」。不能拿 TD 当 cwd —— 那里已经有
    # 别的测试写过的 机制图.json，会变成「没测到伪装成绿」。
    _cwd = os.getcwd()
    iso = TD / "default_iso"
    iso.mkdir(exist_ok=True)
    try:
        os.chdir(iso)
        d0 = json.loads(t.fn(spec={"nodes": [{"id": "a", "label": "A"},
                                             {"id": "b", "label": "B"}],
                                  "edges": [{"from": "a", "to": "b"}]},
                             out=str(TD / "default.svg")))
        eq(d0["ok"], True, "G11 默认一次性出图仍成功")
        eq((d0["scope"], all(isinstance(v, bool) for v in d0["checks"].values())),
           ("preview", True), "G12 默认路径 ok/scope/checks 三纪律没被撞坏")
        eq("diagram_state" in d0, False, "G13 默认回包不带状态信息")
        eq((iso / "机制图.json").exists(), False,
           "G14 ★ 默认路径一个字节都不碰状态文件")
    finally:
        os.chdir(_cwd)

    P3 = TD / "工具链.json"

    def call(a):
        tc = reg.call("diagram_svg", {"action": dict(a, state_path=str(P3)),
                                      "out": str(TD / "state.svg")})
        body = json.loads(tc.result) if tc.result else {}
        return tc, body

    tc0, b0 = call({"op": "new", "title": "工具链"})
    eq((tc0.ok, b0.get("ok")), (True, True),
       "G15 ★ 只给 action 真走 ToolRegistry.call 不被必填校验拦（配置在场≠已生效）")
    tc1, b1 = call({"op": "add_node", "id": "a", "label": "受体"})
    tc2, b2 = call({"op": "add_node", "id": "b", "label": "SMAD7"})
    tc3, b3 = call({"op": "add_edge", "from": "a", "to": "b"})
    eq((tc1.ok, tc2.ok, tc3.ok, b3.get("revision")), (True, True, True, 4),
       "G16 状态链经真工具调用逐部落盘")
    tcq, bq = call({"op": "query"})
    eq({n["id"] for n in bq["state"]["nodes"]}, {"a", "b"},
       "G17 经工具调用的 query 真回答「现在有什么」")
    tcs, bs = call({"op": "set_node", "id": "b", "label": "SMAD7-P"})
    eq(bs.get("revision"), 5, "G18 经工具调用只改一个节点")
    tcr, br = call({"op": "render"})
    eq((tcr.ok, br.get("ok"), br.get("scope")), (True, True, "preview"),
       "G19 action=render 从状态真出图")
    eq(set(br["quality"]["gates"]),
       {"font_size_floor", "contrast", "text_containment", "collision",
        "data_fidelity", "font_stack_declared", "glyph_coverage"},
       "G20 ★ 状态面复用同一套七道门，没另开质量口径")
    truth("quality" in br and "next" in br and "audit_scope" in br,
          "G21 质量结论仍走 quality/next/audit_scope")
    eq(all(isinstance(v, bool) for v in br["checks"].values()), True,
       "G22 checks 仍全 bool，没被状态信息污染")
    eq(set(br["diagram_state"]),
       {"path", "revision", "status", "gaps", "present", "hints"},
       "G23 状态信息以 advisory 字段附带，键集合精确（含编译后的布局意图回执）")
    eq(br["diagram_state"]["revision"], 5,
       "G24 回包 revision 与盘上一致")
    truth("query" in br["next"] and "set_node" in br["next"],
          "G25 反馈闭环：next 告诉模型下一步能 query / 只改一个节点")
    bboth = json.loads(t.fn(spec={"nodes": [{"id": "a"}]},
                            action={"op": "query", "state_path": str(P3)},
                            out=str(TD / "both.svg")))
    truth("warning" in bboth and "spec 未使用" in bboth["warning"],
          "G26 两者都给时明说以 action 为准，不静默丢 spec")
    bnone = json.loads(t.fn(out=str(TD / "none.svg")))
    eq(bnone["ok"], False, "G27 两者都没给 ⇒ 明确报错，不空跑")
    eq(set(bnone) >= {"spec_guide", "action_guide", "next"}, True,
       "G28 报错把两份口径都递给模型")

    # ══ H 门数与参数链（AST，不靠文案）══════════════════════
    print("\n── H 没加门 / 没动 SYSTEM 的结构判据 ──")
    hits = 0
    for f in (ROOT / "rongke").rglob("*.py"):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "check"
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "gate"):
                hits += 1
    eq(hits, 1, "H1 ★ 全仓 self.gate.check( 仍只 1 处（没借状态层加硬门）")
    eq(set(inspect.signature(t.fn).parameters) >= {"spec", "action"}, True,
       "H2 参数链上 action 真的到得了 fn（R6 防线：每层都钉）")
    rg = (ROOT / "regress.py").read_text(encoding="utf-8")
    truth('T("diagram-state"' in rg, "H3 本判据已挂进 regress.py 的 TESTS")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 机制图状态面判据全部通过")
