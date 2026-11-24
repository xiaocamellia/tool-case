---
feature: truth-review-dual-rate-interpolation
status: delivered
updated: 2026-07-16
source: feature/truth-review-dual-rate-interpolation
---

# 数据真值复核：雷达/GPS 双侧独立频率插值与时间域对齐

## Report

**What was built** — 数据真值复核页支持雷达/GPS 各自从现有帧率插值到各自独立目标帧率（Hz/ms 切换联动），GPS 时间来源可选时间列或帧率；双侧插值后在秒域完成粗/精时间域对齐（公开 mapping 仍以雷达目标样点表示偏移）；导出 00/03/04/05/09 与统计/图反映双侧四频率与 GPS 时间来源；帧率模式 UTC 列写 NaN；05 明确为 GPS 单侧目标频率网格产物。

**Verification** —
- `pytest tests/test_truth_review.py tests/test_truth_review_panel.py -q` → **31 passed**
- `pytest tests/ -q` → 251 passed, 15 skipped, 1 failed `test_release_pipeline.py::test_dependency_lock_hashes_are_current` → **PRE-EXISTING**（基线 619bfc6 同样失败，与本特性无关）
- Review：独立 subagent 三轮，最终 **APPROVE**（T1–T7 验收齐；首轮/次轮指出 T5 导出断言缺口与 05 网格非判别性，已补 `test_export_zero_five_grid_uses_gps_target_not_radar_cadence` 等修复）

## [S1] Problem

现状数据真值复核页只做「GPS 按时间列插到雷达节拍（默认 128 ms）」，雷达从不插值；对齐在统一的 1:1 样点轴上完成。用户需要：

1. 雷达、GPS **各自**从作者提供的现有帧率插值到**各自独立**的目标帧率（两侧目标可不同）；
2. GPS 时间基准可选「时间列」或「帧率」；雷达侧用现有帧率构造时间轴，不编造 UTC；
3. 双侧插值完成后直接做**时间域映射**对齐，不再强制两侧同采样率的 1:1 样点轴；
4. 频率输入支持 Hz 与 ms 切换联动（间隔 ms = 1000/Hz）；
5. 预处理、粗/精两阶段、bias、多维剔野、批次导出等既有能力保持可用，导出/配置 JSON/图须反映新的双侧频率与插值参数。

## [S2] Design

### S2.1 输入模型（四个频率 + 单位联动 + GPS 时间来源）

UI 新增/替换控件（均在「时间插值、两步对齐与数据统计」组内，替换现有单一 `spin_cmp_radar_interval`）：

| 控件 | 含义 | 默认值 |
|---|---|---|
| `combo_cmp_rate_unit` | 频率显示单位：`Hz` / `ms` | `ms`（与现状显示一致） |
| `spin_cmp_radar_existing` | 雷达**现有**帧率（作者数据帧率） | 128 ms ↔ 7.8125 Hz |
| `spin_cmp_gps_existing` | GPS **现有**帧率（作者数据帧率） | 256 ms ↔ 3.90625 Hz |
| `spin_cmp_radar_target` | 雷达**目标**帧率 | 128 ms ↔ 7.8125 Hz（= 现有，缺省不重采样雷达） |
| `spin_cmp_gps_target` | GPS **目标**帧率 | 128 ms ↔ 7.8125 Hz（= 雷达目标，保持旧「插到雷达节拍」默认行为） |
| `combo_cmp_gps_time_source` | GPS 时间来源：`时间列` / `帧率` | `时间列` |

联动规则：

- 单位切换时，四个频率控件的显示值整体换算：`ms = 1000 / Hz`，`Hz = 1000 / ms`；控件 range/decimals 随单位调整；内部 payload **一律以 Hz 为准**。
- `GPS 时间来源 = 时间列`：显示并启用「GPS 时间列 + 时间单位」（现有控件）；`spin_cmp_gps_existing` 禁用（其值不参与计算）。
- `GPS 时间来源 = 帧率`：禁用时间列/时间单位控件；GPS 时间轴由 `t[j] = j / gps_existing_hz`（秒）构造；**不读取时间列，不产出绝对 UTC**。
- 插值方式：沿用现有单一 `combo_cmp_interpolation`（linear/nearest/cubic），**双侧共用**。
- 所有频率控件、单位控件、GPS 时间来源控件变化 → `_invalidate_compare_result()`；并加入 `_set_compare_busy` 的 enable/disable 列表。

**不设**第三段「对齐目标频率」。

### S2.2 时间轴与双侧插值（compare_core）

统一以**相对秒**为内部时间单位。设过滤/截取后雷达相对样点 `radar_sample = source_indices - source_indices[0]`。

**雷达侧时间轴（源）**：`t_radar_src[i] = radar_sample[i] / radar_existing_hz`。雷达无真实时间列，不构造 UTC。

**雷达重采样到目标**：

- 若 `radar_target_hz == radar_existing_hz`（相对容差 1e-9）：**不重采样**，保留（可能因过滤而不连续的）原样点及其 `t_radar_src`（保持现状缺口语义，过滤掉的样点不会被插值填回）。
- 否则：在 `[0, t_radar_src[-1]]` 上构造均匀网格 `t_radar[k] = k / radar_target_hz`（k 至 `floor(t_max * radar_target_hz)`），对每个雷达序列 `interpolate_at(t_radar_src, values, t_radar, method)`。重采样后结果表行数 = 目标网格点数。

**GPS 源时间轴**：

- `时间列`：沿用现有换算（`gps_time * factors[unit]`，相对首个有限值的 elapsed 秒）。
- `帧率`：`t_gps_src[j] = j / gps_existing_hz`。

**GPS 重采样到目标**：推广 `resample_gps_to_radar_cadence` 为

```python
def resample_values_to_rate(src_time_s, values, target_hz, method='linear'):
    # 返回 (src_time_s, grid_time_s, interpolated)
    # grid_time_s = arange(0, floor(t_max*target_hz)+1) / target_hz
```

旧函数名删除（调用方与测试同步改名），不再接受 `radar_interval_ms`/`time_unit` 参数（时间轴在上游已统一为秒）。

GPS **始终**重采样到目标网格（时间列不规则时必要；帧率模式下同率为近似恒等）。超出源时间范围的网格点为 NaN（不外推）。

### S2.3 时间域对齐（同一实现覆盖相同/不同目标帧率）

粗/精对齐一律在**秒域**上调用现有 `estimate_time_mapping` / `apply_time_mapping`：

- 参考侧：`(t_radar, radar_target_series)`；真值侧：`(t_gps_grid, gps_target_series)`。
- 粗对齐仍 `fixed_scale=1.0`（两侧均为真实秒，比例应 ≈1；禁止时长拉伸语义不变）。
- 精对齐结构不变：粗映射 → `_paired_outlier_mask` 多维剔野 → 在雷达目标样点上重估偏移。
- **不设**「相同时退回样点路径」的分支：相同目标帧率只是本实现的特例；验收必须同时覆盖相同与不同帧率。

**手动偏移 UI**：标签改为「粗对齐时间偏移」，单位 ms（替换原「样点」）；payload 中 `manual_offset_s = ms / 1000`（与秒域一致）。正值语义：将真值时间轴向后平移（与现 tooltip 一致）。

**公开 mapping 字段**（`_sample_mapping`，保持对外样点语义兼容）：

- 内部映射为秒域：`q_gps_s = query_scale * t_radar_s + query_offset_s`。
- `_sample_mapping(mapping, radar_target_hz)` 将秒转换为**雷达目标样点**：
  - `query_offset_samples = query_offset_s * radar_target_hz`
  - `manual_offset_samples = manual_offset_s * radar_target_hz`
  - `shift_samples = time_shift_s * radar_target_hz`
  - `query_scale` 无量纲，原样保留（现有测试断言 `query_scale == 1.0` 应继续成立）。
- 公开字段仍**不**暴露 `query_offset_s` / `manual_offset_s`（与现有 panel 测试一致）。

### S2.4 结果结构与 metrics_summary

`_compute_truth_review` 返回结构保持现有键；语义变化：

| 键 | 新语义 |
|---|---|
| `radar_sample` | 雷达**目标**样点索引 `0..n-1`（目标=现有时与现状一致） |
| `truth_sample` | GPS **源**时间轴（相对秒） |
| `gps_interpolated_sample` | GPS **目标**网格时间轴（相对秒） |
| `result` / `metric_results` | 行数 = 雷达目标样点数；列名不变 |

`metrics_summary` 字段：

- **新增**：`radar_existing_hz`、`radar_target_hz`、`gps_existing_hz`（帧率模式下为有效值；时间列模式为 UI 当前值或 `null`——实现取 UI 值写入，计算不使用）、`gps_target_hz`、`gps_time_source`（`'column' | 'rate'`）、`radar_samples_before_interpolation`、`radar_samples_after_interpolation`。
- **保留**：`radar_interval_ms` 语义改为 **雷达目标间隔 ms = 1000 / radar_target_hz**（导出/旧消费方兼容）；`gps_time_unit`、`gps_time_column`（帧率模式 `gps_time_column` 写 `''`）；`truth_samples_before/after_interpolation`（GPS 源/目标点数）；`interpolation`、`metrics`、`fields`、`outlier_removal` 等不变。

payload 新增键：`radar_existing_hz`、`radar_target_hz`、`gps_existing_hz`、`gps_target_hz`、`gps_time_source`。**不做**旧 `radar_interval_ms` 键的兼容适配；测试与调用方直接改用新键。

### S2.5 UI 统计与图

- 统计文案：用「雷达现有/目标、GPS 现有/目标、GPS 时间来源、插值方式」替代单一「雷达采样间隔」行（粗/精两处 stats 文本同步）。
- `_plot_raw_data`：横轴改为**相对时间 (s)**——雷达 `radar_sample / radar_existing_hz`，GPS 源 elapsed 秒；xlabel 改为 `相对时间 (s)`。
- `_plot_interpolation_comparison`：横轴为 GPS 源/目标时间（秒）；插值曲线 label 改为 `GPS 时间插值后（目标频率 …）` 语义；xlabel `相对时间 (s)`。
- 粗/精对齐、误差、分布等结果图横轴仍为**雷达目标样点索引**（结果表行轴），不变。
- 图件_03 导出文件名不变；图内标注两侧目标频率与插值方式（通过 stats/标题已有参数行体现即可，不强制改 PNG 文件名）。

### S2.6 导出

- `00_导出元数据.json` → `parameters` 增加 `rate_configuration`：`{radar_existing_hz, radar_target_hz, gps_existing_hz, gps_target_hz, gps_time_source, interpolation}`；`interpolation` 键保留现有写法（现为 `metrics_summary['interpolation']` 字符串，原样）。
- `09_复核配置.json`：`review_configuration = metrics_summary`，自动携带全部新字段，无需改 `TruthReviewConfig` schema。
- **UTC 规则**：
  - `gps_time_source == 'column'`：保持现有公式，但间隔用雷达目标间隔、映射先换算到秒：
    `query_s = query_scale * (radar_sample / radar_target_hz) + query_offset_s`，
    `UTC = gps_utc_origin + query_s * 1000 / unit_to_ms[gps_time_unit]`；查值范围用 GPS 目标网格秒域判定。
  - `gps_time_source == 'rate'`：所有 `*_utc_time` 列写 **NaN**（不编造 UTC）；`04` 的 `GPS原始UTC时间` 同样 NaN；相对时间列（`gps_interpolated_time_ms` 等）照常。
- **`05_GPS时间插值数据.csv` 语义（明确不扩展为双侧）**：仍为 **GPS 单侧**插值产物，网格 = GPS **目标**频率（不再隐含「插到雷达节拍」）；列：`gps_interpolated_sample_index`（目标样点 0..m-1）、`gps_interpolated_time_ms`（= index * 1000/gps_target_hz）、`GPS插值UTC时间`（仅 column 模式）、单位列、各维插值原始/修正列。
- **雷达侧插值产物**：不新增文件；`03_雷达测量数据.csv` 改为**参与对齐的雷达目标频率序列**（重采样后的值；目标=现有且无过滤缺口时与现状一致），并增加列 `雷达相对时间秒(radar_relative_time_s)`；`雷达原始样点索引` 在目标≠现有时写换算估计值 `source_indices[0] + t * radar_existing_hz`（浮点；相同时为整数恒等）。
- `01/02/06` 中 UTC 列按上述 UTC 规则；其余列结构不变。双语表头、`write_dataframe_csv`、原子批次导出规则不变。
- 图件清单 01–09 文件名不变。

### S2.7 既有能力保持

雷达过滤/截取、粗→精两阶段、bias（仅精对齐）、多维度剔野、`compare_all` 算法优选、预处理版本失效（`preprocess_revision`）、后台任务取消/忙碌控制、批量导出与配置 JSON——行为保持，仅随上列参数语义扩展。

### S2.8 设计文档同步

`docs/设计文档/数据真值复核设计文档.md` 中与本变更冲突的表述（「GPS 插值到雷达节拍 1:1」「雷达采样间隔单一参数」「05=插值到雷达节拍」等）同步改为双侧频率 + 时间域对齐模型；仅改受本特性影响的段落，不整篇重写。

## [S3] Out of Scope

- 独立的「插值」页签或独立插值工具页；
- 抽出供可视化等模块复用的共享插值服务/新模块（允许在 `compare_*` 内抽本地函数）；
- 第三段「对齐目标频率」输入；
- 双侧各自独立的插值方式控件（共用一个）；
- 雷达 UTC/绝对时间编造；
- 非真值复核页的其它对齐入口（`alignment.run_alignment` 旧路径）改动。

## Tasks

- [x] T1: compare_core 双侧重采样与秒域对齐核心 — acceptance: `resample_values_to_rate` 单测通过；`_compute_truth_review` 在「相同目标帧率」与「不同目标帧率」两组 payload 下均产出正确秒域 mapping 与结果行数；`metrics_summary` 含全部新字段 (covers: S2.2, S2.3, S2.4)
- [x] T2: UI 四频率/单位联动/GPS 时间来源控件 — acceptance: 面板测试断言 Hz↔ms 切换换算正确、时间来源切换联动禁用、payload 携带新键；busy 列表与失效联动覆盖新控件 (covers: S2.1)
- [x] T3: compare_workers / compare_data 接线 — acceptance: 粗+精两阶段在「不同目标帧率」数据上端到端跑通（panel 测试）；时间来源=帧率时不再强制时间列 (covers: S2.1, S2.4)
- [x] T4: compare_plot 统计与横轴秒域化 — acceptance: raw/interpolation 图横轴为相对秒；stats 文案含双侧四频率与 GPS 时间来源；结果图仍用雷达目标样点轴 (covers: S2.5)
- [x] T5: compare_export 导出扩展 — acceptance: 导出测试断言 `rate_configuration` 存在、05 网格=GPS 目标频率、帧率模式 UTC 全 NaN、column 模式 UTC 数值正确、03 含雷达相对时间秒列 (covers: S2.6)
- [x] T6: 测试基线修复与新增覆盖 — acceptance: `pytest tests/test_truth_review.py tests/test_truth_review_panel.py` 全绿；新增相同/不同帧率、Hz/ms 联动、GPS 双时间来源用例 (covers: S2.2, S2.3, S2.1)
- [x] T7: 设计文档同步 — acceptance: 设计文档中 1:1 节拍/单一间隔/05 语义表述已改为本 Spec 模型 (covers: S2.8) — depends: T1–T5

## Journey log

- Review 首轮指出 T5 仅有配置元数据断言、缺 05 网格与帧率模式 UTC 用例；补测后次轮指出「两侧目标相同时 05 步长断言无法区分 GPS 目标与雷达节拍」——导出验收必须用 `gps_target ≠ radar_target` 的判别性样例（`test_export_zero_five_grid_uses_gps_target_not_radar_cadence`）。
- UI 左栏新增四频率后在 1400×900 下出现滚动条（TR-04）：通过合并备选维度入操作区、压缩组间距与 spin 最大宽度收回无滚动；后续加控件需复测 `test_initial_split_shows_complete_left_control_panel`。
- `PowerShell` 批量 `Get-Content/Set-Content` 会破坏 UTF-8 中文源文件，编辑必须走 Edit 工具或显式 UTF-8 脚本。
