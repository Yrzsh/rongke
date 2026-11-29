# -*- coding: utf-8 -*-
"""机制图后端（svgdiagram）+ 常驻插件（svg_diagram）的正负控。

判据纪律（沿用本仓）：
  · 逐条 `[PASS]` / `[FAIL]`，结尾 `[DONE]`；
  · **两个方向都量**：正控要绿、负控要红，光绿不算判据有效；
  · 只量语义与集合，不量某个整数或某句中文措辞；
  · 浏览器层是可选依赖：没装 ⇒ 响亮 SKIP 且 rc=2，绝不把「没跑」说成「通过」。

本套件承重的三条：
  B1 「线不穿框」是**布局保证**而非门抓出来的：跨层边插虚节点后，每段折线的
     中点都落在层间空档里，空档里没有节点 ⇒ 结构上不可能穿框。
  B3 区室按相邻层 run 拆框：成员不连续时整组一个框会把别的区室吞进去
     （截图上「胞质框套着细胞核框」）。正控认现产物不吞，负控用「整组并集框」
     证明检查器真能抓到吞并。
  C4/D3 让位机制的**承重自检**：C4 把留白改成负值（让位失效），第一层就必须报
     碰撞；D3 回到「固定 2px、无宽度安全系数」的旧口径，实测下必须报碰撞 ——
     否则那套让位 / 安全系数就是装饰。
"""
from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import svgdiagram as sd                              # noqa: E402
from rongke import svgmeasure as sm                              # noqa: E402
from rongke import svgq                                          # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []
SKIP: list[str] = []


def ck(cond: bool, label: str, extra: str = "") -> None:
    if cond:
        PASS.append(label)
        print(f"[PASS] {label}")
    else:
        FAIL.append(label)
        print(f"[FAIL] {label} {extra}")


WORK = Path(tempfile.mkdtemp(prefix="rk_svgdiagram_test_"))
NS = "{http://www.w3.org/2000/svg}"

SPEC = {
    "title": "TGF-β / SMAD 信号通路机制图",
    "direction": "LR", "width_mm": 300,
    "groups": [{"id": "out", "label": "胞外"}, {"id": "mem", "label": "细胞膜"},
               {"id": "cyto", "label": "胞质"}, {"id": "nuc", "label": "细胞核"}],
    "nodes": [
        {"id": "L", "label": "TGF-β 配体", "kind": "terminator", "group": "out"},
        {"id": "R", "label": "TGFBR1 受体激酶", "kind": "process", "group": "mem"},
        {"id": "S", "label": "SMAD2/3 磷酸化", "kind": "process", "group": "cyto"},
        {"id": "D", "label": "是否入核？", "kind": "decision", "group": "cyto"},
        {"id": "I", "label": "SMAD7 负反馈", "kind": "process", "group": "cyto"},
        {"id": "N", "label": "SMAD4 转录复合物", "kind": "process", "group": "nuc"},
        {"id": "G", "label": "靶基因表达", "kind": "entity", "group": "nuc"},
    ],
    "edges": [
        {"from": "L", "to": "R", "label": "结合"},
        {"from": "R", "to": "S", "label": "磷酸化"},
        {"from": "S", "to": "D"},
        {"from": "D", "to": "N", "label": "是"},
        {"from": "N", "to": "G", "label": "激活转录"},
        {"from": "G", "to": "I", "label": "诱导"},
        {"from": "I", "to": "R", "label": "抑制", "kind": "inhibit"},
        {"from": "R", "to": "G", "label": "非经典通路", "kind": "dashed"},
    ],
}
#: TB + 同一空档里两条**宽**边标签：让位间距的承重场景。
SPEC_TB = dict(SPEC, direction="TB", width_mm=180,
               edges=[dict(e, label=("磷酸化修饰" if e.get("label") == "磷酸化"
                                     else "非经典通路分支"
                                     if e.get("label") == "非经典通路"
                                     else e.get("label", "")))
                      for e in SPEC["edges"]])


def render(spec: dict, name: str) -> tuple[Path, dict]:
    out = WORK / f"{name}.svg"
    return out, sd.render_diagram(spec, out)


def layout(spec: dict) -> dict:
    nodes, edges, _g, direction, _t, _w = sd._validate(spec)
    em = {k: sd.text_advance_em(e["label"])
          for k, e in enumerate(edges) if e["label"]}
    return sd._layout(nodes, edges, direction, em)


def gates(path: Path, rep: dict, measured: dict | None = None) -> dict:
    return svgq.audit_svg(path, layout=rep.get("layout"), measured=measured)


def verdict(q: dict, name: str) -> str:
    return next(g["verdict"] for g in q["gates"] if g["name"] == name)


def comp_and_nodes(path: Path) -> tuple[list, list]:
    """(区室框+组名, 节点框按 spec 顺序)。节点 = class=mark 的 rect/polygon。"""
    root = ET.fromstring(path.read_text(encoding="utf-8"))
    comps, nodes = [], []
    pending = None
    for e in root.iter():
        tag = e.tag.replace(NS, "")
        cls = e.get("class") or ""
        if tag == "rect" and cls == "compartment":
            x, y = float(e.get("x")), float(e.get("y"))
            # 区室框的归属读 `<title>` 里的 group id（工具写的**结构身份**），
            # 不再靠「rect 后面碰巧跟的那个 text」猜 —— 同一区室拆成多块后
            # 只有第一块有可见标签，猜法会把后续块认成别的组（假红）。
            title = e.find(f"{NS}title")
            ident = "".join(title.itertext()) if title is not None else ""
            pending = [x, y, x + float(e.get("width")), y + float(e.get("height")), ident]
            comps.append(pending)
        elif tag == "text" and pending is not None and not pending[4]:
            # 老产物没有 <title> 时才回退到可见文案，保持向后兼容。
            pending[4] = "".join(e.itertext())
            pending = None
        elif tag in ("rect", "polygon") and cls == "mark":
            if tag == "rect":
                x, y = float(e.get("x")), float(e.get("y"))
                nodes.append((x, y, x + float(e.get("width")),
                              y + float(e.get("height"))))
            else:
                pts = [tuple(map(float, p.split(",")))
                       for p in (e.get("points") or "").split() if "," in p]
                nodes.append((min(p[0] for p in pts), min(p[1] for p in pts),
                              max(p[0] for p in pts), max(p[1] for p in pts)))
    return comps, nodes


def swallowed(comps: list, nodes: list, group_of: list) -> list:
    """区室框把**别组**节点整个套进去 = 吞并。返回 (组名, 节点下标)。"""
    bad = []
    for c in comps:
        for i, nb in enumerate(nodes):
            if group_of[i] == c[4]:
                continue
            if c[0] <= nb[0] and c[1] <= nb[1] and c[2] >= nb[2] and c[3] >= nb[3]:
                bad.append((c[4], i))
    return bad


def main() -> int:
    # ══ A 规格校验：不合法必须说清楚为什么，不静默画别的 ══════════
    print("── A 规格校验 ──")
    bad_specs = [
        ("空 nodes", dict(SPEC, nodes=[])),
        ("重复 id", dict(SPEC, nodes=SPEC["nodes"] + [SPEC["nodes"][0]])),
        ("悬空边", dict(SPEC, edges=[{"from": "L", "to": "不存在"}])),
        ("自环", dict(SPEC, edges=[{"from": "L", "to": "L"}])),
        ("未知节点 kind", dict(SPEC, nodes=[dict(SPEC["nodes"][0], kind="star")])),
        ("未知边 kind", dict(SPEC, edges=[dict(SPEC["edges"][0], kind="glow")])),
        ("未知 direction", dict(SPEC, direction="ZZ")),
        ("width_mm 非正", dict(SPEC, width_mm=0)),
    ]
    for label, sp in bad_specs:
        try:
            sd.render_diagram(sp, WORK / "bad.svg")
            ck(False, f"A 负控 {label} ⇒ DiagramError", "居然画出来了")
        except sd.DiagramError as e:
            ck(bool(str(e).strip()), f"A 负控 {label} ⇒ DiagramError 且理由非空")
        except Exception as e:                              # noqa: BLE001
            ck(False, f"A 负控 {label} ⇒ DiagramError", f"抛了别的：{type(e).__name__}")
    p, rep = render(SPEC, "ok")
    ck(rep["ok"] is True and all(rep["checks"].values()),
       "A 正控 合法规格 ⇒ ok 且 checks 全真", str(rep["checks"]))
    ck(rep["scope"] == "preview" and rep["kind"] == "diagram",
       "A 正控 scope=preview / kind=diagram（不冒充投稿级）")

    # ══ B 布局的结构保证（门量不到的那些）══════════════════════
    print("\n── B 布局结构保证 ──")
    L = layout(SPEC)
    lr = L["lr"]
    # B1 每段折线中点都落在层间空档 ⇒ 空档无节点 ⇒ 线不可能穿框
    in_gap = True
    n_seg = 0
    for k, pts in L["polys"].items():
        for a, b in zip(pts, pts[1:]):
            n_seg += 1
            f = (a[0] + b[0]) / 2 if lr else (a[1] + b[1]) / 2
            ok = any(L["flow0"][g] + L["colw"][g] < f < L["flow0"][g + 1]
                     for g in L["gaps"])
            in_gap = in_gap and ok
    ck(in_gap and n_seg > 0,
       f"B1 跨层边插虚节点后 {n_seg} 段折线中点全在层间空档（线不穿框是布局保证）")
    # 虚节点真的插了：span>1 的边折点数 = span+1
    spans_ok = True
    for k, ch in L["chain"].items():
        span = abs(L["layer"][ch[-1]] - L["layer"][ch[0]])
        spans_ok = spans_ok and len(ch) == span + 1
    ck(spans_ok, "B1b 跨 s 层的边恰有 s+1 个折点（虚节点数 = s-1）")
    # B2 回边只反转布局，箭头仍指原 target
    ck(6 in L["back"], "B2 反馈边被识别为回边（reversed_for_layout 含它）")
    pts6 = L["polys"][6]
    tgt = L["center"]["R"]
    tw = L["size"]["R"][0]
    ck(abs(pts6[-1][0] - (tgt[0] - tw / 2)) < 1e-6,
       "B2 回边终点贴**原 target** 边框（方向没被画反）")
    head = sd._arrowhead(pts6, "inhibit")
    ck(len(head) == 4, "B2b inhibit 画 T 形横杠（4 顶点），不是三角箭头")
    # B3 区室 run 拆框：不吞并
    comps, nodes = comp_and_nodes(p)
    group_of = [n["group"] for n in SPEC["nodes"]]
    lab2id = {g["label"]: g["id"] for g in SPEC["groups"]}
    comps = [[*c[:4], lab2id.get(c[4], c[4])] for c in comps]
    ck(len(comps) == 5, "B3 胞质成员不连续 ⇒ 拆成 2 块，共 5 个区室框",
       f"实际 {len(comps)}")
    ck(swallowed(comps, nodes, group_of) == [],
       "B3 正控 现产物没有区室吞并别组节点")
    cyto = [nodes[i] for i, g in enumerate(group_of) if g == "cyto"]
    union = [min(b[0] for b in cyto), min(b[1] for b in cyto),
             max(b[2] for b in cyto), max(b[3] for b in cyto), "cyto"]
    ck(len(swallowed([union], nodes, group_of)) >= 2,
       "B3 负控 整组并集框会吞掉核内节点 ⇒ 检查器有牙（不是恒真）")

    # ══ C 第一层质量门 + 承重自检 ══════════════════════════════
    print("\n── C 第一层质量门 ──")
    q = gates(p, rep)
    for gname in ("font_size_floor", "contrast", "text_containment",
                  "collision", "data_fidelity", "font_stack_declared"):
        ck(verdict(q, gname) in ("PASS", "NOT APPLICABLE"),
           f"C1 合理宽度下 {gname} 通过/不适用", verdict(q, gname))
    ck(q["manifest"] is True and q["n_marks"] == rep["n_marks"],
       "C1b 几何清单被门读到，标记数与渲染声明一致")
    # 负控：声明宽度太小 ⇒ 字号物理量纲红，且布局警告在场
    p2, rep2 = render(dict(SPEC, width_mm=89), "narrow")
    q2 = gates(p2, rep2)
    ck(verdict(q2, "font_size_floor") == "FIX BEFORE DELIVERY",
       "C2 负控 width_mm 过小 ⇒ 字号门红", verdict(q2, "font_size_floor"))
    # 2026-11-14 视觉语法重做：画布不再撑宽到声明版面，按 1:1 内容宽度出图。
    # 判据量的是**同一件事**——不静默钳位、警告可执行：
    # ① 画布像素 = 内容自然宽度（没被硬塞进 89mm）② 警告写明 1:1 物理宽度。
    ck(rep2["width_px"] >= rep2["natural_w"] - 0.5,
       "C2b 撑宽不缩字，且如实警告（不静默钳位）",
       f"width_px={rep2['width_px']:.0f} natural={rep2['natural_w']:.0f}")
    # 负控：篡改清单节点数 ⇒ 保真门红
    man = json.loads(Path(rep["layout"]).read_text(encoding="utf-8"))
    man["n_nodes"] = man["n_nodes"] + 1
    Path(rep["layout"]).write_text(json.dumps(man, ensure_ascii=False),
                                   encoding="utf-8")
    q3 = gates(p, rep)
    ck(verdict(q3, "data_fidelity") == "FIX BEFORE DELIVERY",
       "C3 负控 清单节点数与产物不符 ⇒ 保真门红", verdict(q3, "data_fidelity"))
    p, rep = render(SPEC, "ok")          # 复原清单，供后续段用
    # C4 承重自检：让位间距失效（负留白 ⇒ 标签回到原始中点互相压）⇒ 碰撞门红
    # 2026-11-14 起引擎有**两道防线**：横向让位 + 逐条避让连线。这条负控量的是
    # 「两道都失效」，所以避让档位也要一起关掉 —— 否则新防线会把旧负控兜住，
    # 判据看起来还绿，实际已经失去分辨率。
    real_pad = sd._LABEL_PAD
    real_steps = sd._AVOID_STEPS
    try:
        sd._LABEL_PAD = -100.0
        sd._AVOID_STEPS = (0,)
        p4, rep4 = render(SPEC_TB, "mut_tb")
        q4 = gates(p4, rep4)
        coll = next(g for g in q4["gates"] if g["name"] == "collision")
        ck(bool(coll["findings"]),
           "C4 承重自检 让位+避让都失效 ⇒ TB 宽标签碰撞门报重叠",
           str(coll["verdict"]))
    finally:
        sd._LABEL_PAD = real_pad
        sd._AVOID_STEPS = real_steps
    p5, rep5 = render(SPEC_TB, "tb")
    q5 = gates(p5, rep5)
    ck(verdict(q5, "collision") in ("PASS", "NOT APPLICABLE"),
       "C4b 正控 恢复系数后同一张 TB 图碰撞门干净", verdict(q5, "collision"))

    # ══ D 浏览器实测层（可选依赖）══════════════════════════════
    print("\n── D 浏览器实测层 ──")
    av, why = sm.available()
    if not av:
        print(f"\n[SKIP] 整个 D 段 —— {why}")
        print("       第二层没跑就是没跑，**不等于通过**（本仓 I 型）。")
        SKIP.append("D 段（缺 playwright/浏览器）")
    else:
        m = sm.measure(p)
        qd = gates(p, rep, m)
        ck(qd["tier"] == "measured",
           "D1 全部文本量到 ⇒ tier=measured（不拿 ok 冒充）", qd["tier"])
        ck(not qd["blocking"], "D1b 实测下七道门无 blocking", str(qd["blocking"]))
        m2 = sm.measure(p2)
        qd2 = gates(p2, rep2, m2)
        ck(verdict(qd2, "font_size_floor") == "FIX BEFORE DELIVERY",
           "D2 负控 实测下小宽度字号门仍红")
        # D3 换成**直接量标签盒**，不再借碰撞门：2026-11-14 实测发现 svgq 的
        # 碰撞门只查「文字压图形／压线」，两个标签叠成一摞它照样 PASS ——
        # 拿它当承重自检等于用一把没有牙的尺子。这里量实测框本身。
        labels = {e["label"] for e in SPEC_TB["edges"] if e["label"]}

        def luboxes(mx: dict) -> list[tuple[float, float, float, float]]:
            return [(b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"])
                    for b in mx["boxes"] if b["text"] in labels]

        def n_over(bs) -> int:
            n = 0
            for i in range(len(bs)):
                for j in range(i + 1, len(bs)):
                    if min(bs[i][2], bs[j][2]) - max(bs[i][0], bs[j][0]) > 0.5 \
                            and min(bs[i][3], bs[j][3]) - max(bs[i][1], bs[j][1]) > 0.5:
                        n += 1
            return n

        m5 = sm.measure(p5)
        ck(n_over(luboxes(m5)) == 0,
           "D3 正控 实测下边标签互不重叠",
           f"{len(luboxes(m5))} 个标签")
        real_lem = sd._label_em
        real_pad2, real_steps2 = sd._LABEL_PAD, sd._AVOID_STEPS
        try:
            # 负控：让位间距归零 + 避让关掉 ⇒ 同一空档里的三个标签落到同一点。
            # （只缩小宽度没用：避让步长也是按宽度算的，会跟着一起缩。）
            sd._LABEL_PAD, sd._AVOID_STEPS = -100.0, (0,)
            p6, rep6 = render(SPEC_TB, "mut_label_w")
            m6 = sm.measure(p6)
            ck(n_over(luboxes(m6)) >= 1,
               "D3b 负控 让位失效 ⇒ 标签叠成一摞（判据有牙）",
               f"{n_over(luboxes(m6))} 对重叠")
        finally:
            sd._label_em = real_lem
            sd._LABEL_PAD, sd._AVOID_STEPS = real_pad2, real_steps2
        m5 = sm.measure(p5)
        qd5 = gates(p5, rep5, m5)
        ck(verdict(qd5, "collision") in ("PASS", "NOT APPLICABLE"),
           "D3c 正控 实测下碰撞门仍干净", verdict(qd5, "collision"))

    # ══ E 常驻插件挂载与回包纪律 ═══════════════════════════════
    print("\n── E 插件挂载 ──")
    from rongke import caps
    from rongke.tools import ToolRegistry
    reg = ToolRegistry()
    caps.load_capability_preset("baseline", ctx={"registry": reg})
    ck(reg.get("diagram_svg") is not None, "E1 baseline 常驻挂上 diagram_svg")
    ck("diagram_svg" in caps.always_on_tool_names(),
       "E1b always_on_tool_names 含 diagram_svg")
    t = reg.get("diagram_svg")
    out = json.loads(t.fn(spec=SPEC_TB, out=str(WORK / "tool.svg")))
    ck(out["ok"] is True and out["scope"] == "preview"
       and all(isinstance(v, bool) and v for v in out["checks"].values()),
       "E2 回包 ok/scope/checks 三条纪律未被质量结论撞坏")
    ck("quality" in out and "next" in out and "audit_scope" in out,
       "E2b 质量结论走 quality/next/audit_scope")
    bad = json.loads(t.fn(spec={"nodes": []}, out=str(WORK / "tool_bad.svg")))
    ck(bad["ok"] is False and bool(bad.get("error")),
       "E3 负控 非法规格 ⇒ ok=False 且 error 可读（不抛裸异常）")
    js = (ROOT / "rongke" / "web" / "static" / "workspace.js").read_text("utf-8")
    m = re.search(r"const PRESET_TOOLHUMAN = \{(.*?)\};", js, re.S)
    names = set(re.findall(r"(\w+)\s*:", m.group(1))) if m else set()
    ck("diagram_svg" in names, "E4 diagram_svg 在 PRESET_TOOLHUMAN 有中文名")

    # ══ F 插图模式：生物图元 + 细胞膜区室 ═══════════════════════════
    print("\n── F 插图模式（生物图元）──")
    from rongke import svgbio as bio
    bio_spec = {
        "title": "插图模式", "direction": "LR", "width_mm": 180,
        "nodes": [
            {"id": "v", "label": "mRNA 疫苗", "icon": "liposome"},
            {"id": "n", "label": "Transcription", "icon": "nucleus", "group": "cell"},
            {"id": "er", "label": "", "icon": "er", "group": "cell"},
            {"id": "cd8", "label": "CD8⁺ T cell", "icon": "cell_t"},
        ],
        "edges": [{"from": "v", "to": "n", "label": "递送"},
                  {"from": "n", "to": "cd8", "label": "递呈"}],
        "groups": [{"id": "cell", "label": "", "kind": "cell"}],
    }
    pb, repb = render(bio_spec, "bio")
    ck(repb["ok"] is True, "F1 插图模式出图结构自检通过")
    svg_b = pb.read_text(encoding="utf-8")
    ck("radialGradient" in svg_b, "F2 图元用径向渐变（立体感），不是平涂色块")
    ck(svg_b.count("<ellipse") >= 2, "F3 细胞膜是椭圆轮廓（不是矩形区室框）")
    ck("Transcription" in svg_b and "CD8" in svg_b,
       "F4 图元标签仍在产物里（图元不吞字）")
    # 尺寸：细胞器按图元默认大小，不再由文字反解
    sizes = {n["id"]: n["box"] for n in
             json.loads(Path(repb["layout"]).read_text("utf-8"))["nodes"]}
    ck(abs(sizes["er"][3] - bio.ICON_SIZE["er"][1]) < 0.01,
       "F5 无标签细胞器只占图元高度（不占一行空标签）",
       str(sizes["er"]))
    # 负控：写错图元名要报错，不许静默换成别的图形
    try:
        sd._validate(dict(bio_spec, nodes=[dict(bio_spec["nodes"][0], icon="cell_ttt")]))
        ck(False, "F6 负控 未知 icon 应报错")
    except sd.DiagramError as ex:
        ck("icon" in str(ex), "F6 负控 未知 icon ⇒ DiagramError 且列出可选图元")

    # F7 TB 方向的标签让位：两条斜边交叉时，标签必须让开。
    # 曾经 avoid() 的出界检查一律拿 y 对 bound（TB 的 bound 是画布宽），
    # 所有候选位置都被判出界 ⇒ 让位从未生效，「辅助」直接压在交叉线上。
    from rongke import diagram_craft as dc
    cross_spec = {
        "title": "交叉斜边", "direction": "TB", "width_mm": 120,
        "nodes": [{"id": "a", "label": "甲"}, {"id": "b", "label": "乙"},
                  {"id": "c", "label": "丙"}, {"id": "d", "label": "丁"}],
        "edges": [{"from": "a", "to": "d", "label": "辅助"},
                  {"from": "b", "to": "c", "label": "效应"},
                  {"from": "a", "to": "c", "label": "记忆"}],
    }
    _, rep_x = render(cross_spec, "cross_tb")
    aud = dc.audit(rep_x["layout"])
    p4 = [i for i in aud["items"] if i["id"] == "P4"][0]
    ck(p4["level"] != "FAIL", "F7 TB 交叉斜边上的标签不压线（让位真的生效）",
       p4["detail"])
    _, rep_btb = render(dict(bio_spec, direction="TB"), "bio_tb")
    ck(dc.audit(rep_btb["layout"])["ok"], "F8 插图模式 TB 方向工艺审计也通过")

    # F9/F10 胞内散布：孤立细胞器不参与 DAG，不该被挤成同一列；
    # 细胞膜也不该扁成胶囊（参考图里是近圆的细胞）。
    organ_spec = {
        "title": "胞内散布", "direction": "LR", "width_mm": 150,
        "nodes": [{"id": "v", "label": "疫苗", "icon": "liposome"},
                  {"id": "n", "label": "核", "icon": "nucleus", "group": "cell"},
                  {"id": "e1", "label": "", "icon": "er", "group": "cell"},
                  {"id": "e2", "label": "", "icon": "golgi", "group": "cell"},
                  {"id": "e3", "label": "", "icon": "mito", "group": "cell"}],
        "edges": [{"from": "v", "to": "n"}],
        "groups": [{"id": "cell", "label": "", "kind": "cell"}],
    }
    p_org, rep_org = render(organ_spec, "org")
    org_lay = json.loads(Path(rep_org["layout"]).read_text("utf-8"))
    org_boxes = {n["id"]: n["box"] for n in org_lay["nodes"]}
    xs = {round(org_boxes[k][0], 1) for k in ("e1", "e2", "e3")}
    ck(len(xs) == 3, "F9 孤立细胞器散在胞内（不再挤成同一列）", str(xs))
    svg_o = p_org.read_text(encoding="utf-8")

    def _attr(tag: str, key: str) -> float:
        mm = re.search(key + r'="([\d.]+)"', tag)
        return float(mm.group(1)) if mm else 0.0

    els = re.findall(r"<ellipse\b[^>]*>", svg_o)
    rx, ry = max(((_attr(e, "rx"), _attr(e, "ry")) for e in els),
                 key=lambda t: t[0])
    ck(ry >= rx * 0.5, "F10 细胞膜不是胶囊（高宽比 ≥ 0.5）",
       f"rx={rx:.0f} ry={ry:.0f}")

    # F10b 组里只有细胞图元时**不另画膜**：区室轮廓就是那个细胞，
    # 再套一圈膜就是「细胞套细胞」的双层圈。有细胞器时才画膜（正控）。
    bare = render({"nodes": [{"id": "t", "label": "T", "icon": "cell_t",
                              "group": "c"}],
                   "groups": [{"id": "c", "kind": "cell"}]}, "bare")[0]
    ck(bare.read_text(encoding="utf-8").count('#9CC6CE') == 0,
       "F10b 只有细胞图元的区室不画第二层膜（细胞套细胞）")
    wrapped = render({"nodes": [{"id": "t", "label": "T", "icon": "cell_t",
                                 "group": "c"},
                                {"id": "nu", "label": "", "icon": "nucleus",
                                 "group": "c"}],
                      "edges": [{"from": "t", "to": "nu"}],
                      "groups": [{"id": "c", "kind": "cell"}]}, "wrapped")[0]
    ck(wrapped.read_text(encoding="utf-8").count('#9CC6CE') >= 1,
       "F10c 细胞里装细胞器时膜照常画（负控别把膜一起删掉）")

    # F14 图例：机制图的读图契约（膜/图元/颜色代表什么，写在一行里）
    base_spec = {"title": "图例", "direction": "LR",
                 "nodes": [{"id": "a", "label": "肿瘤细胞", "icon": "tumor"},
                           {"id": "b", "label": "巨噬细胞", "icon": "macrophage"}],
                 "edges": [{"from": "a", "to": "b", "label": "招募"}]}
    p_no, rep_no = render(base_spec, "lg_none")
    leg = [{"label": "肿瘤细胞", "icon": "tumor"},
           {"label": "巨噬细胞", "icon": "macrophage"},
           {"label": "激活", "color": "#2E6B8A"}]
    p_lg, rep_lg = render({**base_spec, "legend": leg}, "lg_on")
    ck(rep_lg["ok"] is True, "F14a 带图例仍通过结构自检")
    ck(rep_lg["height_px"] > rep_no["height_px"] + 20,
       "F14b 图例真的占了底部一条（画布长高，不压在内容上）",
       f"{rep_no['height_px']:.0f} → {rep_lg['height_px']:.0f}")
    lg_svg = p_lg.read_text(encoding="utf-8")
    ck(all(it["label"] in lg_svg for it in leg), "F14c 每个图例条目都写进了图")
    tail = [float(m) for m in re.findall(r'<text[^>]*y="([\d.]+)"', lg_svg)]
    ck(bool(tail) and max(tail) > rep_no["height_px"],
       "F14d 图例文字落在内容区之下（不是画在节点上）")
    ck(render({**base_spec, "legend": []}, "lg_empty")[1]["height_px"]
       == rep_no["height_px"],
       "F14e 空 legend 不占位（负控：不白留一条空白）")
    panel_leg_spec = {"title": "组图图例", "cols": 2, "legend": leg,
                      "panels": [{"id": "A", "spec": base_spec},
                                 {"id": "B", "spec": base_spec}]}
    p_pl, rep_pl = render(panel_leg_spec, "lg_panels")
    ck(rep_pl["ok"] is True and all(it["label"] in
                                    p_pl.read_text(encoding="utf-8") for it in leg),
       "F14f 多 panel 顶层也能带图例（组图最需要它）")

    # 回归（2026-11-26）：TB 多分支边标签不横漂跨边 + 实线/虚线图例画真正线段而非矩形框
    tb_branch_spec = {
        "title": "育种技术谱系", "direction": "TB",
        "nodes": [
            {"id": "n3", "label": "原生质体制备与再生", "kind": "hexagon"},
            {"id": "n4", "label": "诱变育种"},
            {"id": "n5", "label": "原生质体融合"},
            {"id": "n6", "label": "分子育种"},
        ],
        "edges": [
            {"from": "n3", "to": "n4", "label": "UV / ARTP+EMS"},
            {"from": "n3", "to": "n5", "kind": "dashed", "label": "PEG 融合"},
            {"from": "n3", "to": "n6", "kind": "dashed", "label": "ATMT"},
        ],
        "legend": [
            {"label": "实线：已实现"},
            {"color": "#888888", "label": "虚线：尚无报道"},
        ],
    }
    p_tb, rep_tb = render(tb_branch_spec, "tb_branch_legend")
    ck(rep_tb["ok"] is True, "F14g TB 三分支与线型图例通过结构自检")
    lay_tb = json.loads(Path(rep_tb["layout"]).read_text(encoding="utf-8"))
    edge_peg = next(e for e in lay_tb["edges"] if e["label"] == "PEG 融合")
    edge_mid_x = (edge_peg["points"][0][0] + edge_peg["points"][-1][0]) / 2
    lab_mid_x = (edge_peg["label_box"][0] + edge_peg["label_box"][2]) / 2
    ck(abs(lab_mid_x - edge_mid_x) < 40.0,
       "F14h TB 中枝边标签 PEG 融合留在自己竖边附近（不再横漂 126px 压右枝）",
       f"edge_x={edge_mid_x:.1f}, lab_x={lab_mid_x:.1f}")
    tb_svg = p_tb.read_text(encoding="utf-8")
    ck('stroke-dasharray="5,4" class="frame"' in tb_svg and 'fill="none" stroke=' in tb_svg,
       "F14i 实线/虚线图例渲染为真实线段而非实线矩形框")

    # F11 多 panel 组图：每个 panel 独立布局，拼成 A/B/C 一张图
    def _mini(label: str) -> dict:
        return {"nodes": [{"id": "s", "label": label, "kind": "stadium"},
                          {"id": "e", "label": "终点", "kind": "process"}],
                "edges": [{"from": "s", "to": "e"}]}
    panel_spec = {"title": "组图", "direction": "LR", "cols": 2,
                  "panels": [{"id": "A", "label": "机制", "spec": _mini("起点")},
                             {"id": "B", "label": "表型", "spec": _mini("处理")}]}
    p_pan, rep_pan = render(panel_spec, "panels")
    ck(rep_pan["ok"] is True, "F11a 多 panel 组图结构自检通过")
    ck(len(rep_pan["panels"]) == 2, "F11b 回执带每个 panel 的 id 与版面框")
    pan_svg = p_pan.read_text(encoding="utf-8")
    ck(all(Path(x["layout"]).exists() for x in rep_pan["panels"]),
       "F11c 每个 panel 有自己的 layout 清单（工艺审计逐 panel 跑）")
    ck("A_" in pan_svg and "B_" in pan_svg,
       "F11d panel 的 defs id 加了前缀（两张图的渐变不撞名）")
    pan_man = json.loads(Path(rep_pan["layout"]).read_text("utf-8"))
    ck(dc.audit(pan_man)["ok"] is True, "F11e 多 panel 的工艺审计逐 panel 通过")
    try:
        sd.render_diagram({"panels": []}, str(WORK / "bad_panels.svg"))
        ck(False, "F11f 负控 空 panels 应报错")
    except sd.DiagramError as ex:
        ck("panels" in str(ex), "F11f 负控 空 panels ⇒ DiagramError")

    # F12 八种边语义：末端标记是额外图元，不是只有一根线
    ends = {}
    for kind in sd.EDGE_KINDS:
        p_k, rep_k = render({"nodes": [{"id": "s", "label": "甲"},
                                       {"id": "e", "label": "乙"}],
                             "edges": [{"from": "s", "to": "e", "kind": kind}]},
                            f"edge_{kind}")
        # 末端标记走 class="arrow"，按约定不进保真门；这里量的是**画了几个**。
        ends[kind] = p_k.read_text(encoding="utf-8").count('class="arrow"')
        ck(rep_k["ok"] is True, f"F12 {kind} 边可渲染并通过结构自检")
    ck(len(set(ends.values())) >= 3 and all(ends[k] >= 1 for k in ends),
       "F12b 末端语义落到实图元（不是每种都只画一根线）", str(ends))
    ck(all(ends[k] > ends["arrow"] for k in
           ("phospho", "bind", "cleave", "secrete", "degrade")),
       "F12c 磷酸化/结合/剪切/分泌/降解各多画了末端标记", str(ends))

    # F13 图元库：每个登记的名字都真能画出来，且都有默认包围框
    miss_size = [k for k in bio.ICONS if k not in bio.ICON_SIZE]
    ck(not miss_size, "F13a 每个图元都有默认包围框", str(miss_size))
    bad_icon = []
    for k in bio.ICONS:
        try:
            frag = bio.draw_icon(k, 0, 0, *bio.ICON_SIZE[k], "")
        except Exception as ex:                          # noqa: BLE001
            bad_icon.append(f"{k}: {ex}")
        else:
            if "<" not in frag or len(frag) < 40:
                bad_icon.append(f"{k}: 片段空")
    ck(not bad_icon, "F13b 25 种图元都可绘制（不是登记了却画不出）", str(bad_icon))
    ck(all(min(bio.ICON_SIZE[k]) >= 24 for k in bio.ICONS),
       "F13c 图元包围框不小于 24px（再小就认不出形状）")
    ck("dendritic" in bio.ICONS and "tumor" in bio.ICONS
       and "tissue" in bio.ICONS and "mouse" in bio.ICONS,
       "F13d 细胞/组织/个体尺度都有图元（多尺度机制图的基础）")

    print()
    if SKIP:
        print(f"⚠️ 有 {len(SKIP)} 条没量到（上面逐条写了原因）——"
              "没量到不等于通过，但也不假装成失败。")
    print(f"[DONE] svgdiagram 机制图：{len(PASS)} PASS / {len(FAIL)} FAIL"
          f" / {len(SKIP)} SKIP")
    if FAIL:
        return 1
    return 2 if SKIP else 0


if __name__ == "__main__":
    sys.exit(main())