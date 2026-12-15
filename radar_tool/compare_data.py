"""Comparison data loading, filtering, and statistics."""
import os
import threading
import numpy as np
import pandas as pd
from PyQt5.QtCore import QObject, QThread, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFileDialog,
    QGridLayout, QDialog, QDialogButtonBox, QLabel, QMessageBox,
)
from .ui_theme import set_text_tone  # V2 语义样式工具
from .background_tasks import (
    ensure_task_can_start, register_background_task, task_result_is_current,
)
from .data_loader import DataLoader, read_numeric_table
from .error_ui import handle_ui_exception
from .errors import safe_exception_message
from .logger import get_logger
from .compare_core import (
    METRIC_BY_KEY, METRIC_DEFINITIONS, find_metric_column
)
from .viz_versions import VersionStore
logger = get_logger("compare_analysis")


ASYNC_COMPARE_LOAD_BYTES = 2 * 1024 * 1024


def _load_compare_radar_payload(filepath):
    column_filepath = DataLoader.auto_find_column_file(filepath)
    if column_filepath and os.path.isfile(column_filepath):
        column_names = DataLoader.load_column_names(column_filepath)
    else:
        column_names = None
        column_filepath = ''
    dataframe = DataLoader.load_data(
        filepath, column_names, validate_limits=False
    )
    return {
        'kind': 'radar',
        'filepath': filepath,
        'column_filepath': column_filepath,
        'column_names': column_names,
        'dataframe': dataframe,
    }


def _load_compare_truth_payload(filepath):
    dataframe = read_numeric_table(filepath, validate_limits=False)
    store = None
    warning = ''
    try:
        store = VersionStore.open(filepath, dataframe, '')
        warning = store.warning
    except Exception as exc:
        # 版本记录损坏不阻断真值加载：退回直接使用原始数据。
        warning = f'真值版本记录不可用：{safe_exception_message(exc)}'
        logger.warning(warning)
    return {
        'kind': 'truth',
        'filepath': filepath,
        'dataframe': dataframe,
        'version_store': store,
        'version_warning': warning,
    }


class CompareDataLoadWorker(QObject):
    succeeded = pyqtSignal(dict)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal(str)
    progress = pyqtSignal(int, str)

    def __init__(self, kind, filepath):
        super().__init__()
        self.kind = kind
        self.filepath = filepath
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def run(self):
        label = '雷达数据' if self.kind == 'radar' else '真值数据'
        try:
            self.progress.emit(5, f'正在加载{label}')
            if self._cancel_event.is_set():
                raise RuntimeError(f'{label}加载已取消')
            payload = (
                _load_compare_radar_payload(self.filepath)
                if self.kind == 'radar'
                else _load_compare_truth_payload(self.filepath)
            )
            if self._cancel_event.is_set():
                raise RuntimeError(f'{label}加载已取消')
            self.progress.emit(100, f'{label}加载完成')
            self.succeeded.emit(payload)
        except Exception as exc:
            if self._cancel_event.is_set():
                self.cancelled.emit(f'{label}加载已取消')
            else:
                # 后台线程把异常转成 failed 信号交给 UI；这里补一条日志，避免只弹窗不留痕
                logger.warning('对比数据加载失败：%s', type(exc).__name__)
                self.failed.emit(safe_exception_message(exc))


class CompareDataMixin:
    def _apply_compare_radar_payload(self, payload):
        dataframe = payload['dataframe']
        self.compare_meta_cols = payload['column_names']
        self.compare_meta_filepath = payload['column_filepath']
        self.compare_test_df = dataframe
        self.compare_test_original_df = dataframe
        indices = payload.get('source_indices')
        if indices is None or len(indices) != len(dataframe):
            indices = np.arange(len(dataframe), dtype=np.int64)
        self.compare_test_source_indices = np.asarray(
            indices, dtype=np.int64
        )
        self.compare_test_original_source_indices = (
            self.compare_test_source_indices.copy()
        )
        self.compare_test_filepath = payload['filepath']
        if self.compare_meta_filepath and self.compare_meta_cols is not None:
            self.lbl_cmp_meta.setText(
                f'雷达列名: {os.path.basename(self.compare_meta_filepath)} '
                f'({len(self.compare_meta_cols)} 列，自动匹配)'
            )
            set_text_tone(self.lbl_cmp_meta, 'success')
        else:
            self.lbl_cmp_meta.setText('雷达列名: 未自动找到，可手动加载')
            set_text_tone(self.lbl_cmp_meta, 'warning')
        self.lbl_cmp_test.setText(
            f'雷达数据: {os.path.basename(self.compare_test_filepath)} '
            f'({len(dataframe)} 行)'
        )
        set_text_tone(self.lbl_cmp_test, '')
        self._refresh_compare_column_combos(reset_preprocessing=True)
        self._invalidate_compare_result()

    def _apply_compare_truth_payload(self, payload):
        dataframe = payload['dataframe']
        self.compare_truth_df = dataframe
        self.compare_truth_filepath = payload['filepath']
        self.lbl_cmp_truth.setText(
            f'真值数据: {os.path.basename(self.compare_truth_filepath)} '
            f'({len(dataframe)} 行)'
        )
        set_text_tone(self.lbl_cmp_truth, '')
        self._refresh_compare_column_combos()
        self._detect_time_unit(dataframe)  # TR-02
        sync_rate = getattr(self, '_sync_gps_existing_from_time', None)
        if sync_rate is not None:
            sync_rate()
        self._invalidate_compare_result()

    def _detect_time_unit(self, dataframe):
        """TR-02: 按相邻样点时间差量级推断 GPS 时间单位。"""
        import numpy as np
        time_col = None
        if hasattr(self, 'combo_cmp_truth_time'):
            time_col = self.combo_cmp_truth_time.currentData()
        if not time_col or time_col not in dataframe.columns:
            return
        try:
            # 只用于量级提示：大文件抽样即可，不把几百万行整列排序/求中位。
            vals = pd.to_numeric(
                dataframe[time_col], errors='coerce'
            ).to_numpy(dtype=float)
            vals = vals[np.isfinite(vals)]
            if len(vals) > 200_000:
                stride = len(vals) // 200_000 + 1
                vals = vals[::stride]
            if len(vals) < 2:
                return
            diffs = np.diff(vals)
            diffs = diffs[diffs > 0]
            if len(diffs) == 0:
                return
            median_diff = float(np.median(diffs))
            # ≈0.128→秒 / ≈128→毫秒 / ≈128000→微秒
            if 0.001 <= median_diff < 1:
                unit = 's'
            elif 1 <= median_diff < 1000:
                unit = 'ms'
            elif 1000 <= median_diff < 1_000_000:
                unit = 'us'
            else:
                return
            if hasattr(self, 'combo_cmp_truth_time_unit'):
                idx = self.combo_cmp_truth_time_unit.findData(unit)
                if idx >= 0:
                    self.combo_cmp_truth_time_unit.setCurrentIndex(idx)
                    # 添加推断标注
                    if not hasattr(self, '_lbl_time_unit_hint'):
                        from PyQt5.QtWidgets import QLabel
                        self._lbl_time_unit_hint = QLabel('已按差值量级推断')
                        set_text_tone(self._lbl_time_unit_hint, 'success')
                        # 插入到时间单位行
                        parent_layout = self.combo_cmp_truth_time_unit.parent().layout()
                        if parent_layout is not None:
                            parent_layout.addWidget(self._lbl_time_unit_hint, 0, 0, 1, 4)
                    self._lbl_time_unit_hint.setText(
                        f'已按差值量级推断（中位差值 {median_diff:.4g}）'
                    )
                    self._lbl_time_unit_hint.show()
        except Exception as exc:
            # 时间单位推断仅为提示性猜测，失败不阻断比较流程
            logger.debug('推断时间单位提示失败，已忽略：%s', type(exc).__name__)
            pass

    def _on_time_unit_changed(self):
        """TR-02: 用户手动改选时间单位时隐藏推断提示。"""
        hint = getattr(self, '_lbl_time_unit_hint', None)
        if hint is not None:
            hint.hide()
        sync_rate = getattr(self, '_sync_gps_existing_from_time', None)
        if sync_rate is not None:
            sync_rate()
        self._invalidate_compare_result()

    def _set_compare_loading(self, loading):
        analysis_busy = getattr(self, '_compare_thread', None) is not None
        enabled = not loading and not analysis_busy
        for name in (
            'btn_cmp_load_test', 'btn_cmp_load_meta', 'btn_cmp_load_truth',
            'btn_cmp_run', 'btn_cmp_run_fine', 'btn_cmp_export',
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(enabled)
        if enabled:
            if hasattr(self, 'btn_cmp_run_fine'):
                self.btn_cmp_run_fine.setEnabled(
                    getattr(self, 'compare_coarse_mapping', None) is not None
                )
            if hasattr(self, 'btn_cmp_export'):
                self.btn_cmp_export.setEnabled(
                    getattr(self, 'compare_last_result', None) is not None
                )

    def _start_compare_file_load(self, kind, filepath):
        try:
            is_async = os.path.getsize(filepath) >= ASYNC_COMPARE_LOAD_BYTES
        except OSError:
            is_async = False
        if not is_async:
            return False
        if getattr(self, '_compare_load_thread', None) is not None:
            self.status_label.setText('已有数据加载任务正在运行')
            return True

        label = '雷达数据' if kind == 'radar' else '真值数据'
        task_name = f'数据真值复核：加载{label}'
        ensure_task_can_start(self, task_name)
        self._set_compare_loading(True)
        thread = QThread(self)
        worker = CompareDataLoadWorker(kind, filepath)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_compare_file_load_succeeded)
        worker.failed.connect(self._on_compare_file_load_failed)
        worker.cancelled.connect(self._on_compare_file_load_cancelled)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        worker.succeeded.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        worker.cancelled.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_compare_file_load_thread_finished)
        self._compare_load_thread = thread
        self._compare_load_worker = worker
        self._compare_load_task_name = task_name
        self._compare_load_task_version = register_background_task(
            self, task_name, thread, worker, worker.cancel
        )
        self.status_label.setText(f'正在后台加载{label}，可继续使用其它子模块')
        thread.start()
        return True

    def _load_compare_file(self, kind, filepath):
        # G-26: 文件大小预检
        from .input_limits import ensure_file_size, InputResourceError
        label = '雷达数据' if kind == 'radar' else '真值数据'
        try:
            ensure_file_size(filepath, label=label)
        except InputResourceError as exc:
            self.status_label.setText(f'{exc}')
            return
        if self._start_compare_file_load(kind, filepath):
            return
        action = f'加载{label}'
        try:
            payload = (
                _load_compare_radar_payload(filepath)
                if kind == 'radar'
                else _load_compare_truth_payload(filepath)
            )
            if kind == 'radar':
                self._apply_compare_radar_payload(payload)
            else:
                self._apply_compare_truth_payload(payload)
            self.status_label.setText(f'已加载{label}')
            logger.info(
                f'用户操作: [数据真值复核] {action} — '
                f'{os.path.basename(filepath)}'
            )
        except Exception as exc:
            handle_ui_exception(self, logger, action, exc)

    def _on_compare_file_load_succeeded(self, payload):
        if not task_result_is_current(
            self,
            getattr(self, '_compare_load_task_name', ''),
            getattr(self, '_compare_load_task_version', 0),
        ):
            return
        try:
            if payload['kind'] == 'radar':
                self._apply_compare_radar_payload(payload)
            else:
                self._apply_compare_truth_payload(payload)
            label = '雷达数据' if payload['kind'] == 'radar' else '真值数据'
            self.status_label.setText(f'已加载{label}')
            logger.info(
                f'用户操作: [数据真值复核] 加载{label} — '
                f'{os.path.basename(payload["filepath"])}'
            )
        except Exception as exc:
            handle_ui_exception(self, logger, '加载数据', exc)
        finally:
            self._set_compare_loading(False)

    def _on_compare_file_load_failed(self, message):
        if not task_result_is_current(
            self,
            getattr(self, '_compare_load_task_name', ''),
            getattr(self, '_compare_load_task_version', 0),
        ):
            return
        self._set_compare_loading(False)
        self.status_label.setText('数据加载失败')
        QMessageBox.warning(self, '数据加载失败', message)

    def _on_compare_file_load_cancelled(self, message):
        if not task_result_is_current(
            self,
            getattr(self, '_compare_load_task_name', ''),
            getattr(self, '_compare_load_task_version', 0),
        ):
            return
        self._set_compare_loading(False)
        self.status_label.setText(message)

    def _on_compare_file_load_thread_finished(self):
        self._compare_load_thread = None
        self._compare_load_worker = None
        self._set_compare_loading(False)

    def load_compare_test_data(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择雷达数据文件', '',
            '支持的数据 (*.txt *.csv *.dat *.xlsx *.xls);;所有文件 (*.*)'
        )
        if not filepath:
            return
        self._load_compare_file('radar', filepath)

    def load_compare_metadata(self):
        if not self.compare_test_filepath:
            QMessageBox.information(self, '提示', '请先加载雷达数据，再单独加载列名文件')
            return
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择雷达列名文件', '', '文本文件 (*.txt);;所有文件 (*.*)'
        )
        if not filepath:
            return
        try:
            self.compare_meta_cols = DataLoader.load_column_names(filepath)
            self.compare_meta_filepath = filepath
            self.lbl_cmp_meta.setText(f'雷达列名: {os.path.basename(filepath)} ({len(self.compare_meta_cols)} 列)')
            set_text_tone(self.lbl_cmp_meta, '')
            if self.compare_test_filepath:
                source = (
                    self.compare_test_original_df
                    if self.compare_test_original_df is not None
                    else self.compare_test_df
                )
                if source is None:
                    raise ValueError('雷达数据尚未加载')
                renamed = source.copy(deep=False)
                renamed.columns = DataLoader.normalize_column_names(
                    self.compare_meta_cols, renamed.shape[1]
                )
                self.compare_test_df = renamed
                self.compare_test_original_df = renamed
                keep_indices = getattr(
                    self, 'compare_test_original_source_indices', None
                )
                if keep_indices is None or len(keep_indices) != len(renamed):
                    keep_indices = np.arange(len(renamed), dtype=np.int64)
                self.compare_test_source_indices = np.asarray(
                    keep_indices, dtype=np.int64
                )
                self.compare_test_original_source_indices = (
                    self.compare_test_source_indices.copy()
                )
                self.lbl_cmp_test.setText(
                    f'雷达数据: {os.path.basename(self.compare_test_filepath)} ({len(renamed)} 行)'
                )
            self._refresh_compare_column_combos(reset_preprocessing=True)
            self._invalidate_compare_result()
            self.status_label.setText('已加载雷达列名')
        except Exception as exc:
            handle_ui_exception(
                self, logger, '加载雷达列名', exc
            )
    def load_compare_truth_data(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择 GPS/惯导真值数据文件', '',
            '支持的数据 (*.txt *.csv *.dat *.xlsx *.xls);;所有文件 (*.*)'
        )
        if not filepath:
            return
        self._load_compare_file('truth', filepath)

    def _refresh_compare_column_combos(self, reset_preprocessing=False):
        radar_cols = [] if self.compare_test_df is None else [str(c) for c in self.compare_test_df.columns]
        truth_cols = [] if self.compare_truth_df is None else [str(c) for c in self.compare_truth_df.columns]
        if reset_preprocessing and hasattr(self, 'compare_additional_outlier_settings'):
            self.compare_additional_outlier_settings.clear()
        if hasattr(self, 'combo_cmp_truth_time'):
            selected_time = self.combo_cmp_truth_time.currentData()
            self._fill_column_combo(
                self.combo_cmp_truth_time, truth_cols, include_empty=True
            )
            if selected_time in truth_cols:
                self.combo_cmp_truth_time.setCurrentIndex(
                    self.combo_cmp_truth_time.findData(selected_time)
                )
            elif truth_cols:
                # The GPS file contract defines its first column as timestamp.
                self.combo_cmp_truth_time.setCurrentIndex(
                    self.combo_cmp_truth_time.findData(truth_cols[0])
                )
        initialized_original = False
        if self.compare_test_df is not None and getattr(self, 'compare_test_original_df', None) is None:
            self.compare_test_original_df = self.compare_test_df
            source_indices = getattr(
                self, 'compare_test_source_indices', None
            )
            if source_indices is None or len(source_indices) != len(self.compare_test_df):
                source_indices = np.arange(
                    len(self.compare_test_df), dtype=np.int64
                )
            self.compare_test_source_indices = np.asarray(
                source_indices, dtype=np.int64
            )
            self.compare_test_original_source_indices = (
                self.compare_test_source_indices.copy()
            )
            initialized_original = True
        if hasattr(self, 'combo_cmp_filter_col'):
            selected_filter = self.combo_cmp_filter_col.currentData()
            self._fill_column_combo(self.combo_cmp_filter_col, radar_cols, include_empty=True)
            if selected_filter in radar_cols:
                self.combo_cmp_filter_col.setCurrentIndex(
                    self.combo_cmp_filter_col.findData(selected_filter)
                )
            if reset_preprocessing:
                self.edit_cmp_filter_min.clear()
                self.edit_cmp_filter_max.clear()
            self._refresh_compare_range_controls(
                reset=reset_preprocessing or initialized_original
            )
        for metric in METRIC_DEFINITIONS:
            widgets = self.compare_mapping_widgets[metric['key']]
            self._fill_column_combo(widgets['radar'], radar_cols, include_empty=True)
            self._fill_column_combo(widgets['truth'], truth_cols, include_empty=True)
            radar_found = self._select_suggested_column(
                widgets['radar'], metric, fallback_pos=None
            )
            truth_found = self._select_suggested_column(
                widgets['truth'], metric, fallback_pos=metric['truth_pos']
            )
            widgets['enabled'].setChecked(bool(radar_found and truth_found))
    def _compare_original_total_samples(self):
        """原始样点轴的最大索引跨度（含被过滤掉的缺口，避免截取后丢尾部）。"""
        original = getattr(self, 'compare_test_original_df', None)
        if original is None:
            return 0
        indices = getattr(self, 'compare_test_original_source_indices', None)
        if (
            indices is not None
            and len(indices) == len(original)
            and len(indices)
        ):
            span = int(np.max(indices)) + 1
            if span > len(original):
                return span
        return len(original)
    @staticmethod
    def _fill_column_combo(combo, columns, include_index=False, include_empty=False):
        combo.blockSignals(True)
        combo.clear()
        if include_index:
            combo.addItem('[按行号生成]', None)
        elif include_empty:
            combo.addItem('[请选择]', None)
        for column in columns:
            combo.addItem(column, column)
        combo.blockSignals(False)
    @staticmethod
    def _select_suggested_column(combo, metric, fallback_pos=None):
        columns = [combo.itemData(index) for index in range(combo.count())]
        columns = [column for column in columns if column is not None]
        matched = find_metric_column(columns, metric['key'])
        if matched is not None:
            index = combo.findData(matched)
            combo.setCurrentIndex(index)
            return True
        if fallback_pos is not None and fallback_pos < len(columns):
            index = combo.findData(columns[fallback_pos])
            combo.setCurrentIndex(index)
            return True
        combo.setCurrentIndex(0)
        return False
    def _invalidate_compare_result(self, *_args):
        self.compare_coarse_output = None
        self.compare_coarse_mapping = None
        self.compare_last_result = None
        self.compare_last_output = None
        self.compare_last_metrics = None
        self.compare_last_interpolated_count = None
        self.compare_last_interpolated_valid_count = None
        self.compare_last_aligned_valid_count = None
        if hasattr(self, 'btn_cmp_export'):
            self.btn_cmp_export.setEnabled(False)
        if hasattr(self, 'btn_cmp_run_fine'):
            self.btn_cmp_run_fine.setEnabled(False)
        # TR-06: 统一失效 — 清空指标表并写失效提示
        if hasattr(self, 'table_cmp_metrics'):
            self.table_cmp_metrics.setRowCount(0)
            from PyQt5.QtWidgets import QTableWidgetItem
            self.table_cmp_metrics.setRowCount(1)
            self.table_cmp_metrics.setItem(0, 0, QTableWidgetItem('参数已变更，结果已失效'))
        self._update_compare_statistics()
        for key in ('range', 'interpolation', 'coarse_difference',
                    'overview', 'error', 'distribution', 'trajectory',
                    'algorithms', 'atmosphere'):
            self._set_compare_figure_message(key, '参数已变更，结果已失效')
    def _invalidate_fine_compare_result(self, *_args):
        """Keep a valid coarse result while invalidating fine correction."""
        self.compare_last_result = None
        self.compare_last_output = None
        self.compare_last_metrics = None
        self.compare_last_aligned_valid_count = None
        self.compare_last_paired_count = None
        if hasattr(self, 'btn_cmp_export'):
            self.btn_cmp_export.setEnabled(False)
        if hasattr(self, 'btn_cmp_run_fine'):
            self.btn_cmp_run_fine.setEnabled(
                getattr(self, 'compare_coarse_mapping', None) is not None
            )
        if getattr(self, 'compare_coarse_mapping', None) is not None:
            for key in ('overview', 'error', 'distribution', 'trajectory',
                        'algorithms', 'atmosphere'):
                self._set_compare_figure_message(
                    key, '修正或野点参数已变化，请重新运行第 2 步精对齐'
                )
            if hasattr(self, 'table_cmp_metrics'):
                self.table_cmp_metrics.setRowCount(0)
            if hasattr(self, 'txt_cmp_stats'):
                self.txt_cmp_stats.setPlainText(
                    '粗对齐结果仍然有效；修正或野点参数已变化，请运行第 2 步精对齐。'
                )
        self._update_compare_statistics()
    def _set_compare_figure_message(self, figure_key, message):
        if not hasattr(self, 'compare_figures') or figure_key not in self.compare_figures:
            return
        prepare = getattr(self, '_prepare_compare_figure', None)
        if prepare is not None:
            figure, canvas = prepare(figure_key)
        else:
            figure = self.compare_figures[figure_key]
            figure.clear()
            canvas = self.compare_canvases[figure_key]
        axis = figure.add_subplot(111)
        axis.text(0.5, 0.5, message, ha='center', va='center', transform=axis.transAxes)
        axis.set_axis_off()
        canvas.draw_idle()
    def _clear_compare_plots_after_preprocessing(self):
        for key, message in (
            ('raw', '雷达预处理已变化，请重新绘制原始数据'),
            ('coarse_difference', '雷达预处理已变化，请重新执行粗对齐'),
            ('overview', '雷达预处理已变化，请重新执行粗对齐'),
            ('error', '雷达预处理已变化，请重新执行粗对齐'),
            ('distribution', '雷达预处理已变化，请重新执行粗对齐'),
            ('trajectory', '雷达预处理已变化，请重新执行粗对齐'),
            ('algorithms', '雷达预处理已变化，请重新执行粗对齐'),
            ('atmosphere', '雷达预处理已变化，请重新执行粗对齐'),
        ):
            self._set_compare_figure_message(key, message)
        if hasattr(self, 'table_cmp_metrics'):
            self.table_cmp_metrics.setRowCount(0)
        if hasattr(self, 'txt_cmp_stats'):
            self.txt_cmp_stats.setPlainText('雷达预处理已变化，请重新执行第 1 步粗对齐。')
    def _mark_compare_preprocessing_changed(self):
        self.compare_preprocess_revision = (
            getattr(self, 'compare_preprocess_revision', 0) + 1
        )
        self._invalidate_compare_result()
        self._clear_compare_plots_after_preprocessing()
    def _refresh_compare_range_controls(self, reset=False):
        if not hasattr(self, 'spin_cmp_range_start'):
            return
        original = getattr(self, 'compare_test_original_df', None)
        total = self._compare_original_total_samples()
        maximum = max(0, total)
        for spin in (self.spin_cmp_range_start, self.spin_cmp_range_end):
            spin.blockSignals(True)
            spin.setRange(0, maximum)
        if reset:
            self.spin_cmp_range_start.setValue(0)
            self.spin_cmp_range_end.setValue(0)
        else:
            self.spin_cmp_range_start.setValue(min(self.spin_cmp_range_start.value(), maximum))
            end = self.spin_cmp_range_end.value()
            self.spin_cmp_range_end.setValue(0 if end == 0 else min(end, maximum))
        for spin in (self.spin_cmp_range_start, self.spin_cmp_range_end):
            spin.blockSignals(False)
        self._update_compare_range_label()
    def _compare_range_bounds(self):
        original = getattr(self, 'compare_test_original_df', None)
        total = self._compare_original_total_samples()
        start = min(self.spin_cmp_range_start.value(), total)
        requested_end = self.spin_cmp_range_end.value()
        end = total if requested_end == 0 else min(requested_end, total)
        if end < start:
            raise ValueError('结束样点不能小于起始样点')
        return start, end
    def _current_compare_radar_df(self):
        if self.compare_test_df is None:
            return None
        dataframe = self.compare_test_df
        start, end = self._compare_range_bounds()
        indices = getattr(self, 'compare_test_source_indices', None)
        if indices is None or len(indices) != len(dataframe):
            if start <= 0 and end >= len(dataframe):
                return dataframe
            return dataframe.iloc[start:end]
        # 只切片不复制整表：调用方随后按列取数，大文件不再每次复制
        # 几十到几百 MB 再丢弃。
        selected = (indices >= start) & (indices < end)
        if bool(selected.all()):
            return dataframe
        return dataframe.loc[selected]

    def _current_compare_radar_selected_count(self):
        """当前截取范围内的雷达样点数（不复制数据表）。"""
        if self.compare_test_df is None:
            return 0
        start, end = self._compare_range_bounds()
        total = len(self.compare_test_df)
        indices = getattr(self, 'compare_test_source_indices', None)
        if indices is None or len(indices) != total:
            return max(0, min(end, total) - min(start, total))
        return int(np.count_nonzero((indices >= start) & (indices < end)))
    def _current_compare_radar_source_indices(self):
        if self.compare_test_df is None:
            return np.array([], dtype=int)
        indices = getattr(self, 'compare_test_source_indices', None)
        if indices is None or len(indices) != len(self.compare_test_df):
            indices = np.arange(len(self.compare_test_df))
        start, end = self._compare_range_bounds()
        selected = (indices >= start) & (indices < end)
        return np.asarray(indices[selected], dtype=int)
    def _update_compare_statistics(self):
        if not hasattr(self, 'lbl_cmp_stat_radar_original'):
            return
        original = getattr(self, 'compare_test_original_df', None)
        radar_original = 0 if original is None else len(original)
        radar_filtered = 0 if self.compare_test_df is None else len(self.compare_test_df)
        try:
            radar_selected = self._current_compare_radar_selected_count()
        except ValueError:
            radar_selected = 0
        truth_original = 0 if self.compare_truth_df is None else len(self.compare_truth_df)
        aligned = getattr(self, 'compare_last_interpolated_count', None)
        interpolated_valid = getattr(self, 'compare_last_interpolated_valid_count', None)
        aligned_valid = getattr(self, 'compare_last_aligned_valid_count', None)
        paired_count = getattr(self, 'compare_last_paired_count', None)
        self.lbl_cmp_stat_radar_original.setText(f'雷达原始: {radar_original} 点')
        self.lbl_cmp_stat_radar_filtered.setText(f'雷达过滤后: {radar_filtered} 点')
        self.lbl_cmp_stat_radar_selected.setText(
            f'雷达过滤截取后: {radar_selected} 点'
        )
        self.lbl_cmp_stat_truth_original.setText(f'GPS 插值前: {truth_original} 点')
        if aligned is None:
            self.lbl_cmp_stat_truth_aligned.setText('GPS 插值后: --')
            self.lbl_cmp_stat_alignment_valid.setText('GPS 对齐后有效: --')
            self.lbl_cmp_stat_paired.setText('精对齐同步保留: --')
        else:
            self.lbl_cmp_stat_truth_aligned.setText(
                f'GPS 插值后: {aligned} 点（有效 {interpolated_valid}）'
            )
            self.lbl_cmp_stat_alignment_valid.setText(
                f'GPS 对齐后有效: {aligned_valid} 点'
            )
            self.lbl_cmp_stat_paired.setText(
                '精对齐同步保留: --' if paired_count is None
                else f'精对齐同步保留: {paired_count} 点'
            )
    def _update_compare_range_label(self):
        if not hasattr(self, 'lbl_cmp_range_count'):
            return
        original = getattr(self, 'compare_test_original_df', None)
        total = self._compare_original_total_samples()
        try:
            start, end = self._compare_range_bounds()
            selected = self._current_compare_radar_selected_count()
            self.lbl_cmp_range_count.setText(
                f'交集保留: {selected} / 原始 {total} 样点'
            )
            set_text_tone(self.lbl_cmp_range_count, '')
        except ValueError:
            self.lbl_cmp_range_count.setText(f'当前范围无效 / {total} 样点')
            set_text_tone(self.lbl_cmp_range_count, 'danger')
    def _on_compare_range_changed(self):
        had_result = self.compare_last_result is not None
        self._update_compare_range_label()
        self._mark_compare_preprocessing_changed()
        if had_result:
            self.status_label.setText('雷达截取范围已变化，请重新执行粗对齐')
    def apply_compare_filter(self):
        original = getattr(self, 'compare_test_original_df', None)
        if original is None:
            QMessageBox.information(self, '提示', '请先加载雷达数据')
            return
        column = self.combo_cmp_filter_col.currentData()
        if column is None:
            QMessageBox.information(self, '提示', '请选择过滤列')
            return
        minimum_text = self.edit_cmp_filter_min.text().strip()
        maximum_text = self.edit_cmp_filter_max.text().strip()
        try:
            minimum = float(minimum_text) if minimum_text else None
            maximum = float(maximum_text) if maximum_text else None
            if minimum is not None and maximum is not None and minimum > maximum:
                raise ValueError('过滤最小值不能大于最大值')
            values = pd.to_numeric(original[column], errors='coerce')
            mask = values.notna()
            if minimum is not None:
                mask &= values >= minimum
            if maximum is not None:
                mask &= values <= maximum
            self.compare_test_df = original.loc[mask].reset_index(drop=True)
            original_indices = getattr(
                self, 'compare_test_original_source_indices', None
            )
            if original_indices is None or len(original_indices) != len(original):
                original_indices = np.arange(len(original), dtype=np.int64)
            self.compare_test_source_indices = np.asarray(
                original_indices, dtype=np.int64
            )[mask.to_numpy()]
            removed = len(original) - len(self.compare_test_df)
            self._refresh_compare_range_controls(reset=False)
            self._mark_compare_preprocessing_changed()
            processed_count = self._current_compare_radar_selected_count()
            self.lbl_cmp_test.setText(
                f'雷达数据: {os.path.basename(self.compare_test_filepath) or "已加载"} '
                f'({len(self.compare_test_df)} / {len(original)} 行)'
            )
            self.status_label.setText(
                f'雷达对齐前过滤完成: 移除 {removed} 行，保留 '
                f'{len(self.compare_test_df)} 行；与截取范围合并后 '
                f'{processed_count} 行，请执行粗对齐'
            )
        except Exception as exc:
            handle_ui_exception(self, logger, '过滤数据', exc)
    def clear_compare_filter(self):
        original = getattr(self, 'compare_test_original_df', None)
        if original is None:
            return
        self.compare_test_df = original.copy()
        original_indices = getattr(
            self, 'compare_test_original_source_indices', None
        )
        if original_indices is None or len(original_indices) != len(original):
            original_indices = np.arange(len(original), dtype=np.int64)
        self.compare_test_source_indices = np.asarray(
            original_indices, dtype=np.int64
        ).copy()
        self.edit_cmp_filter_min.clear()
        self.edit_cmp_filter_max.clear()
        self._refresh_compare_range_controls(reset=False)
        self._mark_compare_preprocessing_changed()
        self.lbl_cmp_test.setText(
            f'雷达数据: {os.path.basename(self.compare_test_filepath) or "已加载"} '
            f'({len(self.compare_test_df)} 行)'
        )
        self.status_label.setText('已恢复雷达原始数据，请重新执行粗对齐')
    def _on_compare_mapping_changed(self, metric_key):
        del metric_key
        self._invalidate_compare_result()
    def _on_compare_reference_changed(self, *_args):
        # TR-03: 每个参考维度独立记忆野点阈值
        self._load_outlier_threshold_for_dim()
        self._refresh_compare_additional_outlier_options()

    def _load_outlier_threshold_for_dim(self):
        """TR-03: 切换参考维度时载入该维度的野点阈值记忆。"""
        if not hasattr(self, 'spin_cmp_outlier_threshold'):
            return
        dim = self.combo_cmp_reference.currentData()
        if not dim:
            return
        from .settings_store import settings
        saved = settings.get(f'module.compare.outlier.{dim}', None)
        if saved is not None:
            try:
                self.spin_cmp_outlier_threshold.setValue(float(saved))
            except (TypeError, ValueError):
                pass

    def _save_outlier_threshold_for_dim(self):
        """TR-03: 阈值变更时保存到当前维度。"""
        if not hasattr(self, 'spin_cmp_outlier_threshold'):
            return
        dim = self.combo_cmp_reference.currentData()
        if not dim:
            return
        from .settings_store import settings
        settings.set(f'module.compare.outlier.{dim}', self.spin_cmp_outlier_threshold.value())
        settings.sync()

    def _on_outlier_threshold_changed(self):
        """TR-03: 阈值变更时保存并失效。"""
        self._save_outlier_threshold_for_dim()
        self._invalidate_fine_compare_result()
        self._invalidate_compare_result()
    def _refresh_compare_additional_outlier_options(self, *_args):
        button = getattr(self, 'btn_cmp_outlier_dimensions', None)
        if button is None:
            return
        available = self._available_compare_additional_outlier_metrics()
        button.setEnabled(bool(available))
        selected_labels = [
            metric['label'] for metric in available
            if self.compare_additional_outlier_settings.get(
                metric['key'], {}
            ).get('enabled', False)
        ]
        self.lbl_cmp_outlier_dimensions.setText(
            '备选: ' + ('、'.join(selected_labels) if selected_labels else '未启用')
        )
        self._update_compare_outlier_units()
    def _available_compare_additional_outlier_metrics(self):
        reference_key = self.combo_cmp_reference.currentData()
        return [
            metric for metric in METRIC_DEFINITIONS
            if metric['key'] != reference_key
            and self.compare_mapping_widgets[metric['key']]['enabled'].isChecked()
        ]
    def _update_compare_outlier_units(self):
        reference_key = self.combo_cmp_reference.currentData()
        reference = METRIC_BY_KEY.get(reference_key)
        if reference is not None:
            self.spin_cmp_outlier_threshold.setSuffix(f" {reference['unit']}")
    def _selected_compare_additional_outlier_dimensions(self):
        dimensions = []
        for metric in self._available_compare_additional_outlier_metrics():
            setting = self.compare_additional_outlier_settings.get(metric['key'], {})
            if setting.get('enabled', False):
                dimensions.append({
                    'key': metric['key'],
                    'threshold': float(setting.get('threshold', 0.0)),
                })
        return dimensions
    def _set_compare_additional_outlier_settings(self, settings):
        for key, setting in settings.items():
            if key not in METRIC_BY_KEY:
                continue
            self.compare_additional_outlier_settings[key] = {
                'enabled': bool(setting.get('enabled', False)),
                'threshold': max(0.0, float(setting.get('threshold', 0.0))),
            }
        self._refresh_compare_additional_outlier_options()
        self._invalidate_fine_compare_result()
    def configure_compare_outlier_dimensions(self):
        available = self._available_compare_additional_outlier_metrics()
        if not available:
            QMessageBox.information(self, '备选维度', '当前没有可用的其它复核维度')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('设置备选野点维度')
        dialog.setMinimumWidth(480)
        layout = QGridLayout(dialog)
        select_all = QCheckBox('启用全部可用维度')
        layout.addWidget(select_all, 0, 0, 1, 3)
        for column, text in enumerate(('启用', '维度', '野点阈值')):
            header = QLabel(text)
            set_text_tone(header, 'muted')
            layout.addWidget(header, 1, column)
        row_widgets = {}
        for row, metric in enumerate(available, 2):
            setting = self.compare_additional_outlier_settings.get(
                metric['key'], {'enabled': False, 'threshold': 0.0}
            )
            enabled = QCheckBox()
            enabled.setChecked(bool(setting.get('enabled', False)))
            layout.addWidget(enabled, row, 0, alignment=Qt.AlignCenter)
            layout.addWidget(QLabel(f"{metric['label']} ({metric['unit']})"), row, 1)
            threshold = QDoubleSpinBox()
            threshold.setRange(0.0, 1e9)
            threshold.setDecimals(6)
            threshold.setSpecialValueText('自动 MAD')
            threshold.setSuffix(f" {metric['unit']}")
            threshold.setValue(float(setting.get('threshold', 0.0)))
            threshold.setEnabled(enabled.isChecked())
            enabled.toggled.connect(threshold.setEnabled)
            layout.addWidget(threshold, row, 2)
            row_widgets[metric['key']] = (enabled, threshold)
        select_all.setChecked(all(enabled.isChecked() for enabled, _ in row_widgets.values()))
        select_all.toggled.connect(
            lambda checked: [
                enabled.setChecked(checked)
                for enabled, _threshold in row_widgets.values()
            ]
        )
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons, len(available) + 2, 0, 1, 3)
        layout.setColumnStretch(1, 1)
        if dialog.exec_() != QDialog.Accepted:
            return
        self._set_compare_additional_outlier_settings({
            key: {
                'enabled': enabled.isChecked(),
                'threshold': threshold.value(),
            }
            for key, (enabled, threshold) in row_widgets.items()
        })
    def _enabled_metric_configs(self):
        configs = []
        for metric in METRIC_DEFINITIONS:
            widgets = self.compare_mapping_widgets[metric['key']]
            if not widgets['enabled'].isChecked():
                continue
            radar_col = widgets['radar'].currentData()
            truth_col = widgets['truth'].currentData()
            if radar_col is None or truth_col is None:
                raise ValueError(f"请为{metric['label']}选择雷达列和真值列")
            configs.append({
                **metric, 'radar_col': radar_col, 'truth_col': truth_col,
                'radar_bias': float(widgets['radar_bias'].value()),
                'truth_bias': float(widgets['truth_bias'].value()),
            })
        if not configs:
            raise ValueError('请至少启用一个复核维度')
        return configs
