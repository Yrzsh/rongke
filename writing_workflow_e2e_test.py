# -*- coding: utf-8 -*-
"""端到端写作工作流回归测试：覆盖全部 10 项真实卡点修复与 8 步闭环流水线。"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from aiwriter import state as AW                               # noqa: E402
from rongke import builtin_tools as BT                         # noqa: E402
from rongke import caps as CAPS                                # noqa: E402
from rongke import citation as CIT                             # noqa: E402
from rongke import context as CTX                              # noqa: E402
from rongke import litpool as LP                               # noqa: E402
from rongke import litpool_guard as LG                         # noqa: E402
from rongke import loop as LOOP                                # noqa: E402
from rongke import manuscript as MS                            # noqa: E402
from rongke import readiness as RD                             # noqa: E402
from rongke import trace_audit as TA                           # noqa: E402
from rongke import writing as WR                               # noqa: E402
from rongke.bridge import _clean_bibtex_payload, _wrap_kb_ingest_precheck  # noqa: E402
from rongke.contract import TaskContract                       # noqa: E402
from rongke.gate import CompletionClaim, CompletionGate, EvidenceRef       # noqa: E402
from rongke.tools import Tool, ToolRegistry                    # noqa: E402

_fail = 0


def ok(msg: str) -> None:
    print(f"[PASS] {msg}")


def bad(msg: str) -> None:
    global _fail
    _fail += 1
    print(f"[FAIL] {msg}")


def eq(got, want, msg: str) -> None:
    ok(msg) if got == want else bad(f"{msg}：期望 {want!r}，实际 {got!r}")


def truth(cond, msg: str) -> None:
    ok(msg) if cond else bad(msg)


# ── 1. 超长回包先完整落盘再截断 + context.spill 不覆盖 + _litpool_ingest 全量入池 ──
print("── 1. spill-before-truncate & full litpool ingestion ──")
with tempfile.TemporaryDirectory(prefix="rk_e2e_spill_") as td:
    ws = pathlib.Path(td)
    old_cwd = os.getcwd()
    os.chdir(ws)
    try:
        reg = ToolRegistry()
        reg.spill_dir = ws / CTX.SPILL_DIR
        big_hits = [
            {
                "doc_id": f"kb{i:06x}",
                "title": f"Hirsutella sinensis breeding study #{i} " + ("X" * 800),
                "year": 2020 + (i % 5),
                "authors": ["Li-Qun Jin", "Zhe-Wen Xu", "Yu-Guo Zheng"],
                "journal": "AMB Express",
                "doi": f"10.1000/test.{i}",
            }
            for i in range(1, 20)
        ]
        big_payload = json.dumps({"ok": True, "hits": big_hits}, ensure_ascii=False)
        reg.register(Tool(
            name="literature_search",
            description="mock",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}},
            fn=lambda query="": big_payload,
        ))
        tc = reg.call("literature_search", {"query": "Hirsutella"})
        truth(tc.ok and tc.orig_chars == len(big_payload) > 12000, "记录了真实原长 > 12000")
        truth(bool(tc.spill_path) and (ws / tc.spill_path).is_file(), "截断前完整原文已落盘 tool_results/")
        full_disk = (ws / tc.spill_path).read_text(encoding="utf-8")
        eq(len(full_disk), len(big_payload), "磁盘文件保存了 100% 未截断原包")
        sp_ret = CTX.spill(tc)
        eq(sp_ret, tc.spill_path, "context.spill 直接复用完整落盘文件")
        eq(len((ws / sp_ret).read_text(encoding="utf-8")), len(big_payload), "context.spill 未用截断文本覆盖原包")
        evs = []
        lp_rep = LOOP._litpool_ingest("literature_search", {"query": "Hirsutella"}, tc, lambda k, v: evs.append((k, v)))
        eq(lp_rep.get("applied"), True, "_litpool_ingest 从完整落盘文件成功入池")
        eq(lp_rep.get("n_new"), 19, "19 条文献全部入池（未因截断丢条）")
        pool_st = LP.load(ws / LP.STATE_NAME)
        eq(pool_st["entries"][0].get("authors"), "Li-Qun Jin, Zhe-Wen Xu, Yu-Guo Zheng", "自动保留真实作者")
        eq(pool_st["entries"][0].get("journal"), "AMB Express", "自动保留真实期刊")
    finally:
        os.chdir(old_cwd)


# ── 2. kb_bibtex 剥离摘要 & 修复畸形头 + kb_ingest 容错 ──
print("\n── 2. kb_bibtex abstract stripping & kb_ingest tolerance ──")
dirty_bib = (
    "  abstract = {<jats:title>Abstract</jats:title> <jats:p>" + ("Very long abstract text. " * 200) + "</jats:p>}\n\n"
    "@article{litkb01,\n"
    "  title = {Genome sequencing of Hirsutella sinensis},\n"
    "  author = {Li-Qun Jin and Zhe-Wen Xu and Bo Zhang}\n"
    "  year = {2020}\n"
    "  journal = {AMB Express}\n"
    "  doi = {10.1186/s13568-020-01039-x}\n"
    "  abstract = {" + ("Bloated abstract " * 150) + "}\n"
    "}\n\n"
    "@article{litkb02,\n"
    "  title = {Unknown author thesis},\n"
    "  year = {2021}\n"
    "}\n"
)
clean_bib, bib_items, miss_auth = _clean_bibtex_payload(dirty_bib, ["kb111111", "kb222222"])
truth(clean_bib.startswith("@article{litkb01,"), "剥离前置游离 abstract，以 @article 开头")
truth("abstract =" not in clean_bib, "默认剥离 abstract 字段")
truth(len(clean_bib) < len(dirty_bib) * 0.4, f"剥离后体积压缩 >60% ({len(dirty_bib)} -> {len(clean_bib)})")
eq(len(bib_items), 2, "解析出 2 条结构化条目")
eq(bib_items[0]["doc_id"], "kb111111", "对齐 doc_id")
eq(bib_items[0]["authors"], "Li-Qun Jin, Zhe-Wen Xu, Bo Zhang", "结构化返回真实作者")
eq(miss_auth, ["kb222222"], "准确点名缺作者的条目")

def _mock_ingest(paths: str = "", dry_run: bool = False) -> str:
    return json.dumps({"ok": True, "paths": paths, "dry_run": dry_run, "added": 1, "candidates": 1})

wrapped_ingest = _wrap_kb_ingest_precheck(_mock_ingest)
ing_res = json.loads(wrapped_ingest(paths=["a.pdf", "b.pdf"], out_dir="fulltext", dry_run=True))
eq(ing_res.get("ok"), True, "kb_ingest 容错忽略多余 out_dir 且支持 list paths")


# ── 3. verify_citation 批量模式 & 元数据自动回填进文献池 ──
print("\n── 3. verify_citation batch & litpool enrich ──")
with patch.object(CIT, "check_doi", side_effect=lambda d, *a, **kw: {
    "doi": d, "exists": True, "retracted": False, "metadata_mismatch": [],
    "title": f"Paper {d}", "journal": "J. Fungi", "year": 2024,
    "volume": "10", "issue": "2", "pages": "132", "authors": ["Li Wu", "Xin Hu"],
    "verdict": "存在且元数据一致", "error": "",
}):
    batch_raw = CIT.verify_citation(dois=["10.3390/jof10020132", "10.1000/abc"])
    batch_obj = json.loads(batch_raw)
    eq(batch_obj.get("batch"), True, "verify_citation 支持批量 dois")
    eq(batch_obj.get("n"), 2, "批量核验 2 条")
    eq(batch_obj["items"][0]["volume"], "10", "提取 volume")
    eq(batch_obj["items"][0]["pages"], "132", "提取 pages")

with tempfile.TemporaryDirectory(prefix="rk_e2e_enrich_") as td:
    d_en = pathlib.Path(td)
    LG.ingest_call("kb_index", {"query": "x"}, json.dumps({
        "hits": [{"doc_id": "kb111111", "title": "Paper", "doi": "10.3390/jof10020132", "year": 2024}]
    }), root=d_en)
    em_rep = LG.ingest_call("verify_citation", {}, batch_raw, root=d_en)
    eq(em_rep.get("applied"), True, "verify_citation 批量回包自动回填文献池")
    truth((em_rep.get("n_enriched") or 0) >= 1, "n_enriched >= 1")
    ent0 = LP.load(d_en / LP.STATE_NAME)["entries"][0]
    eq(ent0.get("authors"), "Li Wu, Xin Hu", "文献池获得真实作者")
    eq(ent0.get("journal"), "J. Fungi", "文献池获得真实期刊")
    eq(ent0.get("volume"), "10", "文献池获得真实卷号")

with tempfile.TemporaryDirectory(prefix="rk_e2e_trunc_") as td:
    d_tr = pathlib.Path(td)
    LG.ingest_call("kb_index", {"query": "x"}, json.dumps({
        "hits": [{
            "doc_id": "kbtr0001", "title": "Truncated Meta Test",
            "authors": "Li-Qun Jin, Zhe-Wen Xu, Bo ...",
            "journal": "Journal of Applied Microbiology and B...",
            "doi": "10.1000/trunc.1", "year": 2024,
        }]
    }), root=d_tr)
    LG.ingest_call("kb_bibtex", {}, json.dumps({
        "ok": True,
        "items": [{
            "doc_id": "kbtr0001",
            "authors": "Li-Qun Jin, Zhe-Wen Xu, Bo Zhang, Yu-Guo Zheng",
            "journal": "Journal of Applied Microbiology and Biotechnology",
            "year": "2024",
        }]
    }), root=d_tr)
    ent_tr = LP.load(d_tr / LP.STATE_NAME)["entries"][0]
    eq(ent_tr.get("authors"), "Li-Qun Jin, Zhe-Wen Xu, Bo Zhang, Yu-Guo Zheng", "截断作者预览可被完整元数据升级")
    eq(ent_tr.get("journal"), "Journal of Applied Microbiology and Biotechnology", "截断期刊预览可被完整元数据升级")

# 3b. citation._fetch 瞬时 TLS/网络断连自动重试（且 404 不重试）
import io as _io                                                # noqa: E402
import time as _time                                            # noqa: E402
import urllib.error as _uerr                                    # noqa: E402
import urllib.request as _ureq                                  # noqa: E402

class _FakeResp:
    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode("utf-8")
    def read(self) -> bytes:
        return self._data
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False

with patch.object(_time, "sleep") as _mock_sleep:
    _calls_ok = [0]
    def _flaky_open(req, timeout=30):
        _calls_ok[0] += 1
        if _calls_ok[0] == 1:
            raise _uerr.URLError("SSL UNEXPECTED_EOF_WHILE_READING")
        return _FakeResp({"message": {"title": ["Recovered Paper"]}})

    with patch.object(_ureq, "urlopen", side_effect=_flaky_open):
        _got_rec = CIT._fetch("10.1000/flaky", retries=2)
        eq(_calls_ok[0], 2, "citation._fetch 遇瞬时 URLError 自动重试成功")
        eq((_got_rec or {}).get("title"), ["Recovered Paper"], "重试后正确返回 Crossref message")
        truth(_mock_sleep.called, "重试前执行了退避等待")

    _calls_404 = [0]
    def _notfound_open(req, timeout=30):
        _calls_404[0] += 1
        raise _uerr.HTTPError(req.full_url, 404, "Not Found", {}, _io.BytesIO(b""))

    with patch.object(_ureq, "urlopen", side_effect=_notfound_open):
        _got_404 = CIT._fetch("10.9999/none", retries=2)
        eq(_got_404, None, "404 返回 None")
        eq(_calls_404[0], 1, "404 不触发无谓重试")


# ── 4. paper_studio 自动同步 + 参数容错 + subagent 只读父工作区 ──
print("\n── 4. paper_studio auto-sync & tolerance + subagent RO access ──")
with tempfile.TemporaryDirectory(prefix="rk_e2e_studio_") as td:
    ws_s = pathlib.Path(td)
    old_cwd = os.getcwd()
    os.chdir(ws_s)
    try:
        # 仅在 文献池.json 里建 3 篇，不先调用 sync_workspace
        LG.ingest_call("kb_index", {"query": "hirsutella"}, json.dumps({
            "hits": [
                {"doc_id": "kb000001", "title": "HS Genome", "year": 2020, "authors": "Jin L Q, Xu Z W", "journal": "AMB Express", "doi": "10.1186/s13568-020-01039-x"},
                {"doc_id": "kb000002", "title": "HS Protoplast", "year": 2011, "authors": "Gong B L, Zhang B", "journal": "菌物学报"},
                {"doc_id": "kb000003", "title": "Unrelated Algae", "year": 2019, "authors": "Doe J", "journal": "Algae"},
            ]
        }), root=ws_s)
        LG.ingest_call("kb_read", {"doc_id": "kb000001"}, json.dumps({
            "ok": True, "doc_id": "kb000001", "text": "[p.1] Hirsutella sinensis genome size is 102.72 Mb."
        }), root=ws_s)
        LG.ingest_call("kb_read", {"doc_id": "kb000002"}, json.dumps({
            "ok": True, "doc_id": "kb000002", "text": "[p.1] BS-5962 fermentation period reduced to 132 h."
        }), root=ws_s)

        # 通过 manuscript_desk 注册的 paper_studio 工具真调（测试增量自动吸收）
        from rongke.caps_ext.manuscript_desk import _register_tools
        r_ps = ToolRegistry()
        _register_tools({"registry": r_ps}, {})
        ps = r_ps.get("paper_studio")
        truth(ps is not None, "paper_studio 已注册")

        # 4a. declare_criteria 兼容 include/exclude
        rc = json.loads(ps.fn(action={"op": "declare_criteria", "include": ["中国被毛孢育种"], "exclude": ["非真菌"]}))
        eq(rc.get("ok"), True, "declare_criteria 兼容 include/exclude 参数")

        # 4b. batch_screen 直接用 doc_ids+decision+exclude_rest（未先 sync_workspace 也不报不在池内）
        rs = json.loads(ps.fn(action={
            "op": "batch_screen",
            "doc_ids": ["kb000001", "kb000002"],
            "decision": "include",
            "reason": "直接涉及中国被毛孢基因组与诱变选育",
            "exclude_rest": True,
            "default_reason": "研究对象非目标真菌",
        }))
        eq(rs.get("ok"), True, "batch_screen 自动吸收文献池 + 兼容 doc_ids/decision + exclude_rest")
        st_after_s = LP.load(ws_s / LP.STATE_NAME)
        eq(LP.summary(st_after_s)["screened"], 3, "全部 3 篇完成逐篇留痕判定（0 UNSCREENED）")

        # 4c. add_cards -> set_outline -> freeze_outline -> register_figure/table (cid 容错 + md 解析)
        r_card = json.loads(ps.fn(action={"op": "add_cards", "cards": [
            {"doc_id": "kb000001", "claim": "基因组 102.72 Mb", "page": 1, "quote": "genome size is 102.72 Mb"},
            {"doc_id": "kb000002", "claim": "周期缩短至 132 h", "page": 1, "quote": "fermentation period reduced to 132 h"},
        ]}))
        eq(r_card.get("ok"), True, "add_cards 成功")
        r_ol = json.loads(ps.fn(action={"op": "set_outline", "title": "中国被毛孢育种进展", "chapters": [
            {"cid": "ch1", "title": "1 基因组基础", "required_info": ["基因组大小"], "doc_ids": ["kb000001"], "target_chars": 800},
            {"cid": "ch2", "title": "2 诱变育种", "required_info": ["发酵周期"], "doc_ids": ["kb000002"], "target_chars": 800},
        ]}))
        eq(r_ol.get("ok"), True, "set_outline 成功")
        r_fr = json.loads(ps.fn(action={"op": "freeze_outline"}))
        eq(r_fr.get("ok"), True, "freeze_outline 成功")

        (ws_s / "figure.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        r_fig = json.loads(ps.fn(action={"op": "register_figure", "fig_id": "fig1", "cid": "c1", "caption": "诱变性状对比", "file": "figure.png"}))
        eq(r_fig.get("ok"), True, "register_figure 兼容 c1 -> ch1 别名")
        r_tbl = json.loads(ps.fn(action={
            "op": "register_table", "tab_id": "tab1", "cid": "2",
            "caption": "菌株参数对比",
            "markdown": "| 菌株 | 周期 |\n|---|---|\n| BS-5962 | 132 h |",
        }))
        eq(r_tbl.get("ok"), True, "register_table 兼容 cid='2'->'ch2' 与 markdown 表格自动解析")

        # 4d. subagent 只读父工作区
        sub_ws = ws_s / "sub_child"
        sub_ws.mkdir()
        os.chdir(sub_ws)
        try:
            rf = BT._make_read_file(extra_read_roots=[ws_s])
            got_lp = rf(path="文献池.json")
            truth("来自只读父工作区" in got_lp and "kb000001" in got_lp, "subagent read_file 可只读父工作区文献池.json")
            blocked_esc = False
            try:
                rf(path="../outside.txt")
            except RuntimeError:
                blocked_esc = True
            eq(blocked_esc, True, "read_file 严格拦截 ../ 越界")
        finally:
            os.chdir(ws_s)
    finally:
        os.chdir(old_cwd)


# ── 5. writing_metrics(path/placeholder) & readiness_milestone 不误报 ──
print("\n── 5. writing_metrics path/placeholder & readiness_milestone ──")
with tempfile.TemporaryDirectory(prefix="rk_e2e_wm_") as td:
    wdir = pathlib.Path(td)
    old_cwd = os.getcwd()
    os.chdir(wdir)
    try:
        sample_md = (
            "# 中国被毛孢育种\n\n"
            "## 引言\n\n"
            "中国被毛孢是冬虫夏草的无性型真菌，其菌丝体发酵生产具有明确数据支撑[1]<!-- rk:fig:fig1 -->。\n\n"
            "![诱变图](figure.png)\n\n"
            "图 1　诱变对比\n\n"
            "## 参考文献\n\n"
            "[1] Jin L Q, Xu Z W, Zhang B, et al. Genome sequencing[J]. AMB Express, 2020, 10: 3.\n"
        )
        (wdir / "综述.md").write_text(sample_md, encoding="utf-8")
        (wdir / "figure.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (wdir / "图表登记.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [{
                "id": "fig:fig1", "kind": "figure", "caption": "诱变对比",
                "chapter": "引言", "claim": "具有明确数据支撑", "source": "figure.png", "tier": "publish"
            }]
        }, ensure_ascii=False), encoding="utf-8")

        r_wm = ToolRegistry()
        CAPS.load_capability_preset("paper-writing", ctx={"registry": r_wm})
        wm_tool = r_wm.get("writing_metrics")
        truth(wm_tool is not None, "paper-writing 挂载了 writing_metrics")
        out_path = wm_tool.fn(path="综述.md")
        out_ph = wm_tool.fn(text="placeholder")
        truth("【读回文件】综述.md" in out_path and "chars=0" not in out_path, "writing_metrics(path='综述.md') 读盘测量真实字数")
        truth("【读回文件】综述.md" in out_ph and "chars=0" not in out_ph, "writing_metrics(text='placeholder') 自动回退读主正文")

        rm = RD.build_readiness(trace=[], contract=TaskContract(raw_goal="写综述", needs_writing=True, needs_figure=True),
                                step=60, max_steps=100, text="", root=wdir)
        gap_codes = [g["code"] for g in rm["gaps"]]
        truth("FIGURE_ANCHORS_LOST" not in gap_codes, f"readiness_milestone(text='') 不再误报 FIGURE_ANCHORS_LOST: {gap_codes}")
    finally:
        os.chdir(old_cwd)


# ── 6. writing.lint 豁免物种高频词与定量 100% + 反编造假作者 + 交付物匹配 + trace_audit ──
print("\n── 6. lint, anti-fake-authors, deliverables overlap, trace_audit ──")
species_draft = (
    "# 标题\n\n"
    "## 1 第一节\n\n"
    "蝙蝠蛾拟青霉是一种常用虫草真菌[1]。蝙蝠蛾拟青霉在深层发酵中生长迅速[2]。\n\n"
    "## 2 第二节\n\n"
    "实验组以出发菌株为 100% 进行相对活力换算，测得突变株菌粉得率为 250%[3]。\n\n"
    "## 3 第三节\n\n"
    "研究对比了蝙蝠蛾拟青霉与被毛孢的代谢谱差异[4]。在 100 份样品中 100% 的虫体均含目标序列[5]。\n\n"
    "## 4 第四节\n\n"
    "在工业放大中，蝙蝠蛾拟青霉的发酵周期明显短于天然寄生株[6]。\n\n"
    "| 菌株 | 相对含量 |\n|---|---|\n| 对照 | 100% |\n\n"
    "## 参考文献\n\n"
    "[1] Jin L Q, Xu Z W, Zhang B, et al. Title 1[J]. AMB Express, 2020, 10: 3.\n"
)
rep_sp = WR.lint(species_draft)
sp_codes = {i.code for i in rep_sp.issues}
truth("repeat" not in sp_codes, f"高频物种名蝙蝠蛾拟青霉不误报 repeat: {sp_codes}")
truth("absolute" not in sp_codes, f"定量基线 100% 不误报 absolute: {sp_codes}")

# 负控：真正的局部重复 + 修辞性 100% 仍必须检出
bad_rhetoric = (
    "# 标题\n\n"
    "本文提出了全新的高效发酵策略。本文提出了全新的高效发酵策略并做了验证。\n\n"
    "这种方法 100%有效 且毫无疑问优于全部传统手段。\n"
)
rep_bad = WR.lint(bad_rhetoric)
bad_codes = {i.code for i in rep_bad.issues}
truth("repeat" in bad_codes, "真正的局部相邻句重复仍检出")
truth("absolute" in bad_codes, "修辞性 100%有效 / 毫无疑问 仍检出")

# 6b. 真实历史坏稿 runs/20261128-141702/综述.md 实测
hist_md_p = ROOT / "runs" / "20261128-141702" / "综述.md"
if hist_md_p.is_file():
    hist_md = hist_md_p.read_text(encoding="utf-8")
    chk_hist = MS.check(hist_md)
    hist_codes = {i["code"] for i in chk_hist["issues"]}
    truth("SUSPECT_FABRICATED_AUTHORS" in hist_codes, "141702 历史坏稿被精准抓出 SUSPECT_FABRICATED_AUTHORS")
    susp_info = MS.detect_suspect_authors(hist_md)
    eq(len(susp_info.get("suspect_nums") or []), 36, "精准检出 36 条占位假作者")
    rep_hist = WR.lint(hist_md)
    hist_lint_codes = {i.code for i in rep_hist.issues}
    hist_repeat_msgs = [i.msg for i in rep_hist.issues if i.code == "repeat"]
    truth(not any("蝙蝠蛾" in m for m in hist_repeat_msgs), f"141702 正文不再误报蝙蝠蛾拟青霉 repeat: {hist_repeat_msgs}")
    truth(not any("mol/L" in m for m in hist_repeat_msgs), f"141702 正文不再误报 mol/L 科学单位 repeat: {hist_repeat_msgs}")
    truth("absolute" not in hist_lint_codes, "141702 正文不再误报基线 100% absolute")

    # CompletionGate 硬门必须拦下 36/55 假作者稿
    g_reg = ToolRegistry()
    tc_w = g_reg.register(Tool(name="write_file", description="w", parameters={}, fn=lambda **k: "ok"))
    call_w = g_reg.call("write_file", {"path": "综述.md"})
    c_hist = TaskContract(raw_goal="写一篇综述", goal="写综述", acceptance=["写完综述"], needs_writing=True, stages=["draft"])
    cl_hist = CompletionClaim(
        deliverables=["综述.md（全文）"],
        evidence=[EvidenceRef(tool="write_file", call_seq=call_w.seq, shows="落盘综述.md", acceptance="写完综述")],
        summary="done",
        draft_text=hist_md,
    )
    v_hist = CompletionGate(g_reg).check(cl_hist, c_hist)
    eq(v_hist.passed, False, "CompletionGate 硬门拦下 36 条假作者稿件")
    truth(any("占位作者" in r for r in v_hist.reasons), "打回理由明确指出占位作者问题")

# 6d. manuscript.normalize 引言去 1 号 + 章号顺移归 1（含真跳号负控与幂等校验）
shift_bad = (
    "# 标题\n\n摘要：短摘要。\n\n关键词：甲；乙\n\n"
    "## 1 引言\n\n背景[1]。\n\n"
    "## 2 平台构建\n\n### 2.1 条件优化\n\n内容。\n\n"
    "## 3 诱变育种\n\n### 3.1 紫外诱变\n\n内容。\n\n"
    "## 参考文献\n\n[1] Jin L Q. Study[J]. AMB Express, 2020, 10: 3.\n"
)
shift_norm, shift_chg = MS.normalize(shift_bad)
truth("## 引言" in shift_norm and "## 1 平台构建" in shift_norm and "### 1.1 条件优化" in shift_norm
      and "## 2 诱变育种" in shift_norm and "### 2.1 紫外诱变" in shift_norm,
      f"normalize 自动将「1 引言 + 2..3」顺移归 1：{shift_chg}")
eq(MS.check(shift_norm)["hard"], 0, "顺移归 1 后体例硬问题归零")
eq(MS.normalize(shift_norm)[1], [], "顺移归 1 幂等")

real_skip = "# 跳号\n\n## 1 第一章\n\n正文。\n\n## 3 第三章\n\n正文。\n"
skip_norm, _ = MS.normalize(real_skip)
truth("CHAPTER_NUMBER" in [i["code"] for i in MS.check(skip_norm)["issues"]],
      "真跳号 1→3 不会被 normalize 误改，仍报 CHAPTER_NUMBER")

# 6c. 交付物文件名交集匹配 + trace_audit 正式编号制综述
g_ok = ToolRegistry()
g_ok.register(Tool(name="write_file", description="w", parameters={}, fn=lambda **k: "ok"))
g_ok.register(Tool(name="audit_figure", description="a", parameters={}, fn=lambda **k: json.dumps({
    "ok": True, "verdict": "PASS", "figure_id": "Fig. 1", "artifact_mtimes": {}
})))
c1 = g_ok.call("write_file", {"path": "综述.md"})
c2 = g_ok.call("audit_figure", {"pdf": "figure.pdf"})
cl_ok = CompletionClaim(
    deliverables=["综述.md（《中国被毛孢的育种进展》全文）", "figure.pdf / figure.png（图 1，audit_figure PASS）"],
    evidence=[EvidenceRef(tool="write_file", call_seq=c1.seq, shows="落盘全文", acceptance="完成正文")],
    summary="完成",
    draft_text="# 标题\n\n## 引言\n\n正文通过实验测得有效数据支撑这一判断[1]。\n\n## 参考文献\n\n[1] Jin L Q, Xu Z W, Zhang B, et al. Title[J]. AMB Express, 2020, 10: 3.\n",
)
v_ok = CompletionGate(g_ok).check(cl_ok, TaskContract(raw_goal="写短文", goal="写短文", acceptance=["完成正文"], needs_writing=True, stages=[]))
truth(not any("没有交集" in w for w in v_ok.warnings), f"交付物文件名交集匹配不再误报警告: {v_ok.warnings}")

# trace_audit 正式编号制综述不误判 fail
from types import SimpleNamespace                               # noqa: E402
calls_ta = [
    SimpleNamespace(name="kb_search", ok=True, result=json.dumps({"hits": [{"doc_id": "kb111111", "page": 1, "title": "A"}]})),
    SimpleNamespace(name="literature_search", ok=True, result=json.dumps({"results": [{"title": "Ext", "doi": "10.1000/e"}]})),
]
formal_paper = (
    "# 综述\n\n## 引言\n\n中国被毛孢生长缓慢，可通过原生质体诱变提高产量[1]。\n\n"
    "## 参考文献\n\n[1] Jin L Q, Xu Z W, Zhang B, et al. Genome[J]. AMB Express, 2020, 10: 3.\n"
)
outline_txt = "# 大纲\n## 1 引言\n绑定：kb111111\n"
aud_pass = TA.mentor_trace_audit(
    calls_ta, answer="已完成《综述》，落盘 综述.md。",
    extra_texts=[formal_paper, outline_txt],
    library_ids={"kb111111"}, require_library=False,
)
eq(aud_pass["verdict"], "pass", f"正式编号制综述在非导师模式下 mentor_audit 不误判 fail: {aud_pass}")
aud_fab = TA.mentor_trace_audit(
    calls_ta, answer="已完成", extra_texts=[formal_paper, "# 大纲\n## 1\nkbdeadbeef\n"],
    library_ids={"kb111111"}, require_library=False,
)
eq(aud_fab["verdict"], "fail", "正式编号制综述若真编造全库不存在的 doc_id 仍判 fail")


# ── 7. 完整 8 步写作流水线离线闭环验证 ──
print("\n── 7. Full 8-step writing workflow E2E closure ──")
with tempfile.TemporaryDirectory(prefix="rk_e2e_full_") as td:
    ws_e = pathlib.Path(td)
    old_cwd = os.getcwd()
    os.chdir(ws_e)
    try:
        # 1) 检索入池 + kb_bibtex + verify_citation 回填元数据
        docs_50 = [
            {
                "doc_id": f"kb{i:06x}",
                "title": f"Study {i} on Hirsutella sinensis breeding",
                "year": 2015 + (i % 10),
                "authors": f"Author{i} A, Author{i} B, Author{i} C",
                "journal": "J. Fungi",
                "volume": str(i),
                "pages": f"{i}-{i+5}",
                "doi": f"10.3390/jof{i:06d}",
            }
            for i in range(1, 51)
        ]
        LG.ingest_call("literature_search", {"query": "Hirsutella"}, json.dumps({"hits": docs_50}), root=ws_e)
        for i in range(1, 51):
            LG.ingest_call("kb_read", {"doc_id": f"kb{i:06x}"}, json.dumps({
                "ok": True, "doc_id": f"kb{i:06x}",
                "text": f"[p.1] Evidence {i} shows biomass increased by {10 + i}%.",
            }), root=ws_e)

        from rongke.caps_ext.manuscript_desk import _register_tools
        reg_e = ToolRegistry()
        _register_tools({"registry": reg_e}, {})
        ps_e = reg_e.get("paper_studio")
        # 补一个图与 audit_figure 调用进台账
        (ws_e / "figure.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (ws_e / "figure.pdf").write_bytes(b"%PDF-1.4\n")
        reg_e.register(Tool(name="audit_figure", description="audit", parameters={}, fn=lambda **k: json.dumps({
            "ok": True, "verdict": "PASS", "figure_id": "Fig. 1",
            "artifact_mtimes": {str(ws_e / "figure.pdf"): (ws_e / "figure.pdf").stat().st_mtime},
        })))
        reg_e.register(Tool(name="load_skill", description="ls", parameters={}, fn=lambda name="", file="": "loaded"))
        reg_e.register(Tool(name="verify_citation", description="vc", parameters={}, fn=lambda **k: json.dumps({"ok": True})))

        assert ps_e is not None
        ps_e.fn(action={"op": "declare_criteria", "include": ["中国被毛孢"], "exclude": ["无关"]})
        ps_e.fn(action={
            "op": "batch_screen",
            "doc_ids": [f"kb{i:06x}" for i in range(1, 51)],
            "decision": "include",
            "reason": "相关育种文献",
        })
        ps_e.fn(action={"op": "add_cards", "cards": [
            {"doc_id": f"kb{i:06x}", "claim": f"产量提高 {10+i}%", "page": 1, "quote": f"biomass increased by {10 + i}%"}
            for i in range(1, 51)
        ]})
        r_ol = json.loads(ps_e.fn(action={"op": "set_outline", "title": "中国被毛孢育种进展", "chapters": [
            {"id": "intro", "title": "引言", "unnumbered": True, "required_info": ["研究背景"], "doc_ids": [f"kb{i:06x}" for i in range(1, 11)], "target_chars": 600},
            {"id": "c1", "title": "1 诱变与融合育种", "required_info": ["诱变效果"], "doc_ids": ["10.3390/jof000011"] + [f"kb{i:06x}" for i in range(12, 31)], "target_chars": 1200},
            {"cid": "ch2", "title": "2 基因工程与展望", "required_info": ["遗传转化"], "doc_ids": [f"kb{i:06x}" for i in range(31, 51)], "target_chars": 1200},
        ]}))
        eq(r_ol.get("ok"), True, "set_outline 兼容 id 字段")
        eq(json.loads(ps_e.fn(action={"op": "freeze_outline"})).get("ok"), True, "E2E: 冻结大纲（含 DOI 别名绑定）")
        ep_c1 = json.loads(ps_e.fn(action={"op": "evidence_pack", "cid": "ch1"}))
        eq(ep_c1.get("ok"), True, "evidence_pack 兼容 cid 别名 ch1 -> c1")
        truth(bool(ep_c1.get("evidence") and ep_c1["evidence"][0].get("authors") and ep_c1["evidence"][0].get("journal")),
              "evidence_pack 返回作者与期刊元数据")
        eq(json.loads(ps_e.fn(action={"op": "register_figure", "fig_id": "fig1", "cid": "ch1", "caption": "诱变株性状变化", "file": "figure.png"})).get("ok"), True, "E2E: 先作图登记")
        ps_e.fn(action={"op": "set_front_matter", "title": "中国被毛孢的育种进展", "abstract": "本文综述中国被毛孢在菌株筛选、诱变育种和基因工程方面的定量进展。", "keywords": "中国被毛孢；冬虫夏草；诱变育种；原生质体；基因工程"})

        def _make_prose(start: int, end: int, extra: str = "") -> str:
            sents = [
                f"研究显示第 {i} 株菌在摇瓶发酵中菌粉生物量比对照提高了 {10+i}%[kb{i:06x}]。"
                + ("" if i % 2 else "该过程在低温条件下保持了稳定的遗传性状与代谢活性。")
                for i in range(start, end + 1)
            ]
            return ("\n\n".join("".join(sents[k:k+3]) for k in range(0, len(sents), 3)) + "\n\n" + extra).strip()

        ps_e.fn(action={"op": "write_section", "cid": "intro", "content": _make_prose(1, 10)})
        ps_e.fn(action={"op": "write_section", "cid": "ch1", "content": _make_prose(11, 30, "试验条件下的诱变响应趋势见图 1。")})
        ps_e.fn(action={"op": "write_section", "cid": "ch2", "content": _make_prose(31, 50)})
        ps_e.fn(action={"op": "polish_manuscript"})

        comp_res = json.loads(ps_e.fn(action={"op": "compile", "out": "综述.md"}))
        eq(comp_res.get("ok"), True, f"E2E: compile 成功: {comp_res.get('error')}")
        eq(comp_res.get("n_citations"), 50, "E2E: 编译出 50 条真实作者参考文献")
        eq((comp_res.get("manuscript_check") or {}).get("hard"), 0, f"E2E: manuscript_check 0 硬问题: {comp_res.get('manuscript_check')}")

        # 补写工具调用记录以过 CompletionGate
        c_ls1 = reg_e.call("load_skill", {"name": "nature-writing"})
        c_ls2 = reg_e.call("load_skill", {"name": "nature-polishing"})
        c_ls3 = reg_e.call("load_skill", {"name": "nature-figure"})
        c_ls4 = reg_e.call("load_skill", {"name": "paper-spine"})
        c_vc = reg_e.call("verify_citation", {"dois": ["10.3390/jof000001"]})
        c_af = reg_e.call("audit_figure", {"pdf": "figure.pdf"})
        c_cmp = reg_e.call("paper_studio", {"action": {"op": "compile", "out": "综述.md"}})

        contract_e = TaskContract(
            raw_goal="撰写《中国被毛孢的育种进展》文献综述并配图",
            goal="撰写《中国被毛孢的育种进展》综述",
            acceptance=["完成 50 篇参考文献的综述并配图"],
            needs_writing=True,
            needs_figure=True,
            stages=["draft", "polish", "figure", "outline"],
        )
        claim_e = CompletionClaim(
            deliverables=["综述.md（《中国被毛孢的育种进展》终稿）", "figure.pdf（图 1，audit_figure PASS）"],
            evidence=[EvidenceRef(tool="paper_studio", call_seq=c_cmp.seq, shows="编译 综述.md 含 50 条参考文献与图 1", acceptance="完成 50 篇参考文献的综述并配图")],
            summary="完成综述 综述.md 与配图 figure.pdf",
            draft_path="综述.md",
        )
        v_e = CompletionGate(reg_e).check(claim_e, contract_e)
        eq(v_e.passed, True, f"E2E: CompletionGate 全部硬门通过！reasons={v_e.reasons}")
        lp_e = LG.status(ws_e, (ws_e / "综述.md").read_text(encoding="utf-8"))
        truth("UNSCREENED" not in (lp_e.get("gap_codes") or []), f"E2E: 文献池无 UNSCREENED: {lp_e.get('gap_codes')}")

        from rongke import typeset as TS                         # noqa: E402
        ts_spec = TS.parse_markdown((ws_e / "综述.md").read_text(encoding="utf-8"))
        ts_res = TS.render(ts_spec, ws_e / "排版稿.html")
        eq(ts_res.get("ok"), True, f"E2E: typeset 排版成功: {ts_res}")
    finally:
        os.chdir(old_cwd)

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 写作工作流全链路 E2E 测试全部通过")
