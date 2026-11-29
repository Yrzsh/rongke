# -*- coding: utf-8 -*-
"""「全修好」这一轮的承重判据（2026-11-11 晚）。

上一轮真任务 R1~R5 暴露、但当时只给了 advisory 的四个缺口：
  ① 模型整篇 `write_file` 覆盖 ⇒ 图块与编号被冲掉，提醒它没用；
  ② `visual_renumber` 默认话术 0 次 ⇒ 调用时机不能只靠提示；
  ③ stall 三次重复就弹窗、无人值守白等 300 s；
  ④ 交付门不认登记层 ⇒ `success=true` 却可能静默带缺口。
外加两条验证/发行缺口：历史参考污染 A/B 对照、aideck 未进资产清单。

这里钉住：修法是**工具自己动手**（写后 / 交付前确定性整理），不是加门；
每段都有正负控与短路承重自检，不靠措辞断言。
"""
from __future__ import annotations

import ast
import pathlib
import sys
import tempfile
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import figure_guard as FG                       # noqa: E402
from rongke import figure_registry as FR                    # noqa: E402
from rongke import loop as L                                # noqa: E402
from rongke import tools as TT                              # noqa: E402

_fail = 0
PASS: list[str] = []


def ok(m):
    PASS.append(m)
    print(f"[PASS] {m}")


def bad(m):
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, m):
    (ok if got == want else bad)(f"{m}（实际 {got!r}）")


def truth(v, m):
    (ok if bool(v) else bad)(m)


def codes(rep):
    return {g["code"] for g in rep.get("gaps") or []}


def make_reg(root, n=3, with_body=True):
    """在工作区造 n 张图 + 一张表的登记（与 visual_place 的登记路径同形）。"""
    for i in range(n):
        name = f"figure_{i+1}.svg"
        (root / name).write_text("<svg/>", encoding="utf-8")
        FR.upsert(root, {
            "id": f"fig:f{i+1}", "kind": "figure",
            "caption": f"第{i+1}张图的题注", "chapter": f"{i+1} 章",
            "claim": f"第{i+1}章的论证句", "source": name, "tier": "preview"})
    body = "| 组 | 值 |\n|---|---|\n| A | 1 |" if with_body else ""
    FR.upsert(root, {"id": "tab:params", "kind": "table",
                     "caption": "对照组参数", "chapter": "1 章",
                     "claim": "参数对照", "source": "(inline)", "body": body})
    reg, st = FR.load(root)
    eq(st, "ok", "夹具：登记表读得回")
    return reg


def md_text(n=3):
    parts = ["# 稿", ""]
    for i in range(n):
        parts += [f"## {i+1} 章", f"（见图 {i+1}）第{i+1}章的论证句", "",
                  f"![图 {i+1}](figure_{i+1}.svg)",
                  f"图 {i+1}　第{i+1}张图的题注", ""]
    # 表格也要有正文呼应句，否则 `REGISTRY_NO_BODY_REF` 会红 ——
    # 那是判据在承重，不是所有权层坏了（11-11 已因「喂错形式」踩过四次）。
    parts += ["（见表 1）参数对照", "表 1　对照组参数",
              "| 组 | 值 |", "|---|---|", "| A | 1 |", "",
              "## 参考文献", "〔1〕某文献"]
    return "\n".join(parts) + "\n"


print("── 1. 所有权层：登记缺席零副作用 / 完整稿幂等 ──")
with tempfile.TemporaryDirectory(prefix="fixall_a_") as td:
    root = pathlib.Path(td)
    raw = md_text()
    clean, rep = FG.reconcile(raw, root)
    eq(rep["applied"], False, "1.1 没有登记 ⇒ 不碰正文")
    eq(clean, raw, "1.2 登记缺席时逐字节原样返回")
    eq(rep["text_changed"], False, "1.3 也不假装改了什么")

with tempfile.TemporaryDirectory(prefix="fixall_b_") as td:
    root = pathlib.Path(td)
    make_reg(root)
    raw = md_text()
    c1, r1 = FG.reconcile(raw, root)
    eq(r1["applied"], True, "1.4 登记在场 ⇒ 所有权层真跑")
    eq(r1["ok"], True, "1.5 完整稿五连读回通过")
    eq(r1["text_changed"], False, "1.6 完整稿不需要补任何块")
    c2, r2 = FG.reconcile(c1, root)
    eq(c2, c1, "1.7 ★ 幂等：第二次 reconcile 逐字节不变")
    eq(r2["text_changed"], False, "1.8 幂等回报也不假装有变化")

print("\n── 2. 整篇覆盖：图块按登记补回、编号自动重编 ──")
with tempfile.TemporaryDirectory(prefix="fixall_c_") as td:
    root = pathlib.Path(td)
    make_reg(root)
    raw = md_text()
    c1, _r = FG.reconcile(raw, root)
    # 模拟模型整篇 write_file：第 2 章的图块、题注、呼应句一起被冲掉
    # （R4 实测 8 次覆盖的 text 全无图块，不是只删一行）。
    dropped = c1.replace("（见图 2）第2章的论证句\n\n", "").replace(
        "![图 2](figure_2.svg)\n图 2　第2张图的题注\n", "")
    truth("figure_2.svg" not in dropped, "2.1 前提复核：第 2 章图块真被冲掉了")
    c2, r2 = FG.reconcile(dropped, root)
    eq(r2["restored"], ["fig:f2"], "2.2 ★ 按登记补回的正是被冲掉那张")
    eq("figure_2.svg" in c2, True, "2.3 补回的图片路径真在正文里")
    eq(r2["verify_ok"], True, "2.4 补回后五连读回通过")
    eq(r2["ok"], True, "2.5 回包不把有缺口的整理说成成功")
    import re as _re
    seq = [int(x) for x in _re.findall(r"（见图 (\d+)）", c2)]
    eq(seq, [1, 2, 3], "2.6 重编后全篇引用仍连续 1/2/3")
    caps = [int(x) for x in _re.findall(r"^图 (\d+)", c2, _re.M)]
    eq(caps, [1, 2, 3], "2.7 题注编号与引用一致")
    c3, r3 = FG.reconcile(c2, root)
    eq(c3, c2, "2.8 ★ 补回后再跑一次幂等（不会重复插图）")

print("\n── 3. 章节重排：编号跟着走向，不靠模型调 visual_renumber ──")
with tempfile.TemporaryDirectory(prefix="fixall_d_") as td:
    import re as _re
    root = pathlib.Path(td)
    make_reg(root)
    raw = md_text()
    c1, _r = FG.reconcile(raw, root)
    parts = _re.split(r"(?=^## )", c1, flags=_re.M)
    # 结果章提到最前（parts[0] 是题名，parts[-1] 是参考文献）
    reordered = parts[0] + parts[-2] + "".join(parts[1:-2]) + parts[-1]
    eq(_re.findall(r"^## (\d) 章", reordered, _re.M), ["3", "1", "2"],
       "3.1 前提复核：章节顺序确实变了")
    c2, r2 = FG.reconcile(reordered, root)
    eq(r2["numbering"].get("fig:f3"), 1, "3.2 ★ 重排后第 3 章的图自动变成图 1")
    eq(r2["ok"], True, "3.3 重排后五连读回通过")
    seq = [int(x) for x in _re.findall(r"（见图 (\d+)）", c2)]
    eq(seq, [1, 2, 3], "3.4 正文引用按新顺序连续（旧链是 [3,1,2]）")

print("\n── 4. 表格：有 body 才补回，没有就明说，绝不编单元格 ──")
with tempfile.TemporaryDirectory(prefix="fixall_e_") as td:
    root = pathlib.Path(td)
    make_reg(root, with_body=True)
    raw = md_text().replace(
        "表 1　对照组参数\n| 组 | 值 |\n|---|---|\n| A | 1 |\n", "")
    c, r = FG.reconcile(raw, root)
    eq("tab:params" in r["restored"], True, "4.1 ★ 登记里存了表格正文 ⇒ 自动补回")
    eq("| A | 1 |" in c, True, "4.2 补回的单元格逐字来自登记")
    eq(r["ok"], True, "4.3 补回后五连读回通过")

with tempfile.TemporaryDirectory(prefix="fixall_f_") as td:
    root = pathlib.Path(td)
    make_reg(root, with_body=False)
    raw = md_text().replace(
        "表 1　对照组参数\n| 组 | 值 |\n|---|---|\n| A | 1 |\n", "")
    c, r = FG.reconcile(raw, root)
    eq([x["id"] for x in r["unrestorable"]], ["tab:params"],
       "4.4 ★ 登记里没 body ⇒ 不补、明说")
    eq("REGISTRY_ANCHOR_MISSING" in codes(r), True,
       "4.5 缺口如实报出，不当通过")

print("\n── 5. 承重自检：短路定位器 / 正文选择 ──")
with tempfile.TemporaryDirectory(prefix="fixall_g_") as td:
    root = pathlib.Path(td)
    make_reg(root)
    raw = md_text()
    _o = FR.figure_locs
    try:
        FR.figure_locs = lambda t, reg: ({}, {})
        _c, r = FG.reconcile(raw, root)
        eq(len(r["restored"]) >= 4, True,
           "5.1 ★ 短路定位 ⇒ 所有权层会把已有图块全当丢失（证明定位在承重）")
        eq(r["ok"], False, "5.2 且五连读回当场翻红（不假装修好）")
    finally:
        FR.figure_locs = _o

with tempfile.TemporaryDirectory(prefix="fixall_h_") as td:
    root = pathlib.Path(td)
    (root / "draft.md").write_text("# 正文\n" + "字" * 400, encoding="utf-8")
    (root / "论文.docx").write_bytes(b"\x00" * 9000)
    (root / "论文.tex").write_text("\\documentclass{article}" * 100,
                                   encoding="utf-8")
    (root / "outline.md").write_text("# 大纲", encoding="utf-8")
    names = [p.name for p in FG.prose_md_files(root)]
    eq(names, ["draft.md"], "5.3 ★ 只认正文源稿（导出件/二进制/大纲全排除）")

print("\n── 6. 写盘与交付结论：写后读回 / 状态行不粉饰 ──")
with tempfile.TemporaryDirectory(prefix="fixall_i_") as td:
    root = pathlib.Path(td)
    make_reg(root)
    p = root / "draft.md"
    raw = md_text().replace("![图 2](figure_2.svg)\n图 2　第2张图的题注\n", "")
    p.write_text(raw, encoding="utf-8", newline="\n")
    rep = FG.reconcile_file(p, root)
    eq(rep["readback_equal"], True, "6.1 写盘后逐字节读回一致")
    eq(rep["restored"], ["fig:f2"], "6.2 写盘路径同样补回被冲掉的图")
    st = FG.figure_status(root)
    eq(st["ok"], True, "6.3 交付前只读结论通过")
    eq("五连读回通过" in FG.status_line(st), True, "6.4 答复里的状态行说人话")

with tempfile.TemporaryDirectory(prefix="fixall_j_") as td:
    root = pathlib.Path(td)
    st = FG.figure_status(root)
    eq(st["ok"], False, "6.5 登记缺席 ⇒ 不算通过（unknown ≠ pass）")
    eq("未建立" in FG.status_line(st), True, "6.6 状态行如实说没登记")
    bad_st = {"status": "ok", "n_entries": 2, "ok": False,
              "gaps": [{"code": "REGISTRY_ASSET_MISSING", "level": "hard",
                        "detail": "缺图"}]}
    eq("缺口" in FG.status_line(bad_st), True,
       "6.7 ★ 有缺口时状态行点名，success=true 不再静默带病")

print("\n── 7. 主循环接线（AST，不连注释一起扫）──")
SRC = pathlib.Path(L.__file__).read_text(encoding="utf-8")
TREE = ast.parse(SRC)


def fn_of(mod, name):
    for n in ast.walk(mod):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return n
    return None


def calls_in(node):
    return {c.func.id for c in ast.walk(node)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}


def names_in(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


loop_fn = fn_of(TREE, "_loop")
truth(loop_fn is not None, "7.1 找到 _loop")
args = {a.arg for a in loop_fn.args.args} | {a.arg for a in loop_fn.args.kwonlyargs}
truth({"recall", "unattended"} <= args, "7.2 ★ _loop 真有两个请求级开关")
loop_calls = calls_in(loop_fn)
truth({"_reconcile_written_file", "_reconcile_before_delivery"} <= loop_calls,
      "7.3 ★ 写后与交付前两处确定性整理都真接上了")
attrs = {a.attr for a in ast.walk(loop_fn) if isinstance(a, ast.Attribute)}
truth("identical_calls" in attrs and "STALL_ASK_EXTRA" in names_in(loop_fn),
      "7.4 ★ stall 两段式用的是累计次数 + 常量（不是放宽判据）")
serial = fn_of(TREE, "_run_serial")
truth(serial is not None, "7.5a 找到 _run_serial")
sargs = ({a.arg for a in serial.args.args}
         | {a.arg for a in serial.args.kwonlyargs})
truth({"recall", "unattended"} <= sargs,
      "7.5b ★ 串行包装也收两个开关（R6 首跑 NameError 就是漏了这层）")
run_fn = fn_of(TREE, "run")
kw = {k.arg for c in ast.walk(run_fn) if isinstance(c, ast.Call)
      and isinstance(c.func, ast.Attribute) and c.func.attr == "_run_serial"
      for k in c.keywords}
truth({"recall", "unattended"} <= kw,
      "7.5c ★ run→_run_serial 真把两个开关递下去（不是半截接线）")
ask_fn = fn_of(loop_fn, "ask")
truth("unattended" in names_in(ask_fn), "7.5 ★ 无人值守在 ask 里真跳过弹窗")
truth("recall" in names_in(loop_fn), "7.6 历史参考注入受 recall 控制")
# 旧纪律：过程里绝不能调 gate.check（会烧掉唯一一次打回额度）
eq(SRC.count("self.gate.check("), 1,
   "7.7 全程 self.gate.check 仍只有交付口那一处（没改成更严）")
compose = fn_of(TREE, "_compose_final")
truth("figure_status" in {a.arg for a in compose.args.args},
      "7.8 ★ final 单源真的带 figure_status")
imports = {(n.module, a.name) for n in ast.walk(TREE)
           if isinstance(n, ast.ImportFrom) for a in n.names}
truth(any(a == "figure_guard" for _m, a in imports),
      "7.9 ★ 所有权层是模块级 import（不是只在函数里临时找）")
deliver_src = ast.get_source_segment(SRC, loop_fn) or ""
truth('"figure_registry": _fig_status' in deliver_src,
      "7.10 ★ deliver_attempt 事件带登记结论")
fg_src = pathlib.Path(FG.__file__).read_text(encoding="utf-8")
fg_tree = ast.parse(fg_src)
rf = fn_of(fg_tree, "reconcile_file")
truth("ensure_registry" in calls_in(rf),
      "7.11 ★ 写正文的路径先跑自动建登记（默认话术不靠 anchor_id）")

print("\n── 8. 注册表：identical_calls 与 repeated_call 同源 ──")
r = TT.ToolRegistry()
r.register(TT.Tool(name="probe_x", description="", parameters={},
                   fn=lambda: "ok"))


class _C:
    def __init__(self, fp):
        self.fingerprint = fp


fp = TT._fingerprint("probe_x", {})
r._fp_counts[fp] = 2
eq(r.identical_calls(_C(fp)), 2, "8.1 累计次数读的是同一份 _fp_counts")
eq(r.repeated_call(_C(fp), 3), False, "8.2 两次不算达到阈值 3")
r._fp_counts[fp] = 3
eq(r.repeated_call(_C(fp), 3), True, "8.3 三次才算（真打转仍拦得住）")

print("\n── 9. 请求级开关：默认值与取值 ──")
from rongke.web import server as S                          # noqa: E402
eq(S.recall_from({}), True, "9.1 历史参考默认开（不改变既有行为）")
eq(S.recall_from({"recall": False}), False, "9.2 recall:false 真关掉")
eq(S.recall_from({"recall": "off"}), False, "9.3 字符串 off 也认")
eq(S.unattended_from({}), False, "9.4 无人值守默认关")
eq(S.unattended_from({"unattended": "yes"}), True, "9.5 显式开启")
eq(S.kb_only_from({}), False, "9.6 老开关口径没被顺手改掉")
eq('recall=recall_from(body)' in pathlib.Path(S.__file__).read_text(encoding="utf-8"),
   True, "9.7 POST /api/run 真的把开关递给 start")
eq('recall=bool(run.recall)' in pathlib.Path(S.__file__).read_text(encoding="utf-8"),
   True, "9.8 start→kernel.run 也透传（不是半截接线）")

print("\n── 10. final 单源：状态行真的进答复 ──")
claim = SimpleNamespace(summary="交付说明")
f = L._compose_final(claim, "正文" * 100, files=["draft.md"],
                     figure_status={"status": "ok", "n_entries": 2, "ok": True,
                                    "gaps": []})
eq("图表登记：2 张图" in f, True, "10.1 ★ 成功答复里带登记结论")
f2 = L._compose_final(claim, "正文" * 100, files=["draft.md"],
                      figure_status={"status": "ok", "n_entries": 2, "ok": False,
                                     "gaps": [{"code": "REGISTRY_ASSET_MISSING",
                                               "level": "hard", "detail": "缺图"}]})
eq("REGISTRY_ASSET_MISSING" in f2, True,
   "10.2 ★ 有缺口时 final 点名 code，不静默")
f3 = L._compose_final(claim, "正文" * 100)
eq("图表登记：" in f3, True, "10.3 没登记也如实说明（不是空着不说）")

print("\n── 12. 默认路径自动建登记（R7 干净场暴露的最后一环）──")
with tempfile.TemporaryDirectory(prefix="fixall_k_") as td:
    root = pathlib.Path(td)
    # 不建登记，只造「模型按旧路径写好的」默认稿：图片 + 题注 + 呼应句。
    for i in range(1, 4):
        (root / f"figure_{i}.svg").write_text("<svg/>", encoding="utf-8")
    p = root / "draft.md"
    raw = md_text()
    p.write_text(raw, encoding="utf-8", newline="\n")
    eq((root / FR.STATE_NAME).is_file(), False, "12.1 前提复核：盘上确实没有登记")
    rep = FG.reconcile_file(p, root)
    boot = rep.get("bootstrap") or {}
    eq(boot.get("created")[:3], ["fig:figure_1", "fig:figure_2", "fig:figure_3"],
       "12.2 ★ 三张可见图自动建登记（模型一个参数都没给）")
    eq(len(boot.get("created") or []), 4, "12.2b 连同正文里的表格一并登记")
    eq((root / FR.STATE_NAME).is_file(), True, "12.3 登记真落盘")
    st = FG.figure_status(root)
    eq(st["ok"], True, "12.4 自动建的登记五连读回通过")
    eq(p.read_text(encoding="utf-8") == raw, True,
       "12.5 ★ 正文一字未改（只登记事实，不篡改模型内容）")
    rep2 = FG.reconcile_file(p, root)
    eq((rep2.get("bootstrap") or {}).get("created"), [],
       "12.6 ★ 幂等：第二次不再重复建登记")
    reg, status = FR.load(root)
    eq(status, "ok", "12.7 登记表读得回")
    eq(len(reg["entries"]), 4, "12.8 三图一表，一条不多一条不少")
    eq("自动建立图表登记" in L._guard_line(rep), True,
       "12.9 工具回执明说已经建好登记（不是静默生效）")

with tempfile.TemporaryDirectory(prefix="fixall_l_") as td:
    root = pathlib.Path(td)
    (root / "figure_1.svg").write_text("<svg/>", encoding="utf-8")
    # 缺题注 / 文件不在盘上：不许猜、不许造。
    raw = ("# 稿\n\n## 1 章\n（见图 1）论证\n\n"
           "![图 1](figure_1.svg)\n\n"
           "正文行一。\n正文行二。\n正文行三。\n正文行四。\n正文行五。\n\n"
           "![图 2](ghost.png)\n图 2　幽灵图\n")
    b = FG.ensure_registry(raw, root)
    eq(b["created"], [], "12.10 ★ 缺题注的图与不在盘上的图都不登记")
    eq(b["ok"], True, "12.11 没建也不算失败（如实跳过）")
    truth(any("非本地产物或不在盘上" in x for x in b["skipped"]),
          "12.12 跳过理由写进回包，不静默")

with tempfile.TemporaryDirectory(prefix="fixall_m_") as td:
    root = pathlib.Path(td)
    make_reg(root, n=1)
    raw = md_text(n=1)
    b = FG.ensure_registry(raw, root)
    eq(b["created"], [], "12.13 ★ 已按 source 登记过 ⇒ 不重复建、不覆盖语义 id")
    eq(b["registry_status"], "ok", "12.14 已有登记状态读得回")

with tempfile.TemporaryDirectory(prefix="fixall_n_") as td:
    root = pathlib.Path(td)
    (root / "figure_1.svg").write_text("<svg/>", encoding="utf-8")
    raw = ("# 稿\n\n## 1 章\n（见图 1）论证\n\n"
           "![图 1](figure_1.svg)\n图 1　温度趋势\n")
    _o = FG._IMG_LINE_RE
    try:
        FG._IMG_LINE_RE = __import__("re").compile(r"(?!)")
        b = FG.ensure_registry(raw, root)
        eq(b["created"], [], "12.15 ★ 短路图片扫描 ⇒ 一条都建不了（判据在承重）")
    finally:
        FG._IMG_LINE_RE = _o

print("\n── 11. 发行清单两处同时改（与 packaging_test 同一口径）──")
import tomllib                                              # noqa: E402
py = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
pkgs = py["tool"]["setuptools"]["packages"]
eq("aideck" in pkgs, True, "11.1 wheel 带 aideck 包")
spec = (ROOT / "packaging" / "rongke.spec").read_text(encoding="utf-8")
eq(', "aideck")' in spec, True, "11.2 冻结版 datas 也带 aideck")
eq('hiddenimports += ["aideck"' in spec, True,
   "11.3 动态 import 的子模块显式声明")

print(f"\n═══ 汇总 ═══\n  [DONE] 全修好判据：{len(PASS)} PASS / {_fail} FAIL")
if _fail:
    sys.exit(1)
