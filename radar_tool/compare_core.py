"""Comparison core data mapping, alignment, and truth-review calculations."""
import re
import numpy as np
import pandas as pd
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot
from .alignment import (
    apply_time_mapping, calculate_error_metrics, estimate_time_mapping,
    interpolate_at,
)
from .atmosphere import apply_range_correction, normalize_atmosphere_config
from .errors import safe_exception_message
from .logger import get_logger
logger = get_logger('compare_core')
METRIC_DEFINITIONS = (
    {'key': 'distance', 'label': '距离', 'unit': 'm', 'truth_pos': 4, 'angular': False},
    {'key': 'speed', 'label': '速度', 'unit': 'm/s', 'truth_pos': 5, 'angular': False},
    {'key': 'azimuth', 'label': '方位角', 'unit': 'deg', 'truth_pos': 6, 'angular': True},
    {'key': 'elevation', 'label': '俯仰角', 'unit': 'deg', 'truth_pos': 7, 'angular': True},
)
METRIC_BY_KEY = {item['key']: item for item in METRIC_DEFINITIONS}
MAX_PLOT_POINTS = 6000

METRIC_COLUMN_ALIASES = {
    'distance': (
        '距离', '目标距离', '斜距', '目标斜距', '本地测距', '本地距离',
        'dist', 'distance', 'range',
    ),
    'speed': ('速度', '目标速度', '径向速度', 'speed', 'velocity', 'radialspeed'),
    'azimuth': ('方位角', '目标方位角', '方位', 'azi', 'azimuth'),
    'elevation': ('俯仰角', '目标俯仰角', '俯仰', 'elv', 'elev', 'elevation', 'pitch'),
}


def _normalize_column_name(name):
    return re.sub(r'[\s_\-—()（）\[\]【】/]+', '', str(name).strip().lower())


def find_metric_column(columns, metric_key):
    """Find a measurement column by its semantic name, never by radar position."""
    aliases = tuple(_normalize_column_name(alias) for alias in METRIC_COLUMN_ALIASES[metric_key])
    if metric_key in ('azimuth', 'elevation'):
        excluded = ('速度', '速率', 'rate', 'velocity', 'speed')
    elif metric_key == 'speed':
        excluded = ('方位', '俯仰', '角速度', '角速率', 'azimuth', 'elevation')
    elif metric_key == 'distance':
        excluded = ('分辨率', '分辨力', 'resolution')
    else:
        excluded = ()
    best = None
    for index, column in enumerate(columns):
        normalized = _normalize_column_name(column)
        if excluded and any(token in normalized for token in excluded):
            continue
        scores = []
        for alias_index, alias in enumerate(aliases):
            if normalized == alias:
                scores.append(10_000 - alias_index)
            elif alias and alias in normalized:
                scores.append(100 + len(alias) * 10 - len(normalized) - alias_index)
        if scores:
            candidate = (max(scores), -len(normalized), -index, str(column))
            if best is None or candidate > best:
                best = candidate
    return None if best is None else best[3]


def _decimate_plot_arrays(*arrays, max_points=MAX_PLOT_POINTS):
    if not arrays:
        return arrays
    length = len(arrays[0])
    if length <= max_points:
        return tuple(np.asarray(array) for array in arrays)
    indices = np.linspace(0, length - 1, max_points).astype(int)
    return tuple(np.asarray(array)[indices] for array in arrays)


def resample_values_to_rate(
    src_time_s, values, target_hz, method='linear', preserve_gaps=False,
    nominal_step_s=None,
):
    """Resample a timed series onto a uniform target-rate grid (seconds).

    Returns ``(src_time_s, grid_time_s, interpolated)``. Out-of-range grid
    points stay NaN; no extrapolation.
    """
    target_hz = float(target_hz)
    if not np.isfinite(target_hz) or target_hz <= 0:
        raise ValueError('目标帧率必须大于 0')
    src_time_s = np.asarray(src_time_s, dtype=float)
    values = np.asarray(values, dtype=float)
    if src_time_s.shape != values.shape:
        raise ValueError('时间轴与数据列长度不一致')
    finite_time = src_time_s[np.isfinite(src_time_s)]
    if len(finite_time) < 2:
        raise ValueError('时间列的有效值不足（至少需要 2 个）')
    duration_s = float(np.nanmax(finite_time) - np.nanmin(finite_time))
    if duration_s <= 0:
        raise ValueError('时间列必须包含至少两个不同的时间值')
    start_s = float(np.nanmin(finite_time))
    last_s = float(np.nanmax(finite_time))
    grid_count = int(np.floor((last_s - start_s) * target_hz)) + 1
    grid_time_s = start_s + np.arange(grid_count, dtype=float) / target_hz
    interpolated = interpolate_at(src_time_s, values, grid_time_s, method)
    if preserve_gaps:
        # 雷达预处理过滤掉的野值会形成时间缺口；重采样时不能把缺口两侧
        # 线性连起来（否则缺口中会凭空产生样点）。缺口内部网格保持 NaN。
        finite_source = np.sort(
            np.asarray(src_time_s, dtype=float)[np.isfinite(src_time_s)]
        )
        if len(finite_source) >= 2:
            source_diffs = np.diff(finite_source)
            positive = source_diffs[source_diffs > 0]
            if len(positive):
                if (
                    nominal_step_s is not None
                    and np.isfinite(float(nominal_step_s))
                    and float(nominal_step_s) > 0
                ):
                    nominal = float(nominal_step_s)
                else:
                    nominal = float(np.median(positive))
                gap_positions = np.flatnonzero(
                    source_diffs > nominal * 1.5
                )
                if len(gap_positions):
                    gap_left = finite_source[gap_positions]
                    gap_right = finite_source[gap_positions + 1]
                    idx = (
                        np.searchsorted(
                            gap_left, grid_time_s, side='right'
                        )
                        - 1
                    )
                    valid_idx = idx >= 0
                    inside = np.zeros(len(grid_time_s), dtype=bool)
                    if np.any(valid_idx):
                        safe = idx[valid_idx]
                        inside[valid_idx] = (
                            (grid_time_s[valid_idx] > gap_left[safe])
                            & (grid_time_s[valid_idx] < gap_right[safe])
                        )
                    interpolated[inside] = np.nan
    return src_time_s, grid_time_s, interpolated


def _sample_mapping(item, radar_target_hz):
    """Convert a seconds-domain mapping to public radar-target-sample fields."""
    normalized = dict(item)
    if normalized.get('method') == '最小二乘时间对齐':
        normalized['method'] = '最小二乘样点对齐（固定比例）'
    hz = float(radar_target_hz)
    if 'query_offset_s' in normalized:
        normalized['query_offset_samples'] = normalized.pop('query_offset_s') * hz
    if 'manual_offset_s' in normalized:
        normalized['manual_offset_samples'] = normalized.pop('manual_offset_s') * hz
    if 'time_shift_s' in normalized:
        normalized['shift_samples'] = normalized.pop('time_shift_s') * hz
    return normalized


def _estimate_fixed_scale_alignment(radar_sample, radar_values, gps_sample,
                                    gps_values, payload):
    methods = (
        ('resample', 'xcorr', 'least_squares_time', 'robust_xcorr')
        if payload['method'] == 'compare_all' else (payload['method'],)
    )
    candidates = []
    for method in methods:
        mapping = estimate_time_mapping(
            radar_sample, radar_values, gps_sample, gps_values,
            method=method, max_shift_ratio=payload['max_shift_ratio'],
            scale_span=payload['scale_span'],
            manual_offset_s=payload['manual_offset_s'],
            interpolation=payload['interpolation'], fixed_scale=1.0,
        )
        aligned = apply_time_mapping(
            radar_sample, gps_sample, gps_values, mapping, payload['interpolation']
        )
        metrics = calculate_error_metrics(
            radar_values, aligned, payload.get('reference_angular', False)
        )
        candidates.append({
            **mapping, 'rmse': metrics['rmse'], 'mae': metrics['mae'],
            'corr': metrics['corr'], 'count': metrics['count'],
        })
    best = min(candidates, key=lambda item: item['rmse'])
    mapping = {
        key: value for key, value in best.items()
        if key not in ('rmse', 'mae', 'corr', 'count')
    }
    return mapping, candidates


def _paired_outlier_mask(radar, truth, threshold, angular=False):
    residual = np.asarray(radar, dtype=float) - np.asarray(truth, dtype=float)
    if angular:
        residual = (residual + 180.0) % 360.0 - 180.0
    valid = np.isfinite(residual)
    if np.count_nonzero(valid) < 3:
        raise ValueError('粗对齐后的有效重叠样点不足（至少需要 3 个）')
    center = float(np.median(residual[valid]))
    deviation = np.abs(residual - center)
    if threshold > 0:
        used_threshold = float(threshold)
        mode = 'manual'
    else:
        mad = float(np.median(deviation[valid]))
        radar_valid = np.asarray(radar, dtype=float)[valid]
        signal_span = float(np.percentile(radar_valid, 95) - np.percentile(radar_valid, 5))
        # A tiny MAD is common after good interpolation. The span floor keeps
        # normal interpolation residuals while still rejecting radar spikes.
        used_threshold = max(6.0 * 1.4826 * mad, 0.01 * signal_span, 1e-12)
        mode = 'auto_mad'
    keep = valid & (deviation <= used_threshold)
    if np.count_nonzero(keep) < 3:
        raise ValueError('同步剔除野点后有效样点不足（至少需要 3 个）')
    return keep, {
        'mode': mode, 'center': center, 'threshold': used_threshold,
        'removed': int(np.count_nonzero(valid & ~keep)),
        'kept': int(np.count_nonzero(keep)),
    }


def _gps_source_time_seconds(payload):
    """Build the GPS source time axis in relative seconds."""
    gps_time_source = payload.get('gps_time_source', 'column')
    raw = np.asarray(payload['gps_time'], dtype=float)
    if gps_time_source == 'rate':
        gps_existing_hz = float(payload['gps_existing_hz'])
        if not np.isfinite(gps_existing_hz) or gps_existing_hz <= 0:
            raise ValueError('GPS 现有帧率必须大于 0')
        time_s = raw / gps_existing_hz
        finite = time_s[np.isfinite(time_s)]
        if len(finite) < 2:
            raise ValueError('GPS 有效样点不足（至少需要 2 个）')
        if float(np.nanmax(finite) - np.nanmin(finite)) <= 0:
            raise ValueError('GPS 样点必须包含至少两个不同的时间值')
        return time_s
    factors = {'s': 1000.0, 'ms': 1.0, 'us': 0.001}
    time_unit = payload['gps_time_unit']
    if time_unit not in factors:
        raise ValueError(f'不支持的 GPS 时间单位: {time_unit}')
    raw_ms = raw * factors[time_unit]
    finite = raw_ms[np.isfinite(raw_ms)]
    if len(finite) < 2:
        raise ValueError('GPS 时间列的有效值不足（至少需要 2 个）')
    elapsed_ms = raw_ms - float(finite[0])
    if float(np.nanmax(elapsed_ms)) <= 0:
        raise ValueError('GPS 时间列必须包含至少两个不同的时间值')
    return elapsed_ms / 1000.0


def _compute_truth_review(payload, cancel_event=None, progress_callback=None):
    """Run coarse or fine review on dual-side resampled time axes (seconds)."""
    def ensure_not_cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError('数据真值复核已取消')

    def report(percent, message):
        if progress_callback is not None:
            progress_callback(percent, message)

    ensure_not_cancelled()
    report(5, '准备复核数据')
    radar_sample = np.asarray(payload['radar_sample'], dtype=float)
    radar_existing_hz = float(payload['radar_existing_hz'])
    radar_target_hz = float(payload['radar_target_hz'])
    gps_target_hz = float(payload['gps_target_hz'])
    if not np.isfinite(radar_existing_hz) or radar_existing_hz <= 0:
        raise ValueError('雷达现有帧率必须大于 0')
    if not np.isfinite(radar_target_hz) or radar_target_hz <= 0:
        raise ValueError('雷达目标帧率必须大于 0')
    interpolation = payload['interpolation']
    reference_key = payload['reference_key']
    atmosphere_payload = payload.get('atmosphere') or {'enabled': False}
    atmosphere_cfg = normalize_atmosphere_config(atmosphere_payload)
    atmosphere_enabled = bool(atmosphere_cfg.get('enabled'))
    atmosphere_elevation = (
        atmosphere_payload.get('elevation_source')
        if isinstance(atmosphere_payload, dict) else None
    )
    if atmosphere_enabled and 'distance' not in payload['series']:
        raise ValueError('大气修正针对雷达距离，请先启用“距离”复核维度')
    atmosphere_diagnostics = {
        'enabled': False,
        'model': atmosphere_cfg['model'],
        'site_name': atmosphere_cfg['site_name'],
        'site_altitude_m': atmosphere_cfg['site_altitude_m'],
    }

    t_radar_src = radar_sample / radar_existing_hz
    resample_radar = abs(radar_target_hz - radar_existing_hz) > (
        1e-9 * max(abs(radar_existing_hz), 1.0)
    )
    gps_time_s = _gps_source_time_seconds(payload)

    series = {}
    truth_sample = gps_interpolated_sample = None
    for key, item in payload['series'].items():
        src_time_s, grid_time_s, gps_interpolated = resample_values_to_rate(
            gps_time_s, item['truth_source'], gps_target_hz, interpolation,
        )
        radar_input_raw = np.asarray(item['radar_source'], dtype=float)
        atmosphere_delay_input = None
        if atmosphere_enabled and key == 'distance':
            radar_input, atmosphere_delay_input, atmo_info = (
                apply_range_correction(
                    radar_input_raw, atmosphere_cfg,
                    elevation_deg=atmosphere_elevation,
                )
            )
            atmosphere_diagnostics = atmo_info
        else:
            radar_input = radar_input_raw
        if resample_radar:
            _src, radar_time, radar_values = resample_values_to_rate(
                t_radar_src, radar_input, radar_target_hz,
                interpolation, preserve_gaps=True,
                nominal_step_s=1.0 / radar_existing_hz,
            )
            if atmosphere_delay_input is not None:
                _src, _grid, atmosphere_delay_target = resample_values_to_rate(
                    t_radar_src, atmosphere_delay_input, radar_target_hz,
                    interpolation, preserve_gaps=True,
                    nominal_step_s=1.0 / radar_existing_hz,
                )
            else:
                atmosphere_delay_target = None
        else:
            radar_time = t_radar_src
            radar_values = radar_input
            atmosphere_delay_target = atmosphere_delay_input
        radar_values_uncorrected = (
            radar_values + atmosphere_delay_target
            if atmosphere_delay_target is not None else radar_values
        )
        series[key] = {
            **item,
            'radar_source': radar_values,
            'radar_source_uncorrected': radar_values_uncorrected,
            'radar_source_input': radar_input_raw,
            'atmosphere_delay': atmosphere_delay_target,
            'radar_time': radar_time,
            'gps_interpolated': gps_interpolated,
        }
        truth_sample = src_time_s
        gps_interpolated_sample = grid_time_s

    reference = series[reference_key]
    radar_time = reference['radar_time']
    stage = payload.get('stage', 'coarse')
    report(25, '执行时间插值与对齐')
    ensure_not_cancelled()
    if stage == 'coarse':
        mapping, candidates = _estimate_fixed_scale_alignment(
            radar_time, reference['radar_source'], gps_interpolated_sample,
            reference['gps_interpolated'], payload,
        )
        pair_mask = np.ones(len(radar_time), dtype=bool)
        outlier_info = None
    elif stage == 'fine':
        public_coarse = payload.get('coarse_mapping')
        if not public_coarse:
            raise ValueError('请先完成粗对齐，再运行精对齐')
        coarse_mapping = dict(public_coarse)
        if 'query_offset_samples' in coarse_mapping:
            coarse_mapping['query_offset_s'] = (
                coarse_mapping['query_offset_samples'] / radar_target_hz
            )
        if 'manual_offset_samples' in coarse_mapping:
            coarse_mapping['manual_offset_s'] = (
                coarse_mapping['manual_offset_samples'] / radar_target_hz
            )
        if 'shift_samples' in coarse_mapping:
            coarse_mapping['time_shift_s'] = (
                coarse_mapping['shift_samples'] / radar_target_hz
            )
        ref_radar = reference['radar_source'] + reference['config']['radar_bias']
        coarse_truth = apply_time_mapping(
            radar_time, gps_interpolated_sample,
            reference['gps_interpolated'] + reference['config']['truth_bias'],
            coarse_mapping, interpolation,
        )
        pair_mask, primary_outlier_info = _paired_outlier_mask(
            ref_radar, coarse_truth, payload['outlier_threshold'],
            reference['config']['angular'],
        )
        primary_outlier_info.update({
            'metric_key': reference_key,
            'metric_label': reference['config']['label'],
            'unit': reference['config']['unit'],
        })
        dimension_outliers = [primary_outlier_info]
        additional_dimensions = payload.get('additional_outlier_dimensions')
        if additional_dimensions is None:
            secondary_key = payload.get('secondary_outlier_key')
            additional_dimensions = ([{
                'key': secondary_key,
                'threshold': payload.get('secondary_outlier_threshold', 0.0),
            }] if secondary_key else [])
        processed_keys = {reference_key}
        for dimension_spec in additional_dimensions:
            dimension_key = dimension_spec.get('key')
            if not dimension_key or dimension_key in processed_keys:
                continue
            dimension = series.get(dimension_key)
            if dimension is None:
                raise ValueError(
                    f'野点维度“{dimension_key}”必须先在复核项目中启用并完成字段映射'
                )
            dimension_radar = (
                dimension['radar_source'] + dimension['config']['radar_bias']
            )
            dimension_truth = apply_time_mapping(
                radar_time, gps_interpolated_sample,
                dimension['gps_interpolated'] + dimension['config']['truth_bias'],
                coarse_mapping, interpolation,
            )
            dimension_mask, dimension_info = _paired_outlier_mask(
                dimension_radar, dimension_truth,
                float(dimension_spec.get('threshold', 0.0)),
                dimension['config']['angular'],
            )
            dimension_info.update({
                'metric_key': dimension_key,
                'metric_label': dimension['config']['label'],
                'unit': dimension['config']['unit'],
            })
            pair_mask &= dimension_mask
            dimension_outliers.append(dimension_info)
            processed_keys.add(dimension_key)
        if np.count_nonzero(pair_mask) < 3:
            raise ValueError('多维度合并剔除后有效样点不足（至少需要 3 个）')
        outlier_info = {
            'dimensions': dimension_outliers,
            'removed': int(len(pair_mask) - np.count_nonzero(pair_mask)),
            'kept': int(np.count_nonzero(pair_mask)),
        }
        # 粗对齐已负责把两段不同长度/不同时间窗的数据放到重叠区间；精对齐
        # 只做小幅修正，限制搜索范围避免周期性信号被“再对齐”到别的峰。
        fine_payload = {
            **payload,
            'manual_offset_s': 0.0,
            'max_shift_ratio': min(
                float(payload.get('max_shift_ratio', 0.25)), 0.25
            ),
        }
        fine_mapping, candidates = _estimate_fixed_scale_alignment(
            radar_time, np.where(pair_mask, ref_radar, np.nan),
            radar_time, np.where(pair_mask, coarse_truth, np.nan), fine_payload,
        )
        mapping = {
            **fine_mapping,
            'query_offset_s': (
                float(coarse_mapping.get('query_offset_s', 0.0))
                + float(fine_mapping.get('query_offset_s', 0.0))
            ),
            'method': f"{fine_mapping['method']}（粗对齐后精调）",
        }
    else:
        raise ValueError(f'不支持的复核阶段: {stage}')

    # 误差只在“对齐后的实际重叠区间”内计算：雷达可能比 GPS 长很多，甚至
    # 两段数据来自不同时间窗；重叠区间之外的雷达样点不参与指标和剔野。
    scale = float(mapping.get('query_scale', 1.0))
    offset_s = float(mapping.get('query_offset_s', 0.0))
    query_time = scale * radar_time + offset_s
    grid_start = float(np.nanmin(gps_interpolated_sample))
    grid_end = float(np.nanmax(gps_interpolated_sample))
    overlap_mask = (
        np.isfinite(radar_time)
        & np.isfinite(query_time)
        & (query_time >= grid_start - 1e-12)
        & (query_time <= grid_end + 1e-12)
        & np.isfinite(reference['radar_source'])
    )
    overlap_count = int(np.count_nonzero(overlap_mask))
    if overlap_count < 2:
        raise ValueError(
            '对齐后的雷达与 GPS 时间范围没有重叠：请检查 GPS 时间列/单位、'
            '帧率参数，或调整“粗对齐时间偏移”/“最大平移比例”。'
        )
    pair_mask = np.asarray(pair_mask, dtype=bool) & overlap_mask

    report(55, '计算误差指标')
    ensure_not_cancelled()
    radar_sample_index = np.rint(radar_time * radar_target_hz).astype(np.int64)
    result = pd.DataFrame({
        'radar_sample_index': radar_sample_index,
        'paired_sample_kept': pair_mask,
    })
    metric_results = {}
    for index, (key, item) in enumerate(series.items()):
        ensure_not_cancelled()
        report(
            55 + int(35 * (index + 1) / max(1, len(series))),
            f'计算指标 {key}',
        )
        config = item['config']
        apply_bias = stage == 'fine'
        radar = item['radar_source'] + (config['radar_bias'] if apply_bias else 0.0)
        gps_interpolated = item['gps_interpolated'] + (
            config['truth_bias'] if apply_bias else 0.0
        )
        aligned_truth = apply_time_mapping(
            radar_time, gps_interpolated_sample, gps_interpolated,
            mapping, interpolation,
        )
        # 明确只保留对齐重叠区间内的样点，避免长雷达段参与误差统计。
        radar = np.where(overlap_mask, radar, np.nan)
        aligned_truth = np.where(overlap_mask, aligned_truth, np.nan)
        if stage == 'fine':
            radar = np.where(pair_mask, radar, np.nan)
            aligned_truth = np.where(pair_mask, aligned_truth, np.nan)
        error = radar - aligned_truth
        if config['angular']:
            error = (error + 180.0) % 360.0 - 180.0
        metrics = calculate_error_metrics(radar, aligned_truth, config['angular'])
        metric_results[key] = {
            'config': config, 'radar': radar, 'truth': aligned_truth,
            'raw_radar': item['radar_source_uncorrected'],
            'raw_radar_atmosphere_corrected': item['radar_source'],
            'atmosphere_delay': item.get('atmosphere_delay'),
            'raw_radar_source': item.get(
                'radar_source_input', item['radar_source']
            ),
            'raw_truth': item['truth_source'],
            'gps_interpolated': gps_interpolated, 'error': error,
            'metrics': metrics,
        }
        result[f'radar_{key}'] = radar
        result[f'gps_aligned_{key}'] = aligned_truth
        result[f'error_{key}'] = error

    if atmosphere_enabled:
        distance_result = metric_results.get('distance')
        if distance_result is not None:
            delay_values = distance_result.get('atmosphere_delay')
            if delay_values is not None:
                result['atmosphere_delay_distance'] = delay_values

    public_mapping = _sample_mapping(mapping, radar_target_hz)
    public_candidates = [
        _sample_mapping(item, radar_target_hz) for item in candidates
    ]
    interpolated_valid = int(np.count_nonzero(
        np.isfinite(metric_results[reference_key]['gps_interpolated'])
    ))
    aligned_valid = int(metric_results[reference_key]['metrics']['count'])
    paired_count = int(np.count_nonzero(pair_mask))
    overlap_indices = np.flatnonzero(overlap_mask)
    metrics_summary = {
        'stage': stage, 'alignment': public_mapping,
        'reference_metric': reference_key,
        'alignment_candidates': public_candidates,
        'radar_existing_hz': radar_existing_hz,
        'radar_target_hz': radar_target_hz,
        'gps_existing_hz': (
            float(payload['gps_existing_hz'])
            if payload.get('gps_existing_hz') is not None else None
        ),
        'gps_target_hz': gps_target_hz,
        'gps_time_source': payload.get('gps_time_source', 'column'),
        'radar_interval_ms': 1000.0 / radar_target_hz,
        'gps_time_unit': payload.get('gps_time_unit', ''),
        'gps_time_column': payload.get('gps_time_column', ''),
        'radar_samples_before_interpolation': int(len(radar_sample)),
        'radar_samples_after_interpolation': int(len(radar_time)),
        'truth_samples_before_interpolation': int(len(gps_time_s)),
        'truth_samples_after_interpolation': int(len(gps_interpolated_sample)),
        'truth_valid_samples_after_interpolation': interpolated_valid,
        'truth_valid_samples_after_alignment': aligned_valid,
        'alignment_overlap_samples': overlap_count,
        'alignment_overlap_start_s': (
            float(radar_time[overlap_indices[0]])
            if len(overlap_indices) else float('nan')
        ),
        'alignment_overlap_end_s': (
            float(radar_time[overlap_indices[-1]])
            if len(overlap_indices) else float('nan')
        ),
        'radar_target_samples_total': int(len(radar_time)),
        'paired_samples_after_outlier_removal': paired_count,
        'outlier_removal': outlier_info,
        'atmosphere_correction': atmosphere_diagnostics,
        'interpolation': interpolation,
        'metrics': {key: value['metrics'] for key, value in metric_results.items()},
        'fields': {
            key: {
                name: item['config'][name]
                for name in ('label', 'unit', 'radar_col', 'truth_col',
                             'radar_bias', 'truth_bias')
            }
            for key, item in metric_results.items()
        },
    }
    report(95, '整理复核结果')
    ensure_not_cancelled()
    return {
        'stage': stage, 'radar_sample': radar_sample_index.astype(float),
        'truth_sample': truth_sample,
        'gps_interpolated_sample': gps_interpolated_sample,
        'result': result, 'metric_results': metric_results,
        'metrics_summary': metrics_summary, 'mapping': public_mapping,
        'alignment_candidates': public_candidates,
        'truth_interpolated_count': int(len(gps_interpolated_sample)),
        'truth_interpolated_valid_count': interpolated_valid,
        'truth_aligned_valid_count': aligned_valid,
        'paired_samples_after_outlier_removal': paired_count,
        'preprocess_revision': payload['preprocess_revision'],
    }


class TruthReviewWorker(QObject):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal(str)
    progress = pyqtSignal(int, str)

    def __init__(self, payload):
        super().__init__()
        self.payload = payload
        import threading
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    @pyqtSlot()
    def run(self):
        try:
            self.progress.emit(5, '准备复核数据')
            self.succeeded.emit(_compute_truth_review(
                self.payload,
                cancel_event=self._cancel_event,
                progress_callback=self.progress.emit,
            ))
        except RuntimeError as exc:
            if self._cancel_event.is_set():
                self.cancelled.emit('数据真值复核已取消')
            else:
                logger.exception('[数据真值复核] 后台分析失败')
                self.failed.emit(safe_exception_message(exc))
        except Exception as exc:
            logger.exception('[数据真值复核] 后台分析失败')
            self.failed.emit(safe_exception_message(exc))
