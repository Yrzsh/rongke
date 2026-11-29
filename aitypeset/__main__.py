# -*- coding: utf-8 -*-
"""aitypeset 命令行入口。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .state import Typesetter


def demo(root: Path) -> int:
    ts = Typesetter(root)
    bad_md = """# 面向 AI 的结构化排版方法

**摘要**：本文对比一次性文本打印与结构化增量排版操作面。
**关键词**：科研排版；引注重排；AI 工具

## 0 引言
现有研究常出现引注错序[2]与零号章问题[1]。

## 1 方法
图 3 展示了系统架构，详见表 2。

图 3　系统整体流程

![架构图](arch.png)

## 3 结果
结果验证了确定性排版的可重复性[1]。

## 参考文献
说明：以下 2 条均取自本地文献库 litkb，DOI 已核验。
[1] 张三. 学术排版规范[J]. 情报学报, 2022. 〔库·kb111〕
[2] 李四. AI 科研工具链[J]. 软件学报, 2024. 〔库·kb222〕
"""
    r_imp = ts.apply({"op": "import_markdown", "markdown": bad_md, "style": "journal-cn"})
    r_diag0 = ts.apply({"op": "diagnose"})
    r_fix = ts.apply({"op": "auto_fix"})
    r_diag1 = ts.apply({"op": "diagnose"})
    r_ren = ts.apply({"op": "render"})
    r_tex = ts.apply({"op": "export", "fmt": "tex"})
    r_md = ts.apply({"op": "export", "fmt": "md"})
    print(json.dumps({
        "demo": "导入脏稿 → 诊断问题 → 一键确定性修复 → 渲染打印 HTML + 导出 .tex/.md",
        "ok": r_ren.get("ok"),
        "before_score": r_diag0.get("score"),
        "after_score": r_diag1.get("score"),
        "changes": r_fix.get("changes"),
        "html": r_ren.get("html"),
        "tex": r_tex.get("tex"),
        "md": r_md.get("md"),
        "import_rev": r_imp.get("revision"),
    }, ensure_ascii=False, indent=2))
    return 0 if r_ren.get("ok") else 1


def main() -> int:
    if len(sys.argv) < 3:
        print("用法：python -m aitypeset <工作目录> --demo|--catalog|--query|--diagnose|--fix|--render|<json>")
        return 2
    root = Path(sys.argv[1]).resolve()
    arg = sys.argv[2]
    ts = Typesetter(root)
    if arg == "--demo":
        return demo(root)
    flag_ops = {
        "--catalog": {"op": "catalog"},
        "--query": {"op": "query"},
        "--diagnose": {"op": "diagnose"},
        "--fix": {"op": "auto_fix"},
        "--render": {"op": "render"},
    }
    if arg in flag_ops:
        r = ts.apply(flag_ops[arg])
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
        return 0 if r.get("ok") else 1
    try:
        action = json.loads(Path(arg).read_text(encoding="utf-8")) if Path(arg).is_file() else json.loads(arg)
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": f"动作不是合法 JSON：{ex}"}, ensure_ascii=False))
        return 1
    r = ts.apply(action)
    print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
