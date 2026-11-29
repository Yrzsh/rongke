---
name: paper-spine
description: 荣珂自研论文全流程骨架与大纲冻结协议（Apache-2.0，零外部脚本依赖，适配 paper_studio 八步闭环）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
  role: minimal-replacement
---

# 荣珂八步写作协议与大纲冻结

> **工具映射**：下列子命令均经 **`paper_studio(action={"op": "<操作名>", ...})`** 调用（空参调 `paper_studio()` 看全量表）。

1. **检索入池**：`kb_coverage` 判缺口 → `literature_search` 补检 → `record_search`/`sync_workspace` 入池。
2. **能下尽下**：`literature_fetch` + `mark_download` 记 `downloaded`/`unavailable` 死区。
3. **多模态建库**：`convert_pdf` + `analyze_multimodal`（文本/表/图/指标）；未读全文禁编数值。
4. **定纲冻结**：`set_outline`（含 `required_info`/`doc_ids`/字数/`figure_ids`）→ `declare_criteria`/`batch_screen` → `freeze_outline`；调纲须 `unfreeze_outline(reason)`。
5. **先图后写**：`register_figure`/`register_table` + `plot_data`/`audit_figure` 先于正文。
6. **分节写作**：按章 `evidence_pack` → `write_section`，**禁单次出全文或整篇覆写**。
7. **闭环收尾**：`diagnose` → `tune`/`patch_section` → `compile`/`assemble`（写 `综述.md`）→ `verify` → `nature-reviewer` 自审清零。

> 深读 `load_skill(name="paper-spine", file="references/outline-freeze-protocol.md")` 查看四要素大纲模板。
