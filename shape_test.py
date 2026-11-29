# -*- coding: utf-8 -*-
"""本场结构单源（RunShape）判据 —— 2026-11-09 根因收敛。

两个方向都量：
  · 正控：长综述 ⇒ 步数抬到 70、默认路径自动挂 paper-writing；
  · 负控：显式参数优先、非长综述/问答一字不变、baseline 不路由；
  · 读回：root=None 不再假装「没有正文落盘」；成功/失败答复同一份清单；
  · 假红负控：7 章全绑文献 + 2 个附录节的大纲必须一次过门；
  · 真红正控：真的有章节没绑文献，门仍要打回（不许为了消假红把门拆了）。
"""
from __future__ import annotations

import inspect
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from rongke import loop as L
from rongke.gate import CompletionGate
from rongke.shape import (AUTO_PRESET_WRITING, LONG_REVIEW_STEPS,
                          chapter_head_line, is_chapter_head, prose_files,
                          resolve_shape)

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


def truth(got, label):
    if got:
        ok(label)
    else:
        bad(label)


def contract(**kw) -> SimpleNamespace:
    base = dict(needs_writing=True, answer_only=False,
                _is_review_like=True, _is_long_review=True,
                stages=["outline", "figure", "draft"], target_chars=None)
    base.update(kw)
    return SimpleNamespace(**base)


# ── [1] 章节分母：只认编号章，附录节不进分母 ──
for h in ("## 第 1 章 引言", "## 第 12 章 问题与展望（预算 900 字）",
          "## 1 引言", "## 1.2 方法", "一、绪论", "## 3 诱变育种：从紫外到复合诱变"):
    truth(is_chapter_head(h), f"章节正控：{h[:24]}")
for h in ("# 大纲：中国被毛孢育种进展（冻结稿）", "## 参考文献",
          "## 参考文献总数核算", "## 元数据与 DOI 处理规则（写作时执行）",
          "## 术语账本", "## 写作说明", "## 图表清单", ""):
    eq(is_chapter_head(h), False, f"附录负控：{h[:24] or '(空行)'}")

# ── [2] 形状决策：长综述 / 显式优先 / 非长综述等价 ──
s = resolve_shape(contract())
eq(s.kind, "long_review", "长综述形状被识别")
eq(s.max_steps, LONG_REVIEW_STEPS, f"长综述步数抬到 {LONG_REVIEW_STEPS}")
eq(s.routed, True, "默认路径自动路由")
eq(s.preset, AUTO_PRESET_WRITING, "自动挂载 paper-writing")
truth("长综述" in "".join(s.reasons), "理由可复核（不是静默改行为）")

s2 = resolve_shape(contract(), explicit_preset="strict-v2")
eq(s2.routed, False, "用户点了胶囊 ⇒ 不自动路由")
eq(s2.preset, "strict-v2", "显式 preset 不被覆盖")
s3 = resolve_shape(contract(), explicit_max_steps=9)
eq(s3.max_steps, 9, "用户填了 max_steps ⇒ 形状预算不覆盖")
eq(s3.routed, True, "显式步数不影响形状路由")
s4 = resolve_shape(contract(), auto_route=False)
eq(s4.routed, False, "关掉自动路由 ⇒ 不切尺子")
eq(s4.preset, "", "关掉自动路由 ⇒ preset 为空")
eq(s4.max_steps, LONG_REVIEW_STEPS, "关掉自动路由仍给足步数（两件事分开）")

for label, c in (
        ("问答", contract(answer_only=True)),
        ("非写作", contract(needs_writing=False)),
        ("短综述", contract(_is_long_review=False)),
        ("非综述写作", contract(_is_review_like=False))):
    r = resolve_shape(c)
    eq(r.max_steps, 40, f"{label} ⇒ 步数不变（40）")
    eq(r.routed, False, f"{label} ⇒ 不路由")
    eq(r.preset, "", f"{label} ⇒ 不挂预设")

# 纯函数：同一输入两次结果一致，且不改契约
c = contract()
a = resolve_shape(c)
b = resolve_shape(c)
eq(a, b, "resolve_shape 是纯函数（同输入同结果）")
eq(c.stages, ["outline", "figure", "draft"], "不修改传入契约")

# ── [3] 工作区读回单源：root=None 不再返回空 ──
_orig = Path.cwd()
with tempfile.TemporaryDirectory() as td:
    os.chdir(td)
    try:
        Path("综述.md").write_text("# 中国被毛孢育种进展\n\n真实正文锚点 ABC123。",
                                  encoding="utf-8")
        Path("outline.md").write_text("## 第 1 章 引言\nkb1632d076\n",
                                     encoding="utf-8")
        Path("figure.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        files = [n for n, _ in prose_files(None)]
        truth("综述.md" in files, "root=None 兜底读到工作区主稿")
        truth("outline.md" in files, "root=None 兜底读到工作区大纲")
        eq("figure.png" in files, False, "正文清单不含图片（口径未变）")
        eq(L._prose_files(None), prose_files(None), "loop 委托给同一个读回单源")
        eq(L.Rongke._written_files(Path(td)), [n for n, _ in prose_files(Path(td))],
           "成功答复与失败答复读同一份清单")
        fin = L.interrupted_final("达到最大步数 40", 40)
        truth("综述.md" in fin, "未完成答复如实列出已产出主稿")
        truth("真实正文锚点" in fin, "未完成答复带出已落盘正文")
        truth("本轮未完成" in fin, "读回不等于改判成功（仍明说未完成）")
        eq("（本轮没有正文落盘）" in fin, False, "不再谎称『没有正文落盘』")
    finally:
        os.chdir(_orig)

# ── [4] 大纲门：附录节不进分母（假红负控），真空章仍打回（真红正控）──
GATE = CompletionGate.__new__(CompletionGate)   # 只用类属性，无需 registry
GOOD = ["# 《中国被毛孢育种进展》大纲与章-文献映射（冻结稿）", ""]
for i in range(1, 8):
    GOOD += [f"## 第 {i} 章 章节标题 {i}",
             f"要引 doc_id：kb1632d076、kb2628fbcf、kb{i:06d}abc", ""]
GOOD += ["## 参考文献总数核算", "共 52 条，全部来自本地库。", "",
         "## 元数据与 DOI 处理规则", "查不到就留空，不要推测补齐。", ""]
BAD = list(GOOD)
BAD[3] = "本章暂无可引用条目，稍后再补。"     # 第 1 章的 doc_id 清单被抹掉

with tempfile.TemporaryDirectory() as td:
    os.chdir(td)
    try:
        Path("outline.md").write_text("\n".join(GOOD), encoding="utf-8")
        good_ok, note, info = GATE._check_outline()
        eq(good_ok, True, "7 章全绑文献 + 2 附录节 ⇒ 一次过门（原实现会假红）")
        eq(info.get("chapters_checked"), 7, "分母只数 7 个章节")
        truth(any("元数据" in str(x) for x in info.get("skipped_non_chapter") or []),
              "附录节被显式记为『已跳过』，可复核")
        Path("outline.md").write_text("\n".join(BAD), encoding="utf-8")
        bad_ok, bad_note, _ = GATE._check_outline()
        eq(bad_ok, False, "真有章节没绑文献 ⇒ 门仍然打回（没被改软）")
        truth("没有绑定任何文献" in bad_note, "打回理由仍指向真实缺口")
    finally:
        os.chdir(_orig)

# ── [5] 源码级：单源接线没被改丢 ──
loop_src = Path(L.__file__).read_text(encoding="utf-8")
truth("resolve_shape(" in loop_src, "形状决策接进主循环")
truth(loop_src.find("TaskContract.draft") < loop_src.find("_shape = resolve_shape("),
      "形状决策在契约起草之后（时序正确）")
truth("_shape_cleanup_tools" in loop_src, "run() 暴露撤销清单供路由回填")
truth("_route_box.append(_t)" in loop_src, "路由新注册的工具被回填撤销清单")
truth("not resumed" in loop_src, "续跑不重新路由（不换尺子）")
truth("from .shape import chapter_head_line, is_chapter_head" in
      Path("rongke/gate.py").read_text(encoding="utf-8"),
      "大纲门消费同一个章节单源")

# ── [6] 撤销清单必须是同一个 list 对象（11-09 C 场工具泄漏的常驻判据）──
# 症状：形状路由在 `_loop` 里注册的两个工具跑完不撤销，`/api/tools` 从
# 67 变 69 且回不去。根因：`run()` 里 `cleanup_tools = [...]` 重新绑定，
# finally 遍历的是新表，`_loop` 追加进旧表。改 extend 保住同一对象。
run_src = inspect.getsource(L.Rongke.run)
truth("cleanup_tools.extend(" in run_src,
      "预设工具清单用 extend，不重新绑定（撤销清单是同一个对象）")
eq("cleanup_tools = [t for t in" in run_src, False,
   "不再把撤销清单重新赋成新 list（否则形状路由追加的工具漏撤）")
truth("for _t in cleanup_tools:" in run_src, "finally 遍历的仍是同一张清单")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 本场结构单源判据全部通过")
