---
name: nature-ref-verifier
description: 引文真实性五连核验、首现顺序重排、池外孤儿引用拦截与出处对齐（适配荣珂 verify_citation / source_alignment / verify）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 引文核验与出处对齐

## 荣珂硬规程（首屏速查）
1. **五连闭环零断链**：确认「准则声明 → 筛选留痕 → 精读/多模态卡 → 大纲章绑定 → 正文引注」五环全部闭合，池外文献 `MANUSCRIPT_ORPHAN` 零容忍。
2. **真实性与撤稿核查**：每条含 DOI 或年份/作者的关键参考文献须经 `verify_citation` 核验元数据与撤稿状态，不得凭记忆拼凑 DOI 或作者姓氏。
3. **出处内容对齐**：调 `source_alignment` 核对正文断言句与原文卡片/段落的支撑度；`unknown`（读不到全文）与 `unsupported`（与原文冲突）严格区分，不把未核当通过。
4. **首现序统一编号**：正文只保留唯一引注编号体系（推荐 `[doc_id]` 起草，拼装阶段 `assemble` 自动按首现顺序编译为 `[1..N]` 并输出干净文献表），文献表内禁止混入审校备注。

> 深读 `load_skill(name="nature-ref-verifier", file="references/verification-ladder.md")` 查看核验阶梯与常见问题处理。
