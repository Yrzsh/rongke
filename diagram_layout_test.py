# -*- coding: utf-8 -*-
"""布局意图判据 —— 核心只有一条：**AI 说了怎么摆，几何必须真的变**。

「配置在场 ≠ 已生效」是本项目踩过最多次的坑。所以这里不量文案、不量
hints 字段在不在，只量 `_layout` 返回的 `polys` / `center` 几何指纹，
以及真出图后的七道门。两个方向都量：空 hints 必须与默认完全一致
（不多画一笔），top 与 bottom 的回边折点必须落在不同侧。
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import caps                                      # noqa: E402
from rongke import diagram_state as S                        # noqa: E402
from rongke import svgdiagram as D                           # noqa: E402
from rongke import svgmeasure as M                           # noqa: E402
from rongke import svgq as Q                                 # noqa: E402
from rongke.deck import text_advance_em                      # noqa: E402
from rongke.tools import ToolRegistry                       # noqa: E402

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


SPEC = {
    "title": "TGF-β/SMAD 通路（含负反馈）", "direction": "LR", "width_mm": 260,
    "nodes": [
        {"id": "lig", "label": "TGF-β 配体", "kind": "entity", "group": "膜"},
        {"id": "rec", "label": "TβRII/TβRI 受体复合物", "kind": "subroutine",
         "group": "膜"},
        {"id": "smad", "label": "SMAD2/3 磷酸化", "kind": "circle",
         "group": "胞质"},
        {"id": "smad7", "label": "SMAD7 抑制因子", "kind": "hexagon",
         "group": "胞质"},
        {"id": "tf", "label": "靶基因转录", "kind": "stadium", "group": "核"},
    ],
    "edges": [
        {"from": "lig", "to": "rec", "label": "结合", "kind": "arrow"},
        {"from": "rec", "to": "smad", "label": "磷酸化", "kind": "arrow"},
        {"from": "smad", "to": "tf", "label": "入核", "kind": "arrow"},
        {"from": "smad7", "to": "rec", "label": "负反馈抑制",
         "kind": "inhibit"},
        {"from": "tf", "to": "smad7", "label": "诱导表达", "kind": "dashed"},
    ],
    "groups": [{"id": "膜", "label": "细胞膜"},
               {"id": "胞质", "label": "细胞质"},
               {"id": "核", "label": "细胞核"}],
}


#: 单层 4 个孤立节点：align 有足够空间重排（复杂通路图每层最多 2 个节点，
#: 本来就相邻，拿它测 align 会变成「没测到伪装成绿」）。
SPEC2 = {
    "title": "对齐用", "direction": "LR", "width_mm": 200,
    "nodes": [{"id": f"n{i}", "label": f"节点{i}"} for i in range(1, 6)],
    "edges": [{"from": "n1", "to": "n5", "label": ""}],
    "groups": [],
}


def layout_of(hints=None, spec=None):
    nodes, edges, _g, direction, _t, _w = D._validate(spec or SPEC)
    le = {k: text_advance_em(e["label"]) for k, e in enumerate(edges)
          if e["label"]}
    return D._layout(nodes, edges, direction, le, hints)


def cross_mean(L, k):
    pts = L["polys"][k]
    return sum(p[1] for p in pts) / len(pts)


with tempfile.TemporaryDirectory(prefix="rk_layout_") as _td:
    TD = pathlib.Path(_td)
    P = TD / "机制图.json"

    # ══ A 意图编译：状态里是稳定 id，出图链认的是边序号 ════════
    print("\n── A 意图编译 ──")
    st = S.empty()
    st["title"] = "通路"
    st["nodes"] = [dict(n) for n in SPEC["nodes"]]
    st["edges"] = [dict(e, eid=f"e{k+1}") for k, e in enumerate(SPEC["edges"])]
    st["groups"] = [dict(g) for g in SPEC["groups"]]
    st["hints"] = {"route": {"e4": "top", "e404": "top"},
                   "align": [["smad", "smad7"]],
                   "order": ["lig", "rec", "smad"]}
    S.save(st, P)
    h = S.compile_hints(S.load(P))
    eq(h["route"], {"3": "top"},
       "A1 eid → 边序号（AI 记稳定 id，不让 AI 记内部索引）")
    eq(h["unresolved"], ["e404"],
       "A2 不存在的边进 unresolved，明说不静默丢")
    eq(h["align"][0], ["lig", "rec", "smad"],
       "A3 layout.order 编成层内相邻约束（不是存个字段装样子）")
    eq(h["route_by_eid"]["e4"], "top", "A3b 回执保留 eid 口径便于 AI 读")

    keys = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                keys.add(str(k))
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(S.load(P))
    truth(keys.isdisjoint(set(S.FORBIDDEN_GEOMETRY_KEYS)),
          "A4 ★ 状态里只有意图，一个坐标键都没有（几何仍由工具算）")

    # ══ B 几何真变（承重：量 polys / center，不量文案）══════════
    print("\n── B 几何指纹 ──")
    L0 = layout_of(None)
    back_k = sorted(L0["back"])[0]
    truth(back_k is not None, "B0 这张图确实有回边（判据前提成立）")
    Lt = layout_of({"route": {str(back_k): "top"}})
    Lb = layout_of({"route": {str(back_k): "bottom"}})
    truth(L0["polys"][back_k] != Lt["polys"][back_k],
          "B1 ★ route=top 真的改了回边折点（不是配置在场）")
    truth(cross_mean(Lt, back_k) < cross_mean(Lb, back_k),
          f"B2 ★ top 走上方 / bottom 走下方（{cross_mean(Lt,back_k):.0f} "
          f"vs {cross_mean(Lb,back_k):.0f}）")
    Lempty = layout_of({})
    eq(Lempty["polys"], L0["polys"],
       "B3 ★ 空 hints 与默认逐点一致（不多画一笔，默认路径零副作用）")
    eq(layout_of({"align": []})["center"], L0["center"],
       "B3b 空 align 也不改变任何中心点")
    Lb0 = layout_of(None, SPEC2)
    Lba = layout_of({"align": [["n4", "n2"]]}, SPEC2)
    truth(any(Lba["center"][i] != Lb0["center"][i]
              for i in ("n1", "n2", "n3", "n4")),
          "B4 ★ align 真的改了层内位置（用单层 4 节点，前提成立）")
    truth(Lba["center"]["n4"][1] < Lba["center"]["n2"][1],
          "B4b ★ 组内按 AI 声明的顺序排（n4 在 n2 上方）")
    eq(layout_of({"align": [["n4", "n2"]]}, SPEC2)["center"] !=
       layout_of(None, SPEC2)["center"], True,
       "B4c 与默认布局确实不同（两方向都量）")
    eq(set(Lt["center"]), set(L0["center"]),
       "B5 意图只改排序权重，不增删任何节点 / 虚节点")
    eq(len(Lt["polys"]), len(L0["polys"]),
       "B5b 边数量不变")

    # ══ C 端到端：真出图 / 质量不退化 / 工具回执 ═══════════════
    print("\n── C 真出图 ──")
    p0, p1 = TD / "plain.svg", TD / "hinted.svg"
    r0 = D.render_diagram(SPEC, p0)
    r1 = D.render_diagram(SPEC, p1, {"route": {"3": "top"}})
    eq((r0["ok"], r1["ok"]), (True, True), "C1 两条路都出图成功")
    man = json.loads(p1.with_suffix(".layout.json").read_text("utf-8"))
    eq(man["hints"], {"route": {"3": "top"}},
       "C2 几何清单读回带生效的 hints（可判定，不是自述）")
    eq(json.loads(p0.with_suffix(".layout.json").read_text("utf-8"))["hints"],
       {}, "C2b 默认路径 manifest 里 hints 为空")
    truth(p0.read_text("utf-8") != p1.read_text("utf-8"),
          "C3 ★ 两份 SVG 字节不同（几何真变落到产物）")
    for tag, p, rep in (("plain", p0, r0), ("hinted", p1, r1)):
        q = Q.audit_svg(p, layout=rep.get("layout"), measured=M.measure(p))
        nonpass = [g["name"] for g in q["gates"]
                   if g["verdict"] not in ("PASS", "NOT APPLICABLE")]
        eq(nonpass, [], f"C4 {tag} 七道门不退化")

    reg = ToolRegistry()
    caps.load_capability_preset("baseline", ctx={"registry": reg})
    t = reg.get("diagram_svg")
    S.apply({"op": "new", "title": "通路"}, P)
    for a in ({"op": "batch", "ops": [
                {"op": "add_node", "id": "a", "label": "配体"},
                {"op": "add_node", "id": "b", "label": "受体"},
                {"op": "add_edge", "from": "a", "to": "b", "label": "结合"},
                {"op": "add_edge", "from": "b", "to": "a", "label": "反馈"}]},
              {"op": "route", "id": "e2", "via": "top"}):
        rr = S.apply(a, P)
        eq(rr["ok"], True, f"C5 {a['op']} 经状态面成功")
    body = json.loads(t.fn(action={"op": "render", "state_path": str(P)},
                           out=str(TD / "tool.svg")))
    eq(body["diagram_state"]["hints"]["route_by_eid"], {"e2": "top"},
       "C6 ★ 工具回包把生效的布局意图回执给 AI（反馈闭环）")
    eq(body["diagram_state"]["hints"]["unresolved"], [],
       "C6b 没有 unresolved")
    plain = json.loads(t.fn(spec={"nodes": [{"id": "x", "label": "X"}]},
                           out=str(TD / "plain_tool.svg")))
    truth("hints" not in plain.get("diagram_state", {}),
          "C7 默认 spec 路径不带 hints 字段（零副作用）")
    # 回归：diagram_svg 顶层透传 direction="TB" 等构图字段不报参数不匹配
    top_call = reg.call("diagram_svg", {
        "direction": "TB",
        "spec": {"nodes": [{"id": "a", "label": "甲"}, {"id": "b", "label": "乙"}],
                 "edges": [{"from": "a", "to": "b"}]},
        "out": str(TD / "top_dir.svg"),
    })
    eq(top_call.ok and json.loads(top_call.result).get("ok"), True,
       "C8 diagram_svg 顶层传 direction='TB' 不报参数不匹配")
    bad_call = reg.call("diagram_svg", {
        "bogus_key": 123,
        "spec": {"nodes": [{"id": "a", "label": "甲"}]},
        "out": str(TD / "bad_top.svg"),
    })
    eq(bad_call.ok, False, "C8b 未知顶层参数如实拦截为参数不匹配")

    # ══ D 兼容 / 在册 ════════════════════════════════════════
    print("\n── D 兼容 ──")
    eq(set(S.project_spec(S.load(P))),
       {"nodes", "edges", "groups", "direction", "title", "width_mm"},
       "D1 project_spec 键集合没变（hints 不塞进 spec）")
    eq(len(caps.always_on_tool_names()), 15,
       "D2 常驻工具仅含在册常驻能力（没借布局意图加工具）")
    rg = (ROOT / "regress.py").read_text(encoding="utf-8")
    truth('T("diagram-layout"' in rg, "D3 本判据已挂进全套回归")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 布局意图判据全部通过")
