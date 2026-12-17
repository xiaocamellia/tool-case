# 更新日志

本项目所有值得记录的改动都写在这里。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/)。

## [2.1.1] - 2026-12-16

### 版本 2.1.1（2026-12-16）

- **版本号**：`2.0.1 → 2.1.1`。同步 `radar_tool/__init__.py`、`pyproject.toml`、
  `build-environment.json`、`packaging/nuitka/build.ps1` 默认版本；README 标题、
  总体设计文档与数据可视化处理设计文档的「适用版本」同步更新，版本一致性
  回归用例同步为 `2.1.1`。
- **本地验证包**：`packaging/nuitka/build.ps1 -Python .venv-build/Scripts/python.exe
  -AllowUnsigned -SkipTests` 生成
  `artifacts/nuitka/PortableRadarToolbox-2.1.1-win64.zip`（163,875,003 字节）与同名
  `.sha256`，SHA256：`34a33a80c66a4d562cba134715e5f3527f23eecd12153806d20766d9bd7bb80c`；
  流程含锁文件校验、`pip check`、Nuitka standalone 构建、发布目录校验与冻结程序
  smoke test（仅本地验证，不可作为正式签名发布物，正式发布需签名证书重打）。
- **测试**：版本号更新后全量 pytest：494 passed / 1 failed（既有 CJK 字体/布局
  环境用例 `test_initial_split_shows_complete_left_control_panel`，与本次改动无关）。

### 数据绘图 · 散点绘制（2026-12-16）

- **曲线绘制方式**：数据绘图新增「散点」「折线+散点」两种绘制方式，与默认「折线」并存。
  左栏「绘图」页曲线列表下方新增「绘制方式」与「点大小」控件：选中曲线后切换立即
  应用到选中曲线并重绘，未选中时作为之后新加入曲线的默认值；点大小 0.5~30 pt
  （默认 6.0 pt），按曲线保存在 `PlotDataItem.draw_mode` / `marker_size`。
- **实现**：散点仍通过 `ax.plot` 生成 `Line2D`（仅 `linestyle='None'` + `marker='o'`），
  悬停读数、图表设置对话框、子图分配、统计与 PNG/PDF 导出沿用原链路，无需改动。
- **测试**：新增 `tests/test_plot_draw_modes.py`（`plot_values` 三种方式 + 面板默认值/
  按曲线应用/重绘结果）；相关回归 40 passed。

### 数据绘图 · 自定义横坐标（2026-12-16）

- **数据列作横坐标**：数据绘图支持每条曲线选择横坐标列（同数据集/同版本），
  例如以「距离」为横坐标绘制「功率随距离变化」。左栏「绘图」页新增「横坐标」
  下拉：首项「数据序列」（样点序号 1..N，仍为默认），其余为当前版本的数据列；
  选中曲线后修改立即应用并重绘，未选中时作为新曲线默认值。`PlotDataItem`
  新增 `x_col_name`，`plot_values` 新增 `x_values` 参数；横坐标列缺失时自动
  回退到数据序列。子图内横坐标列一致时轴标题取列名，混合使用不同横坐标时
  统一显示「数据序列」。
- **轴标题更名**：默认横坐标标题由「采样点」改为「数据序列」。
- **测试**：新增 `tests/test_plot_x_axis.py`（自定义横坐标绘制、`PlotDataItem`
  列取值与切片、面板按曲线/默认值应用、混合横坐标轴标题回退）。

## [2.0.1] - 2026-12-16

### 版本 2.0.1 发布打包（2026-12-16）

- **版本号**：`2.0.0 → 2.0.1`。同步 `radar_tool/__init__.py`、`pyproject.toml`、
  `build-environment.json`、`packaging/nuitka/build.ps1` 默认版本；README 标题、
  总体设计文档与数据可视化处理设计文档的「适用版本」同步更新，版本一致性回归用例同步。
- **本地验证包**：`packaging/nuitka/build.ps1 -Python .venv-build/Scripts/python.exe -AllowUnsigned -SkipTests`
  生成 `artifacts/nuitka/PortableRadarToolbox-2.0.1-win64.zip` 与同名 `.sha256`；
  流程含锁文件校验、`pip check`、Nuitka standalone 构建、发布目录校验与冻结程序
  smoke test（仅本地验证，不可作为正式签名发布物）。
- **测试**：版本号更新后独立执行全量 pytest：488 passed / 1 failed（既有 CJK 字体/布局
  环境用例 `test_initial_split_shows_complete_left_control_panel`，与本次改动无关）。

### UI 视觉三轮 · 精工浅色与雷达徽记（2026-12-16）

- **全局视觉层**：应用底色加深一档（`sApp`），白卡与页面层级更清晰；`QGroupBox` 标题
  改为内嵌卡头式（不再压在边框上，`dense` 变体同步收紧）；`statusBadge` 收紧为
  胶囊；表头行高与 `hTableHeader`(30px) 对齐；空态卡片改虚线描边。
- **首页**：Hero 增加 `RadarEmblem` 品牌雷达徽记与主色浅渐变；「最近使用 / 全部工具」
  等区块标题改为「主色强调条 + 标题 + 数量」；工具卡 `打开 →` 在 hover/focus 时提亮，
  描述超长时补 tooltip；搜索空态加入雷达徽记、引导文案并修复提示折行。
- **空态领域语言**：新增 `RadarEmblem`（QPainter 同心圆雷达扫描，无外部图片）；
  `plotting.mark_empty` 与频谱空态在空画布中央绘制同构徽记（屏幕坐标绘制，随窗口缩放）。
- **选中态字形修复**：`QCheckBox` 选中态补白色对勾、`QRadioButton` 选中态补白色圆点
  （`ui_theme._indicator_glyph` 运行时生成 2x PNG 写入 QSS），修复此前选中只显示色块。
- **验证**：`ui_audit --platform windows --sizes 1024x640,1280x800` 全 22 页 0 error / 0 warn；
  `scripts/ui_shots.py` 修复真值面板陈旧属性后完整跑通；全量测试 488 passed / 1 failed
  （既有 CJK 字体缺失下的布局用例，与本次改动无关，改动前基线同为该结果）。

### 数据复核 · 大气折射测距修正（2026-12-15）

- **新增可选的大气折射测距修正**：数据复核操作条增加「大气修正…」弹窗，
  仅修正雷达距离（`R_修正 = R_测距 − 1e-6·∫N ds`）。可选择所在地（60 个城市/站点
  预设，自动带典型海拔）、雷达站海拔、目标海拔（默认由雷达俯仰角列自动推算）、
  地面温度/气压/相对湿度（或按 ICAO 标准大气），以及「路径积分（含等效地球
  曲率，推荐）」/「折射率×距离（附录 B 简化法）」两种模型。
- **计算内核** `radar_tool/atmosphere.py`：ITU-R P.453 折射率、ICAO 附录 B
  典型条件折射率表（按海拔 log 插值）、站点气象指数剖面（默认标高 8 km）、
  k 因子与 32 点 Gauss–Legendre 路径积分；不修正大气衰减（只影响 SNR）。
- **复核链路**：修正在双侧重采样前作用于雷达距离，粗对齐与精对齐均使用修正后
  距离；原始值仍保留在 `raw_radar`，导出新增 `大气时延修正量` 与
  `雷达距离大气修正后` 列，`00/09` JSON 记录 `atmosphere_correction` 配置与
  统计。取消弹窗会恢复原配置；确定且参数变化才作废粗/精结果。
- **修正量图**：结果图新增第 10 张「大气修正量」（横轴雷达斜距，纵轴逐样点
  传播时延 ΔR，含平均线与 N_site/站海拔/最大时延标注），随批次导出为
  `图件_10_大气修正量.png`；未启用大气修正时显示占位说明。
- **现场适配**：雷达距离列自动识别新增「本地测距」「本地距离」；所在地预设
  扩充到 60 个站点，新增敦煌（市区 1139 m）与敦煌（试验场，4500 m，可改）；
  弹窗信息行同时显示 n/N、当前设定 100 km 修正量（m 与 m/km）和 k 因子。
- **文档与测试**：新增《雷达大气折射修正设计文档》并更新真值复核设计文档、
  README；新增 `tests/test_atmosphere.py`（19 项）与面板/核心集成用例。
  全量测试 480 passed / 1 failed（既有 CJK 字体缺失下的左侧布局用例，
  与本次改动无关）。

### 打包版图窗导出与日志修复（2026-12-15）

- **打包版保存 PDF/SVG 报 `ModuleNotFoundError`**：Matplotlib 的
  `backend_pdf`/`backend_svg`/`backend_ps` 是 `savefig` 时按格式动态 import
  的，Nuitka 仅带 `qtagg` 时不会自动收录，导致图窗“保存 PNG+PDF”在 PDF 步骤
  失败（日志错误编号 6bf42a283e1e 等）。`packaging/nuitka/build.ps1` 增加
  `--include-module=matplotlib.backends.backend_agg/backend_pdf/backend_svg/backend_ps`；
  冻结程序 `smoke_test.py` 增加 PNG/PDF/SVG/TIFF 实际导出检查，发布校验会一并拦截。
- **导出前样式刷新一直静默失败**：`plotting.restyle_axes_from_rc` 调用
  `set_tick_params(major_size=...)`，当前 Matplotlib 不识别该关键字，每个轴都抛
  `ValueError` 并被 `restyle_figure_from_rc` 的容错分支跳过（日志中
  “刷新 axes 样式失败，已跳过该轴：ValueError”）。改为 `size=...`，样式刷新
  真正生效；新增回归测试 `test_restyle_axes_accepts_tick_size_keyword`。
- **日志堆栈不再被 800 字截断**：`SafeFormatter` 对异常消息调用
  `sanitize_sensitive_text` 时使用默认 800 字符上限，堆栈很长时真正的异常行
  （如 `ModuleNotFoundError: No module named ...`）会被切掉。日志格式化改为
  允许 1,000,000 字符（仍保留路径/凭据脱敏），并加回归测试。
- **打包校验脚本环境兼容**：`verify_release.ps1` 的 smoke test 改用 Python
  `subprocess` 启动（避免 PowerShell 5.1 `Start-Process` 在本机同时存在
  `NO_PROXY`/`no_proxy` 时字典重复键报错）；发布校验与 ZIP/SHA256 已重新生成。
- **测试**：全量 459 passed / 1 failed（既有无 CJK 字体布局用例）；打包版
  smoke test 覆盖四种图像导出格式。

### 数据复核 · 过滤野值后的时间缺口保留（2026-12-15）

- **版本保留原始样点索引**：`VersionStore` 为每个版本生成
  `image/<主名>_vNNN.indices.npy` 并写入清单的可选字段 `indices_file`；截取、
  数值过滤、移除无效行、保留变量都会把父版本的原始行号映射到子版本。
  版本 CSV 格式不变（不新增列），旧项目仍可读写；旧清单没有索引文件时退回
  连续行号并告警。过滤掉中间野值后，剩余样点在原始数据中的位置/时间轴不再
  被压缩，重新打开版本库后也能恢复该映射。
- **真值复核按原始样点轴对齐**：数据绘图的共享快照 `shared_radar_snapshot`
  携带当前版本的 `source_indices`，真值复核改用原始样点索引构造
  `radar_sample`；雷达范围默认“末尾”按最大原始索引计算，不会因中间有缺口
  把尾部样点截掉；复核内过滤/恢复过滤也基于原始索引。
- **缺口内不补假样点**：雷达重采样到目标帧率时启用 `preserve_gaps=True`，
  按雷达现有帧率识别相邻保留样点间超过正常间隔 1.5 倍的缺口（即使大量隔点
  过滤也能识别），缺口内部保持 NaN，不再线性跨越缺口插值；对齐搜索、配对、
  剔野、误差统计只使用缺口外的有效样点，结果图表在缺口处断开。
- **测试**：新增版本源索引持久化/删除清理、真值复核过滤缺口不插值且误差只按
  保留样点统计、共享过滤版本缺口语义等回归用例；全量 457 passed / 1 failed
  （既有 CJK 字体布局用例）。

### 数据真值复核 · 重叠区间对齐与 GPS 帧率自动推导（2026-12-15）

- **GPS 现有帧率可输入/自动推导**：`spin_cmp_gps_existing` 在“时间列”和
  “帧率”两种时间来源下都可编辑；时间列模式加载/切换时间列、时间单位或时间来源
  时，按相邻时间差的中位数自动填入采样间隔（自动换算 ms/Hz），用户仍可手动
  修改；帧率模式继续直接使用输入值构造 GPS 时间轴。
- **不同时间窗/长度对齐**：修正长雷达段与短 GPS 段的粗对齐。`alignment.py`
  新增固定比例下的**重叠区间搜索**：在可行重叠范围内搜索平移（不再只搜
  雷达长度的 ±max_shift_ratio），每个候选只用实际重叠样点评分，最低有效样点
  按较短序列的最大可重叠长度计算（不再要求 45% 雷达全长）；粗对齐“最大平移
  比例”默认改为 1.0 以覆盖全部可行重叠区间，精对齐内部自动收紧到 0.25 避免
  周期性误对齐。
- **误差只按对齐重叠部分计算**：`_compute_truth_review` 在映射后显式计算
  `overlap_mask`，`pair_mask`、粗/精误差、剔野、指标和结果表都只使用重叠
  区间；重叠不足 2 点时给出明确提示。`metrics_summary` 新增
  `alignment_overlap_samples/start_s/end_s` 与 `radar_target_samples_total`，
  粗/精对齐统计文本显示“对齐重叠: N 样点 / 雷达目标 M 点”。
- **测试**：新增“雷达 100 s、GPS 仅覆盖 60–80 s 窗口”的重叠对齐与误差用例，
  以及 GPS 现有帧率自动推导/可编辑面板用例；全量 453 passed / 1 failed
  （布局用例仍为既有无字体环境失败）。
- **修复**：关闭全部结果图窗后再次重绘/打开图窗崩溃（`QAction has been
  deleted` / `FigureCanvasQTAgg has been deleted`）。`FigureWindowManager.close_all`
  改为只隐藏并保留图窗/画布（与“关闭窗口只隐藏”的复用设计一致），`close_for`
  先把画布从图窗摘出并断开 `canvas.toolbar` 再销毁窗口；新增
  `test_figure_window_close_all_keeps_canvas_reusable` 回归用例。另对比较结果图
  增加 `clear_figure_safely` / `_prepare_compare_figure` 防护：重绘前自动断开失效
  工具栏引用，画布若已被 Qt 销毁则重建，不再访问已删除 C++ 对象。

### 数据复核 · 大文件性能优化（2026-12-15）

- **版本库懒加载**：`VersionStore.open` 恢复清单后只预读**当前版本**，其余版本的
  CSV 在真正切换到该版本或创建子版本时才解析；版本树的行数/列数/列名直接取自
  清单。几十个版本的源文件导入不再随版本数量成倍变慢，也不再一次性占满内存。
  当前版本为唯一根版本且源文件未变更时，直接复用刚加载的源数据，连当前版本
  CSV 也不必重读。`_normalize_frame` 对已是 `float64 + RangeIndex` 的数据只做
  浅拷贝改列名，省掉整表复制。
- **截取/筛选/清理/保留变量不再卡界面**：版本写 CSV 是主要耗时点（实测 100 MB、
  8 列约 3~6 秒/次）。新增 `viz_version_tasks`：超过 40 万单元格的版本操作放到
  `QThread`，通过统一任务中心显示进度，完成后回到 UI 线程切换新版本；小数据保持
  同步路径。数据绘图与真值复核的截取/筛选/清理/保留变量/版本切换全部接入。
- **导入与重载去 UI 线程**：真值加载在后台线程内完成 `VersionStore.open` 建库，
  不再在 UI 线程写整份根版本 CSV；数据绘图的「重载」「加载列名文件」对大数据
  同样走后台。懒加载版本切换时若需要读大 CSV，也在后台读取后再切换。
- **频谱分析大文件导入**：≥ 2 MB 的数据文件改由 `SpectrumLoadWorker` 在后台线程
  解析，加载期间禁用加载按钮并显示任务进度，几百 MB 的 TXT 不再冻结界面。
- **复核统计不再复制整表**：`_update_compare_statistics` /
  `_update_compare_range_label` 改为只计数；`_current_compare_radar_df` 全范围
  直接返回原表、部分范围用切片视图，参数变化时不再复制几百 MB 数据；真值时间
  单位推断改为最多 20 万点抽样。
- **测试**：新增懒加载、根版本复用、归一化零拷贝、数据绘图/真值复核后台截取、
  真值加载负载建库、频谱后台加载等回归用例；全量 450 passed / 1 failed（
  `test_truth_review_panel` 的布局用例仍为既有「无 CJK 字体」环境失败）。

### 数据复核 · 单界面收拢与真值数据预处理（2026-12-15）

- **单界面**：移除页内「数据绘图 / 真值复核」子页签（workspace_tabs）。左栏收为
  四页「数据 / 预处理 / 绘图 / 真值」——原「变量」页与「视图设置」合并为「绘图」页
  （列表在上、设置组在下）；真值复核成为左栏附加功能区页，右栏在进入时自动切到
  「真值结果」视图（对齐操作条 + 结果图列表 + 指标统计），并隐藏图组操作条与
  绘图统计区，退出时恢复。
- **真值数据版本化预处理**（用户需求：真值长度不合理时可截取/过滤）：
  `_apply_compare_truth_payload` 统一经 `VersionStore.open` 建库（写入真值文件自己的
  `image/`）；新增「真值数据与预处理」组：① 曲线列 + 图上拖选（`btn_truth_pick_range`
  → `RangeSelectDialog` 回填起止行）② 截取行（1 起始含首尾）③ 按数值过滤，
  每次生成真值子版本，「上一版本 / 原始版本」回退；处理后同步 `compare_truth_df`
  并使复核结果失效（提示重新对齐）。
- **修复**：真值区隐藏的雷达预处理兼容控件此前被 GC 连带删除（`RuntimeError:
  wrapped C/C++ object deleted`），改为持有引用并 hide。
- **测试**：`test_truth_preprocessing_creates_versions_and_updates_input`
  （截取→过滤→回退、image/ 落盘、复核输入随版本更新）；
  全量 442 passed / 1 pre-existing env fail；`ui_audit --pages 数据复核` 0 error。

### 数据复核 · 页签合并与绘图外置（真值复核并入数据绘图）

- **合并页签**：「数据可视化处理」与「数据真值复核」合并为「数据复核」单页，
  页内「数据绘图 / 真值复核」工作区切换；真值复核默认接入数据绘图当前数据集与
  版本（`TruthReviewPanel.shared_radar_provider`），手动「另选雷达文件」后进入
  手动模式不再跟随；主窗口去掉 CompareAnalysisMixin 基类与真值复核页签工厂，
  首页 12 工具收敛为 11 工具（新「数据复核」卡 = 折线+真值虚线 glyph）。
- **绘图外置**：新增 `radar_tool/figure_window.py`（`FigureWindow` 无模态独立图窗
  + `FigureWindowManager` 按 key 复用 + `save_figure_png_pdf` 600 dpi PNG+PDF）。
  数据绘图：右侧改为「图组列表 / 数据表」双视图，画布不再嵌入；「绘制/叠加绘制」
  打开独立图窗，「保存 PNG+PDF」直接写源目录 `image/`。
  真值复核：9 类结果图改为「结果图列表 + 单开/批量打开」，粗对齐后自动打开差值图、
  精对齐后自动打开对比图。
- **论文·紧凑样式档**：`PAPER_COMPACT_RC_PARAMS`（紧凑版式 + Times/宋体/STIX），
  成为图窗与导出的默认档；`DEFAULT_STYLE_LABEL='论文·紧凑'`。
- **兼容**：`plot_data`、`plot_items`、`add_selected_to_plot`、`export_current_plot`
  等既有接口不变；`compare_figures`/`compare_canvases` 字典保留（导出批次仍写 9 图）。
- **测试**：`test_truth_review_panel` 断言迁移（9 结果图 + 列表契约、共享数据契约），
  新增 `test_paper_compact_profile_blends_matlab_layout_with_paper_fonts`；
  全量 441 passed / 1 pre-existing env fail；`ui_audit` 全 22 页 0 error / 0 warn。

### 数据可视化 · 版本化重构（并入挂飞试验数据处理工作流）

- 新增 `radar_tool/viz_versions.py`：不可变版本树 + `image/<主名>_versions.json` /
  `<主名>_vNNN.csv` 持久化；截取行、数值筛选、移除 NaN/∞、保留变量均生成子版本，
  支持父/子关系、删除叶子版本、源数据变更自动追加根版本；磁盘不可写时降级为内存
  版本并告警。清单校验覆盖路径穿越、重复版本号、父子成环与损坏清单隔离。
- 新增 `radar_tool/viz_range_dialog.py`：在对话框曲线中拖动选择起止采样行（1 起始、
  含首尾），回填主面板后截取成新版本。
- 预处理页分区：「① 按行截取」（曲线列/起止行/图上拖选）与「② 按数值过滤」
  （过滤列/最小最大值）各自成组，可单独执行或先后执行；底部新增「先截取再筛选」
  组合按钮，先试算过滤再依次生成两个子版本，任一步无效则不落任何版本。
- 重构 `visualization_panel.py`：左栏拆为「数据 / 预处理 / 变量 / 视图」四页，右栏
  聚焦「图组操作 + 图组页签 + 画布」；绘图设置从侧栏底部移到「视图」页，避免
  1024×640 下挤占画布；数据集/版本/曲线列表高度收敛。
- 新增紧凑出图档 `app_config.COMPACT_RC_PARAMS` 与 `plotting.plot_values` /
  `finish_axis_style`；默认紧凑档，同一数据源只显示变量名，跨源/跨版本带 `[vNNN]`。
- 导出默认落到源目录 `image/`，命名 `<数据名>_<版本>_figure_NN`，PNG 可同时生成
  同名 PDF；`FigureExportWorker` 支持多文件与样式档。
- 兼容旧接口：`plot_items` / `add_selected_to_plot` / `plot_data` / 子图共享轴 /
  跨图联动 / 表格视图 / 统计量 / 多数据集管理保持可用。
- 测试：新增 `tests/test_viz_versions.py`（14 项）与 `tests/test_viz_panel.py`（6 项）；
  相关模块回归 65 项通过，`ui_audit --pages 数据可视化处理` 0 error / 0 warn。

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
