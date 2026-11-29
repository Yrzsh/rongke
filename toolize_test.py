# -*- coding: utf-8 -*-
"""能力工具化准入判据 —— 三套正控、每条准入承重负控、查询工具不得冒充。

量的是「成品会不会变好」这条轴，不是「工具在不在册」。
短路手法与 `catalogs_test.py` / `intervene_test.py` 同源：改模块级单源函数，
try/finally 还原，绝不碰盘上源码。
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import toolize as T                              # noqa: E402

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


print("── 1. 三套已验证工具必须是 exemplar（用户实证：成品明显更好）──")
rows = {r["id"]: r for r in T.assess_all()}
for key in T.VALIDATED:
    r = rows[key]
    eq(r["verdict"], "exemplar", f"{T.VALIDATED[key]['name']} 六条准入全命中")
    eq(all(r["checks"].values()), True,
       f"{key} 六条逐项为真：{''.join('1' if v else '0' for v in r['checks'].values())}")
    eq(r["basis"], "readback", f"{key} 结论来自源码读回，不是手填")
    truth(bool(r["evidence_user"]), f"{key} 带可追溯的实现证据")

print("\n── 2. 每条准入的承重负控：短路单源函数必须当场翻红 ──")
# 2a 形态由工具算：拿掉后端 render/export 函数
_o = T._func_names
try:
    T._func_names = lambda tree: set()
    eq(T.inspect_validated("data-figure")["checks"]["deterministic_form"], False,
       "★ 后端无 render/export ⇒ 形态判据翻红（不是恒绿）")
finally:
    T._func_names = _o

# 2b 规格单源：拿掉顶层赋值声明
_o = T._assigns
try:
    T._assigns = lambda tree: set()
    eq(T.inspect_validated("ppt")["checks"]["spec_single_source"], False,
       "★ 无顶层规格常量 ⇒ 单源判据翻红")
finally:
    T._assigns = _o

# 2c 成品质量可判定：门函数与判据登记同时拿掉
_o, _s = T._func_names, T._src
try:
    T._func_names = lambda tree: set()
    T._src = lambda rel: "" if rel == "regress.py" else _s(rel)
    eq(T.inspect_validated("typeset")["checks"]["quality_measurable"], False,
       "★ 门函数与判据登记都没了 ⇒ 质量判据翻红")
finally:
    T._func_names, T._src = _o, _s

# 2d 写后读回：拿掉所有读回符号
_o = T._names
try:
    T._names = lambda tree: ["unrelated"]
    eq(T.inspect_validated("data-figure")["checks"]["readback"], False,
       "★ 无读回符号 ⇒ 读回判据翻红")
finally:
    T._names = _o

# 2e 在册且 schema 可见：工具表与源码都读不到工具名
_o = T._src
try:
    T._src = lambda rel: "" if rel.endswith("workspace.js") else _o(rel)
    r = T.inspect_validated("ppt")
    # 名字还能在插件源码里读到 ⇒ 这一条应当仍为真（暴露「读不到 ≠ 不符合」）
    truth(r["checks"]["schema_visible"],
          "只拿掉工具表、名字仍在源码里 ⇒ 不误判成没挂载")
    T._src = lambda rel: ""
    eq(T.inspect_validated("ppt")["checks"]["schema_visible"], False,
       "★ 全读不到 ⇒ 在册判据才翻红（两方向都量）")
finally:
    T._src = _o

# 2f 质量与放行分离：回包只剩 ok
_o = T._str_keys
try:
    T._str_keys = lambda tree: {"ok"}
    eq(T.inspect_validated("typeset")["checks"]["advisory"], False,
       "★ 回包没质量字段 ⇒ 分离判据翻红")
finally:
    T._str_keys = _o

print("\n── 3. 查询/测量侧工具不得冒充产出侧（核心负控）──")
for tool in T.QUERY_CONTRAST:
    r = rows[tool]
    eq(r["verdict"], "query_not_producer",
       f"★ {tool} 已做成工具，但只回读数 ⇒ 判成另一类")
    eq(r["checks"]["deterministic_form"], False,
       f"{tool} 不替模型生成产出物")
    eq(r["in_registry"], True,
       f"{tool} 的预设撤销清单是**字符串常量**读回的结构事实（不是文案里找个词）")
    eq(r["tool_declared"], True, f"{tool} 名真在源码字符串里")
_o = T._src
try:
    T._src = lambda rel: "" if rel == "rongke/caps_builtin.py" else _o(rel)
    bad_one = T.inspect_query("writing_metrics")
    eq(bad_one["verdict"], "unknown",
       "★ 源码读不到 ⇒ 回 unknown 而不是硬判不符合")
    eq(bad_one["in_registry"], False, "读不到时结构字段如实为 False")
finally:
    T._src = _o

print("\n── 4. 否决项有牙：领域判断 / 无形态规范一律 reject ──")
rep = T.candidate_report()
veto = [c for c in rep if c["batch"] == "VETO"]
eq(len(veto), 2, "两条 VETO 候选")
eq(all(c["verdict"] == "reject" for c in veto), True, "★ 两条都被否决")
eq(all(c["basis"] == "declared" for c in rep), True,
   "候选全部明写「声明式、未实测」，不冒充量过")
_o = dict(T.CANDIDATES[-1])
try:
    T.CANDIDATES[-1]["veto"] = ""
    T.CANDIDATES[-1]["form_spec"] = True
    T.CANDIDATES[-1]["measurable"] = True
    T.CANDIDATES[-1]["producer"] = True
    eq([c for c in T.candidate_report() if c["name"] == _o["name"]][0]["verdict"],
       "qualify", "★ 抹掉否决标记 ⇒ 当场放行（否决不是装饰）")
finally:
    T.CANDIDATES[-1].clear()
    T.CANDIDATES[-1].update(_o)

print("\n── 4b. 落位：默认「加种类」，不是每个能力新开工具 ──")
pl = T.placement()
eq(sum(len(v) for v in pl.values()), len(T.CANDIDATES), "每个候选都有唯一落位")
eq(len(pl["add_kind"]), 4, "4 个归进已有产出面加种类")
eq(len(pl["new_surface"]), 2, "2 个跨全文身份才新开产出面")
eq(len(pl["reject"]), 2, "2 个否决")
truth(all(c["attach"] == "none" for c in pl["reject"]),
      "被否决的候选不占任何落位")
truth(all(c["attach"] in T.ATTACH for c in T.CANDIDATES),
      "attach 值全在 ATTACH 单源里")
_o = T.CANDIDATES[0]["attach"]
try:
    T.CANDIDATES[0]["attach"] = "none"
    eq(len(T.placement()["new_surface"]), 1,
       "★ 把跨全文身份的候选改挂 none ⇒ 新开面数量当场变化（落位不是装饰）")
    eq(len(T.placement()["blocked"]), 1, "被改挂的候选进 blocked，不静默消失")
finally:
    T.CANDIDATES[0]["attach"] = _o

print("\n── 5. 目录与真实源码读回一致（防静默漂移）──")
for key, meta in T.VALIDATED.items():
    for p in (meta["backend"],) + meta["extra"]:
        truth((ROOT / p).exists(), f"{key} 的 {p} 在盘上")
    for g in meta["gates"]:
        if g.endswith(".py"):
            truth(g in (ROOT / "regress.py").read_text(encoding="utf-8"),
                  f"{key} 的门判据 {g} 真登记在 regress.py")
rg = (ROOT / "regress.py").read_text(encoding="utf-8")
truth('T("toolize"' in rg, "本判据已挂进 regress.py 的 TESTS")
truth(all(k in T.CRITERIA for k in
          ("deterministic_form", "spec_single_source", "quality_measurable",
           "readback", "schema_visible", "advisory")), "六条准入齐全")
eq("coverage" in T.CRITERIA, False,
   "coverage 是次要维度，不混入准入否决（用户纠正过的因果链）")

print("\n── 6. 总览对账 ──")
s = T.summary()
eq(s["validated"], 3, "三套已验证工具")
eq(s["query_contrast"], 2, "两个查询侧反例")
eq(s["verdicts"].get("exemplar"), 3, "正控三套全绿")
eq(s["verdicts"].get("query_not_producer"), 2, "反例两类")
eq(s["candidates"]["qualify"], 6, "6 个产出侧候选合格")
eq(s["candidates"]["reject"], 2, "2 个被否决")
eq(sum(s["batches"].values()), len(T.CANDIDATES), "批次分布合计等于候选数")
eq(sum(s["placement"].values()), len(T.CANDIDATES), "落位分布合计等于候选数")
eq(s["placement"]["add_kind"], 4, "总览里的加种类数对账")
eq(s["coverage_true"], 0,
   "三套都没有主循环自动接线（如实记录，不拿它否定成品提升）")
truth(s["basis_note"], "总览明写两类证据的口径差别")

print("\n── 7. 事实源层：先有池子，再谈产出面（2026-11-12 补层）──")
eq(len(T.FACT_SOURCE["existing"]), 3, "三个已有事实源单源")
truth(all(set(("id", "state", "module", "note")) <= set(x)
          for x in T.FACT_SOURCE["existing"]), "每条事实源字段齐全")
truth(any(x["id"] == "litpool" for x in T.FACT_SOURCE["existing"]),
      "文献池已登记进事实源层，不只是嘴上说")
import importlib                                             # noqa: E402
lp = importlib.import_module("rongke.litpool")
eq(lp.STATE_NAME, "文献池.json", "★ 登记的状态文件名与真实模块读回一致")
truth(callable(getattr(lp, "verify", None)) and
      callable(getattr(lp, "record_query", None)),
      "事实源模块的五连读回与检索台账真存在，不是只挂个名字")

wf = T.workflow()
eq(wf["stages"], 4, "写作工作流四段（查文献/池/精读/敲大纲）")
eq(wf["with_gap"], 4, "★ 四段都点名了缺口，不是四句「可以做成工具」")
eq(wf["with_existing_tools"], 4, "★ 四段都早有工具 —— 缺的不是工具数量")
eq(wf["with_new_source"], 4, "四段本轮都补了事实源侧的可判定形态")
eq(wf["all_have_next"], True, "每段都给了下一步，不空喊")
truth(all(set(("stage", "holders", "existing", "gap", "now", "next"))
          <= set(w) for w in T.WORKFLOW), "工作流每行六字段齐全")
truth(all(isinstance(w["holders"], int) and w["holders"] >= 2
          for w in T.WORKFLOW), "每段事实都至少被两处各自持有")
eq([w["holders"] for w in T.WORKFLOW][1], 5,
   "★ 文献池段：五处事实各自持有（量数字，不在文案里找词）")
eq(wf["max_holders"], 5, "总览给出最大分散度")
truth("无可判定基准" in T.WORKFLOW[0]["gap"],
      "「不全面/相关性低」被归因为缺判据，不是缺检索工具")

print("\n── 7b. 判断归人、留痕归工具（不许造相关性分数）──")
truth("相不相关" in T.JUDGEMENT_SPLIT["human"], "相关性语义判断归人")
truth("相不相关" not in T.JUDGEMENT_SPLIT["tool"],
      "★ 工具侧不碰相关性语义，只管准则/留痕/回溯")
truth("准则" in T.JUDGEMENT_SPLIT["tool"] and
      "留痕" in T.JUDGEMENT_SPLIT["tool"], "工具侧管的是可判定那一半")
_o = list(T.FACT_SOURCE["existing"])
try:
    T.FACT_SOURCE["existing"] = [x for x in _o if x["id"] != "litpool"]
    eq(T.summary()["fact_sources"], 2,
       "★ 抹掉文献池登记 ⇒ 事实源计数当场变化（目录不是装饰）")
finally:
    T.FACT_SOURCE["existing"] = _o
_o = T.WORKFLOW[2]["now"]
try:
    T.WORKFLOW[2]["now"] = ""
    eq(T.workflow()["with_new_source"], 3,
       "★ 抹掉精读段的补法 ⇒ 计数当场变化")
finally:
    T.WORKFLOW[2]["now"] = _o
eq(T.summary()["fact_sources"], 3, "总览事实源数对账")
eq(T.summary()["workflow"]["stages"], 4, "总览工作流段数对账")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 能力工具化准入判据全部通过")
