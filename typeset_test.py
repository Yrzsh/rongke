# -*- coding: utf-8 -*-
"""格式排版台 + 论文生态总线判据（2026-11-11）。

两个方向都量：
  · 正控：AI 只声明 blocks / 给现成 .md ⇒ 工具算版式，HTML/docx/tex 逐块读回；
  · 负控：非法规格、坏图、后端缺席、判据拿不到、选错正文 —— 一律如实说出口；
  · 纪律：常驻、不进预设、不改 SYSTEM、不加门、删 .py 自动退回；
  · 承重自检：短路片段读回 / 短路判据注入 / 短路源稿优先级，判据必须翻红。
"""
from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import rongke.caps as C                                       # noqa: E402
from rongke import typeset as T                              # noqa: E402
from rongke.caps import (always_on_capabilities, always_on_tool_names,  # noqa: E402
                         ensure_external_loaded, load_capability_preset,
                         reset_external_loader)
from rongke.tools import ToolRegistry                        # noqa: E402

ensure_external_loaded()
_cls = C._REGISTRY["@external/typeset-desk"]
V = sys.modules[_cls.__module__]
_cls2 = C._REGISTRY["@external/paper-desk"]
P = sys.modules[_cls2.__module__]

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


MD = """# 排版范式

摘要：AI 声明规格，工具算版式。
关键词：科研 agent；读回

## 1 引言

现有 agent 只生成文本，排版由人来做〔1〕。

![图 1](figure.png)

图 1　两种范式对照

| 范式 | 排版权 |
|---|---|
| 生成文本 | 人 |
| 声明规格 | 工具 |

## 2 方法

如图 1 所示，几何单源保证形态不发生。

## 参考文献

[1] 张三. 结构化排版[J]. 刊, 2020.
"""

print("── 1. 引擎：AI 声明规格，工具算版式 ──")
sp = T.parse_markdown(MD)
roles = {b["role"] for b in sp["blocks"]}
truth(all(r in roles for r in ("title", "abstract", "keywords", "heading",
                               "paragraph", "figure", "caption", "table",
                               "ref_entry")), "现成 .md 确定性拆出 9 类块")
truth(any(b["role"] == "ref_entry" and b.get("n") == 1 for b in sp["blocks"]),
      "参考文献编号被解析出来（不是靠正则现猜）")
truth("排版由人来做" in "".join(b["text"] for b in sp["blocks"]),
      "★ 拆块不改一个字（体例问题交给 manuscript_fix）")

for label, raw in [
    ("坏 role", {"blocks": [{"role": "hologram", "text": "x"}]}),
    ("坏体例", {"style": "nature", "blocks": [{"role": "paragraph", "text": "x"}]}),
    ("重 id", {"blocks": [{"id": "a", "role": "paragraph", "text": "x"},
                          {"id": "a", "role": "paragraph", "text": "y"}]}),
    ("空 blocks", {"blocks": []}),
    ("figure 空", {"blocks": [{"role": "figure"}]}),
]:
    try:
        T.validate(raw)
        bad(f"负控：{label} 必须抛 TypesetError")
    except T.TypesetError as e:
        truth(bool(str(e)), f"负控：{label} ⇒ 说清为什么：{str(e)[:36]}")

for style in T.STYLES:
    s2 = T.validate({"style": style, "blocks": sp["blocks"]})
    with tempfile.TemporaryDirectory(prefix="ts_style_") as td:
        r = T.render(s2, pathlib.Path(td) / "排版台.html")
        truth(r["ok"] and not [k for k, v in r["checks"].items() if not v],
              f"{style} 打印级 HTML 结构自检全绿")
        h = pathlib.Path(r["html"]).read_text(encoding="utf-8")
        truth("@page" in h and "@media print" in h
              and "pt;" in h and "<script" not in h,
              f"{style} 真 @page / @media print / pt 字号 / 自包含")
eq(len(T.STYLES), 3, "三种体例共用唯一单源 STYLES")

with tempfile.TemporaryDirectory(prefix="ts_export_") as td:
    root = pathlib.Path(td)
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")  # 故意坏图
    rr = T.render(sp, root / "排版台.html")
    tx = T.export_tex(sp, root / "论文.tex")
    dx = T.export_docx(sp, root / "论文.docx")
    eq(rr["ok"] and tx["ok"] and dx["ok"], True,
       "HTML / tex / docx 三条导出路都写后读回通过")
    eq(tx["readback_missing"] + dx["readback_missing"], [], "逐块文字零缺失")
    truth(bool(dx.get("warnings")), "★ 坏图不让整份 docx 崩，降级并说出口")
    truth("图片不可读" in "".join(dx["warnings"]), "降级原因可读")

print("\n── 1b. 质量门：把「好不好 / 规不规范」变成可判定的事实 ──")
sp2 = T.parse_markdown(MD)
heads = [b for b in sp2["blocks"] if b["role"] == "heading"]
eq(heads[0]["level"], 1,
   "★ Markdown 的 ## 映射到章标题 h1（原来全篇落成 Heading2 / h2 字号）")
eq(heads[0].get("n_hint"), "1", "模型写的编号分离成 n_hint，信息不丢")
eq(heads[0]["text"], "引言", "标题文本剥离编号，编号交给工具统一算")
with tempfile.TemporaryDirectory(prefix="ts_quality_") as td:
    root = pathlib.Path(td)
    r = T.render(sp2, root / "a.html")
    eq(r["n_quality_checks"], 9, "新增 9 项质量判据")
    quality_keys = ("cjk_font_stack_declared", "heading_numbering_continuous",
                    "caption_position_by_style", "page_header_footer_declared",
                    "font_ladder_respected", "orphan_widow_protection",
                    "ref_hanging_indent", "accent_color_declared",
                    "design_single_source")
    for k in quality_keys:
        eq(r["checks"][k], True, f"质量门在场：{k}")
    h = (root / "a.html").read_text(encoding="utf-8")
    truth("1　引言" in h and "1　1 引言" not in h,
          "★ 工具编号与模型自写编号不叠床架屋")
    truth("@top-center" in h and "counter(page)" in h, "页眉与页码域声明在场")
    truth(T.FONT_STACK in h and "SimHei" in h,
          "★ 中文字体栈显式声明（豆腐块防线）")
    truth(any(b.get("number") == "1" for b in r["layout_data"]["blocks"]),
          "编号写进几何清单，可被判据量")
    truth("front" in h and "--accent:#B23A2E" in h,
          "封面题名区与朱砂强调色来自设计单源")

# 承重：每条门都要能被改成 false，不是装饰
stj = T.STYLES["journal-cn"]
ladder_ok = (f"font-size:{stj['fonts']['body']}pt;"
             f"font-size:{stj['fonts']['title']}pt;")
eq(T._font_ladder_ok(ladder_ok, stj), True, "阶梯上的字号 ⇒ 通过")
eq(T._font_ladder_ok(ladder_ok + "font-size:7pt;", stj), False,
   "★ 临时凑一个 7pt ⇒ 字号阶梯门翻红")
eq(T._numbering_ok([{"role": "heading", "level": 1, "number": "1"},
                    {"role": "heading", "level": 1, "number": "2"}]), True,
   "编号连续 ⇒ 通过")
eq(T._numbering_ok([{"role": "heading", "level": 1, "number": "1"},
                    {"role": "heading", "level": 1, "number": "3"}]), False,
   "★ 断号 1→3 ⇒ 编号门翻红")
good_cap = [{"role": "figure"}, {"role": "caption"}]
bad_cap = [{"role": "caption"}, {"role": "figure"}]
eq(T._caption_order_ok(good_cap, stj), True, "图题在下 ⇒ 通过")
eq(T._caption_order_ok(bad_cap, stj), False, "★ 图题跑到图前 ⇒ 题注门翻红")
eq([b["role"] for b in T.order_blocks(bad_cap, stj)], ["figure", "caption"],
   "工具按体例自动把题注归位（结构保证质量）")

_o_fs = T.FONT_STACK
try:
    T.FONT_STACK = "Arial"
    with tempfile.TemporaryDirectory(prefix="ts_font_") as td:
        r = T.render(sp2, pathlib.Path(td) / "a.html")
        eq(r["checks"]["cjk_font_stack_declared"], False,
           "★ 短路成单 Arial ⇒ 中文字体栈门翻红")
        eq(r["ok"], False, "质量门不通过 ⇒ 整份排版不算成功")
finally:
    T.FONT_STACK = _o_fs

_o_east = dict(T.DESIGN["cjk"])
try:
    T.DESIGN["cjk"]["body"] = "Arial"
    T.DESIGN["cjk"]["head"] = "Arial"
    T.DESIGN["cjk"]["caption"] = "Arial"
    with tempfile.TemporaryDirectory(prefix="ts_east_") as td:
        dx = T.export_docx(sp2, pathlib.Path(td) / "a.docx")
        eq(dx["checks"]["cjk_east_asia_font_declared"], False,
           "★ docx 只写 Latin eastAsia ⇒ 中文门翻红")
finally:
    T.DESIGN["cjk"] = _o_east

print("\n── 2. 质量结论：复用已有判据，不改 ok/scope/checks ──")
with tempfile.TemporaryDirectory(prefix="ts_q_") as td:
    root = pathlib.Path(td)
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    q = T.audit_quality(MD, root)
    truth(set(q["gates"]) >= {"writing_lint", "manuscript_format",
                              "visual_placement"},
          "三套已有判据都汇总进来（不另写第二套）")
    eq(q["advisory"], True, "只给信息、不加门")
    truth("audit_scope" in T.render(sp, root / "a.html")
          and "未跑 PDF" in T.render(sp, root / "a.html")["audit_scope"],
          "★ 明说未跑 PDF 渲染实测，不冒充投稿合格证")
    nxt = T.format_next({"fix_before_delivery": ["visual_placement"],
                         "not_auditable": []},
                        {"audit_scope": rr["audit_scope"]})
    truth("改 spec 重排" in nxt and "手改" in nxt,
          "next 给「改规格重排」的指引，不叫 AI 手改产物字节")

# 判据拿不到 ⇒ 审不了 ≠ 通过
_orig = T._caps_ext_func
try:
    T._caps_ext_func = lambda *a, **k: None
    q2 = T.audit_quality(MD, None)
    truth("manuscript_format" in q2["not_auditable"]
          and "visual_placement" in q2["not_auditable"],
          "★ 短路判据注入 ⇒ 进 not_auditable（不是恒真 PASS）")
finally:
    T._caps_ext_func = _orig

print("\n── 3. 常驻装载：不进预设 / 不改 SYSTEM / 删 .py 退回 ──")
truth("@external/typeset-desk" in always_on_capabilities()
      and "@external/paper-desk" in always_on_capabilities(),
      "两个新常驻能力被自动发现")
eq(set(V.TypesetDesk.ESSENTIAL_TOOLS),
   {n for n in always_on_tool_names() if n in ("typeset", "typeset_export")},
   "ESSENTIAL_TOOLS 与真注册名单一致（单源）")
eq({n for n in always_on_tool_names() if n == "paper_status"},
   set(P.PaperDesk.ESSENTIAL_TOOLS), "论文台工具同样单源")
reg = ToolRegistry()
caps = load_capability_preset("baseline", ctx={"registry": reg})
eq(caps.healthy, True, "挂了新常驻能力后 baseline 仍 healthy")
eq(len(caps.report.results), 9, "baseline rows 不变")
eq(caps.registered_tools, [], "常驻工具不进撤销清单")
for n in ("typeset", "typeset_export", "paper_status"):
    truth(reg.get(n) is not None, f"工具已注册：{n}")

from rongke.contract import TaskContract                     # noqa: E402
from rongke.loop import SYSTEM, initial_messages             # noqa: E402
with tempfile.TemporaryDirectory(prefix="ts_sys_") as td:
    _c = TaskContract(raw_goal="x", needs_writing=False, acceptance=[],
                      deliverables=["x.md"], stages=[])
    eq(initial_messages(_c, topics_root=pathlib.Path(td), caps=caps)[0]["content"],
       SYSTEM, "SYSTEM 逐字节等价（常驻只落工具，不加段）")
eq([p.name for p in (ROOT / "rongke" / "presets").glob("*.json")
    if "typeset-desk" in p.read_text(encoding="utf-8")
    or "paper-desk" in p.read_text(encoding="utf-8")], [],
   "没有任何预设点名新能力（不加胶囊）")

print("\n── 4. 工具真调：AI 够得着排版与交付态 ──")
with tempfile.TemporaryDirectory(prefix="ts_tool_") as td:
    root = pathlib.Path(td)
    old = os.getcwd()
    try:
        os.chdir(root)
        (root / "draft.md").write_text(MD, encoding="utf-8")
        (root / "figure.png").write_bytes(b"\x89PNG\r\n")
        (root / "figure.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            '<text x="1" y="20" font-size="10">x</text></svg>', encoding="utf-8")
        r2 = ToolRegistry()
        load_capability_preset("baseline", ctx={"registry": r2})

        tpl = json.loads(str(r2.call("typeset", {}).result))
        eq(tpl.get("ok"), True, "零参数拿到体例与规格模板")
        truth(len(tpl["styles"]) == 3 and "template" in tpl,
              "模板含三档体例与可复制 blocks")

        built = json.loads(str(r2.call("typeset", {"path": "draft.md"}).result))
        eq(built.get("ok"), True, f"typeset(.md) 真调通（{built.get('error')}）")
        eq(built.get("state_readback_equal"), True, "spec sidecar 写后读回一致")
        truth("quality" in built and "next" in built,
              "质量结论走 quality/next，不改 ok/scope/checks")
        # ★ 承重：判据必须吃带 Markdown 标记的原文，不能吃 blocks 拼出的纯文本
        #   （拼接丢了 `## 参考文献` ⇒ manuscript_format 凭空 MISSING_REFS 假红）。
        raw = (root / "draft.md").read_text(encoding="utf-8")
        eq(built.get("quality_source"), "markdown", "质量门读的是稿件原文")
        eq(built["quality"]["gates"], T.audit_quality(raw, root)["gates"],
           "★ 工具回包的门结论与直接对原文跑判据一致（喂错形式会翻红）")
        rb = T.reconstruct_markdown(
            json.loads((root / "排版台.json").read_text(encoding="utf-8")))
        _chk = T._caps_ext_func("manuscript_desk.py", "check")
        eq(any(i["code"] == "MISSING_REFS" for i in _chk(rb)["issues"]),
           False, "只有 spec 时逆向重建也保留 ## 参考文献，不假红")
        eq(built.get("scope"), "typeset", "scope 明写排版成品，不冒充预览/投稿 PDF")
        truth((root / "排版台.html").is_file(), "打印级 HTML 落盘")

        for fmt, key in (("docx", "docx"), ("tex", "tex")):
            ex = json.loads(str(r2.call("typeset_export", {"fmt": fmt}).result))
            eq(ex.get("ok"), True, f"typeset_export({fmt}) 真调通")
            eq(ex.get("readback_missing"), [], f"{fmt} 逐块读回零缺失")
        badfmt = json.loads(str(r2.call("typeset_export", {"fmt": "pdf"}).result))
        eq(badfmt.get("ok"), False, "负控：不认识的 fmt 如实拒")

        ps = json.loads(str(r2.call("paper_status", {}).result))
        eq(ps.get("ok"), True, "paper_status 真调通")
        eq(ps.get("readback_equal"), True, "论文台.json 写后读回一致")
        truth((root / "论文台.html").is_file(), "论文台.html 落盘")
        eq(ps["evidence"]["prose"], "draft.md",
           "★ 源稿选对：没把导出的 论文.tex/docx 当正文")
        truth(ps["summary"]["hard"] == 0, "合成稿没有必修项")
        truth(any(c["stage"] == "交付态" and c["present"] for c in ps["chain"]),
              "交付态环节有证据（不自指）")
        eq(ps.get("advisory"), True, "论文台只给信息，不加门")
        htmlp = (root / "论文台.html").read_text(encoding="utf-8")
        truth("质量尺子" in htmlp and "排版质量读回" in htmlp,
              "论文台把三套门 + 排版逐项 checks 摆上桌面")
        eq(ps["evidence"]["typeset_checks"].get("font_ladder_respected"), True,
           "论文台复用排版 sidecar 的读回，不另算一套")
        truth("chip ok" in htmlp, "逐项 checks 以可视化 chip 呈现")

        # 只读：paper_status 不碰正文
        before = (root / "draft.md").read_bytes()
        r2.call("paper_status", {})
        eq((root / "draft.md").read_bytes(), before, "论文台不碰正文一个字节")

        fence = json.loads(str(r2.call("paper_status",
                                       {"root": "../escape"}).result))
        eq(fence.get("ok"), False, "负控：root 越出工作区被拒")
    finally:
        os.chdir(old)

print("\n── 5. 承重自检：短路实现，判据当场翻红 ──")
# 真承重：伪造一段产物里根本没有的文字，写后读回必须翻红。
with tempfile.TemporaryDirectory(prefix="ts_bear2_") as td:
    import rongke.typeset as _TT
    _o = _TT._expected_fragments
    try:
        _TT._expected_fragments = lambda b: ["这段字根本不在产物里"] \
            if b["role"] == "paragraph" else _o(b)
        r = _TT.render(sp, pathlib.Path(td) / "a.html")
        eq(r["ok"], False, "★ 伪造不存在的文字 ⇒ 写后读回当场翻红")
        truth(any(g == "every_block_text_present"
                  for g in [k for k, v in r["checks"].items() if not v]),
              "翻红的正是逐块文字读回那一项")
    finally:
        _TT._expected_fragments = _o

# 源稿优先级的承重：短路成只按字符数，导出件会压过 .md
_o_pri = P.SOURCE_PRIORITY
try:
    P.SOURCE_PRIORITY = {".md": 3, ".txt": 0, ".rst": 0, ".tex": 0}
    with tempfile.TemporaryDirectory(prefix="ts_pri_") as td:
        root = pathlib.Path(td)
        (root / "draft.md").write_text(MD, encoding="utf-8")
        (root / "论文.tex").write_text("x" * 5000, encoding="utf-8")
        pf, name, ranked = P._prose(root)
        eq(name, "论文.tex", "短路源稿优先级 ⇒ 导出件被当成正文（判据在承重）")
finally:
    P.SOURCE_PRIORITY = _o_pri

src = (ROOT / "rongke" / "caps_ext" / "paper_desk.py").read_text(encoding="utf-8")
tree = ast.parse(src)
fn = next((n for n in ast.walk(tree)
           if isinstance(n, ast.FunctionDef) and n.name == "scan"), None)
truth(fn is not None, "找到 paper_desk.scan")
truth("advisory" in (ast.get_source_segment(src, fn) or ""),
      "scan 明写 advisory（不拦交付）")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 格式排版台与论文生态总线判据全部通过")
