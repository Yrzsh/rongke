---
name: nature-figure
description: 先作图后写正文：三类核心科研图表规划、机制图/数据图工具选用、登记入章与图面审计（适配荣珂 register_figure / audit_figure / visual_place）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 先作图后写作与科研图表规范

## 荣珂硬规程（首屏速查）
1. **时机硬约束（先于正文）**：大纲冻结后、动笔写分节正文之前，先把大纲每一章规划好的图和表做完并登记（`register_figure(fig_id, cid, kind, caption, file/markdown, doc_ids)`），否则严格模式下 `write_section` 会直接被 `FIGURE_NOT_READY` 拦截。
2. **核心图选型（双管线分清）**：
   - **机制 / 通路 / 架构框架图（`diagram_svg`）**：优先使用 `action` 操作面——用 `{"op": "compose", ...}` 一站式完成「模板/链式建模 + 自动图例 + 自动调优 + 渲染自检」，或先 `patterns` / `apply_pattern` / `chain` 起稿，再用 `set_node` / `tune` / `render` 增量迭代；画细胞通路（`pathway` 模式）时，优先用 `bio_pathway` 模板、链式 `links` 或省略 `at` 并声明 `region`/`host` 让引擎按拓扑自动错落排布（配合 `auto_legend`），避免把互不相干的实体硬写在同一水平线 `y=0.5` 或留下孤立无连线模块；
   - **定量对照数据图（`make_figure` / `plot_data`）**：遵循无衬线字体、色盲友好配色、诚实坐标基线，生成投稿级 PDF/PNG；
   - **多篇文献参数对照表**：用结构化 Markdown 表。
3. **强制图面审计（勿混管线）**：
   - **机制图（`diagram_svg`）**：出图时已内置运行 SVG 七道质量门与工艺审计（产物为预览级矢量 SVG，**不要**把 `.svg` 传给专审投稿 PDF 的 `audit_figure`）；确认 `craft.ok=true` 且无 `fix_before_delivery` 后，直接调 `register_figure` 登记入章。
   - **定量数据图（`make_figure` / `plot_data`）**：独立 PDF 图片文件落盘后必须立刻调 `audit_figure` 过 PDF 六道渲染后审计门，不得带病入稿。
4. **位置与题注体例**：图表必须落进各自归属章节，禁止全部堆在「参考文献」之后；**表题在表上方，图题在图下方**，正文须含明确呼应句（如「如图 1 所示」「见表 1」）。

> 深读 `load_skill(name="nature-figure", file="references/figure-archetypes.md")` 查看三类核心图设计核查清单。
