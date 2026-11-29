---
name: nature-paper-card
description: 下载后多模态分析建知识库（文本论断 + 表格 + 图注 + 定量指标）与逐字回溯证据卡（适配荣珂 analyze_multimodal / add_cards）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 多模态分析建库与证据卡

## 荣珂硬规程（首屏速查）
1. **全文下载后必做多模态解析**：对每篇已下载全文执行 `analyze_multimodal`（或 `extract_multimodal_kb`），同步抽取四类模态并写入知识库：
   - **文本论断（`text`）**：研究问题、关键机制、结论边界条件；
   - **结构化表格（`table`）**：表题、列名、对照数值行；
   - **图注与视觉证据（`figure`）**：图编号、展示变量、组间趋势与图片路径；
   - **定量实验指标（`metric`）**：样本量 `n`、`均值 ± SD/SEM/95%CI`、`p` 值、单位（`mg/mL`、`%`、`℃`、`h`）。
2. **原文逐字回溯**：所有精读卡 `quote` 必须源自原文真实摘句或表/图原文，确保存盘核对 `quote_in_fulltext=True`。
3. **按章归位**：每张卡标记 `info_tag` 与 `chapter_hint`，直接喂给 `paper-spine` 定纲与冻结大纲。

> 深读 `load_skill(name="nature-paper-card", file="references/multimodal-card-schema.md")` 查看四模态卡结构标准与边界规则。
