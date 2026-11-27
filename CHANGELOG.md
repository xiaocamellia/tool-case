# 更新日志

本项目所有值得记录的改动都写在这里。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/)。

## [未发布]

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
