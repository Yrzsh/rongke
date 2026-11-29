# -*- coding: utf-8 -*-
"""aitypeset 独立自检（零 rongke 依赖、零删除调用、诊断/自动修复正负控、增量块编辑、多路导出、HTTP）。"""
from __future__ import annotations

import ast
import json
import re
import tempfile
from pathlib import Path

from . import __main__ as cli
from . import serve, state as S

_fail = 0


def ok(m: str) -> None:
    print(f"[PASS] {m}")


def bad(m: str) -> None:
    global _fail
    _fail += 1
    print(f"[FAIL] {m}")


def eq(got, want, label: str) -> None:
    ok(label) if got == want else bad(f"{label}：期望 {want!r}，实际 {got!r}")


def truth(got, label: str) -> None:
    ok(label) if got else bad(label)


def main() -> int:
    pkg_dir = Path(__file__).resolve().parent

    print("── 1. 独立性与卫生纪律（AST 实读）──")
    bad_imports: list[str] = []
    del_hits: list[str] = []
    del_re = re.compile(
        r"\b(?:os\.remove|os\.unlink|os\.rmdir|os\.removedirs|shutil\.rmtree)\s*\("
        r"|\.unlink\s*\(|\.rmtree\s*\("
    )
    for py in sorted(pkg_dir.glob("*.py")):
        src = py.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for al in node.names:
                    if al.name.startswith("rongke"):
                        bad_imports.append(f"{py.name}:{al.name}")
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").startswith("rongke"):
                    bad_imports.append(f"{py.name}:{node.module}")
        for m in del_re.finditer(src):
            del_hits.append(f"{py.name}:{m.group(0)}")
    eq(bad_imports, [], "A1 全包零 rongke 依赖")
    eq(del_hits, [], "A2 全包零删除调用（只挪不删）")

    with tempfile.TemporaryDirectory(prefix="aitypeset_test_") as td:
        root = Path(td)
        ts = S.Typesetter(root)

        print("\n── 2. 体例目录与增量块编辑 ──")
        cat = ts.apply({"op": "catalog"})
        eq(set(cat["catalog"]["styles"]),
           {"journal-cn", "journal-en", "thesis", "preprint"},
           "B1 含 4 档学术排版体例（含英文期刊 journal-en）")
        r1 = ts.apply({"op": "new", "style": "journal-cn", "meta": {"title": "测试标题", "abstract": "摘要", "keywords": "词1；词2"}})
        eq(r1["ok"], True, "B2 new 建空排版台")
        rb1 = ts.apply({"op": "add_block", "role": "heading", "level": 1, "text": "引言", "unnumbered": True})
        rb2 = ts.apply({"op": "add_block", "role": "paragraph", "text": "第一段正文。"})
        bid2 = rb2["scene"]["block_ids"][-1]
        rins = ts.apply({"op": "insert_block", "after": bid2, "role": "paragraph", "text": "第二段正文。"})
        eq(len(rins["scene"]["block_ids"]), 3, "B3 insert_block 定点插块成功")
        rset = ts.apply({"op": "set_block", "id": bid2, "text": "改过的第一段正文。"})
        eq(rset["ok"], True, "B4 set_block 只改一个块")
        insp = ts.apply({"op": "inspect", "ids": [bid2]})
        eq(insp["blocks"][0]["text"], "改过的第一段正文。", "B5 inspect 按 id 局部读取")

        print("\n── 3. 脏稿诊断 + 确定性一键修复（正负控）──")
        dirty_md = """# 引注错序与格式问题稿

摘要：测试格式自动诊断与一键修复。
关键词：排版；引注；自动化

## 0 引言
这里先引用第二篇[2]，再引用第一篇[1]。

## 1 方法
如图 3 所示，方法流程见下。

**图 3　系统流程**

![流程图](flow.png)

## 3 结果
结果补充说明[1]。

## 参考文献
说明：以下 2 条均取自本地文献库 litkb，DOI 已核验。
[1] 张三. 第一篇[J]. 刊物A, 2021. 〔库·kb001〕
[2] 李四. 第二篇[J]. 刊物B, 2023. 〔库·kb002〕
"""
        ts2 = S.Typesetter(root / "fix_ws")
        ts2.apply({"op": "import_markdown", "markdown": dirty_md, "style": "journal-cn"})
        d0 = ts2.apply({"op": "diagnose"})
        codes0 = {i["code"] for i in d0["issues"]}
        eq(d0["ok"], False, "C1 正控：脏稿 diagnose 判未过")
        for expected in ("ZERO_CHAPTER", "CHAPTER_NUMBER", "CITE_UNORDERED",
                         "INTERNAL_DOCID", "PROCESS_NOTE_IN_REFS", "CAPTION_ORDER",
                         "CAPTION_BOLD", "CAPTION_NUMBER"):
            truth(expected in codes0, f"C1b 诊断出 {expected}")
        truth(any(op["op"] == "auto_fix" for op in d0["suggested_ops"]),
              "C1c diagnose 给出可执行 suggested_ops")

        fx = ts2.apply({"op": "auto_fix"})
        eq((fx["ok"], fx["changed"]), (True, True), "C2 auto_fix 一键修复成功")
        d1 = ts2.apply({"op": "diagnose"})
        eq((d1["ok"], d1["hard"], d1["soft"]), (True, 0, 0),
           "C2b 修复后硬/软问题全部清零")
        # 校验引注首现顺序真调换成了 [1] 在前、[2] 在后，且文献表同步重排（李四成为 [1]）
        state_after = ts2.state
        intro_p = next(b["text"] for b in state_after["blocks"]
                       if b["role"] == "paragraph" and "先引用第二篇" in b["text"])
        truth("[1]" in intro_p and intro_p.index("[1]") < intro_p.index("[2]"),
              "C3 引注按首现序重排：[1] 先于 [2]")
        refs_after = [b for b in state_after["blocks"] if b["role"] == "ref_entry"]
        truth("李四" in refs_after[0]["text"] and "张三" in refs_after[1]["text"],
              "C3b ★ 文献表条目与正文引注同步换序（李四→[1]，张三→[2]）")
        truth(all("〔库·" not in b["text"] for b in refs_after),
              "C3c 内部标注已清除")
        # 幂等性
        fx2 = ts2.apply({"op": "auto_fix"})
        eq((fx2["ok"], fx2["changed"]), (True, False), "C4 幂等：再次 auto_fix 零变更")

        print("\n── 4. 事务回滚 / 快照 / 多路导出 / HTTP ──")
        raw_snap = ts2.state_path.read_bytes()
        bad_batch = ts2.apply({
            "op": "batch",
            "ops": [
                {"op": "set_style", "style": "journal-en"},
                {"op": "set_block", "id": "ghost_bid", "text": "x"},
            ],
        })
        eq((bad_batch["ok"], bad_batch.get("rolled_back")), (False, True),
           "D1 负控：batch 中途失败整笔回滚")
        eq(ts2.state_path.read_bytes(), raw_snap, "D1b 盘上逐字节未变")
        truth(not (root / "fix_ws" / "排版台.tx.json").exists(), "D1c 不留临时事务文件")

        ts2.apply({"op": "snapshot", "label": "before_en"})
        ts2.apply({"op": "set_style", "style": "journal-en"})
        eq(ts2.state["style"], "journal-en", "D2 切换体例成功")
        ts2.apply({"op": "restore", "id": "before_en"})
        eq(ts2.state["style"], "journal-cn", "D2b restore 回滚体例成功")

        r_ren = ts2.apply({"op": "render"})
        r_tex = ts2.apply({"op": "export", "fmt": "tex"})
        r_md = ts2.apply({"op": "export", "fmt": "md"})
        truth(r_ren["ok"] and r_tex["ok"] and r_md["ok"], "D3 HTML / TeX / MD 三路导出通过")
        truth("图 1" in Path(r_md["md"]).read_text(encoding="utf-8"), "D3b 导出 MD 含修正后图 1 编号")

        # HTTP 路由测试
        ws = S.Typesetter(root / "http_ws")
        st_h, _, b_h = serve.handle_get("/health", ws)
        eq((st_h, json.loads(b_h)["tool"]), (200, "aitypeset"), "E1 HTTP /health")
        st_a, r_a = serve.handle_post("/act", {"op": "import_markdown", "markdown": dirty_md}, ws)
        eq((st_a, r_a["ok"]), (200, True), "E1b HTTP POST /act import_markdown")
        st_f, r_f = serve.handle_post("/fix", {}, ws)
        eq((st_f, r_f["ok"], r_f["changed"]), (200, True, True), "E1c HTTP POST /fix")
        st_r, r_r = serve.handle_post("/render", {}, ws)
        eq((st_r, r_r["ok"]), (200, True), "E1d HTTP POST /render")
        st_w, _, b_w = serve.handle_get("/", ws)
        eq((st_w, b"<!doctype html>" in b_w.lower()), (200, True), "E1e HTTP / 打印级 HTML")

        eq(cli.demo(root / "cli_demo"), 0, "E2 CLI --demo 一键演示通过")

    print()
    if _fail:
        print(f"[FAIL] 失败 {_fail} 项")
        return 1
    print("[DONE] aitypeset 自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
