---
name: nature-academic-search
description: 多源文献检索与 PRISMA 式覆盖度门控（适配荣珂 kb_coverage / literature_search / aiwriter record_search，零第三方脚本）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 多源文献检索与覆盖度控制

## 荣珂硬规程（首屏速查）
1. **先盘点库内覆盖度**：调用 `kb_coverage(topics=[5-8个三字以上或英文主题词])`。若 `need_more_literature=false`，只补缺口文献，禁止重开全量检索；若因中文两字词被退回，改写为 ≥3 字短语或英文术语。
2. **多视角检索（防单一关键词偏倚）**：围绕研究问题拆出「主流机制 / 反方证据与局限 / 方法学对比 / 应用与定量基准」四组检索式，依次调 `literature_search`。
3. **强制留痕入池**：每次检索后同步记录 `paper_studio(action={"op":"record_search", "query":..., "hits":[...]})`，确保 `文献池.json` 与 `写作台.json` 同源可核。
4. **检索终点**：每个核心子方向至少覆盖 3 篇独立文献（去重 `doc_id`），不得拿同一篇多段凑数。

> 深读 `load_skill(name="nature-academic-search", file="references/search-strategy.md")` 获取检索词扩展与筛选矩阵模板。
