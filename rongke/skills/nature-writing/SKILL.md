---
name: nature-writing
description: 基于冻结大纲与多模态知识库分节证据写作：逐节取证、句内跨文献 MECE 综合、结构化三线表、严禁一次出全文与零占位符（优先用 paper_studio 增量起草）。
license: Apache-2.0
metadata:
  version: "2.1"
  author: The Rongke Authors
---

# 证据感知分节写作

## 荣珂硬规程（首屏速查）
1. **多章长文优先用 `paper_studio` 增量起草**：开篇先 `paper_studio(action={"op":"sync_workspace"})` 同步工作区文献池/图表登记，定纲后 `freeze_outline`，表格用 `register_table`（禁止手拼容易留 `<!--rk:tab:-->` 的文本表），再按章执行 `evidence_pack(cid)` → `write_section(cid, content)`；单次传入 `>= 2` 个章级标题会触发 `SINGLE_SHOT_FULLTEXT` 拦截。
2. **结构零篡改**：写作期禁止增删章节或乱塞未绑定文献（引注 `⊆` 本章 `doc_ids`，必写要点覆盖本章 `required_info`）；确需调纲先 `unfreeze_outline(reason)`。
3. **句内跨文献综合（禁止按篇流水账）**：先用「观点句 / 主题句」立论，在**同一句或同一段内并置不同研究的方法条件、定量幅值与矛盾边界**（如条件不同导致结论分歧），严禁「张三研究了A…李四研究了B…」逐篇罗列。
4. **红线零容忍**：正文中禁止项目符号点列（写连贯学术散文）、禁止占位符（TODO/待补充）、禁止编造数值与未核对引用、禁止「0 引言」编号与【18，19】混用。

> 深读 `load_skill(name="nature-writing", file="references/section-synthesis.md")` 查看各章节写法与 MECE 对比句式。
