# 需求单 · UI 修改范围界定（T1 产品）

- 文档编号：T1-UR-2026-12-03
- 状态：范围已界定，可验收（用户加码项见 §6）
- 上游依据：任务原文「UI修改」；现行规范 docs/优化文档/UI设计-总览与规范.md；实测基线 artifacts/ui_audit/report.json、artifacts/ui_shots/report.json

## 1. 结论（一句话）

本轮 UI 修改 = 5 个页面的配置栏由手写 QScrollArea 迁移为 ui_layout.bounded_scroll()，使几何审计 A11 警告由 10 条降为 0 条，error 保持 0；不触设计令牌、不动业务逻辑、不改其余页面。

可见结果：配置栏滚动容器统一走 boundedPane（复用同一套滚动条 QSS）；布局、文案、操作路径不变；改动前后样张逐页一致，滚动条仅按视口自然出现。

## 2. 范围：改哪个页面/组件（对应 A1）

| 编号 | 页面 | 文件:行 | 现状 | 期望 |
|---|---|---|---|---|
| UR-1 | 数据可视化处理 | radar_tool/visualization_panel.py:599 | 手写 QScrollArea() 构造配置栏滚动容器，未设 boundedPane，审计判 A11 | 改用 ui_layout.bounded_scroll()，按现值传 horizontal_policy/min_width/max_width |
| UR-2 | 数据真值复核 | radar_tool/compare_analysis.py:93 | 同上 | 同上 |
| UR-3 | 干涉仪测向仿真 | radar_tool/interferometer_sim.py:130 | 同上，且 QScrollArea 为函数内 import（第 129 行） | 同上，删除函数内 import |
| UR-4 | 测向校正自动化 | radar_tool/calibration_panel.py:247 | 同上 | 同上 |
| UR-5 | 频谱分析 | radar_tool/spectrum_panel.py:277 | 同上 | 同上 |
| UR-6 | 形态对齐样例（只读） | radar_tool/checksum_panel.py:242、radar_tool/coord_ledger_panel.py:615 | 已用 bounded_scroll，审计 0 warn | 不改动，作为迁移目标形态 |

- 判定依据：radar_tool/ui_audit.py:237 对「配置栏滚动条可见且未设 boundedPane」记 A11 warn。
- 规范入口：radar_tool/ui_layout.py:375 bounded_scroll()（有界滚动容器，setProperty('boundedPane', True)）。
- 实测 A11 滚动条最大值示例（1024 档）：数据可视化处理 454、数据真值复核 485、干涉仪测向仿真 390；全量数值见 artifacts/ui_audit/report.json。

## 3. 验收标准（逐条可判定，对应 A2）

| 编号 | 判定方法（可执行） | 通过阈值 |
|---|---|---|
| AC-1 | python scripts/ui_audit.py --platform windows --sizes 1024x640,1280x800 | exit 0；report.json 的 summary.errors=0 且 summary.warnings=0（改前 10） |
| AC-2 | 读同份 report.json 按页统计 | 5 页×2 档 A11 全为 0；其余 7 页×2 档维持 0 |
| AC-3 | python scripts/ui_audit.py --platform windows --sizes 1024x640 --shots --out artifacts/ui_shots | exit 0、24 张样张齐全；逐页对照改前 artifacts/ui_shots/shots/，差异仅滚动条 |
| AC-4 | pytest -q（TEMP/TMP 指到仓库外） | 失败用例数 ≤ 改动前基线，且无新增失败用例名 |
| AC-5 | 对 git diff 扫描 | 新增 #RRGGBB 字面量 0 处、新增 setStyleSheet 0 处、QSS 新增 font-* 0 处 |
| AC-6 | git diff --name-only | 仅 5 个面板文件（如需共享层则限 radar_tool/ui_layout.py）；无 algorithms/、*_core/、tests/ 变更 |

## 4. 不修改项（对应 A3）

1. 设计令牌冻结：ui_theme.py 的 TOKENS_LIGHT / DARK_TOKENS / SIZES_PX / SPACING_PX / FONT_SIZES_PX 及圆角、间距取值。
2. QSS 不声明 font-*；面板禁 #RRGGBB 字面量与 setStyleSheet（game_panel 棋盘豁免）。
3. 业务逻辑与算法：algorithms/、*_core/、checksum_core.py、compare_core.py、calc_formulas.py、simulation_service.py、data_loader.py、export_safety.py。
4. 12 页操作路径、配置键、导出格式与退出码（对外接口基线）。
5. 顶栏结构、页签清单、模块顺序、main_window.py 导航逻辑。
6. 暗色模式、SessionDataBus（方案 Phase 4）、打包链路与依赖。
7. 工作区现有 20 个未提交 UI 文件改动：不回退、不覆盖，作为本轮基线。
8. 测试不得放宽断言或删除用例以迁就实现。
9. v2_0_0 视觉改版方案中与冻结规范冲突项（QSS font-size 13px、L0-L3 新表面色、圆角 10/8、SectionCard/EmptyStateWidget 新组件、首页 1160px 居中）本轮不纳入。

## 5. 事实基线（可复核）

| 项 | 值 | 证据 |
|---|---|---|
| 几何审计 | 24 页 / 0 error / 10 warn（全部 A11） | artifacts/ui_audit/report.json |
| 单档 1024x640 | 12 页 / 0 error / 5 warn（全部 A11） | artifacts/ui_shots/report.json |
| 测试采集 | 440 tests（总览 §4 记载 349 passed/1 skipped 已过期） | python -m pytest --collect-only -q |
| 工作区未提交 UI 变更 | 20 文件、+830/-306 | git diff --stat |
| 改前样张 | 24 张（含 home_1024x640.png） | artifacts/ui_shots/shots/ |

## 6. 未决项与风险（交主 Agent 决策）

- Q1 范围确认：本轮是否仅执行 §2 的 5 页合规收口（默认：是）；若需可见视觉改动，须先给出页面与目标，并解冻对应规范条款。
- Q2 未提交变更归属：默认保留为基线，在变更说明中单列，不混入本轮 diff 归属。
- 未验证：迁移后是否触发既有 UI 测试失败，依赖 AC-4 实测。
- 未验证：docs/优化文档/体验/滚动容器/ 为空目录，README 所引《五页A11归零迁移规格》无法核对，本轮不以该文档为依据。
- 未验证：1920 宽档与 960x640 档未纳入本次审计口径。

## 7. 交付关系

本单交 T2 设计（按 §2 出迁移方案与改动前后对照点）、T3 工程（改 5 页）、T4 验证（按 §3 出报告）。

## 8. 本单对应任务验收

- A1 改哪个页面或组件 → §2（UR-1 至 UR-6）
- A2 可判定的验收标准 → §3（AC-1 至 AC-6）
- A3 不修改项 → §4（9 条）
