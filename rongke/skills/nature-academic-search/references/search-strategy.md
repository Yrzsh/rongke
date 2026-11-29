# PRISMA 式多视角检索与去重规范

## 1. 四象限检索式设计
| 视角 | 检索重点 | 布尔组合建议 |
|---|---|---|
| 主流进展 | 核心机制、关键靶点、主方法 | `(<topic>) AND (mechanism OR pathway OR optimization)` |
| 反方/局限 | 阴性结果、边界失效条件、毒性/瓶颈 | `(<topic>) AND (limitation OR failure OR trade-off OR contradiction)` |
| 方法基准 | 对照指标、实验设计、标准数据集 | `(<topic>) AND (benchmark OR comparison OR assay OR protocol)` |
| 定量综述 | Meta 分析、高引系统综述 | `(<topic>) AND (systematic review OR meta-analysis)` |

## 2. 文献池纳入与排除留痕（`batch_screen`）
- 先用 `declare_criteria` 明确 2~4 条纳入/排除硬准则（年份、实验物种/体系、是否含定量指标）。
- 准则版本更新后必须重新筛选所有旧条目，不允许沿用旧判定。
- 仅摘要可见的文献不得冒充「精读已读」，在检索台账中标明元数据状态并交下一步 `nature-downloader` 获取全文。
