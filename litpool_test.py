# -*- coding: utf-8 -*-
"""文献池判据 —— 五连读回每环单独打红，工具只管留痕不替人判相关性。

口径同 `figure_registry_test.py` / `catalogs_test.py`：
真造池、真落盘、真读回；短路走模块级单源函数，try/finally 还原。
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke import litpool as L                              # noqa: E402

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


def in_codes(rep, code, label):
    ok(label) if code in rep["gap_codes"] else bad(
        f"{label}：期望含 {code}，实际 {rep['gap_codes']}")


A, B = "kbabc123", "kbdef456"
CRIT = [{"id": "c1", "text": "与题目直接相关"},
        {"id": "c2", "text": "有可提取的数据"}]


def clean_pool() -> dict:
    """五连全过的干净池：2 篇、都判过、都有全文与精读卡、都分了章。"""
    s = L.empty()
    L.declare_criteria(s, CRIT)
    L.record_query(s, "中国被毛孢 育种", "literature_search",
                   [{"doc_id": A, "title": "A"}, {"doc_id": B, "title": "B"}])
    for d in (A, B):
        L.mark_fulltext(s, d, f"正文：{d} 的产量提高 12%。")
        L.screen(s, d, "include", "直接测了育种性状且给出数据",
                 {"c1": "是", "c2": "是"}, "human")
        L.add_card(s, d, "产量提升 12%", 3, "产量提高 12%")
    r = L.assign_chapters(s, {"1": [A], "2": [B]})
    assert r["ok"], r
    return s


def gapless_text(s: dict) -> tuple[str, str]:
    outline = f"# 大纲\n## 第1章\n{A}\n## 第2章\n{B}\n"
    manuscript = f"见〔库·{A} p.3〕与〔库·{B} p.3〕。另有老式编号〔1〕。\n"
    return outline, manuscript


print("── 1. 空池不许冒充全绿 ──")
s0 = L.empty()
v0 = L.verify(s0)
eq(v0["ok"], False, "空池五连读回不通过")
in_codes(v0, "POOL_EMPTY", "空池点名 POOL_EMPTY")
eq(v0["advisory"], True, "结论是 advisory，不加门")
eq(v0["scope"], "literature-pool", "scope 固定，不改放行语义")
truth("不拦交付" in v0["next"] or "advisory" in v0["next"],
      "next 明说这是 advisory")

print("\n── 2. 检索台账：去重与召回读数 ──")
s = L.empty()
r1 = L.record_query(s, "被毛孢 育种", "literature_search",
                    [{"doc_id": A}, {"doc_id": B}])
eq((r1["n_returned"], r1["n_new"], r1["n_dup"]), (2, 2, 0), "首轮两条全新增")
r2 = L.record_query(s, "菌株 选育", "openalex",
                    [{"doc_id": A}, {"doc_id": "kbghi789"}])
eq((r2["n_returned"], r2["n_new"], r2["n_dup"]), (2, 1, 1), "重复按 doc_id 去重")
eq(len(s["entries"]), 3, "池里 3 篇，没有重复条目")
eq(L.record_query(s, "", "x", [])["ok"], False, "空 query 不记台账")
su = L.summary(s)
eq((su["queries"], su["n_returned"], su["n_duplicate"], su["entries"]),
   (2, 4, 1, 3), "summary 过程读数对账")
truth("不回答" in su["caveat"], "caveat 明说读数不是检索质量结论")
truth("非质量结论" in L.status_line(s), "status_line 不冒充质量结论")

print("\n── 3. 相关性：判断归人，留痕归工具 ──")
s = L.empty()
L.record_query(s, "q", "src", [{"doc_id": A}])
v = L.verify(s)
in_codes(v, "CRITERIA_UNDECLARED", "没声明准则 ⇒ 没有判定基准")
in_codes(v, "UNSCREENED", "没逐篇判 ⇒ 点名 UNSCREENED")
L.declare_criteria(s, CRIT)
eq(L.screen(s, A, "include", "", {"c1": "是", "c2": "是"})["ok"], False,
   "★ 判了但不给理由 ⇒ 回包不静默放行")
eq(L.screen(s, A, "include", "相关", {"c1": "是"})["ok"], False,
   "★ 准则没覆盖全 ⇒ 回包不静默放行")
eq(L.screen(s, A, "maybe", "x", {})["ok"], False, "非法 verdict 被拒")
eq(L.screen(s, "池外", "include", "x", {})["ok"], False, "池外条目不能判")
eq(L.screen(s, A, "include", "直接测了育种性状", {"c1": "是", "c2": "是"},
            "human")["ok"], True, "完整留痕才收下")
truth("UNSCREENED" not in L.verify(s)["gap_codes"],
      "已判条目不再报 UNSCREENED")
# 准则变更是真语义变更：旧判定必须全部退回重判
L.declare_criteria(s, CRIT + [{"id": "c3", "text": "近五年"}])
eq(s["entries"][0]["screening"]["verdict"], "unscreened",
   "★ 准则一变，旧判定退回未判，不许沿用")
in_codes(L.verify(s), "UNSCREENED", "退回后五连读回当场报红")

print("\n── 4. 精读卡：必须能回溯到全文 ──")
s = L.empty()
L.declare_criteria(s, CRIT)
L.record_query(s, "q", "src", [{"doc_id": A}])
eq(L.add_card(s, A, "claim", 3, "quote")["ok"], False,
   "★ 没有全文不能凭空写精读卡")
L.mark_fulltext(s, A, "正文：产量提高 12%。")
eq(L.add_card(s, A, "", 3, "产量提高 12%")["ok"], False, "缺 claim 被拒")
eq(L.add_card(s, A, "claim", 0, "产量提高 12%")["ok"], False, "缺页码被拒")
eq(L.add_card(s, A, "claim", 3, "")["ok"], False, "缺证据句被拒")
c = L.add_card(s, A, "产量提升 12%", 3, "产量提高 12%")
eq(c["quote_in_fulltext"], True, "证据句在全文里逐字读到")
c2 = L.add_card(s, A, "编的", 9, "全文里没有这句")
eq(c2["quote_in_fulltext"], False,
   "★ 证据句读不到 ⇒ 如实标 False，不等于通过")
in_codes(L.verify(s), "UNSCREENED", "精读卡不代替逐篇判定")

print("\n── 5. 章-文献映射：池外 / 未纳入 / 未精读分列 ──")
s = clean_pool()
r = L.assign_chapters(s, {"1": [A], "2": ["池外id"]})
eq(r["ok"], False, "池外 doc_id 不许静默剔除")
eq(len(r["out_of_pool"]), 1, "池外条目被点名")
r = L.assign_chapters(s, {"1": [A], "2": [B]})
eq(r["ok"], True, "干净映射通过")
eq(r["chapter_map"]["1"], [A], "映射按章返回")
view = L.outline_view(s)
truth("视图，不是大纲正文" in view, "outline_view 明说自己是视图，不冒充大纲")
truth(A in view and B in view, "视图带池里的稳定 doc_id")
truth("〔1〕" not in view, "视图不写编号，编号是渲染产物")

print("\n── 6. 五连读回：干净池全绿，逐环单独打红 ──")
s = clean_pool()
o, m = gapless_text(s)
v = L.verify(s, o, m)
eq(v["ok"], True, "干净池五连全绿")
eq(v["gaps"], [], "0 gaps")
eq((v["n_entries"], v["n_included"], v["n_cards"]), (2, 2, 2),
   "读回计数对账")
# ① 检索台账
s1 = clean_pool()
s1["entries"][0]["found_by"] = "来路不明"
in_codes(L.verify(s1, *gapless_text(s1)), "FOUND_BY_UNKNOWN",
         "① 检索台账环单独打红")
# ② 判定留痕
s2 = clean_pool()
s2["entries"][0]["screening"]["reason"] = ""
in_codes(L.verify(s2, *gapless_text(s2)), "SCREEN_NO_REASON",
         "② 判定留痕环单独打红")
# ③ 精读卡 / 全文
s3 = clean_pool()
s3["entries"][0]["cards"] = []
in_codes(L.verify(s3, *gapless_text(s3)), "INCLUDED_UNREAD",
         "③ 精读卡环单独打红")
s3b = clean_pool()
s3b["entries"][0]["fulltext"]["ok"] = False
in_codes(L.verify(s3b, *gapless_text(s3b)), "INCLUDED_NO_FULLTEXT",
         "③ 全文环单独打红")
# ④ 大纲
s4 = clean_pool()
o4, m4 = gapless_text(s4)
in_codes(L.verify(s4, o4 + "\n10.1234/nope9999\n", m4),
         "OUTLINE_OUT_OF_POOL", "④ 大纲环单独打红")
# ⑤ 正文引用
s5 = clean_pool()
o5, m5 = gapless_text(s5)
in_codes(L.verify(s5, o5, m5 + "另见〔库·ghost777 p.2〕。"),
         "MANUSCRIPT_ORPHAN", "⑤ 正文引用环单独打红")

print("\n── 7. 删文献 ⇒ 大纲/正文引用变孤儿（同图表登记删图）──")
s = clean_pool()
s["entries"] = [e for e in s["entries"] if e["doc_id"] != A]
v = L.verify(s, *gapless_text(s))
in_codes(v, "OUTLINE_OUT_OF_POOL", "删掉一篇，大纲立刻出现池外引用")
in_codes(v, "MANUSCRIPT_ORPHAN", "删掉一篇，正文锚点立刻成孤儿")

print("\n── 8. 混合稿不误伤 / 幂等 ──")
s = clean_pool()
o, m = gapless_text(s)
eq(L.verify(s, "无 doc_id 的纯文字大纲", "只有老式编号〔1〕[2] 的正文")["ok"],
   True, "★ 老式编号引注不被当身份，混合稿零误伤")
n = len(s["entries"])
L.record_query(s, "被毛孢 育种", "literature_search",
               [{"doc_id": A}, {"doc_id": B}])
eq(len(s["entries"]), n, "重复检索回包幂等，不新增条目")
L.upsert(s, {"doc_id": A, "title": "被覆盖？",
             "screening": {"verdict": "unscreened"}})
eq(s["entries"][0]["screening"]["verdict"], "include",
   "upsert 不覆盖已有判定")
truth(bool(s["entries"][0]["cards"]), "upsert 不覆盖已有精读卡")
eq(L.upsert(s, {"doc_id": "kbnew888"})["created"], True, "新 doc_id 才创建")

print("\n── 8b. 全文元数据登记 / 只读绑定核对（所有权层用）──")
s = clean_pool()
r = L.note_fulltext(s, A, 9999, ok=True)
eq(r["ok_fulltext"], True, "note_fulltext 登记取全文元数据")
eq(r["chars"], 9999, "字符数取回包读数")
eq(r["has_text"], True, "已有正文如实报 has_text")
eq("产量提高 12%" in s["entries"][0]["fulltext"]["text"], True,
   "★ note_fulltext 不拿空串覆盖已有正文")
eq(L.note_fulltext(s, "池外id", 10, True)["ok"], False,
   "池外条目不能登记全文")
before = json.dumps(s, sort_keys=True, ensure_ascii=False)
cb = L.check_bindings(s, {"1": [A], "2": [B]})
eq(cb["ok"], True, "只读绑定核对：干净映射通过")
eq(cb["read_only"], True, "check_bindings 明说只读")
eq(json.dumps(s, sort_keys=True, ensure_ascii=False), before,
   "★ 只读核对不改 state 一个字节")
cb2 = L.check_bindings(s, {"1": [A, "ghost999"]})
eq(len(cb2["out_of_pool"]), 1, "池外 doc_id 被点名")
# 写盘版与只读版共用同一份分类口径，不许两处各写一份（防漂移）
_a = L._classify(s, {"1": [A, "ghost999"]})
_c = (cb2["chapter_map"], cb2["out_of_pool"], cb2["unscreened"],
      cb2["unread"])
eq(_a, _c, "★ assign_chapters / check_bindings 共用 _classify 单源")

print("\n── 8c. 多模态分析建库与大纲冻结（2026-11-23）──")
s_mm = clean_pool()
mm_res = L.analyze_multimodal(
    s_mm, A,
    text="# 结果\n融合率提升 35.0%。\n| 指标 | 值 |\n| --- | --- |\n| 产量 | 12% |\n![图1](f1.png)",
)
eq(mm_res["ok"], True, "analyze_multimodal 建库成功")
truth(bool(s_mm["entries"][0].get("multimodal_kb", {}).get("ok")), "entry 写入 multimodal_kb")
truth(any(c.get("modality") == "table" for c in s_mm["entries"][0]["cards"]),
      "自动生成 table 模态卡片")

fr_bad = L.freeze_outline(s_mm, [{"cid": "1", "title": "机制", "doc_ids": [A], "required_info": []}])
eq(fr_bad["ok"], False, "负控：缺 required_info 不允许冻结大纲")
fr_bad2 = L.freeze_outline(s_mm, [{"cid": "1", "title": "机制", "doc_ids": ["not_in_pool"], "required_info": ["关键机制"]}])
eq(fr_bad2["ok"], False, "负控：大纲引用池外文献不允许冻结")
fr_ok = L.freeze_outline(s_mm, [{"cid": "1", "title": "机制", "doc_ids": [A], "required_info": ["融合率定量证据"]}])
eq(fr_ok["ok"], True, "大纲含每章信息与合法文献时允许冻结")
eq(s_mm["outline_frozen"], True, "state 记录 outline_frozen=True")

print("\n── 9. 落盘写后逐字节读回 ──")
s = clean_pool()
with tempfile.TemporaryDirectory() as td:
    p = pathlib.Path(td) / "文献池.json"
    w = L.save(s, p)
    eq(w["ok"], True, "save 成功")
    eq(w["readback_equal"], True, "★ 写后逐字节读回相等")
    eq(L.load(p)["entries"][0]["doc_id"], A, "load 读回同一份事实源")
    eq(L.verify(L.load(p), *gapless_text(L.load(p)))["ok"], True,
       "读回后的池五连仍全绿")
bad_path = pathlib.Path(tempfile.gettempdir()) / "__rk_no_such_dir__" / "x.json"
eq(L.save(s, bad_path)["ok"], False, "★ 写不了就如实报失败，不冒充成功")
eq(L.load(bad_path), L.empty(), "读不到 ⇒ 空池，不抛异常")

print("\n── 10. 承重自检与登记 ──")
_o = L._norm_id
try:
    L._norm_id = lambda x: "constant"
    eq(L.record_query(L.empty(), "q", "src",
                      [{"doc_id": A}, {"doc_id": B}])["n_new"], 1,
       "★ 身份归一化被短路 ⇒ 去重当场失效（判据有牙）")
finally:
    L._norm_id = _o
rg = (ROOT / "regress.py").read_text(encoding="utf-8")
truth('T("litpool"' in rg, "本判据已挂进 regress.py 的 TESTS")
eq(L.SCHEMA_VERSION, 1, "schema 版本单源")
truth("doc_id" in L.SPEC_GUIDE, "SPEC_GUIDE 带规格口径")
truth(hasattr(L, "verify") and hasattr(L, "outline_view"),
      "五连读回与视图都在，不冒充上级产物")

# ── 回归：DOCID_RE 不把菌株代号/实验指标误抓进文献池 ──
_strain_sample = (
    "测定 OD600 与发酵菌株 ZJB18001、ZJB19050、KBG1513F24（对照 PEG4000），"
    "参考文献 kb9650b3b9、kb_idx_001、kbabc123、kbghi789 及 10.1038/s41586-024-00001-1。"
)
_found_ids = {m.lower() for m in L.DOCID_RE.findall(_strain_sample)}
for spurious in ("od600", "zjb18001", "zjb19050", "kbg1513f24", "peg4000"):
    eq(spurious in _found_ids, False, f"菌株/指标 {spurious} 不误匹配 DOCID_RE")
for real_id in ("kb9650b3b9", "kb_idx_001", "kbabc123", "kbghi789", "10.1038/s41586-024-00001-1"):
    eq(real_id in _found_ids, True, f"真实文献 ID {real_id} 仍可识别")

print()
if _fail:
    print(f"[FAIL] 失败 {_fail} 项")
    raise SystemExit(1)
print("[DONE] 文献池判据全部通过")
