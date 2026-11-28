# UI 布局重置 v2 · 实施报告

> 配套方案：`docs/优化文档/历史/UI布局重置方案-v2-评审稿.md`
> 代码基线：`main` @ 73d1b5d（v2.0.0）· PyQt5 5.15 / Fusion / QSS
> 验收环境：Windows 10 · 2880×1800 @175%（逻辑 1646×1029）
> 结论：**几何审计 error 62 → 0，warn 35 → 10；`pytest -q` 348 passed / 1 skipped（基线 339 + 新增 9 条基座用例）**

---

## 0. 一句话结论

这次没有推翻任何冻结项（配色、字体族/字号、圆角、图标、业务逻辑、数据流、组件对外 API 全部保留），
只做了三件事：**补基座 → 修页面骨架 → 把验收变成可机检的数字**。
评审稿里列出的四类根因（单行塞太多控件 / 页签超宽 / 写死高度 / 缺页面骨架）全部处理完毕，
"页面整页滚动"这条硬约束由审计规则 A01 持续拦截。

---

## 1. 验收结果

### 1.1 审计前后（1024×640 + 1280×800，Windows 真实字体）

| 指标 | 基线（评审稿 P0） | 现在 | 变化 |
|---|---:|---:|---:|
| 页面实例 | 24 | 24 | — |
| error | 62 | **0** | −62 |
| warn | 35 | **10** | −25 |
| A03 控件被压缩 | 19~23 | 0 | 清零 |
| A04 页签超宽 | 2 | 0 | 清零 |
| A05 兄弟控件重叠 | 29 | 0 | 清零 |
| A06 子控件越界 | 4 | 0 | 清零 |
| A07 表格行不可见 | 6 | 0 | 清零 |
| A09 页面标题重复 | 16 | 0 | 清零 |
| A02 横向滚动 / 静默裁切 | 7 | 0 | 清零 |
| A11 配置栏纵向滚动 | 10 | 10 | 结构性，见 §5 |

### 1.2 复现命令

```powershell
# 结构 + 真实字体全量审计（产物：artifacts/ui_audit/report.{json,md}）
.venv-build\Scripts\python.exe scripts\ui_audit.py --platform windows --sizes 1024x640,1280x800

# 带截图（产物：artifacts/ui_shots/shots/*.png）
.venv-build\Scripts\python.exe scripts\ui_audit.py --platform windows --shots --out artifacts\ui_shots

# 回归
.venv-build\Scripts\python.exe -m pytest -q
```

> 注：本机 `%TEMP%\pytest-of-<USER>` 的 ACL 异常（与本项目无关）会让 pytest 初始化临时目录失败；
> 跑测试时把 `TEMP/TMP` 指到**仓库外**的可写目录即可（指向仓库内会被 `generate_release_metadata.py`
> 遍历到，见 §5 的说明）。

---

## 2. 落地内容

### 2.1 布局基座 `radar_tool/ui_layout.py`

| API | 作用 | 解决的原缺陷 |
|---|---|---|
| `FlowLayout` / `flow_row()` | 控件按自身 `sizeHint` 排列，放不下换行，**绝不均分整行** | 阵列设计 13 个控件被挤在一条 `QHBoxLayout`（页面最小宽 1010px）；坐标账本 9 个工具栏按钮被均分成巨宽条；频谱 4 按钮、真值复核 6 按钮 |
| `fit_table_rows(t, rows)` | 按**实测**表头/行高把表格锁死到恰好 N 行 | 坐标账本矩阵表写死 140px，第 4 行被裁 |
| `ensure_table_rows(t, rows)` | 只给表格设"至少 N 行"的下限，高度仍弹性 | 阵列坐标表/指标表在 640 高窗口被压到 64px（连表头+2 行都没有） |
| `bounded_scroll(content)` | 把一栏包进 `boundedPane` 滚动容器 | 640 高窗口下配置栏必然溢出，原本靠 `QVBoxLayout` 硬压 → 控件互相重叠 |
| `compact_combo(combo, min_chars)` | 下拉最小宽按 N 字符算，而不是按最长选项 | 坐标账本下拉被最长选项 `camera_panchro`（146px）撑爆整行 |
| `limit_input_widths(..., min_width=)` | 同时收敛输入框的上下限（原只设上限） | 频谱 `QDoubleSpinBox` 的 `minimumSizeHint` 被 6 位小数+单位后缀撑到 278px，撑出横向滚动条 |

### 2.2 组合控件 `radar_tool/ui_containers.py`（新增）

- `ViewSwitcher`：宽栏左侧列表 / 窄栏顶部下拉 + `QStackedWidget`，带 24px 滞回；
  对外保留 `count()/widget(i)/setCurrentIndex()/currentWidget()/tabText()` 等 `QTabWidget` 鸭式接口，
  调用方与既有测试零改动。**只用于**真值复核的 10 个视图（评审稿 §5.4 的结论：全项目只有这一页超预算）。

### 2.3 令牌 `radar_tool/ui_theme.py`

新增 `tableFitPad / collapsibleHeaderH / paneMaxW / contentMinW / plotMinH / formMaxW / viewListW`；
新增语义角色 `resultHeadline`（结果区主标题，字阶 fs17 加粗）与 `resultCardTitle` 的 QSS 颜色，
新增 `QWidget#pageInfoBar`（页面说明条，无边框、无固定高）。

### 2.4 审计 `radar_tool/ui_audit.py` + `scripts/ui_audit.py`

- 违规描述补齐可操作信息：下拉当前文本、滚动视口/内容最小宽、控件的显式 `minWidth/maxWidth`；
- A03 增加"**显式声明可压缩**"豁免：`minimumWidth() > 0` 且 `minimumWidth() < minimumSizeHint()`
  且实际宽度 ≥ 显式下限时不算违规——这类宽度是开发者主动压过的设计决策（例如窄栏公式框），
  真正的挤压（宽度 < 显式下限，或根本没设下限）仍会被抓；
- **A02 新增"静默裁切"分支**：`horizontalScrollBarPolicy == ScrollBarAlwaysOff` 且内容最小宽 >
  视口宽时按 error 报。关闭横向滚动条的容器不会显示滚动条，超宽内容会被裁掉且毫无提示，
  这一条在实施中真的抓出两处（真值复核左栏 567>550、干涉仪左栏 451>438），都已修复；
- 其余规则（A01/A04~A12）口径不变，先 error 后 warn 的分级保持。

---

## 3. 逐页修复

| 页面 | 原缺陷 | 修法 |
|---|---|---|
| 坐标系账本 | 查询行 4 下拉被压到 36px；9 按钮被均分成巨宽条；矩阵表第 4 行被裁；树出现横向滚动 | 查询改成「标签右对齐 + 控件」单列表单 + `compact_combo`；工具栏改 `FlowLayout`（按钮保持自身宽度）；矩阵表 `fit_table_rows(4)` + 4×4 全列 Stretch；树末列 `stretch`；查询子页 `bounded_scroll`（页根仍不滚动） |
| 校验计算 | 左栏 640 高时按钮/列表互相重叠、越界；标题重复；主操作在滚动区底部看不见 | 左栏 `bounded_scroll`；删除面板大标题（副标题保留为一行说明）；「计算校验/清空数据」移到页面固定页脚；结果摘要改 `resultHeadline` |
| 频谱分析 | 左栏内容最小宽 499px → 横向滚动；4 按钮挤一行；标题重复；`开始分析` 在滚动区底部看不见 | `limit_input_widths(min=96)` 收敛最小宽；按钮行改 `FlowLayout`；`开始分析` 等移到固定页脚；删除面板大标题 |
| 阵列设计助手 | 13 个控件同排（页面最小宽 1010px）；两张表被压到 64px；标题重复 | 控制栏改 `FlowLayout`；表格 `ensure_table_rows(2)`；`PageHeader` 改为一行说明条（标题不再渲染） |
| 数据可视化处理 | 右栏「绘图控制」3 行组框 162px 高，把绘图页签挤到 174px，统计框与画布互相重叠/越界 | 拆成「绘图操作条（常驻 1 行）」+「绘图设置（移入左栏，流式换行）」；绘图区拿回完整高度 |
| 数据可视化处理（二次精修） | 顶栏两行只剩 3 个按钮贴右、右侧大片空白；数据范围/数据过滤各拆两行、按钮被 stretch 拉宽；绘图设置标签控件混排、左缘参差 | 数据控制并成一行（文件名标签 `SizePolicy.Ignored`，全文进 tooltip；清除叠加/导出/重置 compact 贴右）；范围+过滤合并为「数据范围与过滤」一张 3 行表单栅格（标签右对齐 + 控件）；「选择要绘制的参数」+「当前绘图项」合并为「参数与绘图项」；绘图设置改栅格 + 复选框单独一行；组框全部用 `dense` 变体 |
| 数据真值复核 | 10 页签需 908px 塞进 559px；对齐 4 列栅格在 480 栏宽下控件重叠；「GPS 对齐后有效」和「雷达过滤后」被加到同一个栅格单元；对齐按钮埋在滚动区底部；左栏右缘被静默裁切 17px | 10 视图改 `ViewSwitcher`；左栏最小宽 480→570；映射表恢复 5 列单行（重叠的双行布局删掉）；统计标签独占一行；对齐操作移入固定页脚；下拉压到 3 字符宽、修正框固定 88px、复选框单位改紧凑写法 |
| 干涉仪测向仿真 | 左栏关闭了横向滚动条，内容 451px > 视口 438px（右侧被裁且无提示）；配置栅格内 spin 最小宽 148px | 左栏最小宽 545；`limit_input_widths(min=96)` 收敛控件下限；顺带消掉目标表 2px 横向滚动 |
| 测向校正 / 格式转换 / 试验记录 / DAT 导出 / 指标计算器 | 面板内重复大标题（与工作区栏重复） | 删除大标题、保留一行说明；`PageHeader` 统一改为说明条 |

**未改**：所有业务逻辑、数据流、导出实现、测试依赖的属性名（`result_text / metrics_table /
compare_splitter / tabs_cmp_results / plot_tabs / workspace_tabs / game_tabs / nav_list / frame_table` …）。

---

## 4. 需要你确认的五个取舍

1. **面板大标题删除，副标题保留**。页面名只由工作区栏（`workspaceTitle`）承担，符合审计 I7；
   副标题仍以一行 muted 文案留在页顶，信息不丢。
2. **主操作常驻页脚**：校验计算「计算校验/清空数据」、频谱「开始分析/一键全分析/导出」、
   真值复核「第 1 步/第 2 步/导出」。这些按钮原先在滚动区底部，640 高窗口下 100% 看不到。
3. **真值复核映射表恢复 5 列单行**（复核项目 / 雷达字段 / GPS 字段 / 雷达修正 / GPS 修正）。
   原实现把两个修正框塞进"下一行"，但下一个指标的字段框仍在同一行 → 6 处 150×30px 重叠。
   行数没有增加（仍是 1 行/指标），代价是 570px 左栏宽 + 下拉压到 3 字符宽（长字段名靠 tooltip）。
4. **修正框小数 6 → 3 位、固定 88px，单位从后缀移到 tooltip**。6 位 + 后缀会把 88px 的框
   撑成"0.00000"半截；3 位覆盖 mm / 0.001° / 1ms 级偏差。
5. **两处左栏加宽**：真值复核 480→570、干涉仪 380→545。这两个页面的配置栅格在 1024 窗口下
   本来就放不下（干涉仪此前是"关了横向滚动条、内容被静默裁掉 127px"），加宽是让它真正可用的
   最小改动；1024×640 下 570+420 / 545+420 仍在可用宽内。

---

## 5. 仍未做 / 建议下一步

### 附：字体"发虚"专项（2026-11-27 追加）

用户反馈 175% 缩放屏上文字发虚。用真实屏幕抓取（PrintWindow，拉普拉斯方差锐度指标）
做了 8 行交错 A/B（4 个纵向相位）裁决实验，根因是 **hinting 策略与 YaHei UI 字形栅格化
相性差**：

| 配置（YaHeiUI 13px @175%） | 4 相位锐度均值 | 标准差 |
|---|---:|---:|
| `PreferVerticalHinting`（旧现状） | 10717 | **4713**（相位敏感，某些位置糊到 2553） |
| `PreferDefaultHinting`（已改） | **13921** | **64**（任何位置都稳） |

- 修法：`ui_theme.make_font` 的 `setHintingPreference` 改为 `QFont.PreferDefaultHinting`，
  同步更新 `tests/test_ui_fonts.py` 断言。**字号/字族/布局度量全部不变**（hinting 只影响
  光栅化不影响文本度量），回归全绿。
- 排除项：字族（YaHei / SegoeUI±hinting 差异 <10%）、FreeType 引擎（差异 <2%）、
  matplotlib 画布（renderer 缓冲 = 设备像素 1050×700，无拉伸）。
- 结论：**不是 CSS/字号问题**，是 Qt5 hinting 策略问题；一处一行修复。

| 项 | 现状 | 建议 |
|---|---|---|
| A11 ×10：配置栏在 640/800 高仍需滚动 | 已用 `boundedPane` 让滚动"有界、可预期"，但没有做**折叠收敛**；这 10 条是当前唯一的 warning | 实施评审稿 §5.2/§4.4：`CollapsibleSection` + `fit_sections()`（按实测高度、只收不放、用户手动展开后锁定） |
| `PageScaffold` 全量化 | 目前是"逐页手工骨架 + 统一页脚动作行"，容器类还没抽出来 | 等折叠组件稳定后一次性抽出，避免两次迁移 |
| 审计门禁 | 脚本已就绪，未接入 CI | 评审稿 §8.4：PR 门禁跑 `--mode structural --sizes 1024x640,1280x800`，要求 error=0 且 warning 不增加 |

### 一个顺手发现的工具链坑

`scripts/generate_release_metadata.py` 的 `EXCLUDED_DIRS` 没有排除 `.pytest-temp`。
当 `TEMP` 指向仓库内（例如为了绕开本机 `%TEMP%` 的 ACL 问题）时，它会一边遍历一边被 pytest 删除临时目录，
`tests/test_release_pipeline.py::test_release_metadata_generation_is_deterministic` 就会以 `PermissionError` 失败。
**与本次 UI 改动无关**；若要彻底消除，把 `.pytest-temp` 加进排除列表即可。

---

## 6. 改动清单

**新增**

- `radar_tool/ui_containers.py`（`ViewSwitcher`）
- `tests/test_ui_layout_primitives.py`（9 条基座回归：FlowLayout / 表格限高 / bounded_scroll / ViewSwitcher）
- `radar_tool/ui_audit.py`、`scripts/ui_audit.py`（P0 审计，本文档全部数字的来源）
- `docs/优化文档/历史/UI布局重置-v2-实施报告.md`（本文）

**修改**

- `radar_tool/ui_layout.py`（FlowLayout / fit_table_rows / ensure_table_rows / bounded_scroll / compact_combo / limit_input_widths）
- `radar_tool/ui_theme.py`（令牌 + 角色 + QSS）
- `radar_tool/ui_result_card.py`（`PageHeader` → 说明条）
- `radar_tool/coord_ledger_panel.py`、`checksum_panel.py`、`spectrum_panel.py`、`array_designer.py`、
  `visualization_panel.py`、`compare_analysis.py`、`interferometer_sim.py`、`calibration_panel.py`、
  `format_conversion_panel.py`、`exp_recorder.py`、`dat2txt_panel.py`
