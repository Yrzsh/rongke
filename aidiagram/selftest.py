# -*- coding: utf-8 -*-
"""AI 机制图独立包自检（正负控 + 独立性 + 原子事务 + 诊断自调优 + HTTP 服务）。

    python -m aidiagram.selftest
"""
from __future__ import annotations

import ast
import http.client
import json
import re
import sys
import tempfile
import threading
from pathlib import Path

from . import __main__ as cli
from . import serve, state as S

_fail = 0


def ok(m: str) -> None:
    print(f"[PASS] {m}")


def bad(m: str) -> None:
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label: str) -> None:
    ok(label) if got == want else bad(f"{label}：期望 {want!r}，实际 {got!r}")


def truth(got, label: str) -> None:
    ok(label) if got else bad(label)


def _keys_deep(obj) -> set[str]:
    out: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            out |= _keys_deep(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _keys_deep(v)
    return out


def main() -> int:
    pkg_dir = Path(__file__).resolve().parent

    print("── 1. 独立性与卫生纪律（AST 实读）──")
    bad_imports: list[str] = []
    del_hits: list[str] = []
    del_re = re.compile(
        r"\b(?:os\.remove|os\.unlink|os\.rmdir|os\.removedirs|shutil\.rmtree)\s*\("
        r"|\.unlink\s*\(|\.rmtree\s*\("
    )
    for py in sorted(pkg_dir.glob("*.py")):
        src = py.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("rongke"):
                        bad_imports.append(f"{py.name}:{alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("rongke") and py.name != "studio.py":
                    bad_imports.append(f"{py.name}:{mod}")
        for m in del_re.finditer(src):
            del_hits.append(f"{py.name}:{m.group(0)}")
    eq(bad_imports, [], "A1 核心模块零 rongke 依赖（studio.py 仅可选桥接）")
    eq(del_hits, [], "A2 全包零删除调用（只挪不删）")

    with tempfile.TemporaryDirectory(prefix="aidiagram_test_") as td:
        root = Path(td)
        d = S.Diagram(root)

        print("\n── 2. 渐进披露目录与 SmartArt 模板 ──")
        cat = d.apply({"op": "catalog"})
        eq(cat["ok"], True, "B1 catalog 成功")
        truth(len(cat["catalog"]["diagram"]["bio_icons"]) >= 25,
              "B1b 目录含 25 种以上生物图元")
        pats = d.apply({"op": "patterns"})
        eq(pats["ok"], True, "B2 patterns 列出模板")
        pat_names = {p["pattern"] for p in pats["patterns"]}
        eq(pat_names, {"cascade", "feedback_loop", "cell_signaling",
                       "crosstalk", "ab_comparison", "bio_pathway",
                       "pipeline_arch", "multiscale", "branch_decision", "closed_loop"},
           "B2b 10 类科研机制模板齐全")

        # 逐个模板真实例化并渲染验证
        for pname, params in [
            ("cascade", {"steps": ["刺激", "信号传递", "效应"]}),
            ("feedback_loop", {"axis": ["配体", "受体", "激酶", "转录"],
                               "regulator": {"id": "inh", "label": "SMAD7", "kind": "hexagon"}}),
            ("cell_signaling", {"ligand": "TGF-β", "receptor": "TβRII",
                                "cytosol": ["SMAD2/3"], "nucleus": ["靶基因"],
                                "cell_membrane": True}),
            ("crosstalk", {"pathway_a": ["A1", "A2"], "pathway_b": ["B1", "B2"],
                           "crosstalks": [{"from": "a1", "to": "b2", "kind": "inhibit"}]}),
            ("ab_comparison", {"panel_a": {"label": "对照组", "steps": ["稳态", "维持"]},
                               "panel_b": {"label": "模型组", "steps": ["失衡", "病变"]}}),
            ("bio_pathway", {"receptor": "METTL3", "mrna": "SLC7A11 mRNA"}),
            ("pipeline_arch", {"inputs": ["转录组", "蛋白组"], "preprocess": "质控对齐",
                               "modules": ["编码", "融合"], "outputs": ["分型预测"]}),
            ("multiscale", {"nano_or_mol": "LNP", "organelle": "细胞核",
                            "cellular": "T细胞", "tissue_or_invivo": "肿瘤消退"}),
            ("branch_decision", {"upstream": "DNA 损伤", "switch": "p53 激活",
                                 "branches": [{"condition": "轻度", "target": "修复"},
                                              {"condition": "重度", "target": "凋亡"}]}),
            ("closed_loop", {"stages": ["感知", "决策", "执行"], "loop_label": "测量反馈"}),
        ]:
            sub_d = S.Diagram(root / f"pat_{pname}")
            ra = sub_d.apply({"op": "apply_pattern", "pattern": pname, "params": params})
            rr = sub_d.apply({"op": "render"})
            truth(ra["ok"] and rr["ok"] and Path(rr["svg"]).is_file()
                  and Path(rr["studio_html"]).is_file(),
                  f"B3 模板 {pname} 实例化并真出 SVG + 机制图.html")

        print("\n── 3. 链式 DSL（chain）、自动图例与多 panel ──")
        rc = d.apply({
            "op": "new", "title": "链式通路测试", "direction": "LR", "width_mm": 220,
        })
        eq(rc["ok"], True, "C1 new 建空场景")
        r_chain = d.apply({
            "op": "chain",
            "links": [
                "dc|树突状细胞|免疫|dendritic -> tcell|CD8+ T 细胞|免疫|cell_t : 呈递",
                "tcell *-> tumor|肿瘤细胞|靶标|tumor : 杀伤",
                "reg|调节因子|免疫 -| tcell : 抑制",
                "TGF-β -> TβRII *-> SMAD2/3 : 磷酸化",
            ],
        })
        eq(r_chain["ok"], True, "C2 chain 一句话建立节点+区室+多种语义边（含希腊字母/斜杠生物名）")
        eq(r_chain["revision"], 2, "C2b chain 在单次事务里完成（revision +1）")
        kinds_got = {(e["from"], e["to"]): e["kind"] for e in d.state["edges"]}
        eq(kinds_got.get(("dc", "tcell")), "arrow", "C2c -> 解析为 arrow")
        eq(kinds_got.get(("tcell", "tumor")), "phospho", "C2d *-> 解析为 phospho")
        eq(kinds_got.get(("reg", "tcell")), "inhibit", "C2e -| 解析为 inhibit")

        # 负控：坏 chain 语法不落盘
        raw_before = d.state_path.read_bytes()
        bad_ch = d.apply({"op": "chain", "links": ["只有单个词没有箭头"]})
        eq(bad_ch["ok"], False, "C3 负控：非法 chain 语法被拦")
        eq(d.state_path.read_bytes(), raw_before, "C3b 失败后盘上状态逐字节未变")

        # 自动图例
        rl = d.apply({"op": "auto_legend"})
        eq(rl["ok"], True, "C4 auto_legend 成功")
        truth(len(d.state["legend"]) >= 3, "C4b 自动提取了图元与特殊边图例")
        truth(_keys_deep(d.state).isdisjoint(set(S.FORBIDDEN_GEOMETRY_KEYS)),
              "C5 状态文件永远不存任何几何键")

        # 事务回滚 + 乐观锁
        r_snap = d.apply({"op": "snapshot", "label": "before_bad"})
        eq(r_snap["ok"], True, "C6 snapshot 成功")
        raw_snap = d.state_path.read_bytes()
        bad_batch = d.apply({
            "op": "batch",
            "ops": [
                {"op": "add_node", "id": "temp1", "label": "临时"},
                {"op": "set_node", "id": "not_exist", "label": "炸"},
            ],
        })
        eq((bad_batch["ok"], bad_batch.get("rolled_back")), (False, True),
           "C7 负控：batch 中途失败整笔回滚")
        eq(d.state_path.read_bytes(), raw_snap, "C7b 盘上逐字节未变")
        truth(not (root / "机制图.tx.json").exists(), "C7c 临时事务文件不留盘上")

        stale = d.apply({"op": "set_canvas", "title": "过期", "expected_revision": 0})
        eq(stale["ok"], False, "C8 负控：过期 expected_revision 被拦")
        truth("REVISION_CONFLICT" in stale["error"], "C8b 报出 REVISION_CONFLICT")

        # 多 panel 增量增删改
        dp = S.Diagram(root / "multipanel")
        dp.apply({"op": "new", "title": "多面板图"})
        dp.apply({"op": "add_panel", "id": "A", "label": "组A",
                  "spec": {"nodes": [{"id": "a1", "label": "甲"}, {"id": "a2", "label": "乙"}],
                           "edges": [{"from": "a1", "to": "a2"}]}})
        dp.apply({"op": "add_panel", "id": "B", "label": "组B",
                  "spec": {"nodes": [{"id": "b1", "label": "丙"}, {"id": "b2", "label": "丁"}],
                           "edges": [{"from": "b1", "to": "b2", "kind": "inhibit"}]}})
        rp = dp.apply({"op": "render"})
        eq(rp["ok"], True, "C9 增量 add_panel 多面板出图成功")

        # 行内标签 chain + 多边端口分流 + 同层区室聚拢 + 一站式 compose
        dc = S.Diagram(root / "chain_inline")
        r_ci = dc.apply({
            "op": "chain",
            "title": "行内标签与平行边测试",
            "links": "s1|蛋白A -[磷酸化激活]-> s2|激酶B *[修饰]-> s3|靶基因\n"
                     "s1 -[抑制]-> s2\ns1 -- 协同 --> s3",
        })
        eq(r_ci["ok"], True, "C10 chain 支持字符串 links 与行内标签（含 Mermaid 语法）")
        ci_edges = dc.state["edges"]
        eq((ci_edges[0]["label"], ci_edges[1]["kind"], ci_edges[1]["label"], ci_edges[3]["label"]),
           ("磷酸化激活", "phospho", "修饰", "协同"),
           "C10b 行内边标签与语义解析精确")
        r_ci_ren = dc.apply({"op": "render"})
        man_ci = json.loads(Path(r_ci_ren["layout"]).read_text(encoding="utf-8"))
        e_pair = [e for e in man_ci["edges"] if e["from"] == "s1" and e["to"] == "s2"]
        truth(len(e_pair) == 2 and e_pair[0]["points"][0][1] != e_pair[1]["points"][0][1],
              "C11 正控：同对节点多条平行边按端口错开，不重合成一根线")
        p7 = next(i for i in (r_ci_ren["craft"].get("items") or []) if i["id"] == "P7")
        eq(p7["level"], "PASS", "C11b 工艺审计 P7 多边分离通过")

        # 同层交错区室聚拢
        d_grp_clean = S.Diagram(root / "interleaved_clean")
        rc_grp = d_grp_clean.apply({
            "op": "compose", "title": "同层区室聚拢",
            "links": [
                "root|上游 -> a1|甲1|G1",
                "root -> b1|乙1|G2",
                "root -> a2|甲2|G1",
            ],
        })
        p5_g = next(i for i in (rc_grp["craft"].get("items") or []) if i["id"] == "P5")
        truth(p5_g["level"] != "FAIL", "C12 正控：同层同一区室节点自动聚拢，区室框不相互吞并")

        # 一站式 compose（模板 + links 叠加 + 自动图例 + 自动调优 + 出图）
        d_comp = S.Diagram(root / "compose_one")
        rco = d_comp.apply({
            "op": "compose",
            "pattern": "cell_signaling",
            "params": {"ligand": "Wnt", "receptor": "Frizzled", "cytosol": ["β-catenin"], "nucleus": ["TCF/LEF"]},
            "links": ["cyto_1 -| APC|APC|胞质 : 降解"],
        })
        truth(rco["ok"] and Path(rco["svg"]).is_file() and Path(rco["studio_html"]).is_file()
              and rco["revision"] == 1 and len(d_comp.state["legend"]) >= 1,
              "C13 正控：compose 一次调用完成模板+链式叠加+自动图例+调优+出图")

        # pathway 模式链式自动拓扑布局（省略 at）与 auto_legend
        d_pw_chain = S.Diagram(root / "pathway_chain")
        r_pwc = d_pw_chain.apply({
            "op": "compose", "mode": "pathway", "title": "链式细胞通路自动排布",
            "links": [
                "rec1|RTK 受体|A|receptor|membrane -> kin1|RAS/RAF 激酶|A|protein|cytosol : 激活",
                "kin1 *[磷酸化]-> tf1|JUN 转录因子|N|dna|nucleus",
                "mito1|线粒体|A|mito -| kin1 : 代谢抑制",
            ],
            "measure_browser": True,
        })
        truth(r_pwc["ok"] and r_pwc["craft"]["ok"] and len(d_pw_chain.state["legend"]) >= 3,
              "C14 正控：pathway 省略 at 时按拓扑与生物区带自动错落布局并生成图例")
        if (r_pwc.get("quality") or {}).get("tier") == "measured":
            eq(r_pwc["quality"].get("blocking"), [], "C14b pathway 链式自动布局浏览器实测七道门零阻断")

        print("\n── 4. 视觉诊断（diagnose）与自调优（tune）正负控 ──")
        dt = S.Diagram(root / "tune_case")
        dt.apply({
            "op": "apply_pattern", "pattern": "cascade",
            "params": {
                "title": "过窄画布负控", "direction": "LR", "width_mm": 55,
                "steps": ["配体结合步骤", "受体二聚化激活", "胞质激酶磷酸化", "核内转录调控", "下游基因表达"],
            },
        })
        diag0 = dt.apply({"op": "diagnose"})
        eq(diag0["ok"], False, "D1 正控：过窄 55mm 横排使正文 < 5pt ⇒ diagnose 判未过")
        truth(len(diag0["suggested_ops"]) >= 1, "D1b diagnose 给出可执行 suggested_ops")
        tuned = dt.apply({"op": "tune"})
        eq((tuned["ok"], tuned["changed"]), (True, True), "D2 tune 自动优化并落盘")
        diag1 = dt.apply({"op": "diagnose"})
        truth(diag1["score"] > diag0["score"], "D2b 调优后诊断得分提升")
        truth(diag1["fit"]["placed"]["body_pt_if_placed"] >= 5.5,
              "D2c 调优后摆入字号恢复 ≥ 5.5pt")

        # 负控：语义本身超长（60 字符大节点），布局调优修不好，必须如实报出 remaining_issues
        dbad = S.Diagram(root / "unfixable")
        dbad.apply({
            "op": "apply_pattern", "pattern": "cascade",
            "params": {
                "title": "语义不可修负控", "width_mm": 200,
                "steps": [
                    {"id": "s1", "label": "短"},
                    {"id": "s2", "label": "这是一个超级无比冗长导致节点本身被撑爆超过三点四倍上限的长标签ABCDEFGHIJKLMN"},
                ],
            },
        })
        tbad = dbad.apply({"op": "tune"})
        truth(any(i["id"] == "P2" and i["level"] == "FAIL"
                  for i in tbad.get("remaining_issues", [])),
              "D3 负控：布局调优修不好过长语义标签 ⇒ 如实留在 remaining_issues，不假装全绿")

        # 多面板过窄 width_mm 的 diagnose -> tune 闭环
        dp_narrow = S.Diagram(root / "panels_narrow")
        dp_narrow.apply({
            "op": "apply_pattern", "pattern": "ab_comparison",
            "params": {"width_mm": 55, "direction": "LR",
                       "panel_a": {"label": "对照组", "steps": ["基础刺激", "信号传递", "稳态输出"]},
                       "panel_b": {"label": "处理组", "steps": ["药物干预", "通路阻断", "肿瘤抑制"]}},
        })
        dp_d0 = dp_narrow.apply({"op": "diagnose"})
        eq(dp_d0["ok"], False, "D4 负控：多面板 55mm 过窄 ⇒ diagnose 判未过")
        dp_t = dp_narrow.apply({"op": "tune"})
        eq((dp_t["ok"], dp_t["changed"]), (True, True), "D4b tune 自动扩宽多面板")
        dp_d1 = dp_narrow.apply({"op": "diagnose"})
        truth(dp_d1["ok"] and dp_d1["score"] > dp_d0["score"], "D4c 调优后多面板诊断通过")

        # pathway 升级验证：新图元、host 吸附、A* 避障、PW4 过窄判红与 tune 修复
        dpw = S.Diagram(root / "pathway_adv")
        dpw.apply({"op": "new", "mode": "pathway", "title": "高级科研通路", "width_mm": 60})
        dpw.apply({"op": "add_panel", "id": "A", "title": "信号与转录调控", "tone": "sand"})
        dpw.apply({"op": "add_element", "id": "mito1", "kind": "mito", "panel": "A",
                   "at": [0.50, 0.22], "label": "线粒体"})
        dpw.apply({"op": "add_element", "id": "rec1", "kind": "receptor", "panel": "A",
                   "region": "membrane", "at": [0.18, 0.5], "tone": "blue", "label": "RTK 受体"})
        dpw.apply({"op": "add_element", "id": "kin1", "kind": "protein", "panel": "A",
                   "at": [0.18, 0.65], "tone": "cyan", "label": "下游激酶"})
        dpw.apply({"op": "add_element", "id": "blk1", "kind": "complex", "panel": "A",
                   "at": [0.50, 0.65], "tone": "clay", "label": "阻挡复合物"})
        dpw.apply({"op": "add_element", "id": "dna1", "kind": "dna", "panel": "A",
                   "at": [0.82, 0.65], "label": "靶基因启动子"})
        dpw.apply({"op": "add_element", "id": "mod_p", "kind": "mod", "panel": "A",
                   "host": "blk1", "site": 0.5, "label": "P"})
        dpw.apply({"op": "add_relation", "from": "rec1", "to": "kin1", "kind": "activate"})
        dpw.apply({"op": "add_relation", "from": "kin1", "to": "dna1",
                   "kind": "phospho", "label": "绕行调控"})
        pw_d0 = dpw.apply({"op": "diagnose"})
        eq(pw_d0["ok"], False, "D5 负控：pathway width_mm=60mm 过窄 ⇒ PW4 字号门打红")
        pw_t = dpw.apply({"op": "tune"})
        eq((pw_t["ok"], pw_t["changed"]), (True, True), "D5b pathway tune 自动调宽")
        pw_r = dpw.apply({"op": "render", "measure_browser": True})
        eq(pw_r["ok"], True, "D5c pathway 高级图元出图成功")
        if (pw_r.get("quality") or {}).get("tier") == "measured":
            eq(pw_r["quality"].get("blocking"), [], "D5g pathway 浏览器实测七道门零阻断")
        man_pw = json.loads(Path(pw_r["layout"]).read_text(encoding="utf-8"))
        eb_pw = {e["id"]: e["box"] for e in man_pw["elements"]}
        blk_b, mod_b = eb_pw["blk1"], eb_pw["mod_p"]
        dist_host = abs((mod_b[1] + mod_b[3]) / 2 - blk_b[1])
        truth(dist_host <= 18.0, f"D5d mod 紧贴宿主 blk1 边缘（距 {dist_host:.1f}px）")
        pts_rel = next(r for r in man_pw["relations"] if r["from"] == "kin1")["points"]
        truth(len(pts_rel) > 2, f"D5e 连线遇到中间障碍 blk1 自动触发 A* 绕行（折点数 {len(pts_rel)}）")
        truth(pw_r["craft"]["ok"], f"D5f pathway 工艺审计全绿（{pw_r['craft']['items']}）")

        print("\n── 5. 交互工作台（机制图.html）、CLI 与 HTTP 服务 ──")
        rend = d.apply({"op": "render"})
        eq(rend["ok"], True, "E1 render 成功")
        html_txt = Path(rend["studio_html"]).read_text(encoding="utf-8")
        truth("<svg" in html_txt and "工艺审计" in html_txt and "aid-title" in html_txt,
              "E1b 机制图.html 自包含嵌入 SVG 与工艺审计面板")

        cli_root = root / "cli_demo"
        rc_demo = cli.demo(cli_root)
        eq(rc_demo, 0, "E2 CLI --demo 一键演示通过")
        truth((cli_root / "机制图.svg").is_file() and (cli_root / "机制图.html").is_file(),
              "E2b CLI 产出 SVG 与 HTML 工作台")
        man_demo = json.loads((cli_root / "机制图.layout.json").read_text(encoding="utf-8"))
        inh_e = next(e for e in man_demo["edges"] if e.get("kind") == "inhibit")
        truth(inh_e.get("label_box") is not None and any(
            it.get("edge_kind") == "inhibit" for it in (man_demo.get("legend") or [])
        ), "E2c 回边标签贴弧顶居中且图例携带真语义线型")
        svg_demo = (cli_root / "机制图.svg").read_text(encoding="utf-8")
        truth("#B23A2E" in svg_demo, "E2d inhibit 回边实线与箭头真染红色")

        # HTTP 路由处理器冒烟（不依赖绑定本地端口，兼容沙盒/无网环境）
        ws = S.Diagram(root / "http_ws")
        st_h, _, d_h = serve.handle_get("/health", ws)
        eq((st_h, json.loads(d_h)["tool"]), (200, "aidiagram"), "E3 HTTP /health")
        st_c, _, d_c = serve.handle_get("/catalog", ws)
        eq((st_c, "diagram" in json.loads(d_c)), (200, True), "E3b HTTP /catalog")
        st_p, _, d_p = serve.handle_get("/patterns", ws)
        eq((st_p, len(json.loads(d_p)["patterns"]) >= 6), (200, True), "E3c HTTP /patterns")
        st_a, d_a = serve.handle_post("/act", {"op": "chain", "links": ["A -> B -> C"]}, ws)
        eq((st_a, d_a["ok"]), (200, True), "E3d HTTP POST /act chain")
        st_r, d_r = serve.handle_post("/render", {}, ws)
        eq((st_r, d_r["ok"]), (200, True), "E3e HTTP POST /render")
        st_t, d_t = serve.handle_post("/tune", {}, ws)
        eq((st_t, d_t["ok"]), (200, True), "E3f HTTP POST /tune")
        st_s, _, d_s = serve.handle_get("/svg", ws)
        eq((st_s, b"<svg" in d_s), (200, True), "E3g HTTP /svg")
        st_w, _, d_w = serve.handle_get("/", ws)
        eq((st_w, b"<!doctype html>" in d_w.lower()), (200, True), "E3h HTTP / HTML 工作台")

    print()
    if _fail:
        print(f"[FAIL] 失败 {_fail} 项")
        return 1
    print("[DONE] AI 机制图独立工具自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
