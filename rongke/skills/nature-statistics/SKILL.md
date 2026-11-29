---
name: nature-statistics
description: 统计方法、样本量与实验单位审查规范（区分 SD/SEM/CI、多重比较校正、防伪重复，配合 uncertainty-and-units 使用）。
license: Apache-2.0
metadata:
  version: "2.0"
  author: The Rongke Authors
---

# 统计审查与可复现报告口径

## 荣珂硬规程（首屏速查）
1. **实验单位与防伪重复**：区分独立生物重复 `n` 与技术重复；对同一批样本多次采样不得当成独立样本扩大自由度。
2. **中心量与离散口径一致**：正态分布且比较分布用「均值 ± SD」，推断均值精度用「均值 ± SEM 或 95%CI」，偏态分布用「中位数（四分位距 IQR）」；图表口径须完全对应。
3. **假设检验与多重比较校正**：明确检验名称（双尾/单尾、配对/非配对、参数/非参数）、方差齐性与正态性前提；多组两两比较或高通量筛选必须写明多重比较校正方法（Holm-Bonferroni / Tukey / BH-FDR）。
4. **显著性与效应量并行**：不可只报 `p < 0.05`，必须并报精确 `p` 值（除 `p < 0.0001`）、效应量与置信区间。

> 深读 `load_skill(name="nature-statistics", file="references/stats-reporting.md")` 查看常见统计误判排查项。
