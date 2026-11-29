# -*- coding: utf-8 -*-
"""交付就绪度单源判据 —— 2026-11-10（把「还差什么」前移到过程）。

两个方向都量，且每条硬判据都问「在正确稿子上会不会报错」：
  · 正控：长综述半截稿 + 没跑图面体检 ⇒ 过程里就该看见这条缺口；
  · 负控：跑过 `audit_figure` ⇒ 缺口消失；`ok=False` 的不算合格证；
  · 分诊：半截稿上「缺文献表 / 章号不连续 / 文献不足 50」是终稿判据，
    早期只进 deferred，不许拿来轰炸模型（轰炸 = 训练它无视反馈）；
  · 反向：终稿形态 / 预算告急 ⇒ 全量报，不许把真缺口藏起来；
  · 纯只读：**绝不调 `CompletionGate.check()`**（会烧掉唯一一次打回
    额度，等于把门放水），不写 trace / contract / gate 任何状态；
  · 接线：只接在 `write_file` 回包与预算里程碑，交付门调用点仍是 1 处。
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from rongke import loop as L
from rongke import readiness as R
from rongke.contract import _REVIEW_MIN_REFS
from rongke.shape import AUTO_EXTEND_STEPS, MAX_AUTO_EXTENDS

_fail = 0


def ok(m):
    print(f"[PASS] {m}")


def bad(m, got, want):
    global _fail
    _fail += 1
    print(f"[FAIL] {m} | got={got!r} want={want!r}")


def eq(got, want, m):
    ok(m) if got == want else bad(m, got, want)


def truth(v, m):
    ok(m) if bool(v) else bad(m, v, True)


def contract(**kw):
    d = dict(needs_figure=True, needs_writing=True, target_chars=None,
             _is_review_like=True, _is_long_review=True,
             acceptance=["中文核心期刊体例", "不少于 50 篇文献", "不得编造 DOI"])
    d.update(kw)
    return SimpleNamespace(**d)


def call(name, ok=True, args=None, result=""):
    return SimpleNamespace(name=name, ok=ok, args=args or {}, result=result)


HALF = "## 0 引言\n本文综述。\n\n## 1 方法\n见〔1〕。\n"
FULL = ("## 引言\n本文综述，篇幅充足，论证完整，覆盖了育种进展的各个方面，"
        "并逐条给出可核验的出处。\n\n"
        "## 1 方法\n见〔1〕。\n\n## 参考文献\n"
        "〔1〕 张三. 中国被毛孢研究[J]. 菌物学报, 2020, 39(1): 1-12.\n")


class Frozen:
    """任何属性写入都当场炸 —— 用来证明简报是纯只读的。"""

    def __init__(self, **kw):
        object.__setattr__(self, "_d", kw)

    def __getattr__(self, n):
        return object.__getattribute__(self, "_d").get(n)

    def __setattr__(self, n, v):
        raise AssertionError(f"只读对象被写入：{n}")


print("── 1. 纯只读纪律（最重要）──")
src = Path(R.__file__).read_text(encoding="utf-8")
tree = ast.parse(src)
imports = []
for n in ast.walk(tree):
    if isinstance(n, ast.ImportFrom) and n.module:
        imports.append(str(n.module))
    elif isinstance(n, ast.Import):
        imports += [a.name for a in n.names]
truth(not any("gate" in x.lower() for x in imports),
      "readiness.py 不 import gate 任何模块（源码级）")
attr_checks = [n for n in ast.walk(tree)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "check"]
eq(len(attr_checks), 0, "readiness.py 里没有任何 `.check(...)` 属性调用")

loop_tree = ast.parse(Path(L.__file__).read_text(encoding="utf-8"))
gate_checks = [n for n in ast.walk(loop_tree)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "check"
               and isinstance(n.func.value, ast.Attribute)
               and n.func.value.attr == "gate"]
eq(len(gate_checks), 1,
   "loop.py 里 `self.gate.check()` 仍只有交付那 1 处（过程没有多调门）")

frozen_c = Frozen(needs_figure=True, needs_writing=True, target_chars=None,
                  _is_review_like=True, _is_long_review=True,
                  acceptance=["A", "B"])
frozen_trace = [Frozen(name="kb_read", ok=True, args={"doc_id": "kb12345678"},
                       result="{}")]
try:
    _r = R.build_readiness(trace=frozen_trace, contract=frozen_c,
                           step=10, max_steps=70, text=HALF)
    eq(_r["advisory"], True, "advisory 恒为 True（只给信息，不拦人）")
    ok("只读契约 / 只读台账元素全程未被写入")
except AssertionError as e:
    bad("只读契约 / 台账元素全程未被写入", str(e), "无写入")

# 故意损坏的输入不许把异常抛回工具回包
for tag, kw in [
    ("坏 trace", dict(trace=[None, 42, "x", call("audit_figure")],
                      contract=contract(), text=HALF)),
    ("空 contract", dict(trace=[call("kb_read")], contract=None, text=HALF)),
    ("None text", dict(trace=[], contract=contract(), text=None)),
]:
    try:
        r = R.build_readiness(step=10, max_steps=70, **kw)
        truth(isinstance(r, dict) and r.get("advisory") is True,
              f"异常隔离：{tag} 仍回一份可用简报")
    except Exception as e:                                 # noqa: BLE001
        bad(f"异常隔离：{tag}", f"{type(e).__name__}: {e}", "不抛异常")

print("\n── 2. 正控 / 负控：图面体检（C 场最后一步才说的那条）──")
r = R.build_readiness(trace=[call("kb_read")], contract=contract(),
                      step=12, max_steps=70, text=HALF)
codes = [g["code"] for g in r["gaps"]]
truth("FIGURE_AUDIT" in codes, "正控：没跑图面体检 ⇒ 过程里就报缺口")
truth("12/70" in r["text"] and "还剩 58 步" in r["text"],
      "简报带真实步数与剩余量（原来只在前端事件里）")
truth("先按大纲" in "".join(g["action"] for g in r["gaps"]),
      "缺口给了具体动作：先画图再体检，不是只念门的名字")

r_yes = R.build_readiness(
    trace=[call("kb_read"), call("audit_figure", result="{}")],
    contract=contract(), step=12, max_steps=70, text=HALF)
truth("FIGURE_AUDIT" not in [g["code"] for g in r_yes["gaps"]],
      "负控：跑过 audit_figure ⇒ 缺口消失")
r_fail = R.build_readiness(
    trace=[call("kb_read"), call("audit_figure", ok=False, result="ERR")],
    contract=contract(), step=12, max_steps=70, text=HALF)
truth("FIGURE_AUDIT" in [g["code"] for g in r_fail["gaps"]],
      "负控：audit_figure ok=False 不算合格证（不许把失败当通过）")
r_nofig = R.build_readiness(trace=[call("kb_read")],
                            contract=contract(needs_figure=False),
                            step=12, max_steps=70, text=HALF)
truth("FIGURE_AUDIT" not in [g["code"] for g in r_nofig["gaps"]],
      "负控：契约不要图 ⇒ 不报图面缺口")

r_diag_prev = R.build_readiness(
    trace=[call("diagram_svg", result=json.dumps({"ok": True, "scope": "preview"}))],
    contract=contract(), step=12, max_steps=70, text=HALF)
truth("FIGURE_AUDIT" not in [g["code"] for g in r_diag_prev["gaps"]]
      and r_diag_prev["metrics"].get("preview_svg_done") is True,
      "正控：已有 diagram_svg 预览出图且无 PDF 图 ⇒ 过程简报不再误推 audit_figure")

r_diag_query = R.build_readiness(
    trace=[call("diagram_svg", result=json.dumps({"ok": True, "op": "query"}))],
    contract=contract(), step=12, max_steps=70, text=HALF)
truth("FIGURE_AUDIT" in [g["code"] for g in r_diag_query["gaps"]],
      "负控：diagram_svg 只查状态未出图(无 scope=preview) ⇒ 仍报 FIGURE_AUDIT")

print("\n── 3. 稿件成熟度分诊（早期不轰炸 / 终稿不藏）──")
r_early = R.build_readiness(trace=[call("kb_read")], contract=contract(),
                            step=12, max_steps=70, text=HALF)
early_codes = [g["code"] for g in r_early["gaps"]]
defer_codes = [g["code"] for g in r_early["deferred"]]
eq(r_early["metrics"]["mature"], False, "半截稿判为未成熟")
eq(r_early["metrics"]["full_check"], False, "半截稿 + 预算宽裕 ⇒ 不做全量检查")
truth("FORMAT_ZERO_CHAPTER" in early_codes,
      "阶段无关项「0 引言」早期就报（写第一稿就该对）")
truth("FIGURE_AUDIT" in early_codes, "阶段无关项「图面体检」早期就报")
for code in ("REFS_MIN", "FORMAT_MISSING_REFS", "FORMAT_CHAPTER_NUMBER"):
    truth(code in defer_codes and code not in early_codes,
          f"终稿判据 {code} 在半截稿上进 deferred、不进 gaps")
truth("终稿前还要核" in r_early["text"], "deferred 如实写进简报（不是静默丢掉）")

# 11-09 大纲门假红的同型坑：大纲里的「参考文献总数核算」不是文献表。
OUTLINE_LIKE = ("# 《综述》大纲\n\n## 第 1 章 引言\n要引 kb12345678。\n\n"
                "## 参考文献总数核算\n共 52 条。\n\n"
                "## 元数据与 DOI 处理规则\n查不到就留空。\n")
r_outline = R.build_readiness(trace=[call("kb_read")], contract=contract(),
                              step=10, max_steps=70, text=OUTLINE_LIKE)
eq(r_outline["metrics"]["mature"], False,
   "负控：大纲的「参考文献总数核算」不冒充终稿形态（与稿件台同一份正则）")
truth(any(g["code"] == "FORMAT_MISSING_REFS" for g in r_outline["deferred"]),
      "  且缺文献表判据被正确推迟，没拿来轰炸大纲")

r_full = R.build_readiness(trace=[call("kb_read")], contract=contract(),
                           step=50, max_steps=70, text=FULL)
eq(r_full["metrics"]["mature"], True, "出现「## 参考文献」⇒ 判为终稿形态")
eq(r_full["metrics"]["full_check"], True, "终稿形态 ⇒ 全量检查")
truth(not r_full["deferred"], "终稿形态没有 deferred（真缺口不许藏）")

r_urgent = R.build_readiness(trace=[call("kb_read")], contract=contract(),
                             step=65, max_steps=70, text=HALF)
eq(r_urgent["metrics"]["full_check"], True,
   "预算告急（还剩 5 步）⇒ 即使半截稿也全量报")
truth("停止开新的检索/读取" in r_urgent["text"], "预算告急给出收尾动作")

print("\n── 4. 阈值单源 / 三态 / 去重 ──")
eq(R._deps()["min_refs"], int(_REVIEW_MIN_REFS),
   "50 篇下限取自 contract 单源，不硬编码")
r_align = R.build_readiness(
    trace=[call("kb_read", args={"doc_id": "kb12345678"})],
    contract=contract(), step=50, max_steps=70, text=FULL)
_a = r_align["metrics"].get("alignment") or {}
truth(int(_a.get("unknown") or 0) >= 1,
      "引文对齐真的跑了：拿到 unknown 条目（不是「没测到」冒充绿）")
eq(int(_a.get("unsupported") or 0), 0,
   "unknown 没被误判成 unsupported（三态纪律）")
eq([g["code"] for g in r_align["gaps"] if "ALIGN" in g["code"].upper()], [],
   "引文对齐不制造缺口，只进提示")

sig = r_early["signature"]
r_same = R.build_readiness(trace=[call("kb_read")], contract=contract(),
                           step=13, max_steps=70, text=HALF,
                           prev_signature=sig)
eq(r_same["expanded"], False, "缺口集合没变 ⇒ 出短报（不重复轰炸）")
r_diff = R.build_readiness(
    trace=[call("kb_read"), call("audit_figure", result="{}")],
    contract=contract(), step=14, max_steps=70, text=HALF,
    prev_signature=sig)
truth(r_diff["signature"] != sig and r_diff["expanded"],
      "缺口集合变化 ⇒ 自动展开细项")

print("\n── 5. 写文件后的读回入口 ──")
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    (root / "draft.md").write_text(HALF, encoding="utf-8")
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    got = R.readiness_after_write(path="draft.md", trace=[call("kb_read")],
                                  contract=contract(), step=10,
                                  max_steps=70, root=root)
    truth(got is not None and "FORMAT_ZERO_CHAPTER" in
          [g["code"] for g in got["gaps"]], "读回刚落盘的全文并报体例问题")
    eq(R.readiness_after_write(path="figure.png", trace=[], contract=contract(),
                               step=10, max_steps=70, root=root), None,
       "非正文文件不触发简报")
    eq(R.readiness_after_write(path="不存在.md", trace=[], contract=contract(),
                               step=10, max_steps=70, root=root), None,
       "读不到文件就安静跳过，不改工具回执")
    outside = str(root.parent / ".." / "readiness_test.py")
    eq(R.readiness_after_write(path=outside, trace=[], contract=contract(),
                               step=10, max_steps=70, root=root), None,
       "工作区围栏：不许顺着路径读出去")
ev = R.compact_event(r_early)
truth("text" not in ev and "gap_codes" in ev and ev["advisory"] is True,
      "事件快照不含整段简报、含缺口码与 advisory 标记")
truth("notes" in ev, "事件快照带 notes（少了一只眼必须看得见）")

print("\n── 5b. D 场漏报复盘：服务端里体例检查不许静默降级 ──")
_deps = R._deps()
truth(callable(_deps.get("desk")),
      "稿件台 check() 真接上了（D 场曾整场 desk=None 却无人发现）")
eq(list(_deps.get("errors") or []), [],
   "可选数据源零缺失；有缺失必须进 errors，不许静默吞")
truth("_find_desk_check" in src and "sys.modules.values()" in src,
      "按 __file__ 反查 caps 已加载的模块（不依赖 cwd / 不重复 register）")
truth("notes.extend(str(e) for e in (deps.get(\"errors\") or []))" in src,
      "加载失败会写进简报 notes（拦沉默）")

# D 场最终稿留的 3 个硬问题，同型复现：必须在过程简报里被报出来。
BAD_FORMAT = ("# 中国被毛孢育种进展\n\n## 引言\n见〔1〕。\n\n"
              "## 1 方法\n正文。\n\n## 1 结果\n正文。\n\n"
              "## 参考文献\n〔1〕 张三. 甲[J]. 刊, 2020. 〔库·kb12345678〕\n"
              "说明：以下 1 条均取自本地文献库 litkb，DOI 已核验。\n")
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    (root / "综述.md").write_text(BAD_FORMAT, encoding="utf-8")
    got = R.readiness_after_write(
        path="综述.md", trace=[], contract=contract(), step=60,
        max_steps=70, root=root)
    codes = [g["code"] for g in (got or {}).get("gaps", [])]
    for want in ("FORMAT_CHAPTER_NUMBER", "FORMAT_PROCESS_NOTE_IN_REFS",
                 "FORMAT_INTERNAL_DOCID"):
        truth(want in codes, f"D 场同型漏报已堵：过程简报报出 {want}")
    truth(all(not str(n).startswith("manuscript_desk") for n in
              (got or {}).get("notes", [])),
          "这次不是靠 notes 兜底，是真检查到了")

print("\n── 5c. 里程碑也要给图表动作提示（防「注册 ≠ 用上」）──")
with tempfile.TemporaryDirectory(prefix="rd_mile_") as td:
    root = Path(td)
    half_prose = ("# 综述\n\n## 1 引言\n正文。\n\n## 2 方法\n正文。\n\n"
                  "## 参考文献\n[1] 张三. 甲[J]. 刊, 2020.\n")
    (root / "综述.md").write_text(half_prose, encoding="utf-8")
    mile = R.build_readiness(trace=[], contract=contract(), step=10,
                             max_steps=70, text="", root=root)
    truth(any("图表覆盖" in l for l in mile["text"].splitlines()),
          "里程碑（text=空）也读回工作区稿件，给出真实覆盖数")
    truth("visual_place" in mile["text"],
          "里程碑给出可执行的动作，不只是数字")
    empty_root = root / "空目录"
    empty_root.mkdir()
    mile0 = R.build_readiness(trace=[], contract=contract(), step=1,
                              max_steps=70, text="", root=empty_root)
    truth("visual_plan" in mile0["text"] and "visual_place" in mile0["text"],
          "一个文件都没写时，第 1 步就告诉模型有这两个工具")
    # 承重自检：短路只读读回 ⇒ 里程碑当场失去覆盖数。
    _orig_prose = R._prose_text_for_visual
    try:
        R._prose_text_for_visual = lambda *a, **k: ""
        blind = R.build_readiness(trace=[], contract=contract(), step=10,
                                  max_steps=70, text="", root=root)
        truth(not any("图表覆盖" in l for l in blind["text"].splitlines()),
              "短路工作区读回 ⇒ 覆盖数当场失守（判据在承重）")
    finally:
        R._prose_text_for_visual = _orig_prose

print("\n── 5d. 交付前兜底：模型不调工具，内核按它自己的素材落位 ──")
from rongke.tools import ToolRegistry as _TR               # noqa: E402
from rongke.caps import load_capability_preset as _lcp     # noqa: E402

_lcp("baseline", ctx={"registry": _TR()})   # 让常驻模块进 sys.modules
_scan_visuals = R._find_caps_ext_func("visual_desk.py", "scan_visuals")
BODY = ("# 综述\n\n## 1 引言\n背景。\n\n## 2 方法\n方法。\n\n"
        "## 3 结果\n结果。\n\n## 参考文献\n[1] 张三. 甲[J]. 刊, 2020.\n")
OUTLINE = ("## 1 引言\n④ 图表：本章不配图，理由：无数据。\n\n"
           "## 2 方法\n④ 图表：本章配图 1（关键性状提升倍数）。\n")


def _fixture(root):
    (root / "综述.md").write_text(BODY, encoding="utf-8")
    (root / "outline.md").write_text(OUTLINE, encoding="utf-8")
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    (root / "figure-qa.json").write_text(json.dumps({
        "figure_id": "Fig. 1", "verdict": "PASS",
        "contract": {"title": "三株高产菌株性状提升倍数",
                     "core_conclusion": "核苷类提升幅度高于甘露醇。"}}),
        encoding="utf-8")


with tempfile.TemporaryDirectory(prefix="rd_fix_") as td:
    root = Path(td)
    _fixture(root)
    eq(_scan_visuals(BODY, root, expect_visual=True)["ok"], False,
       "兜底前：0 图被判不合格")
    new, rep = R.ensure_visuals(BODY, root=root, outline_text=OUTLINE)
    eq((rep.get("ok"), rep.get("changed")), (True, True), "兜底落位成功")
    eq(rep["source"]["file"], "figure.png", "用的是模型自己画好的图")
    eq(rep["source"]["caption_from"], "figure-qa.json/contract.title",
       "图注取自模型自己定的契约，不是内核编的")
    vb = _scan_visuals(new, root, expect_visual=True)
    eq(vb["ok"], True, "兜底后扫描转绿")
    eq((vb["counts"]["figures"], vb["counts"]["appendix_figures"]), (1, 0),
       "图在正文、不在附录")
    truth(vb["counts"]["figure_xrefs"] >= 1,
          "正文有「如图 1 所示」呼应")
    truth("三株高产菌株性状提升倍数" in new, "图注是模型原文的标题")
    # 已有图 ⇒ 完全不干预（不许重复插）。
    again, rep2 = R.ensure_visuals(new, root=root, outline_text=OUTLINE)
    eq((rep2.get("skipped") is not None, again == new), (True, True),
       "已有图 ⇒ 不干预，全文一字不动")

with tempfile.TemporaryDirectory(prefix="rd_fix_no_") as td:
    root = Path(td)
    (root / "综述.md").write_text(BODY, encoding="utf-8")
    out, rp = R.ensure_visuals(BODY, root=root)
    eq((rp.get("ok"), out == BODY), (False, True),
       "没图文件 ⇒ ok=False 且原稿不动（绝不编内容）")

with tempfile.TemporaryDirectory(prefix="rd_deliver_") as td:
    root = Path(td)
    _fixture(root)
    old_cwd = os.getcwd()
    evs: list = []
    try:
        os.chdir(root)
        args = {"draft_path": "综述.md", "draft_text": BODY,
                "deliverables": ["综述.md"], "evidence": [], "summary": "交稿"}
        out = R.ensure_visuals_for_delivery(
            args, contract(needs_figure=True),
            lambda k, d: evs.append((k, d)))
        truth(len(str(out["draft_text"])) > len(BODY),
              "交付前把修正后全文写回 draft_text（门量到的就是修好的）")
        truth("![" in (root / "综述.md").read_text(encoding="utf-8"),
              "落盘文件同步修好（_draft_text 优先读盘也成立）")
        truth(any(k == "visual_autofix" for k, _ in evs),
              "兜底如实发事件，不静默改稿")
        truth(all(k != "visual_autofix_error" for k, _ in evs), "零异常")
        plain = R.ensure_visuals_for_delivery(
            dict(args), contract(needs_figure=False), None)
        eq(plain["draft_text"], BODY, "非配图任务完全不碰（baseline）")
    finally:
        os.chdir(old_cwd)

# 承重自检：短路大纲反查，章节定位必须失守但仍不许编内容。
_orig_ch = R._chapter_from_outline
try:
    R._chapter_from_outline = lambda s: "999"
    with tempfile.TemporaryDirectory(prefix="rd_bear2_") as td:
        root = Path(td)
        _fixture(root)
        out, rp = R.ensure_visuals(BODY, root=root, outline_text=OUTLINE)
        eq((rp.get("ok"), out == BODY), (False, True),
           "章节定位失守 ⇒ 兜底不硬塞，原稿不动")
finally:
    R._chapter_from_outline = _orig_ch

# VISUAL_EMPTY 要接进过程简报
r_empty = R.build_readiness(trace=[], contract=contract(needs_figure=True),
                            step=55, max_steps=70, text=BODY,
                            root=Path("."))
truth("VISUAL_EMPTY" in [g["code"] for g in r_empty["gaps"]],
      "终稿阶段简报报出「0 图表」缺口（不再全绿放行）")

print("\n── 6. 接线：只接过程，不动交付门与 SYSTEM ──")
loop_src = Path(L.__file__).read_text(encoding="utf-8")
truth("readiness_after_write(" in loop_src, "主循环接了写文件后的简报")
truth('emit("readiness", ' in loop_src, "简报留了可复核的事件")
truth("name == \"write_file\" and call.ok" in loop_src,
      "只在写文件成功后附加（别的工具零影响）")
truth("readiness_milestone" in loop_src and "_milestone_every" in loop_src,
      "预算里程碑接线（一个文件没写也看得见剩余量）")
truth("step == 1 or step % _milestone_every == 0" in loop_src,
      "里程碑按步号驱动（第 1 步就给，不是等剩 30 步才开口）")
truth("step_limit_auto_extend" in loop_src, "长综述无人值守自动续步接线")
truth("AUTO_EXTEND_STEPS" in loop_src and "MAX_AUTO_EXTENDS" in loop_src,
      "自动续步有硬上限（绝不无限续）")
truth("_ensure_visuals_for_delivery(args, contract, emit)" in loop_src,
      "交付前图表落位兜底接在 deliver_task 之前（模型不调工具也能落位）")
truth('emit("visual_autofix"' in Path(R.__file__).read_text(encoding="utf-8"),
      "兜底如实留事件，不静默改稿")
truth("ensure_visuals_for_delivery" in loop_src
      and "CompletionClaim.from_args(args)" in loop_src,
      "兜底改完 args 才构造 claim（门量到的是修好的稿）")
eq((AUTO_EXTEND_STEPS, MAX_AUTO_EXTENDS), (30, 3), "上限常量可读回、非拍脑袋")
truth("WRAPUP" in loop_src and "SYSTEM" in loop_src,
      "既有 WRAPUP / SYSTEM 常量仍在（本轮不改提示词）")

print("\n── 7. 承重自检：把代码短路，判据必须当场翻红 ──")


def load_patched(new_src, tag):
    """以真的包内模块加载一份改坏了的源码（抄 `intervene_test` 的做法）。"""
    name = f"rongke._readiness_probe_{tag}"
    spec = importlib.util.spec_from_loader(name, loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "rongke"
    sys.modules[name] = mod
    exec(compile(new_src, name, "exec"), mod.__dict__)
    return mod


BASE_KW = dict(trace=[call("kb_read")], contract=contract(),
               step=12, max_steps=70, text=HALF)


def has_fig(mod):
    return "FIGURE_AUDIT" in [g["code"] for g in mod.build_readiness(**BASE_KW)["gaps"]]


def has_deferred(mod):
    return any(g["code"] == "REFS_MIN"
               for g in mod.build_readiness(**BASE_KW)["deferred"])


_p1 = src.replace("if needs_figure and not audited:", "if False:  # 承重自检短路")
truth(_p1 != src, "承重自检①锚点命中（图面缺口分支）")
_m1 = load_patched(_p1, "nofig")
eq((has_fig(R), has_fig(_m1)), (True, False),
   "短路图面缺口 ⇒ 正控从绿翻红（判据量的是这一行，不是别处）")

_p2 = src.replace("full_check = bool(mature or urgent)",
                  "full_check = True  # 承重自检短路")
truth(_p2 != src, "承重自检②锚点命中（成熟度分诊）")
_m2 = load_patched(_p2, "nofilter")
eq((has_deferred(R), has_deferred(_m2)), (True, False),
   "短路分诊 ⇒ deferred 从有到无（分诊判据真在承重）")

# ── 自动续步提示（2026-11-26）──
rd_ext = R.build_readiness(trace=[call("write_file")], contract=contract(),
                           step=65, max_steps=70, text=HALF, auto_extend_left=2)
truth("自动续步 2 次" in rd_ext["text"], "auto_extend_left=2 时简报明确告知可自动续步次数")
eq(rd_ext["budget"]["auto_extend_left"], 2, "budget 记录 auto_extend_left=2")
rd_no_ext = R.build_readiness(trace=[call("write_file")], contract=contract(),
                              step=65, max_steps=70, text=HALF)
truth("停止开新的检索/读取，先把上面几项补齐再交付" in rd_no_ext["text"],
      "auto_extend_left=0 时保持原有步数紧提示")
eq(rd_no_ext["budget"]["auto_extend_left"], 0, "budget 默认 auto_extend_left=0")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 交付就绪度判据全部通过")
