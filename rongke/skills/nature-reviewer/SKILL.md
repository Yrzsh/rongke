---
name: nature-reviewer
description: 投稿前双语模拟审稿（中文核心/SCI 综述与研究论文通用）：结合 paper_studio diagnose 按 Critical / Major / Minor 逐项核查数据溯源、文献真实性、图文表一致性、论证密度与体例规范。
license: Apache-2.0
metadata:
  version: "1.1"
  author: The Rongke Authors
---

# 投稿前独立模拟审稿（证据本位）

## 荣珂硬规程（首屏速查）
1. **独立审查**：若工作区有 `写作台.json`，先调 `paper_studio(action={"op":"diagnose"})`，并结合落盘正文、`outline.md`、`figure.png`、`文献池.json` 与已读全文记录独立核实。
2. **四维硬核查（每条发现给位置、证据与改法）**：
   - **数据溯源（Critical）**：核对 `n`、均值±SD、温/浓度、倍数、`p` 值是否来自本轮已读全文（`kb_read`/`fulltext`），严抓未读编数与同组多篇混拼。
   - **文献真实性与格式（Critical/Major）**：严查截断 DOI、英文作者缺姓、学位论文缺年份/学校、正文与文献表不对应或未按首现递增。
   - **图文表互证（Critical/Major）**：核查 `figure.png` 视觉内容：坐标轴禁裸露英文 CSV 列名、图内 `n` 与图注 `n` 一致、参考线/误差棒真实存在；表题无 `<!--rk:...-->` 或 tab 噪点。
   - **综述深度与体例（Major/Minor）**：核查直接实证与旁证比例、章节字数偏离、禁「0 引言」与套话长句。
3. **分级修复**：按 `Critical`/`Major`/`Minor` 列问题，用 `paper_studio(patch_section/patch_table/tune)` 或 `edit_file` 修完并重跑 `diagnose`/`manuscript_check`/`audit_figure` 清零后再 `deliver_task`。

> 深读 `load_skill(name="nature-reviewer", file="references/review-checklist.md")` 查看检查清单。
