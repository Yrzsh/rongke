# -*- coding: utf-8 -*-
"""图表编排台判据 —— 2026-11-10：把「图/表进正文」变成可量、可回退的能力。

两个方向都量：
  · 正控：附录式图表（D2 稿同型）必须被判 `VISUAL_APPENDIX`；插进正文后
    题注、编号、正文呼应、文件都读回得到；
  · 负控：半截稿不轰炸、同号双题注不误判编号不连续、越界/空输入/不存在
    章节一律 `ok=False` 且**原稿一字不动**；
  · 纯只读：不 import gate、不接门、不改 SYSTEM；常驻但不进预设；
  · 承重自检：短路标题前缀识别 / 幂等判断，对应判据必须当场翻红。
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
from rongke import readiness as R                            # noqa: E402
from rongke.caps import (always_on_capabilities, always_on_tool_names,  # noqa: E402
                         ensure_external_loaded, load_capability_preset,
                         reset_external_loader)
from rongke.tools import ToolRegistry                        # noqa: E402

# ★ 不要 `from rongke.caps_ext import visual_desk`：那会让 `@register` 跑第二次，
#   抛「能力名重复注册」并把 baseline 判成 broken —— 夹具自造的假红灯。
#   走产品唯一加载入口，再从注册表取回它加载好的那个模块对象。
ensure_external_loaded()
_cls = C._REGISTRY["@external/visual-desk"]
V = sys.modules[_cls.__module__]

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


# D2 稿同型：图表被写成二级标题、全排在参考文献之后，正文零呼应。
APPENDIX_TEXT = (
    "# 中国被毛孢育种进展\n\n"
    "## 1 引言\n正文第一段，没有图表引用。\n\n"
    "## 2 方法\n正文第二段，讲酶系组合。\n\n"
    "## 3 结果\n正文第三段。\n\n"
    "## 9 问题与展望\n展望正文。\n\n"
    "## 参考文献\n[1] 张三. 甲[J]. 刊, 2020.\n\n"
    "## 图 1\n![图1](figure.png)\n\n"
    "**图 1 两条路线的性状提升幅度。** 每个点代表一项已发表研究。\n\n"
    "## 表 1 关键参数对照\n| 环节 | 数值 |\n|---|---|\n| 酶系 | 4.3 |\n"
)

print("── 1. 常驻能力：必须加载，但不进预设 / 不改 SYSTEM ──")
truth("@external/visual-desk" in always_on_capabilities(),
      "常驻能力被自动发现")
truth("visual_plan" in always_on_tool_names()
      and "visual_place" in always_on_tool_names(),
      "两个工具进常驻名单（单源，不散落在判据里）")
reg = ToolRegistry()
caps = load_capability_preset("baseline", ctx={"registry": reg})
eq(caps.healthy, True, "挂了新常驻能力后 baseline 仍 healthy")
eq(len(caps.report.results), 9, "baseline rows 不变（常驻不进预设报告）")
truth(reg.get("visual_plan") is not None and reg.get("visual_place") is not None,
      "两个工具真注册进 ToolRegistry")

with tempfile.TemporaryDirectory(prefix="vdesk_empty_") as td:
    _orig = C.external_cap_dirs
    try:
        C.external_cap_dirs = lambda: [pathlib.Path(td)]
        reset_external_loader()
        eq("@external/visual-desk" in always_on_capabilities(), False,
           "删掉 .py ⇒ 常驻能力自动退回（不报错）")
    finally:
        C.external_cap_dirs = _orig
        reset_external_loader()
truth("@external/visual-desk" in always_on_capabilities(),
      "恢复目录后常驻能力回来（测试不污染后续）")

hits = [p.name for p in (ROOT / "rongke" / "presets").glob("*.json")
        if "visual-desk" in p.read_text(encoding="utf-8")]
eq(hits, [], "任何预设 JSON 都不点名（用户裁决：不放进预设）")
js = (ROOT / "rongke" / "web" / "static" / "workspace.js").read_text(encoding="utf-8")
eq("visual-desk" in js, False, "前端没有预设映射/胶囊")
truth('visual_plan: ' in js and 'visual_place: ' in js,
      "常驻工具在界面上说中文（只补工具名，不改稿件台本体）")

vsrc = pathlib.Path(V.__file__).read_text(encoding="utf-8")
vt = ast.parse(vsrc)
imports = []
for n in ast.walk(vt):
    if isinstance(n, ast.ImportFrom) and n.module:
        imports.append(str(n.module))
    elif isinstance(n, ast.Import):
        imports += [a.name for a in n.names]
truth(not any("gate" in x.lower() for x in imports),
      "不 import gate（不加硬门，advisory 恒成立）")
names = {n.id for n in ast.walk(vt) if isinstance(n, ast.Name)}
truth("CompletionGate" not in names,
      "源码里没有 CompletionGate 的引用（docstring 里提它不算）")
truth('"advisory": True' in vsrc, "scan_visuals 明确 advisory（只给信息）")
truth('ALWAYS_ON = True' in vsrc, "模块级常驻标记")

print("\n── 2. scan_visuals：正控（D2 同型必须打红）──")
with tempfile.TemporaryDirectory(prefix="vdesk_scan_") as td:
    root = pathlib.Path(td)
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    r = V.scan_visuals(APPENDIX_TEXT, root)
    c = r["counts"]
    eq(r["ok"], False, "附录式图表判为不合格")
    eq((c["figures"], c["tables"]), (2, 1),
       "识别 `## 图 1` + `**图 1 …**` + `## 表 1`（标题前缀不能漏）")
    eq(c["chapters"], 4, "参考文献之后的附录标题不算章")
    eq(c["chapters_with_visual"], 0, "正文 4 章零图表覆盖")
    eq((c["appendix_figures"], c["appendix_tables"]), (2, 1),
       "三处题注全判为文末附录误置")
    codes = [g["code"] for g in r["gaps"]]
    eq(codes.count("VISUAL_APPENDIX"), 3, "三处 VISUAL_APPENDIX 硬缺口")
    truth("VISUAL_NUMBER" not in codes,
          "同号双题注不误判成编号不连续（去重用 set）")
    truth("VISUAL_DUPLICATE_CAPTION" in codes, "同号重复另报软提示")
    truth("VISUAL_MISSING_FILE" not in codes, "figure.png 在场 ⇒ 不报缺件")

    r2 = V.scan_visuals(APPENDIX_TEXT, root.parent / "完全不存在的目录")
    truth("VISUAL_MISSING_FILE" in [g["code"] for g in r2["gaps"]],
          "负控：图文件真不在 ⇒ 报 VISUAL_MISSING_FILE")

    # F 场实证：稿件 0 图 0 表时曾判 ok=True / gaps=[] 全绿放行。
    r3 = V.scan_visuals("## 1 引言\n正文里一张图也没有。\n", root,
                        expect_visual=True)
    truth("VISUAL_EMPTY" in [g["code"] for g in r3["gaps"]],
          "正控：契约要图 + 0 图表 ⇒ 硬缺口（「没有」不等于「没问题」）")
    eq(r3["ok"], False, "VISUAL_EMPTY 让 ok 说实话")
    r4 = V.scan_visuals("## 1 引言\n正文里一张图也没有。\n", root)
    truth("VISUAL_EMPTY" not in [g["code"] for g in r4["gaps"]],
          "负控：没声明要图 ⇒ 不误伤纯文字稿")

print("\n── 3. place_visual：原子动作 + 写后读回 ──")
with tempfile.TemporaryDirectory(prefix="vdesk_place_") as td:
    root = pathlib.Path(td)
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    new, rep = V.place_visual(
        APPENDIX_TEXT, chapter="2", kind="table",
        caption="不同酶系组合的原生质体产量",
        claim="酶系配比直接决定原生质体产量，见表 2。",
        data="| 酶系 | 产量 |\n|---|---|\n| Driselase | 4.3 |", root=root)
    eq(rep["ok"], True, "插表成功")
    eq(rep["number"], 2, "自动编号接在已有表 1 之后（模型不用记编号）")
    eq(rep["claim_auto"], False, "模型给了 claim 就不自动生成套话")
    back = V.scan_visuals(new, root)
    eq(back["counts"]["chapters_with_visual"], 1, "第 2 章真的有图表了")
    truth(any(e["n"] == 2 and not e["in_appendix"] for e in back["tables"]),
          "新题注落在正文，不在参考文献之后")
    truth(2 in V._xref_numbers(new, "表"), "正文交叉引用真写进去了")

    new2, rep2 = V.place_visual(
        new, chapter="2", kind="table", caption="不同酶系组合的原生质体产量",
        data="| 酶系 | 产量 |\n|---|---|\n| Driselase | 4.3 |", root=root)
    eq((rep2["ok"], rep2.get("reused"), rep2.get("changed")),
       (True, True, False), "幂等：同图注不重复插")
    eq(new2, new, "幂等复插全文一字不动")

    new3, rep3 = V.place_visual(
        new, chapter="3", kind="figure", caption="再生率随酶解时间变化",
        data='[{"label":"0.5h","value":82.1},{"label":"1.0h","value":61.4},'
             '{"label":"2.0h","value":33.7}]', root=root)
    eq(rep3["ok"], True, "预览级 SVG 图生成并落位成功")
    eq(rep3["claim_auto"], True, "没给 claim ⇒ 明确标出是自动占位句")
    eq(rep3["scope"], "preview", "明确标注预览级，不冒充投稿级")
    svg = root / str(rep3.get("made_file") or "")
    truth(svg.is_file(), "SVG 真落盘")
    if svg.is_file():
        from rongke.svgplot import inspect_svg
        chk = inspect_svg(svg)
        truth(all(v for k, v in chk.items() if k != "file_exists"),
              "svgplot 写后自检全过（中文/坐标/结构，无豆腐块假成功）")
    rr = V.scan_visuals(new3, root)
    truth("VISUAL_MISSING_FILE" not in [g["code"] for g in rr["gaps"]],
          "新图链接指向的文件在盘上")

    # 负控：任何失败都不许改原稿一个字。
    for tag, kw in [
        ("空 caption", dict(chapter="2", kind="table", caption="", data="|a|b|")),
        ("空 data", dict(chapter="2", kind="table", caption="X", data="")),
        ("不存在章节", dict(chapter="99", kind="table", caption="X", data="|a|b|")),
        ("路径越界", dict(chapter="2", kind="figure", caption="X",
                          file="../evil.svg")),
    ]:
        out, rp = V.place_visual(APPENDIX_TEXT, root=root, **kw)
        eq((rp["ok"], out == APPENDIX_TEXT), (False, True),
           f"负控：{tag} ⇒ ok=False 且原稿一字不动")

print("\n── 4. 接进过程简报：终稿报缺口，半截稿不轰炸 ──")
from types import SimpleNamespace as NS                       # noqa: E402

c = NS(needs_figure=True, needs_writing=True, target_chars=None,
       _is_review_like=True, _is_long_review=True, acceptance=["体例"])
tr = [NS(name="audit_figure", ok=True, args={}, result="{}")]
truth(bool(R._deps()["visual"]), "readiness 软引用拿到 scan_visuals（不许静默降级）")
eq(list(R._deps().get("errors") or []), [], "可选数据源零缺失")
r_full = R.build_readiness(trace=tr, contract=c, step=55, max_steps=70,
                           text=APPENDIX_TEXT)
codes = [g["code"] for g in r_full["gaps"]]
truth("VISUAL_APPENDIX" in codes, "终稿形态：简报报出附录误置缺口")
truth("visual_place" in "".join(g["action"] for g in r_full["gaps"]),
      "缺口的 action 指明该调哪个工具（不是只念问题）")
truth(any("图表覆盖" in l for l in r_full["text"].splitlines()),
      "简报给出逐章覆盖数字")
r_half = R.build_readiness(trace=tr, contract=c, step=12, max_steps=70,
                           text="## 引言\n半截稿。\n")
truth("VISUAL_APPENDIX" not in [g["code"] for g in r_half["gaps"]],
      "半截稿不把终稿判据当缺口（不训练模型无视反馈）")
truth(not any("图表覆盖" in l for l in r_half["text"].splitlines()),
      "0 章时不输出「0/0 章」噪声")
truth("visual" in (r_full["metrics"] or {}), "结构化指标带 visual 计数")

print("\n── 5. 工具真调（不是只测纯函数）──")
with tempfile.TemporaryDirectory(prefix="vdesk_tool_") as td:
    root = pathlib.Path(td)
    (root / "综述.md").write_text(APPENDIX_TEXT, encoding="utf-8")
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    old = os.getcwd()
    try:
        os.chdir(root)
        reg2 = ToolRegistry()
        load_capability_preset("baseline", ctx={"registry": reg2})
        p = json.loads(str(reg2.call("visual_plan", {"path": "综述.md"}).result))
        eq(p["ok"], True, "visual_plan 真调通")
        eq(p["counts"]["chapters_with_visual"], 0, "plan 如实报 0 章覆盖")
        truth(any(g["code"] == "VISUAL_APPENDIX" for g in p["gaps"]),
              "plan 指出附录误置")
        q = json.loads(str(reg2.call("visual_place", {
            "chapter": "2", "kind": "table",
            "caption": "不同酶系组合的原生质体产量",
            "data": "| 酶系 | 产量 |\n|---|---|\n| Driselase | 4.3 |",
            "path": "综述.md"}).result))
        eq(q["ok"], True, "visual_place 真调通并落盘")
        eq(q["readback_equal"], True, "工具层写后读回一致")
        disk = (root / "综述.md").read_text(encoding="utf-8")
        truth("表 2　不同酶系组合" in disk, "盘上真有题注（不是只回包说成功）")
        truth(disk.find("表 2　") < disk.find("## 参考文献"),
              "题注确实在参考文献之前（插进正文，不是附录）")
    finally:
        os.chdir(old)

print("\n── 6. 承重自检：短路代码，判据必须当场翻红 ──")
_orig_re = V._RE_CAPTION
try:
    V._RE_CAPTION = re.compile(
        r"^[ \t]{0,3}(?:\*\*)?(图|表)[ \t]*(\d+)[ \t]*[　\s:：、.．]", re.M)
    r = V.scan_visuals(APPENDIX_TEXT)
    eq(r["counts"]["tables"], 0,
       "短路「标题前缀识别」⇒ 附录表当场漏检（判据在承重）")
finally:
    V._RE_CAPTION = _orig_re
eq(V.scan_visuals(APPENDIX_TEXT)["counts"]["tables"], 1,
   "恢复后同型负控回到绿")

_orig_cap = V._caption_entries
try:
    V._caption_entries = lambda t, k: []
    with tempfile.TemporaryDirectory(prefix="vdesk_bear_") as td:
        root = pathlib.Path(td)
        (root / "figure.png").write_bytes(b"\x89PNG\r\n")
        one, _ = V.place_visual(APPENDIX_TEXT, chapter="2", kind="table",
                                caption="X 表", data="|a|b|", root=root)
        _, rp = V.place_visual(one, chapter="2", kind="table",
                               caption="X 表", data="|a|b|", root=root)
    eq(rp.get("reused"), None,
       "短路幂等所依赖的题注清单 ⇒ reused 当场失守")
finally:
    V._caption_entries = _orig_cap

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 图表编排台判据全部通过")
