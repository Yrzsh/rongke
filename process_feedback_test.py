# -*- coding: utf-8 -*-
"""过程反馈与判定面判据：一次读回「还差什么」、门读的是落盘全文。

两个方向都量：
  · 硬约束没达标 ⇒ gaps 真的列出来；干净稿 ⇒ 明说「全达标」且不列无关建议；
  · 全量指标一次给齐、量具回包含差异摘要；
  · 判定面优先落盘全文（解决 100 分只量半份稿），但 draft_text 是更新版时
    不量旧稿；路径坏而另一份可用时不硬拦（不加严）。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from rongke import caps
from rongke.gate import CompletionClaim, CompletionGate
from rongke.process_feedback import TITLE, build_feedback
from rongke.tools import ToolRegistry

_fail = 0


def ok(m):
    print(f"[PASS] {m}")


def bad(m):
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label):
    if got == want:
        ok(label)
    else:
        bad(f"{label}：得到 {got!r}，期望 {want!r}")


CLEAN = ("本研究在已有记录范围内整理数据。三株再生菌株的生长速率存在差异，"
         "未出现超过高值亲本的菌株。相关结论仅描述本次可培养结果，"
         "不报告显著性，也不对差异来源作解释。后续需要补充重复实验。")


# ── [1] 干净稿：硬约束全达标，不列无关建议 ──
fb = build_feedback(CLEAN)
eq(fb["gaps"], [], "干净稿没有硬约束差异")
eq("硬约束全达标" in fb["text"], True, "明说可继续写（不反复量稿）")
eq(fb["needs_revision"], False, "needs_revision=False")
eq(len(fb["metrics"]) >= 30, True,
   f"全量指标一次给齐（实得 {len(fb['metrics'])} 项）")
eq(fb["chars"], fb["metrics"].get(fb["unit"]), "字数与单一量纲同源")
eq(bool(fb["human"]), True, "人话报告仍在（单源，没另算一遍）")

# ── [2] 负控：三类硬约束真的会列出来 ──
fb_len = build_feedback(CLEAN * 6, target_chars=20)
eq(any("字数" in g for g in fb_len["gaps"]), True, "超字数 ⇒ 列出字数差异")
eq(fb_len["needs_revision"], True, "超字数 ⇒ 需要改")

fb_ph = build_feedback(CLEAN + " TODO 待补 XX ")
eq(any("占位符" in g for g in fb_ph["gaps"]), True, "占位符 ⇒ 列出")

fb_cite = build_feedback("第一处见 [3]，第二处见 [1]。" + CLEAN)
eq(any("首现序" in g for g in fb_cite["gaps"]), True, "乱序引注 ⇒ 列出首现序")

# 启发式项不冒充硬约束
eq(all("建议" not in g for g in fb["gaps"]), True,
   "启发式建议没有混进 gaps")
eq(isinstance(fb["advisory"], list), True, "建议单独成列")

# ── [3] 量具回包：一次给齐差异摘要 + 全量指标 ──
reg = ToolRegistry()
caps.load_capability_preset("paper-writing", ctx={"registry": reg})
tool = reg.get("writing_metrics")
eq(tool is not None, True, "paper-writing 仍挂上 writing_metrics")
if tool is not None:
    raw = reg.call("writing_metrics", {"text": CLEAN * 6, "target_chars": 20})
    out = raw if isinstance(raw, str) else getattr(raw, "result", str(raw))
    eq(TITLE in out, True, "量具回包含「还差什么」差异摘要")
    eq("字数" in out, True, "量具回包列出未达标的字数")
    eq("全量指标" in out, True, "量具回包含全量指标")
    eq("cliche_hits=" in out, True, "全量指标里有预设没点名的项")

# ── [4] ★ 判定面：优先落盘全文 ──
BODY = CLEAN
FULL = BODY + "\n\n参考文献\n[1] 甲. 某刊, 2020.\n[2] 乙. 某刊, 2021.\n"
g = CompletionGate(ToolRegistry())
old_cwd = os.getcwd()
with tempfile.TemporaryDirectory() as td:
    os.chdir(td)
    try:
        Path("draft.md").write_text(FULL, encoding="utf-8")

        c1 = CompletionClaim(draft_text=BODY, draft_path="draft.md")
        t1, e1 = g._draft_text(c1)
        eq(e1, "", "正文+文件都存在 ⇒ 不报错")
        eq(t1, FULL, "读到落盘全文（含 8 条文献表那类附表）")
        eq(g.last_draft_source, "draft_path", "来源记为 draft_path（可读回）")
        eq("参考文献" in t1, True, "文献表真的进了判定面（Q6）")

        c2 = CompletionClaim(draft_text="这是改后的全新版本，不在旧文件里。",
                             draft_path="draft.md")
        t2, _ = g._draft_text(c2)
        eq(t2.startswith("这是改后的全新版本"), True,
           "draft_text 是更新版 ⇒ 不量旧稿")
        eq(g.last_draft_source, "draft_text", "来源记为 draft_text")

        t3, _ = g._draft_text(CompletionClaim(draft_text=BODY))
        eq(t3, BODY, "只有 draft_text ⇒ 照旧用它")

        t4, _ = g._draft_text(CompletionClaim(draft_path="draft.md"))
        eq(t4, FULL, "只有文件 ⇒ 照旧读文件")

        _, err = g._draft_text(CompletionClaim())
        eq(bool(err), True, "两份都没有 ⇒ 照旧报错")

        t5, e5 = g._draft_text(CompletionClaim(draft_text=BODY,
                                                draft_path="no_such.md"))
        eq(e5, "", "路径坏但正文可用 ⇒ 不硬拦（不加严）")
        eq(t5, BODY, "路径坏 ⇒ 回退到 draft_text")
    finally:
        os.chdir(old_cwd)

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 过程反馈与判定面判据全部通过")
