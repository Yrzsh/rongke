# 大纲四要素与冻结协议

## 每章必填四要素
1. **必写核心信息（`required_info`）**：本章要证明的一句话论点及核心指标/机制对比表。
2. **绑定文献（`doc_ids`）**：从 `kb_coverage` / `kb_search` / `文献池.json` 照抄，写作期只能引用本章清单内文献。
3. **目标字数（`target_chars`）**：与总篇幅预算对齐（引言与结论通常各占 10%–15%）。
4. **先导图表（`figure_ids`）**：先画图并过 `audit_figure` 再分节写正文；确实不配图须写明理由。

## 冻结纪律
- 冻结后禁止 `set_outline` 重排章序或 `bind_chapter` 篡改文献，确需调整先调用 `unfreeze_outline(reason="...")` 留痕。
