# UI 问题解决方案：布局收口 + 字体清晰度（发虚）

> 项目：`portable-radar-toolbox` v2.0.0 · PyQt5 5.15 / QSS / Fusion
> 范围：①控件、标签、表格布局不合理；②字体发虚
> 依据：代码核对（run.py / ui_theme.py / ui_layout.py / app_config.py）+ `var/design_shots_v3/` 截图
> 前置文档：《布局重构-第一步诊断清单》《布局重构-第二步布局规范》（布局问题主体已诊断，本文补字体与收口）

---

## 摘要

| 问题 | 根因 | 方案 | 工作量 |
|---|---|---|---|
| 字体发虚 | ①QSS 大量 `font-size/font-family` 在 Qt5 高 DPI 下走 stylesheet 模糊渲染路径（QTBUG-72734/65014）；②字号用 pt，125%/150% 缩放下有效像素非整数（10pt@125%≈16.67px）；③`font-weight:600` 伪粗体；④未设 hinting；⑤matplotlib `figure.dpi:160` 固定、与屏幕 DPR 不匹配 | 字体改由 `QFont` 编程设置 + 整数像素 + 移除 QSS 字体属性 + hinting + 图表 DPR 对齐 | 中（集中在 ui_theme.py / run.py） |
| 布局不合理 | `ui_layout.py` 基座已落地但未全量收口；控件高度 4 档混用；表格列宽/tooltip/限高仍有漏网；表单区留白失控 | 按《第二步布局规范》全量收口 + 截图回归 | 中（逐面板过检） |

---

## 一、字体发虚：根因与修复

### 1.1 根因（按影响排序）

**F-1（主因）QSS 承担字体样式，命中 Qt5 高 DPI 模糊渲染路径**
`ui_theme.py` 全局 QSS 中有 60+ 处 `font-size`/`font-family`/`font-weight`。
Qt 5.15 在 `QT_ENABLE_HIGHDPI_SCALING=1` + Windows 每显示器 DPI 感知（run.py 已启用 PMv2）下，
**stylesheet 设置的字体不走 QFont 精确光栅化路径**，文本按逻辑坐标渲染后再随分数倍 DPR 放大 → 发虚。
（QTBUG-72734 / QTBUG-65014：样式表文本在高 DPI 缩放下模糊，官方修复落在 Qt6。）

**F-2 pt 字号 × 分数缩放 = 非整数像素**
`run.py:105` `setPointSize(10)`；`ui_theme.py` 字阶全部为 pt（`fs13: '10pt'` …）。
125% 缩放下 10pt → 16.67px，DirectWrite 亚像素渲染笔画粗细不均，就是肉眼的"发虚"。

**F-3 伪粗体**
QSS 大量 `font-weight: 600`。雅黑只有 Regular/Bold，600 触发合成加粗，边缘发毛。

**F-4 未设置 hinting**
程序字体未设 `setHintingPreference`，默认 DirectWrite 轻 hinting，小字号 CJK 发飘。

**F-5 图表区字体/曲线发虚（复核后降级）**
`app_config.py` `figure.dpi: 160` 写死。落实时核实：matplotlib 3.8 QtAgg 后端
（`backend_qtagg.py`）已按 `devicePixelRatio` 放大缓冲并 `setDevicePixelRatio` 回标，
嵌入图表天然对齐设备像素，**不糊**；只是字号相对偏大（160/96）。P1-4 撤销，
如需调视觉密度再立项。

### 1.2 修复方案

**P0-1 字体迁出 QSS，统一 `QFont` 编程设置**（治本，解决 F-1）
- `ui_theme.py` 的 QSS **删除所有 `font-family` / `font-size`**（`font-weight` 一并迁出），QSS 只管颜色/边框/间距/圆角。
- 新增 `ui_theme.font_px(pt)`：`px = round(pt * 96 / 72)`，字阶全部落到**整数像素**（12/13/14/16/20/26…）。
- 新增 `ui_theme.apply_font(widget, role)`（role: `body`/`title`/`caption`/`mono`/`value`），面板按角色调用，替代 QSS 字阶。
- `run.py` 基座字体：

```python
from PyQt5.QtGui import QFont
f = QFont('Microsoft YaHei UI')
f.setPixelSize(font_px(10))                      # 整数像素
f.setHintingPreference(QFont.PreferVerticalHinting)  # CJK 小字号更实
app.setFont(f)
```

**P0-2 字阶整数像素化**（解决 F-2）
- `TOKENS_LIGHT` 的 `fs*` 从 pt 改为按 `font_px()` 换算的整数 px；等宽值（结果大数字）用 `Consolas/Cascadia Mono` 同样整数像素。
- 保留旧键名，仅改值来源，面板零改动（与既有 token 重构同思路）。

**P0-3 粗体统一 700**（解决 F-3）
- QSS/代码中 `font-weight: 600` → `QFont.Bold`（700）；QSS 保留的 `font-weight: bold` 写法仅在不触发合成加粗的控件使用。

**P1-4 图表 DPR 对齐**（解决 F-5）
- canvas 创建处统一：`figure.set_dpi(96 * screen().devicePixelRatio())`，嵌入显示清晰；导出路径仍用 `savefig.dpi=300/600`（paper profile 不变）。
- 复用 `ui_theme` 已有 DPR 读取（:1161），禁止再写死 `dpi=100/110/120` 字面量。

**P1-5 显式缩放策略**
- `QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)`
  （Qt 5.14+，与现有 `QT_ENABLE_HIGHDPI_SCALING` 配套显式化，避免版本差异回退到 Round。）

**不建议**：为发虚去升级 PyQt6（Qt6 文本渲染确实更好，但迁移面 20k 行 + pyvistaqt/matplotlib 后端，另立项）；
不建议关闭高 DPI 缩放（100% 下清晰、125% 下整体位图拉伸更糊）。

### 1.3 验证

1. 同一台机 Windows 缩放 100% / 125% / 150% 各出一轮 `scripts/ui_shots.py` 截图，对比修复前后文字边缘（100% 清晰而 125% 糊 = 坐实 F-1/F-2；全程糊 = 查系统 ClearType/缩放设置）。
2. `tests/` 增补：`font_px` 整数性、QSS 不再含 `font-size`（正则断言）、`app.font().pixelSize()` 为整数。
3. 现有 `tests/test_app_config_fonts.py` 只覆盖 matplotlib 字体链，保持通过。

---

## 二、布局收口：现状与方案

### 2.1 现状（已核实）

已落地：`ui_layout.py`（`sync_form_label_width` / `fit_columns_to_content` / `fill_tooltip` /
`split_panes` / `toggle_grid_row` / `wrap_buttons` / `ResponsiveSplitMixin`）已在
calc_ui / calibration / interferometer / coord_ledger / compare / format_conversion 等主面板接入。

残留（截图 `wide_05` 等 + 诊断清单 D 系列）：
1. **表单区大面积死空白**（指示计算器右下整块灰区），视觉重心散；
2. **控件高度 4 档**（28/30/32/34）未收敛到 `hSm/hMd/hLg`；
3. 仍有面板未接 `sync_form_label_width`/`fit_columns_to_content`（array_designer、exp_recorder、home、game、checksum、visualization 部分表格）；
4. 工具栏按钮多的页面（坐标系账本 11 个按钮）窄窗压缩问题需 `wrap_buttons` 全量验证；
5. 标签对齐方式历史上左/右混用（D-05），需一次性统一右对齐。

### 2.2 收口方案（按《第二步布局规范》执行，不另立规范）

| 步骤 | 动作 | 出口判据 |
|---|---|---|
| L1 | 全库 grep 残留 `setFixedWidth/setSizes/Stretch/setFixedHeight/8px|10px|14px 魔法值`，逐处改 token/ui_layout | 零字面量间距；`setSizes` 仅存于 `split_panes` |
| L2 | 所有表单统一 `form_label + sync_form_label_width`；对齐方式统一右对齐 | 同页控件左缘单一竖线 |
| L3 | 表格统一 `fit_columns_to_content` + 尾列 stretch + `fill_tooltip` + `set_table_height` 限高滚动 | 表头不截断、长文本有 tooltip |
| L4 | 控件高度三档 token 化（QSS `min-height` 唯一来源）；matplotlib 导航栏 `compact_nav_toolbar` | 高度仅 28/32/36 |
| L5 | 留白与信息密度：表单区垂直压缩（结果卡上移/表单组分段），分类栏宽度上限约 200px，页边距 16px | 1024×640 无横向滚动、无大块死区 |
| L6 | 截图回归：`ui_shots.py` @ 1024×640 与 1440×900 × (100%/125%) 两档 DPI 出图对照 | 10 页 × 4 图基线入库 `var/design_shots_v4/` |

---

## 三、高星技能调研（skills.sh 生态 + GitHub 星数核验）

检索 `"ui design desktop"` / `"qt pyside pyqt gui"`；星数经 GitHub API 核验（2026-11-26）：

| 技能 | 安装量 | GitHub 星数 | 来源可信度 | 与本项目匹配度 |
|---|---|---|---|---|
| `nextlevelbuilder/ui-ux-pro-max-skill@ui-ux-pro-max` | 472.7K | **154,235**（MIT，活跃） | 高 | 中：通用 UI/UX 规范与审美，可借信息层级/间距/对比度原则；**偏 web**（react/tailwind 主题），不懂 PyQt5 |
| `github/awesome-copilot@penpot-uiux-design` | 13K | 仓库 41,568（github 官方，MIT） | 高 | 中低：设计流程向 |
| `microsoft/win-dev-skills@winui-design` | 261 | 519（microsoft 官方，MIT） | 高（官方）；星数中等 | **中高**：Windows 桌面设计规范（控件密度/布局/键盘可达性），最贴近桌面工具箱；面向 WinUI，非 Qt |
| `rknall/claude-skills@UI/UX Design Review` | 586 | **94**（个人仓库，无 license，近 1 年未更新） | **不达标**（<100 星） | 不推荐引入 |
| `oakoss/agent-skills@ui-ux-polish` | 581 | **30**（无 license） | **不达标**（<100 星） | 不推荐引入 |
| `n-n-code/n-n-code-skills@coding-guidance-qt` | 31 | — | 装机量过低 | 技术栈对口但不作主力 |
| `joey-1123/opencode-v2-skills@py-side6-gui-design` | 23 | — | 装机量过低 | 同上（PySide6 向） |
| Qt 字体渲染 / 高 DPI 专项 | 0 | — | **生态空白** | 字体发虚只能靠本方案 1.2 的代码修复 |

**建议**：
- 可选安装 `ui-ux-pro-max`（154K 星，质量可信；或用本地已装的 `oil-ui` / `product-design`）做 **布局评审辅助**，输出问题清单；
- `microsoft/win-dev-skills@winui-design` 可参考其桌面控件规范校准密度/间距（官方来源，星数中等）；
- 原列的两个评审类技能（rknall / oakoss）星数 94 / 30，低于 100 星可信线，**撤回推荐**；
- **字体发虚不靠技能**，任何设计技能都触及不了 Qt 渲染层，按第一节实施；
- 生态中无高星 PyQt/Qt 专项技能，不为对口低星技能引入不可控依赖。

---

## 五、落实情况（2026-11-26）

### 已完成：P0 字体 + P1-5（发虚根治）

| 项 | 落点 | 说明 |
|---|---|---|
| QSS 剥离全部 `font-size/font-family/font-weight` | `ui_theme.py` MAIN_STYLESHEET_TEMPLATE | 81 处声明移除，QSS 只管颜色/边框/间距 |
| `FONT_SIZES_PX` + `font_px()` + `make_font()` | `ui_theme.py` | 整数像素 + `PreferVerticalHinting`；替代 FONT_SIZES_PT |
| 角色字阶 `_ROLE_FONTS` + `role_font_for`/`apply_role_font`/`apply_font_roles` | `ui_theme.py` | 具名控件（pageTitle/resultValue/kpiValue…）+ 类级（组框标题 14 粗、表头 12 粗、TabBar/QPushButton 属性联动） |
| 动态属性字阶联动 | `repolish()` 尾部重套角色字体 | resultValue[dense/state]、categoryList[collapsed]、primary 按钮 |
| 组框加粗不传染子控件 | `apply_role_font` 继承判定 | 显式 setFont（等宽日志等）不被覆盖 |
| 显式套用点 | `ui_result_card` 各组件工厂、`home_panel.ToolCard`、`main_window`（懒加载面板/错误页/主窗） | 延迟创建组件自带 |
| 基座字体 + 缩放策略 | `run.py` | `make_font('fs13')` + `PassThrough` 显式分数缩放 |
| 散落 QFont 清理 | compare/interferometer/format_conversion/visualization/array_designer/coord_ledger/checksum | Consolas 磅值 → `make_font(mono=True)`；内联 `font-weight` 样式 → setFont |
| 回归测试 | `tests/test_ui_fonts.py` 8 例 | QSS 无 font-* 断言、整数像素、角色联动、组框隔离 |

**实现要点（踩坑记录）**：①应用级事件过滤器持悬空 sip 包装会在长会话踩堆（0xc0000374），
最终弃用过滤器改显式 `apply_font_roles`；②Polish 派发中 setFont 触发 QSS 重抛光递归炸栈；
③`QApplication.setFont(f, className)` 不影响新建控件，类级字阶只能走角色表；
④`style.polish` 会把字体重置回默认，角色字体必须在抛光**之后**套用。

**验证**：全量 302 例测试通过（1 例窗口高度按真实 13px 字体重新校准 1080→1140）；
`scripts/ui_shots.py` 真实 windows 平台截图核对首页/指标计算器/对比页布局无回归。
请在真实显示器 125%/150% 缩放下确认发虚消除。

### 布局收口（T3，本轮已落地）

| 项 | 内容 | 状态 |
|---|---|---|
| L2 标签对齐 | `sync_form_label_width` 补齐 dat2txt / checksum / exp_recorder（此前仅 5 面板接入）；exp_recorder 与 interferometer 第 2 标签列改 `form_label`；`sync_form_label_width` 本身负责右对齐+列宽统一 | ✅ |
| L3 表格 | format_conversion `data_table` 整表 Stretch → 按内容+末列 stretch（D-06）；array_designer `custom_coords_table` Interactive → ResizeToContents；全部表格填充后 `fill_tooltip`（array×2 / format×2 / task_center） | ✅ |
| L3 关键修复 | `fill_tooltip` 的 `setToolTip` 会触发 `itemChanged` → 编辑型表格循环中途重入业务槽踩堆（array_designer 实测）；`fill_tooltip` 内部改为屏蔽信号 | ✅ |
| L4 高度/工具栏 | 控件高度已由 QSS 令牌（hSm/hMd/hLg）统一；补齐漏接的 `compact_nav_toolbar` ×3（compare_analysis / interferometer MC / visualization） | ✅ |
| L1 间距值 | 按规范映射修正不合规值：页根 (16,12,16,12)→16 均齐 ×3、10→8 ×2、20→16 ×2 | ✅ |

**验证**：全量 302 例测试通过；`ui_shots` 截图复核格式转换/首页等布局正常。

**剩余（低优先）**：
- L1 全量令牌化：约百处已合规间距值（8/12/16…）写成 `SPACING_PX['sp*']` 字面引用——纯代码风格，值不变、无视觉影响；
- L5 留白优化（表单区死空白、分类栏宽度等信息密度项）+ 双档 DPI 截图基线入库 `var/design_shots_v4/`。

### 追加：窄高压叠/截断类根治（2026-11-26 二轮）

用户截图（200% 缩放 ≈ 1000×645 逻辑）实证：侧栏内容高于可用空间时，QGridLayout 把行高压到
控件最小尺寸以下，控件按最小尺寸绘制**互相覆盖**（按钮压表格/列表），组框被裁切。
复现脚本锁定同症状后修复：

| 修复 | 落点 | 说明 |
|---|---|---|
| 侧栏滚动容器 | `visualization_panel._create_left_panel`、`interferometer_sim._init_ui` 左栏 | 沿用 `compare_analysis` 的 `QScrollArea(NoFrame, 横向滚动关闭)` 模式；空间不足时滚动而非压叠/裁切 |
| 图区可读下限 | `visualization_panel._create_plot_view` `display_stack.setMinimumHeight(220)` | 防止画布被压成条状 |
| 刻度贴边裁字 | `plotting.MatplotlibCanvas.resizeEvent` 重跑 `tight_layout` | 实测空图顶格「2.0」被裁成「.0」、用户截图 Y 轴「10」裁成「U」；尺寸变化后边距未重排所致 |

**验证**：1000×645 / 1600×1030 双档截图（`artifacts/ui_check_layoutfix/`）——可视化/干涉仪
两页压叠消失、刻度完整；全量 302 例测试通过。

### 追加：可视化页密度打磨（L5 首页，2026-11-26 三轮）

「技术路线没问题、缺的是密度设计」的落地示范：

| 修复 | 落点 | 说明 |
|---|---|---|
| 空列表收高 | `ui_layout.hug_list_height`（新基元）+ 可视化 3 个列表 | QListWidget 默认 Expanding 会吃掉组内高度成大白框；空态收 72px、有行恢复弹性，随模型增删自动切换 |
| 空态统计框随内容收高 | `visualization_panel._StatsBox` | 空态从 150px 灰块收成单条；高度缓存 + `documentSizeChanged` 更新（**禁止在 sizeHint 里算 documentSize**——递归回布局会踩堆） |
| 按钮排对齐统一 | 数据范围行去双 `addStretch` | 与过滤行一致左对齐 |
| 画布尺寸变化重排 | `plotting.MatplotlibCanvas.resizeEvent` → `tight_layout` | 刻度贴边裁字根因（前轮已记） |

**踩坑记录**：此环境 PyQt5 5.15.2 绑定**没有** `QListWidget.setPlaceholderText`（Qt 5.12 API，
sip 未导出）——直接调用会使面板构建失败并连锁引发崩溃；已加 `hasattr` 兼容（空列表占位
文案在该绑定下不可用，留待换绑定/Qt6 后启用）。

### 追加：产品级 UX 评审落实（2026-11-26 四轮，可视化页试点）

对照用户逐条评审（视觉层级/交互状态/图表渲染/响应式）：

| 评审条目 | 处置 |
|---|---|
| 二级菜单冗余（顶部工具页签与页标题重复、项名过长） | **隐藏工具页签条**（`feature_tabs.tabBar().hide()`），工具切换走首页；`open_tool` 机制保留，一行可回退 |
| 危险操作无防护 | 移除数据集/清空数据集/清空全部绘图项 → `danger` 红色变体；「清空全部绘图项」补二次确认 |
| 选中状态不醒目 | QSS `QListWidget::item:checked`：左缘 3px 强调条 + 选中底 + 深色字 |
| 图表工具栏图标无标签 | `ui_layout.label_nav_toolbar`：中文 tooltip（重置视图/平移拖动/缩放…），隐藏右上角小字坐标 |
| 坐标提示不友好 | 画布内跟随鼠标的坐标标签（`tipBar` 角色样式），不再固定右上角 |
| 图例与标题/轴重叠 | `style_axes_legend` 默认改**图区右侧外**竖排（右上压标题、图下压轴刻度均实测复现）；`_do_plot` 补 `tight_layout` 留白 |
| 刻度可读性 | `plotting.style_axis_ticks`：MaxNLocator 稀疏化 + X 轴 k 缩写（12000→12k） |
| 统计信息过密 | 两行排版、2 位小数、N 千分位 |
| 文件名截断 | `ui_layout.set_elided_text`：中段省略 + tooltip 全文 |

**未处置（后续）**：视觉层级扁平（配色对比度的整体设计升级）、加载中/失败态占位、
双栏宽度比例可调（左栏可折叠）。

验收口径：125% 缩放下文字边缘锐利、无发虚；同页表单标签列宽一致、控件左缘单竖线；
表格表头完整、长文本可 tooltip 查看；1024×640 无横向滚动条、无大面积死区。
