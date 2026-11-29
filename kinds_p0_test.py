# -*- coding: utf-8 -*-
"""P0 第一批新增种类的**承重判据**（2026-11-11）。

目录说「已交付」不算数，工具描述里写了也不算数。这里只认两件事：
  ① 每种新种类真的被渲染出来，且 SVG 里有该种类专属的**几何结构**；
  ② 不同种类产出**互不相同**的结构（否则就是悄悄 fallback 成老图型）。

刻意不用「tooltip 里有没有那句话」当主判据 —— 那是措辞断言，改个文案就恒真。
量的是 mark 元素种类 / 个数 / 多边形顶点 / 线段 / 矩形堆叠关系这些几何事实。

同时钉住三条容易退化的边界：
  · 新增组合形状不能让 `svgq` 七道门的 data_fidelity 误数节点；
  · 改完门之后门**还得有牙**（删掉一个节点必须当场红）；
  · 红灯（libsbgn / CSL）的种类不许被顺手接进内核。
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
from collections import Counter
from xml.etree import ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import catalogs as K                              # noqa: E402
from rongke import svgdiagram as D                             # noqa: E402
from rongke import svgplot as P                                # noqa: E402
from rongke import svgq as Q                                   # noqa: E402
from rongke.caps_ext import svg_diagram as SDG                 # noqa: E402
from rongke.loop import PLOT_SVG_SCHEMA                        # noqa: E402

_fail = 0
PASS: list[str] = []


def ok(m):
    PASS.append(m)
    print(f"[PASS] {m}")


def bad(m):
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label):
    ok(label) if got == want else bad(f"{label}：期望 {want!r}，实际 {got!r}")


def truth(got, label, extra=""):
    ok(label) if got else bad(f"{label} {extra}")


NS = "{http://www.w3.org/2000/svg}"


def _tag(e):
    return e.tag.replace(NS, "")


def structure(path: pathlib.Path) -> dict:
    """读回 SVG 的几何结构事实（不是措辞）。"""
    root = ET.parse(path).getroot()
    marks = Counter(_tag(e) for e in root.iter() if e.get("class") == "mark")
    frames = Counter(_tag(e) for e in root.iter() if e.get("class") == "frame")
    lines = sum(1 for e in root.iter() if _tag(e) == "line")
    polys = [len((e.get("points") or "").split()) for e in root.iter()
             if _tag(e) == "polygon" and e.get("class") == "mark"]
    # 组合形状的端盖走 frame，也必须量顶点数：否则竖立圆柱（6 点椭圆盖）
    # 与横放圆柱（4 点菱形盖）在指纹上会撞成同一种形状。
    frame_polys = [len((e.get("points") or "").split()) for e in root.iter()
                   if _tag(e) == "polygon" and e.get("class") == "frame"]
    opac = any("fill-opacity" in e.attrib for e in root.iter())
    rxs = sorted({e.get("rx") for e in root.iter()
                  if _tag(e) == "rect" and e.get("rx")})
    rects = [(round(float(e.get("x", 0)), 1), round(float(e.get("y", 0)), 1),
              round(float(e.get("width", 0)), 1),
              round(float(e.get("height", 0)), 1))
             for e in root.iter()
             if _tag(e) == "rect" and e.get("class") == "mark"]
    return {"marks": dict(marks), "frames": dict(frames), "lines": lines,
            "polys": sorted(polys), "frame_polys": sorted(frame_polys),
            "opacity": opac, "rxs": rxs, "rects": rects}


def fingerprint(s: dict) -> tuple:
    return (tuple(sorted(s["marks"].items())),
            tuple(sorted(s["frames"].items())),
            bool(s["lines"] > 0), s["opacity"],
            tuple(sorted(set(s["polys"]))),
            tuple(sorted(set(s["frame_polys"]))), tuple(s["rxs"]))


WORK = pathlib.Path(tempfile.mkdtemp(prefix="rk_kinds_p0_"))

# 每个 x 有 6 次观测（2 组 × 3 重复）⇒ 误差棒的 sd 真的大于 0，
# 而不是退化成一条零长度线段。
ROWS = []
for i, xv in enumerate("ABCDEF"):
    for rep in range(3):
        for gi, g in enumerate(("对照组", "处理组")):
            ROWS.append({"批次": xv, "组别": g,
                         "转化率": 20 + i * 5 + gi * 8 + rep * 2})
BASE = {"x": "批次", "y": "转化率", "group": "组别",
        "title": "P0 新图型对照", "xlabel": "批次", "ylabel": "转化率",
        "width_mm": 89, "height_mm": 58, "table": "demo.csv"}

print("── 1. 五种新图型：真渲染 + 专属几何结构 ──")
NEW_PLOTS = ("area", "stacked_bar", "errorbar", "errorband", "dotplot")
plot_struct: dict[str, dict] = {}
for kind in NEW_PLOTS:
    out = WORK / f"{kind}.svg"
    rep = P.render_svg(ROWS, dict(BASE, kind=kind), out)
    eq(rep["ok"] and all(rep["checks"].values()), True,
       f"1.{kind} 出图且结构自检全绿")
    plot_struct[kind] = structure(out)

s = plot_struct["area"]
truth(s["marks"].get("polygon", 0) >= 1 and s["opacity"]
      and any(n >= 5 for n in s["polys"]),
      "1.area 有填充多边形（折线 + 基线两点），不是普通折线",
      str(s["marks"]))
s = plot_struct["stacked_bar"]
stacked = any(abs(a[0] - b[0]) < 0.5
              and abs((a[1] + a[3]) - b[1]) < 1.0
              for a in s["rects"] for b in s["rects"] if a is not b)
truth(s["marks"].get("rect", 0) >= 2 and stacked,
      "1.stacked_bar 存在同一 x 上上下相接的柱段（真堆叠）",
      f"rects={len(s['rects'])}")
s = plot_struct["errorbar"]
truth(s["lines"] >= 18 and s["marks"].get("circle", 0) == 6,
      "1.errorbar 每个类别都有竖线 + 两端帽 + 均值点（sd>0 真画出来）",
      f"lines={s['lines']} circles={s['marks'].get('circle')}")
s = plot_struct["errorband"]
truth(s["marks"].get("polygon", 0) >= 1 and s["opacity"]
      and any(n >= 4 for n in s["polys"]),
      "1.errorband 有上下边界组成的带状多边形",
      f"polys={s['polys']}")
s = plot_struct["dotplot"]
eq(s["marks"].get("circle", 0), len(ROWS),
   "1.dotplot 每个观测点都画出来了（点数 = 数据行数）")
eq(s["marks"].get("rect", 0), 0, "1.dotplot 没有偷偷画成柱图")

fps = {k: fingerprint(v) for k, v in plot_struct.items()}
eq(len(set(fps.values())), len(NEW_PLOTS),
   "★ 五种新图型的结构指纹互不相同（没有悄悄 fallback 成同一种）")

print("\n── 2. 打红面：判据不是恒真 ──")
bar_out = WORK / "bar.svg"
P.render_svg(ROWS, dict(BASE, kind="bar"), bar_out)
bar_s = structure(bar_out)
truth(not (bar_s["marks"].get("polygon", 0) >= 1 and bar_s["opacity"]),
      "2.1 拿老 bar 图冒充 area ⇒ area 结构特征不成立")
truth(not (bar_s["lines"] >= 18 and bar_s["marks"].get("circle", 0) == 6),
      "2.2 拿老 bar 图冒充 errorbar ⇒ 端帽特征不成立")
try:
    P.render_svg(ROWS, dict(BASE, kind="not_a_kind"), WORK / "x.svg")
    bad("2.3 未知图型应当抛错")
except P.SVGPlotError:
    ok("2.3 未知图型明确报错，不静默 fallback")
_o_kinds = P.SUPPORTED_KINDS
try:
    P.SUPPORTED_KINDS = tuple(k for k in _o_kinds if k != "area")
    try:
        P.render_svg(ROWS, dict(BASE, kind="area"), WORK / "x2.svg")
        bad("2.4 短路掉枚举里的 area ⇒ 仍能画（说明分支硬编码绕过校验）")
    except P.SVGPlotError:
        ok("2.4 ★ 短路掉枚举种类 ⇒ 渲染当场被拦（枚举在承重）")
finally:
    P.SUPPORTED_KINDS = _o_kinds

print("\n── 3. 六种新节点形状：真渲染 + 七道门不退化 ──")
NEW_NODES = ("database", "circle", "hexagon", "subroutine", "stadium", "cylinder")
node_struct: dict[str, dict] = {}
for kind in NEW_NODES:
    spec = {"nodes": [{"id": "a", "label": "样本数据集", "kind": kind},
                      {"id": "b", "label": "结果", "kind": "process"}],
            "edges": [{"from": "a", "to": "b", "kind": "arrow"}],
            "title": "形状对照", "direction": "LR"}
    out = WORK / f"node_{kind}.svg"
    rep = D.render_diagram(spec, out)
    q = Q.audit_svg(out)
    eq(rep["ok"] and all(rep["checks"].values()), True,
       f"3.{kind} 机制图出图且结构自检全绿")
    eq(q["fix_before_delivery"], [],
       f"3.{kind} svgq 七道门无必修项（加种类没让质量退化）")
    node_struct[kind] = structure(out)
    raw = out.read_text(encoding="utf-8")
    truth("样本数据集" in raw, f"3.{kind} 节点标签真上屏（写后读回）")

nfps = {k: fingerprint(v) for k, v in node_struct.items()}
eq(len(set(nfps.values())), len(NEW_NODES),
   "★ 六种新形状的结构指纹互不相同（不是都画成同一个矩形）")
for k, s in node_struct.items():
    truth(sum(s["marks"].values()) >= 1,
          f"3.{k} 至少有 1 个主形状 mark（没被整块丢掉）")

print("\n── 4. data_fidelity 门：覆盖面扩了，但牙还在 ──")
out = WORK / "node_circle.svg"
doc = Q.read_svg(out)
gate = Q._gate_data_fidelity(doc)
eq(gate["verdict"] if isinstance(gate, dict) else gate.verdict, "PASS",
   "4.1 正圆节点被算进节点数，data_fidelity PASS")
shapes = [m for m in doc["marks"] if m["tag"] in ("rect", "polygon", "circle")]
trimmed = dict(doc, marks=[m for m in doc["marks"] if m is not shapes[0]])
g2 = Q._gate_data_fidelity(trimmed)
v2 = g2["verdict"] if isinstance(g2, dict) else g2.verdict
eq(v2, "FIX BEFORE DELIVERY",
   "4.2 ★ 删掉一个节点主形状 ⇒ 门当场翻红（改门没把它改软）")
try:
    D.render_diagram({"nodes": [{"id": "a", "label": "x", "kind": "nope"}],
                      "edges": []}, WORK / "x3.svg")
    bad("4.3 未知节点形状应当抛错")
except D.DiagramError:
    ok("4.3 未知节点形状明确报错，不静默画成矩形")

print("\n── 5. 工具描述与真实枚举一致（AI 真看得见新种类）──")
kind_desc = PLOT_SVG_SCHEMA["properties"]["kind"]["description"]
covers = lambda d, ks: all(k in d for k in ks)          # noqa: E731
eq(covers(kind_desc, P.SUPPORTED_KINDS), True,
   "5.1 plot_svg 工具描述含全部真实图型（AI 看得见新种类）")
eq(covers(SDG.SPEC_GUIDE, D.NODE_KINDS), True,
   "5.2 diagram_svg 的 SPEC_GUIDE 含全部真实节点形状")
truth(" / ".join(P.SUPPORTED_KINDS) in kind_desc,
      "5.3 图型清单是 SUPPORTED_KINDS 拼出来的单源，不是另抄一份")
eq(covers(kind_desc.replace("area", ""), P.SUPPORTED_KINDS), False,
   "5.4 ★ 从描述里抹掉一种 ⇒ 覆盖判据当场翻红（不是恒真）")
_o_nodes = D.NODE_KINDS
try:
    D.NODE_KINDS = _o_nodes + ("ghost_shape",)
    eq(covers(SDG.SPEC_GUIDE, D.NODE_KINDS), False,
       "5.5 ★ 枚举多出一种而描述没跟 ⇒ 覆盖判据当场翻红")
finally:
    D.NODE_KINDS = _o_nodes

print("\n── 6. 目录与许可防线 ──")
eq(K.verify_delivered("svgplot", P.SUPPORTED_KINDS)["ok"], True,
   "6.1 标 done 的 5 种图型都在真实枚举里")
eq(K.verify_delivered("svgdiagram", D.NODE_KINDS)["ok"], True,
   "6.2 标 done 的 6 种形状都在真实枚举里")
eq(K.delivery_license_ok()["ok"], True, "6.3 已交付种类许可全绿")
red = [i for i in K.list_kinds("svgdiagram")
       if i["source"] == "libsbgn"]
eq(all(i["status"] == "planned" for i in red), True,
   "6.4 红灯来源（libsbgn NOASSERTION）的边语义仍是 planned，没被顺手接进来")
yellow = [i for i in K.list_kinds("typeset") if i["source"] == "csl"]
eq(all(i["status"] == "planned" for i in yellow), True,
   "6.5 CSL（CC BY-SA ShareAlike）留到 P1，本批没并进 Apache 框架")
eq(K.summary()["delivered"], 11, "6.6 目录如实报出本批交付 11 种")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print(f"[DONE] P0 第一批种类：{len(PASS)} PASS / 0 FAIL")
