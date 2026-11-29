# -*- coding: utf-8 -*-
"""交付物质量判据 —— 真出图、真读回、真浏览器实测（可选层）。

起因（2026-11-12）：用户「我还不知道交付物质量如何」。跑了一批真成品才发现
机制图的文字**真的压出圆 / 六边形**，而七道门把「浏览器已实测」判成
`NOT AUDITABLE`（blocking 有值、fix 为空，AI 拿到红项却不知道改什么）。
数据图同批全绿 ⇒ 这是机制图工具与质量门的问题，不是稿子的问题。

判据基准**独立于被测模块**：宽度上界用 `deck.text_advance_em × 1.20`
（本轮 12 个中英混排样本的浏览器实测上界 1.195），不引用工具新加的安全系数。
正负控都量：同一个 doc 只换 measured，verdict 必须从 NOT AUDITABLE 翻到
FIX BEFORE DELIVERY；旧几何公式要能被独立算出来「确实装不下」。
"""
from __future__ import annotations

import copy
import pathlib
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import svgdiagram as D                           # noqa: E402
from rongke import svgmeasure as M                           # noqa: E402
from rongke import svgq as Q                                 # noqa: E402
from rongke.deck import text_advance_em                     # noqa: E402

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


def skip(m):
    print(f"[SKIP] {m} —— 没量到不等于通过，也不冒充失败")


#: 独立基准：浏览器实测的估算偏差上界（2026-11-12，12 样本 / 10px）。
BASE_SAFETY = 1.20
NS = "{http://www.w3.org/2000/svg}"
SAMPLES = ["SMAD2/3 磷酸化", "SMAD7 抑制因子", "受体 TβRI",
           "核内转录", "靶基因转录", "TGF-β 配体"]

SPEC = {
    "title": "通路示意", "direction": "LR", "width_mm": 220,
    "nodes": [
        {"id": "a", "label": "受体 TβRI", "kind": "process"},
        {"id": "b", "label": "SMAD2/3 磷酸化", "kind": "circle"},
        {"id": "c", "label": "SMAD7 抑制因子", "kind": "hexagon"},
        {"id": "d", "label": "靶基因转录", "kind": "stadium"},
    ],
    "edges": [
        {"from": "a", "to": "b", "label": "激活", "kind": "arrow"},
        {"from": "b", "to": "d", "label": "入核", "kind": "arrow"},
        {"from": "c", "to": "b", "label": "抑制", "kind": "inhibit"},
    ],
    "groups": [],
}

with tempfile.TemporaryDirectory(prefix="rk_dquality_") as _td:
    TD = pathlib.Path(_td)

    # ══ A 形状内接框装得下文字（独立基准，纯标准库）═════════════
    print("\n── A 圆 / 六边形内接框容量 ──")
    for kind in ("circle", "hexagon"):
        for s in SAMPLES:
            w, h, lines = D._node_size(s, kind)
            ix0, iy0, ix1, iy1 = D._text_box(0, 0, w, h, kind)
            need_w = max(text_advance_em(l) for l in lines) * D.NODE_SIZE * BASE_SAFETY
            need_h = len(lines) * D.NODE_SIZE * D._LINE_H
            truth(ix1 - ix0 >= need_w and iy1 - iy0 >= need_h,
                  f"A {kind} 内接框装得下「{s}」"
                  f"（框 {ix1-ix0:.0f}×{iy1-iy0:.0f} ≥ 需 {need_w:.0f}×{need_h:.0f}）")

    # 承重负控：旧公式按 sqrt(tw²+th²) 算圆直径，内接框必然不够
    s = "SMAD2/3 磷酸化"
    tw0 = text_advance_em(s) * D.NODE_SIZE
    th0 = D.NODE_SIZE * D._LINE_H
    d_old = (tw0 ** 2 + th0 ** 2) ** 0.5 + D._PAD_X * 2
    inner_old = d_old * (2 ** -0.5)
    need_old = tw0 * BASE_SAFETY
    truth(inner_old < need_old,
          f"A13 ★ 旧圆公式内接框 {inner_old:.0f}px < 实测上界 {need_old:.0f}px"
          " ⇒ 判据真能抓到那次溢出（不是恒真）")
    w_new, _, ls_new = D._node_size(s, "circle")
    # 2026-11-14：形状尺度加了上限，长标签**允许折行**。判据基准不变
    # （仍是独立的 1.20 上界），只是量折行后的最长一行，而不是把整串字
    # 当成一行去要求一个 182px 的圆 —— 那正是「一个节点吃掉半张图」的来源。
    need_new = max(text_advance_em(l) for l in ls_new) * D.NODE_SIZE * BASE_SAFETY
    truth(w_new * (2 ** -0.5) >= need_new,
          f"A14 ★ 新圆公式折行后内接框 {w_new*(2**-0.5):.0f}px ≥ 上界 "
          f"{need_new:.0f}px（{len(ls_new)} 行）")
    # 分辨率：如果折行没生效，同一句话算出来的直径必然明显更大。
    d_one_line = (max(tw0 * D._TEXT_EM_SAFETY, th0) / D._CIRCLE_INNER
                  + D._PAD_X * 2)
    truth(w_new < d_one_line - 10.0,
          f"A14b ★ 折行把圆直径从 {d_one_line:.0f}px 降到 {w_new:.0f}px"
          "（不是把同一份几何换个说法）")

    # ══ B 质量门 verdict：实测 / 估算 / 部分实测 ══════════════
    print("\n── B 文字容纳门的判定与反馈闭环 ──")
    out = TD / "quality.svg"
    rep = D.render_diagram(SPEC, out)
    eq(rep["ok"], True, "B0 真出图成功（产物在盘上，不认自述）")
    doc = Q.read_svg(out, rep["layout"])
    texts = doc["texts"]
    truth(len(texts) >= 4, "B0b 读回的文字节点数够")
    eq(len({str(t["id"]) for t in texts}), len(texts),
       "B0c 每段文字都有唯一 id（实测覆盖才可信）")
    with_box = [t for t in texts if t.get("box") and len(t["box"]) == 4]
    truth(bool(with_box), "B0d 几何清单里真有容器框（否则门无从量容纳）")
    tid = str(with_box[0]["id"])

    def measured(tweak=None, over_pct=0.0, drop=None):
        """构造浏览器报告：全部文字都量到；tweak 让某段轻微越界。"""
        boxes = []
        for t in texts:
            c = t.get("box")
            if c and len(c) == 4:
                x0, y0, x1, y1 = (float(v) for v in c)
                w = min(40.0, (x1 - x0) * 0.5)
                h = min(12.0, (y1 - y0) * 0.4)
                x = (x0 + x1) / 2 - w / 2
                y = (y0 + y1) / 2 - h / 2
            else:
                ex0, ey0, ex1, ey1 = Q.est_text_box(t)
                x, y, w, h = ex0, ey0, ex1 - ex0, ey1 - ey0
            if str(t["id"]) == tweak and c:
                w = (x1 - x) + (x1 - x0) * over_pct
            boxes.append({"id": str(t["id"]), "x": x, "y": y,
                          "width": w, "height": h})
        if drop:
            boxes = [b for b in boxes if b["id"] != drop]
        return {"ok": True, "boxes": boxes, "texts_unchecked": []}

    g_pass = Q._gate_text_extent(doc, measured())
    eq(g_pass.verdict, "PASS", "B1 干净产物 + 全实测 ⇒ PASS")
    g_fix = Q._gate_text_extent(doc, measured(tweak=tid, over_pct=0.07))
    eq(g_fix.verdict, "FIX BEFORE DELIVERY",
       "B2 ★ 实测确认轻微越界 ⇒ 如实判「交付前必须修」，不再装成审不了")
    truth("需浏览器" not in g_fix.detail,
          "B2b 实测 FIX 的措辞不再自相矛盾（不说「需浏览器实测」）")
    q_fix = Q.audit_svg(out, layout=rep["layout"],
                        measured=measured(tweak=tid, over_pct=0.07))
    truth("text_containment" in q_fix["fix_before_delivery"],
          "B3 ★ 红项进了 fix_before_delivery ⇒ 工具 next 给得出改法")
    truth("text_containment" not in q_fix["not_auditable"],
          "B3b 同一红项不再冒充「审不了」")
    truth(bool(q_fix["blocking"]) and
          bool(q_fix["fix_before_delivery"] or q_fix["not_auditable"]),
          "B3c blocking 必有解释字段（反馈闭环不断）")

    # 同一个 mini doc，只换 measured：估算级 WARN → NOT AUDITABLE，
    # 实测级 → FIX BEFORE DELIVERY。两方向都量，证明改动有分辨率。
    mini_t = {"id": "x1", "x": 40.0, "y": 30.0, "size": 10.0,
              "anchor": "middle", "fill": "#000000", "rotate": 0.0,
              "text": s, "box": None}
    ex0, ey0, ex1, ey1 = Q.est_text_box(mini_t)
    cw = 100.0
    x1 = ex1 - 0.07 * cw                      # 刚好落在 2~15% WARN 带
    mini_t["box"] = (10.0, 5.0, x1, 50.0)
    mini = {"texts": [mini_t], "viewbox": (0.0, 0.0, 200.0, 100.0),
            "paper": "#FFFFFF", "marks": [], "manifest": True}
    g_est = Q._gate_text_extent(mini, None)
    eq(g_est.verdict, "NOT AUDITABLE",
       "B4 ★ 估算级落在 WARN 带 ⇒ 仍判审不了（估算不定案，纪律没被改软）")
    truth("需浏览器" in g_est.detail,
          "B4b 估算级的措辞保留「需浏览器 getBBox() 实测」")
    m_all = {"ok": True,
             "boxes": [{"id": "x1", "x": ex0, "y": ey0,
                        "width": ex1 - ex0, "height": ey1 - ey0}],
             "texts_unchecked": []}
    eq(Q._gate_text_extent(mini, m_all).verdict, "FIX BEFORE DELIVERY",
       "B5 ★ 同一个 doc 换成全实测 ⇒ 当场翻成 FIX（判据有牙，不是恒真）")
    g_partial = Q._gate_text_extent(doc, measured(drop=tid))
    eq(g_partial.verdict, "NOT AUDITABLE",
       "B6 浏览器只量到部分文字 ⇒ 未量到的不算通过")
    eq(len(Q.audit_svg(out, layout=rep["layout"])["gates"]), 7,
       "B7 门还是七道（没借质量优化偷偷加门）")

    # ══ C 区室拆框：结构身份在场 + 可见标签不重复 ═════════════
    print("\n── C 区室框的身份与重复标签 ──")
    SPEC2 = {
        "title": "区室拆框", "direction": "LR", "width_mm": 260,
        "nodes": [
            {"id": "n1", "label": "受体", "kind": "process", "group": "cyto"},
            {"id": "n2", "label": "核内转录", "kind": "entity", "group": "nuc"},
            {"id": "n3", "label": "SMAD7", "kind": "hexagon", "group": "cyto"},
        ],
        "edges": [{"from": "n1", "to": "n2", "label": "入核", "kind": "arrow"},
                  {"from": "n3", "to": "n1", "label": "抑制", "kind": "inhibit"}],
        "groups": [{"id": "cyto", "label": "细胞质"},
                   {"id": "nuc", "label": "细胞核"}],
    }
    out2 = TD / "groups.svg"
    D.render_diagram(SPEC2, out2)
    root = ET.fromstring(out2.read_text("utf-8"))
    comps = [e for e in root.iter()
             if e.tag.replace(NS, "") == "rect" and e.get("class") == "compartment"]
    truth(len(comps) >= 2, "C1 成员不连续 ⇒ 真拆成多块区室框")
    titles = [e.find(f"{NS}title") for e in comps]
    truth(all(t is not None and (t.text or "").strip() for t in titles),
          "C2 ★ 每块框都带 <title> group id（身份靠结构，不靠可见文案）")
    label = "细胞质"
    visible = ["".join(e.itertext()) for e in root.iter()
                if e.tag.replace(NS, "") == "text" and "".join(e.itertext()) == label]
    truth(len(visible) < len(comps),
          f"C3 ★ 可见标签 {len(visible)} 个 < 框 {len(comps)} 个（重复标题已去掉）")
    truth(len(comps) > len(visible),
          "C3b 旧行为「每块都写标签」会更多 ⇒ 这条判据有分辨率")
    title_band = D.TITLE_SIZE * 1.6
    tops = [float(e.get("y")) for e in comps]
    truth(all(y >= title_band for y in tops),
          f"C4 ★ 区室框顶 {min(tops):.0f}px ≥ 标题带 {title_band:.0f}px"
          "（标题不再被虚线框横穿）")

    # ══ D 宽图 warning 给可执行的数值修法 ════════════════════
    print("\n── D 宽图反馈闭环 ──")
    wide = dict(SPEC, width_mm=120)
    out3 = TD / "wide.svg"
    rep3 = D.render_diagram(wide, out3)
    warn = "\n".join(rep3.get("warnings") or [])
    hit = re.search(r"width_mm 改成 ≥(\d+)mm", warn)
    truth(hit is not None, "D1 宽图 warning 里给出 width_mm 建议值（不是三个模糊选项）")
    # 2026-11-14：判据从「≥1.1 倍声明宽度」改成「真的装得下自然宽度」。
    # 形状尺度加了上限后，自然宽度只比声明宽一点（旧阈值 1.1 倍反而会逼工具
    # 虚报一个更大的数）。物理真值 = 自然宽度 px × 25.4/96，与实现无关。
    nat_mm = rep3["width_px"] * 25.4 / 96.0
    truth(bool(hit) and int(hit.group(1)) >= 120
          and int(hit.group(1)) >= nat_mm - 1.0,
          f"D2 建议值 ≥ 声明宽度且装得下自然宽度 {nat_mm:.0f}mm（字不缩）")
    rep4 = D.render_diagram(dict(SPEC, width_mm=500), TD / "nowide.svg")
    truth(not any("改成 ≥" in x for x in (rep4.get("warnings") or [])),
          "D3 正控 宽度给足时不再报这条 warning")
    truth(re.search(r"width_mm 改成 ≥(\d+)mm", warn.replace("≥", "≈")) is None,
          "D4 ★ 抹掉数值标记 ⇒ 判据当场翻红（不是恒真）")

    # ══ E 浏览器真尺子（缺件如实 SKIP，不冒充通过）════════════
    print("\n── E 浏览器实测层 ──")
    try:
        import playwright  # noqa: F401
    except ImportError:
        skip("E1 playwright 缺席，真实测未跑")
    else:
        m = M.measure(out)
        if not m.get("ok"):
            skip(f"E1 浏览器量不到：{m.get('error', '')[:90]}")
        else:
            q = Q.audit_svg(out, layout=rep["layout"], measured=m)
            eq(q["tier"], "measured", "E1 浏览器量到全部文字 ⇒ tier=measured")
            v = next(g["verdict"] for g in q["gates"]
                     if g["name"] == "text_containment")
            eq(v, "PASS", "E2 ★ 真产物文字容纳实测 PASS（交付物质量的硬读数）")
            eq(q["not_auditable"], [], "E3 没有「审不了」的门")
            eq(q["blocking"], [], "E4 没有 blocking（门与肉眼一致）")

    rg = (ROOT / "regress.py").read_text(encoding="utf-8")
    truth('T("diagram-quality"' in rg, "E5 判据已挂进全套回归")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 交付物质量判据全部通过")
