# -*- coding: utf-8 -*-
"""aiwriter 命令行入口。"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from .state import Writer


def _ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        st = getattr(sys, stream_name, None)
        if st is None:
            continue
        if hasattr(st, "reconfigure"):
            try:
                st.reconfigure(encoding="utf-8", errors="replace")
                continue
            except Exception:
                pass
        if hasattr(st, "buffer"):
            try:
                setattr(sys, stream_name, io.TextIOWrapper(st.buffer, encoding="utf-8", errors="replace"))
            except Exception:
                pass


def demo(root: Path) -> int:
    w = Writer(root)
    w.apply({"op": "new", "mode": "review", "title": "面向 AI 的结构化写作工作台验证"})
    w.apply({"op": "declare_criteria", "criteria": [
        {"id": "c1", "text": "关注结构化写作或 AI 工具工作流"},
        {"id": "c2", "text": "包含可复核实验或工程实践"},
    ]})
    w.apply({"op": "ingest_docs", "docs": [
        {
            "doc_id": "docB",
            "title": "AI 辅助学术写作增量流水线",
            "authors": "Li S",
            "journal": "软件学报",
            "year": 2024,
            "doi": "10.13328/j.cnki.jos.2024.002",
            "fulltext": "实验结果表明增量分章写作相比整篇重写显著降低了幻觉引用率。",
        },
        {
            "doc_id": "docA",
            "title": "科学综述中的证据链溯源规范",
            "authors": "Zhang Z",
            "journal": "情报学报",
            "year": 2023,
            "doi": "10.3772/j.issn.1000-0135.2023.001",
            "fulltext": "每条核心论断应绑定原始页码与逐字引文以供交叉核验。",
        },
    ]})
    w.apply({"op": "batch_screen", "decisions": [
        {"doc_id": "docA", "verdict": "include", "reason": "提出证据链溯源方法", "criteria_met": ["c1", "c2"]},
        {"doc_id": "docB", "verdict": "include", "reason": "给出分章写作对照实验", "criteria_met": ["c1", "c2"]},
    ]})
    w.apply({"op": "add_cards", "cards": [
        {"doc_id": "docA", "claim": "论断需绑定原句摘录", "page": 12,
         "quote": "每条核心论断应绑定原始页码与逐字引文以供交叉核验。", "chapter_hint": "ch1"},
        {"doc_id": "docB", "claim": "分章增量可减少幻觉引注", "page": 45,
         "quote": "增量分章写作相比整篇重写显著降低了幻觉引用率。", "chapter_hint": "ch2"},
    ]})
    w.apply({"op": "set_outline", "chapters": [
        {"cid": "intro", "title": "引言", "target_chars": 80, "doc_ids": ["docB"], "unnumbered": True,
         "key_points": ["问题背景"]},
        {"cid": "ch1", "title": "方法框架", "target_chars": 80, "doc_ids": ["docA"],
         "key_points": ["证据回溯"]},
    ]})
    w.apply({"op": "set_front_matter",
             "abstract": "提出面向 AI 的结构化增量写作工作台，实现准则、文献池、精读卡与成稿互证。",
             "keywords": "AI 工具；学术写作；证据链；增量编译"})
    w.apply({"op": "write_section", "cid": "intro",
             "content": "分章增量编辑相比整篇一次性生成能够明显降低引注错配风险[docB]。"})
    w.apply({"op": "write_section", "cid": "ch1",
             "content": "本工作台将每条关键论断绑定原始文献摘录与页码[docA]，在编译阶段统一重排引注序号。"})
    rv = w.apply({"op": "verify"})
    rc = w.apply({"op": "compile"})
    print(json.dumps({
        "demo": "准则 → 入池筛选 → 精读卡 → 大纲绑定 → 分章起草 → 五连核对 → 首现序编译成稿",
        "verify_ok": rv.get("ok"),
        "links_ok": rv.get("n_links_ok"),
        "compile_ok": rc.get("ok"),
        "citation_map": rc.get("citation_map"),
        "md": rc.get("md"),
        "studio_html": rc.get("studio_html"),
    }, ensure_ascii=False, indent=2))
    return 0 if rc.get("ok") else 1


def main() -> int:
    _ensure_utf8_stdio()
    if len(sys.argv) < 3:
        print("用法：python -m aiwriter <工作目录> --demo|--status|--verify|--compile|--query|<json>")
        return 2
    root = Path(sys.argv[1]).resolve()
    arg = sys.argv[2]
    w = Writer(root)
    if arg == "--demo":
        return demo(root)
    flag_ops = {
        "--status": {"op": "status"},
        "--verify": {"op": "verify"},
        "--compile": {"op": "compile"},
        "--query": {"op": "query"},
    }
    if arg in flag_ops:
        r = w.apply(flag_ops[arg])
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
        return 0 if r.get("ok") else 1
    try:
        action = json.loads(Path(arg).read_text(encoding="utf-8")) if Path(arg).is_file() else json.loads(arg)
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": f"动作不是合法 JSON：{ex}"}, ensure_ascii=False))
        return 1
    r = w.apply(action)
    print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
