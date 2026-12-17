#!/usr/bin/env python3
"""数据可视化处理面板。

工作流（合并「挂飞试验数据处理」项目的处理风格）：

    数据源 → 版本树 → 预处理（截取/筛选/清理/保留变量）→ 变量入库 → 图组

每一处预处理都会基于当前版本生成新的子版本，原始数据与历史分支保留在
``<数据目录>/image`` 下，可随时回选任意版本继续处理。绘图按「图组」组织：
一个图组是一张 Figure，可叠加多条曲线或按子图拆分，支持独立样式与导出。
"""

import os
import threading
from pathlib import Path

import numpy as np
import pandas as pd
from PyQt5.QtCore import QObject, QSize, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import QAbstractTableModel, QModelIndex

from .app_config import (
    DEFAULT_MARKER_SIZE,
    DEFAULT_STYLE_LABEL,
    DRAW_MODE_LABELS,
    DRAW_MODE_LINE,
    DRAW_MODE_ORDER,
    STYLE_PROFILE_LABELS,
)
from .background_tasks import (
    ensure_task_can_start,
    register_background_task,
    task_result_is_current,
)
from .data_loader import DataLoader
from .error_ui import handle_ui_exception
from .errors import ExportError, safe_exception_message
from .figure_window import FigureWindowManager, save_figure_png_pdf
from .logger import get_logger
from .models import DatasetRecord, PlotDataItem, PlotViewRecord
from .plotting import (
    ASPECT_PRESETS,
    DEFAULT_FIG_PRESET,
    EXPORT_WIDTH_PRESETS_CM,
    FIG_SIZE_PRESETS,
    MatplotlibCanvas,
    PLOT_LINKER,
    apply_figure_size,
    compact_series_label,
    default_export_basename,
    export_figure,
    finish_axis_style,
    mark_empty,
    plot_values,
    scaled_size_for_width,
    style_profile,
)
from .ui_layout import (
    ResponsiveSplitMixin,
    bounded_scroll,
    flow_row,
    set_elided_text,
)
from .ui_theme import SPACING_PX, TOKENS, make_font, set_button_icon, set_variant
from .viz_range_dialog import RangeSelectDialog
from .viz_versions import VersionError, VersionStore
from .viz_version_tasks import is_heavy_frame, start_version_task

logger = get_logger('visualization_panel')

EMPTY_CANVAS_HINT = '暂无数据 · 从左侧勾选变量并加入图组'


def _load_dataset_payload(filepath):
    """加载一个数据文件，并恢复/建立它的版本记录。"""
    col_file = DataLoader.auto_find_column_file(filepath)
    if col_file and os.path.isfile(col_file):
        col_names = DataLoader.load_column_names(col_file)
    else:
        col_names = None
        col_file = ''
    dataframe = DataLoader.load_data(filepath, col_names, validate_limits=False)

    version_store = None
    version_warning = ''
    try:
        version_store = VersionStore.open(filepath, dataframe, col_file)
        version_warning = version_store.warning
    except Exception as exc:
        # 版本记录损坏不应阻断数据加载：退化为内存版本，告警由面板提示。
        version_warning = f'版本记录不可用：{safe_exception_message(exc)}'
        logger.warning('版本记录初始化失败：%s', version_warning)

    return {
        'filepath': filepath,
        'label': os.path.basename(filepath),
        'col_file': col_file,
        'dataframe': dataframe,
        'version_store': version_store,
        'version_warning': version_warning,
    }


class SeriesTableModel(QAbstractTableModel):
    """只读表格模型：按列持有 numpy 数组，百万行也只在可见单元格取数。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._columns = []  # list[tuple[str, np.ndarray]]
        self._row_count = 0

    def set_series(self, columns):
        """columns: [(表头, 一维数据), ...]"""
        self.beginResetModel()
        self._columns = list(columns)
        self._row_count = max(
            (len(values) for _head, values in self._columns), default=0
        )
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._row_count

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid() or not self._columns:
            return 0
        return len(self._columns) + 1

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        if index.column() == 0:
            return index.row() + 1
        values = self._columns[index.column() - 1][1]
        row = index.row()
        if row >= len(values):
            return None
        value = values[row]
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError):
            pass
        return f'{value:.6g}' if isinstance(value, float) else str(value)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return '序号' if section == 0 else self._columns[section - 1][0]
        return str(section + 1)


class DatasetLoadWorker(QObject):
    """Parse selected data files outside the Qt UI thread."""

    succeeded = pyqtSignal(dict)
    failed = pyqtSignal(object)
    cancelled = pyqtSignal(str)
    progress = pyqtSignal(int, str)

    def __init__(self, filepaths):
        super().__init__()
        self.filepaths = list(filepaths)
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def run(self):
        results = []
        try:
            total = max(1, len(self.filepaths))
            for index, filepath in enumerate(self.filepaths):
                if self._cancel_event.is_set():
                    raise RuntimeError('数据文件加载已取消')
                self.progress.emit(
                    int(index * 100 / total),
                    f'正在加载 {os.path.basename(filepath)}',
                )
                results.append(_load_dataset_payload(filepath))
            self.progress.emit(100, '数据文件加载完成')
            self.succeeded.emit({'results': results})
        except Exception as exc:
            if self._cancel_event.is_set():
                self.cancelled.emit('数据文件加载已取消')
            else:
                self.failed.emit(exc)


class FigureExportWorker(QObject):
    """Encode prepared Matplotlib figure(s) outside the Qt UI thread."""

    succeeded = pyqtSignal(str)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal(str)
    progress = pyqtSignal(int, str)

    def __init__(self, figure, filepaths, dpi=600, profile='paper_compact'):
        super().__init__()
        self.figure = figure
        if isinstance(filepaths, (str, os.PathLike)):
            filepaths = [os.fspath(filepaths)]
        self.filepaths = [os.fspath(path) for path in filepaths]
        self.dpi = dpi
        self.profile = profile
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def run(self):
        try:
            total = max(1, len(self.filepaths))
            for index, filepath in enumerate(self.filepaths):
                if self._cancel_event.is_set():
                    raise RuntimeError('高清图导出已取消')
                self.progress.emit(
                    int(index * 100 / total),
                    f'正在编码 {os.path.basename(filepath)}',
                )
                export_figure(
                    self.figure,
                    filepath,
                    dpi=self.dpi,
                    profile=self.profile,
                )
            if self._cancel_event.is_set():
                raise RuntimeError('高清图导出已取消')
            self.progress.emit(100, '高清图导出完成')
            self.succeeded.emit(self.filepaths[-1])
        except Exception as exc:
            if self._cancel_event.is_set():
                self.cancelled.emit('高清图导出已取消')
            else:
                self.failed.emit(safe_exception_message(exc))


class _StatsBox(QTextEdit):
    """统计/空态文本框：高度随内容收缩（空态不占 150px 灰块），上限 150。

    高度缓存 + ``documentSizeChanged`` 更新；**禁止在 sizeHint 里算
    documentSize**——会触发文档重排并递归回布局（实测 show() 时踩堆）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hint_h = 36
        self.document().documentLayout().documentSizeChanged.connect(
            self._on_doc_size
        )

    def _on_doc_size(self, size):
        height = max(36, min(150, int(size.height()) + 12))
        if height != self._hint_h:
            self._hint_h = height
            self.updateGeometry()

    def setPlainText(self, text):
        super().setPlainText(text)
        self.updateGeometry()

    def setText(self, text):
        super().setText(text)
        self.updateGeometry()

    def sizeHint(self):
        return QSize(220, self._hint_h)

    def minimumSizeHint(self):
        return QSize(120, 36)


class VisualizationPanel(QWidget, ResponsiveSplitMixin):
    """数据可视化处理面板（独立 QWidget）。"""

    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window

        # ---- 数据集与版本 ----
        self.datasets = {}
        self.active_dataset_id = None
        self._dataset_counter = 0
        self.current_df = None
        self.col_names = []
        self.data_filepath = ''
        self.col_filepath = ''
        self._version_items = {}
        self._dataset_load_thread = None
        self._dataset_load_worker = None
        self._export_thread = None
        self._export_worker = None
        self._export_paths = []
        self._export_view = None
        self._export_restore_figsize = None
        self._load_task_name = ''
        self._load_task_version = 0
        self._export_task_name = ''
        self._export_task_version = 0
        self._version_busy = False
        self._version_task_thread = None
        self._version_task_worker = None
        self._version_task_name = ''
        self._version_task_version = 0

        # ---- 绘图项与图组 ----
        self.plot_items = []
        self._color_counter = 0
        self._current_plot_item_indices = []
        self.plot_views = {}
        self._plot_view_counter = 0
        self._plot_tab_order = []
        self.current_view_id = None
        self.figure_windows = FigureWindowManager()
        self.truth_panel = None
        self._truth_placeholder = None
        self._truth_results_placeholder = None
        self._pre_truth_stack_index = 0

        self._init_ui()
        PLOT_LINKER.clear()
        self._update_action_states()
        logger.info('可视化处理面板已创建（版本化工作流）')

    # ==================== 界面构建 ====================

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING_PX['sp5'], SPACING_PX['sp4'],
                                  SPACING_PX['sp5'], SPACING_PX['sp5'])
        layout.setSpacing(SPACING_PX['sp4'])

        layout.addWidget(self._create_top_controls())
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._create_left_panel())
        splitter.addWidget(self._create_right_panel())
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 5)
        self._splitter = splitter
        layout.addWidget(splitter, 1)
        self._relax_minimum_widths()

    # ---------- 真值功能区（左栏「真值」页 + 右侧「真值结果」视图）----------

    def _on_left_tab_changed(self, index):
        """左栏页切换：真值页接管右侧视图，其余页恢复图组视图。"""
        if index == getattr(self, 'TRUTH_TAB_INDEX', 3):
            self._ensure_truth_panel()
            if not self.truth_panel.manual_radar:
                self.truth_panel.sync_shared_radar()
            self._enter_truth_view()
        else:
            self._leave_truth_view()

    def _ensure_truth_panel(self):
        """首次进入「真值」页时构建功能区（内含 9 张结果 Figure）。"""
        if self.truth_panel is not None:
            return
        from .truth_review_panel import TruthReviewPanel

        self.truth_panel = TruthReviewPanel(
            self.main_window,
            shared_provider=self.shared_radar_snapshot,
            parent=self,
        )
        controls = self.truth_panel.controls_page()
        if self._truth_placeholder is not None:
            self._truth_page_layout.removeWidget(self._truth_placeholder)
            self._truth_placeholder.deleteLater()
            self._truth_placeholder = None
        self._truth_page_layout.addWidget(controls, 1)

        results = self.truth_panel.results_page()
        if self._truth_results_placeholder is not None:
            self._truth_results_layout.removeWidget(
                self._truth_results_placeholder
            )
            self._truth_results_placeholder.deleteLater()
            self._truth_results_placeholder = None
        self._truth_results_layout.addWidget(results, 1)
        logger.info('真值复核功能区已初始化（共用数据绘图数据源）')

    def _set_display_mode_index(self, index):
        """同步「显示」下拉与右侧堆栈（屏蔽信号避免回环）。"""
        if hasattr(self, 'combo_display_mode'):
            self.combo_display_mode.blockSignals(True)
            if 0 <= index < self.combo_display_mode.count():
                self.combo_display_mode.setCurrentIndex(index)
            self.combo_display_mode.blockSignals(False)
        self.display_stack.setCurrentIndex(index)

    def _enter_truth_view(self):
        current = self.display_stack.currentIndex()
        if current != 2:
            self._pre_truth_stack_index = current
        self._set_display_mode_index(2)
        # 真值模式下隐藏图组专属控件，让右侧成为完整的复核工作台
        self._plot_action_group.setVisible(False)
        self.txt_stats.setVisible(False)

    def _leave_truth_view(self):
        if self.display_stack.currentIndex() == 2:
            self._set_display_mode_index(
                getattr(self, '_pre_truth_stack_index', 0)
            )
        self._plot_action_group.setVisible(True)
        self.txt_stats.setVisible(self.chk_show_stats.isChecked())

    def _responsive_splits(self):
        return [(self._splitter, dict(weights=[3, 5], mins=[344, 480]))]

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_responsive_split()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_split()

    def _relax_minimum_widths(self):
        """把控件最小尺寸压到上限以下，窗口缩小时布局可压缩而不是整窗被撑大。"""
        from PyQt5.QtWidgets import (
            QAbstractButton,
            QAbstractItemView,
            QAbstractSpinBox,
            QComboBox,
            QLineEdit,
            QTextEdit,
        )

        width_caps = (
            (QAbstractButton, 84),
            (QComboBox, 96),
            (QAbstractSpinBox, 72),
            (QLineEdit, 80),
        )
        for widget_class, cap in width_caps:
            for widget in self.findChildren(widget_class):
                if widget.minimumSizeHint().width() > cap:
                    widget.setMinimumWidth(cap)
        for widget_class in (QAbstractItemView, QTextEdit):
            for widget in self.findChildren(widget_class):
                if widget.minimumSizeHint().height() > 80:
                    widget.setMinimumHeight(80)

    def _create_top_controls(self):
        """顶栏只保留数据入口与当前文件，绘图动作全部贴近画布。"""
        group = QGroupBox('数据')
        group.setProperty('dense', 'true')
        row = QHBoxLayout(group)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACING_PX['sp4'])

        self.btn_load = QPushButton('打开数据')
        self.btn_load.setToolTip(
            '打开一个或多个数据文件（TXT/CSV/DAT/LOG/XLSX/XLS，可多选）'
        )
        self.btn_load.clicked.connect(self.load_data_file)
        set_button_icon(self.btn_load, 'open')
        set_variant(self.btn_load, 'primary')
        row.addWidget(self.btn_load)

        self.btn_load_col = QPushButton('列名文件')
        self.btn_load_col.setToolTip('为当前数据集单独加载列名文件')
        self.btn_load_col.clicked.connect(self.load_column_file)
        set_button_icon(self.btn_load_col, 'file')
        row.addWidget(self.btn_load_col)

        self.lbl_data_file = QLabel('未加载数据')
        self.lbl_data_file.setObjectName('textMuted')
        self.lbl_data_file.setMinimumWidth(0)
        self.lbl_data_file.setSizePolicy(
            QSizePolicy.Ignored, QSizePolicy.Preferred
        )
        self.lbl_data_file.setToolTip('当前数据集文件')
        row.addWidget(self.lbl_data_file, 1)

        self.btn_export = QPushButton('导出当前图')
        self.btn_export.setToolTip('导出当前图组为高清图片（PNG/PDF/SVG/TIFF）')
        self.btn_export.clicked.connect(self.export_current_plot)
        set_button_icon(self.btn_export, 'save')
        set_variant(self.btn_export, 'secondary')
        self.btn_export.setProperty('compact', 'true')
        row.addWidget(self.btn_export)

        self.btn_reset = QPushButton('重置视图')
        self.btn_reset.clicked.connect(self.reset_view)
        set_button_icon(self.btn_reset, 'reload')
        self.btn_reset.setProperty('compact', 'true')
        row.addWidget(self.btn_reset)
        return group

    @staticmethod
    def _dense_group(title):
        """组框：QSS 里 dense 变体收窄内边距，把宽度让给控件。"""
        box = QGroupBox(title)
        box.setProperty('dense', 'true')
        return box

    @staticmethod
    def _form_label(text):
        label = QLabel(text)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        return label

    @staticmethod
    def _inline_field(text, widget):
        """把「标签 + 控件」压成可随流式布局换行的一个小单元。"""
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACING_PX['sp2'])
        label = QLabel(text)
        label.setObjectName('textMuted')
        row.addWidget(label, 0)
        row.addWidget(widget, 0)
        return container

    def _create_left_panel(self):
        """左栏按工作流拆成「数据 / 预处理 / 变量」三页，避免一长列滚动。"""

        # ===== 数据源 =====
        source_group = self._dense_group('数据源')
        source_layout = QVBoxLayout(source_group)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.setSpacing(SPACING_PX['sp2'])

        self.list_datasets = QListWidget()
        self.list_datasets.setMinimumHeight(64)
        self.list_datasets.setMaximumHeight(96)
        self._DATASET_PLACEHOLDER = '暂无数据集，请先打开数据'
        self._show_dataset_placeholder()
        self.list_datasets.currentRowChanged.connect(self.on_dataset_selected)
        source_layout.addWidget(self.list_datasets, 1)

        self.btn_reload_active = QPushButton('重载')
        self.btn_reload_active.setToolTip('重新从磁盘读取当前数据文件与版本记录')
        self.btn_reload_active.clicked.connect(self.reload_active_dataset)
        set_button_icon(self.btn_reload_active, 'reload')

        self.btn_remove_dataset = QPushButton('移除')
        self.btn_remove_dataset.setToolTip('从列表移除当前数据集（不删除磁盘文件）')
        self.btn_remove_dataset.clicked.connect(self.remove_active_dataset)
        set_button_icon(self.btn_remove_dataset, 'delete')
        set_variant(self.btn_remove_dataset, 'danger')

        self.btn_clear_datasets = QPushButton('清空')
        self.btn_clear_datasets.setToolTip('清空列表中的所有数据集（不删除磁盘文件）')
        self.btn_clear_datasets.clicked.connect(self.clear_all_datasets)
        set_button_icon(self.btn_clear_datasets, 'delete')
        set_variant(self.btn_clear_datasets, 'danger')

        source_layout.addWidget(
            flow_row(
                [self.btn_reload_active, self.btn_remove_dataset,
                 self.btn_clear_datasets]
            )
        )
        self.lbl_total_rows = QLabel('共 0 行')
        self.lbl_total_rows.setObjectName('textMuted')
        self.lbl_total_rows.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        source_layout.addWidget(self.lbl_total_rows)
        # ===== 数据版本 =====
        version_group = self._dense_group('数据版本')
        version_layout = QVBoxLayout(version_group)
        version_layout.setContentsMargins(0, 0, 0, 0)
        version_layout.setSpacing(SPACING_PX['sp2'])

        self.tree_versions = QTreeWidget()
        self.tree_versions.setHeaderHidden(True)
        self.tree_versions.setIndentation(14)
        self.tree_versions.setMinimumHeight(104)
        self.tree_versions.setMaximumHeight(140)
        self.tree_versions.setToolTip('每次处理都会生成子版本；选中即可切换当前版本')
        self.tree_versions.currentItemChanged.connect(self.on_version_selected)
        version_layout.addWidget(self.tree_versions)

        self.lbl_version_detail = QLabel('加载数据后显示版本记录')
        self.lbl_version_detail.setObjectName('textMuted')
        self.lbl_version_detail.setWordWrap(True)
        self.lbl_version_detail.setMinimumHeight(34)
        version_layout.addWidget(self.lbl_version_detail)

        self.btn_delete_version = QPushButton('删除版本')
        self.btn_delete_version.setToolTip('仅可删除没有子版本的叶子版本')
        self.btn_delete_version.clicked.connect(self.delete_current_version)
        set_button_icon(self.btn_delete_version, 'delete')
        set_variant(self.btn_delete_version, 'danger')

        self.btn_go_parent = QPushButton('上一版本')
        self.btn_go_parent.setToolTip('回到当前版本的父版本（相当于撤销本次处理）')
        self.btn_go_parent.clicked.connect(self.go_parent_version)
        set_button_icon(self.btn_go_parent, 'back')

        self.btn_go_root = QPushButton('原始版本')
        self.btn_go_root.setToolTip('回到该数据文件的第一个原始版本')
        self.btn_go_root.clicked.connect(self.go_root_version)
        set_button_icon(self.btn_go_root, 'home')

        version_layout.addWidget(
            flow_row(
                [self.btn_go_parent, self.btn_go_root, self.btn_delete_version]
            )
        )
        # ===== 预处理 =====
        # 「按行截取」与「按数值过滤」是两项独立功能：可只做一项，也可
        # 先后都做（后一步自动基于前一步的新版本），或用组合按钮一键执行。
        prep_group = self._dense_group('预处理')
        prep_layout = QVBoxLayout(prep_group)
        prep_layout.setContentsMargins(0, 0, 0, 0)
        prep_layout.setSpacing(SPACING_PX['sp2'])

        self.lbl_prep_version = QLabel('当前版本：—')
        self.lbl_prep_version.setObjectName('textMuted')
        self.lbl_prep_version.setWordWrap(True)
        prep_layout.addWidget(self.lbl_prep_version)

        prep_hint = QLabel(
            '两项可单独执行，也可都执行（后一步基于前一步的新版本）；'
            '「先截取再筛选」一键执行两步，原数据不会被覆盖。'
        )
        prep_hint.setObjectName('textMuted')
        prep_hint.setWordWrap(True)
        prep_layout.addWidget(prep_hint)

        # ---- ① 按行截取 ----
        range_group = self._dense_group('① 按行截取')
        range_layout = QVBoxLayout(range_group)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(SPACING_PX['sp2'])

        range_grid = QGridLayout()
        range_grid.setContentsMargins(0, 0, 0, 0)
        range_grid.setHorizontalSpacing(SPACING_PX['sp3'])
        range_grid.setVerticalSpacing(SPACING_PX['sp2'])

        self.combo_range_col = QComboBox()
        self.combo_range_col.setToolTip('用于图上拖选范围/截取的曲线列')
        range_grid.addWidget(self._form_label('曲线列'), 0, 0)
        range_grid.addWidget(self.combo_range_col, 0, 1, 1, 3)

        self.spin_start = QSpinBox()
        self.spin_start.setRange(1, 1)
        self.spin_start.setValue(1)
        self.spin_start.valueChanged.connect(self.on_range_changed)

        self.spin_end = QSpinBox()
        self.spin_end.setRange(1, 1)
        self.spin_end.setValue(1)
        self.spin_end.valueChanged.connect(self.on_range_changed)

        range_grid.addWidget(self._form_label('起始行'), 1, 0)
        range_grid.addWidget(self.spin_start, 1, 1)
        range_grid.addWidget(self._form_label('结束行'), 1, 2)
        range_grid.addWidget(self.spin_end, 1, 3)
        range_grid.setColumnStretch(1, 1)
        range_grid.setColumnStretch(3, 1)
        range_layout.addLayout(range_grid)

        self.btn_pick_range = QPushButton('图上拖选')
        self.btn_pick_range.setToolTip('在当前版本曲线上拖动选取起止行号')
        self.btn_pick_range.clicked.connect(self.pick_range_on_plot)
        set_button_icon(self.btn_pick_range, 'filter')

        self.btn_slice = QPushButton('截取为新版本')
        self.btn_slice.setToolTip('按上面的起止行生成子版本')
        self.btn_slice.clicked.connect(self.slice_current_version)
        set_button_icon(self.btn_slice, 'save')
        set_variant(self.btn_slice, 'secondary')

        range_layout.addWidget(
            flow_row([self.btn_pick_range, self.btn_slice])
        )
        prep_layout.addWidget(range_group)

        # ---- ② 按数值过滤 ----
        filter_group = self._dense_group('② 按数值过滤')
        filter_layout = QVBoxLayout(filter_group)
        filter_layout.setContentsMargins(0, 0, 0, 0)
        filter_layout.setSpacing(SPACING_PX['sp2'])

        filter_grid = QGridLayout()
        filter_grid.setContentsMargins(0, 0, 0, 0)
        filter_grid.setHorizontalSpacing(SPACING_PX['sp3'])
        filter_grid.setVerticalSpacing(SPACING_PX['sp2'])

        self.combo_filter_col = QComboBox()
        self.combo_filter_col.setToolTip('按该列的数值范围筛选数据行')
        filter_grid.addWidget(self._form_label('过滤列'), 0, 0)
        filter_grid.addWidget(self.combo_filter_col, 0, 1, 1, 3)

        self.edit_filter_min = QLineEdit()
        self.edit_filter_min.setPlaceholderText('不限制')
        self.edit_filter_max = QLineEdit()
        self.edit_filter_max.setPlaceholderText('不限制')
        filter_grid.addWidget(self._form_label('最小值'), 1, 0)
        filter_grid.addWidget(self.edit_filter_min, 1, 1)
        filter_grid.addWidget(self._form_label('最大值'), 1, 2)
        filter_grid.addWidget(self.edit_filter_max, 1, 3)
        filter_grid.setColumnStretch(1, 1)
        filter_grid.setColumnStretch(3, 1)
        filter_layout.addLayout(filter_grid)

        self.btn_filter = QPushButton('筛选为新版本')
        self.btn_filter.setToolTip('按过滤列与数值区间生成子版本')
        self.btn_filter.clicked.connect(self.filter_current_version)
        set_button_icon(self.btn_filter, 'apply')
        set_variant(self.btn_filter, 'secondary')
        filter_layout.addWidget(flow_row([self.btn_filter]))
        prep_layout.addWidget(filter_group)

        # ---- 清理 + 组合执行 ----
        self.btn_clean = QPushButton('移除无效行')
        self.btn_clean.setToolTip(
            '移除含 NaN 或无穷值的采样行并生成子版本'
        )
        self.btn_clean.clicked.connect(self.clean_invalid_rows)
        set_button_icon(self.btn_clean, 'clear')

        self.btn_slice_then_filter = QPushButton('先截取再筛选')
        self.btn_slice_then_filter.setToolTip(
            '两项都执行：先按行截取生成一个子版本，再在其上按数值过滤生成'
            '第二个子版本（可逐步回退）；任一步无效则不做任何修改'
        )
        self.btn_slice_then_filter.clicked.connect(self.slice_then_filter)
        set_button_icon(self.btn_slice_then_filter, 'play')
        set_variant(self.btn_slice_then_filter, 'secondary')

        prep_layout.addWidget(
            flow_row(
                [
                    self._inline_field('数据清理', self.btn_clean),
                    self.btn_slice_then_filter,
                ]
            )
        )
        # ===== 变量与当前图组 =====
        variable_group = self._dense_group('变量与当前图组')
        variable_layout = QVBoxLayout(variable_group)
        variable_layout.setContentsMargins(0, 0, 0, 0)
        variable_layout.setSpacing(SPACING_PX['sp2'])

        self.btn_select_all = QPushButton('全选')
        self.btn_select_all.clicked.connect(self.select_all_columns)
        set_button_icon(self.btn_select_all, 'apply')
        set_variant(self.btn_select_all, 'ghost')

        self.btn_deselect_all = QPushButton('全不选')
        self.btn_deselect_all.clicked.connect(self.deselect_all_columns)
        set_button_icon(self.btn_deselect_all, 'clear')
        set_variant(self.btn_deselect_all, 'ghost')

        self.btn_add_to_plot = QPushButton('加入图组')
        self.btn_add_to_plot.setToolTip('把勾选或选中的参数加入当前图组')
        self.btn_add_to_plot.clicked.connect(self.add_selected_to_plot)
        set_button_icon(self.btn_add_to_plot, 'play')
        set_variant(self.btn_add_to_plot, 'secondary')

        self.btn_keep_columns = QPushButton('只保留勾选')
        self.btn_keep_columns.setToolTip(
            '按当前勾选的变量生成新版本（未勾选的列会被移除，可回退）'
        )
        self.btn_keep_columns.clicked.connect(self.keep_checked_columns)
        set_button_icon(self.btn_keep_columns, 'config')

        variable_layout.addWidget(
            flow_row(
                [self.btn_select_all, self.btn_deselect_all,
                 self.btn_add_to_plot, self.btn_keep_columns]
            )
        )

        self.list_columns = QListWidget()
        self.list_columns.setSelectionMode(QAbstractItemView.MultiSelection)
        self.list_columns.setMinimumHeight(120)
        if hasattr(self.list_columns, 'setPlaceholderText'):
            self.list_columns.setPlaceholderText('加载数据后显示可绘制的参数')
        variable_layout.addWidget(self.list_columns, 1)

        self.lbl_plot_target = QLabel('当前图组：图1 · 0 条曲线')
        self.lbl_plot_target.setObjectName('textMuted')
        self.lbl_plot_target.setWordWrap(True)
        self.lbl_plot_target.setToolTip('新加入的变量会绑定到当前页签图组')
        variable_layout.addWidget(self.lbl_plot_target)

        self.list_plot_items = QListWidget()
        self.list_plot_items.setMinimumHeight(96)
        self.list_plot_items.setSelectionMode(
            QAbstractItemView.ExtendedSelection
        )
        if hasattr(self.list_plot_items, 'setPlaceholderText'):
            self.list_plot_items.setPlaceholderText('当前图组还没有曲线')
        variable_layout.addWidget(self.list_plot_items, 1)

        # 曲线绘制方式：折线 / 散点 / 折线+散点。选中曲线时立即应用到
        # 所有选中项并重绘；未选中时作为之后新加入曲线的默认值。
        self.combo_draw_mode = QComboBox()
        for mode in DRAW_MODE_ORDER:
            self.combo_draw_mode.addItem(DRAW_MODE_LABELS[mode], mode)
        self.combo_draw_mode.setToolTip(
            '折线：连续曲线（默认）；散点：仅显示数据点；'
            '折线+散点：曲线并显示数据点。'
            '选中曲线后修改会立即应用并重绘，未选中时作为新曲线的默认方式'
        )

        self.spin_marker_size = QDoubleSpinBox()
        self.spin_marker_size.setRange(0.5, 30.0)
        self.spin_marker_size.setDecimals(1)
        self.spin_marker_size.setSingleStep(0.5)
        self.spin_marker_size.setKeyboardTracking(False)
        self.spin_marker_size.setValue(DEFAULT_MARKER_SIZE)
        self.spin_marker_size.setToolTip(
            '散点 / 折线+散点的数据点大小（pt）；选中曲线后修改立即生效'
        )

        # 横坐标：默认按数据序列序号（1..N）；可选当前数据版本的任意一列
        # （例如以「距离」为横坐标，绘制「功率随距离变化」）。
        self.combo_x_column = QComboBox()
        self.combo_x_column.addItem('数据序列', '')
        self.combo_x_column.setToolTip(
            '横坐标：默认「数据序列」（样点序号 1..N）；'
            '可选择数据列作为横坐标（如距离、功率）。'
            '选中曲线后修改立即应用并重绘，未选中时作为新曲线的默认横坐标'
        )

        self.combo_draw_mode.currentIndexChanged.connect(
            self._on_draw_style_changed
        )
        self.spin_marker_size.valueChanged.connect(
            self._on_draw_style_changed
        )
        self.combo_x_column.currentIndexChanged.connect(
            self._on_x_axis_changed
        )
        self.list_plot_items.itemSelectionChanged.connect(
            self._on_plot_selection_changed
        )
        variable_layout.addWidget(
            flow_row(
                [
                    self._inline_field('绘制方式', self.combo_draw_mode),
                    self._inline_field('点大小', self.spin_marker_size),
                    self._inline_field('横坐标', self.combo_x_column),
                ]
            )
        )

        self.btn_remove_selected = QPushButton('移除选中')
        self.btn_remove_selected.clicked.connect(self.remove_selected_plot_item)
        set_button_icon(self.btn_remove_selected, 'delete')
        set_variant(self.btn_remove_selected, 'danger')

        self.btn_clear_all_plots = QPushButton('清空曲线')
        self.btn_clear_all_plots.clicked.connect(self.clear_all_plot_items)
        set_button_icon(self.btn_clear_all_plots, 'clear')
        set_variant(self.btn_clear_all_plots, 'danger')

        variable_layout.addWidget(
            flow_row([self.btn_remove_selected, self.btn_clear_all_plots])
        )
        # 兼容旧属性名（历史文档/外部脚本仍可能引用）
        self.btn_clear_overlay = self.btn_clear_all_plots

        data_page = QWidget()
        data_layout = QVBoxLayout(data_page)
        data_layout.setContentsMargins(
            SPACING_PX['sp4'], SPACING_PX['sp4'],
            SPACING_PX['sp4'], SPACING_PX['sp4'],
        )
        data_layout.setSpacing(SPACING_PX['sp4'])
        data_layout.addWidget(source_group)
        data_layout.addWidget(version_group, 1)
        data_layout.addStretch(0)

        prep_page = QWidget()
        prep_layout = QVBoxLayout(prep_page)
        prep_layout.setContentsMargins(
            SPACING_PX['sp4'], SPACING_PX['sp4'],
            SPACING_PX['sp4'], SPACING_PX['sp4'],
        )
        prep_layout.setSpacing(SPACING_PX['sp4'])
        prep_layout.addWidget(prep_group)
        prep_layout.addStretch(1)

        variable_page = QWidget()
        variable_page_layout = QVBoxLayout(variable_page)
        variable_page_layout.setContentsMargins(
            SPACING_PX['sp4'], SPACING_PX['sp4'],
            SPACING_PX['sp4'], SPACING_PX['sp4'],
        )
        variable_page_layout.setSpacing(SPACING_PX['sp4'])
        variable_page_layout.addWidget(variable_group, 1)
        # 「绘图」页 = 变量/曲线管理 + 视图设置（合并页，减少页签切换）
        variable_page_layout.addWidget(self._create_view_settings_group())

        self.left_tabs = QTabWidget()
        self.left_tabs.setTabBarAutoHide(False)
        self.left_tabs.addTab(
            bounded_scroll(data_page, horizontal_policy=Qt.ScrollBarAlwaysOff),
            '数据',
        )
        self.left_tabs.addTab(
            bounded_scroll(prep_page, horizontal_policy=Qt.ScrollBarAlwaysOff),
            '预处理',
        )
        self.left_tabs.addTab(
            bounded_scroll(
                variable_page, horizontal_policy=Qt.ScrollBarAlwaysOff
            ),
            '绘图',
        )
        # 「真值」页：附加功能区，首次进入才构建（内含 9 张结果 Figure）
        truth_page = QWidget()
        self._truth_page_layout = QVBoxLayout(truth_page)
        self._truth_page_layout.setContentsMargins(0, 0, 0, 0)
        self._truth_page_layout.setSpacing(0)
        self._truth_placeholder = QLabel('首次进入时初始化真值复核功能区…')
        self._truth_placeholder.setObjectName('textMuted')
        self._truth_placeholder.setAlignment(Qt.AlignCenter)
        self._truth_page_layout.addWidget(self._truth_placeholder, 1)
        self.left_tabs.addTab(truth_page, '真值')
        self.TRUTH_TAB_INDEX = 3
        self.left_tabs.setTabToolTip(0, '数据源与数据版本树')
        self.left_tabs.setTabToolTip(1, '截取 / 筛选 / 清理 / 保留变量')
        self.left_tabs.setTabToolTip(2, '勾选变量、管理曲线与视图设置')
        self.left_tabs.setTabToolTip(3, 'GPS 真值复核（附加功能区，共用当前数据版本）')
        self.left_tabs.currentChanged.connect(self._on_left_tab_changed)
        return self.left_tabs

    def _create_right_panel(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING_PX['sp2'])

        # ---- 绘图操作条 ----
        action_group = self._dense_group('图组操作')
        action_layout = QVBoxLayout(action_group)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(SPACING_PX['sp2'])

        self.btn_new_plot = QPushButton('新建图组')
        self.btn_new_plot.clicked.connect(self.create_new_plot_view)
        set_button_icon(self.btn_new_plot, 'file')

        self.btn_remove_plot = QPushButton('删除图组')
        self.btn_remove_plot.setToolTip('删除当前图组及其中的曲线')
        self.btn_remove_plot.clicked.connect(self.remove_current_plot_view)
        set_button_icon(self.btn_remove_plot, 'delete')
        set_variant(self.btn_remove_plot, 'danger')

        self.btn_plot = QPushButton('绘制')
        self.btn_plot.setToolTip('按当前图组的曲线重新绘制')
        self.btn_plot.clicked.connect(self.show_current_figure)
        set_button_icon(self.btn_plot, 'play')
        set_variant(self.btn_plot, 'primary')

        self.btn_overlay = QPushButton('叠加绘制')
        self.btn_overlay.setToolTip('重绘并保留当前缩放范围，便于叠加对比')
        self.btn_overlay.clicked.connect(
            lambda: self.show_current_figure(overlay=True)
        )
        set_button_icon(self.btn_overlay, 'refresh')
        set_variant(self.btn_overlay, 'secondary')

        self.btn_save_figure = QPushButton('保存 PNG+PDF')
        self.btn_save_figure.setToolTip(
            '把当前图组按「论文·紧凑」样式保存到数据目录 image/'
            '（600 dpi PNG + PDF）'
        )
        self.btn_save_figure.clicked.connect(self.save_current_figure)
        set_button_icon(self.btn_save_figure, 'save')
        set_variant(self.btn_save_figure, 'secondary')

        action_layout.addWidget(
            flow_row(
                [self.btn_new_plot, self.btn_remove_plot,
                 self.btn_plot, self.btn_overlay,
                 self.btn_save_figure]
            )
        )
        layout.addWidget(action_group)

        # 图组操作条在「真值」页隐藏，聚焦复核区
        self._plot_action_group = action_group
        return self._create_right_tail(widget, layout)

    def _create_view_settings_group(self):
        """视图设置组（并入左栏「绘图」页）：显示/样式/尺寸/子图/联动。"""
        settings_group = self._dense_group('视图设置')
        settings_layout = QVBoxLayout(settings_group)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(SPACING_PX['sp2'])

        self.combo_display_mode = QComboBox()
        self.combo_display_mode.addItems(['图组', '数据表', '真值结果'])
        self.combo_display_mode.setToolTip(
            '在图组列表、数据表与真值结果之间切换'
        )
        self.combo_display_mode.currentIndexChanged.connect(
            self.on_display_mode_changed
        )

        self.combo_style = QComboBox()
        self.combo_style.addItems(list(STYLE_PROFILE_LABELS))
        self.combo_style.setCurrentText(DEFAULT_STYLE_LABEL)
        self.combo_style.setToolTip(
            '论文·紧凑：MATLAB 版式 + Times/宋体（默认）；'
            '紧凑：外场快速判读；界面：与工具界面同源；论文：论文导出档'
        )
        self.combo_style.currentIndexChanged.connect(self.on_style_changed)

        self.combo_fig_size = QComboBox()
        self.combo_fig_size.addItems(list(FIG_SIZE_PRESETS))
        self.combo_fig_size.setCurrentText(DEFAULT_FIG_PRESET)
        self.combo_fig_size.setToolTip('绘图区尺寸预设')
        self.combo_fig_size.currentIndexChanged.connect(
            self.on_figure_format_changed
        )

        self.combo_aspect = QComboBox()
        self.combo_aspect.addItems(list(ASPECT_PRESETS))
        self.combo_aspect.setToolTip('绘图区纵横比')
        self.combo_aspect.currentIndexChanged.connect(
            self.on_figure_format_changed
        )

        self.spin_sub_rows = QSpinBox()
        self.spin_sub_rows.setRange(1, 4)
        self.spin_sub_rows.setValue(1)
        self.spin_sub_rows.setToolTip('子图网格行数（1~4）')
        self.spin_sub_rows.valueChanged.connect(self.on_subplot_layout_changed)

        self.spin_sub_cols = QSpinBox()
        self.spin_sub_cols.setRange(1, 4)
        self.spin_sub_cols.setValue(1)
        self.spin_sub_cols.setToolTip('子图网格列数（1~4）')
        self.spin_sub_cols.valueChanged.connect(self.on_subplot_layout_changed)

        subplot_box = QWidget()
        subplot_row = QHBoxLayout(subplot_box)
        subplot_row.setContentsMargins(0, 0, 0, 0)
        subplot_row.setSpacing(SPACING_PX['sp2'])
        subplot_row.addWidget(self.spin_sub_rows)
        subplot_row.addWidget(QLabel('×'))
        subplot_row.addWidget(self.spin_sub_cols)
        subplot_row.addStretch(1)

        self.chk_show_stats = QCheckBox('统计')
        self.chk_show_stats.setChecked(True)
        self.chk_show_stats.setToolTip('在画布下方显示每条曲线的 μ/σ/min/max/N')
        self.chk_show_stats.toggled.connect(self.on_show_stats_toggled)

        self.chk_grid = QCheckBox('网格')
        self.chk_grid.setChecked(True)
        self.chk_grid.setToolTip('显示网格线')
        self.chk_grid.toggled.connect(self.on_grid_toggled)

        self.chk_sharex = QCheckBox('共享X')
        self.chk_sharex.setToolTip('同一 Figure 内子图共享 X 轴（缩放联动）')
        self.chk_sharex.toggled.connect(self.on_subplot_layout_changed)

        self.chk_sharey = QCheckBox('共享Y')
        self.chk_sharey.setToolTip('同一 Figure 内子图共享 Y 轴')
        self.chk_sharey.toggled.connect(self.on_subplot_layout_changed)

        self.chk_cross_link = QCheckBox('跨图联动')
        self.chk_cross_link.setToolTip(
            '开启后各图组的缩放/平移范围同步；关闭则各图独立'
        )
        self.chk_cross_link.toggled.connect(self.on_cross_link_toggled)

        self.combo_subplot_mode = QComboBox()
        self.combo_subplot_mode.addItems(['轮转分配', '全部首格'])
        self.combo_subplot_mode.setToolTip(
            '轮转：曲线依次铺满子图；全部首格：多曲线叠在第一格'
        )
        self.combo_subplot_mode.currentIndexChanged.connect(
            self.on_subplot_layout_changed
        )

        settings_layout.addWidget(
            flow_row(
                [
                    self._inline_field('显示', self.combo_display_mode),
                    self._inline_field('样式', self.combo_style),
                    self._inline_field('尺寸', self.combo_fig_size),
                    self._inline_field('比例', self.combo_aspect),
                    self._inline_field('子图', subplot_box),
                    self._inline_field('分配', self.combo_subplot_mode),
                ]
            )
        )
        settings_layout.addWidget(
            flow_row(
                [
                    self.chk_show_stats, self.chk_grid,
                    self.chk_sharex, self.chk_sharey, self.chk_cross_link,
                ]
            )
        )
        return settings_group

    def _create_right_tail(self, widget, layout):
        """右侧主区：图组列表/数据表/真值结果 + 统计区（外置图窗，无内嵌画布）。"""

        # ---- 图组列表 / 数据表（2026-12-14：绘图外置，页面内不再放画布）----
        self.display_stack = QStackedWidget()
        self.display_stack.setMinimumHeight(240)

        group_page = QWidget()
        group_layout = QVBoxLayout(group_page)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(SPACING_PX['sp2'])
        self.list_figure_groups = QListWidget()
        self.list_figure_groups.setAlternatingRowColors(True)
        self.list_figure_groups.currentRowChanged.connect(
            self.on_group_selected
        )
        self.list_figure_groups.itemDoubleClicked.connect(
            lambda _item: self.show_current_figure()
        )
        group_layout.addWidget(self.list_figure_groups, 1)
        group_hint = QLabel(
            '绘图在独立图窗中打开（默认「论文·紧凑」样式）。'
            '双击图组或点「绘制」显示图窗；「保存 PNG+PDF」直接写入'
            '数据目录 image/。'
        )
        group_hint.setObjectName('textMuted')
        group_hint.setWordWrap(True)
        group_layout.addWidget(group_hint)
        self.display_stack.addWidget(group_page)

        table_page = QWidget()
        table_layout = QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(SPACING_PX['sp2'])
        self.table_model = SeriesTableModel(self)
        self.table_view = QTableView()
        self.table_view.setModel(self.table_model)
        self.table_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_view.verticalHeader().setDefaultSectionSize(22)
        table_layout.addWidget(self.table_view, 1)
        self.display_stack.addWidget(table_page)

        truth_results_page = QWidget()
        self._truth_results_layout = QVBoxLayout(truth_results_page)
        self._truth_results_layout.setContentsMargins(0, 0, 0, 0)
        self._truth_results_layout.setSpacing(0)
        self._truth_results_placeholder = QLabel(
            '切到左栏「真值」页后，此处显示复核操作与结果图列表'
        )
        self._truth_results_placeholder.setObjectName('textMuted')
        self._truth_results_placeholder.setAlignment(Qt.AlignCenter)
        self._truth_results_layout.addWidget(
            self._truth_results_placeholder, 1
        )
        self.display_stack.addWidget(truth_results_page)
        layout.addWidget(self.display_stack, 1)

        self.txt_stats = _StatsBox()
        self.txt_stats.setMaximumHeight(150)
        self.txt_stats.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.txt_stats.setReadOnly(True)
        self.txt_stats.setFont(make_font('fs12', mono=True))
        self.txt_stats.setText('(无数据)')
        layout.addWidget(self.txt_stats)

        # 默认创建 1 张图
        self._create_plot_view(name='图1', set_active=True)
        self._refresh_plot_target_indicator()
        return widget

    # ==================== 图组管理 ====================

    def _refresh_group_list(self, selected=None):
        """刷新右侧图组列表；列表只做选择，不承载画布。"""
        if not hasattr(self, 'list_figure_groups'):
            return
        self.list_figure_groups.blockSignals(True)
        self.list_figure_groups.clear()
        for view_id in self._plot_tab_order:
            view = self.plot_views.get(view_id)
            if view is None:
                continue
            count = sum(
                1 for item in self.plot_items if item.chart_id == view_id
            )
            cells = max(1, int(view.subplot_rows) * int(view.subplot_cols))
            layout_text = '叠加' if cells == 1 else f'{view.subplot_rows}×{view.subplot_cols}'
            style_text = next(
                (
                    label for label, key in STYLE_PROFILE_LABELS.items()
                    if key == view.style
                ),
                view.style,
            )
            item = QListWidgetItem(
                f'{view.name} · {count} 条曲线 · {layout_text} · {style_text}'
            )
            item.setData(Qt.UserRole, view_id)
            item.setToolTip('双击打开独立图窗；绘图不嵌入主界面')
            self.list_figure_groups.addItem(item)
        self.list_figure_groups.blockSignals(False)

        target = selected if selected is not None else self.current_view_id
        if target in self._plot_tab_order:
            row = self._plot_tab_order.index(target)
            self.list_figure_groups.blockSignals(True)
            self.list_figure_groups.setCurrentRow(row)
            self.list_figure_groups.blockSignals(False)

    def _select_view(self, view_id):
        if view_id not in self.plot_views:
            return
        self.current_view_id = view_id
        self._refresh_group_list(selected=view_id)
        view = self.plot_views[view_id]
        self.txt_stats.setText(view.stats_text)
        self._refresh_plot_target_indicator()
        self._update_plot_list()

    def _create_plot_view(self, name=None, set_active=True):
        if name is None:
            name = f'图{self._plot_view_counter + 1}'
        view_id = self._plot_view_counter
        self._plot_view_counter += 1

        # 画布不挂在面板上（无 parent）：加入 FigureWindow 时才落位，
        # 否则会以 (0,0) 顶层子件身份与工作区重叠（审计 A05/A06）。
        canvas = MatplotlibCanvas()
        apply_figure_size(
            canvas.figure,
            self.combo_fig_size.currentText(),
            self.combo_aspect.currentText(),
        )
        mark_empty(canvas, EMPTY_CANVAS_HINT)

        rows = getattr(self, 'spin_sub_rows', None)
        cols = getattr(self, 'spin_sub_cols', None)
        if rows is not None and cols is not None:
            nrows, ncols = int(rows.value()), int(cols.value())
        else:
            nrows, ncols = 1, 1
        sharex = bool(
            getattr(self, 'chk_sharex', None) and self.chk_sharex.isChecked()
        )
        sharey = bool(
            getattr(self, 'chk_sharey', None) and self.chk_sharey.isChecked()
        )
        if nrows * ncols > 1 or sharex or sharey:
            canvas.setup_axes(nrows, ncols, sharex=sharex, sharey=sharey)
        mode = 'auto'
        combo_mode = getattr(self, 'combo_subplot_mode', None)
        if combo_mode is not None:
            mode = 'auto' if combo_mode.currentIndex() == 0 else 'all'

        self.plot_views[view_id] = PlotViewRecord(
            view_id=view_id,
            name=name,
            tab_widget=None,
            canvas=canvas,
            toolbar=None,
            txt_stats=self.txt_stats,
            display_stack=self.display_stack,
            table_view=self.table_view,
            table_model=self.table_model,
            subplot_rows=nrows,
            subplot_cols=ncols,
            sharex=sharex,
            sharey=sharey,
            subplot_mode=mode,
            style=self._current_style_profile(),
            figure=canvas.figure,
        )
        self._plot_tab_order.append(view_id)
        PLOT_LINKER.register(canvas)
        self._refresh_group_list()
        if set_active:
            self._select_view(view_id)
        logger.debug('创建图组: %s (id=%s)', name, view_id)
        return view_id

    def _current_style_profile(self):
        label = (
            self.combo_style.currentText()
            if hasattr(self, 'combo_style')
            else DEFAULT_STYLE_LABEL
        )
        return STYLE_PROFILE_LABELS.get(label, 'paper_compact')

    def _get_current_plot_view_id(self):
        return self.current_view_id

    def _get_current_plot_view(self):
        view_id = self._get_current_plot_view_id()
        if view_id is None:
            return None
        return self.plot_views.get(view_id)

    def _refresh_plot_target_indicator(self):
        if not hasattr(self, 'lbl_plot_target'):
            return
        view = self._get_current_plot_view()
        if view is None:
            self.lbl_plot_target.setText('当前图组：无')
            return
        count = sum(1 for item in self.plot_items if item.chart_id == view.view_id)
        version = self._active_version()
        version_text = f' ｜ 版本 {version.version_id}' if version else ''
        self.lbl_plot_target.setText(
            f'当前图组：{view.name} · {count} 条曲线{version_text}'
        )

    def on_group_selected(self, row):
        if row < 0 or row >= len(self._plot_tab_order):
            return
        view_id = self._plot_tab_order[row]
        if view_id == self.current_view_id:
            return
        view = self.plot_views.get(view_id)
        self.current_view_id = view_id
        self.txt_stats.setText(
            view.stats_text if view is not None else '(无数据)'
        )
        self._refresh_plot_target_indicator()
        self._update_plot_list()
        if (
            hasattr(self, 'combo_display_mode')
            and self.combo_display_mode.currentIndex() == 1
            and view is not None
        ):
            self._update_table_view(view)
        logger.debug('切换图组: %s', view.name if view else '未知')

    # 兼容旧调用名
    def on_plot_tab_changed(self, _index):
        self.on_group_selected(self.list_figure_groups.currentRow())

    def _update_table_view(self, view):
        """把当前图的绘图项数据刷新到表格模型（仅引用数组，不复制）。"""
        if view is None or view.table_model is None:
            return
        columns = []
        for item in self.plot_items:
            if item.chart_id != view.view_id:
                continue
            data = item.get_data(self.datasets)
            if data is None:
                continue
            columns.append((item.label, data))
        view.table_model.set_series(columns)

    def create_new_plot_view(self):
        view_id = self._create_plot_view(set_active=True)
        self._refresh_plot_target_indicator()
        view = self.plot_views.get(view_id)
        if view is not None:
            logger.info('用户操作: 新建绘图页（%s）', view.name)
            self._set_status(f'已新建图组: {view.name}')

    def remove_current_plot_view(self):
        if self.current_view_id is None:
            return
        view_id = self.current_view_id
        if view_id not in self._plot_tab_order:
            return
        index = self._plot_tab_order.index(view_id)
        view = self.plot_views.get(view_id)
        view_name = view.name if view is not None else f'图{view_id}'
        count = sum(1 for item in self.plot_items if item.chart_id == view_id)
        if count:
            reply = QMessageBox.question(
                self,
                '删除图组',
                f'将删除「{view_name}」及其中的 {count} 条曲线。\n\n确定删除？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        self.plot_items = [
            item for item in self.plot_items if item.chart_id != view_id
        ]
        self._plot_tab_order.pop(index)
        self.plot_views.pop(view_id, None)
        self.figure_windows.close_for(view_id)
        if view is not None and view.canvas is not None:
            PLOT_LINKER.unregister(view.canvas)

        if not self._plot_tab_order:
            self.current_view_id = None
            self._create_plot_view(name='图1', set_active=True)
        else:
            self.current_view_id = None
            self._select_view(
                self._plot_tab_order[min(index, len(self._plot_tab_order) - 1)]
            )

        self._refresh_group_list()
        self._refresh_plot_target_indicator()
        self._update_plot_list()
        logger.info('用户操作: 删除绘图页（%s）', view_name)
        self._set_status(f'已删除图组: {view_name}')

    # ==================== 文件加载 ====================

    def load_data_file(self):
        filepaths, _ = QFileDialog.getOpenFileNames(
            self,
            '选择数据文件',
            '',
            '数据文件 (*.txt *.csv *.dat *.log *.xlsx *.xls);;所有文件 (*.*)',
        )
        if not filepaths:
            logger.info('用户操作: 取消加载数据文件')
            return
        self.load_dataset_paths(filepaths)

    def load_dataset_paths(self, filepaths):
        """把已知路径的数据文件加载为数据集（供对话框与外部联动共用）。"""
        filepaths = [str(path) for path in filepaths if str(path).strip()]
        if not filepaths:
            return
        if self._dataset_load_thread is not None:
            self._set_status('已有数据加载任务正在后台运行')
            return
        logger.info('用户操作: 开始加载数据文件，共 %s 个', len(filepaths))
        task_name = f'数据文件加载（{len(filepaths)} 个）'
        ensure_task_can_start(self, task_name)
        self._load_task_name = task_name
        self.btn_load.setEnabled(False)
        thread = QThread(self)
        worker = DatasetLoadWorker(filepaths)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_dataset_load_succeeded)
        worker.failed.connect(self._on_dataset_load_failed)
        worker.cancelled.connect(self._on_dataset_load_cancelled)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        worker.succeeded.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        worker.cancelled.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_dataset_load_thread_finished)
        self._dataset_load_thread = thread
        self._dataset_load_worker = worker
        self._load_task_version = register_background_task(
            self, task_name, thread, worker, worker.cancel
        )
        thread.start()

    def _on_dataset_load_succeeded(self, payload):
        if not task_result_is_current(
            self, self._load_task_name, self._load_task_version
        ):
            return
        loaded_ids = [
            self._register_loaded_dataset(item, refresh=False)
            for item in payload['results']
        ]
        warnings = [
            item.get('version_warning')
            for item in payload['results']
            if item.get('version_warning')
        ]
        if self.active_dataset_id is None and loaded_ids:
            self.set_active_dataset(loaded_ids[0])
        elif loaded_ids:
            self._refresh_dataset_list()
        if loaded_ids:
            msg = f'已加载 {len(loaded_ids)} 个数据集'
            logger.info('加载完成: %s', msg)
            self._set_status(msg)
        if warnings:
            QMessageBox.warning(
                self,
                '版本记录未完全可用',
                '\n\n'.join(warnings[:3]),
            )

    def _on_dataset_load_failed(self, exc):
        if not task_result_is_current(
            self, self._load_task_name, self._load_task_version
        ):
            return
        handle_ui_exception(self, logger, '加载数据文件', exc)

    def _on_dataset_load_cancelled(self, message):
        if not task_result_is_current(
            self, self._load_task_name, self._load_task_version
        ):
            return
        logger.info(message)
        self._set_status(message)

    def _on_dataset_load_thread_finished(self):
        self._dataset_load_worker = None
        self._dataset_load_thread = None
        self.btn_load.setEnabled(True)

    def load_column_file(self):
        if self._version_busy:
            self._set_status('已有数据版本任务在后台运行，请稍候')
            return
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择列名文件', '', '文本文件 (*.txt);;所有文件 (*.*)'
        )
        if not filepath:
            logger.info('用户操作: 取消加载列名文件')
            return
        try:
            col_names = DataLoader.load_column_names(filepath)
            logger.info(
                '用户操作: 加载列名文件：%s (%s 列)',
                os.path.basename(filepath),
                len(col_names),
            )
        except Exception as exc:
            logger.error(
                '列名文件加载失败: %s：%s', filepath, safe_exception_message(exc)
            )
            handle_ui_exception(self, logger, '加载列名文件', exc)
            return

        active = self._get_active_dataset()
        if active is None:
            logger.warning('加载列名文件失败: 当前无数据集')
            QMessageBox.information(
                self, '提示', '请先加载一个数据文件，再单独加载列名文件。'
            )
            return

        dataset_id = active.dataset_id
        source_frame = active.original_df

        def task():
            renamed = active.original_df.copy(deep=False)
            renamed.columns = DataLoader.normalize_column_names(
                col_names, renamed.shape[1]
            )
            # 应用列名后重建版本记录，保证版本 CSV 的表头与新列名一致。
            store = VersionStore.open(
                active.data_filepath, renamed, filepath
            )
            return renamed, store

        def on_success(result):
            renamed, store = result
            dataset = self.datasets.get(dataset_id)
            if dataset is None:
                return
            dataset.col_filepath = filepath
            dataset.df = renamed
            dataset.original_df = renamed
            dataset.set_range(0, len(renamed))
            dataset.version_store = store
            dataset.current_version_id = store.current_version_id
            if self.active_dataset_id == dataset_id:
                self.set_active_dataset(dataset_id)
            else:
                self._refresh_dataset_list()
            logger.info(
                '列名已应用到数据集 %s（shape=%s）',
                dataset.label,
                dataset.df.shape,
            )
            self._set_status(
                f'已为当前数据集加载列名文件: {os.path.basename(filepath)}'
            )

        def on_failure(exc):
            logger.error('应用列名失败: %s', safe_exception_message(exc))
            handle_ui_exception(self, logger, '应用列名文件', exc)

        self._run_version_task(
            label='应用列名文件',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(source_frame),
        )

    def _load_single_dataset(self, filepath):
        return self._register_loaded_dataset(_load_dataset_payload(filepath))

    def _register_loaded_dataset(self, payload, refresh=True):
        df = payload['dataframe']
        dataset_id = self._dataset_counter
        self._dataset_counter += 1
        store = payload.get('version_store')
        record = DatasetRecord(
            dataset_id=dataset_id,
            label=payload['label'],
            data_filepath=payload['filepath'],
            col_filepath=payload['col_file'],
            df=df,
            original_df=df,
            start=0,
            end=len(df),
            version_store=store,
            current_version_id=(
                store.current_version_id if store is not None else ''
            ),
        )
        self.datasets[dataset_id] = record
        if refresh:
            self._refresh_dataset_list()
        logger.debug(
            '数据集已注册: id=%s, file=%s, shape=%s',
            dataset_id,
            payload['label'],
            df.shape,
        )
        return dataset_id

    def _get_active_dataset(self):
        if self.active_dataset_id is None:
            return None
        return self.datasets.get(self.active_dataset_id)

    def _active_store(self):
        dataset = self._get_active_dataset()
        return getattr(dataset, 'version_store', None) if dataset else None

    def _active_version(self):
        dataset = self._get_active_dataset()
        store = getattr(dataset, 'version_store', None) if dataset else None
        if store is None or not dataset.current_version_id:
            return None
        try:
            return store.get(dataset.current_version_id)
        except VersionError:
            return None

    def _active_frame(self):
        version = self._active_version()
        if version is not None:
            return version.df
        dataset = self._get_active_dataset()
        return dataset.df if dataset is not None else None

    def _refresh_dataset_list(self):
        self.list_datasets.blockSignals(True)
        self.list_datasets.clear()
        if not self.datasets:
            self.list_datasets.blockSignals(False)
            self._show_dataset_placeholder()
            self.list_datasets.blockSignals(True)
        active_row = -1
        for row, dataset_id in enumerate(sorted(self.datasets.keys())):
            dataset = self.datasets[dataset_id]
            version_text = ''
            if dataset.current_version_id:
                version_text = f' · {dataset.current_version_id}'
            elif dataset.df is not None:
                version_text = f' · {len(dataset.df)} 行'
            col_text = (
                f' | {os.path.basename(dataset.col_filepath)}'
                if dataset.col_filepath
                else ''
            )
            item = QListWidgetItem(
                f'{dataset.label}{version_text}{col_text}'
            )
            item.setToolTip(dataset.data_filepath)
            self.list_datasets.addItem(item)
            if dataset_id == self.active_dataset_id:
                active_row = row
        if active_row >= 0:
            self.list_datasets.setCurrentRow(active_row)
        self.list_datasets.blockSignals(False)

    def _show_dataset_placeholder(self):
        """空列表时插入一条不可选中的占位项。"""
        if self.list_datasets.count() > 0:
            return
        item = QListWidgetItem(self._DATASET_PLACEHOLDER)
        item.setFlags(Qt.NoItemFlags)
        item.setForeground(QColor(TOKENS['n500']))
        self.list_datasets.addItem(item)

    def on_dataset_selected(self, row):
        dataset_ids = sorted(self.datasets.keys())
        if row < 0 or row >= len(dataset_ids):
            return
        self.set_active_dataset(dataset_ids[row])

    def set_active_dataset(self, dataset_id):
        dataset = self.datasets.get(dataset_id)
        if dataset is None:
            return

        self.active_dataset_id = dataset_id
        store = getattr(dataset, 'version_store', None)
        if store is not None:
            if not dataset.current_version_id:
                dataset.current_version_id = store.current_version_id
        else:
            dataset.set_range(0, len(dataset.df))

        self.data_filepath = dataset.data_filepath
        self.col_filepath = dataset.col_filepath
        set_elided_text(self.lbl_data_file, dataset.label)
        self.lbl_data_file.setToolTip(dataset.data_filepath)

        self._refresh_version_tree()
        self._apply_version_to_ui()
        self._refresh_dataset_list()
        logger.info(
            '激活数据集: id=%s, "%s", %s 行 × %s 列',
            dataset_id,
            dataset.label,
            len(dataset.df),
            dataset.df.shape[1],
        )
        self._set_status(
            f'当前数据集: {dataset.label}'
            f'（{len(dataset.df)} 行 × {dataset.df.shape[1]} 列）'
        )

    def _apply_version_to_ui(self):
        dataset = self._get_active_dataset()
        if dataset is None:
            return
        store = getattr(dataset, 'version_store', None)
        version = None
        if store is not None and dataset.current_version_id:
            try:
                version = store.get(dataset.current_version_id)
            except VersionError:
                version = None
        frame = version.df if version is not None else dataset.df
        if frame is None:
            return

        self.current_df = frame
        self.col_names = [str(name) for name in frame.columns]

        self._refresh_columns(version)
        self._refresh_version_detail(version)
        self._reset_range_inputs(frame)
        if hasattr(self, 'lbl_prep_version'):
            version_text = (
                f'{version.version_id} · {version.name}'
                if version is not None
                else '原始数据'
            )
            self.lbl_prep_version.setText(
                f'当前版本：{version_text}（{len(frame):,} 行）'
            )
        self.lbl_total_rows.setText(
            f'共 {len(frame):,} 行 · {frame.shape[1]} 列'
        )
        if hasattr(self, 'lbl_data_file'):
            suffix = f' · {version.version_id}' if version is not None else ''
            set_elided_text(
                self.lbl_data_file, f'{dataset.label}{suffix}'
            )
            self.lbl_data_file.setToolTip(dataset.data_filepath)
        self._update_action_states()
        self._sync_truth_if_visible()

    def shared_radar_snapshot(self):
        """给真值复核页的共享数据快照（只读引用当前版本）。"""
        dataset = self._get_active_dataset()
        if dataset is None:
            return None
        version = self._active_version()
        frame = version.df if version is not None else dataset.df
        if frame is None or len(frame) == 0:
            return None
        source_indices = None
        if version is not None:
            try:
                source_indices = version.source_indices
            except Exception:
                logger.warning(
                    '读取版本原始样点索引失败，按连续样点处理：%s',
                    version.version_id,
                )
        if source_indices is None or len(source_indices) != len(frame):
            source_indices = np.arange(len(frame), dtype=np.int64)
        return {
            'dataset_id': dataset.dataset_id,
            'label': dataset.label,
            'version_id': version.version_id if version is not None else '',
            'dataframe': frame,
            'columns': [str(name) for name in frame.columns],
            'source_indices': source_indices,
            'data_filepath': dataset.data_filepath,
            'col_filepath': dataset.col_filepath,
        }

    def _sync_truth_if_visible(self):
        """真值区默认跟随数据绘图的当前版本（手动另选文件后不跟随）。"""
        if self.truth_panel is None:
            return
        if getattr(self.truth_panel, 'manual_radar', False):
            return
        self.truth_panel.sync_shared_radar()

    def _refresh_columns(self, version):
        columns = self.col_names
        self.list_columns.clear()
        for column in columns:
            item = QListWidgetItem(str(column))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.list_columns.addItem(item)

        for combo in (self.combo_range_col, self.combo_filter_col):
            previous = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(columns)
            if previous in columns:
                combo.setCurrentText(previous)
            combo.blockSignals(False)
        self._refresh_x_column_choices(columns)

    def _refresh_x_column_choices(self, columns):
        """刷新横坐标下拉：首项「数据序列」+ 当前版本全部数据列。"""
        if not hasattr(self, 'combo_x_column'):
            return
        previous = self.combo_x_column.currentData() or ''
        self.combo_x_column.blockSignals(True)
        try:
            self.combo_x_column.clear()
            self.combo_x_column.addItem('数据序列', '')
            for column in columns:
                name = str(column)
                self.combo_x_column.addItem(name, name)
            index = self.combo_x_column.findData(previous) if previous else 0
            self.combo_x_column.setCurrentIndex(max(index, 0))
        finally:
            self.combo_x_column.blockSignals(False)

    def _reset_range_inputs(self, frame):
        row_count = max(1, len(frame))
        for spin in (self.spin_start, self.spin_end):
            spin.blockSignals(True)
            spin.setRange(1, row_count)
        self.spin_start.setValue(1)
        self.spin_end.setValue(row_count)
        for spin in (self.spin_start, self.spin_end):
            spin.blockSignals(False)

    def _refresh_version_tree(self):
        if not hasattr(self, 'tree_versions'):
            return
        self.tree_versions.blockSignals(True)
        self.tree_versions.clear()
        self._version_items = {}
        store = self._active_store()
        if store is None:
            placeholder = QTreeWidgetItem(['加载数据后显示版本记录'])
            placeholder.setFlags(Qt.NoItemFlags)
            placeholder.setForeground(0, QColor(TOKENS['n500']))
            self.tree_versions.addTopLevelItem(placeholder)
            self.lbl_version_detail.setText(
                '每次处理都会生成新版本，原始数据不会被覆盖。'
            )
            self.tree_versions.blockSignals(False)
            return

        for version, depth in store.tree_rows():
            item = QTreeWidgetItem(
                [self._version_row_text(version)]
            )
            item.setData(0, Qt.UserRole, version.version_id)
            item.setToolTip(
                0,
                f'{version.operation}\n'
                f'{version.row_count:,} 行 × {version.column_count} 列\n'
                f'{"已写入 image 目录" if version.persisted else "仅当前会话"}',
            )
            if version.version_id == store.current_version_id:
                item.setFont(0, make_font('fs12', bold=True))
            if depth == 0:
                self.tree_versions.addTopLevelItem(item)
            else:
                parent = self._version_items.get(version.parent_id)
                if parent is None:
                    self.tree_versions.addTopLevelItem(item)
                else:
                    parent.addChild(item)
            self._version_items[version.version_id] = item

        current = self._version_items.get(store.current_version_id)
        if current is not None:
            self.tree_versions.setCurrentItem(current)
            self.tree_versions.scrollToItem(current)
        self._refresh_version_detail(store.current_version)
        self.tree_versions.blockSignals(False)

    @staticmethod
    def _version_row_text(version):
        return (
            f'{version.version_id}  {version.name}'
            f'  ·  {version.row_count:,} 行'
        )

    def _refresh_version_detail(self, version):
        if not hasattr(self, 'lbl_version_detail'):
            return
        if version is None:
            self.lbl_version_detail.setText(
                '当前数据集没有版本记录，使用原始数据。'
            )
            return
        dataset = self._get_active_dataset()
        store = getattr(dataset, 'version_store', None) if dataset else None
        parent_text = '无（原始版本）'
        if store is not None and version.parent_id is not None:
            try:
                parent = store.get(version.parent_id)
                parent_text = f'{parent.version_id} · {parent.name}'
            except VersionError:
                parent_text = version.parent_id
        state = '已保存' if version.persisted else '仅当前会话'
        self.lbl_version_detail.setText(
            f'{version.version_id}：{version.operation}\n'
            f'父版本 {parent_text} ｜ {version.row_count:,} 行 × '
            f'{version.column_count} 列 ｜ {state}'
        )

    def on_version_selected(self, current, _previous=None):
        if current is None:
            return
        version_id = current.data(0, Qt.UserRole)
        if not isinstance(version_id, str):
            return
        dataset = self._get_active_dataset()
        store = getattr(dataset, 'version_store', None) if dataset else None
        if store is None or not store.has(version_id):
            return
        if version_id == dataset.current_version_id:
            return
        if self._version_busy:
            self._refresh_version_tree()
            self._set_status('已有数据版本任务在后台运行，请稍候')
            return
        target = store.get(version_id)
        dataset_id = dataset.dataset_id

        def apply_selected(version):
            target_dataset = self.datasets.get(dataset_id)
            if target_dataset is not None:
                target_dataset.current_version_id = version.version_id
            if self.active_dataset_id == dataset_id:
                self._apply_version_to_ui()
            self._refresh_dataset_list()
            logger.info(
                '用户操作: 切换版本 %s（%s）', version.version_id, version.name
            )
            self._set_status(
                f'当前版本 {version.version_id} · {version.name}'
                f'（{version.row_count:,} 行）'
            )

        def on_failure(exc):
            handle_ui_exception(self, logger, '切换数据版本', exc)
            self._refresh_version_tree()

        if not target.is_loaded and is_heavy_frame(target):
            def task():
                target.df  # 懒加载版本 CSV（大数据不放在 UI 线程）
                store.set_current(target.version_id)
                return target

            self._run_version_task(
                label='加载并切换数据版本',
                task=task,
                on_success=apply_selected,
                on_failure=on_failure,
                heavy=True,
            )
            return

        try:
            target.df
            store.set_current(version_id)
        except (OSError, VersionError) as exc:
            handle_ui_exception(self, logger, '切换数据版本', exc)
            self._refresh_version_tree()
            return
        apply_selected(target)

    def _select_version(self, version_id):
        item = self._version_items.get(version_id)
        if item is not None:
            self.tree_versions.setCurrentItem(item)

    def go_parent_version(self):
        version = self._active_version()
        if version is None:
            return
        if version.parent_id is None:
            self._set_status('当前已是原始版本，没有父版本。')
            return
        self._select_version(version.parent_id)

    def go_root_version(self):
        store = self._active_store()
        if store is None:
            return
        roots = [version for version in store.versions if version.parent_id is None]
        if not roots:
            return
        self._select_version(sorted(roots, key=lambda v: v.version_id)[0].version_id)

    def delete_current_version(self):
        store = self._active_store()
        version = self._active_version()
        if store is None or version is None:
            return
        if store.children(version.version_id):
            QMessageBox.information(
                self,
                '无法删除版本',
                f'{version.version_id} 仍有子版本，请先删除其子版本。',
            )
            return
        if len(store) == 1:
            QMessageBox.information(
                self, '无法删除版本', '至少保留一个数据版本。'
            )
            return
        reply = QMessageBox.question(
            self,
            '删除版本',
            f'确定永久删除 {version.version_id} · {version.name} 吗？\n\n'
            '只删除该版本的数据文件，其父版本与其他分支保留。',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            cleanup_warning = store.delete(version.version_id)
        except (OSError, VersionError) as exc:
            handle_ui_exception(self, logger, '删除数据版本', exc)
            return
        dataset = self._get_active_dataset()
        dataset.current_version_id = store.current_version_id
        self._refresh_version_tree()
        self._apply_version_to_ui()
        self._refresh_dataset_list()
        logger.info('用户操作: 删除数据版本 %s', version.version_id)
        self._set_status(f'已删除版本 {version.version_id}')
        if cleanup_warning:
            QMessageBox.warning(self, '版本已删除', cleanup_warning)

    # ==================== 预处理 ====================

    def _finish_version_busy(self):
        if self._version_busy:
            self._version_busy = False
            self._update_action_states()

    def _run_version_task(
        self, *, label, task, on_success, on_failure, heavy
    ):
        """执行版本操作：小数据同步，大数据交给后台线程。"""
        if self._version_busy:
            self._set_status('已有数据版本任务在后台运行，请稍候')
            return False
        if not heavy:
            try:
                result = task()
            except Exception as exc:
                on_failure(exc)
                return False
            on_success(result)
            return True

        self._version_busy = True
        self._update_action_states()
        self._set_status(f'正在后台{label}，可继续使用其它子模块')

        def handle_success(result):
            self._finish_version_busy()
            on_success(result)

        def handle_failure(exc):
            self._finish_version_busy()
            on_failure(exc)

        started = start_version_task(
            self,
            task_name='数据绘图版本处理',
            label=label,
            task=task,
            on_success=handle_success,
            on_failure=handle_failure,
            on_finished=self._finish_version_busy,
        )
        if not started:
            self._finish_version_busy()
            self._set_status('已有数据版本任务在后台运行，请稍候')
        return started

    def _require_version(self):
        store = self._active_store()
        version = self._active_version()
        if store is None or version is None:
            QMessageBox.information(
                self, '提示', '请先打开数据文件并选择一个数据版本。'
            )
            return None, None
        return store, version

    def pick_range_on_plot(self):
        store, version = self._require_version()
        if version is None:
            return
        column = self.combo_range_col.currentText()
        if not column:
            QMessageBox.information(self, '提示', '当前版本没有可选的曲线列。')
            return
        values = pd.to_numeric(
            version.df[column], errors='coerce'
        ).to_numpy(dtype=float)
        dataset = self._get_active_dataset()
        try:
            dialog = RangeSelectDialog(
                self,
                column_name=column,
                values=values,
                data_label=f'{dataset.label} · {version.version_id}',
                start_row=self.spin_start.value(),
                end_row=self.spin_end.value(),
            )
        except ValueError as exc:
            QMessageBox.information(self, '无法拖选', str(exc))
            return
        if dialog.exec_() != QDialog.Accepted:
            return
        self.spin_start.setValue(dialog.start_row)
        self.spin_end.setValue(dialog.end_row)
        self._set_status(
            f'已选择第 {dialog.start_row}–{dialog.end_row} 行，'
            '点击「截取为新版本」完成处理。'
        )

    def slice_current_version(self):
        store, version = self._require_version()
        if version is None:
            return
        start = int(self.spin_start.value())
        end = int(self.spin_end.value())
        if start == 1 and end == version.row_count:
            QMessageBox.information(
                self,
                '无需截取',
                '当前起止行已覆盖版本的全部数据，请调整范围后再截取。',
            )
            return
        dataset = self._get_active_dataset()
        dataset_id = dataset.dataset_id if dataset is not None else None

        def task():
            return store.create_slice(version.version_id, start, end)

        def on_success(new_version):
            self._after_version_created(
                new_version, version, dataset_id=dataset_id
            )

        def on_failure(exc):
            handle_ui_exception(self, logger, '截取数据版本', exc)

        self._run_version_task(
            label='截取数据版本',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def filter_current_version(self):
        store, version = self._require_version()
        if version is None:
            return
        column = self.combo_filter_col.currentText()
        if not column:
            return
        minimum = self.edit_filter_min.text()
        maximum = self.edit_filter_max.text()
        dataset = self._get_active_dataset()
        dataset_id = dataset.dataset_id if dataset is not None else None

        def task():
            return store.create_filter(
                version.version_id, column, minimum, maximum
            )

        def on_success(new_version):
            self.edit_filter_min.clear()
            self.edit_filter_max.clear()
            self._after_version_created(
                new_version, version, dataset_id=dataset_id
            )

        def on_failure(exc):
            handle_ui_exception(self, logger, '筛选数据版本', exc)

        self._run_version_task(
            label='筛选数据版本',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def slice_then_filter(self):
        """组合处理：先按行截取，再在新版本上按数值过滤（两步各一版本）。"""
        store, version = self._require_version()
        if version is None:
            return
        start = int(self.spin_start.value())
        end = int(self.spin_end.value())
        if start > end:
            QMessageBox.information(
                self,
                '组合处理未执行',
                f'起始行（{start}）不能大于结束行（{end}）。',
            )
            return
        if start == 1 and end == version.row_count:
            QMessageBox.information(
                self,
                '组合处理未执行',
                '当前截取范围已覆盖版本全部行，请先调整起止行。',
            )
            return
        column = self.combo_filter_col.currentText()
        if not column:
            QMessageBox.information(
                self, '组合处理未执行', '请先选择过滤列。'
            )
            return

        minimum = self.edit_filter_min.text()
        maximum = self.edit_filter_max.text()
        dataset = self._get_active_dataset()
        dataset_id = dataset.dataset_id if dataset is not None else None

        def task():
            # 先在“截取后的数据”上试算过滤，确保两步都有效才落任何版本。
            sliced = version.df.iloc[start - 1:end]
            try:
                store.build_filtered_frame(
                    sliced, column, minimum, maximum
                )
            except VersionError as exc:
                return {
                    'stage': 'filter_check',
                    'error': exc,
                }
            slice_version = store.create_slice(
                version.version_id, start, end
            )
            try:
                filter_version = store.create_filter(
                    slice_version.version_id,
                    column,
                    minimum,
                    maximum,
                )
            except (OSError, VersionError) as exc:
                return {
                    'stage': 'filter_create',
                    'slice_version': slice_version,
                    'error': exc,
                }
            return {
                'stage': 'done',
                'slice_version': slice_version,
                'filter_version': filter_version,
            }

        def on_success(result):
            stage = result['stage']
            if stage == 'filter_check':
                QMessageBox.information(
                    self,
                    '组合处理未执行',
                    f'筛选步骤无效：{result["error"]}\n\n没有创建任何版本。',
                )
                return
            if stage == 'filter_create':
                slice_version = result['slice_version']
                self._after_version_created(
                    slice_version, version, dataset_id=dataset_id
                )
                QMessageBox.warning(
                    self,
                    '组合处理只完成第一步',
                    f'{slice_version.version_id}（截取）已创建，'
                    f'但筛选未完成：{safe_exception_message(result["error"])}',
                )
                return
            slice_version = result['slice_version']
            filter_version = result['filter_version']
            self.edit_filter_min.clear()
            self.edit_filter_max.clear()
            self._after_version_created(
                filter_version, slice_version, dataset_id=dataset_id
            )
            self._set_status(
                f'组合处理完成：{slice_version.version_id}（截取）→ '
                f'{filter_version.version_id}（筛选，'
                f'{filter_version.row_count:,} 行）'
            )

        def on_failure(exc):
            handle_ui_exception(self, logger, '组合处理（截取）', exc)

        self._run_version_task(
            label='组合处理（截取→筛选）',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    # 兼容旧接口名
    def apply_filter(self):
        self.filter_current_version()

    def clear_filter(self):
        self.go_parent_version()

    def clean_invalid_rows(self):
        store, version = self._require_version()
        if version is None:
            return
        dataset = self._get_active_dataset()
        dataset_id = dataset.dataset_id if dataset is not None else None

        def task():
            return store.create_finite_rows(version.version_id)

        def on_success(new_version):
            self._after_version_created(
                new_version, version, dataset_id=dataset_id
            )

        def on_failure(exc):
            if isinstance(exc, VersionError):
                QMessageBox.information(self, '无需清理', str(exc))
            else:
                handle_ui_exception(self, logger, '清理无效值', exc)

        self._run_version_task(
            label='清理无效值',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def keep_selected_columns(self):
        """弹窗勾选要保留的变量（兼容入口）。"""
        store, version = self._require_version()
        if version is None:
            return
        selected = self._choose_columns(version.columns)
        if not selected:
            return
        if len(selected) == len(version.columns):
            QMessageBox.information(
                self, '无需筛选', '所有变量都保留，未创建新版本。'
            )
            return
        dataset = self._get_active_dataset()
        dataset_id = dataset.dataset_id if dataset is not None else None

        def task():
            return store.create_columns(version.version_id, selected)

        def on_success(new_version):
            self._after_version_created(
                new_version, version, dataset_id=dataset_id
            )

        def on_failure(exc):
            handle_ui_exception(self, logger, '保留变量', exc)

        self._run_version_task(
            label='保留变量',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def keep_checked_columns(self):
        """按变量列表当前勾选生成「只保留这些列」的新版本。"""
        store, version = self._require_version()
        if version is None:
            return
        checked = [
            self.list_columns.item(index).text()
            for index in range(self.list_columns.count())
            if self.list_columns.item(index).checkState() == Qt.Checked
        ]
        if not checked:
            QMessageBox.information(
                self, '未勾选变量', '请先在变量列表中勾选要保留的列。'
            )
            return
        if len(checked) == len(version.columns):
            QMessageBox.information(
                self, '无需筛选', '所有变量都保留，未创建新版本。'
            )
            return
        dataset = self._get_active_dataset()
        dataset_id = dataset.dataset_id if dataset is not None else None

        def task():
            return store.create_columns(version.version_id, checked)

        def on_success(new_version):
            self._after_version_created(
                new_version, version, dataset_id=dataset_id
            )

        def on_failure(exc):
            handle_ui_exception(self, logger, '保留勾选变量', exc)

        self._run_version_task(
            label='保留勾选变量',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def _choose_columns(self, columns):
        dialog = QDialog(self)
        dialog.setWindowTitle('选择要保留的变量')
        dialog.resize(400, 480)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(
            SPACING_PX['sp5'], SPACING_PX['sp4'],
            SPACING_PX['sp5'], SPACING_PX['sp4'],
        )
        label = QLabel('默认全选；取消勾选的变量不会写入新版本。')
        label.setWordWrap(True)
        layout.addWidget(label)

        column_list = QListWidget()
        for name in columns:
            item = QListWidgetItem(str(name))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            column_list.addItem(item)
        layout.addWidget(column_list, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.button(QDialogButtonBox.Ok).setText('保留勾选变量')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec_() != QDialog.Accepted:
            return None
        selected = [
            column_list.item(index).text()
            for index in range(column_list.count())
            if column_list.item(index).checkState() == Qt.Checked
        ]
        if not selected:
            QMessageBox.information(
                self, '未选择变量', '请至少保留一个变量。'
            )
            return None
        return selected

    def _after_version_created(
        self, new_version, parent_version, *, dataset_id=None
    ):
        dataset = (
            self.datasets.get(dataset_id)
            if dataset_id is not None
            else self._get_active_dataset()
        )
        if dataset is None:
            dataset = self._get_active_dataset()
        if dataset is not None:
            dataset.current_version_id = new_version.version_id
        if dataset is not None and self.active_dataset_id == dataset.dataset_id:
            self._refresh_version_tree()
            self._apply_version_to_ui()
        self._refresh_dataset_list()
        logger.info(
            '用户操作: 从 %s 创建版本 %s（%s）',
            parent_version.version_id,
            new_version.version_id,
            new_version.name,
        )
        self._set_status(
            f'已创建 {new_version.version_id} · {new_version.name}'
            f'（{new_version.row_count:,} 行），原版本保留。'
        )

    def on_range_changed(self):
        version = self._active_version()
        if version is None:
            return
        start = self.spin_start.value()
        end = self.spin_end.value()
        count = max(0, end - start + 1)
        self._set_status(
            f'当前范围 {start}–{end}（{count:,} 行）· 版本 '
            f'{version.version_id}'
        )

    # 兼容旧接口名
    def save_range_preset(self):
        version = self._active_version()
        if version is None:
            return
        self._set_status(
            f'当前范围已记录：{self.spin_start.value()}–'
            f'{self.spin_end.value()}（切换版本后重置）'
        )

    def redraw_current_range_plot(self):
        self.plot_data()

    # ==================== 列选择与图组曲线 ====================

    def select_all_columns(self):
        for index in range(self.list_columns.count()):
            item = self.list_columns.item(index)
            item.setCheckState(Qt.Checked)
            item.setSelected(True)
        logger.debug('用户操作: 全选列 (%s 个)', self.list_columns.count())

    def deselect_all_columns(self):
        for index in range(self.list_columns.count()):
            self.list_columns.item(index).setCheckState(Qt.Unchecked)
        self.list_columns.clearSelection()
        logger.debug('用户操作: 取消全选列')

    def add_selected_to_plot(self):
        dataset = self._get_active_dataset()
        if dataset is None:
            QMessageBox.information(self, '提示', '请先加载并选择一个数据集')
            return

        checked_items = [
            self.list_columns.item(index)
            for index in range(self.list_columns.count())
            if self.list_columns.item(index).checkState() == Qt.Checked
        ]
        selected_items = self.list_columns.selectedItems()
        candidates = list(checked_items)
        candidates.extend(
            item for item in selected_items if item not in checked_items
        )
        if not candidates:
            QMessageBox.information(self, '提示', '请先选择要绘制的参数。')
            return

        target_chart_id = self._get_current_plot_view_id()
        if target_chart_id is None:
            QMessageBox.information(
                self, '提示', '当前没有可用图组，请先新建图组。'
            )
            return

        version = self._active_version()
        version_id = version.version_id if version is not None else ''
        added = 0
        added_names = []
        for item in candidates:
            column_name = item.text()
            exists = any(
                item.col_name == column_name
                and item.dataset_id == dataset.dataset_id
                and item.version_id == version_id
                and item.chart_id == target_chart_id
                for item in self.plot_items
            )
            if exists:
                continue
            label = compact_series_label(dataset.label, column_name)
            if version_id:
                label = f'{label} [{version_id}]'
            record = PlotDataItem(
                dataset_id=dataset.dataset_id,
                col_name=column_name,
                start=0,
                end=0,
                color_idx=self._color_counter,
                label=label,
                chart_id=target_chart_id,
                version_id=version_id,
                draw_mode=(
                    self.combo_draw_mode.currentData() or DRAW_MODE_LINE
                ),
                marker_size=float(self.spin_marker_size.value()),
                x_col_name=self.combo_x_column.currentData() or '',
            )
            self.plot_items.append(record)
            self._color_counter += 1
            added += 1
            added_names.append(column_name)

        self._update_plot_list()
        target_view = self.plot_views.get(target_chart_id)
        target_name = (
            target_view.name if target_view is not None else f'图{target_chart_id}'
        )
        logger.info(
            '用户操作: 添加绘图项（%s 个参数到 %s | %s）',
            added,
            target_name,
            ', '.join(added_names),
        )
        self._set_status(f'已添加 {added} 个参数到 {target_name}')

    def _update_plot_list(self, *, keep_selection=False):
        """刷新当前图组的曲线列表。

        ``keep_selection`` 仅在列表项与 ``plot_items`` 索引仍一一对应时使用
        （例如修改绘制方式后刷新文字）；移除曲线/数据集后索引会移位，必须
        重新建立映射，避免把选中态落到别的曲线上。
        """
        selected_real = set()
        if keep_selection:
            for list_item in self.list_plot_items.selectedItems():
                row = self.list_plot_items.row(list_item)
                if 0 <= row < len(self._current_plot_item_indices):
                    selected_real.add(self._current_plot_item_indices[row])
        self.list_plot_items.blockSignals(True)
        try:
            self.list_plot_items.clear()
            self._current_plot_item_indices = []
            current_view_id = self._get_current_plot_view_id()
            for index, item in enumerate(self.plot_items):
                if item.chart_id != current_view_id:
                    continue
                version_text = f' {item.version_id}' if item.version_id else ''
                mode = (
                    getattr(item, 'draw_mode', DRAW_MODE_LINE)
                    or DRAW_MODE_LINE
                )
                if mode not in DRAW_MODE_LABELS:
                    mode = DRAW_MODE_LINE
                mode_label = DRAW_MODE_LABELS[mode]
                mode_text = '' if mode == DRAW_MODE_LINE else f'  ·  {mode_label}'
                x_col = str(getattr(item, 'x_col_name', '') or '')
                x_text = f'  ·  X:{x_col}' if x_col else ''
                text = (
                    f'{item.col_name}{version_text}  ·  '
                    f'{item.label}{mode_text}{x_text}'
                )
                list_item = QListWidgetItem(text)
                list_item.setForeground(QColor(item.color))
                marker_size = float(
                    getattr(item, 'marker_size', DEFAULT_MARKER_SIZE)
                )
                list_item.setToolTip(
                    f'{item.label}\n绘制方式：{mode_label} · '
                    f'点大小：{marker_size:g} pt\n'
                    f'横坐标：{x_col or "数据序列"}'
                )
                self.list_plot_items.addItem(list_item)
                self._current_plot_item_indices.append(index)
                if index in selected_real:
                    list_item.setSelected(True)
        finally:
            self.list_plot_items.blockSignals(False)
        self._refresh_plot_target_indicator()

    # ---------- 曲线绘制方式 / 点大小 ----------

    def _selected_plot_items(self):
        """返回曲线列表中选中的真实绘图项（跨版本/数据集时按索引映射）。"""
        items = []
        for list_item in self.list_plot_items.selectedItems():
            row = self.list_plot_items.row(list_item)
            if not (0 <= row < len(self._current_plot_item_indices)):
                continue
            real_index = self._current_plot_item_indices[row]
            if 0 <= real_index < len(self.plot_items):
                items.append(self.plot_items[real_index])
        return items

    def _sync_draw_controls(self, mode, marker_size):
        """把选中曲线的绘制方式回填到控件（不触发应用）。"""
        if not hasattr(self, 'combo_draw_mode'):
            return
        if mode not in DRAW_MODE_LABELS:
            mode = DRAW_MODE_LINE
        self.combo_draw_mode.blockSignals(True)
        try:
            index = self.combo_draw_mode.findData(mode)
            if index >= 0:
                self.combo_draw_mode.setCurrentIndex(index)
        finally:
            self.combo_draw_mode.blockSignals(False)
        try:
            value = float(marker_size)
        except (TypeError, ValueError):
            value = DEFAULT_MARKER_SIZE
        if value <= 0:
            value = DEFAULT_MARKER_SIZE
        value = min(
            max(value, self.spin_marker_size.minimum()),
            self.spin_marker_size.maximum(),
        )
        self.spin_marker_size.blockSignals(True)
        try:
            self.spin_marker_size.setValue(value)
        finally:
            self.spin_marker_size.blockSignals(False)

    def _on_plot_selection_changed(self):
        items = self._selected_plot_items()
        if not items:
            return
        first = items[0]
        self._sync_draw_controls(
            getattr(first, 'draw_mode', DRAW_MODE_LINE),
            getattr(first, 'marker_size', DEFAULT_MARKER_SIZE),
        )
        self._sync_x_axis_control(getattr(first, 'x_col_name', ''))

    def _sync_x_axis_control(self, x_col):
        """把选中曲线的横坐标列回填到下拉（不触发应用）。"""
        if not hasattr(self, 'combo_x_column'):
            return
        x_col = str(x_col or '')
        self.combo_x_column.blockSignals(True)
        try:
            index = self.combo_x_column.findData(x_col) if x_col else 0
            if x_col and index < 0:
                # 曲线来自其它数据集/版本时，临时补一项以便正确显示
                self.combo_x_column.addItem(x_col, x_col)
                index = self.combo_x_column.count() - 1
            self.combo_x_column.setCurrentIndex(max(index, 0))
        finally:
            self.combo_x_column.blockSignals(False)

    def _on_x_axis_changed(self, *_args):
        """横坐标列变化：有选中曲线立即应用并重绘，否则作为新曲线默认值。"""
        x_col = self.combo_x_column.currentData() or ''
        x_label = x_col or '数据序列'
        items = self._selected_plot_items()
        if not items:
            self._set_status(f'新曲线横坐标：{x_label}')
            return
        changed = False
        for item in items:
            if str(getattr(item, 'x_col_name', '') or '') != x_col:
                item.x_col_name = x_col
                changed = True
        if not changed:
            return
        self._update_plot_list(keep_selection=True)
        view = self._get_current_plot_view()
        if view is not None:
            self._redraw_view(view)
        logger.info(
            '用户操作: 设置曲线横坐标 %s（%s 条）', x_label, len(items)
        )
        self._set_status(f'已设置横坐标：{x_label}（{len(items)} 条曲线）')

    def _on_draw_style_changed(self, *_args):
        """绘制方式/点大小变化：有选中曲线立即应用并重绘，否则记为默认值。"""
        mode = self.combo_draw_mode.currentData() or DRAW_MODE_LINE
        size = float(self.spin_marker_size.value())
        label = DRAW_MODE_LABELS.get(mode, DRAW_MODE_LABELS[DRAW_MODE_LINE])
        items = self._selected_plot_items()
        if not items:
            self._set_status(
                f'新曲线默认绘制方式：{label}（点大小 {size:g} pt）'
            )
            return
        changed = False
        for item in items:
            old_mode = getattr(item, 'draw_mode', DRAW_MODE_LINE)
            old_size = float(getattr(item, 'marker_size', DEFAULT_MARKER_SIZE))
            if old_mode != mode or old_size != size:
                item.draw_mode = mode
                item.marker_size = size
                changed = True
        if not changed:
            return
        self._update_plot_list(keep_selection=True)
        view = self._get_current_plot_view()
        if view is not None:
            self._redraw_view(view)
        logger.info(
            '用户操作: 设置曲线绘制方式 %s / 点大小 %.1f pt（%s 条）',
            label, size, len(items),
        )
        self._set_status(
            f'已应用绘制方式：{label}（点大小 {size:g} pt，{len(items)} 条曲线）'
        )

    def _redraw_view(self, view):
        """只重绘指定图组（不弹图窗），用于样式/绘制方式即时预览。"""
        self._ensure_view_axes(view)
        self._do_plot(view.canvas.axes, view)
        self._update_table_view(view)
        view.canvas.draw_idle()

    def remove_selected_plot_item(self):
        selected = self.list_plot_items.selectedItems()
        if not selected:
            return
        rows = sorted(
            {
                self.list_plot_items.row(item)
                for item in selected
            },
            reverse=True,
        )
        removed = []
        for row in rows:
            if 0 <= row < len(self._current_plot_item_indices):
                real_index = self._current_plot_item_indices[row]
                removed.append(self.plot_items.pop(real_index))
        self._update_plot_list()
        for item in removed:
            logger.info('用户操作: 移除绘图项（%s）', item.label)
        if removed:
            self._set_status(f'已从当前图组移除 {len(removed)} 条曲线')

    def clear_all_plot_items(self):
        current_view_id = self._get_current_plot_view_id()
        if current_view_id is None:
            return
        count = sum(
            1 for item in self.plot_items if item.chart_id == current_view_id
        )
        if count:
            reply = QMessageBox.question(
                self,
                '清空曲线',
                f'将清空当前图组的 {count} 条曲线并清空画布。\n\n确定清空？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
        self.plot_items = [
            item for item in self.plot_items if item.chart_id != current_view_id
        ]
        self._update_plot_list()
        view = self._get_current_plot_view()
        if view is not None:
            mark_empty(view.canvas, EMPTY_CANVAS_HINT)
            view.txt_stats.setText('(无数据)')
        logger.info('用户操作: 清空当前图组曲线 (%s 条)', count)
        self._set_status(f'已清空当前图组曲线（{count} 条）')

    # ==================== 绘图 ====================

    def _ensure_view_axes(self, view):
        canvas = view.canvas
        rows = max(1, int(getattr(view, 'subplot_rows', 1) or 1))
        cols = max(1, int(getattr(view, 'subplot_cols', 1) or 1))
        sharex = bool(getattr(view, 'sharex', False))
        sharey = bool(getattr(view, 'sharey', False))
        if (rows, cols, sharex, sharey) != (
            canvas.layout_shape + canvas.share_flags
        ):
            PLOT_LINKER.unregister(canvas)
            canvas.setup_axes(rows, cols, sharex=sharex, sharey=sharey)
            PLOT_LINKER.register(canvas)
        return canvas

    def plot_data(self):
        view = self._get_current_plot_view()
        if view is None:
            return
        canvas = self._ensure_view_axes(view)
        self._do_plot(canvas.axes, view)
        self._update_table_view(view)
        canvas.draw()
        count = sum(
            1 for item in self.plot_items if item.chart_id == view.view_id
        )
        logger.info(
            '用户操作: 绘制图表：%s (%s 条曲线)', view.name, count
        )
        self._set_status(
            f'绘图完成: {view.name}（{count} 条曲线）'
            if count
            else f'{view.name} 还没有曲线'
        )

    def plot_data_overlay(self):
        view = self._get_current_plot_view()
        if view is None:
            return
        canvas = self._ensure_view_axes(view)
        self._do_plot(canvas.axes, view, overlay=True)
        self._update_table_view(view)
        canvas.draw()
        self._set_status(
            f'已叠加重绘: {view.name}（保留当前缩放范围）'
        )

    # ---------- 外置图窗 ----------

    def show_current_figure(self, overlay=False):
        """按当前图组重绘，并在独立图窗中打开（绘图不嵌入主界面）。"""
        view = self._get_current_plot_view()
        if view is None:
            return
        if not any(item.chart_id == view.view_id for item in self.plot_items):
            QMessageBox.information(
                self, '提示', '当前图组还没有曲线，请先加入变量。'
            )
            return
        canvas = self._ensure_view_axes(view)
        try:
            self._do_plot(canvas.axes, view, overlay=overlay)
            self._update_table_view(view)
            canvas.draw()
        except Exception as exc:
            handle_ui_exception(self, logger, '绘制图窗', exc)
            return
        self._show_view_window(view)
        count = sum(
            1 for item in self.plot_items if item.chart_id == view.view_id
        )
        logger.info('用户操作: 打开图窗：%s (%s 条曲线)', view.name, count)
        self._set_status(f'已在独立图窗中显示: {view.name}（{count} 条曲线）')

    def _show_view_window(self, view):
        dataset = self._get_active_dataset()
        dataset_text = dataset.label if dataset is not None else '数据'
        version = self._active_version()
        version_text = f' · {version.version_id}' if version is not None else ''
        self.figure_windows.show(
            view.view_id,
            view.canvas,
            f'{dataset_text}{version_text} · {view.name}',
            parent=self,
            profile=getattr(view, 'style', 'paper_compact'),
            default_base=str(self._default_figure_base(view)),
            save_callback=lambda _window: self._save_view_to_default(view),
        )

    def _default_figure_base(self, view):
        dataset = self._get_active_dataset()
        if dataset is None:
            stem = 'plot'
            directory = Path.home()
        else:
            stem = Path(dataset.data_filepath).stem or 'plot'
            directory = Path(self._export_default_dir(dataset))
        items = [
            item for item in self.plot_items
            if item.chart_id == view.view_id
        ]
        version_id = items[0].version_id if items else 'raw'
        index = (
            self._plot_tab_order.index(view.view_id) + 1
            if view.view_id in self._plot_tab_order else 1
        )
        name = default_export_basename(
            stem, [version_id, f'figure_{index:02d}']
        )
        return directory / name

    def _save_view_to_default(self, view):
        if not any(item.chart_id == view.view_id for item in self.plot_items):
            QMessageBox.information(
                self, '提示', '当前图组没有可保存的曲线。'
            )
            return None
        self._ensure_view_axes(view)
        self._do_plot(view.canvas.axes, view)
        try:
            paths = save_figure_png_pdf(
                view.canvas.figure,
                self._default_figure_base(view),
                dpi=600,
                profile=getattr(view, 'style', 'paper_compact'),
            )
        except Exception as exc:
            handle_ui_exception(self, logger, '保存图窗', exc)
            return None
        logger.info(
            '用户操作: 保存图窗 %s -> %s',
            view.name,
            '、'.join(os.path.basename(path) for path in paths),
        )
        self._set_status(
            '已保存图窗: ' + '、'.join(os.path.basename(path) for path in paths)
        )
        return paths

    def save_current_figure(self):
        view = self._get_current_plot_view()
        if view is None:
            return
        self._save_view_to_default(view)

    def _do_plot(self, ax, plot_view, overlay=False):
        canvas = plot_view.canvas
        axes_list = list(getattr(canvas, 'axes_list', None) or [ax])
        saved_limits = None
        if overlay:
            saved_limits = [
                (axis.get_xlim(), axis.get_ylim()) for axis in axes_list
            ]
        for axis in axes_list:
            axis.clear()

        items = [
            item
            for item in self.plot_items
            if item.chart_id == plot_view.view_id
        ]
        if not items:
            mark_empty(canvas, EMPTY_CANVAS_HINT)
            plot_view.txt_stats.setText('(无数据)')
            return
        mode = getattr(plot_view, 'subplot_mode', 'auto') or 'auto'
        n_cells = max(1, len(axes_list))
        profile = getattr(plot_view, 'style', None) or 'paper_compact'
        # 同一数据源/版本内只显示变量名（旧项目观感）；跨源/跨版本时
        # 才退回「文件 | 变量 [版本]」的完整标签，避免图例互相掩盖。
        sources = {(item.dataset_id, item.version_id) for item in items}
        compact_legend = len(sources) == 1

        stats_lines = []
        # 每个子图实际使用的横坐标标题集合：单一时用列名，混合时退回「数据序列」
        axis_x_labels = {}
        with style_profile(profile):
            for index, item in enumerate(items):
                data = item.get_data(self.datasets)
                if data is None or len(data) == 0:
                    continue
                x_col = str(getattr(item, 'x_col_name', '') or '')
                x_data = None
                if x_col:
                    try:
                        x_data = item.get_x_data(self.datasets)
                    except Exception:
                        x_data = None
                    if x_data is None or len(x_data) == 0:
                        # 列在当前版本缺失时回退到数据序列，曲线不消失
                        x_data = None
                x_label = x_col if x_data is not None else '数据序列'
                target = axes_list[0] if mode == 'all' else axes_list[
                    index % n_cells
                ]
                target.set_facecolor('white')
                display_label = item.col_name if compact_legend else item.label
                plot_values(
                    target,
                    data,
                    label=display_label,
                    color=item.color,
                    linestyle=item.linestyle,
                    draw_mode=getattr(item, 'draw_mode', DRAW_MODE_LINE),
                    marker_size=getattr(
                        item, 'marker_size', DEFAULT_MARKER_SIZE
                    ),
                    x_values=x_data,
                )
                axis_x_labels.setdefault(id(target), set()).add(x_label)
                if self.chk_show_stats.isChecked():
                    line = self._format_stats_line(
                        display_label, data
                    )
                    if line:
                        stats_lines.append(line)

            show_grid = self.chk_grid.isChecked()
            for axis in axes_list:
                line_labels = [
                    line.get_label()
                    for line in axis.get_lines()
                    if not str(line.get_label()).startswith('_')
                ]
                ylabel = line_labels[0] if len(line_labels) == 1 else '数值'
                x_labels = axis_x_labels.get(id(axis), set())
                if len(x_labels) == 1:
                    xlabel = next(iter(x_labels))
                else:
                    xlabel = '数据序列'
                finish_axis_style(
                    axis,
                    grid=show_grid,
                    xlabel=xlabel,
                    ylabel=ylabel,
                    legend=True,
                )
            canvas.figure.tight_layout(pad=0.9)

        if saved_limits is not None and len(saved_limits) == len(axes_list):
            for axis, (xlim, ylim) in zip(axes_list, saved_limits):
                axis.set_xlim(xlim)
                axis.set_ylim(ylim)

        if stats_lines:
            text = '\n'.join(stats_lines)
        else:
            text = '(无数据)'
        plot_view.stats_text = text
        plot_view.txt_stats.setText(text)

    @staticmethod
    def _format_stats_line(label, data):
        values = np.asarray(data, dtype=float)
        values = values[np.isfinite(values)]
        if values.size == 0:
            return f'{label}：无有效数值'
        return (
            f'{label}   μ={values.mean():.4g}  σ={values.std():.4g}  '
            f'min={values.min():.4g}  max={values.max():.4g}  '
            f'N={values.size:,}'
        )

    # ==================== 视图设置 ====================

    def on_show_stats_toggled(self, checked):
        for view in self.plot_views.values():
            view.txt_stats.setVisible(bool(checked))

    def on_grid_toggled(self, _checked):
        view = self._get_current_plot_view()
        if view is None:
            return
        self._do_plot(view.canvas.axes, view)
        view.canvas.draw_idle()

    def on_display_mode_changed(self, index):
        view = self._get_current_plot_view()
        if view is None or view.display_stack is None:
            return
        view.display_stack.setCurrentIndex(index)
        if index == 1:
            self._update_table_view(view)
        self._set_status(
            {0: '已切换为图组列表', 1: '已切换为表格显示'}.get(
                index, '已切换为真值结果视图'
            )
        )

    def on_figure_format_changed(self, _index=None):
        view = self._get_current_plot_view()
        if view is None:
            return
        preset = self.combo_fig_size.currentText()
        aspect = self.combo_aspect.currentText()
        apply_figure_size(view.canvas.figure, preset, aspect)
        view.canvas.figure.tight_layout(pad=0.9)
        view.canvas.draw()
        self._set_status(f'图片尺寸: {preset} / 比例: {aspect}')

    def on_style_changed(self, _index=None):
        view = self._get_current_plot_view()
        if view is None:
            return
        view.style = self._current_style_profile()
        self._do_plot(view.canvas.axes, view)
        view.canvas.draw()
        self._set_status(f'出图样式: {self.combo_style.currentText()}')

    def on_subplot_layout_changed(self, *_args):
        """子图行列 / 共享轴 / 分配方式变化 → 重建当前页网格并重绘。"""
        view = self._get_current_plot_view()
        if view is None:
            return
        rows = int(self.spin_sub_rows.value())
        cols = int(self.spin_sub_cols.value())
        sharex = bool(self.chk_sharex.isChecked())
        sharey = bool(self.chk_sharey.isChecked())
        mode = 'auto' if self.combo_subplot_mode.currentIndex() == 0 else 'all'
        view.subplot_rows = rows
        view.subplot_cols = cols
        view.sharex = sharex
        view.sharey = sharey
        view.subplot_mode = mode
        PLOT_LINKER.unregister(view.canvas)
        view.canvas.setup_axes(rows, cols, sharex=sharex, sharey=sharey)
        PLOT_LINKER.register(view.canvas)
        self.plot_data()
        self._set_status(
            f'子图布局: {rows}×{cols} · 共享X={sharex} 共享Y={sharey}'
        )

    def on_cross_link_toggled(self, checked):
        PLOT_LINKER.set_enabled(bool(checked))
        state = '开启' if checked else '关闭'
        self._set_status(f'跨图联动: {state}')
        logger.info('用户操作: 跨图联动 %s', state)

    def reset_view(self):
        view = self._get_current_plot_view()
        if view is None:
            return
        for axis in getattr(view.canvas, 'axes_list', None) or []:
            axis.relim()
            axis.autoscale_view()
        view.canvas.draw()
        logger.info('用户操作: 重置视图：%s', view.name)
        self._set_status('视图已重置')

    # ==================== 数据源移除 / 重载 ====================

    def reload_active_dataset(self):
        dataset = self._get_active_dataset()
        if dataset is None:
            return
        if self._version_busy:
            self._set_status('已有数据版本任务在后台运行，请稍候')
            return
        dataset_id = dataset.dataset_id
        logger.info('用户操作: 重载数据集（%s）', dataset.label)

        def load_payload():
            col_file = dataset.col_filepath
            if dataset.col_filepath and os.path.isfile(dataset.col_filepath):
                col_names = DataLoader.load_column_names(dataset.col_filepath)
            else:
                col_names = None
                col_file = ''
            dataframe = DataLoader.load_data(
                dataset.data_filepath, col_names, validate_limits=False
            )
            store = None
            warning = ''
            try:
                store = VersionStore.open(
                    dataset.data_filepath, dataframe, col_file
                )
                warning = store.warning
            except Exception as exc:
                warning = f'版本记录不可用：{safe_exception_message(exc)}'
                logger.warning('重载时版本记录初始化失败：%s', warning)
            return {
                'dataframe': dataframe,
                'version_store': store,
                'version_warning': warning,
            }

        def on_success(payload):
            target = self.datasets.get(dataset_id)
            if target is None:
                return
            target.df = payload['dataframe']
            target.original_df = target.df
            target.set_range(0, len(target.df))
            store = payload.get('version_store')
            target.version_store = store
            target.current_version_id = (
                store.current_version_id if store is not None else ''
            )
            if self.active_dataset_id == dataset_id:
                self.set_active_dataset(dataset_id)
            else:
                self._refresh_dataset_list()
            self._redraw_all_views()
            logger.info(
                '重载成功: %s, shape=%s', target.label, target.df.shape
            )
            self._set_status(f'已重载: {target.label}')
            if payload.get('version_warning'):
                QMessageBox.warning(
                    self,
                    '版本记录未完全可用',
                    payload['version_warning'],
                )

        def on_failure(exc):
            logger.error('重载失败: %s', safe_exception_message(exc))
            handle_ui_exception(self, logger, '重载数据', exc)

        self._run_version_task(
            label='重载数据文件',
            task=load_payload,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(dataset.df),
        )

    def remove_active_dataset(self):
        dataset = self._get_active_dataset()
        if dataset is None:
            return
        dataset_id = dataset.dataset_id
        label = dataset.label
        item_count = sum(
            1 for item in self.plot_items if item.dataset_id == dataset_id
        )
        reply = QMessageBox.question(
            self,
            '移除数据集',
            f'将移除数据集「{label}」：\n'
            f'  本数据集含 {item_count} 条绘图曲线\n'
            f'  移除后这些曲线会一并丢弃（磁盘文件与版本记录保留）。\n\n'
            '确定移除？',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.plot_items = [
            item for item in self.plot_items if item.dataset_id != dataset_id
        ]
        self.datasets.pop(dataset_id, None)
        logger.info('用户操作: 移除数据集（%s (id=%s)）', label, dataset_id)

        if self.datasets:
            self.set_active_dataset(sorted(self.datasets.keys())[0])
        else:
            self.active_dataset_id = None
            self.current_df = None
            self.col_names = []
            self.data_filepath = ''
            self.col_filepath = ''
            self.list_datasets.clear()
            self._show_dataset_placeholder()
            self.list_columns.clear()
            self.combo_range_col.clear()
            self.combo_filter_col.clear()
            self.tree_versions.clear()
            self.lbl_version_detail.setText('加载数据后显示版本记录')
            set_elided_text(self.lbl_data_file, '未加载数据')
            self.lbl_total_rows.setText('共 0 行')
            self._update_action_states()
            logger.info('数据集已全部清空 (移除最后一个数据集)')

        self._update_plot_list()
        self._redraw_all_views()

    def clear_all_datasets(self):
        count = len(self.datasets)
        if count == 0:
            return
        item_count = len(self.plot_items)
        if count > 3:
            from PyQt5.QtWidgets import QInputDialog

            text, ok = QInputDialog.getText(
                self,
                '清空全部数据集',
                f'将清空 {count} 个数据集（含 {item_count} 个绘图项），'
                '此操作不可撤销。\n'
                f'请输入数据集数量 {count} 以确认：',
            )
            if not ok or text.strip() != str(count):
                return
        else:
            reply = QMessageBox.question(
                self,
                '清空全部数据集',
                f'将清空 {count} 个数据集（含 {item_count} 个绘图项），'
                '此操作不可撤销。\n\n确定清空？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        self.datasets.clear()
        self.active_dataset_id = None
        self.current_df = None
        self.col_names = []
        self.data_filepath = ''
        self.col_filepath = ''
        self.plot_items.clear()
        self._update_plot_list()
        self.list_datasets.clear()
        self._show_dataset_placeholder()
        self.list_columns.clear()
        self.combo_range_col.clear()
        self.combo_filter_col.clear()
        self.tree_versions.clear()
        self.lbl_version_detail.setText('加载数据后显示版本记录')
        set_elided_text(self.lbl_data_file, '未加载数据')
        self.lbl_total_rows.setText('共 0 行')
        self._update_action_states()
        self._redraw_all_views()
        logger.info('用户操作: 清空全部数据集 (共移除 %s 个)', count)
        self._set_status('已清空全部数据集')

    def _redraw_all_views(self):
        for view in self.plot_views.values():
            self._ensure_view_axes(view)
            if any(item.chart_id == view.view_id for item in self.plot_items):
                self._do_plot(view.canvas.axes, view)
            else:
                mark_empty(view.canvas, EMPTY_CANVAS_HINT)
                view.txt_stats.setText('(无数据)')
            view.canvas.draw_idle()

    def _update_action_states(self):
        dataset = self._get_active_dataset()
        has_data = dataset is not None
        version = self._active_version()
        has_version = version is not None
        idle = not bool(getattr(self, '_version_busy', False))
        self.list_datasets.setEnabled(idle)
        self.tree_versions.setEnabled(has_version and idle)

        for button in (
            self.btn_reload_active,
            self.btn_remove_dataset,
            self.btn_clear_datasets,
        ):
            button.setEnabled(has_data and idle)
        for button in (
            self.btn_pick_range,
            self.btn_slice,
            self.btn_filter,
            self.btn_clean,
            self.btn_slice_then_filter,
            self.btn_keep_columns,
            self.btn_delete_version,
            self.btn_go_parent,
            self.btn_go_root,
        ):
            button.setEnabled(has_version and idle)
        self.btn_add_to_plot.setEnabled(has_data and idle)
        self.btn_select_all.setEnabled(has_data and idle)
        self.btn_deselect_all.setEnabled(has_data and idle)
        for widget in (self.spin_start, self.spin_end):
            widget.setEnabled(has_version and idle)
        for combo in (
            self.combo_range_col,
            self.combo_filter_col,
            self.edit_filter_min,
            self.edit_filter_max,
        ):
            combo.setEnabled(has_version and idle)

    # ==================== 导出 ====================

    def export_current_plot(self):
        view = self._get_current_plot_view()
        if view is None:
            return
        items = [
            item for item in self.plot_items if item.chart_id == view.view_id
        ]
        if not items:
            msg = '当前图组没有可导出的曲线，请先添加绘图项。'
            logger.warning('导出失败: %s', msg)
            QMessageBox.information(self, '提示', msg)
            return

        first_dataset = self.datasets.get(items[0].dataset_id)
        file_label = (
            first_dataset.label if first_dataset is not None else 'plot'
        )
        version_text = items[0].version_id or 'raw'
        figure_index = (
            self._plot_tab_order.index(view.view_id) + 1
            if view.view_id in self._plot_tab_order else 1
        )
        default_name = default_export_basename(
            file_label, [version_text, f'figure_{figure_index:02d}']
        )
        default_dir = self._export_default_dir(first_dataset)
        default_path = os.path.join(default_dir, f'{default_name}.png')

        filepath, selected_filter = QFileDialog.getSaveFileName(
            self,
            '导出高清图',
            default_path,
            'PNG 图片 (*.png);;PDF 矢量图 (*.pdf);;'
            'SVG 矢量图 (*.svg);;TIFF 图片 (*.tiff);;所有文件 (*.*)',
        )
        if not filepath:
            logger.info('用户操作: 取消导出图片')
            return

        extension = Path(filepath).suffix.lower()
        if not extension:
            if 'PDF' in selected_filter:
                filepath += '.pdf'
            elif 'SVG' in selected_filter:
                filepath += '.svg'
            elif 'TIFF' in selected_filter:
                filepath += '.tiff'
            else:
                filepath += '.png'
            extension = Path(filepath).suffix.lower()

        options = self._ask_export_options(extension == '.png')
        if options is None:
            logger.info('用户操作: 取消导出图片（导出选项）')
            return
        target_width_cm, make_pdf_pair = options

        paths = [filepath]
        if make_pdf_pair and extension == '.png':
            paths.append(str(Path(filepath).with_suffix('.pdf')))

        if self._export_thread is not None:
            self._set_status('已有图片导出任务正在后台运行')
            return
        export_task_name = f'高清图导出：{os.path.basename(filepath)}'
        ensure_task_can_start(self, export_task_name)
        self._export_task_name = export_task_name

        # 导出宽高按目标宽度等比缩放，结束后恢复屏幕尺寸
        self._export_restore_figsize = view.canvas.figure.get_size_inches()
        self._export_view = view
        if target_width_cm:
            new_size = scaled_size_for_width(
                view.canvas.figure, target_width_cm
            )
            view.canvas.figure.set_size_inches(new_size, forward=True)
            view.canvas.figure.tight_layout(pad=0.9)
            view.canvas.draw()

        self._export_paths = paths
        thread = QThread(self)
        worker = FigureExportWorker(
            view.canvas.figure,
            paths,
            dpi=600,
            profile=getattr(view, 'style', 'paper_compact'),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_plot_export_succeeded)
        worker.failed.connect(self._on_plot_export_failed)
        worker.cancelled.connect(self._on_plot_export_cancelled)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        worker.succeeded.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        worker.cancelled.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_plot_export_thread_finished)
        self._export_thread = thread
        self._export_worker = worker
        self.btn_export.setEnabled(False)
        self._export_task_version = register_background_task(
            self, export_task_name, thread, worker, worker.cancel
        )
        thread.start()

    def _export_default_dir(self, dataset):
        if dataset is None:
            return str(Path.home())
        base = Path(dataset.data_filepath).parent
        image_dir = base / 'image'
        try:
            image_dir.mkdir(parents=True, exist_ok=True)
            return str(image_dir)
        except OSError:
            return str(base)

    def _ask_export_options(self, png_selected):
        dialog = QDialog(self)
        dialog.setWindowTitle('导出尺寸')
        form = QFormLayout(dialog)
        combo_size = QComboBox()
        combo_size.addItems(list(EXPORT_WIDTH_PRESETS_CM))
        combo_size.setToolTip('按目标宽度导出，高度自动等比缩放')
        form.addRow('图片宽度:', combo_size)

        pair_checkbox = QCheckBox('同时生成同名 PDF（600 dpi，便于插入报告）')
        pair_checkbox.setChecked(bool(png_selected))
        pair_checkbox.setVisible(bool(png_selected))
        if png_selected:
            form.addRow('', pair_checkbox)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec_() != QDialog.Accepted:
            return None
        width = EXPORT_WIDTH_PRESETS_CM.get(combo_size.currentText())
        return width, bool(png_selected and pair_checkbox.isChecked())

    def _on_plot_export_succeeded(self, filepath):
        if not task_result_is_current(
            self, self._export_task_name, self._export_task_version
        ):
            return
        names = [os.path.basename(path) for path in self._export_paths]
        if not names:
            names = [os.path.basename(filepath)]
        logger.info('用户操作: 导出图片：%s', '、'.join(names))
        self._set_status(f'已导出高清图: {"、".join(names)}')

    def _on_plot_export_failed(self, message):
        if not task_result_is_current(
            self, self._export_task_name, self._export_task_version
        ):
            return
        handle_ui_exception(self, logger, '导出图片', ExportError(message))

    def _on_plot_export_cancelled(self, message):
        if not task_result_is_current(
            self, self._export_task_name, self._export_task_version
        ):
            return
        logger.info(message)
        self._set_status(message)

    def _on_plot_export_thread_finished(self):
        view = self._export_view
        if view is not None and self._export_restore_figsize is not None:
            view.canvas.figure.set_size_inches(
                self._export_restore_figsize, forward=True
            )
            view.canvas.figure.tight_layout(pad=0.9)
            view.canvas.draw_idle()
        self._export_restore_figsize = None
        self._export_view = None
        self._export_worker = None
        self._export_thread = None
        self._export_paths = []
        self.btn_export.setEnabled(True)

    # ==================== 通用 ====================

    def _set_status(self, message):
        status = getattr(self.main_window, 'status_label', None)
        if status is not None:
            status.setText(str(message))

    def closeEvent(self, event):
        """主窗口关闭时收起全部外置图窗（画布随面板销毁）。"""
        try:
            self.figure_windows.close_all()
        finally:
            if self.truth_panel is not None:
                try:
                    self.truth_panel._compare_figure_windows.close_all()
                except RuntimeError:
                    pass
            super().closeEvent(event)

__all__ = [
    'DatasetLoadWorker',
    'FigureExportWorker',
    'SeriesTableModel',
    'VisualizationPanel',
]
