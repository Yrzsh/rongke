# -*- coding: utf-8 -*-
"""第 1 & 2 项优化专项正负控测试：
  1. 智能预设推断（infer_preset_for_goal） + /api/contract & /api/run 挂载 + 生态移交预设延续
  2. 长任务工具去重与切片：kb_index 多词OR/磁盘指纹缓存、kb_bibtex 缓存/顺序锁、
     load_skill 会话去重 & stage_brief 全文前置免重传、read_file 按章/按行/按偏移切片与子目录提示
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
_fail = 0


def ok(msg: str) -> None:
    print(f"[PASS] {msg}")


def bad(msg: str) -> None:
    global _fail
    _fail += 1
    print(f"[FAIL] {msg}")


def eq(got, want, label: str) -> None:
    if got == want:
        ok(label)
    else:
        bad(f"{label}：得到 {got!r}，期望 {want!r}")


def check(label: str, cond: bool, detail: str = "") -> None:
    if cond:
        ok(label)
    else:
        bad(f"{label}" + (f"（{detail}）" if detail else ""))


print("== [1] 智能预设推断（正负控，不触碰 resolve_shape 默认行为） ==")
from rongke.contract import TaskContract
from rongke.shape import infer_preset_for_goal, resolve_shape

# 1a. resolve_shape 基线不回归
c_short = TaskContract(raw_goal="写一段方法节", needs_writing=True,
                       acceptance=[], deliverables=["method.md"], stages=["draft"])
r_short = resolve_shape(c_short)
eq(r_short.routed, False, "resolve_shape 对非长综述仍不路由（shape_test 不破）")
eq(r_short.preset, "", "resolve_shape 对非长综述 preset 仍为空")

# 1b. infer_preset_for_goal 正控
eq(infer_preset_for_goal("撰写该基因簇发酵优化论文的结果与讨论部分", c_short)[0],
   "paper-writing", "经验/分章论文写作 -> paper-writing")
eq(infer_preset_for_goal("把这份大纲做成 10 页组会汇报 PPT")[0],
   "deck", "组会/汇报 PPT -> deck")
eq(infer_preset_for_goal("审查我这份结果的统计报告：实验单元与多重比较是否妥当")[0],
   "stats-review", "统计审查 -> stats-review")
eq(infer_preset_for_goal("根据实验路径用 diagram_svg 生成一张清晰的技术路线机制图")[0],
   "figure", "机制图/配图 -> figure")
eq(infer_preset_for_goal("核验这篇稿件里全部参考文献的 DOI 与撤稿状态")[0],
   "lit-verify", "引用核验 -> lit-verify")
eq(infer_preset_for_goal("检索近五年冬虫夏草原生质体融合文献并整理对比表")[0],
   "lit-search", "文献检索 -> lit-search")

# 1c. infer_preset_for_goal 负控（严防误挂硬门）
eq(infer_preset_for_goal("为什么综述字数核算不计参考文献表", answer_only=True)[0],
   "", "answer_only=True -> 不推荐任何预设")
eq(infer_preset_for_goal("请撰写论文初稿", TaskContract(raw_goal="...", answer_only=True))[0],
   "", "契约带 answer_only=True -> 不推荐")
eq(infer_preset_for_goal("请不用做PPT，也无需配图，简单回答一句即可")[0],
   "", "否定语境（不用做PPT / 无需配图）-> 不误挂 deck / figure")
eq(infer_preset_for_goal("请接收以下实验计划，调用 lab_plan 拆解并存入当前课题的实验台账：\n1. 完成对照预实验")[0],
   "", "实验计划入账 -> 不误挂 writing/figure 硬门")
eq(infer_preset_for_goal("请作为我的导师指导推进当前课题「demo」：结合现状、实验进度，指出瓶颈")[0],
   "", "导师推进指导 -> 不误挂预设")
eq(infer_preset_for_goal("准备开题答辩，请针对下面材料逐层追问我细枝末节")[0],
   "", "开题答辩追问 -> 不误挂预设")


print("\n== [2] 生态移交编译带出目标 preset + /api/run 尊重 preset_locked ==")
from rongke import ecosystem as ECO, topic as TP, lab as LB, caps
from rongke.web import server as S

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    TP.ensure_topic("eco-demo", title="虫草多糖机制研究", question="发酵温度如何调控多糖合酶", root=root)
    LB.record("eco-demo", "experiment", id="E01", title="梯度温度发酵", controls="25C对照", n="3", root=root)
    p_ms = ECO.compile_handoff_pack("eco-demo", target="manuscript", root=root)
    p_gm = ECO.compile_handoff_pack("eco-demo", target="group_meeting", root=root)
    p_dg = ECO.compile_handoff_pack("eco-demo", target="diagram", root=root)
    p_ev = ECO.compile_handoff_pack("eco-demo", target="evidence", root=root)
    eq(p_ms.get("preset"), "paper-writing", "handoff(manuscript).preset == paper-writing")
    eq(p_gm.get("preset"), "deck", "handoff(group_meeting).preset == deck")
    eq(p_dg.get("preset"), "figure", "handoff(diagram).preset == figure")
    eq(p_ev.get("preset"), "", "handoff(evidence).preset == ''")

# /api/run 处理器层验证 preset 自动推断 vs preset_locked 负控
class _CapMgr:
    def __init__(self):
        self.calls: list[dict] = []
        self.kernel = object()

    def start(self, goal, ms, frozen, *, mentor=False, mode="", preset="", recall=True, unattended=False, advisor=""):
        self.calls.append({"goal": goal, "mode": mode, "preset": preset, "mentor": mentor})
        return SimpleNamespace(id="r123", goal=goal), ""

    def license_state(self):
        return {}


class _FakeReq(S.Handler):
    def __init__(self, payload: dict, mgr):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.headers = {"Content-Length": str(len(self._raw)), "Content-Type": "application/json"}
        import io
        self.rfile = io.BytesIO(self._raw)
        self.path = "/api/run"
        self.server = SimpleNamespace(mgr=mgr)
        self.sent: list[tuple[int, dict]] = []

    def _json(self, code: int, obj: dict):
        self.sent.append((code, obj))


_mgr = _CapMgr()
_req_auto = _FakeReq({"goal": "写一段实验方法章节，约800字", "preset": "", "mode": "task"}, _mgr)
_req_auto.do_POST()
eq(_mgr.calls[-1]["preset"], "paper-writing", "/api/run 自由写作输入且未锁基线 -> 自动挂载 paper-writing")

_req_lock = _FakeReq({"goal": "写一段实验方法章节，约800字", "preset": "", "preset_locked": True, "mode": "task"}, _mgr)
_req_lock.do_POST()
eq(_mgr.calls[-1]["preset"], "", "/api/run preset_locked=True -> 尊重用户✕改回默认，保持 baseline")

_req_ans = _FakeReq({"goal": "写一段实验方法章节怎么组织结构", "preset": "", "mode": "answer"}, _mgr)
_req_ans.do_POST()
eq(_mgr.calls[-1]["preset"], "", "/api/run mode=answer -> 仅问答不挂任务预设")


print("\n== [3] kb_index 多词 OR + 磁盘指纹缓存 + 失效刷新（正负控） ==")
from rongke import bridge

with tempfile.TemporaryDirectory() as td:
    kb_dir = Path(td) / "litkb"
    kb_dir.mkdir(parents=True, exist_ok=True)
    lib_json = kb_dir / "library.json"
    lib_rows = [
        {"id": "d1", "title": "Hirsutella sinensis protoplast fusion", "year": "2022", "has_fulltext": True},
        {"id": "d2", "title": "Cordyceps militaris polysaccharide yield", "year": "2023", "has_fulltext": True},
        {"id": "d3", "title": "被毛孢菌株液体发酵温度优化", "year": "2024", "has_fulltext": False},
    ]
    lib_json.write_text(json.dumps(lib_rows, ensure_ascii=False), encoding="utf-8")
    load_calls = {"n": 0}

    class _FakeLib:
        def _load_library(self):
            load_calls["n"] += 1
            return json.loads(lib_json.read_text(encoding="utf-8"))

    fake_wb = SimpleNamespace(_kb_module=lambda _lib: (_FakeLib(), str(kb_dir)))
    orig_imp = bridge._import_workbench
    bridge._import_workbench = lambda _d: fake_wb
    try:
        fn_idx = bridge._kb_index(Path(td))
        # | 多词联查
        r_or = json.loads(fn_idx(query="Hirsutella|被毛孢"))
        eq(r_or["total"], 2, "kb_index 支持 | 多关键词联查一次命中 d1 + d3")
        eq(load_calls["n"], 1, "首次调用读库 1 次")

        # 同查询重复调用命中缓存（磁盘未改 => 不再读库）
        r_dup = json.loads(fn_idx(query="Hirsutella|被毛孢"))
        eq(r_dup.get("cached"), True, "同参数重复调用标 cached=True")
        eq(load_calls["n"], 1, "缓存命中，未触发第二次 _load_library")
        check("去重回包提示不要重复调用", "请勿重复调用 kb_index" in r_dup.get("note", ""))

        # 空格分词 AND
        r_and = json.loads(fn_idx(query="被毛孢 温度"))
        eq([x["doc_id"] for x in r_and["items"]], ["d3"], "kb_index 支持空格分词 AND 匹配")

        # 修改 library.json（新增 1 条）=> 指纹失效、自动重读
        lib_rows.append({"id": "d4", "title": "被毛孢原生质体制备新工艺", "year": "2025", "has_fulltext": True})
        lib_json.write_text(json.dumps(lib_rows, ensure_ascii=False), encoding="utf-8")
        # 保险起见显式拨快 mtime 1s 避免文件系统时间戳精度不足
        os.utime(lib_json, (lib_json.stat().st_atime, lib_json.stat().st_mtime + 2))
        r_after = json.loads(fn_idx(query="Hirsutella|被毛孢"))
        eq(r_after["total"], 3, "库新增后磁盘指纹失效，立即可见 d4（总数 2->3）")
        eq(r_after.get("cached"), None, "刷新后不再标 cached")

        print("\n== [4] kb_bibtex 顺序对齐锁 + 缓存 + 子集提示 ==")
        bib_calls = {"n": 0}

        def _raw_bib(ids: str = "", library: str = "") -> str:
            bib_calls["n"] += 1
            id_list = [x for x in ids.split(",") if x]
            entries = [f"@article{{k{i+1},\n  title = {{T_{did}}},\n  author = {{AU_{did}}}\n}}" for i, did in enumerate(id_list)]
            return json.dumps({
                "ok": True, "library": str(kb_dir), "n": len(id_list), "entries": len(id_list),
                "bibtex": "\n\n".join(entries), "note": "raw",
            }, ensure_ascii=False)

        wrapped_bib = bridge._wrap_kb_bibtex(_raw_bib, Path(td))
        # 正控：顺序严格一致（先 d3 再 d1），不重排、不去重
        b1 = json.loads(wrapped_bib(ids="d3, d1"))
        eq(bib_calls["n"], 1, "kb_bibtex 首次调用透传上游")
        check("kb_bibtex 严格保持输入 ids 顺序（d3 在 d1 前）",
              b1["bibtex"].find("AU_d3") < b1["bibtex"].find("AU_d1"))
        # 相同 batch 再次调 => 缓存命中
        b2 = json.loads(wrapped_bib(ids="d3,d1"))
        eq(bib_calls["n"], 1, "kb_bibtex 相同批次命中缓存，不重跑上游")
        eq(b2.get("cached"), True, "kb_bibtex 缓存返回标 cached=True")
        # 子集再查（仅 d1）=> 仍正确对齐返回 d1，且带子集去重提示
        b3 = json.loads(wrapped_bib(ids="d1"))
        eq(bib_calls["n"], 2, "子集首次组合调用透传并精确对齐")
        check("子集重复导出收到提示勿对已导出子集反复调 kb_bibtex",
              "后续无需对已导出子集重复调用 kb_bibtex" in b3.get("note", ""))
    finally:
        bridge._import_workbench = orig_imp


print("\n== [5] load_skill 会话去重 & stage_brief 全文前置免重传 ==")
from rongke.builtin_tools import _make_load_skill
from rongke.gate import CompletionGate, CompletionClaim, EvidenceRef
from rongke.stage_brief import build_brief
from rongke.tools import Tool, ToolRegistry

br = build_brief(["nature-writing", "nature-figure", "nature-polishing"], 6000)
check("build_brief 短技能（nature-writing/figure/polishing）进 full_injected",
      "nature-writing" in (br.get("full_injected") or [])
      and "nature-figure" in (br.get("full_injected") or [])
      and "nature-polishing" in (br.get("full_injected") or []))
br_cut = build_brief(["uncertainty-and-units"], 400)
check("build_brief 被截断长技能不进 full_injected（负控）",
      "uncertainty-and-units" not in (br_cut.get("full_injected") or []))

reg = ToolRegistry()
reg._brief_full_skills = set(br["full_injected"])
reg.register(Tool(
    name="load_skill",
    description="loader",
    parameters={"type": "object", "properties": {"name": {"type": "string"}, "file": {"type": "string"}}, "required": ["name"]},
    fn=_make_load_skill(reg),
    domain="core",
))
# 5a. stage_brief 已全文前置 => 首次 load_skill 返回精简登记回执且 ok=True
c1 = reg.call("load_skill", {"name": "nature-writing"})
eq(c1.ok, True, "stage_brief 全文前置技能调用 load_skill -> ok=True")
check("首次调用返回精简登记而非再灌全文", "SYSTEM【写作前必读" in c1.result and len(c1.result) < 600)

# 5b. CompletionGate 认得这条登记回执
reg.trace.append(SimpleNamespace(seq=99, name="read_file", ok=True, result="draft_ok", error=""))
_cg = CompletionGate(reg, caps=caps.load_capability_preset("paper-writing")).check(
    CompletionClaim(deliverables=["综述.md"], evidence=[EvidenceRef(tool="read_file", call_seq=99, shows="已完成正文章节", acceptance="")], summary="done"),
    TaskContract(raw_goal="写综述", needs_writing=False, acceptance=[], deliverables=["综述.md"], stages=["draft"]),
)
check("CompletionGate 阶段技能门放行 stage_brief 免重传回执", not any("nature-writing" in r for r in (_cg.reasons + _cg.warnings)))

# 5c. 非前置技能：第 1 次返回全文，第 2 次同轮去重，第 3 次传 file=... 深读仍返回原文
c_nw1 = reg.call("load_skill", {"name": "paper-spine"})
check("未全量前置的技能第 1 次 load_skill 返回完整入口文档", len(c_nw1.result) > 800)
c_nw2 = reg.call("load_skill", {"name": "paper-spine"})
eq(c_nw2.ok, True, "同轮第 2 次 load_skill(paper-spine) 仍 ok=True")
check("同轮第 2 次返回短去重回执", "已在本轮 #" in c_nw2.result and len(c_nw2.result) < 500)
c_bad = reg.call("load_skill", {"name": "__not_exist_skill__"})
eq(c_bad.ok, False, "负控：打错技能名依然抛错 ok=False")


print("\n== [6] read_file 按章/按行/按偏移切片 + 子目录邻居提示 ==")
from rongke.builtin_tools import _make_read_file

rf = _make_read_file()
old_cwd = Path.cwd()
with tempfile.TemporaryDirectory() as td:
    ws = Path(td)
    os.chdir(ws)
    try:
        (ws / "tool_results").mkdir()
        (ws / "tool_results" / "#11-kb_bibtex.txt").write_text("bib content", encoding="utf-8")
        long_md = [
            "# 虫草综述总纲",
            "总述若干字。",
            "## 一、引言",
            "引言第一行。\n引言第二行。",
            "## 二、方法与材料",
            "发酵温度 25℃。\n培养周期 7 天。",
            "### 2.1 统计分析",
            "单因素方差分析。",
            "## 三、讨论与展望",
            "讨论收尾。",
            "补充Padding：" + ("甲乙丙丁戊己庚辛" * 60),
        ]
        (ws / "综述.md").write_text("\n".join(long_md), encoding="utf-8")

        # 6a. 默认全读带目录索引
        full_trunc = rf("综述.md", max_chars=260)
        check("超长 Markdown 截断附章节目录索引", "章节目录" in full_trunc and "## 二、方法与材料" in full_trunc)

        # 6b. 按 section 精读单章（仅返回二及子节2.1，不混入一和三）
        sec_res = rf("综述.md", section="二、方法")
        check("section 精确返回目标章节", "发酵温度 25℃" in sec_res and "单因素方差分析" in sec_res)
        check("section 不混入前后无关章节", "引言第一行" not in sec_res and "讨论收尾" not in sec_res)

        # 6c. 找不到的 section 返回可读目录而不是硬崩溃
        sec_miss = rf("综述.md", section="不存在章节")
        check("section 未命中返回目录清单不崩溃", "未找到匹配标题" in sec_miss and "L6: ## 二、方法与材料" in sec_miss, sec_miss)

        # 6d. 按行区间读
        ln_res = rf("综述.md", start_line=3, end_line=5)
        check("start_line/end_line 精确切片", "引言第一行" in ln_res and "发酵温度" not in ln_res)

        # 6e. 按字符 offset/limit 读
        off_res = rf("综述.md", offset=20, limit=250)
        check("offset/limit 按字符偏移读且带续读提示", "字符 20.." in off_res and "offset=" in off_res)

        # 6f. 子目录缺文件精准列出父目录里真实文件名
        try:
            rf("tool_results/#23-kb_bibtex.txt")
        except RuntimeError as e:
            msg = str(e)
            check("子目录缺文件时优先列出 tool_results/ 真实文件",
                  "tool_results/#11-kb_bibtex.txt" in msg, msg)
        else:
            bad("子目录缺文件理应抛出 RuntimeError")
    finally:
        os.chdir(old_cwd)


print()
if _fail:
    print(f"[FAIL] 共 {_fail} 项未通过")
    raise SystemExit(1)
print("[DONE] 智能预设路由与长任务去重/切片专项正负控全部通过")
