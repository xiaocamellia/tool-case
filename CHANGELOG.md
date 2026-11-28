# 更新日志

本项目所有值得记录的改动都写在这里。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/)。

## [未发布]

### 审核整改（UI 三方审核报告 ①-⑤ 全清）

- 修复 `coord_ledger_panel` showEvent 被静默重定义（major，删除被响应式体系取代的旧实现）；
  12 处 UI 文案 `...`→`…`；裸 except 收紧；对话框兜底分支显式化。
- ruff 批量清理 602→146（509 autofix）；引入 `pyqt5-stubs==5.15.6.0`（dev 依赖），
  mypy 173 条类型债立为烧减基线。
- 验证：ui_audit 0 error/10 warn 不变，pytest 349 passed / 1 skipped，F811/E722 清零。

### 字体统一（图表对齐界面）

- matplotlib 图表字体栈改为 **Segoe UI 领排**（与界面 `FONT_UI` 一致），CJK 逐字
  回退雅黑——图内西文/数字与界面同字形；`test_app_config_fonts` 新增链首断言。

### 文档整理

- UI 文档大一统：新增唯一活文档 `docs/优化文档/UI设计-总览与规范.md`
  （现行视觉/布局语言速查 + 验收流程 + 已知坑 + 文档地图）；10 份轮次记录与
  根目录 2 份旧报告归档至 `docs/优化文档/历史/`；全仓互链更新；README 增文档导航。

### 子工具页风格统一（视觉二轮）

- 页身份色：工作区栏页面名前显示与首页工具卡片同色相的 glyph chip，随页签切换
  （首页→子页身份连续）。
- 图标语言统一：图标工厂扩充 12 个线性字形（add/home/back/forward/pan/zoom/
  config/filter/edit/clock/calc/check）；~45 处主操作按钮补齐图标；清除试验记录
  内嵌 emoji 字形；图表导航工具栏统一走 `make_chart_toolbar`（线性图标替换
  matplotlib 黑色 PNG，尺寸收敛+中文 tooltip 单一入口）。
- 图表主题 tick 色对齐新令牌；`coord_3d` 3D 场景保留深色但全部色值改吃
  `DARK_TOKENS` 家族。
- 验收：ui_audit 0 error / 10 warn，pytest 349 passed / 1 skipped。

### 视觉层配色优化（方案 v1 落地）

- 三层表面改向：内嵌面 `sInset` 由"比页面亮"改为"比页面暗"（`#EDF1F6`），消除层级倒挂；
  浮层 `sFloat` + 1px 描边 + **Windows 原生 DWM 阴影**分层（QGraphicsDropShadowEffect
  在顶层弹窗会被裁切成黑边，实测否决）。
- 控件状态色：hover 色相化（主色 hover `#296089`，H+4°/S+4/L-2，白字 6.71:1）；
  控件描边提至 3:1（`#7F8C9C`，WCAG 1.4.11）；禁用态显式三件套（不用 opacity）；
  主按钮禁用由"灰底白字"改浅底描边。
- 新增透明度语言（`ringFocus/shadowFloat/overlayMask/stripeZebra`，全 rgba）与
  **键盘焦点环**（Tab/Backtab/Shortcut 时挂 `ringFocus` 光环，按控件装过滤器——
  应用级过滤器在销毁期分发会间歇 0xC0000005，见 ui_theme 实施注释）。
- 工具图标多色化：8 色相环（S≈60%，对比度优先定 L）+ 同色相 8% chip，12 工具网格相邻不同色。
- 暗色令牌补齐：三层 `#17181C/#202126/#26272D`、主色提亮、功能色提亮、阴影反转；
  `background:$n0` 12 处改 `$sPanel` 修正暗色语义倒挂（浅色像素不变）。
- 验收：对比度 26 对复测 0 FAIL；ui_audit 0 error / 10 warn 不变；pytest 349 passed。
- 详见 `docs/优化文档/历史/视觉层优化方案-配色透明度-v1.md` §6。

### UI 布局重置 v2

- 新增布局基础模块 `radar_tool/ui_layout.py`：`FlowLayout`/`flow_row`（按钮保持自身宽度、
  自动换行）、`fit_table_rows`/`ensure_table_rows`（表格恰好显示 N 行）、`bounded_scroll`
  （配置栏有界滚动）、`compact_combo`、`limit_input_widths(min_width=)`。
- 新增 `radar_tool/ui_containers.py` 的 `ViewSwitcher`（宽栏左侧列表 / 窄栏顶部下拉，
  鸭子类型兼容 `QTabWidget`）。
- 新增机检工具 `scripts/ui_audit.py`（压扁/重叠/裁切/静默裁切/滚动等几何缺陷审计），
  当前 **0 error / 10 warn**（剩余 A11 为配置栏有界滚动，属 P2/P3 折叠收敛范围）。
- 11 页逐页修复：坐标账本/矩阵表、校验计算/频谱分析/真值复核常驻页脚、真值复核
  10 视图切换器、映射表 5 列单行、数据可视化顶栏一行化与表单栅格、阵列设计流式布局、
  重复大标题删除（页面标题由工作区栏唯一承担）。
- 数据可视化页二轮重设计：数据控制压成一行（文件名 `SizePolicy.Ignored` + tooltip）、
  「数据范围与过滤」「参数与绘图项」组合并、绘图设置改回定宽栅格；
  `QGroupBox[dense="true"]` 紧凑变体（只加不改，标准组框样式冻结项不动）。

### 字体清晰度

- 根因修复：`ui_theme.make_font` 的 `QFont.PreferVerticalHinting` → `PreferDefaultHinting`
  （真实屏幕 A/B 实测：竖直 hinting 相位敏感发虚，锐度 2553~13500 抖动 → 稳定 13921±64）。
- 字体换型（用户五候选实拍对比后选定）：西文/数字改用 **Segoe UI** 领排，CJK 逐字回退
  Microsoft YaHei UI（`FONT_CJK` → `FONT_UI`）；字号刻度不变，文本度量变化已由
  ui_audit 实测预算兜底（0 error 不变）。
- 系统侧排查结论（机检）：兼容性 DPI 覆盖不存在、ClearType 正常（对比度 1200），
  发虚与系统设置无关；本机显示缩放确认为 175%。

### 已知问题

- `generate_release_metadata.py` 的 `EXCLUDED_DIRS` 未排除 `.pytest-temp`；若 `TEMP`
  在仓库内跑测试，`test_release_pipeline.py` 会 `PermissionError`（跑测试前把 `TEMP`
  指到仓库外可写目录可规避）。
