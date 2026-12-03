# T1F · UI 优化收尾核验（8 项诉求逐条对照）

> 基线：`4355527`（工作区另有 8 项优化改动，未提交）
> 门禁：`python scripts/ui_audit.py --platform windows --sizes 1024x640,1280x800` → **24 页 / 0 error / 10 warn（A11×10）**，与基线口径一致，warn 未增加。

## 逐条对照

| # | 你的诉求 | 状态 | 做法 / 证据 |
|---|---|---|---|
| 1 | 进度条效果很差 | ✅ 已改 | `QProgressBar` 6px→16px、圆角、百分比文字可读，补 disabled 态（`ui_theme.py`） |
| 2 | 时间插值控件不对齐 | ✅ 已改 | 四列栅格两列标签统一右对齐 + 列最小宽 104px，两列控件等宽伸展（`compare_analysis.py`） |
| 2b | 雷达原始/过滤等状态文本只是简单显示 | ⬜ 未改 | 现为纯 QLabel 行，需改用结果卡/键值面板，属结构改造，单独做 |
| 3 | 协议摘要没有结构化表达 | ✅ 已改 | 键右对齐加粗色阶 + 值可选文本 + 列宽对齐（`format_conversion_panel.py`） |
| 4 | 模板生成区域字体奇怪 | ⬜ 未改 | 该表数值列刻意用等宽字体（注释记录：中文字体下 `-0.052` 会被 elide 成 `-0....`）；若要换需先解决列宽，不能直接改字体 |
| 5 | 自定义频率不能选单位 | ✅ 已改 | 自定义模式新增 Hz/MHz/GHz 下拉，切换时按物理量换算显示值（`array_designer.py`） |
| 6 | 指标计算器大量空白、结果被挤到底 | ✅ 已改 | 滚动区改"贴合内容"，剩余空间放到结果卡下方（`calc_ui.py`） |
| 7 | 误差预算分解字段显示不全 | ✅ 已改 | 数据落表后按角色字体重新计算列宽（`coord_ledger_panel.py`） |
| 8 | 整体控件小字 + 白底不明显 | ⬜ 未改 | 要动 `TOKENS`（文字色/字号阶）与白底对比，属全局视觉参数，需单独评估并全量重跑审计 |

**统计：已改 6 项，未改 3 项（含 2b）。**

## 改动清单（`git diff --stat`）

```
radar_tool/array_designer.py          +44
radar_tool/calc_ui.py                  +7
radar_tool/compare_analysis.py        +19/-8
radar_tool/coord_ledger_panel.py       +2
radar_tool/format_conversion_panel.py  重写协议摘要段
radar_tool/ui_theme.py               +135
```

## 过程记录（供复盘）

- 子代理连续 4 次预算熔断，全部改由主 Agent 直接实施。
- 两次自伤已修复：① 用 `String.replace` 写入含 `$'` 的 Python 正则导致 `array_designer.py` 被截断（已 checkout 回滚重做）；② 按行号切片改 `format_conversion_panel.py` 时误删 `entries` 元组，已重建并跑通导入。
- 协议摘要先试过 QTableWidget：640 高窗口下 5 行需 162px、父容器仅 137~158px，触发 A06/A07，遂回退为对齐栅格。

## 下一步

1. 未改的 3 项按 2b → 4 → 8 顺序做，第 8 项动令牌前先出前后对比供你确认。
2. 全部确认后统一提交（当前未 `git add`、未 commit，可随时回退）。
