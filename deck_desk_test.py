# -*- coding: utf-8 -*-
"""幻灯片编排台判据 —— 2026-11-10：把「AI 做 PPT」补成一条能走通的链。

两个方向都量：
  · 正控：六种页型混排的 spec 真造出 .pptx、精排不丢图、讲稿逐页读回、
    幻灯片台.html 自包含落盘、四个工具真调；
  · 负控：坏页型 / 缺标题 / 没要点 / 缺图表数据 / 超页数 / 越界路径一律
    `ok=False`；**失败时交付件一个字节都不动**；后端不可用不静默降级；
  · 判据自身：短讲稿（「收尾。」3 字）必须算写进去了，note 对不上必须翻红；
  · 纪律：常驻但不进预设、不改 SYSTEM、不加硬门、删 .py 自动退回；
  · 承重自检：短路后端探测 / 短路 spec 校验 / 删掉必调回包里的动作提示，
    对应判据必须当场翻红。
"""
from __future__ import annotations

import ast
import json
import os
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import rongke.caps as C                                       # noqa: E402
from rongke.caps import (always_on_capabilities, always_on_tool_names,  # noqa: E402
                         ensure_external_loaded, load_capability_preset,
                         reset_external_loader)
from rongke.tools import ToolRegistry                        # noqa: E402

# ★ 不要 `from rongke.caps_ext import deck_desk`：那会让 @register 跑第二次，
#   抛「能力名重复注册」并把 baseline 判成 broken（11-10 已踩过一次）。
ensure_external_loaded()
_cls = C._REGISTRY["@external/deck-desk"]
V = sys.modules[_cls.__module__]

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


SPEC6 = {
    "title": "绢青陈墨 · 组会汇报", "footer": "荣珂 · 2026-11-10",
    "slides": [
        {"kind": "cover", "title": "组会汇报", "subtitle": "一句话说明", "signature": "荣珂"},
        {"kind": "section", "title": "第一部分", "subtitle": "背景", "anchor": "01"},
        {"kind": "content", "title": "研究背景",
         "bullets": ["配方点名的建页工具已退休", "七个 deck 工具不写正文"],
         "note": "这一页讲断点。"},
        {"kind": "two-col", "title": "两条路线", "left": ["路线甲"],
         "right": ["路线乙"], "note": "左右对照。"},
        {"kind": "chart", "title": "关键结果", "bullets": ["第三组最高"],
         "chart": {"categories": ["A", "B", "C"],
                   "series": [{"name": "处理组", "values": [1.2, 2.4, 3.1]}]},
         "note": "指着图说趋势。"},
        {"kind": "closing", "title": "结论", "bullets": ["源稿层已补齐"],
         "note": "收尾。"},
    ],
}

print("── 1. 常驻装载：不靠预设、不靠胶囊、不改 SYSTEM ──")
truth("@external/deck-desk" in always_on_capabilities(), "常驻能力被自动发现")
truth(all(n in always_on_tool_names() for n in V.DeckDesk.ESSENTIAL_TOOLS),
      "四个工具进常驻名单（单源，不散落在判据里）")
eq(len(V.DeckDesk.ESSENTIAL_TOOLS), 4, "幻灯片编排台恰好 4 个工具")
reg = ToolRegistry()
caps = load_capability_preset("baseline", ctx={"registry": reg})
eq(caps.healthy, True, "挂了新常驻能力后 baseline 仍 healthy")
eq(len(caps.report.results), 9, "baseline rows 不变（常驻不进预设报告）")
eq(caps.registered_tools, [], "常驻工具不进撤销清单（长命）")
for n in V.DeckDesk.ESSENTIAL_TOOLS:
    truth(reg.get(n) is not None, f"工具已注册：{n}")

with tempfile.TemporaryDirectory(prefix="ddesk_empty_") as td:
    _orig = C.external_cap_dirs
    try:
        C.external_cap_dirs = lambda: [pathlib.Path(td)]
        reset_external_loader()
        eq("@external/deck-desk" in always_on_capabilities(), False,
           "删掉 .py ⇒ 常驻能力自动退回（不报错）")
        eq(always_on_tool_names(), [], "没有插件 ⇒ 没有常驻工具")
    finally:
        C.external_cap_dirs = _orig
        reset_external_loader()
truth("@external/deck-desk" in always_on_capabilities(),
      "恢复目录后常驻能力回来（测试不污染后续）")

# 负控：常驻 ≠ 改 SYSTEM（baseline 逐字节等价被多处钉着，这里再钉一次）
from rongke.contract import TaskContract                     # noqa: E402
from rongke.loop import SYSTEM, initial_messages             # noqa: E402
with tempfile.TemporaryDirectory(prefix="ddesk_sys_") as td:
    _c = TaskContract(raw_goal="x", needs_writing=False, acceptance=[],
                      deliverables=["x.pptx"], stages=[])
    _sys = initial_messages(_c, topics_root=pathlib.Path(td),
                            caps=caps)[0]["content"]
eq(_sys, SYSTEM, "SYSTEM 逐字节等价（常驻插件只常驻工具，不加段）")
hits = [p.name for p in (ROOT / "rongke" / "presets").glob("*.json")
        if "deck-desk" in p.read_text(encoding="utf-8")]
eq(hits, [], "没有任何预设点名 deck-desk（不加胶囊）")

print("\n── 2. spec 归一：两个方向都量 ──")
s, errs = V.resolve_spec(SPEC6)
truth(s is not None and not errs, f"六页型 spec 归一通过（errs={errs[:2]}）")
eq(len(s["slides"]), 6, "页数不变")
eq([p["kind"] for p in s["slides"]],
   ["cover", "section", "content", "two-col", "chart", "closing"],
   "六种页型保序（几何交给 design.py）")
s2, e2 = V.resolve_spec(json.dumps(SPEC6, ensure_ascii=False))
eq(s2, s, "JSON 字符串与 dict 两路归一结果一致")
s3, e3 = V.resolve_spec("封面 | 汇报 | 副标题 | 署名\ncontent | 背景 | 要点一；要点二 | 讲稿")
truth(s3 is not None and not e3, f"极简行格式可吃（errs={e3[:2]}）")
eq([p["kind"] for p in s3["slides"]], ["cover", "content"],
   "行格式页型由 design.resolve_kind 单源归一（「封面」→ cover）")
s4, e4 = V.resolve_spec({"slides": [{"kind": "封面", "title": "T",
                                      "subtitle": "S"}]})
truth(s4 is not None and s4["slides"][0]["kind"] == "cover",
      "页型别名走 design 单源，不在这里另写一张别名表")

for label, raw, code in [
    ("坏页型", {"slides": [{"kind": "幻灯片", "title": "T", "bullets": ["x"]}]}, "认不出"),
    ("缺标题", {"slides": [{"kind": "content", "bullets": ["x"]}]}, "缺 title"),
    ("没要点", {"slides": [{"kind": "content", "title": "T"}]}, "缺 bullets"),
    ("chart 缺数据", {"slides": [{"kind": "chart", "title": "T", "bullets": ["x"]}]},
     "chart.categories"),
    ("超页数", {"slides": [{"kind": "content", "title": "T", "bullets": ["x"]}]
                 * (V.MAX_SLIDES + 1)}, "超过上限"),
    ("空 spec", {}, "非空数组"),
]:
    _s, _e = V.resolve_spec(raw)
    truth(_s is None and any(code in x for x in _e),
          f"负控：{label} ⇒ ok=False 且原因点名「{code}」")
_s, _e = V.resolve_spec("这不是 spec，也没有竖线")
truth(_s is None and _e, "负控：既不是 JSON 也不是行格式 ⇒ 不猜")

print("\n── 3. 写后读回判据（短讲稿是承重项）──")
one = {"slides": [{"kind": "content", "title": "标题",
                   "bullets": ["要点"], "note": "收尾。"}]}
facts_ok = {"slides": [{"index": 1, "text": "标题要点", "chars": 6}],
            "note_texts": ["收尾。", ""], "notes_nonempty": 1,
            "notes_expected": 1, "problem": ""}
rb = V.verify_readback(one, facts_ok)
eq(rb["ok"], True, "★ 3 字短讲稿算写进去了（长度阈值误判已修）")
eq(rb["notes_expected"], 1, "读回报出期望讲稿数")
facts_bad = dict(facts_ok, note_texts=["别的内容", ""], notes_nonempty=1)
rb2 = V.verify_readback(one, facts_bad)
truth(not rb2["ok"] and any(g["code"] == "DECK_NOTE_MISMATCH" for g in rb2["gaps"]),
      "负控：讲稿文字对不上 ⇒ DECK_NOTE_MISMATCH 翻红（判据不是恒真）")
facts_cnt = dict(facts_ok, slides=facts_ok["slides"] * 2)
rb3 = V.verify_readback(one, facts_cnt)
truth(not rb3["ok"] and any(g["code"] == "DECK_SLIDE_COUNT" for g in rb3["gaps"]),
      "负控：页数不符 ⇒ DECK_SLIDE_COUNT")
facts_txt = dict(facts_ok, slides=[{"index": 1, "text": "标题", "chars": 2}])
rb4 = V.verify_readback(one, facts_txt)
truth(not rb4["ok"] and any(g["code"] == "DECK_TEXT_MISSING" for g in rb4["gaps"]),
      "负控：要点没进 pptx ⇒ DECK_TEXT_MISSING")

print("\n── 4. 真造一份 .pptx（写后读回才算数）──")
backend = V._backend_python()
truth(bool(backend), f"后端在位：{backend or '(缺 python-pptx)'}")
with tempfile.TemporaryDirectory(prefix="ddesk_build_") as td:
    root = pathlib.Path(td)
    old = os.getcwd()
    try:
        os.chdir(root)
        s6, e6 = V.resolve_spec(SPEC6)
        rep = V.build_deck(s6, root=root)
        eq(rep.get("ok"), True, f"一次成稿成功（error={rep.get('error')}）")
        eq((rep.get("readback") or {}).get("slides"), 6, "读回 6 页")
        eq((rep.get("readback") or {}).get("notes_expected"), 4, "读回 4 段讲稿")
        eq((rep.get("readback") or {}).get("gaps"), [], "读回零缺口")
        eq(rep.get("readback_equal"), True, "交付件与临时件读回一致")
        eq((rep.get("compose") or {}).get("ok"), True, "精排通过")
        eq((rep.get("compose") or {}).get("visuals_after"),
           (rep.get("compose") or {}).get("visuals_before"),
           "精排没丢图表")
        eq((rep.get("notes") or {}).get("wrote"), 4, "NotesWrite 自己复测也是 4 页")
        pptx = root / "deck.pptx"
        truth(pptx.is_file() and pptx.stat().st_size > 10000,
              f"盘上真有 .pptx（{pptx.stat().st_size if pptx.exists() else 0} B）")
        desk = root / "幻灯片台.html"
        truth(desk.is_file(), "幻灯片台.html 落盘")
        html_txt = desk.read_text(encoding="utf-8")
        truth("<!doctype html>" in html_txt.lower() and "<script" not in html_txt
              and "http://" not in html_txt and "https://" not in html_txt,
              "台面自包含（无脚本、无外链）")
        eq(html_txt.count('<article class="card">'), 6, "台面逐页 6 张卡片")
        truth((root / "deck_spec.json").is_file(), "spec sidecar 落盘（增量单源）")

        # 负控：失败时交付件一个字节都不动（用「后端不可用」制造真失败）
        bad_spec, _ = V.resolve_spec({"slides": [
            {"kind": "content", "title": "T", "bullets": ["x"]}]})
        before2 = pptx.read_bytes()
        _orig_backend = V._backend_python
        try:
            V._backend_python = lambda *a, **k: None
            rep_no = V.build_deck(bad_spec, root=root, out="deck.pptx")
            truth(rep_no.get("ok") is False
                  and "DECK_BACKEND_UNAVAILABLE" in str(rep_no.get("error")),
                  "★ 后端不可用 ⇒ 明说能力不可用，不静默降级")
            eq(pptx.read_bytes(), before2, "失败时原 deck.pptx 一个字节都没动")
        finally:
            V._backend_python = _orig_backend

        # 围栏
        rep_fence = V.build_deck(s6, root=root, out="../escape.pptx")
        truth(rep_fence.get("ok") is False and "越出工作区" in str(rep_fence.get("error")),
              "负控：out 越出工作区被拒")
        rep_suffix = V.build_deck(s6, root=root, out="deck.md")
        truth(rep_suffix.get("ok") is False, "负控：out 不是 .pptx 被拒")
    finally:
        os.chdir(old)

print("\n── 5. 四个工具真调（不是只测纯函数）──")
with tempfile.TemporaryDirectory(prefix="ddesk_tool_") as td:
    root = pathlib.Path(td)
    old = os.getcwd()
    try:
        os.chdir(root)
        reg2 = ToolRegistry()
        load_capability_preset("baseline", ctx={"registry": reg2})
        plan = json.loads(str(reg2.call("deck_plan", {}).result))
        eq(plan.get("ok"), True, "deck_plan 零参数真调通")
        truth("deck_make" in str(plan.get("next")), "plan 的 next 点名下一步工具")
        truth(len(plan["template"]["slides"]) >= 4, "plan 给了可复制的 spec 模板")
        eq(plan.get("advisory"), True, "plan 只给信息，不加门")

        made = json.loads(str(reg2.call("deck_make", {
            "spec": "content | 第一页 | 要点甲；要点乙 | 这页讲什么\n"
                    "content | 第二页 | 要点丙 | 这页讲另一件事"}).result))
        eq(made.get("ok"), True, f"deck_make 行格式真调通（error={made.get('error')}）")
        eq((made.get("readback") or {}).get("slides"), 2, "真造 2 页")
        truth((root / "deck.pptx").is_file(), "盘上真有 deck.pptx")

        edited = json.loads(str(reg2.call("deck_slide", {
            "index": 2, "title": "第二页（改过）", "note": "新讲稿"}).result))
        eq(edited.get("ok"), True, "deck_slide 定点改页真调通")
        eq((edited.get("readback") or {}).get("slides"), 2, "改完仍是 2 页")
        sidecar = json.loads((root / "deck_spec.json").read_text(encoding="utf-8"))
        eq(sidecar["slides"][1]["title"], "第二页（改过）",
           "spec sidecar 是唯一单源，模型不必重写整份内容")
        truth("第二页（改过）" in (root / "幻灯片台.html").read_text(encoding="utf-8"),
              "改动在台面里看得见（读回证据）")

        deskrep = json.loads(str(reg2.call("deck_desk", {}).result))
        eq(deskrep.get("ok"), True, "deck_desk 只读生成台面真调通")
        eq(deskrep.get("slides"), 2, "台面报出 2 页")
        eq(deskrep.get("advisory"), True, "台面只给信息，不加门")
        badcall = json.loads(str(reg2.call("deck_make", {"spec": "{}"}).result))
        eq(badcall.get("ok"), False, "负控：空 spec 走工具层也如实报失败")
    finally:
        os.chdir(old)

print("\n── 6. 承重自检：短路实现，判据必须当场翻红 ──")
_orig_kind = V._kind_of
try:
    V._kind_of = lambda raw: None
    _s, _e = V.resolve_spec(SPEC6)
    truth(_s is None and _e, "短路页型单源 ⇒ 全部页型认不出（判据在承重）")
finally:
    V._kind_of = _orig_kind
_orig_pages = V._pages_for_build
try:
    V._pages_for_build = lambda spec: []
    _s, _ = V.resolve_spec(SPEC6)
    r = V.verify_readback(_s, {"slides": [], "note_texts": [],
                               "notes_nonempty": 0, "problem": ""})
    truth(not r["ok"] and any(g["code"] == "DECK_SLIDE_COUNT" for g in r["gaps"]),
          "短路造稿 ⇒ 读回当场报页数不符")
finally:
    V._pages_for_build = _orig_pages

# 必调回包是「调用时机」的唯一落点：删掉它，模型又会去撞已退休的旧工具。
loop_src = (ROOT / "rongke" / "loop.py").read_text(encoding="utf-8")
tree = ast.parse(loop_src)
fn = next((n for n in ast.walk(tree)
           if isinstance(n, ast.FunctionDef) and n.name == "_make_deck_reference"), None)
truth(fn is not None, "找到 _make_deck_reference（配方第 1 条必读的回包）")
fn_src = ast.get_source_segment(loop_src, fn) or ""
truth("deck_make" in fn_src, "★ 回包点名 deck_make（调用时机在场）")
truth("已退休" in fn_src and "不要" in fn_src,
      "★ 回包明说旧 MCP 工具已退休、不要调（不是含糊带过）")
truth("deck_plan" in fn_src and "audit_deck" in fn_src,
      "回包同时给了起点与交付前体检")
eq(set(V.DeckDesk.ESSENTIAL_TOOLS),
   {n for n in always_on_tool_names() if n.startswith("deck_")},
   "ESSENTIAL_TOOLS 声明与真注册名单一致（单源，不是两处抄写）")
truth("ALWAYS_ON = True" in (ROOT / "rongke" / "caps_ext" / "deck_desk.py").read_text(
    encoding="utf-8"), "模块级常驻标记在场")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 幻灯片编排台判据全部通过")
