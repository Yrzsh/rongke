# 核心科研图表设计核查表

## 1. 三类高频配图范式
- **问题/研究动机图（Fig. 1）**：用实测差距与瓶颈对比引出核心科学问题，避免空洞装饰图标。
- **机制与研究路线图（Solution / Pathway Overview）**：优先用 `diagram_svg` 的 `action` 操作面：
  - 一站成图：`{"op":"compose","pattern":...,"params":...}` 或 `{"op":"compose","links":[...],"title":...}` 自动完成图例、调优与出图；
  - 模板选型速查：生物医学信号/区室用 `cell_signaling` / `bio_pathway` / `multiscale`，双通路交互用 `crosstalk`，对照组对比用 `ab_comparison`，理工/方法架构用 `pipeline_arch`，条件分叉用 `branch_decision`，反馈与闭环控制用 `feedback_loop` / `closed_loop`；
  - 确保节点编号/术语与大纲及正文章节一一对应。
- **定量对比图与汇总表（Results / Review Synthesis）**：同量纲指标必须标注统一单位、`n` 及误差口径（`SD` / `SEM` / `95%CI`）；柱状图保留 0 基线。

## 2. 入稿前必查 5 项
1. 自包含图注（不翻正文即可看懂缩写、样本量、统计检验与文献来源）。
2. 正文首次提及顺编号连贯（图 1 → 图 2，表 1 → 表 2）。
3. 多面板子图 `a / b / c` 字号、线宽与调色板跨图统一。
4. 不配图的章节须在大纲里写明不配图理由，避免整篇无图。
5. 使用 `visual_place` 或 `assemble` 将图表锚定在归属章节内。
