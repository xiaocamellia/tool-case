# UI 改动截图索引（对应你列的 8 条诉求）

> 渲染方式：windows 平台真实渲染（offscreen 在本机会丢中文字形，故不用）。
> 生成脚本：`scripts/_ui_verify_shots.py`（只读构建后 grab，不改产品逻辑）。

| # | 诉求 | 截图 | 可见差异 |
|---|---|---|---|
| 1 | 进度条效果差 | `artifacts/ui_verify/01_progressbar.png` | 0/40/100 三态：条高 6→16px、圆角、百分比文字可见 |
| 2 | 时间插值控件不对齐 | `artifacts/ui_verify/03_compare_time_block.png` | 左右两列标签统一右对齐、列宽一致，控件列等宽 |
| 3 | 协议摘要没结构化 | `artifacts/ui_shots13/shots/格式转换_1280x800.png` | 协议摘要改为右对齐键 + 正文值，五行对齐成栅格 |
| 4 | 自定义频率无单位 | `artifacts/ui_verify/02_array_freq_unit.png` | 「频率: 自定义」右侧出现 Hz/MHz/GHz 下拉 |
| 5 | 指标计算器空白 | `artifacts/ui_shots13/shots/指标计算器_1280x800.png` | 输入区下方空白消除，结果卡紧跟公式条 |
| 6 | 误差预算字段不全 | `artifacts/ui_shots13/shots/坐标系账本_1280x800.png` | 六列表头完整显示（原来被截断） |

## 已知不足

- 进度条 100% 时百分比文字压在蓝色块上，对比偏低（Qt 的 QSS 无法按进度切换文字色）。要更好需把百分比移到条外单独标签，属额外改造。
- 时间插值组底部的「雷达原始: 0 点 / GPS 插值前: …」仍是纯文本行，未做结构化（你列的 2b 项，尚未改）。

---

## 第二轮补充（2026-12-03 · 剩余 5 处）

| 诉求 | 截图 | 结论 |
|---|---|---|
| 进度条百分比外移 | `artifacts/ui_verify2/01_progress_percent.png` | 0/43/100 三态文字均在条外，n700 对比 ≥7:1 |
| 状态文本结构化（含时间插值指标行） | `artifacts/ui_verify2/02_stats_keyvalue.png` | 键右对齐成栅格，.text() 断言 7 处全过 |
| 模板生成区字体 | `artifacts/ui_verify2/03_array_font.png` | 与同页指标表同族（Segoe UI），孤例消除 |
| 全局小字对比度 | `artifacts/ui_verify2/04_color_ladder.png` | n500/n600 加深后 4 背景全 ≥4.5:1 |
| 机检+回归 | `artifacts/ui_audit/report.md` | 0 error / 10 warn；44 定向测试全过 |
