# -*- coding: utf-8 -*-
"""稿件台常驻插件判据（2026-11-09）。

用户裁决：**稿件台只是前端，没必要放在预设里；有些插件必须加载**。
所以这里两个方向都钉死：
  · 正控：ALWAYS_ON 能力无条件加载 / 体例段进 SYSTEM / 三个工具真可调；
  · 负控：任何 presets/*.json 不点名它、前端没有对应胶囊、baseline rows 不变；
  · 格式：零号引言 / 章号 / 文献表内部标注真被查出来，且规范化后硬问题归零；
  · 纪律：只给信息不加门，删掉 caps_ext 文件整条退回。
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

import rongke.caps as C
from rongke.caps import (always_on_capabilities, always_on_tool_names,
                         ensure_external_loaded, load_capability_preset)
from rongke.tools import ToolRegistry

ROOT = pathlib.Path(__file__).resolve().parent
PLUGIN = ROOT / "rongke" / "caps_ext" / "manuscript_desk.py"
# ★ 不要自己 exec 这个 .py：`@register` 会往全局注册表塞第二次，
#   之后 ensure_external_loaded 扫到同一个名字就抛「重复注册」，
#   把 baseline 判成 broken —— 那是测试夹具自造的假红灯。
#   正确做法：走产品唯一的加载入口，再从注册表取回它加载好的模块。
ensure_external_loaded()
_cls = C._REGISTRY["@external/manuscript-desk"]
M = sys.modules[_cls.__module__]

_fail = 0


def ok(m):
    print(f"[PASS] {m}")


def bad(m):
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label):
    ok(label) if got == want else bad(f"{label}：得到 {got!r}，期望 {want!r}")


def truth(got, label):
    ok(label) if got else bad(label)


# ── [1] 常驻装载：不靠预设、不靠胶囊 ──────────────────────────
eq("@external/manuscript-desk" in always_on_capabilities(), True,
   "能力声明 ALWAYS_ON，被无条件收进挂载清单")
eq("external-manuscript-desk" in (_cls.SECTION_TEXTS or {}), True,
   "体例正文是插件自带的单源文本")
# 2026-11-11 起有**七个**常驻能力。这里是显式正控：多一个/少一个都要红，
# 不许用 startswith / 包含蒙过去。
# 11-11 上午加机制图（svg-diagram）时没同步这张表，曾让本判据与
# product_doc 各红 1/2 项 —— 这次连同排版台、论文台一次性结清。
eq(always_on_tool_names(),
   ["canvas_act", "canvas_export",
    "deck_desk", "deck_make", "deck_plan", "deck_slide",
    "diagram_svg",
    "manuscript_check",
    "paper_status", "paper_studio", "typeset", "typeset_export",
    "visual_place", "visual_plan", "visual_renumber"],
   "常驻 15 工具（写作查体 2 + 图表 3 + 幻灯片 4 + 画布 2 + 机制图 1 + 排版 2 + 论文台 1）")
eq(sorted(always_on_capabilities()),
   ["@external/canvas-desk", "@external/deck-desk",
    "@external/manuscript-desk", "@external/paper-desk",
    "@external/svg-diagram", "@external/typeset-desk",
    "@external/visual-desk"],
   "七个常驻能力都在场（删任一 .py 都要少一个）")

reg = ToolRegistry()
caps = load_capability_preset("baseline", ctx={"registry": reg})
eq(caps.healthy, True, "挂了常驻能力后 baseline 仍 healthy")
eq(len(caps.report.results), 9, "baseline rows 不变（常驻能力不进预设报告）")
eq(caps.registered_tools, [], "常驻工具不进撤销清单（长命）")
for n in ("manuscript_check", "paper_studio"):
    truth(reg.get(n) is not None, f"工具已注册：{n}")
for stale in ("manuscript_desk", "manuscript_fix"):
    eq(reg.get(stale), None, f"冗余旧工具不再重复暴露给模型：{stale}")

# ★ 核心负控：常驻插件「必须加载」不等于「改 SYSTEM」。
#   baseline 逐字节等价被 stage_brief / system_assembly / presets_live 钉着，
#   这里再钉一次，防止以后有人把体例段塞回系统提示。
from rongke.contract import TaskContract
from rongke.loop import SYSTEM, initial_messages
with tempfile.TemporaryDirectory(prefix="desk_sys_") as td:
    _c = TaskContract(raw_goal="x", needs_writing=False, acceptance=[],
                      deliverables=["x.md"], stages=[])
    _sys = initial_messages(_c, topics_root=pathlib.Path(td),
                            caps=caps)[0]["content"]
eq(_sys, SYSTEM, "SYSTEM 逐字节等价（常驻插件只常驻工具，不加段）")

# 删掉 .py 自动退回：把外部能力目录换成空目录后重新扫
with tempfile.TemporaryDirectory(prefix="capext_empty_") as td:
    _orig = C.external_cap_dirs
    try:
        C.external_cap_dirs = lambda: [pathlib.Path(td)]
        C.reset_external_loader()
        eq("@external/manuscript-desk" in always_on_capabilities(), False,
           "没有这个 .py ⇒ 常驻能力自动退回（不报错）")
        eq(always_on_tool_names(), [], "没有插件 ⇒ 没有常驻工具")
    finally:
        C.external_cap_dirs = _orig
        C.reset_external_loader()
eq("@external/manuscript-desk" in always_on_capabilities(), True,
   "恢复目录后常驻能力回来（测试不污染后续）")

# ── [2] 用户裁决的负控：预设 / 胶囊里都不该出现 ────────────────
hits = [p.name for p in (ROOT / "rongke" / "presets").glob("*.json")
        if "manuscript-desk" in p.read_text(encoding="utf-8")]
eq(hits, [], "任何预设 JSON 都不点名稿件台（用户：没必要放在预设里）")
js = (ROOT / "rongke" / "web" / "static" / "workspace.js").read_text(encoding="utf-8")
# 「稿件台」本来就是右栏抽屉的名字，不能拿它当负控；只查有没有新增预设映射。
eq("manuscript-desk" in js, False, "前端没有稿件台预设映射/胶囊（它不是可选能力）")
truth('manuscript_check: "查稿件体例"' in js,
      "常驻工具在界面上说中文（不改稿件台本体，只补工具名）")
eq((ROOT / "rongke" / "presets" / "manuscript-desk.json").exists(), False,
   "不存在 manuscript-desk 预设文件")

# ── [3] 格式判据：真红正控 ────────────────────────────────────
BAD = """# 测试稿

**摘要**：短摘要。

**关键词**：甲；乙

## 0 引言
这是引言〔1〕。

## 1 方法
方法正文。

## 参考文献
说明：以下 3 条均取自本地文献库 litkb，DOI 已核验。
[1] 张三. 甲[J]. 刊, 2020. 〔库·kb12345678〕
[2] 李四. 乙[J]. 刊, 2021. 〔库·kb87654321〕
"""
r0 = M.check(BAD)
codes0 = [x["code"] for x in r0["issues"]]
for code in ("ZERO_CHAPTER", "CHAPTER_NUMBER", "PROCESS_NOTE_IN_REFS",
             "INTERNAL_DOCID"):
    truth(code in codes0, f"体例硬问题被查出：{code}")
eq(r0["hard"] > 0, True, "有问题的稿子确实报硬问题（判据能打红）")

new, changes = M.normalize(BAD)
r1 = M.check(new)
eq(r1["hard"], 0, "规范化后硬问题归零")
eq("## 0 引言" in new, False, "引言去零号")
truth("## 引言" in new, "引言保留为不编号章")
truth(any("引言去零号" in c for c in changes), "变更清单说得出改了什么")
truth(any("内部标注" in c for c in changes), "内部标注移除被记账")
eq("〔库·" in new, False, "文献条目内部标注已清除")
eq("本地文献库 litkb" in new, False, "文献表过程说明已清除")
eq("[1] 张三" in new and "〔1〕" in new, True,
   "正文与引注没被规范化误改（只改格式，不动内容）")
eq(M.normalize(new)[1], [], "规范化幂等：再跑一次不产生新变更")

# 负控：本来合规的稿子不许报错
GOOD = """# 合规稿

摘要：这是一份合规稿件。

关键词：甲；乙；丙

## 引言
引言正文〔1〕。

## 1 方法
方法正文〔1〕〔2〕。

## 2 结果
结果正文。

## 参考文献
[1] 张三. 甲[J]. 刊, 2020.
[2] 李四. 乙[J]. 刊, 2021.
"""
eq(M.check(GOOD)["hard"], 0, "合规稿零硬问题（不在正确的稿子上报错）")

GOOD_SUB = """# 合规多级章节稿

## 引言
引言正文〔1〕。

## 1 菌株选育
方法正文〔1〕。

## 2 发酵工艺优化
优化综述。

### 2.1 碳源与氮源调控
第一小节。

### 2.2 溶氧与温度策略
第二小节。

## 3 总结与展望
总结正文〔2〕。

## 参考文献
[1] 张三. 甲[J]. 刊, 2020.
[2] 李四. 乙[J]. 刊, 2021.
"""
r_sub = M.check(GOOD_SUB)
eq(r_sub["hard"], 0, "二级章含 ### 2.1/### 2.2 子节时零硬问题")
truth("CHAPTER_NUMBER" not in [x["code"] for x in r_sub["issues"]],
      "### 2.1 子节不触发 CHAPTER_NUMBER 跳号")

BAD_SKIP = """# 跳号稿

## 1 第一章
正文。

## 3 第三章
跳过第二章。
"""
r_skip = M.check(BAD_SKIP)
truth("CHAPTER_NUMBER" in [x["code"] for x in r_skip["issues"]],
      "二级章 1→3 真跳号仍触发 CHAPTER_NUMBER")

# ── [3b] 参考文献退化文本门（run 20261128-141702 实测红：edit_file 自我修复
#   失控吐出 [33a]...[33z] 字母后缀堆叠与「退化行/退化_fix」自我标注词）──
DEGENERATE_REFS = """# 退化稿

## 引言
引言正文〔1〕。

## 参考文献
[1] 张三. 甲[J]. 刊, 2020.
[33a] Wang Y, et al. Foo[J]. 2019.
[33b] Wang Y, et al. Foo[J]. 33b. 2019.
[33c] Wang Y, et al. Foo[J]. 33c. 2019.
[退化行] 退化行. 蛹虫草虫草素高产原生 garbage融合子鉴定与筛选[J]. degenerate.
"""
r_degen = M.check(DEGENERATE_REFS)
truth("DEGENERATE_REFS" in [x["code"] for x in r_degen["issues"]],
      "参考文献字母后缀堆叠/自我标注词被判为 DEGENERATE_REFS 硬问题")
eq(r_degen["hard"] > 0, True, "退化文献表确实报硬问题（不会被文献量门放过）")
eq("DEGENERATE_REFS" in [x["code"] for x in M.check(GOOD)["issues"]], False,
   "合规稿不会被误判为退化文本")

# 与 reader.js:deskTocOf 同一套标题识别
for line, want in (("## 1 引言", (2, "1 引言")), ("### 2.3 方法", (3, "2.3 方法")),
                   ("【朱批】", (1, "朱批")), ("普通正文一句。", None)):
    eq(M.toc_of(line), want, f"章节识别与稿件台同源：{line[:12]}")

# ── [4] 工具真调：写后读回才算数 ──────────────────────────────
_cwd = pathlib.Path.cwd()
with tempfile.TemporaryDirectory(prefix="desk_tool_") as td:
    os.chdir(td)
    try:
        pathlib.Path("draft.md").write_text(BAD, encoding="utf-8")
        out = reg.call("paper_studio", {"action": {"op": "fix_md", "path": "draft.md", "out": "draft_ok.md"}})
        truth(out.ok, "paper_studio(op='fix_md') 工具调用成功")
        res = json.loads(str(out.result))
        eq(res["ok"], True, "写后读回一致（工具自报 ok 由读回支撑）")
        eq(pathlib.Path("draft_ok.md").read_text(encoding="utf-8").count("## 0 引言"),
           0, "落盘文件里零号引言消失")
        d = reg.call("paper_studio", {"path": "draft_ok.md"})
        truth(d.ok, "paper_studio(path='draft_ok.md') 刷新稿件台成功")
        dres = json.loads(str(d.result))
        eq(dres["ok"], True, "稿件台数据与 HTML 都写后读回一致")
        truth(pathlib.Path("稿件台.json").exists(), "结构化数据落盘")
        h = pathlib.Path("稿件台.html").read_text(encoding="utf-8")
        truth(all(k in h for k in ("章节", "体例检查", 'id="bar"', "--zhu")),
              "HTML 含章节树 / 体例 / 进度 / 绢青朱砂配色")
        eq("http://" in h or "https://" in h, False,
           "HTML 自包含，零外部依赖")
        c = reg.call("manuscript_check", {"path": "draft_ok.md"})
        cres = json.loads(str(c.result))
        eq(cres["hard"], 0, "检查工具读回同一份规范稿")
        truth("引言不编号" in cres.get("rules", ""),
              "体例要求从工具回包给模型（过程反馈，不进 SYSTEM）")

        # ── [4b] paper_studio 工坊闭环真调：guide / sync / register_table / diagnose / tune / compile ─
        ps_g = json.loads(str(reg.call("paper_studio", {}).result))
        eq(ps_g["ok"], True, "paper_studio 无参返回指南")
        truth("sync_workspace" in ps_g.get("ops", []), "paper_studio 支持 sync_workspace")

        pathlib.Path("文献池.json").write_text(json.dumps({
            "criteria": [{"id": "C1", "text": "实证文献"}],
            "entries": {"d1": {
                "doc_id": "d1", "title": "测试文献", "authors": "Zhang S", "year": 2025,
                "journal": "Acta", "doi": "10.1000/ps.1",
                "screening": {"verdict": "include", "reason": "ok", "criteria_version": 1, "criteria_met": ["C1"]},
                "cards": [{"claim": "效率提升 22%", "page": 2, "quote": "提升 22%"}],
            }},
        }, ensure_ascii=False), encoding="utf-8")
        pathlib.Path("综述.md").write_text("# 旧手动草稿\n", encoding="utf-8")
        truth(json.loads(str(reg.call("paper_studio", {"action": {"op": "new", "title": "工坊综述", "sync": True}}).result))["ok"],
              "paper_studio new+sync 成功")
        truth(json.loads(str(reg.call("paper_studio", {"action": {
            "op": "set_outline",
            "chapters": [
                {"cid": "ch1", "title": "0 引言", "doc_ids": ["d1"], "required_info": ["瓶颈"]},
                {"cid": "ch2", "title": "方法与对比", "doc_ids": ["d1"], "required_info": ["指标"]},
            ],
        }}).result))["ok"], "paper_studio set_outline 成功")
        truth(pathlib.Path("outline.md").exists(), "set_outline 自动投影生成 outline.md")
        from rongke.gate import CompletionGate as _CG
        _ok_ol, _note_ol, _ = _CG(reg)._check_outline()
        eq(_ok_ol, True, f"paper_studio 投影的 outline.md 直接通过大纲硬门：{_note_ol}")
        # 动态往 文献池.json 新增 d2，确认 paper_studio 自动吸收而无需手动 sync_workspace
        _lp_cur = json.loads(pathlib.Path("文献池.json").read_text(encoding="utf-8"))
        _lp_cur["entries"]["d2"] = {
            "doc_id": "d2", "title": "增量同步文献", "authors": "Li W", "year": 2026,
            "journal": "Bio", "doi": "10.1000/ps.2",
            "screening": {"verdict": "include", "reason": "ok", "criteria_version": 1, "criteria_met": ["C1"]},
            "cards": [{"claim": "次级指标稳定", "page": 1, "quote": "指标稳定"}],
        }
        pathlib.Path("文献池.json").write_text(json.dumps(_lp_cur, ensure_ascii=False), encoding="utf-8")
        ps_st = json.loads(str(reg.call("paper_studio", {"action": {"op": "status"}}).result))
        truth("2 篇" in json.dumps(ps_st, ensure_ascii=False), "paper_studio 自动增量吸收 文献池.json 新条目")
        truth(json.loads(str(reg.call("paper_studio", {"action": {
            "op": "register_table", "tab_id": "t1", "cid": "ch1", "caption": "核心指标对比",
            "headers": ["方法", "提升"], "rows": [["基准", "22%"]], "doc_ids": ["d1"],
        }}).result))["ok"], "paper_studio register_table 成功")
        truth(json.loads(str(reg.call("paper_studio", {"action": {
            "op": "write_section", "cid": "ch1", "content": "研究围绕瓶颈展开，相关提升见表 1【d1】<!--rk:sec:1-->。"
        }}).result))["ok"], "paper_studio write_section ch1 成功")
        truth(json.loads(str(reg.call("paper_studio", {"action": {
            "op": "write_section", "cid": "ch2", "content": "方法与指标对比参见既有实验记录[d1]。"
        }}).result))["ok"], "paper_studio write_section ch2 成功")
        ps_tune = json.loads(str(reg.call("paper_studio", {"action": {"op": "tune"}}).result))
        eq(ps_tune["ok"], True, "paper_studio tune 成功")
        ps_cmp = json.loads(str(reg.call("paper_studio", {"action": {"op": "compile"}}).result))
        eq(ps_cmp["ok"], True, "paper_studio compile 默认写 综述.md 成功")
        eq(pathlib.Path("综述.md.bak").exists(), True, "覆盖既有 综述.md 前自动保留 .bak")
        cmp_txt = pathlib.Path("综述.md").read_text(encoding="utf-8")
        truth("## 引言" in cmp_txt and "## 0 引言" not in cmp_txt and "<!--rk:" not in cmp_txt,
              "paper_studio 编译产物无零号引言与 rk 残留")
        truth("表 1　核心指标对比" in cmp_txt and "| 基准 | 22% |" in cmp_txt,
              "paper_studio 编译产物内含标准无粗体三线表")
        truth("receipt" in ps_cmp and "studio_html" in ps_cmp and "markdown" not in ps_cmp,
              "paper_studio 回包返回紧凑 receipt 而非塞入整篇 markdown 原文")
        eq((ps_cmp.get("manuscript_check") or {}).get("hard"), 0,
           "paper_studio 编译结果通过荣珂体例硬核查")
        truth(not any(i.get("code") == "CAPTION_BOLD" for i in (ps_cmp.get("manuscript_check") or {}).get("issues") or []),
              "paper_studio 编译产物零 CAPTION_BOLD 自打架告警")
        truth(pathlib.Path("图表登记.json").exists() and ps_cmp.get("figure_registry_synced", 0) >= 1,
              "paper_studio 编译同步写入 图表登记.json")

        # ── [4c] manuscript.normalize 增强 + edit_file 内置基元核验 ──
        raw_abs = "# 题\n\n## 摘要\n\n测试摘要【18，19】。\n\n## 关键词\n甲；乙\n\n表 1　对照<!--rk:tab:1-->\t\n"
        norm_abs, chg_abs = M.normalize(raw_abs)
        truth("摘要：测试摘要[18, 19]。" in norm_abs and "关键词：甲；乙" in norm_abs
              and "<!--rk:" not in norm_abs and "\t" not in norm_abs,
              f"normalize 折叠标题式摘要/规范方头括号引注/清 rk 与 tab：{chg_abs}")
        from rongke.builtin_tools import _make_edit_file
        ef = _make_edit_file()
        pathlib.Path("note.md").write_text("第一段内容。\n第二段待改。\n", encoding="utf-8")
        ef_out = ef(path="note.md", old_text="第二段待改。", new_text="第二段已精修。")
        truth("✔ 已局部编辑" in ef_out and "第二段已精修。" in pathlib.Path("note.md").read_text(encoding="utf-8"),
              "edit_file 精准局部替换并写后读回")
        try:
            ef(path="../outside.md", old_text="a", new_text="b")
            bad("edit_file 越界路径必须拦截")
        except RuntimeError:
            ok("edit_file 拦截工作区越界路径")
        try:
            ef(path="note.md", old_text="第二段已精修!", new_text="改后")
            bad("edit_file 标点不匹配必须拦截")
        except RuntimeError as _ex_ef:
            _msg_ef = str(_ex_ef)
            truth("L2:" in _msg_ef and "第二段已精修。" in _msg_ef,
                  "edit_file 匹配失败时给出最接近行号与原文片段提示")

        # ── [4d] 写作台 ⇄ 文献池双向同步防幽灵 DOI 环形污染（2026-11-24）──
        with tempfile.TemporaryDirectory(prefix="desk_sync_bi_") as td_bi:
            try:
                os.chdir(td_bi)
                from rongke import litpool_guard as _LG
                _LG.ingest_call("literature_search", {"query": "sync"}, json.dumps({
                    "hits": [{"doc_id": "kb_sync1", "title": "Sync Paper", "year": 2024, "doi": "10.1038/s41586-024-99999-1"}]
                }), root=td_bi)
                _LG.ingest_call("kb_read", {"doc_id": "kb_sync1"}, json.dumps({
                    "doc_id": "kb_sync1", "text": "Efficiency improved by 22% (n=3, p<0.01)."
                }), root=td_bi)
                reg.call("paper_studio", {"action": {"op": "new", "title": "双向同步", "sync": True, "strict_workflow": True}})
                reg.call("paper_studio", {"action": {"op": "analyze_multimodal", "doc_id": "kb_sync1"}})
                reg.call("paper_studio", {"action": {"op": "declare_criteria", "criteria": [{"id": "c1", "text": "实证"}]}})
                reg.call("paper_studio", {"action": {"op": "batch_screen", "decisions": [{"doc_id": "kb_sync1", "verdict": "include", "reason": "ok"}]}})
                reg.call("paper_studio", {"action": {"op": "set_outline", "chapters": [
                    {"cid": "ch1", "title": "机制", "doc_ids": ["kb_sync1"], "required_info": ["22%"], "figure_ids": []}
                ]}})
                reg.call("paper_studio", {"action": {"op": "freeze_outline"}})
                reg.call("paper_studio", {"action": {"op": "write_section", "cid": "ch1", "content": "研究表明效率提升 22%[kb_sync1]。"}})
                reg.call("paper_studio", {"action": {"op": "polish_manuscript"}})
                cmp_bi = json.loads(str(reg.call("paper_studio", {"action": {"op": "assemble"}}).result))
                eq(cmp_bi["verify"]["ok"], True, "paper_studio 八步 assemble 后 verify 全绿")
                md_bi = pathlib.Path("综述.md").read_text(encoding="utf-8")
                lp_bi = _LG.reconcile_before_delivery(td_bi, md_bi)["status"]
                eq(lp_bi["ok"], True, f"回写后 litpool_guard 五连核对同步全绿：{lp_bi.get('gap_codes')}")
                st_bi2 = json.loads(str(reg.call("paper_studio", {"action": {"op": "status"}}).result))
                eq(st_bi2["gaps"], [], "reconcile 后再次 status 不再被括号 DOI 反向污染")
            finally:
                os.chdir(td)
        with tempfile.TemporaryDirectory(prefix="desk_cap_sync_") as td_cs:
            try:
                os.chdir(td_cs)
                pathlib.Path("route.svg").write_text("<svg/>", encoding="utf-8")
                reg.call("paper_studio", {"action": {"op": "new", "title": "前缀清洗"}})
                reg.call("paper_studio", {"action": {"op": "set_outline", "chapters": [
                    {"cid": "c1", "title": "方法", "doc_ids": [], "required_info": ["步骤"], "allow_no_docs": True}
                ]}})
                reg.call("paper_studio", {"action": {
                    "op": "register_figure", "fig_id": "route", "cid": "c1",
                    "caption": "**图 1 | 技术路线图**", "file": "route.svg"
                }})
                reg.call("paper_studio", {"action": {"op": "write_section", "cid": "c1", "content": "见图 1。"}})
                reg.call("paper_studio", {"action": {"op": "compile"}})
                fr_synced = json.loads(pathlib.Path("图表登记.json").read_text(encoding="utf-8"))
                eq(fr_synced["entries"][0]["caption"], "技术路线图",
                   "paper_studio 同步 图表登记.json 时剥离 '**图 1 | ' 双前缀")
            finally:
                os.chdir(td)
    finally:
        os.chdir(_cwd)

# ── [5] 纪律：只给信息，不加门 ────────────────────────────────
gate_src = (ROOT / "rongke" / "gate.py").read_text(encoding="utf-8")
eq("manuscript_check" in gate_src, False, "体例检查没有接进交付门（不加严）")
eq("EXTRA_RULES" in PLUGIN.read_text(encoding="utf-8"), False,
   "插件没有私自加门禁规则")
caps_src = (ROOT / "rongke" / "caps.py").read_text(encoding="utf-8")
loop_src = (ROOT / "rongke" / "loop.py").read_text(encoding="utf-8")
truth("def always_on_capabilities" in caps_src, "内核有常驻能力装载点")
truth("for name in always_on_capabilities():" in caps_src,
      "mount_preset 真的遍历常驻能力")
eq("always_on" in loop_src, False,
   "SYSTEM 装配代码不碰常驻能力（常驻只发生在工具层）")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 稿件台常驻插件判据全部通过")
