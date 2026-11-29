# -*- coding: utf-8 -*-
"""种类目录判据 —— 目录必须跟真实枚举读回一致，许可分级必须有牙。"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import catalogs as K                             # noqa: E402
from rongke import design, svgdiagram, svgplot, typeset      # noqa: E402
from aideck import canvas as ac                              # noqa: E402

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


print("── 1. 目录与真实枚举读回一致（防静默漂移）──")
eq(K.verify_current("svgplot", svgplot.SUPPORTED_KINDS)["ok"], True,
   f"svgplot {len(svgplot.SUPPORTED_KINDS)} 种图型与代码一致")
eq(K.verify_current("design", tuple(design.PAGE_KINDS))["ok"], True,
   "design 6 种页型与代码一致")
eq(K.verify_current("aideck", ac.TYPES)["ok"], True,
   "aideck 7 种图元与代码一致")
eq(sorted(K.CATALOGS["svgdiagram"]["current_nodes"]),
   sorted(svgdiagram.NODE_KINDS), "svgdiagram 节点种类一致")
eq(sorted(K.CATALOGS["svgdiagram"]["current_edges"]),
   sorted(svgdiagram.EDGE_KINDS), "svgdiagram 边种类一致")
eq(sorted(K.CATALOGS["typeset"]["current_styles"]),
   sorted(typeset.STYLES), "typeset 体例一致")
eq(sorted(K.CATALOGS["typeset"]["current_roles"]),
   sorted(typeset.ROLES), "typeset 块角色一致")
eq(K.verify_current("svgplot", ("line", "bar"))["ok"], False,
   "★ 目录与代码不一致 ⇒ 当场报红（判据不是恒真）")
truth(len(K.verify_current("svgplot", ("line", "bar"))["drift"]) > 0,
      "漂移项被列出来，不是只给一个 False")

print("\n── 2. 每条建议种类都带来源、许可与批次 ──")
props = [i for c in K.CATALOGS.values() for i in c["proposed"]]
eq(all(set(("name", "batch", "source", "license", "status", "why")) <= set(i)
       for i in props), True, "全部建议条目字段齐全")
eq(all(i["source"] in K.SOURCES for i in props), True,
   "每条都能在 SOURCES 里查到来源")
eq(all(i["license"] == K.SOURCES[i["source"]]["license"]
       for i in props), True, "条目许可与来源元数据一致（不是两处抄写）")
eq(all(i["batch"] in ("P0", "P1", "P2") for i in props), True,
   "批次只在 P0/P1/P2 三档")
# 2026-11-11 P0 已真接入 11 种 ⇒ 状态不再全是 planned。
# 这是**真语义变更**：改判据的前提，同时补正控与承重负控，不是把断言改软。
eq(all(i["status"] in ("planned", "done") for i in props), True,
   "状态只允许 planned / done 两态")
eq(sum(1 for i in props if i["status"] == "done"), 11,
   "P0 真接入 11 种（svgplot 5 + svgdiagram 6）标 done")
eq(all(i.get("delivered_in") == "P0-2026-11-11"
       for i in props if i["status"] == "done"), True,
   "每条 done 都带交付批次，不靠猜")

print("\n── 2b. 已交付种类：真读回 + 许可防线 ──")
eq(K.verify_delivered("svgplot", svgplot.SUPPORTED_KINDS)["ok"], True,
   "svgplot 标 done 的 5 种在真实枚举里读得到")
eq(K.verify_delivered("svgdiagram", svgdiagram.NODE_KINDS)["ok"], True,
   "svgdiagram 标 done 的 6 种在真实枚举里读得到")
_o_kinds = svgplot.SUPPORTED_KINDS
try:
    svgplot.SUPPORTED_KINDS = tuple(
        k for k in _o_kinds if k != "area")
    eq(K.verify_delivered("svgplot", svgplot.SUPPORTED_KINDS)["ok"], False,
       "★ 短路掉一个已交付种类 ⇒ 当场报红（不是恒绿）")
finally:
    svgplot.SUPPORTED_KINDS = _o_kinds
lic = K.delivery_license_ok()
eq(lic["ok"], True, "已交付 11 种许可全绿")
eq(lic["n_done"], 11, "许可防线覆盖全部已交付项")
_o_lic = K.SOURCES["mermaid"]["license"]
try:
    K.SOURCES["mermaid"]["license"] = "GPL-3.0"
    eq(K.delivery_license_ok()["ok"], False,
       "★ 把已交付来源短路成 GPL ⇒ 许可防线当场翻红")
finally:
    K.SOURCES["mermaid"]["license"] = _o_lic
eq(K.summary()["delivered"], 11, "summary 如实报出已交付数")

print("\n── 3. 许可分级有牙，且不猜 ──")
eq(K.grade_of("MIT"), "green", "MIT 绿灯")
eq(K.grade_of("BSD-3-Clause"), "green", "BSD-3-Clause 绿灯")
eq(K.grade_of("Apache-2.0"), "green", "Apache-2.0 绿灯")
eq(K.grade_of("CC BY-SA 3.0"), "yellow", "CSL 的 ShareAlike 是黄灯")
eq(K.grade_of("LPPL-1.3c"), "yellow", "LaTeX 模板是黄灯")
eq(K.grade_of("GPL-3.0"), "red", "GPL 红灯")
eq(K.grade_of("NOASSERTION"), "red", "许可不明红灯")
eq(K.grade_of("SomeUnknownLicense"), "red", "★ 认不出的许可按红灯，不放行")
eq(K.check_license("colorbrewer")["may_vendor"], True,
   "唯一可整份搬的是 Apache-2.0 纯数据 ColorBrewer")
eq(K.check_license("csl")["may_vendor"], False,
   "CSL 是 CC BY-SA，不能并进 Apache 框架")
eq(K.check_license("scico")["ok"], False, "scico（NOASSERTION）被排除")
eq(K.check_license("not-a-source")["grade"], "red", "未知来源按红灯")

# 真实读回的事实钉住：不能哪天把上游 license 改了还当绿灯
eq(K.SOURCES["mermaid"]["license"], "MIT", "Mermaid 许可读回值")
eq(K.SOURCES["vega-lite"]["license"], "BSD-3-Clause", "Vega-Lite 许可读回值")
eq(K.SOURCES["csl"]["license"], "CC BY-SA 3.0", "CSL 许可读回值")
eq(K.SOURCES["colorbrewer"]["license"], "Apache-2.0", "ColorBrewer 许可读回值")
eq(K.READBACK_DATE, "2026-11-11", "读回日期在场（star/license 会过期）")

_o = dict(K.SOURCES["mermaid"])
try:
    K.SOURCES["mermaid"]["license"] = "GPL-3.0"
    eq(K.check_license("mermaid")["grade"], "red",
       "★ 短路成 GPL ⇒ 分级当场翻红（不是恒绿）")
finally:
    K.SOURCES["mermaid"] = _o

print("\n── 4. 查询与总览 ──")
eq(len(K.list_kinds("svgplot", batch="P0")), 5, "svgplot P0 五种")
eq(all(i["grade"] == "green" for i in K.list_kinds("svgplot", grade="green")),
   True, "按等级过滤生效")
eq(K.list_kinds("不存在的工具"), [], "未知工具返回空，不抛异常")
s = K.summary()
eq(s["proposed"], len(props), "summary 的条目数与目录一致")
eq(sum(s["grades"].values()), len(props), "许可分级分布合计正确")
eq(sum(s["batches"].values()), len(props), "批次分布合计正确")
truth(s["grades"]["yellow"] > 0 and s["grades"]["green"] > 0,
      "目录里确实同时有绿灯与黄灯（分级不是装饰）")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 种类目录判据全部通过")
