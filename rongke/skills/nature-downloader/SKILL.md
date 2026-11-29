---
name: nature-downloader
description: 全文下载、获取路线留痕与 PDF 转换多模态入库前序（适配荣珂 literature_fetch / convert_pdf / mark_download，无 Node/外置脚本依赖）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 全文获取与下载状态留痕

## 荣珂硬规程（首屏速查）
1. **能下载的尽量下载**：对已入池候选批量调用 `literature_fetch(dois=[...])`（自动串联 Europe PMC → Unpaywall OA → doi.org 内容协商三条合规路线），禁止在未尝试下载前停步空问。
2. **如实标记下载状态**：拿到 `file` 或 `bytes > 0` 即调 `mark_download(doc_id=..., downloaded=True, file=..., route=...)`；不可达条目记 `downloaded=False, download_status="unavailable"` 并披露阻塞路线（如出版商付费墙），**严禁据此删改大纲核心论点**。
3. **PDF 立即转换并入库**：拿到的本地 PDF 立刻调 `convert_pdf` 转文本并经 `kb_add` / `kb_ingest` 入库，随后转入 `nature-paper-card` 做多模态建库。
4. **磁盘落盘判据**：仅当本地 `file` 真在盘上或已成功提取正文时才算可用全文。

> 深读 `load_skill(name="nature-downloader", file="references/fulltext-routes.md")` 查看三条路线排查与死区披露写法。
