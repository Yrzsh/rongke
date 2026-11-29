---
name: nature-paper2ppt
description: 论文与研究材料转学术汇报 PPT（结构化逐页规划、讲稿备注、页面预算与视觉审核，适配荣珂 deck_plan / deck_make / set_slide_notes / audit_deck）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 论文转学术汇报 PPT 规范

## 荣珂硬规程（首屏速查）
1. **先规划后制片**：先调 `deck_plan` 生成大纲与版式分配（封面 / 目录 / 论点图解 / 数据对比 / 展望结语，避免全篇纯字列表页），再调 `deck_make`（或按模板导出的 `deck_from_template`）产出 `.pptx`。
2. **控制页内密度**：每页聚焦 1 个核心结论句标题（Assertion Title），正文不超过 3~5 条短要点或 1 组核心图表，严禁整段论文散文直接粘贴进幻灯片框。
3. **讲稿与审计必跑**：逐页调 `set_slide_notes` 写入口头讲稿；成稿后强制执行 `audit_deck` 检查文本溢出、重叠与最小页数门槛（默认 ≥6 页）。
4. **数据忠实**：幻灯片里引用的数值与文献必须与论文源稿或知识库一致。

> 深读 `load_skill(name="nature-paper2ppt", file="references/deck-structure.md")` 查看汇报结构与常见版面坑。
