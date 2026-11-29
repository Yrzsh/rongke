# -*- coding: utf-8 -*-
"""科研通路插图判据 —— 先钉**品类**，再钉质量与操作面。

用户 2026-11-12 给的参考图说明：机制图不是「圆角矩形节点 + 直线箭头 +
自动分层」，而是磷脂双层膜、细胞核轮廓、蛋白胶囊、波浪线 mRNA、修饰点、
按细胞区室摆位、低饱和论文色板分区。这里不用文案判品类，直接量规格结构、
SVG 图元形态与七道门。
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import pathway as P                              # noqa: E402
from rongke import svgdiagram as D                           # noqa: E402
from rongke import svgq as Q                                 # noqa: E402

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


with tempfile.TemporaryDirectory(prefix="rk_pathway_") as _td:
    TD = pathlib.Path(_td)
    spec = P.demo_spec()
    out = TD / "pathway.svg"

    # ══ A 品类：图元语汇 / 色板 / 规格结构 ══════════════════════
    print("\n── A 品类 ──")
    eq(set(P.GLYPHS), {"panel", "membrane", "organelle", "protein",
                       "mrna", "mod", "molecule", "label"},
       "A1 图元单源：全是具象生物对象，没有 circle/hexagon/decision 这种抽象节点")
    eq(set(P.RELATIONS), {"activate", "inhibit", "indirect", "transport"},
       "A2 关系线型含弧形转运 / T 形抑制 / 虚线间接")
    eq(set(P.PALETTE), {"sand", "blush", "blue", "clay", "cyan", "violet"},
       "A3 论文级低饱和 6 色板在册")
    eq(P.PALETTE["sand"], "#F6F4D7", "A3b 色值与参考图色卡一致")
    truth("nodes" not in spec and "edges" not in spec,
          "A4 ★ 规格里没有 nodes/edges —— 结构上就不是节点-边框图")
    kinds = {e["kind"] for e in spec["elements"]}
    truth({"membrane", "organelle", "protein", "mrna", "mod", "molecule"} <= kinds,
          "A5 示例把六类科研图元都用上了")
    truth(all(isinstance(e.get("at"), list) and len(e["at"]) == 2
              for e in spec["elements"]),
          "A6 AI 只声明相对位置 at，不给像素坐标")
    truth("arrow" not in P.SPEC_GUIDE and "自动分层" not in P.SPEC_GUIDE,
          "A7 规格口径不引导 AI 写箭头/分层（口径单源）")

    # ══ B 真出图 / 写后读回 / 图元形态 ═════════════════════════
    print("\n── B 出图与读回 ──")
    rep = P.render_pathway(spec, out)
    eq(rep["ok"], True, "B1 出图成功")
    truth(all(rep["checks"].values()), "B2 结构自检全过（含写后逐字节读回）")
    svg = out.read_text("utf-8")
    eq(svg == out.read_text("utf-8"), True, "B2b 盘上内容可再次读回")
    man = json.loads(out.with_suffix(".layout.json").read_text("utf-8"))
    eq(man["backend"], "native-pathway", "B3 几何清单标明后端品类")
    eq(len(man["elements"]), len(spec["elements"]),
       "B3b 清单逐图元读回，数量一致")
    eq(man["n_marks"], len(man["marks"]), "B3c mark 数与声明一致")
    eq(len([p for p in spec["panels"]]), svg.count('class="panel"'),
       "B4 两个淡色区室面板都真画出来（第二个面板宽度为 0 的那次 bug）")
    truth(svg.count("<circle") >= 20,
          "B5 磷脂双层圆头阵列在 SVG 里（≥20 个圆）")
    truth("<polyline" in svg and "stroke-dasharray" in svg,
          "B6 波浪线 mRNA 与虚线细胞器轮廓都在")
    truth(svg.count("<polygon") >= 3, "B7 箭头三角形在（激活关系）")
    truth("A · 脂质代谢" in svg and "B · m6A" in svg,
          "B8 A/B 分区标题上屏")

    # ══ C 质量门：浏览器实测 ══════════════════════════════════
    print("\n── C 质量门 ──")
    try:
        from rongke import svgmeasure as M                   # noqa: E402
        m = M.measure(out)
    except Exception as ex:                                  # noqa: BLE001
        print(f"[SKIP] C1 浏览器量不到：{type(ex).__name__}: {ex}")
        m = {"ok": False}
    if m.get("ok"):
        q = Q.audit_svg(out, layout=rep["layout"], measured=m)
        eq(q["tier"], "measured", "C1 浏览器量到全部文字 ⇒ 实测级")
        eq(q["not_auditable"], [], "C2 没有「审不了」的门")
        eq(q["blocking"], [], "C3 ★ 七道门无 blocking")
        eq([g["name"] for g in q["gates"] if g["verdict"] != "PASS"], [],
           "C3b 七道门逐道 PASS")
    else:
        print("[SKIP] C1–C3 浏览器缺席，如实标注，不冒充通过")

    # ══ D 给 AI 的操作面：单图元 + 回执 + 事务回滚 ═════════════
    print("\n── D 图元级操作面 ──")
    sc = P.Scene("测试通路")
    r = sc.apply({"op": "new", "panels": [{"id": "A", "title": "区室 A",
                                           "tone": "sand"}]})
    eq(r["ok"], True, "D1 new 建场景")
    r = sc.apply({"op": "add_element",
                  "id": "p1", "kind": "protein", "label": "受体",
                  "panel": "A", "at": [0.3, 0.3]})
    eq(r["ok"], True, "D2 add_element 成功")
    eq(r["affected"], ["p1"], "D2b 回执只点名被加的那个图元")
    truth(bool(r["diff"]) and "revision" in r and "summary" in r,
          "D2c 回执带 diff/revision/summary（AI 拿它接着改）")
    rev = r["revision"]
    r = sc.apply({"op": "set_element", "id": "p1", "label": "RTK 受体"})
    eq(r["affected"], ["p1"], "D3 set_element 只改一个图元")
    eq(sc.state["elements"][0]["label"], "RTK 受体", "D3b 改动真落进状态")
    eq(r["revision"], rev + 1, "D3c revision 递增")
    before = json.dumps(sc.state, sort_keys=True, ensure_ascii=False)
    bad_r = sc.apply({"op": "add_element", "id": "p2", "kind": "ghost_shape",
                      "panel": "A", "at": [0.5, 0.5]})
    eq(bad_r["ok"], False, "D4 负控 非法图元种类被拦")
    eq(json.dumps(sc.state, sort_keys=True, ensure_ascii=False), before,
       "D4b ★ 失败整笔回滚，状态逐字节不变")
    q = sc.apply({"op": "query"})
    eq({e["id"] for e in q["state"]["elements"]}, {"p1"},
       "D5 query 回答「现在有什么」")
    rr = sc.apply({"op": "render", "out": str(TD / "scene.svg")})
    eq(rr["ok"], True, "D6 从场景状态真出图")
    d = sc.apply({"op": "describe"})
    truth({"glyphs", "palette", "guide", "summary"} <= set(d),
          "D7 describe 按需给口径（渐进式披露）")

    # ══ E 没跑偏：旧品类与工具数都没动 ════════════════════════
    print("\n── E 边界 ──")
    truth("membrane" not in D.NODE_KINDS and "protein" not in D.NODE_KINDS,
          "E1 ★ 没往旧自动分层后端塞新形状（两条线分开，不再混）")
    from rongke import caps                                  # noqa: E402
    eq(len(caps.always_on_tool_names()), 15,
       "E2 常驻工具仅含在册常驻能力（没借新品类加工具）")
    rg = (ROOT / "regress.py").read_text(encoding="utf-8")
    truth('T("pathway"' in rg, "E3 本判据已挂进全套回归")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 科研通路插图判据全部通过")
