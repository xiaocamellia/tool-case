# T1 · 以 4355527 为基线的 UI 修复报告

> 基线：`435552787df29faed44e8f07223ac8ea343ff0b6`（main，工作区已先行清理 106 文件 / 50615 行的纯换行符噪声）
> 方法：先取证再动手；只修截图与机检能证实的缺陷；每步重跑几何审计。

## 1. 修复前的取证

| 项 | 结果 |
|---|---|
| 几何审计（1024×640 / 1280×800，24 页） | **0 error / 10 warn**（A11 配置栏滚动，历史债） |
| 样张 | 24 页，落盘 `artifacts/ui_shots/` |
| 人工比对方案所述缺陷 | 2 条成立，其余不成立或已实现 |

**成立的两条**

1. **全部 SpinBox / ComboBox 没有箭头**：只剩右侧按钮框的两条细线（放大 4x 截图 `evidence/before_spin_zoom.png`）。
2. **数据真值复核页按钮被布局拉满**：「绘制原始数据」约 470px、「应用过滤 / 清除过滤」各约 400px。

**不成立 / 已实现（不改）**

- 「QSS 重写 border/padding 导致 Fusion 失去绘制区」→ 实测机制不是这个，见 §2.1。
- 「全局 220px 按钮宽锁」→ 仓库不存在该代码。
- 「HiDPI 未适配」→ `run.py` 早已开启三开关 + per-monitor DPI。
- 「QGroupBox 标题压圆角 / 圆角露白」→ 当前 `rCard/rBtn=4px` 视觉影响可忽略，且令牌为冻结项。

## 2. 修复内容

### 2.1 输入控件箭头缺失（`radar_tool/ui_theme.py`）

**根因（三步实证，不是猜测）**

1. 全仓 0 个 `.qrc`，代码 0 处 `:/icons` → 方案原稿的 `url(:/icons/...)` 不可能生效；
2. `QProxyStyle` 覆写 `PE_IndicatorSpinUp/Down` 后截图与未覆写**逐像素相同**（sha256 一致）
   → 说明控件一旦命中 QSS 就走 `QStyleSheetStyle`，**根本不会回调 proxy style**；
3. QSS 不支持 data URI → 只能给 `image: url(文件)`。

**实现**：`_input_arrow_css()` 在构建样式表时用 QPainter 渲染两枚 20×20 抗锯齿 chevron（颜色取 `n700` 令牌、2x 供 10px 显示），写入用户数据目录 `ui_glyphs/`（不可写则回退系统临时目录，再不行就静默放弃、不影响启动），再用绝对路径注入 QSS 的 `::up-arrow / ::down-arrow / QComboBox::down-arrow`。

**关键约束**：按钮宽 16px、`padding-right: 18px`。首轮取 20/26px 触发了 16 条 A03（spinbox 内 `QLineEdit` 被压到 27px < 最小 37px），已收窄到不越界的值。

### 2.2 真值复核页按钮拉满（`radar_tool/compare_analysis.py`）

`绘制原始数据 / 应用过滤 / 清除过滤 / 加载雷达数据 / 加载雷达列名 / 加载真值数据 / 预览已加载数据` 统一
`QSizePolicy.Maximum`，并在 `QGridLayout` 里显式 `Qt.AlignLeft`，避免最大策略导致的居中留白。

## 3. 验证

| 门禁 | 结果 |
|---|---|
| 几何审计（两档，24 页） | **0 error / 10 warn** —— 与基线完全一致，warn 未增加 |
| UI 相关测试（fonts/audit_a13/layout_primitives） | 25 passed |
| 面板子集（qt_panels + truth_review_panel） | 24 passed / 7 failed |
| **失败归因** | `git stash` 后同一子集仍为 **24 passed / 7 failed**，逐条相同 → 7 条是沙箱不允许 `chmod` 导致 `tempfile` 清理报 `PermissionError`，与本次改动无关 |
| 样张对比 | `evidence/before_truth_1280.png` → `after_truth_1280.png`；箭头见 `before_spin_zoom.png` → `after_spin_zoom.png` |

> 说明：本机沙箱拒绝 `%TEMP%` 下的 chmod，全量 pytest 无法在此环境跑绿；这条在快照文档 §9 坑 7 已有记载，属环境问题非代码问题。

## 4. 明确不改的项（及原因）

| 项 | 原因 |
|---|---|
| 圆角 `rCard/rBtn` 4→10/8px | 令牌是冻结项；属全库视觉参数变更，需单独立项并全量重跑基线 |
| QSS 增加 `font-*` | 违反模块约定（字体只走 `make_font`），会回退字体发虚修复 |
| 图表色板 `chart1–8` | 与 `app_config` 已对齐；替换会改动批次导出 9 图基线 |
| 10 条 A11（配置栏滚动） | 需 `CollapsibleSection + fit_sections`，属结构改造，不在"修复"范围 |
| 首页/频谱的卡片化改版 | 属重新设计，非缺陷修复 |

## 5. 变更清单

```
radar_tool/compare_analysis.py |  19 +++++--
radar_tool/ui_theme.py         | 124 ++++++++++++++++++++++++++++++++++++++++-
2 files changed, 135 insertions(+), 8 deletions(-)
```

未提交、未 add（工作区保持可回退）。
