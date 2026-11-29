# 全文获取三路线与不可达死区处理

## 1. 优先级路线
1. **Europe PMC（XML/OA 全文）**：生物医学与生命科学优先，适合直接抽取章节 `<sec>`、表格 `<table-wrap>` 与图注 `<fig>`。
2. **Unpaywall（OA 直链 PDF/HTML）**：依赖合法 DOI 与邮箱配置；成功获取 PDF 后必须紧跟 `convert_pdf(..., need_text=True)`。
3. **doi.org 内容协商（JATS/HTML/PDF）**：捕获补充全文与元数据字段。

## 2. 诚实披露检索死区（M 型红线）
- 若 `literature_fetch` 返回 `ok=False`，只能写明「三条合规公开路线当前不可达（需机构订阅 / CNKI / 出版商权限）」。
- 严禁把「没下到全文」偷换成「不存在该研究」，也不得跳过 `mark_download` 留痕。
- 对仅获得摘要/元数据的文献，正文只能做研究范围提及，不得编造具体实验参数或样本量。
