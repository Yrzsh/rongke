---
name: nature-polishing
description: 双通道学术润色与终稿拼装检验（融合 Sainani 学术精简法：保真校准 + 去 AI 套话/僵尸名词化，优先走 paper_studio tune / polish / compile 闭环）。
license: Apache-2.0
metadata:
  version: "2.1"
  author: The Rongke Authors
---

# 双通道学术润色与拼装收尾

## 荣珂硬规程（首屏速查）
1. **调用时机**：仅在全部章节起草完成后才进入润色阶段；禁止检索或大纲期提前加载。
2. **第一通道：保真边界校准**：原样保留所有 `[doc_id]`/`[1..N]`、数值、`n`、`± SD/SEM/95%CI`、`p` 值与限定条件；不得把「提示/相关」偷升格为「证明/引起」。核对图注 `n`、误差线、参考线与图片文件实际一致。
3. **第二通道：Sainani 精简去 AI 腔**：删段首空转起手（「众所周知」「随着…发展」「值得进一步探讨」）；消灭「进行了…分析/测定」僵尸名词化，改直接动词；拆 >120 字长链，消段尾同构；统一 `[N]`（禁 `【18，19】`）。
4. **落地方式（严禁反复整篇覆写）**：
   - `paper_studio` 工坊：`tune`（安全清洗）→ 按 `diagnose` 的 `findings` 用 `patch_section`/`patch_table` 逐章改写 → `compile`（写 `综述.md` 并联动体例检查）→ `verify`。
   - 散文稿 `.md`：**用 `edit_file` 局部精修 + `paper_studio(action={"op": "fix_md", "path": ...})` 体例清洗**，禁整篇 `write_file` 硬覆写；收尾跑 `manuscript_check`。

> 深读 `load_skill(name="nature-polishing", file="references/sciwrite-checklist.md")` 查看逐句改写对照。
