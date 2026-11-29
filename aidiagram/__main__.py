# -*- coding: utf-8 -*-
"""aidiagram 命令行：单动作 / 演示 / 目录 / 诊断 / 自动调优 / 出图。

    python -m aidiagram <工作目录> <动作.json或JSON串>
    python -m aidiagram <工作目录> --demo       # 一键演示：模板 -> 增量改 -> 自动图例 -> 自调优 -> SVG+HTML
    python -m aidiagram <工作目录> --catalog    # 查看形状、25种生物图元与边语义
    python -m aidiagram <工作目录> --patterns   # 查看 SmartArt 机制图模板
    python -m aidiagram <工作目录> --query      # 查看当前状态
    python -m aidiagram <工作目录> --diagnose   # 跑工艺诊断并给出可执行建议
    python -m aidiagram <工作目录> --tune       # 自动评估方向/回边/宽度并择优
    python -m aidiagram <工作目录> --render     # 出 SVG 与交互工作台 机制图.html
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .state import Diagram


def demo(root: Path) -> int:
    """演示专为 AI 优化的工作流：模板起稿 → 链式补充 → 自动图例 → 调优 → 出图。"""
    d = Diagram(root)
    trace = []

    def step(act):
        r = d.apply(act)
        trace.append({"op": act.get("op"), "ok": r.get("ok"),
                      "revision": r.get("revision"), "summary": r.get("summary")})
        return r

    # 1. SmartArt 模板一键建图
    step({
        "op": "apply_pattern",
        "pattern": "cell_signaling",
        "params": {
            "title": "TGF-β / SMAD 跨膜调控机制（AI 示范）",
            "ligand": {"id": "tgfb", "label": "TGF-β 配体", "icon": "protein"},
            "receptor": {"id": "tbr", "label": "TβRII/I 受体", "kind": "subroutine"},
            "cytosol": [
                {"id": "smad23", "label": "SMAD2/3 复合物", "kind": "circle"},
                {"id": "smad4", "label": "SMAD4 协同激活", "kind": "process"},
            ],
            "nucleus": [{"id": "target", "label": "EMT 靶基因转录", "kind": "stadium"}],
            "feedback": {"id": "smad7", "label": "SMAD7 负反馈", "kind": "hexagon"},
            "cell_membrane": True,
        },
    })
    # 2. 增量修改单个节点
    step({"op": "set_node", "id": "smad23", "label": "p-SMAD2/3"})
    # 3. 自动合成图例
    step({"op": "auto_legend"})
    # 4. 自动调优与渲染
    t_rep = step({"op": "tune"})
    r_rep = step({"op": "render"})

    print(json.dumps({
        "demo": "SmartArt起稿 → 增量修改 → 自动图例 → 自动调优 → SVG+HTML工作台",
        "ok": r_rep.get("ok"),
        "revision": r_rep.get("revision"),
        "svg": r_rep.get("svg"),
        "studio_html": r_rep.get("studio_html"),
        "craft_ok": (r_rep.get("craft") or {}).get("ok"),
        "tune_changed": t_rep.get("changed"),
        "trace": trace,
    }, ensure_ascii=False, indent=2))
    return 0 if r_rep.get("ok") else 1


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    root = Path(sys.argv[1]).resolve()
    arg = sys.argv[2]
    d = Diagram(root)
    flag_ops = {
        "--catalog": {"op": "catalog"},
        "--patterns": {"op": "patterns"},
        "--query": {"op": "query"},
        "--diagnose": {"op": "diagnose"},
        "--tune": {"op": "tune"},
        "--render": {"op": "render"},
    }
    if arg == "--demo":
        return demo(root)
    if arg in flag_ops:
        r = d.apply(flag_ops[arg])
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
        return 0 if r.get("ok") else 1
    try:
        action = json.loads(Path(arg).read_text(encoding="utf-8")) if Path(arg).is_file() else json.loads(arg)
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": f"动作不是合法 JSON：{ex}"}, ensure_ascii=False))
        return 1
    r = d.apply(action)
    print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
