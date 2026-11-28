# UI 布局重置方案 v2（评审稿）

> 项目：`portable-radar-toolbox` v2.0.0 · PyQt5 5.15 / QSS / Fusion
> 关系：在《布局重构-第二步布局规范》之上补「页面骨架 / 高度收敛 / 自动审计」三章。
> **不推翻已冻结项**：配色、字体族与字号、圆角、图标、业务逻辑、数据流、组件对外 API。
> 状态：仅方案，未修改任何代码。

---

## 0. v2 相对上一版改了什么

上一版（口头方案）有三处过度设计。按实测数据复核后，v2 全部砍掉：

| 上一版 | 问题 | v2 结论 |
|---|---|---|
| 窄屏改为上下堆叠 | 640 高时 body 只有约 484px，堆叠必然逼出整页滚动，直接违背你的约束 | **任何宽度都不堆叠**；靠栏最小宽 + 右栏可折叠解决 |
| 左右栏改成抽屉浮层 | 1024 宽下所有页面的栏最小宽其实都放得下（见 §4 证明表），抽屉没有收益，只增加重绘/焦点/层级风险 | **不引入抽屉** |
| 通用 `TabStrip` 替换所有页签 | 全项目只有「数据真值复核」10 个视图超预算，其余页最多 4 个 | 只做 **一个 `ViewSwitcher`**，仅用于该页 |

同时修正了三处判断：

1. **栏宽不是当前主因**。《第二步规范》§6.3 已证明 927px 内容宽下 10 个页面的 splitter 最小宽全部放得下；现在坏的是**栏内部**（一行塞 4 个下拉）、**页签**、**写死高度**、**页面骨架**。
2. **不能用 token 估算控件高度**。矩阵表 `setMaximumHeight(140)` 之所以裁掉第 4 行，是表头实测约 32px、行高实测约 28px，实际需要约 146px，不是 `30 + 4×26 = 134`。
3. **标题已经有唯一来源**。`main_window._workspace_title` 始终显示当前页名，面板里的 `PageHeader` 是重复标题，直接删，不要新增。

---

## 1. 约束与验收口径

### 1.1 用户已定约束

- 页面高度不足时**不使用整页纵向滚动**，改用折叠。
- 不改功能入口数量、不改文案、不删功能。
- 保持现有测试依赖的属性名（`result_text` / `metrics_table` / `compare_splitter` / `tabs_cmp_results` / `plot_tabs` / `workspace_tabs` / `game_tabs` / `nav_list` / `frame_table` 等）。

### 1.2 验收尺寸

| 场景 | 尺寸 | 用途 |
|---|---|---|
| 压力宽度 | 页面内容宽 **927px**（960 − 页根 32 − handle 1） | 沿用《第二步规范》§6.3 口径 |
| 最小窗口 | **1024×640** | `MainWindow.setMinimumSize` 现状 |
| 默认窗口 | **1280×800** | 当前默认，主验收 |
| 当前机器 | 2880×1800 @175% → 逻辑 **1646×1029**，DPR 1.75 | 真实使用环境 |
| 高 DPI | 100% / 125% / 175% / 200% | 字体与几何抽检 |

### 1.3 滚动的边界（必须写清楚）

| 区域 | 是否允许纵向滚动 |
|---|---|
| 页面根 | **禁止** |
| 左/右配置栏 | 允许，但必须先用折叠收敛；仍溢出才出现**有界滚动条** |
| 表格 / 列表 / 树 | 允许（这是控件自身滚动） |
| 试验记录的文档编辑器 | 允许（编辑器语义） |
| 绘图画布 | 不允许滚动，必须有最小高度 |

审计通过 `boundedPane` / `boundedEditor` 属性区分“有界滚动”和“整页滚动”。

---

## 2. 事实校正：剩余问题只有四类

| 类别 | 实测证据 | 影响页面 |
|---|---|---|
| A. 单行塞太多控件 | 坐标账本查询行 4 个下拉被压到 **30~52px**（最小需 146px） | 坐标账本，可能还有校正/格式转换的个别行 |
| B. 页签超宽 | 真值复核 10 个页签需 **908px**，1280 下右栏只有 **559px**，3 个被藏 | 数据真值复核 |
| C. 写死高度与实测不符 | 矩阵表 140px vs 实测需约 146px | 坐标账本；其它限高表格需复查 |
| D. 缺少页面骨架 | 标题重复、状态重复、空态各页不同、顶栏组框纵向 Expanding | 全部页面 |

**不是问题**：splitter 的最小宽总预算。927px 下 10 页全部放得下（见 §4.2）。

---

## 3. 九条不变量（每条都可机检）

| ID | 不变量 | 检查方式 |
|---|---|---|
| I1 | 页面根不出现纵向滚动条 | 页面根子树内 `QScrollArea` 垂直条可见且无 `boundedPane` 属性 → 违规 |
| I2 | 可见交互控件宽度不小于 `minimumSizeHint().width() - 2` | 遍历 `QComboBox/QLineEdit/QAbstractSpinBox/QPushButton` |
| I3 | 页签条不出现滚动箭头 | `bar.count() > 1 and bar.sizeHint().width() > bar.width() + 2` |
| I4 | 文本不被裁切 | 仅对非换行、非富文本、无 pixmap 的 `QLabel`；缺口 ≥3px 才算违规 |
| I5 | 子控件不越界、同父可见兄弟不重叠 | 父 `contentsRect` + 两两相交检测（排除弹出层/滚动视口） |
| I6 | 表格高度 = 表头实测 + 行数×行高实测 + 边框 | 直接读 `horizontalHeader().height()` / `verticalHeader().defaultSectionSize()` |
| I7 | 页面标题只出现一次 | 工作区栏可见时，面板内 `pageTitle` 可见 → 违规 |
| I8 | 状态消息只来自状态栏 | 面板根级 `status_label` 可见且无 `inlineStatus` 属性 → 警告 |
| I9 | 折叠后配置栏不出现纵向滚动条 | 配置栏垂直条可见 → 违规（说明收敛没做完） |

> I7/I8 先做“警告”，迁移完成后再升“错误”，避免一次性红屏。

---

## 4. 尺寸与预算

### 4.1 令牌（只增不改，落在 `ui_theme.SIZES_PX`）

| 键 | 值 | 用途 |
|---|---:|---|
| `collapsibleHeaderH` | 32 | 折叠区收起后的标题行高 |
| `paneMaxW` | 320 | 左配置栏默认上限（`navW` 216 继续用于首页/计算器导航） |
| `viewListW` | 168 | 真值复核左侧视图列表宽 |
| `contentMinW` | 480 | 主内容区最小宽（图表/结果） |
| `plotMinH` | 320 | 绘图画布最小高 |
| `formMaxW` | 560 | 表单容器最大宽（超过即留白，不再拉满） |
| `tableFitPad` | 4 | 表格限高的边框补偿 |

**同时修一个已有矛盾**：`SIZES_PX['tableRowH']` 是 26，但《第二步规范》写 28。以实测为准统一为 **28**，并在建表时 `verticalHeader().setDefaultSectionSize(28)`，否则“表头固定”永远差 2px/行。

### 4.2 宽度证明：不需要抽屉，也不需要堆叠

内容宽 927px 时各页最小宽合计：

| 页面 | 左 | 中/主 | 右 | 合计（含 2×6 handle） | 结论 |
|---|---:|---:|---:|---:|---|
| 数据可视化 | 320 | 480 | — | 812 | 余 115 |
| 数据真值复核 | 432 | 480 | — | 924 | 余 3 |
| 干涉仪仿真 | 360 | 480 | — | 852 | 余 75 |
| 测向校正 | 400 | 480 | — | 892 | 余 35 |
| 阵列设计 | 340 | 480 | — | 832 | 余 95 |
| 指标计算器 | 导航 180 | 表单 424 | 结果 300 | 916 | 余 11 |
| 格式转换 | 440 | 440 | — | 892 | 余 35 |
| 频谱分析 | 340 | 480 | — | 832 | 余 95 |
| 校验计算 | 380 | 480 | — | 872 | 余 55 |
| 试验记录 | 200 | 440 | 260 | 912 | 余 15 |
| 坐标账本 | 200 | 360 | 240 | 812 | 余 115 |

结论：**宽度方向全部通过**。真值复核与指标计算器余量很小，必须用审计锁死，防止后续加控件又溢出。

### 4.3 高度预算（640 窗口）

```
640（窗口）
− 26（状态栏 hStatus）
− 54（工作区栏：按钮 38 + 上下 sp4 16）
= 560
− 32（页根上下 sp6）
= 528  ← body 可用高度
```

- 有操作条（36px + 8 间距）：内容区 **484px**。
- 绘图页最小构成：工具条 32 + 画布 320 + 图注 24 + 间距 16 = **392px**，可放进 484。
- 表单页最小构成：6 行 × 32 + 5 × 8 + 内边距 32 = **264px**，可放进 484。
- 堆叠两个 320 高区块需要 640+，**放不下**——再次确认不能上下堆叠。

### 4.4 高度收敛：按实测高度，不按固定数量

不做“最多展开 2 个”的硬规则，因为各页分组高度差异很大（数据可视化 5 组约 688px，刚好等于默认窗口 body 高度，任何字体增长都会裁掉最后一组）。

`CollapsibleSection` 增加 `priority`（数字越小越重要），`PageScaffold` 在首次显示和窗口变矮时执行：

```python
def fit_sections(sections, available_h, gap=8):
    """只在放不下时收起低优先级分组；只收不放。"""
    total = sum(s.current_height_hint() for s in sections) + gap * (len(sections) - 1)
    if total <= available_h:
        return
    for section in sorted(sections, key=lambda s: s.priority, reverse=True):
        if not section.is_expanded() or section.user_locked:
            continue
        total -= section.expanded_height_hint() - section.header_height()
        section.set_expanded(False)
        if total <= available_h:
            break
```

规则：

- **只收不放**：窗口变高不自动展开，避免布局跳动。
- 用户手动展开后 `user_locked = True`，本次会话不再自动收起；该栏出现有界滚动条属于用户选择。
- 首次显示用 `QTimer.singleShot(0, ...)`，避免读到 0 尺寸。
- 阈值留 8px 余量，防止 DPI 取整来回抖动。

---

## 5. 组件规格

所有几何计算仍只落在 `radar_tool/ui_layout.py`；组合控件新增 `radar_tool/ui_containers.py`，页面只组装，不自己写 `setSizes` / 固定宽高。

### 5.1 `FlowLayout`（放在 `ui_layout.py`）

替代 `wrap_buttons` 的固定列网格。

```python
class FlowLayout(QLayout):
    def __init__(self, parent=None, margin=0,
                 h_spacing=SPACING_PX['sp4'], v_spacing=SPACING_PX['sp2']): ...
    def addWidget(self, widget): ...          # 保持 sizeHint 宽，不拉伸
    def heightForWidth(self, width) -> int: ...
    def hasHeightForWidth(self) -> bool: return True
```

行为：

- 按钮宽度 = `max(sizeHint().width(), BTN_MIN_W)`，**绝不均分整行**。
- 宽度不够自动换行，容器高度随行数变化。
- 用于：坐标账本 9 个工具栏按钮、数据可视化数据控制/绘图控制、各页“更多”菜单行。

验收：927px 下坐标账本 9 个按钮一行放下（约 874px）；1024 窗口下若换 2 行，第二行不得只剩 1 个孤立按钮（按整行重新分配换行点）。

### 5.2 `CollapsibleSection`（`ui_containers.py`）

```python
class CollapsibleSection(QWidget):
    toggled = pyqtSignal(bool)
    def __init__(self, title, *, content=None, expanded=True,
                 priority=50, summary='', persist_key=None, parent=None): ...
    def set_expanded(self, expanded, *, user=False): ...
    def is_expanded(self) -> bool: ...
    def set_summary(self, text): ...           # 收起时显示摘要
    def expanded_height_hint(self) -> int: ...
    def header_height(self) -> int: ...
```

规则：

- 收起高度 = `collapsibleHeaderH`（32px）。
- 标题行：箭头 + 标题 + 右对齐摘要（`ElideRight`，tooltip 全文）。
- 无动画，避免布局抖动。
- `persist_key` 可选；持久化走 `settings_store.settings`，键 `ui/sections/{page}/{key}`。
- 环境变量 `RADAR_TOOLBOX_UI_PERSIST=0` 时禁用持久化，测试用。
- 新 QSS 对象名：`collapsibleSection` / `collapsibleHeader` / `collapsibleSummary`；字体角色 `sectionTitle` / `sectionSummary`。

### 5.3 `PageScaffold`（`ui_containers.py`）

```python
class PageScaffold(QWidget):
    def __init__(self, *, actions=None, parent=None): ...
    def add_action(self, widget, *, overflow=False): ...
    def set_left(self, widget, *, min_w, max_w, collapsible=False): ...
    def set_main(self, widget, *, min_w=480): ...
    def set_right(self, widget, *, min_w=240, max_w=320,
                  collapsible=True, expanded=True): ...
    def fit_to(self, width, height): ...       # 断点 + 高度收敛入口
```

规则：

- **不渲染页面标题**；标题由 `main_window._workspace_title` 承担。
- 操作条仅在存在 action 时创建（36px），否则零高度。
- 三栏用 `QSplitter`，栏宽一律 `split_panes(weights, mins)`；禁止 `setSizes`。
- 右栏可折叠：`<1280` 默认收起，标题旁提供“属性/辅助区”切换按钮。
- `fit_to()` 只做三件事：切紧凑文案、收右栏、`fit_sections()`；**不堆叠、不抽屉**。

### 5.4 `ViewSwitcher`（`ui_containers.py`）

只替换真值复核的 10 视图页签。

```python
class ViewSwitcher(QWidget):
    currentChanged = pyqtSignal(int)
    def add_view(self, widget, title): ...
    def set_mode(self, mode): ...   # 'list' | 'combo'
    def set_current_index(self, index): ...
```

规则：

- 右栏 ≥720px：左侧 `QListWidget`（168px）+ 右侧 `QStackedWidget`。
- 右栏 <720px：顶部 `QComboBox` + `QStackedWidget`。
- 切换阈值带 24px 滞回，避免拖动窗口时来回切。
- 保留 `tabs_cmp_results` 属性名？**不能**——测试没锁它，但 `compare_analysis` 内部多处引用。做法：`ViewSwitcher` 暴露 `count()/widget(i)/setCurrentIndex()` 且面板保留 `self.tabs_cmp_results = switcher` 的兼容别名（鸭子类型），把改动面压到最小。

### 5.5 表格限高：`fit_table_rows()`（`ui_layout.py`）

```python
def fit_table_rows(table, rows=None, *, pad=SIZES_PX['tableFitPad']):
    """按实测表头/行高锁死高度；rows=None 表示当前 rowCount。"""
```

实现要点：

1. 先 `table.verticalHeader().setDefaultSectionSize(SIZES_PX['tableRowH'])`；
2. 读 `horizontalHeader().height()` 与 `defaultSectionSize()`；
3. 高度 = 表头 + rows × 行高 + `2 * frameWidth()` + pad；
4. 同时 `setMinimumHeight` / `setMaximumHeight`；
5. 填充数据后调用；首次显示尺寸为 0 时用 `QTimer.singleShot(0, ...)` 重算一次。

坐标账本矩阵表改为 `fit_table_rows(self.matrix_table, 4)`，删除 `setMaximumHeight(140)`。

### 5.6 表单容器：不新增类

- 保留 `QGridLayout + sync_form_label_width + limit_input_widths`。
- 新增一个 4 行辅助函数 `left_aligned_form(container, *, max_w=560)`：设置 `QSizePolicy.Maximum/Preferred`、`setMaximumWidth`、外层加尾部 `addStretch(1)`。
- **不做“标签在上”的降级模式**：最小窗口 1024 下所有栏都 ≥360，标签+控件放得下；多一个模式只会多一类 bug。

### 5.7 空态：复用现有 `EmptyState`

- 坐标账本右栏两个空 `QPlainTextEdit` 改为 `EmptyState`（“选择左侧节点查看属性” / “运行查询后显示结论”）。
- 结论区在无内容时隐藏，不再保留半屏空白。
- 列表空态统一 `hug_list_height`（已有，空态 72px），覆盖数据可视化三个列表。

---

## 6. 缺陷 → 规则 → 验收（追溯表）

| # | 页面 | 实测缺陷 | 根因 | 修复 | 验收 |
|---|---|---|---|---|---|
| 1 | 坐标账本 | 查询行下拉 30~52px | 单行 4 字段 + 2 按钮 | 2×2 表单栅格 + 操作行 | I2 通过 |
| 2 | 坐标账本 | 9 按钮被拉成 5 列巨宽 | `QGridLayout` 均分剩余宽 | `FlowLayout` | 按钮宽 ≥ sizeHint；927 下不孤立换行 |
| 3 | 坐标账本 | 矩阵表第 4 行被裁 | 写死 140 < 实测 146 | `fit_table_rows(..., 4)` | I6 通过 |
| 4 | 坐标账本 | 右栏两块大空白 | 空 `QPlainTextEdit` | `EmptyState` + 空时隐藏 | 无 >120px 空白框 |
| 5 | 坐标账本 | 状态消息出现两次 | 面板 QLabel + 状态栏 | 只留状态栏 | I8 通过 |
| 6 | 真值复核 | 10 页签需 908 > 559 | `QTabBar` 不换行 | `ViewSwitcher` 列表/下拉 | I3 通过 |
| 7 | 真值复核 | 画布偏小 | `[3,2]` 权重 | `[2,3]` + mins `[432,480]` | 画布 ≥480 |
| 8 | 指标计算器 | 表单漂在中间、大片死区 | 表单容器拉满整行 | `left_aligned_form(max_w=560)` | 右侧留白 ≤ 1 个 gutter |
| 9 | 指标计算器 | 标题重复 | 面板 `PageHeader` | 删除，只用工作区栏 | I7 通过 |
| 10 | 数据可视化 | 顶栏约 100px 无效空白 | 组框纵向 Expanding | `QSizePolicy.Maximum` + 操作条合并 | 顶栏 ≤76px |
| 11 | 数据可视化 | 左栏最后一组被裁 | 5 组约 688px = body 高度 | `fit_sections` 自动收起范围/过滤 | 左栏无纵向滚动条 |
| 12 | 数据可视化 | 空列表占 100+px | 列表 Expanding | `hug_list_height` 全量应用 | 空列表 ≤72px |
| 13 | 干涉仪 | 3D 标题被工具条压住 | 外部工具条 + 轴标题抢位 | 标题写入 axes；工具条独立行 | I5 无重叠 |
| 14 | 全部 | 页边距/栏比例/空态不一致 | 各页自拼骨架 | `PageScaffold` | 结构审计通过 |
| 15 | 多页 | 表头被截 | `fit_columns` 未全量接入 | 接入 + I4/I6 | 表头无缺口 |
| 16 | 全部 | 控件高度 28/30/32/34 混用 | 无统一 token | QSS 统一 `hSm/hMd/hLg` | 抽样高度 ∈ {28,32,36} |

---

## 7. 逐页蓝图

约定：
- 「折叠默认」只列需要折叠的组；其余保持普通 `QGroupBox`。
- 「保留属性」只列测试或其它模块直接引用的名字。
- 所有页面统一 `PageScaffold`，页根边距 `(16,16,16,16)`，栏间距 `sp4`。

| 页面 | 左 | 主 | 右 | 折叠默认 | 断点行为 | 保留属性 |
|---|---|---|---|---|---|---|
| 数据可视化 | 320~360 | 绘图+统计 | — | 范围/过滤收起；数据集、参数、绘图项展开 | <720 高：绘图设置收进折叠；统计框默认收起 | `workspace_tabs` `plot_tabs` `list_datasets` |
| 数据真值复核 | 432 | 视图+画布 | — | 预处理/对齐收起；数据、映射展开 | 右栏 <720：视图切下拉；<1280 右栏无 | `compare_splitter` `tabs_cmp_results` |
| 干涉仪仿真 | 360~400 | 视图区 | — | 目标信号收起 | 视图 ≤4 用页签；<520 宽切下拉 | `result_tabs` |
| 测向校正 | 400 | 结果区 | — | 批量/对比收起 | 结果页签 ≤3 保持页签 | `metrics_table` |
| 阵列设计 | 340~380 | 图+表 | — | 扫描/模板收起 | 页签 ≤3 | `custom_coords_table` |
| 指标计算器 | 导航 180~216 | 表单 ≤560 + 结果 ≥300 | — | 高级参数按计算器收起 | <1100 结果卡移到表单右下方同列 | `nav_list` `result_text` |
| 格式转换 | 440 | 预览/结果 440 | — | 选项收起 | 无 | `frame_table` |
| 频谱分析 | 340~380 | 视图区 | — | 显示选项收起 | 视图 2 个保持页签 | `result_tabs` |
| 校验计算 | 380 | 结果 | — | 选项收起 | 无 | — |
| 试验记录 | 树 200~220 | 编辑器 440 | 预览 260 | 元数据/模板收起 | <1100 预览收起；编辑器有界滚动 | `page_edit` |
| 坐标账本 | 200~240 | 360~ | 240~280 | 无（查询本身是子页） | 查询 2×2；右栏 <1200 默认收起 | `matrix_table` `budget_table` `tabs` |
| 首页 | 分类 200~216 | 卡片网格 | — | — | 4/3/2 列；搜索 ≤560 | — |
| 摸鱼游戏 | — | 页签 | — | — | 仅套骨架 | `game_tabs` |

### 7.1 坐标账本（样板页）

```
操作条：[打开] [保存] [新建] [模板] [更多▾]     ← FlowLayout，内容定宽
┌ 账本结构 240 ┬ 查询 / 矢量 / 复核 / 3D ┬ 属性 280 ┐
│ 视图 [层级树]│ ┌ 源系 [____]  目标系 [____] ┐│ 空态：选择节点 │
│ 树           │ └ 状态 [____]  策略   [____] ┘│              │
│              │ [查询变换] [误差预算]          │              │
│              │ 齐次矩阵（4 行完整）            │ 结论区（空时隐藏）│
│              │ 误差预算表（内部滚动）          │              │
└──────────────┴───────────────────────────────┴──────────────┘
状态：只由主窗口状态栏显示
```

- 「更多」收纳：另存为、批量导入 CSV、删除选中记录。打开/新建/模板/保存保持可见。
- 查询行从 1×4 改为 2×2，每个下拉最小 146px。
- 矩阵表 4 行完整显示；误差预算表 6 行后内部滚动。

### 7.2 数据真值复核

```
┌ 配置 432 ────────┬ 视图 168 ┬ 画布 ≥480 ────────┐
│ 数据导入（开）    │ 原始数据 │                    │
│ 字段映射（开）    │ 截取前后 │    FigureCanvas    │
│ 预处理（收）      │ GPS 插值 │                    │
│ 对齐参数（收）    │ …        │                    │
└──────────────────┴──────────┴────────────────────┘
```

- 视图列表 10 项可滚动；统计结果作为第 10 项。
- `[2,3]` 权重、mins `[432,480]`。
- 右栏 <720：视图列表变顶部下拉；画布拿回 168px。

### 7.3 数据可视化

- 顶栏两行合并为一个操作条 + 一个「绘图设置」折叠区。
- 左栏 5 组：已加载数据集（开）、数据范围（收）、数据过滤（收）、选择参数（开）、当前绘图项（开）。
- 左栏出现纵向滚动条即视为失败（`fit_sections` 负责收敛）。
- 统计框 `txt_stats` 保持 150px 上限，默认随图显示；高度 <720 时默认收起。

### 7.4 干涉仪仿真

- 左栏：阵列配置（开）、信号参数（开）、目标信号（收）。
- 右侧 4 视图：阵列布局 / 空间谱 / ESPRIT / 蒙特卡洛。
- 3D 标题用 `ax.set_title(..., pad=...)` 放在画布内部；外部工具条单独一行，不与标题抢位。
- 目标表最小 150px，超出内部滚动。

### 7.5 指标计算器

```
┌ 导航 180 ┬ 表单（≤560） ┬ 结果卡（≥300） ┐
│ 天线      │ 标签 96 右对齐 │ L1 主结果      │
│ 雷达      │ 控件 ≤320     │ L2 徽章         │
│ 链路      │               │ L3 参数表       │
└───────────┴───────────────┴─────────────────┘
```

- 删除输入区 `QScrollArea`，改为按计算器分组的折叠区（每组 4~8 行，放得下）。
- 表单容器限宽 560、靠左；多余宽度留给结果卡，不再形成右侧死区。
- 结果卡保持现有四态 API 不变。

### 7.6 试验记录

- 三栏：章节树 200 / 编辑器 440 / 预览 260。
- 编辑器保留有界滚动（文档语义），章节切换时滚回顶部。
- 预览 <1100 宽默认收起，操作条提供切换。
- Word 导出逻辑不动。

---

## 8. 审计与门禁

### 8.1 工具

- 逻辑：`radar_tool/ui_audit.py`
- CLI：`scripts/ui_audit.py`
- 输出：`artifacts/ui_audit/report.json` + `report.md`
- 退出码：有 error → 1；仅 warning → 0

```bash
# 全量（Windows，真实字体）
.venv-build\Scripts\python.exe scripts\ui_audit.py --sizes 960x640,1280x800 --dpr auto

# CI（结构规则，font-independent）
python scripts/ui_audit.py --mode structural --sizes 1024x640,1280x800
```

### 8.2 规则集

| ID | 级别 | 规则 |
|---|---|---|
| A01 | error | 页面根出现纵向滚动条 |
| A02 | error | 非表格/列表/文本区出现横向滚动条 |
| A03 | error | 交互控件宽 < `minimumSizeHint - 2` |
| A04 | error | 页签 `sizeHint > width + 2` |
| A05 | error | 同父可见兄弟控件重叠 |
| A06 | error | 子控件超出父 `contentsRect`（排除视口/弹出层） |
| A07 | error | 表格高度不足以显示声明行数 |
| A08 | error | splitter 栏宽 < 该栏 `minimumWidth` |
| A09 | warn | 面板内出现与工作区栏重复的标题 |
| A10 | warn | 面板内根级状态标签可见 |
| A11 | warn | 配置栏出现纵向滚动条（收敛未完成） |
| A12 | warn | 控件高度不在 {28,32,36} 白名单 |

### 8.3 误报控制（吸取上一轮教训）

- 标签裁切用 `contentsRect().width()`，缺口 ≥3px 才报；
- 排除 `QComboBox` 弹出列表、`QMenu`、`QToolTip`、滚动条、`QLineEdit` 内部子控件；
- 表格表头裁切只按 `fit_columns_to_content` 的同一公式判定；
- 未显示（`isVisible() == False`）的控件不参与几何判定；
- 只对当前页 `feature_tabs.currentWidget()` 做审计，避免懒加载占位页误报。

### 8.4 门禁

| 阶段 | 门禁 |
|---|---|
| 每个 PR | 该页在 960×640 / 1280×800 下 **0 error**；warning 不增加 |
| 合并前 | `pytest -q -W error` 全绿（当前基线 339 passed, 1 skipped） |
| 发布前 | `--mode full` 全页 0 error；100%/175% 各一轮人工截图 |
| 不做 | 像素级截图 diff 进 CI（跨机器字体差异必然误报） |

---

## 9. 测试矩阵

| 文件 | 覆盖 | 关键断言 |
|---|---|---|
| `tests/test_ui_layout_flow.py` | FlowLayout | `heightForWidth` 随宽度递增；按钮宽 ≥ `sizeHint`；927px 下 9 按钮行数 ≤2 |
| `tests/test_ui_layout_collapse.py` | CollapsibleSection / `fit_sections` | 收起高 = 32；只收不放；`user_locked` 生效；持久化可关 |
| `tests/test_ui_layout_table.py` | `fit_table_rows` | 4 行矩阵表高度 ≥ 表头+4 行；不出现垂直滚动条；第 4 行可见 |
| `tests/test_ui_layout_switcher.py` | ViewSwitcher | 10 视图在 559px 切下拉；在 720px 切列表；滞回不抖动 |
| `tests/test_ui_audit.py` | 审计冒烟 | 坐标账本 + 真值复核 × 2 尺寸，0 error |
| `scripts/ui_audit.py --all` | 全量（手动/发布） | 11 页 × 2 尺寸 × 2 DPI |

测试注意：

- `conftest.py` 增加 `RADAR_TOOLBOX_UI_PERSIST=0`，避免 QSettings 污染导致顺序依赖。
- 现有 `test_array_param_calc.py` 的 `isHidden()` 断言与折叠无关，不会受影响（折叠隐藏的是父容器）。
- 不新增 `isVisible()` 断言，避免与懒加载/折叠耦合。

---

## 10. 实施计划

| 阶段 | 内容 | 产出 | 工时（人日） |
|---|---|---|---:|
| P0 | `ui_audit` 规则 + 基线报告（只报不改） | 11 页缺陷清单，与 §6 对齐 | 1.5 |
| P1 | `FlowLayout`、`fit_table_rows`、令牌、`fit_sections` | 基元 + 单测，不动页面 | 1.0 |
| P2 | `CollapsibleSection`、`PageScaffold`、`ViewSwitcher` | 容器 + 单测 | 1.5 |
| P3 | 试点：坐标账本、真值复核、指标计算器 | 3 页审计 0 error | 2.5 |
| P4 | 数据可视化、干涉仪 | 2 页审计 0 error | 2.0 |
| P5 | 校正、阵列、频谱、校验、格式转换 | 5 页审计 0 error | 2.5 |
| P6 | 试验记录、首页、游戏、文档与截图 | 全量 0 error + 文档 | 2.0 |
| **合计** | | | **13（区间 11~16）** |

### PR 拆分（每 PR 可独立回滚）

1. `audit: 新增 UI 几何审计与基线报告`（不改 UI）
2. `layout: FlowLayout + 表格限高 + 折叠收敛基元`
3. `layout: 容器三件套 + 坐标账本试点`
4. `layout: 真值复核 + 指标计算器`
5. `layout: 数据可视化 + 干涉仪`
6. `layout: 其余五页 + 试验记录/首页 + 文档`

每个 PR 的描述必须附：改动页、960/1280 两档审计前后 error/warning 数、截图路径。

---

## 11. 风险与回滚

| 风险 | 表现 | 缓解 |
|---|---|---|
| 自动收起误伤 | 用户正填参数，窗口一缩参数被收走 | 用户手动展开后 `user_locked`；只在“变矮”时触发；收起的组显示摘要 |
| 折叠导致找不到功能 | 高级项被藏 | 操作条提供“全部展开”；摘要显示当前值；宽屏默认展开更多 |
| QSettings 污染测试 | 用例顺序相关 | `RADAR_TOOLBOX_UI_PERSIST=0` |
| 表高测量为 0 | 首次显示高度不对 | token 兜底 + `singleShot(0)` 重算 |
| 审计误报 | 又是“修不动” | 2px 容差、排除弹出层、先 warn 后 error |
| 字体/DPI 差异 | CI 与本地结果不同 | CI 只跑 structural 规则；full 在 Windows 发布门禁跑 |
| 改动面扩散 | 11 页同时动 | 严格按 PR 顺序，单页单验收 |

回滚：容器与页面改动分离在两个 PR 层；任一页出问题，只回滚该页的迁移提交，基元保留。

---

## 12. 明确不做

1. 不引入整页 `QScrollArea`。
2. 不做上下堆叠、抽屉、浮层。
3. 不替换所有 `QTabWidget`；只处理真值复核 10 视图。
4. 不重写所有表单；只修压缩行与容器宽度。
5. 不改业务逻辑、数据流、导出模板、字体方案。
6. 不做像素级截图 CI。
7. 不新增“标签在上”的窄屏表单模式。
8. 不为了布局升级 PyQt6。

---

## 13. 三个默认假设（不阻塞，如有异议请指出）

1. **最小支持窗口维持 1024×640**，不承诺 960×640 窗口；审计用 960 内容宽作为压力测试。
2. **右栏辅助区允许默认收起**（坐标账本属性区、试验记录预览），但必须有一键展开。
3. **折叠状态跨会话记忆**，用户手动展开优先于自动收起。

---

## 14. 下一步

方案确认后，第一件事只做 P0：新增审计脚本并跑出当前 11 页的完整缺陷基线（仍不改 UI 代码）。基线评审通过，再进入 P1/P2 基元与容器。
