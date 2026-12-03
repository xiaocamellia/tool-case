"""Data truth review: sample alignment, multi-field evaluation, and export."""

import json
import math
import os
import re
from datetime import datetime

import numpy as np
import pandas as pd
from PyQt5.QtCore import QObject, QSize, QThread, QTimer, Qt, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
    QGridLayout, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSizePolicy, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget,
    QTextEdit,
    QVBoxLayout, QWidget,
)
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from .ui_theme import make_font, set_text_tone, set_prop, set_variant  # V2 语义样式工具
from .alignment import (
    apply_time_mapping, calculate_error_metrics, estimate_time_mapping,
    interpolate_at,
)
from .data_loader import DataLoader, read_numeric_table
from .error_ui import handle_ui_exception
from .errors import ExportError, safe_exception_message
from .schemas import TruthReviewConfig
from .logger import get_logger
from .ui_theme import set_button_icon, style_primary_button
from .ui_theme import SPACING_PX, SIZES_PX
from .ui_layout import (
    FlowLayout, KeyValueLabel, ResponsiveSplitMixin, bounded_scroll, compact_combo,
    fit_columns_to_content, fill_tooltip, make_chart_toolbar,
    split_panes, sync_form_label_width,
)
from .ui_containers import ViewSwitcher

logger = get_logger('compare_analysis')


def _compact_form_controls(layout):
    """收敛表单控件的最小宽：标签可折行、下拉按 8 字宽、数值框 96px。

    左栏宽度是右栏绘图区的直接对手：控件最小宽顶死时，左栏再收就会裁切内容
    （审计 A02）。统一在组内调用一次，左栏可窄 ~100px。
    """
    for index in range(layout.count()):
        item = layout.itemAt(index)
        widget = item.widget() if item is not None else None
        if widget is None:
            continue
        if isinstance(widget, QLabel):
            widget.setWordWrap(True)


class _CompactDoubleSpinBox(QDoubleSpinBox):
    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        return QSize(min(size.width(), self.maximumWidth()), size.height())























from .compare_data import CompareDataMixin
from .compare_export import CompareExportMixin
from .compare_plot import ComparePlotMixin
from .compare_workers import CompareWorkerMixin

from .compare_core import (
    MAX_PLOT_POINTS, METRIC_BY_KEY, METRIC_COLUMN_ALIASES, METRIC_DEFINITIONS, TruthReviewWorker, _compute_truth_review, _decimate_plot_arrays, _estimate_fixed_scale_alignment, _normalize_column_name, _paired_outlier_mask, _sample_mapping, find_metric_column, resample_values_to_rate
)

class CompareAnalysisMixin(CompareDataMixin, CompareWorkerMixin, ComparePlotMixin, CompareExportMixin):
    """Mixin providing the data truth review page for ``MainWindow``."""

    def _create_compare_analysis_page(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(8)

        splitter = QSplitter(Qt.Horizontal)
        self.compare_splitter = splitter
        # 布局重构：原先 AsNeeded（显式允许横向滚动），实测 1024 宽下出
        # 283px 横向滚动条——属非预期滚动，改为始终关闭。
        # A11 归零：统一走 bounded_scroll（boundedPane），不再手写 QScrollArea。
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        # 布局重构：组间距 8px → 4px。1080 高窗口下左栏需完整显示
        # 无纵向滚动（既有测试契约），8px 会多出 12px 溢出。
        left_layout.setSpacing(SPACING_PX['sp2'])
        left_layout.addWidget(self._create_compare_data_group())
        left_layout.addWidget(self._create_compare_mapping_group())
        left_layout.addWidget(self._create_compare_preprocessing_group())
        left_layout.addWidget(self._create_compare_alignment_group())
        left_layout.addStretch(1)
        pre_scroll = bounded_scroll(left, horizontal_policy=Qt.ScrollBarAlwaysOff)
        # 布局评审：左栏 570px 把右侧绘图区挤扁。改为纵向两栏（上=数据预处理，
        # 下=数据统计），左栏最小宽收到 450，让步给右侧画布。
        # 注意：不要在这里设 minimumWidth——它是纵向分割器的子项，审计 A08 会拿
        # 它的**高度**去比最小宽。宽度约束统一加在 left_split 上。
        self.compare_left_scroll = pre_scroll
        self.compare_left_panel = left

        # 上栏「数据预处理」：加一个标题行，与下栏「数据统计」形成明确的两段式。
        pre_wrap = QWidget()
        pre_wrap_layout = QVBoxLayout(pre_wrap)
        pre_wrap_layout.setContentsMargins(0, 0, 0, 0)
        pre_wrap_layout.setSpacing(SPACING_PX['sp2'])
        pre_title = QLabel('数据预处理')
        set_text_tone(pre_title, 'primary')
        pre_wrap_layout.addWidget(pre_title)
        pre_wrap_layout.addWidget(pre_scroll, 1)

        left_split = QSplitter(Qt.Vertical)
        left_split.setChildrenCollapsible(False)
        left_split.addWidget(pre_wrap)
        left_split.addWidget(self._create_compare_stats_panel())
        left_split.setStretchFactor(0, 3)
        left_split.setStretchFactor(1, 2)
        left_split.setSizes([540, 320])
        left_split.setMinimumWidth(580)
        self.compare_left_split = left_split

        splitter.addWidget(left_split)
        splitter.addWidget(self._create_compare_result_tabs())
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        # 布局重构：原先硬编码 setSizes([720, 680])（合计 1400px），窗口收窄时
        # 两栏都不压缩，反把内容推出视口并出 283px 横向滚动条。
        # 改为按可用宽度与权重实时分配（见 _initialize_compare_splitter_sizes）。
        root.addWidget(splitter, 1)
        if getattr(self, '_compare_actions_bar', None) is not None:
            root.addWidget(self._compare_actions_bar)
        QTimer.singleShot(0, self._initialize_compare_splitter_sizes)

        self._refresh_compare_column_combos()
        logger.debug('数据真值复核页签UI已创建')
        return page

    def _initialize_compare_splitter_sizes(self):
        """Set the initial split after lazy tab layout has its real width."""
        splitter = getattr(self, 'compare_splitter', None)
        if splitter is None:
            return
        # TR-04: 右区最小宽 420 约束
        if splitter.count() >= 2:
            right_widget = splitter.widget(1)
            if right_widget is not None:
                right_widget.setMinimumWidth(340)
        # 布局重构：原实现按「目标左宽 max(700, ...)」硬算，与最小宽 520 冲突
        # （窄窗时 700 不可满足即退化出横向滚动条）。改用统一的 split_panes
        # 比例 + 最小宽算法。
        split_panes(splitter, weights=[3, 2], mins=[580, 340])

    def _create_compare_data_group(self):
        group = QGroupBox('数据导入')
        layout = QGridLayout(group)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setVerticalSpacing(SPACING_PX['sp2'])

        self.btn_cmp_load_test = QPushButton('加载雷达数据')
        self.btn_cmp_load_test.clicked.connect(self.load_compare_test_data)
        set_button_icon(self.btn_cmp_load_test, 'open')
        self.btn_cmp_load_test.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        style_primary_button(self.btn_cmp_load_test)
        layout.addWidget(self.btn_cmp_load_test, 0, 0, Qt.AlignLeft)
        self.lbl_cmp_test = QLabel('雷达数据: 未加载')
        set_text_tone(self.lbl_cmp_test, 'muted')
        layout.addWidget(self.lbl_cmp_test, 0, 1)

        self.btn_cmp_load_meta = QPushButton('加载雷达列名')
        self.btn_cmp_load_meta.clicked.connect(self.load_compare_metadata)
        set_button_icon(self.btn_cmp_load_meta, 'file')
        layout.addWidget(self.btn_cmp_load_meta, 1, 0, Qt.AlignLeft)
        self.lbl_cmp_meta = QLabel('雷达列名: 未加载')
        set_text_tone(self.lbl_cmp_meta, 'muted')
        layout.addWidget(self.lbl_cmp_meta, 1, 1)

        self.btn_cmp_load_truth = QPushButton('加载真值数据')
        self.btn_cmp_load_truth.clicked.connect(self.load_compare_truth_data)
        set_button_icon(self.btn_cmp_load_truth, 'open')
        self.btn_cmp_load_truth.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        style_primary_button(self.btn_cmp_load_truth)
        layout.addWidget(self.btn_cmp_load_truth, 2, 0, Qt.AlignLeft)
        self.lbl_cmp_truth = QLabel('真值数据: 未加载')
        set_text_tone(self.lbl_cmp_truth, 'muted')
        layout.addWidget(self.lbl_cmp_truth, 2, 1)

        self.btn_cmp_preview = QPushButton('预览已加载数据')
        self.btn_cmp_preview.clicked.connect(self.preview_compare_data)
        set_button_icon(self.btn_cmp_preview, 'file')
        self.btn_cmp_preview.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        layout.addWidget(self.btn_cmp_preview, 3, 0, Qt.AlignLeft)
        self.btn_cmp_plot_raw = QPushButton('绘制原始数据')
        self.btn_cmp_plot_raw.clicked.connect(self.plot_compare_raw_data)
        set_button_icon(self.btn_cmp_plot_raw, 'apply')
        self.btn_cmp_plot_raw.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        layout.addWidget(self.btn_cmp_plot_raw, 3, 1, Qt.AlignLeft)
        layout.setColumnStretch(1, 1)
        _compact_form_controls(layout)
        return group

    def _create_compare_alignment_group(self):
        group = QGroupBox('时间插值、两步对齐与数据统计')
        layout = QGridLayout(group)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setVerticalSpacing(SPACING_PX['sp2'])

        group.setToolTip(
            '雷达/GPS 各自从现有帧率插值到各自目标帧率，'
            '再在时间域上执行粗对齐与精对齐（两侧目标帧率可不同）'
        )

        layout.addWidget(QLabel('雷达现有帧率'), 1, 0)
        self.spin_cmp_radar_existing = _CompactDoubleSpinBox()
        self.spin_cmp_radar_existing.setRange(0.001, 1e9)
        self.spin_cmp_radar_existing.setDecimals(3)
        self.spin_cmp_radar_existing.setValue(128.0)
        self.spin_cmp_radar_existing.setSuffix(' ms')
        self.spin_cmp_radar_existing.setMaximumWidth(128)
        self.spin_cmp_radar_existing.setToolTip('作者雷达数据的采样间隔')
        self.spin_cmp_radar_existing.valueChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.spin_cmp_radar_existing, 1, 1)

        layout.addWidget(QLabel('GPS 现有帧率'), 1, 2)
        self.spin_cmp_gps_existing = _CompactDoubleSpinBox()
        self.spin_cmp_gps_existing.setRange(0.001, 1e9)
        self.spin_cmp_gps_existing.setDecimals(3)
        self.spin_cmp_gps_existing.setValue(256.0)
        self.spin_cmp_gps_existing.setSuffix(' ms')
        self.spin_cmp_gps_existing.setMaximumWidth(128)
        self.spin_cmp_gps_existing.setToolTip('作者 GPS 数据的采样间隔（GPS 时间来源为“帧率”时使用）')
        self.spin_cmp_gps_existing.valueChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.spin_cmp_gps_existing, 1, 3)

        layout.addWidget(QLabel('雷达目标帧率'), 2, 0)
        self.spin_cmp_radar_target = _CompactDoubleSpinBox()
        self.spin_cmp_radar_target.setRange(0.001, 1e9)
        self.spin_cmp_radar_target.setDecimals(3)
        self.spin_cmp_radar_target.setValue(128.0)
        self.spin_cmp_radar_target.setSuffix(' ms')
        self.spin_cmp_radar_target.setMaximumWidth(128)
        self.spin_cmp_radar_target.setToolTip('雷达重采样目标间隔；默认等于现有帧率（不重采样）')
        self.spin_cmp_radar_target.valueChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.spin_cmp_radar_target, 2, 1)

        layout.addWidget(QLabel('GPS 目标帧率'), 2, 2)
        self.spin_cmp_gps_target = _CompactDoubleSpinBox()
        self.spin_cmp_gps_target.setRange(0.001, 1e9)
        self.spin_cmp_gps_target.setDecimals(3)
        self.spin_cmp_gps_target.setValue(128.0)
        self.spin_cmp_gps_target.setSuffix(' ms')
        self.spin_cmp_gps_target.setMaximumWidth(128)
        self.spin_cmp_gps_target.setToolTip('GPS 重采样目标间隔；默认等于雷达目标帧率')
        self.spin_cmp_gps_target.valueChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.spin_cmp_gps_target, 2, 3)

        layout.addWidget(QLabel('频率单位'), 3, 0)
        self.combo_cmp_rate_unit = QComboBox()
        self.combo_cmp_rate_unit.addItem('毫秒 (ms)', 'ms')
        self.combo_cmp_rate_unit.addItem('赫兹 (Hz)', 'Hz')
        self.combo_cmp_rate_unit.currentIndexChanged.connect(self._on_rate_unit_changed)
        layout.addWidget(self.combo_cmp_rate_unit, 3, 1)
        self._cmp_rate_unit_prev = 'ms'

        layout.addWidget(QLabel('GPS 时间来源'), 3, 2)
        self.combo_cmp_gps_time_source = QComboBox()
        self.combo_cmp_gps_time_source.addItem('时间列', 'column')
        self.combo_cmp_gps_time_source.addItem('帧率', 'rate')
        self.combo_cmp_gps_time_source.currentIndexChanged.connect(
            self._on_gps_time_source_changed
        )
        layout.addWidget(self.combo_cmp_gps_time_source, 3, 3)

        layout.addWidget(QLabel('GPS 时间列'), 4, 0)
        self.combo_cmp_truth_time = QComboBox()
        self.combo_cmp_truth_time.currentIndexChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.combo_cmp_truth_time, 4, 1)

        layout.addWidget(QLabel('GPS 时间单位'), 4, 2)
        self.combo_cmp_truth_time_unit = QComboBox()
        self.combo_cmp_truth_time_unit.addItem('毫秒 (ms)', 'ms')
        self.combo_cmp_truth_time_unit.addItem('秒 (s)', 's')
        self.combo_cmp_truth_time_unit.addItem('微秒 (us)', 'us')
        self.combo_cmp_truth_time_unit.setCurrentIndex(
            self.combo_cmp_truth_time_unit.findData('s')
        )
        self.combo_cmp_truth_time_unit.currentIndexChanged.connect(self._on_time_unit_changed)
        layout.addWidget(self.combo_cmp_truth_time_unit, 4, 3)

        layout.addWidget(QLabel('插值方式'), 5, 0)
        self.combo_cmp_interpolation = QComboBox()
        self.combo_cmp_interpolation.addItem('线性插值', 'linear')
        self.combo_cmp_interpolation.addItem('最近邻插值', 'nearest')
        self.combo_cmp_interpolation.addItem('三次样条插值', 'cubic')
        self.combo_cmp_interpolation.currentIndexChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.combo_cmp_interpolation, 5, 1)

        layout.addWidget(QLabel('粗对齐时间偏移'), 5, 2)
        self.spin_cmp_manual_offset = _CompactDoubleSpinBox()
        self.spin_cmp_manual_offset.setRange(-1e9, 1e9)
        self.spin_cmp_manual_offset.setDecimals(3)
        self.spin_cmp_manual_offset.setSuffix(' ms')
        self.spin_cmp_manual_offset.setMaximumWidth(128)
        self.spin_cmp_manual_offset.setToolTip('正值表示将真值时间轴向后平移')
        self.spin_cmp_manual_offset.valueChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.spin_cmp_manual_offset, 5, 3)

        layout.addWidget(QLabel('对齐方法'), 6, 0)
        self.combo_cmp_method = QComboBox()
        self.combo_cmp_method.addItem('多算法比较并优选', 'compare_all')
        self.combo_cmp_method.addItem('单点/手动偏移', 'single_point')
        self.combo_cmp_method.addItem('基线重采样', 'resample')
        self.combo_cmp_method.addItem('互相关平移对齐', 'xcorr')
        self.combo_cmp_method.addItem('最小二乘样点对齐', 'least_squares_time')
        self.combo_cmp_method.addItem('稳健互相关对齐', 'robust_xcorr')
        self.combo_cmp_method.setCurrentIndex(self.combo_cmp_method.findData('xcorr'))
        self.combo_cmp_method.currentIndexChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.combo_cmp_method, 6, 1)

        layout.addWidget(QLabel('参考维度'), 6, 2)
        self.combo_cmp_reference = QComboBox()
        for metric in METRIC_DEFINITIONS:
            self.combo_cmp_reference.addItem(metric['label'], metric['key'])
        self.combo_cmp_reference.currentIndexChanged.connect(
            self._on_compare_reference_changed
        )
        layout.addWidget(self.combo_cmp_reference, 6, 3)

        layout.addWidget(QLabel('最大平移比例'), 7, 0)
        self.spin_cmp_max_shift_ratio = QDoubleSpinBox()
        self.spin_cmp_max_shift_ratio.setRange(0.01, 0.80)
        self.spin_cmp_max_shift_ratio.setSingleStep(0.01)
        self.spin_cmp_max_shift_ratio.setDecimals(2)
        self.spin_cmp_max_shift_ratio.setValue(0.25)
        self.spin_cmp_max_shift_ratio.valueChanged.connect(self._invalidate_compare_result)
        layout.addWidget(self.spin_cmp_max_shift_ratio, 7, 1)
        self.spin_cmp_scale_span = QDoubleSpinBox()
        self.spin_cmp_scale_span.setValue(0.30)
        self.spin_cmp_scale_span.hide()

        layout.addWidget(QLabel('主维度野点阈值'), 7, 2)
        self.spin_cmp_outlier_threshold = _CompactDoubleSpinBox()
        self.spin_cmp_outlier_threshold.setRange(0.0, 1e9)
        self.spin_cmp_outlier_threshold.setDecimals(6)
        self.spin_cmp_outlier_threshold.setValue(0.0)
        self.spin_cmp_outlier_threshold.setSpecialValueText('自动 MAD')
        self.spin_cmp_outlier_threshold.setMaximumWidth(128)
        self.spin_cmp_outlier_threshold.setToolTip('按参考维度的粗对齐差值识别野点；0 使用 6 倍 MAD 自动阈值')
        self.spin_cmp_outlier_threshold.valueChanged.connect(self._on_outlier_threshold_changed)
        layout.addWidget(self.spin_cmp_outlier_threshold, 7, 3)

        self.compare_additional_outlier_settings = {}
        actions = QWidget()
        # 主操作常驻：左栏在 640 高窗口下要滚动 1200+px，「第 1 步：粗对齐」
        # 等关键按钮原先埋在滚动区里。改为页面底部固定一行（见页面组装处）。
        # 用流式布局：按钮保持自身宽度，窄窗口自动换行，不再被均分成巨宽条。
        actions_layout = FlowLayout(actions)
        actions_layout.setSpacing(SPACING_PX['sp2'])
        self.btn_cmp_outlier_dimensions = QPushButton('设置备选维度')
        set_button_icon(self.btn_cmp_outlier_dimensions, 'config')
        self.btn_cmp_outlier_dimensions.clicked.connect(
            self.configure_compare_outlier_dimensions
        )
        self.btn_cmp_outlier_dimensions.setToolTip(
            '从已启用的复核维度中选择多个维度联合剔除野点'
        )
        set_button_icon(self.btn_cmp_outlier_dimensions, 'apply')

        self.btn_cmp_run = QPushButton('第 1 步：粗对齐')
        self.btn_cmp_run.clicked.connect(self.run_compare_coarse_alignment)
        set_button_icon(self.btn_cmp_run, 'play')
        style_primary_button(self.btn_cmp_run)

        self.btn_cmp_run_fine = QPushButton('第 2 步：精对齐')
        self.btn_cmp_run_fine.clicked.connect(self.run_compare_fine_alignment)
        self.btn_cmp_run_fine.setEnabled(False)
        set_button_icon(self.btn_cmp_run_fine, 'play')
        style_primary_button(self.btn_cmp_run_fine)

        # TR-01: 一键填充
        self._bias_fill_snapshot = None
        self.btn_cmp_auto_fill = QPushButton('用平均差值一键填充')
        set_button_icon(self.btn_cmp_auto_fill, 'apply')
        self.btn_cmp_auto_fill.clicked.connect(self._fill_bias_from_mean_error)
        self.btn_cmp_auto_fill.setEnabled(False)

        self.btn_cmp_undo_fill = QPushButton('撤销填充')
        set_button_icon(self.btn_cmp_undo_fill, 'back')
        self.btn_cmp_undo_fill.clicked.connect(self._undo_bias_fill)
        self.btn_cmp_undo_fill.setEnabled(False)

        self.btn_cmp_export = QPushButton('导出完整批次')
        self.btn_cmp_export.clicked.connect(self.export_compare_result)
        self.btn_cmp_export.setEnabled(False)
        set_button_icon(self.btn_cmp_export, 'save')

        self.lbl_cmp_outlier_dimensions = QLabel('备选: 未启用')
        set_text_tone(self.lbl_cmp_outlier_dimensions, '')
        self.lbl_cmp_outlier_dimensions.setToolTip(
            '任一启用维度判为野点，均同步剔除雷达与对应 GPS 点'
        )
        self._refresh_compare_additional_outlier_options()

        for widget in (self.btn_cmp_run, self.btn_cmp_run_fine,
                       self.btn_cmp_export, self.btn_cmp_auto_fill,
                       self.btn_cmp_undo_fill, self.btn_cmp_outlier_dimensions,
                       self.lbl_cmp_outlier_dimensions):
            actions_layout.addWidget(widget)
        self._compare_actions_bar = actions

        self.lbl_cmp_stat_radar_original = KeyValueLabel('雷达原始: 0 点', key_width=104)
        self.lbl_cmp_stat_radar_filtered = KeyValueLabel('雷达过滤后: 0 点', key_width=104)
        self.lbl_cmp_stat_radar_selected = KeyValueLabel('雷达过滤截取后: 0 点', key_width=104)
        self.lbl_cmp_stat_truth_original = KeyValueLabel('GPS 插值前: 0 点', key_width=104)
        self.lbl_cmp_stat_truth_aligned = KeyValueLabel('GPS 插值后: --', key_width=104)
        self.lbl_cmp_stat_truth_aligned.setToolTip('插值后仍为 GPS 数据和 GPS 插值样点')
        self.lbl_cmp_stat_alignment_valid = KeyValueLabel('GPS 对齐后有效: --', key_width=104)
        self.lbl_cmp_stat_paired = KeyValueLabel('精对齐同步保留: --', key_width=104)
        set_text_tone(self.lbl_cmp_stat_alignment_valid, '')
        # 布局重置 v2：原先「GPS 对齐后有效」与循环里的「雷达过滤后」被加到
        # **同一个栅格单元 (9,2)**，两个标签互相重叠 269px。改为独占一行。
        layout.addWidget(self.lbl_cmp_stat_alignment_valid, 12, 0, 1, 4)
        for row, column, column_span, label in (
            (9, 0, 2, self.lbl_cmp_stat_radar_original),
            (9, 2, 2, self.lbl_cmp_stat_radar_filtered),
            (10, 0, 2, self.lbl_cmp_stat_radar_selected),
            (10, 2, 2, self.lbl_cmp_stat_truth_original),
            (11, 0, 2, self.lbl_cmp_stat_truth_aligned),
            (11, 2, 2, self.lbl_cmp_stat_paired),
        ):
            set_text_tone(label, '')
            layout.addWidget(label, row, column, 1, column_span)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        # 四列表单栅格：两列标签统一右对齐（宽度随内容，不再钉死 104px，
        # 左栏最小宽因此从 571px 收敛，给右侧绘图区留出宽度）
        for _row in range(1, 8):
            for _col in (0, 2):
                _item = layout.itemAtPosition(_row, _col)
                if _item is not None and _item.widget() is not None:
                    _item.widget().setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Initial visibility for default GPS 时间来源=时间列.
        self.combo_cmp_truth_time.setEnabled(True)
        self.combo_cmp_truth_time_unit.setEnabled(True)
        self.spin_cmp_gps_existing.setEnabled(False)
        # 宽度收敛：标签允许折行后，本组最小宽由 571px 降到可折叠范围，
        # 左栏才能收到 430px 上下，把宽度让给右侧绘图区（用户反馈：左宽右窄）。
        _compact_form_controls(layout)
        _compact_form_controls(layout)
        return group

    def _create_compare_preprocessing_group(self):
        group = QGroupBox('雷达对齐前处理：过滤与截取')
        layout = QGridLayout(group)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setVerticalSpacing(SPACING_PX['sp2'])

        layout.addWidget(QLabel('原始起始样点'), 0, 0)
        self.spin_cmp_range_start = QSpinBox()
        self.spin_cmp_range_start.setRange(0, 0)
        self.spin_cmp_range_start.valueChanged.connect(self._on_compare_range_changed)
        layout.addWidget(self.spin_cmp_range_start, 0, 1)

        layout.addWidget(QLabel('原始结束样点'), 0, 2)
        self.spin_cmp_range_end = QSpinBox()
        self.spin_cmp_range_end.setRange(0, 0)
        self.spin_cmp_range_end.setSpecialValueText('末尾')
        self.spin_cmp_range_end.valueChanged.connect(self._on_compare_range_changed)
        layout.addWidget(self.spin_cmp_range_end, 0, 3)

        self.lbl_cmp_range_count = QLabel('当前范围: 0 / 0 样点')
        set_text_tone(self.lbl_cmp_range_count, '')
        layout.addWidget(self.lbl_cmp_range_count, 1, 2, 1, 2)

        layout.addWidget(QLabel('过滤列'), 1, 0)
        self.combo_cmp_filter_col = QComboBox()
        layout.addWidget(self.combo_cmp_filter_col, 1, 1)
        layout.addWidget(QLabel('最小值'), 2, 0)
        self.edit_cmp_filter_min = QLineEdit()
        self.edit_cmp_filter_min.setPlaceholderText('不限制')
        layout.addWidget(self.edit_cmp_filter_min, 2, 1)
        layout.addWidget(QLabel('最大值'), 2, 2)
        self.edit_cmp_filter_max = QLineEdit()
        self.edit_cmp_filter_max.setPlaceholderText('不限制')
        layout.addWidget(self.edit_cmp_filter_max, 2, 3)

        self.btn_cmp_apply_filter = QPushButton('应用过滤')
        self.btn_cmp_apply_filter.clicked.connect(self.apply_compare_filter)
        set_button_icon(self.btn_cmp_apply_filter, 'apply')
        self.btn_cmp_apply_filter.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        layout.addWidget(self.btn_cmp_apply_filter, 3, 0, 1, 2)
        self.btn_cmp_clear_filter = QPushButton('清除过滤')
        self.btn_cmp_clear_filter.clicked.connect(self.clear_compare_filter)
        set_button_icon(self.btn_cmp_clear_filter, 'clear')
        self.btn_cmp_clear_filter.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        layout.addWidget(self.btn_cmp_clear_filter, 3, 2, 1, 2)
        layout.setColumnStretch(1, 1)
        _compact_form_controls(layout)
        return group

    def _create_compare_mapping_group(self):
        group = QGroupBox('复核项目与字段映射')
        self.group_cmp_mapping = group
        layout = QGridLayout(group)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setHorizontalSpacing(SPACING_PX['sp2'])
        layout.setVerticalSpacing(SPACING_PX['sp2'])
        # 布局重置 v2：原实现把两个「修正」SpinBox 放进每个指标行的**下一行**
        # （row+2 跨 2 列），而下一个指标的字段框仍在 row+1——两行重叠，
        # 实测 6 处 _CompactDoubleSpinBox ↔ QComboBox 互相压 150×30px。
        # 改为每个指标独占一行 5 列（复核项目 / 雷达字段 / GPS 字段 /
        # 雷达修正 / GPS 修正）：行数不变，只把重叠的两框摊到同一行的两列。
        for column, text in enumerate(('复核项目', '雷达字段', 'GPS 字段')):
            header = QLabel(text)
            set_text_tone(header, 'muted')
            layout.addWidget(header, 0, column)
        bias_header = QLabel('修正')
        set_text_tone(bias_header, 'muted')
        layout.addWidget(bias_header, 0, 3, 1, 2)
        self.compare_mapping_widgets = {}
        for row, metric in enumerate(METRIC_DEFINITIONS):
            # 单位用紧凑写法（“方位角 deg”而非“方位角 (deg)”）：这一列在
            # 570px 左栏里是最宽的一项，括号写法多占 ~60px 会把 5 列栅格
            # 顶出视口、右侧修正框被裁。文案含义不变，单位仍然可见。
            enabled = QCheckBox(f"{metric['label']} {metric['unit']}")
            enabled.setToolTip(f"启用或停用{metric['label']}真值复核")
            radar_combo = QComboBox()
            truth_combo = QComboBox()
            # 字段名较长（如“雷达方位角”），默认 minimumSizeHint 按最长选项
            # 撑到 226px；压到 4 字符宽后 5 列栅格在 560 栏宽下放得下。
            compact_combo(radar_combo, min_chars=3)
            compact_combo(truth_combo, min_chars=3)
            radar_bias = self._make_bias_spin(metric['unit'])
            truth_bias = self._make_bias_spin(metric['unit'])
            radar_bias.setToolTip(
                f'单位：{metric["unit"]}。仅在精对齐中应用。'
                '粗对齐差值定义为“雷达 - GPS”，校零时通常输入该平均差值的相反数。'
            )
            truth_bias.setToolTip(
                f'单位：{metric["unit"]}。仅在精对齐中应用到 GPS 真值。'
            )
            layout.addWidget(enabled, row + 1, 0)
            layout.addWidget(radar_combo, row + 1, 1)
            layout.addWidget(truth_combo, row + 1, 2)
            layout.addWidget(radar_bias, row + 1, 3)
            layout.addWidget(truth_bias, row + 1, 4)
            self.compare_mapping_widgets[metric['key']] = {
                'row': row, 'enabled': enabled, 'radar': radar_combo, 'truth': truth_combo,
                'radar_bias': radar_bias, 'truth_bias': truth_bias,
            }
            enabled.toggled.connect(self._invalidate_compare_result)
            enabled.toggled.connect(self._refresh_compare_additional_outlier_options)
            radar_bias.valueChanged.connect(self._invalidate_fine_compare_result)
            truth_bias.valueChanged.connect(self._invalidate_fine_compare_result)
            radar_combo.currentIndexChanged.connect(
                lambda _index, key=metric['key']: self._on_compare_mapping_changed(key)
            )
            truth_combo.currentIndexChanged.connect(
                lambda _index, key=metric['key']: self._on_compare_mapping_changed(key)
            )
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(2, 1)
        _compact_form_controls(layout)
        return group

    @staticmethod
    def _make_bias_spin(unit):
        spin = _CompactDoubleSpinBox()
        spin.setRange(-1e9, 1e9)
        # 3 位小数足够表达 mm / 0.001° / 1ms 级偏差；6 位会把 88px 的
        # 修正框撑到只能看到“0.00000”被裁一半。
        spin.setDecimals(3)
        spin.setSingleStep(0.1)
        # 单位不写进后缀：行首的「距离 (m)」已经标了单位，重复后缀会把
        # 88px 的窄框再挤掉每个数字的后半截。
        spin.setToolTip(f'单位：{unit}')
        spin.setMinimumWidth(88)
        spin.setMaximumWidth(88)
        return spin

    def _compare_rate_widgets(self):
        return (
            self.spin_cmp_radar_existing,
            self.spin_cmp_gps_existing,
            self.spin_cmp_radar_target,
            self.spin_cmp_gps_target,
        )

    def _compare_rate_unit(self):
        return self.combo_cmp_rate_unit.currentData() or 'ms'

    def _compare_rate_to_hz(self, spin):
        """Read a rate spinbox and return Hz, regardless of display unit."""
        value = float(spin.value())
        if value <= 0:
            raise ValueError('帧率必须大于 0')
        if self._compare_rate_unit() == 'ms':
            return 1000.0 / value
        return value

    def _on_rate_unit_changed(self):
        """Convert all rate spinboxes between ms and Hz display."""
        old_unit = getattr(self, '_cmp_rate_unit_prev', 'ms')
        new_unit = self._compare_rate_unit()
        if new_unit == old_unit:
            return
        suffix = ' ms' if new_unit == 'ms' else ' Hz'
        if new_unit == 'ms':
            range_args = (0.001, 1e9)
            decimals = 3
        else:
            range_args = (1e-6, 1e6)
            decimals = 6
        widgets = self._compare_rate_widgets()
        for spin in widgets:
            spin.blockSignals(True)
        try:
            for spin in widgets:
                current = float(spin.value())
                hz = (1000.0 / current) if old_unit == 'ms' else current
                spin.setRange(*range_args)
                spin.setDecimals(decimals)
                spin.setSuffix(suffix)
                spin.setMaximumWidth(150)
                spin.setValue(hz if new_unit == 'Hz' else 1000.0 / hz)
        finally:
            for spin in widgets:
                spin.blockSignals(False)
        self._cmp_rate_unit_prev = new_unit
        self._invalidate_compare_result()

    def _on_gps_time_source_changed(self):
        source = self.combo_cmp_gps_time_source.currentData() or 'column'
        column_mode = source == 'column'
        self.combo_cmp_truth_time.setEnabled(column_mode)
        self.combo_cmp_truth_time_unit.setEnabled(column_mode)
        self.spin_cmp_gps_existing.setEnabled(not column_mode)
        self._invalidate_compare_result()

    def _fill_bias_from_mean_error(self):
        """TR-01: 用平均差值一键填充雷达修正框。"""
        output = getattr(self, 'compare_last_output', None)
        if not output:
            return
        self._bias_fill_snapshot = {}
        ref_key = output.get('metrics_summary', {}).get('reference_metric', '')
        metric_results = output.get('metric_results', {})
        for key, widgets in self.compare_mapping_widgets.items():
            if not widgets['enabled'].isChecked():
                continue
            self._bias_fill_snapshot[key] = widgets['radar_bias'].value()
            mean_err = metric_results.get(key, {}).get('metrics', {}).get('mean_error', 0.0)
            widgets['radar_bias'].setValue(-float(mean_err))
        self.btn_cmp_undo_fill.setEnabled(True)
        if hasattr(self, 'status_label'):
            self.status_label.setText('已用平均差值填充雷达修正框')

    def _undo_bias_fill(self):
        """TR-01: 撤销填充。"""
        if not getattr(self, '_bias_fill_snapshot', None):
            return
        for key, value in self._bias_fill_snapshot.items():
            if key in self.compare_mapping_widgets:
                self.compare_mapping_widgets[key]['radar_bias'].setValue(value)
        self._bias_fill_snapshot = None
        self.btn_cmp_undo_fill.setEnabled(False)

    def _create_compare_result_tabs(self):
        # 布局重置 v2：10 个页签在 1280 宽的右栏（559px）里需要 908px，
        # 3 个视图被 QTabBar 藏进滚动箭头。右侧栏是窄栏，改用
        # ViewSwitcher：宽栏左侧列表、窄栏顶部下拉，10 项全部可达。
        self.tabs_cmp_results = ViewSwitcher()
        self.compare_figures = {}
        self.compare_canvases = {}
        for key, title in (
            ('raw', '原始数据'), ('range', '截取前后'),
            ('interpolation', 'GPS 时间插值'), ('coarse_difference', '粗对齐差值'),
            ('overview', '精对齐后对比'),
            ('error', '误差曲线'), ('distribution', '误差分布'),
            ('trajectory', '轨迹对比'), ('algorithms', '算法对比'),
        ):
            widget = QWidget()
            layout = QVBoxLayout(widget)
            layout.setContentsMargins(0, 0, 0, 0)
            figure = Figure(figsize=(11, 5.5), dpi=110, facecolor='white')
            canvas = FigureCanvas(figure)
            layout.addWidget(make_chart_toolbar(canvas, self))
            layout.addWidget(canvas, 1)
            self.compare_figures[key] = figure
            self.compare_canvases[key] = canvas
            self.tabs_cmp_results.addTab(widget, title)

        return self.tabs_cmp_results

    def _create_compare_stats_panel(self):
        """数据统计：从右侧绘图页签移出，落到左栏下半区（纵向两栏结构）。"""
        box = QGroupBox('数据统计')
        outer = QVBoxLayout(box)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(SPACING_PX['sp2'])

        self.table_cmp_metrics = QTableWidget(0, 10)
        self.table_cmp_metrics.setHorizontalHeaderLabels(
            ['维度', '点数', '均值', '标准差', 'MAE', 'RMSE', '最大误差', 'P95', '相关', 'R²']
        )
        self.table_cmp_metrics.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # 10 列等分 + 无横向滚动：字段名在 450px 栏宽下仍全部可见（长值省略）。
        metrics_header = self.table_cmp_metrics.horizontalHeader()
        metrics_header.setSectionResizeMode(QHeaderView.Stretch)
        metrics_header.setMinimumSectionSize(44)
        self.table_cmp_metrics.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.table_cmp_metrics, 3)

        self.txt_cmp_stats = QTextEdit()
        self.txt_cmp_stats.setReadOnly(True)
        self.txt_cmp_stats.setFont(make_font('fs12', mono=True))
        self.txt_cmp_stats.setText('加载雷达数据与真值数据，配置字段映射后运行复核。')
        self.txt_cmp_stats.setMaximumHeight(96)
        outer.addWidget(self.txt_cmp_stats, 1)
        return box

    # ---------- Data loading ----------





























    # ---------- Analysis ----------























    # ---------- Preview and export ----------
