# -*- coding: utf-8 -*-
"""aiwriter 独立自检（不依赖 rongke，覆盖正反例、六阶段闭环、五连互证、首现序编译与与排版互通）。"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from aiwriter import serve
from aiwriter.state import Writer, apply


def ok(cond: bool, msg: str) -> None:
    if not cond:
        print(f"[FAIL] {msg}")
        raise AssertionError(msg)
    print(f"[PASS] {msg}")


def eq(got, want, msg: str) -> None:
    if got != want:
        print(f"[FAIL] {msg}: got={got!r}, want={want!r}")
        raise AssertionError(f"{msg}: got={got!r}, want={want!r}")
    print(f"[PASS] {msg}")


def _check_zero_deps() -> None:
    pkg_dir = Path(__file__).resolve().parent
    bad_imports = []
    bad_deletes = []
    for py in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for al in node.names:
                    if al.name == "rongke" or al.name.startswith("rongke."):
                        bad_imports.append((py.name, al.name))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "rongke" or mod.startswith("rongke."):
                    bad_imports.append((py.name, mod))
            elif isinstance(node, ast.Attribute) and node.attr in ("unlink", "remove", "rmtree"):
                bad_deletes.append((py.name, node.attr))
    eq(bad_imports, [], "aiwriter 不能 import rongke.*")
    eq(bad_deletes, [], "aiwriter 严禁删除文件调用（只允许原子写）")


def _test_full_workflow(root: Path) -> None:
    w = Writer(root)
    r_g = w.apply({"op": "guide"})
    ok(r_g["ok"] and "declare_criteria" in r_g["guide"], "guide 返回六阶段说明")

    r_new = w.apply({"op": "new", "mode": "review", "title": "基于工作台的 AI 学术写作方法", "target_chars": 200})
    ok(r_new["ok"] and r_new["next_action"]["op"] == "declare_criteria", "阶段1 路由到 declare_criteria")

    # 声明准则 v1
    r_c1 = w.apply({"op": "declare_criteria", "criteria": [
        {"id": "c1", "text": "讨论 AI 工具工作流"},
        {"id": "c2", "text": "包含可核验证据"},
    ]})
    ok(r_c1["ok"] and r_c1["next_action"]["op"] == "ingest_docs", "阶段2 路由到 ingest_docs")

    # 入池与去重
    r_in1 = w.apply({"op": "ingest_docs", "docs": [
        {"doc_id": "docB", "title": "工作台范式对照实验", "authors": "Li S", "journal": "软件学报", "year": 2024,
         "fulltext": "本文对比了一体生成与分章增量写作工作台，结果显示引用准确率提升显著。"},
        {"doc_id": "docA", "title": "科研综述引文回溯规范", "authors": "Zhang Z", "journal": "情报学报", "year": 2023,
         "fulltext": "综述撰写中所有重要结论均须提供原始页码与逐字摘录作为追溯依据。"},
        {"doc_id": "docX", "title": "无关广告文本", "authors": "Anon", "year": 2020},
    ]})
    eq((r_in1["n_new"], r_in1["n_dup"]), (3, 0), "首次入池 3 篇")
    r_in2 = w.apply({"op": "ingest_docs", "docs": [
        {"doc_id": "docb", "doi": "10.1000/b"},
    ]})
    eq((r_in2["n_new"], r_in2["n_dup"]), (0, 1), "doc_id 大小写无关去重并回填 DOI")
    ok(r_in2["next_action"]["op"] == "batch_screen", "阶段2 下一步路由到 batch_screen")

    # 负例：缺少筛选理由
    r_bad_s = w.apply({"op": "batch_screen", "decisions": [
        {"doc_id": "docA", "verdict": "include", "reason": "", "criteria_met": ["c1", "c2"]},
    ]})
    ok(not r_bad_s["ok"] and "reason" in r_bad_s["error"], "筛选缺理由必须拒绝")

    # 正例筛选
    r_scr = w.apply({"op": "batch_screen", "decisions": [
        {"doc_id": "docA", "verdict": "include", "reason": "覆盖证据规范", "criteria_met": ["c1", "c2"]},
        {"doc_id": "docB", "verdict": "include", "reason": "含工作台对照实验", "criteria_met": ["c1", "c2"]},
        {"doc_id": "docX", "verdict": "exclude", "reason": "非学术研究", "criteria_met": ["c1", "c2"]},
    ]})
    ok(r_scr["ok"] and r_scr["next_action"]["op"] == "add_cards", "筛选完路由到 add_cards")

    # 准则变更自动使旧筛选失效
    r_c2 = w.apply({"op": "declare_criteria", "criteria": [
        {"id": "c1", "text": "讨论 AI 工具工作流"},
        {"id": "c2", "text": "包含可核验证据或规范"},
    ]})
    ok(r_c2["ok"] and r_c2["next_action"]["op"] == "batch_screen", "准则版本递增后旧筛选自动失效")
    r_scr2 = w.apply({"op": "batch_screen", "decisions": [
        {"doc_id": "docA", "verdict": "include", "reason": "重筛纳入", "criteria_met": ["c1", "c2"]},
        {"doc_id": "docB", "verdict": "include", "reason": "重筛纳入", "criteria_met": ["c1", "c2"]},
        {"doc_id": "docX", "verdict": "exclude", "reason": "重筛排除", "criteria_met": ["c1", "c2"]},
    ]})
    ok(r_scr2["ok"] and r_scr2["next_action"]["op"] == "add_cards", "重筛完成后恢复路由到 add_cards")

    # 精读卡 + quote 原文回溯正反例
    r_cards = w.apply({"op": "add_cards", "cards": [
        {"doc_id": "docA", "claim": "核心结论必须绑定原页码与原文摘录", "page": 18,
         "quote": "综述撰写中所有重要结论均须提供原始页码与逐字摘录作为追溯依据。", "chapter_hint": "ch1"},
        {"doc_id": "docB", "claim": "分章工作台提升引用准确率", "page": 9,
         "quote": "结果显示引用准确率提升显著", "chapter_hint": "intro"},
        {"doc_id": "docA", "claim": "一条编造引文测试", "page": 99,
         "quote": "这句话在原文中并不存在"},
    ]})
    eq(r_cards["n_verified"], 2, "add_cards 只对原文精确命中记 quote_in_fulltext=True")
    cards_a = next(e["cards"] for e in w.state["pool"] if e["doc_id"] == "docA")
    eq([c["quote_in_fulltext"] for c in cards_a], [True, False], "第1张核真、第2张未命中原文")

    # 大纲绑定 + 绑定缺口负例
    w.apply({"op": "set_outline", "chapters": [
        {"cid": "intro", "title": "0 引言", "target_chars": 40, "doc_ids": ["docX", "ghost"], "unnumbered": True},
        {"cid": "ch1", "title": "工作台设计", "target_chars": 60, "doc_ids": ["docA"]},
    ]})
    rv_bad = w.apply({"op": "verify"})
    ok(not rv_bad["ok"], "大纲绑定排除文献/池外文献时 verify 不通过")
    ok(any(g["code"] == "OUTLINE_BINDING_GAP" for g in rv_bad["gaps"]), "报告 OUTLINE_BINDING_GAP")

    # bind_chapter 修复绑定并测试 evidence_pack
    w.apply({"op": "bind_chapter", "cid": "intro", "doc_ids": ["docB"]})
    # 回归：增量追加 add_doc_ids / mode="merge" 不覆盖已有绑定且自动去重
    w.apply({"op": "bind_chapter", "cid": "ch1", "add_doc_ids": ["docB", "docA"]})
    ch1_after_add = next(c for c in w.state["outline"] if c["cid"] == "ch1")
    eq(ch1_after_add["doc_ids"], ["docA", "docB"], "bind_chapter(add_doc_ids) 增量合并且去重")
    w.apply({"op": "bind_chapter", "cid": "ch1", "doc_ids": ["docB", "docA"], "mode": "merge"})
    ch1_after_merge = next(c for c in w.state["outline"] if c["cid"] == "ch1")
    eq(ch1_after_merge["doc_ids"], ["docA", "docB"], "bind_chapter(mode='merge') 增量合并不覆盖")
    w.apply({"op": "bind_chapter", "cid": "ch1", "doc_ids": ["docA"], "mode": "replace"})
    ch1_after_rep = next(c for c in w.state["outline"] if c["cid"] == "ch1")
    eq(ch1_after_rep["doc_ids"], ["docA"], "默认 mode='replace' 仍按全量替换")
    ep = w.apply({"op": "evidence_pack", "cid": "ch1"})
    ok(ep["ok"] and len(ep["evidence"]) == 1 and ep["evidence"][0]["doc_id"] == "docA",
       "evidence_pack 只取本章绑定文献与卡片")

    # 分章起草 + 正反例（占位符/套话）
    w.apply({"op": "set_front_matter",
             "abstract": "围绕面向 AI 的学术写作工作台展开设计与实证分析。",
             "keywords": "AI 工作台；分章增量；五连互证"})
    r_bad_sec = w.apply({"op": "write_section", "cid": "intro",
                         "content": "众所周知，AI 工具日益重要，此处 TODO 补充文献[docB]。"})
    codes_bad = {i["code"] for i in r_bad_sec["section_report"]["issues"]}
    ok("PLACEHOLDER" in codes_bad and "CLICHE_HIT" in codes_bad,
       "单章起草即识别占位符（硬）与套话（软）")

    # 保存快照，随后重写章节并校验 patch_section / verify / compile
    snap = w.apply({"op": "snapshot", "label": "before_clean"})
    ok(snap["ok"], "snapshot 落盘成功")

    w.apply({"op": "write_section", "cid": "intro",
             "content": "与整篇重写相比，分章增量工作台减少了跨章遗忘[docB]，并保留可回滚状态。"})
    w.apply({"op": "patch_section", "cid": "intro", "find": "保留可回滚状态", "replace": "支持修订回滚"})
    insp = w.apply({"op": "inspect", "cid": "intro"})
    ok("支持修订回滚" in insp["section"]["content"], "patch_section 局部替换生效")
    # 回归：参数别名兼容（old_text/new_text、figure_id/title、decision）
    w.apply({"op": "patch_section", "cid": "intro", "old_text": "支持修订回滚", "new_text": "支持可逆修订"})
    ok("支持可逆修订" in w.apply({"op": "inspect", "cid": "intro"})["section"]["content"],
       "patch_section 兼容 old_text/new_text 别名")
    w.apply({"op": "patch_section", "cid": "intro", "old_text": "支持可逆修订", "new_text": "支持修订回滚"})
    rf_alias = w.apply({"op": "register_figure", "figure_id": "fig_alias", "cid": "ch1", "title": "别名附图", "kind": "table"})
    ok(rf_alias["ok"] and rf_alias["fig_id"] == "fig_alias", "register_figure 兼容 figure_id/title 别名")
    bs_alias = w.apply({"op": "batch_screen", "decisions": [{"doc_id": "docA", "decision": "include", "reason": "ok"}]})
    ok(bs_alias["ok"], "batch_screen 兼容 decision 别名")

    w.apply({"op": "write_section", "cid": "ch1",
             "content": "## 1 工作台设计\n\n### 1.1 证据对齐\n\n所有重要结论均通过精读卡绑定原始出处[docA]，并与前文证据相互印证[docB]。"})
    comp_dup = w.apply({"op": "compile", "out": "dup_head_check.md"})
    dup_md = Path(comp_dup["md"]).read_text(encoding="utf-8")
    eq(dup_md.count("## 1 工作台设计"), 1, "compile 自动剥除分节首行重复 ## 章标题")
    ok("### 1.1 证据对齐" in dup_md, "compile 保留分节内 ### 子节标题")

    rv = w.apply({"op": "verify"})
    ok(rv["ok"] and rv["n_links_ok"] == 5, f"五连核对全部通过：{rv}")

    # 首现顺序编译：intro 先引 docB 再到 ch1 引 docA => docB=[1], docA=[2]
    rc = w.apply({"op": "compile"})
    ok(rc["ok"] and rc["readback_equal"], "compile 成功且写后读回一致")
    eq(rc["citation_map"], {"docb": 1, "doca": 2}, "引注按正文首现顺序编译为 [1..N]")
    md_text = Path(rc["md"]).read_text(encoding="utf-8")
    ok("## 引言" in md_text and "## 0 引言" not in md_text, "编译自动去除零号引言")
    ok("## 1 工作台设计" in md_text, "正文第一章自动顺编为 1")
    ok("[1] Li S." in md_text and "[2] Zhang Z." in md_text, "参考文献按首现顺序同步输出")
    ok(Path(rc["studio_html"]).is_file(), "同步渲染 写作台.html")

    # 悲观锁 expected_revision 与 restore 检查
    cur_rev = w.state["revision"]
    r_conf = w.apply({"op": "set_front_matter", "keywords": "x", "expected_revision": cur_rev - 1})
    ok(not r_conf["ok"] and "REVISION_CONFLICT" in r_conf["error"], "expected_revision 冲突拦截")

    r_res = w.apply({"op": "restore", "id": "before_clean"})
    ok(r_res["ok"], "restore 回滚到检查点")
    ok("TODO" in w.state["sections"]["intro"]["content"], "restore 后正文恢复快照内容")

    # 缺失 op / 非法 JSON 容错
    ok(not w.apply({"hello": "world"})["ok"], "缺失 op 应温和报错而非 KeyError")
    ok(not apply("{bad json", root / "写作台.json")["ok"], "非法 JSON 应返回 ok=False")


def _test_http_and_cli_and_bridge(root: Path) -> None:
    sub = root / "http_cli"
    w = Writer(sub)
    # 跑通 CLI --demo
    _cli_env = dict(os.environ)
    _cli_env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-m", "aiwriter", str(sub), "--demo"],
        cwd=str(Path(__file__).resolve().parent.parent),
        env=_cli_env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    eq(proc.returncode, 0, f"CLI --demo 退出码 0：{proc.stderr}")
    demo_out = json.loads(proc.stdout)
    ok(demo_out["verify_ok"] and demo_out["compile_ok"], "CLI --demo 验证与编译均通过")
    eq(demo_out["citation_map"], {"docb": 1, "doca": 2}, "CLI --demo 首现序重排正确")

    # HTTP in-process handler 测试
    code_h, ctype_h, body_h = serve.handle_get("/health", w)
    eq(code_h, 200, "/health 200")
    ok("application/json" in ctype_h and json.loads(body_h.decode("utf-8"))["tool"] == "aiwriter", "/health JSON")
    code_p, res_p = serve.handle_post("/verify", {}, w)
    eq(code_p, 200, "/verify POST 200")
    ok(res_p["ok"], "/verify POST 返回通过")
    code_bad, res_bad = serve.handle_post("/act", {"__parse_error__": True}, w)
    eq(code_bad, 400, "非法 JSON 请求体返回 400")
    ok(not res_bad["ok"], "400 返回 ok=False")

    # 与 aitypeset 工作台无缝衔接：compiled 稿件.md 直接导入排版台
    from aitypeset.state import Typesetter
    ts = Typesetter(sub / "typeset_out")
    r_imp = ts.apply({"op": "import_markdown", "path": str(sub / "稿件.md"), "style": "journal-cn"})
    ok(r_imp["ok"], f"aiwriter 编译产物可直接导入 aitypeset：{r_imp}")
    r_diag = ts.apply({"op": "diagnose"})
    ok(r_diag["ok"] and r_diag["score"] >= 80, f"aiwriter 产出的稿件在排版台初始分高：{r_diag['score']}")
    r_ren = ts.apply({"op": "render"})
    ok(r_ren["ok"] and Path(r_ren["html"]).is_file(), "aitypeset 成功把 aiwriter 稿件渲染成可打印 HTML")


def _test_eight_step_workflow(root: Path) -> None:
    """严格八步理想工作流闭环与负控：检索下载 → 多模态建库 → 筛选 → 定纲冻结 → 先作图 → 分节写作 → 润色 → 拼装检验。"""
    w = Writer(root)
    r_new = w.apply({"op": "new", "mode": "review", "strict_workflow": True,
                     "title": "八步工作流严格闭环测试", "target_chars": 200})
    ok(r_new["ok"] and r_new["next_action"]["op"] == "record_search",
       f"strict_workflow 首步应路由到 record_search：{r_new['next_action']}")

    # 1. 检索 + 能下载的下载
    r_sr = w.apply({"op": "record_search", "query": "protoplast fusion yield", "source": "pubmed", "hits": [
        {"doc_id": "docM1", "title": "Native Yield & Table Study", "authors": "Chen Y", "journal": "Biotech", "year": 2024},
        {"doc_id": "docM2", "title": "Closed Paywall Paper", "authors": "Wang X", "journal": "JPay", "year": 2023},
    ]})
    ok(r_sr["ok"] and r_sr["n_new"] == 2 and r_sr["next_action"]["op"] == "mark_download",
       f"record_search 后应路由到 mark_download：{r_sr['next_action']}")

    fulltext_md = (
        "# 方法与结果\n"
        "原生质体融合率提升 38.5%，发酵菌丝体产量达到 14.2 mg/mL（p < 0.01）。\n\n"
        "表1 融合条件比较\n"
        "| 组别 | 融合率(%) | 产量(mg/mL) |\n"
        "| --- | --- | --- |\n"
        "| 对照 | 18.2 | 8.4 |\n"
        "| 优化 | 38.5 | 14.2 |\n\n"
        "![融合菌株电镜形态](fig_fusion.png)\n"
        "图1 融合前后菌丝体电镜对比\n"
    )
    r_dl = w.apply({"op": "mark_download", "downloads": [
        {"doc_id": "docM1", "downloaded": True, "file": "docM1.pdf", "route": "europepmc", "text": fulltext_md},
        {"doc_id": "docM2", "downloaded": False, "error": "paywall_only"},
    ]})
    eq((r_dl["n_downloaded"], r_dl["n_unavailable"]), (1, 1), "记录 1 篇已下载 + 1 篇不可达")
    ok(r_dl["next_action"]["op"] == "analyze_multimodal", f"下载后路由到 analyze_multimodal：{r_dl['next_action']}")

    # 2. 多模态建知识库
    r_mm = w.apply({"op": "analyze_multimodal", "doc_id": "docM1", "chapter_hint": "ch1"})
    ok(r_mm["ok"] and r_mm["n_analyzed"] == 1 and r_mm["n_cards_added"] >= 3,
       f"多模态抽取应生成文本/表/图/指标多模态卡：{r_mm}")
    mm_kb = next(e["multimodal_kb"] for e in w.state["pool"] if e["doc_id"] == "docM1")
    ok(len(mm_kb["tables"]) >= 1 and len(mm_kb["figures"]) >= 1 and len(mm_kb["metrics"]) >= 1,
       f"multimodal_kb 须包含 tables/figures/metrics：{mm_kb}")

    # 3. 准则与筛选
    w.apply({"op": "declare_criteria", "criteria": [{"id": "c1", "text": "具备实验量化指标"}]})
    w.apply({"op": "batch_screen", "decisions": [
        {"doc_id": "docM1", "verdict": "include", "reason": "含定量表格与电镜图", "criteria_met": ["c1"]},
        {"doc_id": "docM2", "verdict": "exclude", "reason": "无全文不可核验", "criteria_met": ["c1"]},
    ]})

    # 4. 负控：未冻结大纲禁写正文；定纲缺少 required_info 禁冻结
    r_bad_outline = w.apply({"op": "set_outline", "chapters": [
        {"cid": "ch1", "title": "融合工艺优化", "target_chars": 80, "doc_ids": ["docM1"], "figure_ids": ["fig1", "tbl1"]},
    ]})
    ok(r_bad_outline["ok"], "set_outline 允许先落初稿")
    r_bad_freeze = w.apply({"op": "freeze_outline"})
    ok(not r_bad_freeze["ok"], "缺 required_info 时 freeze_outline 必须拒绝")
    r_bad_write1 = w.apply({"op": "write_section", "cid": "ch1", "content": "测试未冻结即写作[docM1]。"})
    ok(not r_bad_write1["ok"] and "OUTLINE_NOT_FROZEN" in r_bad_write1["error"],
       f"strict_workflow 未冻结大纲必须拒绝 write_section：{r_bad_write1}")

    # 正控定纲 + 冻结 + 篡改拦阻 + 解冻重冻
    r_ol = w.apply({"op": "set_outline", "chapters": [
        {"cid": "intro", "title": "0 引言", "target_chars": 40,
         "required_info": ["阐明原生质体融合研究背景"], "doc_ids": ["docM1"], "unnumbered": True},
        {"cid": "ch1", "title": "融合工艺与定量对比", "target_chars": 80,
         "required_info": ["38.5% 融合率", "14.2 mg/mL 产量"], "doc_ids": ["docM1"], "figure_ids": ["fig1", "tbl1"]},
    ]})
    ok(r_ol["ok"] and r_ol["next_action"]["op"] == "freeze_outline", "定纲后应路由 freeze_outline")
    r_frz = w.apply({"op": "freeze_outline"})
    ok(r_frz["ok"] and r_frz["outline_frozen"], "freeze_outline 成功")

    r_tamper = w.apply({"op": "bind_chapter", "cid": "ch1", "doc_ids": []})
    ok(not r_tamper["ok"] and "OUTLINE_FROZEN" in r_tamper["error"], "冻结后禁止 bind_chapter 改绑定")
    r_tamper2 = w.apply({"op": "set_outline", "chapters": [{"cid": "x", "title": "X"}]})
    ok(not r_tamper2["ok"] and "OUTLINE_FROZEN" in r_tamper2["error"], "冻结后禁止 set_outline 重排")
    ok(not w.apply({"op": "unfreeze_outline", "reason": ""})["ok"], "unfreeze_outline 缺原因必须拒绝")
    ok(w.apply({"op": "unfreeze_outline", "reason": "补充次级指标说明"})["ok"], "给出 reason 允许解冻")
    ok(w.apply({"op": "freeze_outline"})["ok"], "重冻大纲成功")

    # 5. 先作图：未登记 fig1/tbl1 禁写 ch1
    r_no_fig = w.apply({"op": "write_section", "cid": "ch1", "content": "未画图先写正文[docM1]。"})
    ok(not r_no_fig["ok"] and "FIGURE_NOT_READY" in r_no_fig["error"],
       f"strict_workflow 未先作图必须拒绝 write_section：{r_no_fig}")

    ok(w.apply({"op": "register_figure", "fig_id": "fig1", "cid": "ch1", "kind": "figure",
                "caption": "融合前后菌丝体电镜对比[docM1]", "file": "fig_fusion.png", "doc_ids": ["docM1"]})["ok"],
       "冻结大纲后允许先作图登记 figure")
    ok(w.apply({"op": "register_figure", "fig_id": "tbl1", "cid": "ch1", "kind": "table",
                "caption": "融合条件与产量对照[docM1]",
                "markdown": "| 组别 | 融合率 |\n| --- | --- |\n| 优化 | 38.5% |", "doc_ids": ["docM1"]})["ok"],
       "登记 table 成功")

    # 6. 分节写作：严禁一次出全文
    r_single_shot = w.apply({
        "op": "write_section", "cid": "intro",
        "content": "## 1 引言\n研究背景[docM1]。\n\n## 2 方法\n结果提升[docM1]。",
    })
    ok(not r_single_shot["ok"] and "SINGLE_SHOT_FULLTEXT" in r_single_shot["error"],
       f"单次写入多章标题必须触发 SINGLE_SHOT_FULLTEXT 拒绝：{r_single_shot}")

    ok(w.apply({"op": "write_section", "cid": "intro",
                "content": "众所周知，原生质体融合研究背景围绕真菌育种瓶颈展开[docM1]。"})["ok"], "起草 intro")
    ok(w.apply({"op": "write_section", "cid": "ch1",
                "content": "实验优化使融合率升至 38.5%，产量达到 14.2 mg/mL 产量水平[docM1]。"})["ok"], "起草 ch1")

    # 7. 润色
    r_pol = w.apply({"op": "polish_manuscript"})
    ok(r_pol["ok"] and r_pol["n_sections_polished"] == 2 and r_pol["next_action"]["op"] == "assemble",
       f"润色完成应路由 assemble：{r_pol}")
    ok("众所周知" not in w.state["sections"]["intro"]["content"], "polish_manuscript 自动清理句首套话")

    # 8. 拼装 + 检验
    r_asm = w.apply({"op": "assemble"})
    ok(r_asm["ok"] and r_asm["n_figures"] == 2 and r_asm["readback_equal"], f"拼装成功并嵌入图表：{r_asm}")
    md_out = Path(r_asm["md"]).read_text(encoding="utf-8")
    ok("![融合前后菌丝体电镜对比[1]](fig_fusion.png)" in md_out and "图 1　融合前后菌丝体电镜对比[1]" in md_out,
       "拼装后应嵌图且图题在图下方、引注转[1]")
    ok("表 1　融合条件与产量对照[1]" in md_out and "| 优化 | 38.5% |" in md_out,
       "拼装后应嵌表且表题在表上方")
    rv8 = w.apply({"op": "verify"})
    ok(rv8["ok"] and rv8["n_links_ok"] == 5, f"八步严格闭环最终 verify 通过：{rv8}")
    pipe = w.apply({"op": "status"})["workflow_pipeline"]
    ok(len(pipe) == 8 and all(s["done"] for s in pipe), f"workflow_pipeline 八步全部变绿：{pipe}")


def _test_studio_tools(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    # 准备待同步的工作区资产：文献池.json / 图表登记.json / fulltext/ / outline.md
    (root / "文献池.json").write_text(json.dumps({
        "criteria": [{"id": "C1", "text": "真实实验数据"}],
        "queries": ["fungal breeding"],
        "entries": {
            "docS1": {
                "doc_id": "docS1", "title": "Native Protoplast Fusion", "authors": "Zhang San",
                "year": 2024, "journal": "Mycologia", "doi": "https://doi.org/10.1000/test.s1.",
                "screening": {"verdict": "include", "reason": "direct", "criteria_version": 1, "criteria_met": ["C1"]},
                "cards": [{"claim": "Fusion increased yield by 35%", "page": 3, "quote": "Fusion increased yield by 35%"}],
            },
            "docBad": {
                "doc_id": "docBad", "title": "Bad Ref", "authors": "Li Si",
                "doi": "broken-doi",
                "screening": {"verdict": "include", "reason": "direct", "criteria_version": 1, "criteria_met": ["C1"]},
                "cards": [{"claim": "Extra evidence", "page": 1, "quote": "Extra"}],
            },
        },
    }, ensure_ascii=False), encoding="utf-8")
    (root / "图表登记.json").write_text(json.dumps({
        "entries": {"figS1": {"fig_id": "figS1", "cid": "ch2", "caption": "筛选流程示意图", "file": "figS1.png"}},
    }, ensure_ascii=False), encoding="utf-8")
    (root / "fulltext").mkdir(exist_ok=True)
    (root / "fulltext" / "docS1.md").write_text("Full text: Fusion increased yield by 35%.", encoding="utf-8")
    (root / "outline.md").write_text("# 同步测试综述\n\n## 0 引言\n- 引言要点A\n\n## 方法与对比\n- 核心对比参数\n", encoding="utf-8")

    w = Writer(root)
    ok(w.apply({"op": "new", "title": "同步测试综述"})["ok"], "studio_tools 初始化")
    r_sync = w.apply({"op": "sync_workspace"})
    sync_rep = r_sync.get("sync") or {}
    ok(r_sync["ok"] and sync_rep.get("new_docs") == 2 and sync_rep.get("synced_figures") == 1
       and sync_rep.get("synced_fulltexts") == 1 and sync_rep.get("synced_outline_chapters") == 2,
       f"sync_workspace 应完整同步文献/图表/全文/大纲：{sync_rep}")
    ok(len(w.state["outline"]) == 2, "sync_workspace 导入两章大纲")

    # 结构化三线表登记 + 列数校验 + patch_table
    bad_tbl = w.apply({
        "op": "register_table", "tab_id": "tab1", "cid": "ch2",
        "caption": "性能对比<!--rk:tab:1-->\t", "headers": ["株系", "产量"],
        "rows": [["WT"]],
    })
    ok(not bad_tbl["ok"] and "列数" in bad_tbl["error"], f"register_table 列数不齐必须拒绝：{bad_tbl}")
    ok(w.apply({
        "op": "register_table", "tab_id": "tab1", "cid": "ch2",
        "caption": "性能对比<!--rk:tab:1-->\t", "headers": ["株系", "产量"],
        "rows": [["WT", "1.0 g/L"], ["M2", "1.35 g/L"]], "notes": "对照组数据[docS1]", "doc_ids": ["docS1"],
    })["ok"], "register_table 合法三线表成功")
    ok(w.apply({"op": "patch_table", "tab_id": "tab1", "rows": [["WT", "1.0 g/L"], ["M2", "1.42 g/L"]]})["ok"],
       "patch_table 更新数据行成功")

    # 写入带常见问题的草稿（并刻意设一个 "0 引言" 测 diagnose->tune 纠偏）并体检
    w.apply({"op": "set_outline", "chapters": [
        {"cid": "ch1", "title": "0 引言", "required_info": ["引言要点A"], "doc_ids": ["docS1"], "target_chars": 800},
        {"cid": "ch2", "title": "方法与对比", "required_info": ["核心对比参数"], "doc_ids": ["docS1"], "target_chars": 800},
    ]})
    long_sent = "这是一条故意构造的超级长句用来测试五维体检中的超长句检出能力" * 5 + "。"
    w.apply({"op": "write_section", "cid": "ch1",
             "content": f"众所周知，引言要点A研究如下<!--rk:sec:1-->【docS1】。\n\n{long_sent}"})
    w.apply({"op": "write_section", "cid": "ch2", "content": "核心对比参数如下[docS1]，见图 1。"})

    r_diag = w.apply({"op": "diagnose"})
    codes = {f["code"] for f in (r_diag.get("findings") or [])}
    for want in ("ZERO_CHAPTER", "MARKUP_OR_TAB_LEAK", "LONG_SENTENCE", "CLICHE_HIT",
                 "BRACKET_STYLE_MIX", "BROKEN_DOI", "MISSING_REF_YEAR", "UNREFERENCED_VISUAL"):
        ok(want in codes, f"diagnose 检出 `{want}`：{sorted(codes)}")

    # 安全自动清洗 tune
    r_tune = w.apply({"op": "tune"})
    ok(r_tune["ok"] and r_tune.get("n_changes", 0) >= 2 and r_tune["next_action"]["op"] != "tune",
       f"tune 执行清洗且不循环建议 tune：{r_tune}")
    codes_after = {f["code"] for f in ((r_tune.get("diagnose") or {}).get("findings") or [])}
    for gone in ("ZERO_CHAPTER", "MARKUP_OR_TAB_LEAK", "CLICHE_HIT", "BRACKET_STYLE_MIX"):
        ok(gone not in codes_after, f"tune 后 `{gone}` 应消失：{sorted(codes_after)}")

    # 补全 ch2 表呼应再 compile 到指定路径
    w.apply({"op": "patch_section", "cid": "ch2", "content": "核心对比参数表明M2显著提升，详情见表 1 与图 1[docS1]。"})
    r_comp = w.apply({"op": "compile", "out": "综述.md"})
    ok(r_comp["ok"] and Path(r_comp["md"]).name == "综述.md", f"compile(out='综述.md') 成功：{r_comp.get('md')}")
    md_s = Path(r_comp["md"]).read_text(encoding="utf-8")
    ok("## 引言" in md_s and "## 0 引言" not in md_s, "编译稿已去掉 0 引言")
    ok("<!--rk:" not in md_s and "\t" not in md_s and "【docS1】" not in md_s, "编译稿零 rk 标记 / tab / 中文方括号遗留")
    ok("表 1　性能对比（来源：[1]）" in md_s and "| M2 | 1.42 g/L |" in md_s, "编译稿完整输出三线表")
    html_s = Path(r_comp["studio_html"]).read_text(encoding="utf-8")
    ok("id='awDiagCard'" in html_s and "id='awTablesCard'" in html_s, "写作台.html 渲染五维体检与三线表台账")

    # GB/T 7714 中文「张三, 李四等」等字紧贴作者名边界核验
    from aiwriter.state import _norm_ref_authors
    eq(_norm_ref_authors("张三, 李四等"), "张三, 李四, 等", "紧贴「等」字能正确拆出 , 等")


def main() -> int:
    _check_zero_deps()
    with tempfile.TemporaryDirectory(prefix="aiwriter_selftest_") as td:
        root = Path(td)
        _test_full_workflow(root / "wf")
        _test_eight_step_workflow(root / "wf8")
        _test_studio_tools(root / "studio_tools")
        _test_http_and_cli_and_bridge(root / "bridge")
    print("[DONE] aiwriter 自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
