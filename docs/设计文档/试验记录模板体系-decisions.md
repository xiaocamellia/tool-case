# 试验记录模板体系 — 已锁定决策

> 状态：**已拍板，勿再分叉**（D1–D7 + D9 全按推荐）
> 日期：2026-11-25
> 规划依据：`docs/设计文档/试验记录助手模板体系规划.md`

| # | 决策 | 结论 |
|---|---|---|
| D1 | 模板存储 | **独立** `var/试验数据/templates.json`（与 `experiments.json` 平级，同套 storage 隔离/备份/原子写） |
| D2 | 实例结构 | **快照** `sections` 深拷贝进 record；默认不回写模板 |
| D3 | MVP 种子 | **`general` + `flight_field`（挂飞）**；暗室/系统联调 → P1 |
| D4 | steps 兼容 | 保存时由 sections 中 step 类条目 **镜像 `steps`**，保持一个版本周期 |
| D5 | 模板编辑器 | **MVP 不做**完整编辑器；只读种子 + 实例化 + 从模板新建；编辑器 → P1 |
| D6 | 时间 mode MVP | **`manual` + `on_complete`** + 记录级试验起止（`trial_time.start/end`）；`on_open` 等 → P1/P2 |
| D7 | 改内置模板 | 自动另存 **用户副本**（`builtin` 保持可恢复）；MVP 无编辑入口则仅播种与恢复语义预留 |
| D8 | 合并 | **本地合 main，不开 PR**；只提交本功能相关文件 |
| D9 | Word 导航大纲 | **方案 A**：单记录 记录=H1/章节=H2/步骤=H3；多记录 任务=H1/记录=H2/章节=H3/步骤=H4；真 Heading/`outlineLvl`，正文/字段/图注/封面不进导航；修现 `Report_H*` 无 outline 问题；v1 Legacy 同样可导航 |

## MVP 范围（§7.1）

M1 模板读写 → M2 种子播种 → M3 instantiate + v2 迁移 → M4 sections 填写页 → M5 时间 → M6 Word 大纲+章节 → M7 从模板新建 → M8 必要测试

## 明确不在 MVP

模板编辑器、导入导出、attachments、`on_open` 自动时间、另存为模板完整 UX、模板 diff、暗室/联调种子。
