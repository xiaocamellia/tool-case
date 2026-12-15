"""Comparison rendering and plotting helpers."""
import math
import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.backends.backend_qt5agg import (
    FigureCanvasQTAgg as FigureCanvas,
)
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView, QLabel, QMessageBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from .ui_theme import CHART_COLORS  # V2 §3.4 图表色板
from .ui_layout import fill_tooltip
from .error_ui import handle_ui_exception
from .logger import get_logger
from .plotting import style_axes_legend
from .figure_window import clear_figure_safely, is_qt_object_alive
from .compare_core import (
    METRIC_BY_KEY, _decimate_plot_arrays
)
logger = get_logger("compare_analysis")

class ComparePlotMixin:
    def _ensure_compare_canvas(self, key):
        """返回仍有效的画布；若 Qt 对象已销毁则重建，避免访问已删除 C++ 对象。"""
        canvas = self.compare_canvases.get(key)
        if not is_qt_object_alive(canvas):
            figure = Figure(figsize=(11, 5.5), dpi=110, facecolor='white')
            self.compare_figures[key] = figure
            canvas = FigureCanvas(figure)
            self.compare_canvases[key] = canvas
        return canvas

    def _prepare_compare_figure(self, key):
        """取得可安全重绘的 (figure, canvas)，必要时重建失效画布。"""
        canvas = self._ensure_compare_canvas(key)
        figure = self.compare_figures.get(key) or canvas.figure
        clear_figure_safely(figure, canvas)
        return figure, canvas

    def _render_compare_results(
        self, radar_sample, truth_sample, gps_interpolated_sample, results,
        mapping, alignment_candidates):
        radar_time_s = np.asarray(radar_sample, dtype=float) / (
            self._compare_rate_to_hz(self.spin_cmp_radar_target)
        )
        self._plot_raw_data(radar_time_s, truth_sample, results)
        self._plot_range_comparison(results)
        self._plot_interpolation_comparison(
            truth_sample, gps_interpolated_sample, results
        )
        self._plot_coarse_difference(results, radar_sample, title='精对齐后差值')
        self._plot_atmosphere_correction(
            results, getattr(self, 'compare_last_metrics', None)
        )
        self._plot_metric_grid('overview', results, radar_sample, mode='overview')
        self._plot_metric_grid('error', results, radar_sample, mode='error')
        self._plot_metric_grid('distribution', results, radar_sample, mode='distribution')
        self._plot_trajectory(results)
        self._plot_algorithm_comparison(alignment_candidates)
        self._fill_metrics_table(results)
        lines = [
            '阶段: 精对齐（已应用修正并同步剔除野点）',
            f"对齐方法: {mapping['method']}",
            f"样点映射: i_truth = {mapping['query_scale']:.8g} × i_radar "
            f"{mapping['query_offset_samples']:+.8g} 样点",
            f"参考维度: {METRIC_BY_KEY[self.combo_cmp_reference.currentData()]['label']}",
            f"插值方式: {self.combo_cmp_interpolation.currentText()}",
            self._compare_rate_summary_line(),
        ]
        overlap_line = self._compare_overlap_line(
            getattr(self, 'compare_last_metrics', None)
        )
        if overlap_line:
            lines.append(overlap_line)
        outlier = (self.compare_last_metrics or {}).get('outlier_removal')
        if outlier:
            for dimension in outlier.get('dimensions', ()):
                mode = (
                    '自动 MAD' if dimension['mode'] == 'auto_mad' else '手动阈值'
                )
                lines.append(
                    f"{dimension['metric_label']}野点判断: {mode}, "
                    f"阈值={dimension['threshold']:.6g} {dimension['unit']}, "
                    f"本维度判除={dimension['removed']} 点"
                )
            lines.append(
                f"多维度合并后同步保留={outlier['kept']} 点, "
                f"不保留={outlier['removed']} 点"
            )
        if 'lag_samples' in mapping:
            lines.append(f"互相关平移: {mapping['lag_samples']} 样点")
        if 'fit_score' in mapping:
            lines.append(f"标准化拟合损失: {mapping['fit_score']:.6g}")
        if len(alignment_candidates) > 1:
            lines.append('算法比较: 已按参考维度 RMSE 自动选择最优结果')
        lines.append('')
        for item in results.values():
            metrics = item['metrics']
            lines.append(f"{item['config']['label']}: RMSE={metrics['rmse']:.6g} MAE={metrics['mae']:.6g} P95={metrics['p95_abs']:.6g}")
        self.txt_cmp_stats.setPlainText('\n'.join(lines))
        self._mark_compare_figures_rendered(
            'raw', 'range', 'interpolation', 'coarse_difference',
            'atmosphere', 'overview', 'error', 'distribution', 'trajectory',
            'algorithms',
        )
    def _render_coarse_results(self, output):
        results = output['metric_results']
        radar_time_s = np.asarray(output['radar_sample'], dtype=float) / (
            self._compare_rate_to_hz(self.spin_cmp_radar_target)
        )
        self._plot_raw_data(radar_time_s, output['truth_sample'], results)
        self._plot_range_comparison(results)
        self._plot_interpolation_comparison(
            output['truth_sample'], output['gps_interpolated_sample'], results
        )
        self._plot_metric_grid(
            'overview', results, output['radar_sample'], mode='overview'
        )
        self._plot_coarse_difference(results, output['radar_sample'])
        self._plot_atmosphere_correction(
            results, output['metrics_summary']
        )
        self._fill_metrics_table(results)
        mapping = output['mapping']
        reference = results[output['metrics_summary']['reference_metric']]
        summary = output['metrics_summary']
        gps_source_label = (
            f"时间列“{summary.get('gps_time_column') or '—'}”"
            if summary.get('gps_time_source', 'column') == 'column'
            else '帧率'
        )
        lines = [
            '阶段: 粗对齐（尚未应用雷达/GPS修正）',
            self._compare_rate_summary_line(metrics_summary=summary),
            f"GPS 时间来源: {gps_source_label}",
            f"固定时间比例: {mapping['query_scale']:.6g}（禁止时长拉伸）",
            f"粗对齐偏移: {mapping['query_offset_samples']:+.6g} 雷达目标样点",
            f"参考维度平均差值: {reference['metrics']['mean_error']:.6g} "
            f"{reference['config']['unit']}",
        ]
        overlap_line = self._compare_overlap_line(summary)
        if overlap_line:
            lines.append(overlap_line)
        lines.extend([
            '',
            '请根据“粗对齐差值”图设置雷达修正，然后运行第 2 步精对齐。',
        ])
        self.txt_cmp_stats.setPlainText('\n'.join(lines))
        self._mark_compare_figures_rendered(
            'raw', 'range', 'interpolation', 'overview', 'coarse_difference',
            'atmosphere',
        )
        self._open_compare_figure('coarse_difference')

    def _compare_rate_summary_line(self, metrics_summary=None):
        """Human-readable dual-rate line for stats panels."""
        if metrics_summary is None:
            unit = self._compare_rate_unit()

            def fmt(hz):
                return f'{hz:.6g} Hz' if unit == 'Hz' else f'{1000.0 / hz:.6g} ms'

            existing_radar = self._compare_rate_to_hz(self.spin_cmp_radar_existing)
            target_radar = self._compare_rate_to_hz(self.spin_cmp_radar_target)
            existing_gps = self._compare_rate_to_hz(self.spin_cmp_gps_existing)
            target_gps = self._compare_rate_to_hz(self.spin_cmp_gps_target)
        else:

            def fmt(hz):
                return f'{hz:.6g} Hz'

            existing_radar = metrics_summary['radar_existing_hz']
            target_radar = metrics_summary['radar_target_hz']
            existing_gps = metrics_summary.get('gps_existing_hz')
            target_gps = metrics_summary['gps_target_hz']
        gps_existing_text = fmt(existing_gps) if existing_gps else '—'
        return (
            f'频率: 雷达现有={fmt(existing_radar)} → 目标={fmt(target_radar)}; '
            f'GPS现有={gps_existing_text} → 目标={fmt(target_gps)}'
        )

    @staticmethod
    def _compare_overlap_line(metrics_summary):
        """粗/精对齐只统计重叠区间：显示区间与样点数，便于核对。"""
        if not metrics_summary:
            return ''
        samples = metrics_summary.get('alignment_overlap_samples')
        if samples is None:
            return ''
        text = f'对齐重叠: {int(samples)} 样点'
        total = metrics_summary.get('radar_target_samples_total')
        if total:
            text += f' / 雷达目标 {int(total)} 点'
        start = metrics_summary.get('alignment_overlap_start_s')
        end = metrics_summary.get('alignment_overlap_end_s')
        try:
            if (
                start is not None and end is not None
                and np.isfinite(float(start)) and np.isfinite(float(end))
            ):
                text += (
                    f'（雷达相对时间 {float(start):.3f}–'
                    f'{float(end):.3f} s）'
                )
        except (TypeError, ValueError):
            pass
        return text

    def plot_compare_raw_data(self, checked=False, show_errors=True):
        del checked
        if self.compare_test_df is None or self.compare_truth_df is None:
            if show_errors:
                QMessageBox.information(self, '数据未就绪', '请先加载雷达数据与真值数据')
            return
        try:
            radar_df = self._current_compare_radar_df()
            if radar_df is None or radar_df.empty:
                raise ValueError('当前雷达截取范围没有数据')
            configs = self._enabled_metric_configs()
            source_indices = self._current_compare_radar_source_indices().astype(float)
            radar_sample = source_indices - source_indices[0]
            radar_time_s = radar_sample / self._compare_rate_to_hz(
                self.spin_cmp_radar_existing
            )
            gps_time_source = (
                self.combo_cmp_gps_time_source.currentData() or 'column'
            )
            if gps_time_source == 'rate':
                gps_time_s = (
                    np.arange(len(self.compare_truth_df), dtype=float)
                    / self._compare_rate_to_hz(self.spin_cmp_gps_existing)
                )
            else:
                time_column = self.combo_cmp_truth_time.currentData()
                if time_column is None:
                    raise ValueError('请选择 GPS 时间列')
                gps_time = pd.to_numeric(
                    self.compare_truth_df[time_column], errors='coerce'
                ).to_numpy(dtype=float)
                factors = {'s': 1000.0, 'ms': 1.0, 'us': 0.001}
                gps_time_ms = gps_time * factors[
                    self.combo_cmp_truth_time_unit.currentData()
                ]
                first_time = gps_time_ms[np.isfinite(gps_time_ms)]
                if len(first_time) < 2:
                    raise ValueError('GPS 时间列的有效值不足（至少需要 2 个）')
                gps_time_s = (gps_time_ms - first_time[0]) / 1000.0
            raw_results = {}
            for config in configs:
                raw_results[config['key']] = {
                    'config': config,
                    'raw_radar': pd.to_numeric(
                        radar_df[config['radar_col']], errors='coerce'
                    ).to_numpy(dtype=float),
                    'raw_truth': pd.to_numeric(
                        self.compare_truth_df[config['truth_col']], errors='coerce'
                    ).to_numpy(dtype=float),
                }
            self._plot_raw_data(radar_time_s, gps_time_s, raw_results)
            self._plot_range_comparison(raw_results)
            self._mark_compare_figures_rendered('raw', 'range')
            self._open_compare_figure('raw')
            self.status_label.setText('已按真实 GPS 时间位置绘制未对齐、未修正的原始数据')
        except Exception as exc:
            if show_errors:
                handle_ui_exception(
                self, logger, '绘制原始数据', exc
            )
            else:
                raise
    def _plot_raw_data(self, radar_time_s, gps_time_s, results):
        figure, canvas = self._prepare_compare_figure('raw')
        count = len(results)
        columns = 2 if count > 1 else 1
        rows = int(math.ceil(count / columns))
        for index, item in enumerate(results.values(), 1):
            ax = figure.add_subplot(rows, columns, index)
            config = item['config']
            radar_plot_x, radar_values = _decimate_plot_arrays(
                radar_time_s, item['raw_radar']
            )
            truth_plot_x, truth_values = _decimate_plot_arrays(
                gps_time_s, item['raw_truth']
            )
            ax.plot(radar_plot_x, radar_values, color=CHART_COLORS[0], linewidth=1.2, label='雷达原始')
            ax.plot(truth_plot_x, truth_values, color=CHART_COLORS[3], linewidth=1.1, linestyle='--', label='真值原始')
            ax.set_title(config['label'])
            ax.set_xlabel('相对时间 (s)')
            ax.set_ylabel(config['unit'])
            style_axes_legend(ax)
            ax.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    def _plot_range_comparison(self, results):
        figure, canvas = self._prepare_compare_figure('range')
        original = getattr(self, 'compare_test_original_df', None)
        if original is None:
            original = self.compare_test_df
        selected_indices = self._current_compare_radar_source_indices()
        count = len(results)
        columns = 2 if count > 1 else 1
        rows = int(math.ceil(count / columns))
        for index, item in enumerate(results.values(), 1):
            axis = figure.add_subplot(rows, columns, index)
            config = item['config']
            original_values = pd.to_numeric(
                original[config['radar_col']], errors='coerce'
            ).to_numpy(dtype=float)
            base_indices = getattr(
                self, 'compare_test_original_source_indices', None
            )
            if base_indices is None or len(base_indices) != len(original_values):
                base_indices = np.arange(len(original_values), dtype=np.int64)
            original_indices = np.asarray(base_indices, dtype=float)
            # Prefer pre-resample source values so the x-axis stays on
            # original radar sample indices after dual-rate resampling.
            current_values = np.asarray(
                item.get('raw_radar_source', item['raw_radar']), dtype=float
            )
            if len(current_values) != len(selected_indices):
                current_values = np.asarray(item['raw_radar'], dtype=float)
                current_x = np.arange(len(current_values), dtype=float)
                current_xlabel = '雷达目标样点索引（已重采样）'
            else:
                current_x = selected_indices
                current_xlabel = '雷达原始样点索引'
            original_x, original_y = _decimate_plot_arrays(
                original_indices, original_values
            )
            current_x, current_y = _decimate_plot_arrays(
                current_x, current_values
            )
            axis.plot(
                original_x, original_y, color=CHART_COLORS[7], linewidth=1.0,
                label='截取前（雷达原始）')
            axis.plot(
                current_x, current_y, color=CHART_COLORS[0], linewidth=1.35,
                label='截取/过滤后')
            axis.set_title(config['label'])
            axis.set_xlabel(current_xlabel)
            axis.set_ylabel(config['unit'])
            style_axes_legend(axis)
            axis.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    def _plot_interpolation_comparison(
        self, truth_sample, gps_interpolated_sample, results):
        figure, canvas = self._prepare_compare_figure('interpolation')
        count = len(results)
        columns = 2 if count > 1 else 1
        rows = int(math.ceil(count / columns))
        target_hz = self._compare_rate_to_hz(self.spin_cmp_gps_target)
        for index, item in enumerate(results.values(), 1):
            axis = figure.add_subplot(rows, columns, index)
            config = item['config']
            raw_x, raw_truth = _decimate_plot_arrays(
                truth_sample, item['raw_truth']
            )
            interpolated_x, interpolated_truth = _decimate_plot_arrays(
                gps_interpolated_sample, item['gps_interpolated']
            )
            axis.plot(
                raw_x, raw_truth, color=CHART_COLORS[7], linewidth=1.0,
                label='GPS 原始点（按真实时间定位）')
            axis.plot(
                interpolated_x, interpolated_truth, color=CHART_COLORS[3],
                linewidth=1.25, linestyle='--',
                label=f'GPS 时间插值后（目标 {target_hz:.6g} Hz）')
            axis.set_title(config['label'])
            axis.set_xlabel('相对时间 (s)')
            axis.set_ylabel(config['unit'])
            style_axes_legend(axis)
            axis.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    def _plot_coarse_difference(self, results, sample_axis,
                                title='粗对齐后雷达 - GPS 差值'):
        figure, canvas = self._prepare_compare_figure('coarse_difference')
        count = len(results)
        columns = 2 if count > 1 else 1
        rows = int(math.ceil(count / columns))
        for index, item in enumerate(results.values(), 1):
            axis = figure.add_subplot(rows, columns, index)
            plot_sample, error = _decimate_plot_arrays(sample_axis, item['error'])
            axis.plot(plot_sample, error, color=CHART_COLORS[2], linewidth=1.15)
            finite = np.asarray(item['error'])[np.isfinite(item['error'])]
            if len(finite):
                mean_error = float(np.mean(finite))
                axis.axhline(
                    mean_error, color=CHART_COLORS[3], linewidth=1.0,
                    linestyle='--', label=f'平均差值 {mean_error:.6g}')
                style_axes_legend(axis)
            axis.axhline(0.0, color=CHART_COLORS[7], linewidth=0.8)
            axis.set_title(f"{item['config']['label']} - {title}")
            axis.set_xlabel('雷达样点索引')
            axis.set_ylabel(f"差值 ({item['config']['unit']})")
            axis.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    def _plot_metric_grid(self, figure_key, results, sample_axis, mode):
        figure, canvas = self._prepare_compare_figure(figure_key)
        count = len(results)
        columns = 2 if count > 1 else 1
        rows = int(math.ceil(count / columns))
        for index, item in enumerate(results.values(), 1):
            ax = figure.add_subplot(rows, columns, index)
            config = item['config']
            if mode == 'overview':
                plot_sample, radar, truth = _decimate_plot_arrays(
                    sample_axis, item['radar'], item['truth']
                )
                ax.plot(plot_sample, radar, color=CHART_COLORS[0], linewidth=1.4, label='雷达数据')
                ax.plot(
                    plot_sample, truth, color=CHART_COLORS[3], linewidth=1.2,
                    linestyle='--', label='对齐后 GPS 真值')
                ax.set_ylabel(config['unit'])
                style_axes_legend(ax)
            elif mode == 'error':
                plot_sample, error = _decimate_plot_arrays(sample_axis, item['error'])
                ax.plot(plot_sample, error, color=CHART_COLORS[2], linewidth=1.2)
                ax.axhline(0.0, color=CHART_COLORS[7], linewidth=0.8)
                ax.set_ylabel(f"误差 ({config['unit']})")
            else:
                error = item['error'][np.isfinite(item['error'])]
                error, = _decimate_plot_arrays(error)
                bins = min(50, max(10, int(np.sqrt(len(error)))))
                ax.hist(error, bins=bins, color=CHART_COLORS[0], alpha=0.78, edgecolor='white')
                ax.axvline(0.0, color=CHART_COLORS[3], linewidth=1.0)
                ax.set_xlabel(f"误差 ({config['unit']})")
                ax.set_ylabel('样点数')
            ax.set_title(config['label'])
            if mode != 'distribution':
                ax.set_xlabel('对齐后雷达样点索引')
            ax.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    def _plot_atmosphere_correction(self, results, summary=None):
        """Plot the per-sample range delay actually subtracted from radar range."""
        figure, canvas = self._prepare_compare_figure('atmosphere')
        distance = results.get('distance') if results else None
        delay = None if distance is None else distance.get('atmosphere_delay')
        if delay is None:
            axis = figure.add_subplot(111)
            axis.text(
                0.5, 0.5,
                '未启用大气修正\n在操作条「大气修正…」中启用后再执行对齐，\n'
                '此处显示逐样点测距时延修正量',
                ha='center', va='center', transform=axis.transAxes,
            )
            axis.set_axis_off()
            canvas.draw_idle()
            return
        delay = np.asarray(delay, dtype=float)
        ranges = np.asarray(
            distance.get('raw_radar', distance.get('radar')), dtype=float
        )
        if ranges.shape != delay.shape:
            ranges = np.full_like(delay, np.nan)
        valid = np.isfinite(delay) & np.isfinite(ranges) & (ranges >= 0.0)
        if not np.any(valid):
            axis = figure.add_subplot(111)
            axis.text(
                0.5, 0.5, '没有可绘制的大气修正量（有效测距样点不足）',
                ha='center', va='center', transform=axis.transAxes,
            )
            axis.set_axis_off()
            canvas.draw_idle()
            return
        x_km, y_m = _decimate_plot_arrays(
            ranges[valid] / 1000.0, delay[valid]
        )
        axis = figure.add_subplot(111)
        axis.plot(
            x_km, y_m, color=CHART_COLORS[0], linewidth=1.2,
            label='单程时延修正量 ΔR',
        )
        mean_delay = float(np.mean(delay[valid]))
        max_delay = float(np.max(delay[valid]))
        axis.axhline(
            mean_delay, color=CHART_COLORS[3], linestyle='--', linewidth=1.0,
            label=f'平均 {mean_delay:.3f} m',
        )
        info = (
            (summary or getattr(self, 'compare_last_metrics', None) or {})
            .get('atmosphere_correction') or {}
        )
        if info.get('enabled'):
            model_label = (
                '路径积分' if info.get('model') == 'path_integral'
                else '折射率×距离'
            )
            axis.set_title(
                f"大气修正量（距离时延）· {info.get('site_name', '')} · "
                f"{model_label}"
            )
            target_source = {
                'radar_elevation': '由雷达俯仰角推算',
                'target_altitude': '按指定目标海拔',
                'horizontal_site_altitude': '站高水平路径（未用目标高度）',
            }.get(info.get('target_altitude_source'), '未记录')
            mean_target = info.get('mean_target_altitude_m')
            target_text = (
                f"目标高度均值 {float(mean_target):.0f} m（{target_source}）"
                if mean_target is not None else f"目标高度来源：{target_source}"
            )
            note = (
                f"站海拔 {float(info.get('site_altitude_m', 0.0)):.0f} m · "
                f"N_site={float(info.get('n_site', 0.0)):.1f} · "
                f"{target_text} · "
                f"平均 {mean_delay:.2f} m · 最大 {max_delay:.2f} m"
            )
            figure.text(0.01, 0.01, note, fontsize=8, color='0.35')
        else:
            axis.set_title('大气修正量（距离时延）')
        axis.set_xlabel('雷达斜距 (km)')
        axis.set_ylabel('传播时延修正量 ΔR (m)')
        style_axes_legend(axis)
        axis.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1, rect=(0.0, 0.04, 1.0, 1.0))
        canvas.draw_idle()
    def _plot_trajectory(self, results):
        figure, canvas = self._prepare_compare_figure('trajectory')
        distance = results.get('distance')
        azimuth = results.get('azimuth')
        elevation = results.get('elevation')
        if distance is None or azimuth is None:
            ax = figure.add_subplot(111)
            ax.text(0.5, 0.5, '启用“距离”和“方位角”后可生成轨迹对比', ha='center', va='center', transform=ax.transAxes)
            ax.set_axis_off()
        else:
            rd_el = elevation['radar'] if elevation else np.zeros_like(distance['radar'])
            gt_el = elevation['truth'] if elevation else np.zeros_like(distance['truth'])
            rd_xyz = self._spherical_to_cartesian(distance['radar'], azimuth['radar'], rd_el)
            gt_xyz = self._spherical_to_cartesian(distance['truth'], azimuth['truth'], gt_el)
            rd_xyz = _decimate_plot_arrays(*rd_xyz)
            gt_xyz = _decimate_plot_arrays(*gt_xyz)
            if elevation:
                ax = figure.add_subplot(111, projection='3d')
                ax.plot(*rd_xyz, color=CHART_COLORS[0], linewidth=1.3, label='雷达轨迹')
                ax.plot(*gt_xyz, color=CHART_COLORS[3], linewidth=1.2, linestyle='--', label='真值轨迹')
                ax.set_zlabel('Z (m)')
            else:
                ax = figure.add_subplot(111)
                ax.plot(rd_xyz[0], rd_xyz[1], color=CHART_COLORS[0], linewidth=1.3, label='雷达轨迹')
                ax.plot(gt_xyz[0], gt_xyz[1], color=CHART_COLORS[3], linewidth=1.2, linestyle='--', label='真值轨迹')
                ax.set_aspect('equal', adjustable='datalim')
            ax.set_xlabel('X (m)')
            ax.set_ylabel('Y (m)')
            ax.set_title('雷达与真值轨迹')
            style_axes_legend(ax)
            ax.grid(True, linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    def _plot_algorithm_comparison(self, candidates):
        figure, canvas = self._prepare_compare_figure('algorithms')
        ax = figure.add_subplot(111)
        labels = [item['method'] for item in candidates]
        x = np.arange(len(labels))
        width = 0.36
        ax.bar(x - width / 2, [item['rmse'] for item in candidates], width, label='RMSE', color=CHART_COLORS[0])
        ax.bar(x + width / 2, [item['mae'] for item in candidates], width, label='MAE', color=CHART_COLORS[2])
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_ylabel(METRIC_BY_KEY[self.combo_cmp_reference.currentData()]['unit'])
        ax.set_title('参考维度的对齐算法误差比较')
        style_axes_legend(ax)
        ax.grid(True, axis='y', linestyle='--', alpha=0.22)
        figure.tight_layout(pad=1.1)
        canvas.draw_idle()
    @staticmethod
    def _spherical_to_cartesian(distance, azimuth_deg, elevation_deg):
        azimuth = np.deg2rad(azimuth_deg)
        elevation = np.deg2rad(elevation_deg)
        horizontal = distance * np.cos(elevation)
        return horizontal * np.cos(azimuth), horizontal * np.sin(azimuth), distance * np.sin(elevation)
    def _fill_metrics_table(self, results):
        self.table_cmp_metrics.setRowCount(len(results))
        keys = ('count', 'mean_error', 'std_error', 'mae', 'rmse', 'max_abs', 'p95_abs', 'corr', 'r2')
        for row, item in enumerate(results.values()):
            self.table_cmp_metrics.setItem(row, 0, QTableWidgetItem(item['config']['label']))
            for column, key in enumerate(keys, 1):
                value = item['metrics'][key]
                text = str(value) if key == 'count' else ('--' if not np.isfinite(value) else f'{value:.6g}')
                cell = QTableWidgetItem(text)
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table_cmp_metrics.setItem(row, column, cell)
        # 布局重构：补单元格 tooltip（Qt 不会为省略文本自动生成）
        fill_tooltip(self.table_cmp_metrics)
    def preview_compare_data(self):
        if self.compare_test_df is None and self.compare_truth_df is None:
            QMessageBox.information(self, '预览', '尚未加载数据')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('数据预览')
        dialog.resize(1100, 620)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget(dialog)
        if self.compare_test_df is not None:
            original = getattr(self, 'compare_test_original_df', None)
            if original is not None:
                tabs.addTab(self._dataframe_preview_widget(original), '雷达原始数据')
            current = self._current_compare_radar_df()
            tabs.addTab(self._dataframe_preview_widget(current), '雷达当前范围')
        if self.compare_truth_df is not None:
            tabs.addTab(self._dataframe_preview_widget(self.compare_truth_df), '真值数据')
        layout.addWidget(tabs)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec_()
    @staticmethod
    def _dataframe_preview_widget(dataframe):
        page = QWidget()
        layout = QVBoxLayout(page)
        numeric_count = int(dataframe.notna().sum().sum())
        layout.addWidget(QLabel(
            f'{len(dataframe)} 行 × {dataframe.shape[1]} 列，'
            f'有效数值 {numeric_count} 个；下表显示前 100 行'
        ))
        preview = dataframe.head(100)
        table = QTableWidget(len(preview), preview.shape[1])
        table.setHorizontalHeaderLabels([str(column) for column in preview.columns])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        for row in range(len(preview)):
            for column in range(preview.shape[1]):
                value = preview.iat[row, column]
                text = 'NaN' if pd.isna(value) else f'{value:.10g}'
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(row, column, item)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(table)
        return page
