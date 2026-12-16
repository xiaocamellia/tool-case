# UI 设计 · 总览与规范（现行唯一入口）

> **文档定位**：本文是 UI 设计的**单一活文档**——现行视觉/布局语言速查、验收流程、
> 已知坑、文档地图。色值/尺寸的**唯一真源是 [`radar_tool/ui_theme.py`](../../radar_tool/ui_theme.py)
> 的设计令牌**，本文不抄具体色值（防漂移）；轮次过程记录全部在 [`历史/`](历史/)。
> 更新：2026-12-16（视觉三轮：卡头式组框标题、雷达徽记空态、选中态字形与首页层级）。

---

## 1. 文档地图

| 文档 | 角色 | 状态 |
|---|---|---|
| **本文** | UI 语言速查 + 验收流程 + 坑清单 | ✅ 现行 |
| [`docs/设计文档/信息呈现规范V2.md`](../设计文档/信息呈现规范V2.md) | 计算结果/指标/状态文案的呈现规格 | ✅ 现行 |
| [`docs/设计文档/UI视觉规范V2.md`](../设计文档/UI视觉规范V2.md) | 历史视觉方向（文首已声明非权威）；仍有效的工程约束：4px 栅格、语义色不滥用于普通按钮 | ⚠️ 半现行（约束有效，色值作废） |
| [`docs/设计文档/`](../设计文档/) 其余 | 产品/工具设计文档 | ✅ 现行（按工具） |
| [`CHANGELOG.md`](../../CHANGELOG.md) | 变更流水 | ✅ 现行 |
| [`PACKAGING_GUIDE.md`](../../PACKAGING_GUIDE.md) | 打包流程 | ✅ 现行 |
| [`历史/`](历史/)（12 份） | 各轮次方案/报告/交接记录 | 📦 只读归档 |

历史轮次速查（细节都在归档文档里，此处只导航）：

| 轮次 | 归档文档 |
|---|---|
| V1.1.x 体验优化 | `历史/便携化工具箱V1.1.1使用体验优化建议书.md`、`历史/技术复审意见.md`、`历史/交接提示词-实施V1.1.2.md`、`历史/IMPLEMENTATION_REPORT.md` |
| 项目体检 | `历史/PROJECT_AUDIT_ACTION_PLAN.md` |
| 布局重构（一轮） | `历史/布局重构-第一步诊断清单.md`、`历史/布局重构-第二步布局规范.md` |
| 字体清晰度（一轮） | `历史/UI问题解决方案-布局收口与字体清晰度.md`（其 hinting 选择后被证伪，见坑 6） |
| **布局重置 v2** | `历史/UI布局重置方案-v2-评审稿.md`（方案）、`历史/UI布局重置-v2-实施报告.md`（记录） |
| **字体发虚专项** | `历史/字体发虚-排查手册与新会话交接.md`（含执行记录 §9） |
| **视觉层配色 v1 + 二轮统一** | `历史/视觉层优化方案-配色透明度-v1.md`（色板/组件清单/实施记录 §6、§7） |

---

## 2. 视觉语言速查

### 2.1 唯一真源与纪律

- **颜色/字号/间距/圆角只有一个来源**：`ui_theme.py` 的 `TOKENS_LIGHT` / `DARK_TOKENS`。
  面板禁止写 `#RRGGBB` 字面值、禁止 `setStyleSheet`（`game_panel.py` 棋盘豁免）。
- QSS 不声明任何 `font-*`；字体唯一落点 `make_font` / `apply_role_font`。
- 文档**不抄色值**：要看当前色值/对比度，直接读 `ui_theme.py` 或跑对比度脚本。

### 2.2 表面层级（去灰三层）

**inset（内嵌凹陷）比页面暗 → 页面 → 卡片/白 → 浮层**（浮层 = 白底 + 1px 描边 +
系统原生 DWM 阴影）。L* 阶梯约 95 → 96.9 → 100，页面/卡片明度差 3~5%。

### 2.3 色彩配比

中性灰阶 ~85% / 主色（`primary` 青蓝 H202）~10% / 功能色（success/warning/danger/info）~3% /
工具图标多色 ~2%。主色只用于：主按钮、选中态、链接、焦点环、关键状态；禁大面积铺底。

### 2.4 文字四级

text-1 主文本（n900）/ text-2 次文本（n700）/ text-3 辅助（n600）/ text-4 占位·禁用（n500）。
正文 ≥4.5:1、控件边界 ≥3:1（WCAG 2.1）；禁用文本豁免。**任何新色值先跑对比度复测**。

### 2.5 字体

- 西文/数字 **Segoe UI** 领排，CJK 逐字回退 Microsoft YaHei UI（`FONT_UI`）；
- 整数像素字号阶 `FONT_SIZES_PX`（11–32，冻结）+ `PreferDefaultHinting`；
- **图表内文字同源**：matplotlib 字体栈（`app_config.resolve_cjk_font_stack`）
  同样以 Segoe UI 领排、CJK 逐字回退雅黑（mpl 3.6+ 逐字 fallback），图内图外
  西文一致；论文导出档用 Times New Roman + 宋体；
- 布局预算与字体度量耦合——**改字族/字号阶必须全页重跑 ui_audit**。

### 2.6 图标语言

- **全线性 1.6px 描边**，禁彩色系统图标、禁渐变、禁线性/面性混用；
- 字形工厂 `ui_theme._ICON_DRAWERS`（open/save/delete/add/play/calc/home/back/
  forward/pan/zoom/config/filter/edit/clock/copy/check…），按钮走
  `set_button_icon(btn, name)`（变体自动换色）；
- **工具身份图标**：8 色相环 `icon1..8`（S≈60%，对比度优先定 L，均 ≥3:1）+ 同色相
  8% rgba chip；12 工具分配在 `home_panel._GLYPH_HUE`（网格相邻不同色），
  工作区栏 chip 与首页卡片**同 glyph 同色相**（页身份色）；
- 图表导航工具栏一律 `ui_layout.make_chart_toolbar()`（自动换线性图标）。
- **品牌 / 空态徽记**：`ui_theme.RadarEmblem` 用 QPainter 画同心圆雷达扫描（无外部图片）；
  首页 Hero 用 `chipped=True` 变体，首页搜索空态用透明底变体；matplotlib 空画布
  （`plotting.mark_empty` 与频谱空态）也用同构的屏幕坐标徽记，随窗口缩放。
- **选中态字形**：`QCheckBox` / `QRadioButton` 的选中指示器由运行时 PNG 提供
  白色对勾 / 圆点（`ui_theme._indicator_glyph`，2x 清晰度），不再只靠主色色块表示选中。

### 2.7 透明度 / 阴影 / 焦点环

- rgba 语言仅四处：浮层阴影 `shadowFloat`、焦点环 `ringFocus`、图标 chip、斑马纹；
- 浮层阴影 = **Windows 原生 DWM**（不挂 QGraphicsDropShadowEffect，见坑 1）；
- 键盘焦点环 = `ringFocus` 3px 光环（Tab/Backtab/Shortcut 才画，鼠标不画）；
- **禁用态禁用 `opacity`**，一律显式三件套（底/描边/文字）。

---

## 3. 布局语言速查

落点 `ui_layout.py` / `ui_containers.py`（页面只组装、不算几何）：

- **表单**：「标签右对齐 + 控件」栅格（`sync_form_label_width` 实测标签列宽）；
- **按钮行**：`FlowLayout`/`flow_row` 保持按钮自身宽度、放不下换行，禁均分拉宽；
- **表格**：`fit_table_rows` 限高恰好 N 行（表头常驻）、按内容定宽 + 末列 stretch；
- **配置栏**：`bounded_scroll` 有界滚动；页面根禁止滚动；
- **多视图**：`ViewSwitcher`（宽栏左列表 / 窄栏顶下拉）；
- **页脚**：主操作常驻页脚（640 高也可见）；
- **组框**：`QGroupBox` 标题内嵌为卡头式（不压边框），`dense` 变体顶距 26px；
  状态徽章 `statusBadge` 收紧为胶囊；空态 `emptyState` 为虚线描边卡片；
- **首页区块**：首页 Hero 为品牌徽记 + 主色浅渐变；区块标题为「主色强调条 + 标题 + 计数」；
  工具卡 `打开 →` 在 hover/focus 时提亮为主色，描述超长时以 tooltip 显示全文；
- **页面标题唯一**：由工作区栏承担；页内只留一行 muted 说明（`PageHeader`）；
- **禁区**：间距/圆角/尺寸令牌是冻结项，视觉层改动不得触碰；若视觉问题必须
  动布局，先在方案「需调整布局的待确认项」列出等确认。

---

## 4. 验收流程（每次 UI 改动必跑）

```powershell
$env:PYTHONIOENCODING='utf-8'
# 1. 几何审计（两档窗口，0 error；warn 不得增加）
.venv-build\Scripts\python.exe scripts\ui_audit.py --platform windows --sizes 1024x640,1280x800
# 2. 全量回归（基线 349 passed / 1 skipped；TEMP 必须指到仓库外，见坑 7）
$env:TEMP="C:\Users\<USER>\AppData\Local\Temp\radar-toolbox-pytest"; $env:TMP=$env:TEMP
.venv-build\Scripts\python.exe -m pytest -q
# 3. 样张（24 页截图 + 退出码必须 0）
.venv-build\Scripts\python.exe scripts\ui_audit.py --platform windows --shots --out artifacts\ui_shots
```

- **改色值**：加跑 WCAG 对比度逐对复测（import 令牌后按相对亮度公式实算，
  正文 ≥4.5、控件 ≥3；压线值一律留余量）；
- **改字族/字号**：文本度量会变，两档审计必须重跑；
- **目验**：浅/暗双样张 + 灰度三层对照（页面→卡片→浮层灰度下可辨）。

---

## 5. 已知坑（改 UI 前必读）

1. **QGraphicsDropShadowEffect 挂顶层弹窗 = 黑边**：被窗口矩形裁切，还顶掉原生
   DWM 阴影。浮层只走原生阴影；效果器仅用于子控件（焦点环）。
2. **禁止应用级 Python 事件过滤器**（`app.installEventFilter`）：控件销毁期事件
   分发间歇 0xC0000005（二分实锤；`apply_font_roles` docstring 早有同类结论）。
   过滤器必须**按控件安装**。安全开关 `DSH_DISABLE_VISUAL_FX=1`。
3. **`n0` 双义**：浅色 = 白（控件底 & 主色上的白字），暗色 = 近白。QSS 控件底用
   `sPanel`，`color:$n0` 只用于文字——否则暗色白底浅字。
4. **控件加图标会变宽**（每钮 ~+20px）：窄配置栏可能触发 A02 裁切；补图标后必跑
   审计，超宽用 `compact` 档或 `flow_row` 收。
5. **PowerShell 传 `python -c` 吞双引号**：脚本里用单引号/`chr()` 拼接，否则
   语法错乱；正则替换字符串里的 `\'` 会写进源码（踩过）。
6. **hinting 历史**：`PreferVerticalHinting` 曾被选为"高 DPI 不发虚"，实测相反
   （已改 `PreferDefaultHinting`）；后续复测显示两种 hinting 像素级相同，但保留
   Windows 原生默认。发虚问题的可复现变量是字族观感。
7. **pytest TEMP 坑**：`%TEMP%\pytest-of-*` 有 ACL 异常；跑测试前 TEMP 指到仓库外。
   另 `generate_release_metadata.py` 未排除 `.pytest-temp`（TEMP 在仓库内会
   PermissionError，未修）。
8. **matplotlib 自带字体警告**（DejaVu 缺 CJK）只在未走 `configure_matplotlib`
   的裸脚本出现；应用入口已配字体栈。

---

## 6. 代码落点速查

| 关注点 | 文件 |
|---|---|
| 设计令牌（颜色/字号/间距/圆角/尺寸） | `radar_tool/ui_theme.py`（`TOKENS_LIGHT` / `DARK_TOKENS`） |
| 全局 QSS 模板 | `radar_tool/ui_theme.py`（`MAIN_STYLESHEET_TEMPLATE`） |
| 图标字形工厂 / 按钮图标 | `radar_tool/ui_theme.py`（`_ICON_DRAWERS` / `set_button_icon`） |
| 焦点环/视觉效果器 | `radar_tool/ui_theme.py`（`install_visual_effects`，按控件挂） |
| 布局基元 | `radar_tool/ui_layout.py` |
| 视图切换器 | `radar_tool/ui_containers.py` |
| 图表主题 / 图表工具栏 | `radar_tool/app_config.py`（rcParams）/ `ui_layout.make_chart_toolbar` |
| 工具身份色相环 | `radar_tool/home_panel.py`（`_GLYPH_HUE` / `ToolIcon`） |
| 几何审计 | `scripts/ui_audit.py` |
