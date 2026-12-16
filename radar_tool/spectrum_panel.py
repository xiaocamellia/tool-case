"""频谱分析面板：任意列 FFT / 功率谱 / 瀑布图 / 小波 / 自相关 / 跳点诊断。

职责边界
--------
* 数据加载复用 ``DataLoader``（与数据可视化同一导入链路），支持任意数值列。
* 采样率可手动输入，也可由时间列推导；分析方法与参数全部可调并持久化。
* 计算全部走 ``spectrum_core``；本模块只做 UI、绘图与后台线程调度。
* 规则式「分析建议」卡片：体检当前列后给出推荐方法与参数，可一键应用。
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import numpy as np
from PyQt5.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter, QTabWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)
from matplotlib.backends.backend_qt5agg import (
    FigureCanvasQTAgg as FigureCanvas,
)
from matplotlib.figure import Figure

from .background_tasks import (
    ensure_task_can_start, register_background_task, task_result_is_current,
)
from .data_loader import DataLoader
from .errors import ValidationError, safe_exception_message
from .logger import get_logger
from .plotting import export_figure
from .plotting import draw_empty_state_emblem
from .ui_layout import (
    ResponsiveSplitMixin, bounded_scroll, flow_row, hug_list_height,
    limit_input_widths, make_chart_toolbar, sync_form_label_width,
)
from .ui_theme import (
    SIZES_PX, CHART_COLORS, make_font, set_button_icon, set_text_tone, set_prop,
    style_primary_button,
)
from . import spectrum_core as core

logger = get_logger('spectrum_panel')

_TASK_NAME = '频谱分析'
_SETTINGS_PREFIX = 'spectrum/param/'
_ASYNC_LOAD_BYTES = 2 * 1024 * 1024

#: 分析方法下拉：key -> 标签（顺序即展示顺序）
_METHOD_CHOICES: List[Tuple[str, str]] = [
    (key, core.METHOD_LABELS[key]) for key in
    ('fft', 'welch', 'periodogram', 'lomb', 'stft', 'cwt', 'acf', 'jumps')
]


def _load_dataset_payload(filepath: str) -> dict:
    """读取数据文件（自动匹配列名文件），返回列名到 numpy 数组的映射。"""
    col_file = DataLoader.auto_find_column_file(filepath)
    col_names = None
    if col_file and os.path.isfile(col_file):
        col_names = DataLoader.load_column_names(col_file)
    dataframe = DataLoader.load_data(filepath, col_names, validate_limits=False)
    columns: List[Tuple[str, np.ndarray]] = []
    for name in dataframe.columns:
        values = np.asarray(dataframe[name], dtype=np.float64).ravel()
        columns.append((str(name), values))
    return {
        'filepath': filepath,
        'label': os.path.basename(filepath),
        'columns': columns,
    }


class SpectrumLoadWorker(QObject):
    """在后台线程解析大数据文件，避免加载几百 MB TXT 时冻结界面。"""

    progress = pyqtSignal(int, str)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(object)
    cancelled = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, filepath: str):
        super().__init__()
        self.filepath = filepath
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.progress.emit(5, f'正在加载 {os.path.basename(self.filepath)}')
            if self._cancel:
                self.cancelled.emit('数据加载已取消')
                return
            payload = _load_dataset_payload(self.filepath)
            if self._cancel:
                self.cancelled.emit('数据加载已取消')
                return
            self.progress.emit(100, '数据加载完成')
            self.succeeded.emit(payload)
        except Exception as exc:
            if self._cancel:
                self.cancelled.emit('数据加载已取消')
            else:
                self.failed.emit(exc)
        finally:
            self.finished.emit()


# ==========================================================================
# 后台计算 Worker
# ==========================================================================



def _empty_axes(fig, canvas, message='暂无结果 · 请先加载数据并分析'):
    """空态画布：隐藏刻度与边框 + 居中提示（评审 P1-1）。

    只 fig.clear() 时 matplotlib 会画 0.0~1.0 占位刻度，容易被误读成已有数据。
    """
    ax = fig.add_subplot(111)
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)
    draw_empty_state_emblem(ax)
    ax.text(0.5, 0.36, message, ha='center', va='center', transform=ax.transAxes,
            color='#8592A2', fontsize=12)
    canvas.draw_idle()

class SpectrumComputeWorker(QObject):
    """在后台线程执行一组频谱/时频分析请求。"""

    progress = pyqtSignal(int, str)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, requests: List[dict]):
        super().__init__()
        self._requests = list(requests)
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        results: Dict[str, object] = {}
        try:
            total = max(len(self._requests), 1)
            for i, req in enumerate(self._requests):
                if self._cancel:
                    self.cancelled.emit('已取消')
                    return
                method = req['method']
                self.progress.emit(int(i * 100 / total), core.METHOD_LABELS.get(method, method))
                params = req.get('params') or {}
                y = req['y']
                fs = float(req.get('fs') or 1.0)
                if method == 'fft':
                    results['fft'] = core.amplitude_spectrum(
                        y, fs,
                        window=params.get('window', 'hann'),
                        nperseg=int(params.get('nperseg') or 0),
                        pad_factor=int(params.get('pad_factor') or 1),
                        detrend=params.get('detrend', 'constant'),
                        freq_min=float(params.get('freq_min') or 0.0),
                        freq_max=float(params.get('freq_max') or 0.0),
                    )
                elif method == 'welch':
                    results['welch'] = core.welch_psd(
                        y, fs,
                        window=params.get('window', 'hann'),
                        nperseg=int(params.get('nperseg') or 0),
                        overlap_pct=float(params.get('overlap_pct') or 50.0),
                        detrend=params.get('detrend', 'constant'),
                        freq_min=float(params.get('freq_min') or 0.0),
                        freq_max=float(params.get('freq_max') or 0.0),
                        top_n=int(params.get('top_n') or 5),
                    )
                elif method == 'periodogram':
                    results['periodogram'] = core.periodogram_psd(
                        y, fs,
                        window=params.get('window', 'hann'),
                        detrend=params.get('detrend', 'constant'),
                        freq_min=float(params.get('freq_min') or 0.0),
                        freq_max=float(params.get('freq_max') or 0.0),
                        top_n=int(params.get('top_n') or 5),
                    )
                elif method == 'lomb':
                    t = req.get('t')
                    if t is None:
                        raise ValueError('Lomb-Scargle 需要先选择时间列')
                    results['lomb'] = core.lomb_scargle_psd(
                        t, y,
                        freq_min=float(params.get('freq_min') or 0.0),
                        freq_max=float(params.get('freq_max') or 0.0),
                        top_n=int(params.get('top_n') or 5),
                    )
                elif method == 'stft':
                    results['stft'] = core.stft_spectrogram(
                        y, fs,
                        window=params.get('window', 'hann'),
                        nperseg=int(params.get('nperseg') or 0),
                        overlap_pct=float(params.get('overlap_pct') or 75.0),
                        detrend=params.get('detrend', 'constant'),
                        freq_min=float(params.get('freq_min') or 0.0),
                        freq_max=float(params.get('freq_max') or 0.0),
                    )
                elif method == 'cwt':
                    results['cwt'] = core.cwt_scalogram(
                        y, fs,
                        wavelet=params.get('wavelet', 'morlet'),
                        vpo=int(params.get('vpo') or 8),
                        freq_min=float(params.get('freq_min') or 0.0),
                        freq_max=float(params.get('freq_max') or 0.0),
                    )
                elif method == 'acf':
                    results['acf'] = core.autocorrelation(
                        y, fs,
                        max_lag=int(params.get('acf_max_lag') or 0),
                    )
                elif method == 'jumps':
                    results['jumps'] = core.detect_jumps(
                        y, fs,
                        sigma=float(params.get('jump_sigma') or 6.0),
                        min_gap=int(params.get('jump_min_gap') or 5),
                    )
                else:
                    raise ValueError(f'未知分析方法: {method}')
            self.progress.emit(100, '完成')
            self.succeeded.emit({'results': results})
        except Exception as exc:  # noqa: BLE001 —— 全部异常经 failed 回 UI 线程
            self.failed.emit(safe_exception_message(exc, '频谱分析失败'))
        finally:
            self.finished.emit()


# ==========================================================================
# 面板
# ==========================================================================

class SpectrumPanel(QWidget, ResponsiveSplitMixin):
    """频谱 / 时频分析工作台。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.main_window = parent
        self._columns: List[Tuple[str, np.ndarray]] = []
        self._dataset_label = ''
        self._results: Dict[str, object] = {}
        self._recommendations: List[dict] = []
        self._compute_thread = None
        self._compute_worker = None
        self._compute_task_version = 0
        self._load_thread = None
        self._load_worker = None
        self._load_task_name = ''
        self._load_task_version = 0
        self._params_widgets: Dict[str, QWidget] = {}
        self._init_ui()
        self._load_persisted_params()
        logger.info('频谱分析面板已创建')

    # ------------------------------------------------------------------ UI
    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(8)

        heading = QHBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(8)
        # 页面标题由工作区栏唯一承担（I7）；这里只留一行 muted 说明。
        subtitle = QLabel('任意列 FFT · 功率谱 · 瀑布图 · 小波 · 振荡与周期性跳点诊断')
        set_text_tone(subtitle, 'muted')
        subtitle.setWordWrap(True)
        heading.addWidget(subtitle, 1)
        self.status_badge = QLabel('等待数据')
        self.status_badge.setAlignment(Qt.AlignCenter)
        self.status_badge.setMinimumWidth(120)
        self.status_badge.setObjectName('statusBadge')
        self._set_status('等待数据', 'idle')
        heading.addWidget(self.status_badge, 0, Qt.AlignRight)
        root.addLayout(heading)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._create_control_area())
        splitter.addWidget(self._create_result_area())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        self._splitter = splitter
        root.addWidget(splitter, 1)
        # 主操作常驻：左栏在 640 高窗口下要滚动，「开始分析」原先在滚动区
        # 底部、完全看不到。放到页脚固定一行，任何窗口高度都能点到。
        root.addWidget(self._row_actions())
        sync_form_label_width(self)
        # 控件下限统一压到 96px：QDoubleSpinBox 的 minimumSizeHint 会被
        # 6 位小数 + 单位后缀撑到 278px，把左栏撑出横向滚动条。
        limit_input_widths(self, min_width=SIZES_PX['ctrlMinW'])

    def _responsive_splits(self):
        return [(self._splitter, dict(weights=[1, 2], mins=[380, 460]))]

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_responsive_split()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_split()

    def _create_control_area(self) -> QWidget:
        # A11 归零：配置栏统一走 bounded_scroll（boundedPane）。
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 8, 4)
        layout.setSpacing(8)

        layout.addWidget(self._group_dataset())
        layout.addWidget(self._group_column_and_fs())
        layout.addWidget(self._group_method_params())
        layout.addWidget(self._group_advice())
        layout.addStretch(1)
        return bounded_scroll(container,
                              horizontal_policy=Qt.ScrollBarAlwaysOff)

    def _group_dataset(self) -> QGroupBox:
        box = QGroupBox('数据源')
        box.setProperty('dense', 'true')
        lay = QVBoxLayout(box)
        row = QHBoxLayout()
        self.btn_load = QPushButton('加载数据文件')
        self.btn_load.clicked.connect(self.load_data_file)
        set_button_icon(self.btn_load, 'file')
        row.addWidget(self.btn_load)
        self.btn_load_col = QPushButton('加载列名')
        self.btn_load_col.clicked.connect(self.load_column_file)
        set_button_icon(self.btn_load_col, 'file')
        row.addWidget(self.btn_load_col)
        row.addStretch(1)
        lay.addLayout(row)
        self.lbl_dataset = QLabel('尚未加载数据')
        self.lbl_dataset.setWordWrap(True)
        set_text_tone(self.lbl_dataset, 'muted')
        lay.addWidget(self.lbl_dataset)
        return box

    def _group_column_and_fs(self) -> QGroupBox:
        box = QGroupBox('分析列与采样')
        box.setProperty('dense', 'true')
        lay = QVBoxLayout(box)

        self.list_columns = QListWidget()
        self.list_columns.setSelectionMode(QAbstractItemView.SingleSelection)
        # 空态用列表上方的提示标签（不往列表里塞假数据行——那会被当真实列选中）
        self.lbl_columns_hint = QLabel('尚未加载数据 · 加载后在此选择分析列')
        self.lbl_columns_hint.setObjectName('textHint')
        lay.addWidget(self.lbl_columns_hint)
        hug_list_height(self.list_columns, empty_h=64, min_h=64)
        self.list_columns.itemSelectionChanged.connect(self._on_column_changed)
        lay.addWidget(self.list_columns)

        form = QFormLayout()
        self.combo_time_col = QComboBox()
        self.combo_time_col.setToolTip('可选：用于推导采样率 / Lomb-Scargle 真实时间戳')
        form.addRow('时间列（可选）', self.combo_time_col)

        fs_row = QHBoxLayout()
        self.spin_fs = QDoubleSpinBox()
        self.spin_fs.setDecimals(6)
        self.spin_fs.setRange(1e-9, 1e9)
        self.spin_fs.setValue(1.0)
        self.spin_fs.setSuffix(' Hz')
        self.spin_fs.setToolTip('采样率：手动输入，或用右侧按钮由时间列推导')
        fs_row.addWidget(self.spin_fs, 1)
        self.btn_derive_fs = QPushButton('由时间列推导')
        set_button_icon(self.btn_derive_fs, 'clock')
        self.btn_derive_fs.clicked.connect(self.derive_fs_from_time)
        fs_row.addWidget(self.btn_derive_fs)
        form.addRow('采样率 fs', fs_row)
        self.lbl_fs_hint = QLabel('')
        set_text_tone(self.lbl_fs_hint, 'muted')
        form.addRow('', self.lbl_fs_hint)
        lay.addLayout(form)
        return box

    def _group_method_params(self) -> QGroupBox:
        box = QGroupBox('分析方法与参数')
        box.setProperty('dense', 'true')
        lay = QVBoxLayout(box)

        self.combo_method = QComboBox()
        for key, label in _METHOD_CHOICES:
            self.combo_method.addItem(label, key)
        self.combo_method.setToolTip('选择要执行的分析；也可用下方「一键全分析」')
        lay.addWidget(self.combo_method)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self._params_widgets['window'] = QComboBox()
        self._params_widgets['window'].addItems(list(core.WINDOWS))
        form.addRow('窗函数', self._params_widgets['window'])

        self._params_widgets['detrend'] = QComboBox()
        detrend_labels = {'none': '不去趋势', 'constant': '去直流（均值）', 'linear': '去线性趋势'}
        for key in core.DETRENDS:
            self._params_widgets['detrend'].addItem(detrend_labels[key], key)
        form.addRow('去趋势', self._params_widgets['detrend'])

        self._params_widgets['nperseg'] = QSpinBox()
        self._params_widgets['nperseg'].setRange(0, 1 << 20)
        self._params_widgets['nperseg'].setSpecialValueText('自动')
        self._params_widgets['nperseg'].setToolTip('分段长度（点数），0 = 自动')
        form.addRow('分段长度', self._params_widgets['nperseg'])

        self._params_widgets['overlap_pct'] = QSpinBox()
        self._params_widgets['overlap_pct'].setRange(0, 95)
        self._params_widgets['overlap_pct'].setSuffix(' %')
        self._params_widgets['overlap_pct'].setToolTip('Welch / STFT 相邻段重叠比例')
        form.addRow('段重叠', self._params_widgets['overlap_pct'])

        self._params_widgets['pad_factor'] = QSpinBox()
        self._params_widgets['pad_factor'].setRange(1, 64)
        self._params_widgets['pad_factor'].setToolTip('FFT 零填充倍数（细化插值谱峰位置）')
        form.addRow('零填充倍数', self._params_widgets['pad_factor'])

        self._params_widgets['db_scale'] = QComboBox()
        self._params_widgets['db_scale'].addItem('dB（对数）', True)
        self._params_widgets['db_scale'].addItem('线性', False)
        form.addRow('纵轴刻度', self._params_widgets['db_scale'])

        self._params_widgets['freq_min'] = QDoubleSpinBox()
        self._params_widgets['freq_min'].setDecimals(6)
        self._params_widgets['freq_min'].setRange(0.0, 1e9)
        self._params_widgets['freq_min'].setSpecialValueText('自动')
        form.addRow('频率下限', self._params_widgets['freq_min'])

        self._params_widgets['freq_max'] = QDoubleSpinBox()
        self._params_widgets['freq_max'].setDecimals(6)
        self._params_widgets['freq_max'].setRange(0.0, 1e9)
        self._params_widgets['freq_max'].setSpecialValueText('自动（Nyquist）')
        form.addRow('频率上限', self._params_widgets['freq_max'])

        self._params_widgets['cmap'] = QComboBox()
        self._params_widgets['cmap'].addItems(list(core.COLORMAPS))
        self._params_widgets['cmap'].setToolTip('瀑布图 / 小波图色图')
        form.addRow('色图', self._params_widgets['cmap'])

        self._params_widgets['db_range'] = QDoubleSpinBox()
        self._params_widgets['db_range'].setRange(10.0, 200.0)
        self._params_widgets['db_range'].setSuffix(' dB')
        self._params_widgets['db_range'].setToolTip('时频图显示动态范围（低于峰值该值的区域被压暗）')
        form.addRow('动态范围', self._params_widgets['db_range'])

        self._params_widgets['wavelet'] = QComboBox()
        self._params_widgets['wavelet'].addItem('Morlet', 'morlet')
        self._params_widgets['wavelet'].addItem('墨西哥帽 (Mexican hat)', 'mexh')
        form.addRow('小波类型', self._params_widgets['wavelet'])

        self._params_widgets['vpo'] = QSpinBox()
        self._params_widgets['vpo'].setRange(2, 32)
        self._params_widgets['vpo'].setToolTip('CWT 每倍频程尺度数（越大越精细、越慢）')
        form.addRow('每倍频程尺度数', self._params_widgets['vpo'])

        self._params_widgets['acf_max_lag'] = QSpinBox()
        self._params_widgets['acf_max_lag'].setRange(0, 1 << 20)
        self._params_widgets['acf_max_lag'].setSpecialValueText('自动')
        self._params_widgets['acf_max_lag'].setToolTip('自相关最大滞后（采样点数），0 = 自动')
        form.addRow('ACF 最大滞后', self._params_widgets['acf_max_lag'])

        self._params_widgets['jump_sigma'] = QDoubleSpinBox()
        self._params_widgets['jump_sigma'].setRange(1.0, 50.0)
        self._params_widgets['jump_sigma'].setToolTip('跳点阈值：差分偏离中位数超过该倍数 MAD 判为跳点')
        form.addRow('跳点阈值 σ', self._params_widgets['jump_sigma'])

        self._params_widgets['jump_min_gap'] = QSpinBox()
        self._params_widgets['jump_min_gap'].setRange(1, 100000)
        self._params_widgets['jump_min_gap'].setToolTip('合并窗口：相距小于该点数的跳点只保留一个')
        form.addRow('跳点最小间隔', self._params_widgets['jump_min_gap'])

        self._params_widgets['top_n'] = QSpinBox()
        self._params_widgets['top_n'].setRange(1, 50)
        form.addRow('谱峰表行数', self._params_widgets['top_n'])

        lay.addLayout(form)
        return box

    def _group_advice(self) -> QGroupBox:
        box = QGroupBox('分析建议（按当前列体检）')
        box.setProperty('dense', 'true')
        lay = QVBoxLayout(box)
        self.txt_advice = QTextEdit()
        self.txt_advice.setReadOnly(True)
        self.txt_advice.setFont(make_font('fs12', mono=True))
        self.txt_advice.setPlaceholderText('加载数据并选择列后，点击「重新体检」获取分析工具建议')
        self.txt_advice.setMinimumHeight(96)
        lay.addWidget(self.txt_advice)
        row = QHBoxLayout()
        self.btn_advice = QPushButton('重新体检')
        self.btn_advice.clicked.connect(self.refresh_advice)
        set_button_icon(self.btn_advice, 'reload')
        row.addWidget(self.btn_advice)
        self.btn_apply_advice = QPushButton('应用首选推荐')
        self.btn_apply_advice.clicked.connect(self.apply_first_recommendation)
        set_button_icon(self.btn_apply_advice, 'apply')
        row.addWidget(self.btn_apply_advice)
        row.addStretch(1)
        lay.addLayout(row)
        return box

    def _row_actions(self) -> QWidget:
        # 4 个按钮原先同排 → 左栏最小宽被撑到 499px，1024 窗口下出横向
        # 滚动条。改为流式布局：保持按钮自身宽度，放不下自动换行。
        buttons = []
        self.btn_run = QPushButton('开始分析')
        style_primary_button(self.btn_run)
        set_button_icon(self.btn_run, 'play')
        self.btn_run.clicked.connect(lambda: self.run_analysis(all_methods=False))
        buttons.append(self.btn_run)
        self.btn_run_all = QPushButton('一键全分析')
        self.btn_run_all.clicked.connect(lambda: self.run_analysis(all_methods=True))
        set_button_icon(self.btn_run_all, 'reload')
        buttons.append(self.btn_run_all)
        self.btn_export_fig = QPushButton('导出当前图')
        self.btn_export_fig.clicked.connect(self.export_current_figure)
        set_button_icon(self.btn_export_fig, 'export')
        buttons.append(self.btn_export_fig)
        self.btn_export_csv = QPushButton('导出谱数据')
        self.btn_export_csv.clicked.connect(self.export_spectrum_csv)
        set_button_icon(self.btn_export_csv, 'save')
        buttons.append(self.btn_export_csv)
        bar = QFrame()
        bar.setObjectName('toolbarCard')
        bar_lay = QVBoxLayout(bar)
        bar_lay.setContentsMargins(12, 8, 12, 8)
        bar_lay.addWidget(flow_row(buttons))
        return bar

    def _create_result_area(self) -> QWidget:
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        self.result_tabs = QTabWidget()
        self.result_tabs.setDocumentMode(True)
        self._figures: Dict[str, Figure] = {}
        self._canvases: Dict[str, FigureCanvas] = {}
        for key, label in (
            ('time', '时域波形'),
            ('spectrum', '频谱'),
            ('waterfall', '瀑布图'),
            ('wavelet', '小波图'),
            ('acf', '自相关'),
        ):
            fig = Figure(figsize=(6.4, 4.0), dpi=120, facecolor='white')
            canvas = FigureCanvas(fig)
            toolbar = make_chart_toolbar(canvas, self)
            page = QWidget()
            page_lay = QVBoxLayout(page)
            page_lay.setContentsMargins(0, 0, 0, 0)
            page_lay.setSpacing(2)
            page_lay.addWidget(toolbar)
            page_lay.addWidget(canvas, 1)
            self._figures[key] = fig
            self._canvases[key] = canvas
            _empty_axes(fig, canvas)
            self.result_tabs.addTab(page, label)

        self.table_peaks = QTableWidget(0, 4)
        self.table_peaks.setHorizontalHeaderLabels(['频率 (Hz)', '周期 (s)', '幅值/功率', '显著度'])
        self.table_peaks.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_peaks.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_tabs.addTab(self.table_peaks, '谱峰表')

        lay.addWidget(self.result_tabs, 1)

        self.txt_report = QTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.setFont(make_font('fs12', mono=True))
        self.txt_report.setPlaceholderText('分析结果摘要会显示在这里')
        self.txt_report.setMaximumHeight(140)
        lay.addWidget(self.txt_report)
        return container

    # ------------------------------------------------------------- 状态
    def _set_status(self, text: str, tone: str = 'idle'):
        self.status_badge.setText(text)
        set_prop(self.status_badge, 'tone', tone or 'idle')
        status_label = getattr(self.main_window, 'status_label', None)
        if status_label is not None:
            status_label.setText(text)

    # ------------------------------------------------------- 数据加载
    def load_data_file(self):
        filepaths, _ = QFileDialog.getOpenFileNames(
            self, '选择数据文件', '', '文本文件 (*.txt *.csv *.dat);;Excel (*.xlsx *.xls);;所有文件 (*.*)'
        )
        if not filepaths:
            logger.info('用户操作: 取消加载数据文件')
            return
        self.load_dataset_path(filepaths[0])

    def load_dataset_path(self, filepath: str):
        filepath = str(filepath)
        if not filepath or not os.path.isfile(filepath):
            QMessageBox.warning(self, '频谱分析', '数据文件不存在')
            return
        logger.info(f'用户操作: 加载数据文件 {filepath}')
        try:
            heavy = os.path.getsize(filepath) >= _ASYNC_LOAD_BYTES
        except OSError:
            heavy = False
        if heavy:
            self._start_spectrum_load(filepath)
            return
        try:
            payload = _load_dataset_payload(filepath)
        except Exception as exc:  # noqa: BLE001
            self._report_load_failure(exc)
            return
        self._apply_dataset_payload(payload)

    def _report_load_failure(self, exc):
        handle = getattr(self, '_show_error', None)
        msg = safe_exception_message(exc, '加载数据文件失败')
        if handle:
            handle('加载数据文件', msg)
        else:
            QMessageBox.warning(self, '加载数据文件失败', msg)
        logger.error(f'加载数据文件失败: {msg}')

    def _start_spectrum_load(self, filepath: str):
        if self._load_thread is not None:
            self._set_status('已有数据加载任务正在后台运行')
            return
        task_name = '频谱分析：加载数据'
        ensure_task_can_start(self, task_name)
        thread = QThread(self)
        worker = SpectrumLoadWorker(filepath)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_spectrum_load_succeeded)
        worker.failed.connect(self._on_spectrum_load_failed)
        worker.cancelled.connect(self._on_spectrum_load_cancelled)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_spectrum_load_thread_finished)
        self._load_thread = thread
        self._load_worker = worker
        self._load_task_name = task_name
        self._load_task_version = register_background_task(
            self, task_name, thread, worker, worker.cancel
        )
        self.btn_load.setEnabled(False)
        self._set_status(f'正在后台加载 {os.path.basename(filepath)}…')
        thread.start()

    def _on_spectrum_load_succeeded(self, payload):
        if not task_result_is_current(
            self, self._load_task_name, self._load_task_version
        ):
            return
        self._apply_dataset_payload(payload)

    def _on_spectrum_load_failed(self, exc):
        if not task_result_is_current(
            self, self._load_task_name, self._load_task_version
        ):
            return
        self._report_load_failure(exc)

    def _on_spectrum_load_cancelled(self, message):
        if not task_result_is_current(
            self, self._load_task_name, self._load_task_version
        ):
            return
        self._set_status(str(message) or '数据加载已取消')

    def _on_spectrum_load_thread_finished(self):
        self._load_worker = None
        self._load_thread = None
        if hasattr(self, 'btn_load'):
            self.btn_load.setEnabled(True)

    def _apply_dataset_payload(self, payload):
        self._columns = payload['columns']
        self._dataset_label = payload['label']
        self._results = {}
        self.list_columns.clear()
        self.lbl_columns_hint.setVisible(True)
        self.combo_time_col.clear()
        self.combo_time_col.addItem('（无 — 按序号均匀采样）', '')
        for name, values in self._columns:
            self.list_columns.addItem(f'{name}  ({len(values)} 点)')
            self.combo_time_col.addItem(name, name)
        self.lbl_columns_hint.setVisible(not self._columns)
        self.lbl_dataset.setText(
            f"已加载「{payload['label']}」· {len(self._columns)} 列"
        )
        if self._columns:
            self.list_columns.setCurrentRow(0)
        self._set_status('数据已加载', 'ok')
        self.refresh_advice()

    def load_column_file(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择列名文件', '', '文本文件 (*.txt *.csv);;所有文件 (*.*)'
        )
        if not filepath:
            return
        QMessageBox.information(
            self, '频谱分析',
            '列名文件会随数据文件自动匹配（同名「列名.txt」等）。\n'
            '请重新加载数据文件以应用列名。'
        )

    def _selected_column(self) -> Optional[Tuple[str, np.ndarray]]:
        row = self.list_columns.currentRow()
        if 0 <= row < len(self._columns):
            return self._columns[row]
        return None

    def _on_column_changed(self):
        item = self._selected_column()
        if item is None:
            return
        name, values = item
        fs_hint = f'当前列：{name}（{values.size} 点）'
        self.lbl_fs_hint.setText(fs_hint)
        self.refresh_advice()

    def _time_vector(self) -> Optional[np.ndarray]:
        key = self.combo_time_col.currentData()
        if not key:
            return None
        for name, values in self._columns:
            if name == key:
                return values
        return None

    def derive_fs_from_time(self):
        t = self._time_vector()
        if t is None:
            QMessageBox.information(self, '频谱分析', '请先在「时间列」中选择一列')
            return
        tt = np.asarray(t, dtype=np.float64).ravel()
        dt = np.diff(tt[np.isfinite(tt)])
        dt = dt[dt > 0]
        if dt.size < 2:
            QMessageBox.warning(self, '频谱分析', '时间列有效差分不足，无法推导采样率')
            return
        fs = 1.0 / float(np.median(dt))
        cv = float(np.std(dt) / (np.mean(dt) + 1e-12))
        self.spin_fs.setValue(max(fs, 1e-9))
        note = f'已推导 fs = {fs:.6g} Hz'
        if cv >= 0.02:
            note += f'；时间抖动 {cv:.1%}，采样不均匀，建议 Lomb-Scargle'
        else:
            note += f'（时间抖动 {cv:.2%}，可视为均匀采样）'
        self.lbl_fs_hint.setText(note)
        logger.info(f'由时间列推导采样率: {fs:.6g} Hz')

    # ------------------------------------------------------- 参数
    def _current_params(self) -> dict:
        params = dict(core.DEFAULT_PARAMS)
        params['fs'] = float(self.spin_fs.value())
        params['window'] = self._params_widgets['window'].currentText()
        params['detrend'] = self._params_widgets['detrend'].currentData()
        params['nperseg'] = int(self._params_widgets['nperseg'].value())
        params['overlap_pct'] = float(self._params_widgets['overlap_pct'].value())
        params['pad_factor'] = int(self._params_widgets['pad_factor'].value())
        params['db_scale'] = bool(self._params_widgets['db_scale'].currentData())
        params['freq_min'] = float(self._params_widgets['freq_min'].value())
        params['freq_max'] = float(self._params_widgets['freq_max'].value())
        params['cmap'] = self._params_widgets['cmap'].currentText()
        params['db_range'] = float(self._params_widgets['db_range'].value())
        params['wavelet'] = self._params_widgets['wavelet'].currentData()
        params['vpo'] = int(self._params_widgets['vpo'].value())
        params['acf_max_lag'] = int(self._params_widgets['acf_max_lag'].value())
        params['jump_sigma'] = float(self._params_widgets['jump_sigma'].value())
        params['jump_min_gap'] = int(self._params_widgets['jump_min_gap'].value())
        params['top_n'] = int(self._params_widgets['top_n'].value())
        params['method'] = self.combo_method.currentData()
        return params

    def _apply_params(self, params: dict):
        if not params:
            return
        if params.get('fs'):
            self.spin_fs.setValue(float(params['fs']))
        idx = self._params_widgets['window'].findText(str(params.get('window', 'hann')))
        if idx >= 0:
            self._params_widgets['window'].setCurrentIndex(idx)
        idx = self._params_widgets['detrend'].findData(params.get('detrend', 'constant'))
        if idx >= 0:
            self._params_widgets['detrend'].setCurrentIndex(idx)
        int_keys = ('nperseg', 'overlap_pct', 'pad_factor', 'vpo',
                    'acf_max_lag', 'jump_min_gap', 'top_n')
        float_keys = ('freq_min', 'freq_max', 'db_range', 'jump_sigma')
        for key in int_keys:
            if key in params:
                self._params_widgets[key].setValue(int(float(params[key])))
        for key in float_keys:
            if key in params:
                self._params_widgets[key].setValue(float(params[key]))
        if 'db_scale' in params:
            idx = self._params_widgets['db_scale'].findData(bool(params['db_scale']))
            if idx >= 0:
                self._params_widgets['db_scale'].setCurrentIndex(idx)
        idx = self._params_widgets['cmap'].findText(str(params.get('cmap', 'viridis')))
        if idx >= 0:
            self._params_widgets['cmap'].setCurrentIndex(idx)
        idx = self._params_widgets['wavelet'].findData(params.get('wavelet', 'morlet'))
        if idx >= 0:
            self._params_widgets['wavelet'].setCurrentIndex(idx)
        if params.get('method'):
            idx = self.combo_method.findData(params['method'])
            if idx >= 0:
                self.combo_method.setCurrentIndex(idx)

    def _save_params(self):
        from .settings_store import settings
        params = self._current_params()
        for key, value in params.items():
            settings.set(f'{_SETTINGS_PREFIX}{key}', value)
        settings.sync()

    def _load_persisted_params(self):
        from .settings_store import settings
        self._apply_params(core.DEFAULT_PARAMS)   # 控件先落到默认值
        params = {}
        for key in core.DEFAULT_PARAMS:
            value = settings.get(f'{_SETTINGS_PREFIX}{key}', None)
            if value is None:
                continue
            params[key] = value
        if params:
            try:
                self._apply_params(params)
            except Exception:  # noqa: BLE001 —— 配置损坏不影响面板可用
                logger.warning('频谱分析参数恢复失败，使用默认值')
        idx = self.combo_method.findData(
            settings.get(f'{_SETTINGS_PREFIX}method', 'welch')
        )
        if idx >= 0:
            self.combo_method.setCurrentIndex(idx)

    # ------------------------------------------------------- 建议
    def refresh_advice(self):
        item = self._selected_column()
        if item is None:
            self.txt_advice.setPlainText('请先加载数据并选择要分析的列。')
            return
        name, values = item
        t = self._time_vector()
        feats = core.inspect_series(values, fs=self.spin_fs.value(), t=t)
        recs = core.recommend(feats)
        self._recommendations = recs
        lines = [
            f'列「{name}」体检：',
            f"  点数 {feats['n']} · 采样率 {self.spin_fs.value():.6g} Hz · "
            f"时长 {(feats['duration'] or 0):.4g} s",
            f"  趋势比 {feats['trend_ratio']:.2f} · 方差比 {feats['var_ratio']:.2f} · "
            f"谱峰信噪比 {feats['peak_snr_db']:.1f} dB",
            f"  跳点数 {feats['n_jumps']} · 跳点规律性 {feats['jump_periodic_score']:.0%} · "
            f"主频 {feats['dominant_freq'] if feats['dominant_freq'] else '—'}",
            '',
            '推荐（按优先级）：',
        ]
        for i, rec in enumerate(recs, 1):
            lines.append(f"{i}. [{core.METHOD_LABELS.get(rec['method'], rec['method'])}] "
                         f"{rec['title']}")
            lines.append(f"   理由：{rec['reason']}")
        self.txt_advice.setPlainText('\n'.join(lines))

    def apply_first_recommendation(self):
        if not self._recommendations:
            self.refresh_advice()
        if not self._recommendations:
            return
        rec = self._recommendations[0]
        self._apply_params(rec.get('params') or {})
        self._set_status(f"已应用推荐：{rec['title']}", 'ok')
        logger.info(f"应用分析推荐: {rec['method']}")

    # ------------------------------------------------------- 分析
    def _build_requests(self, all_methods: bool) -> List[dict]:
        item = self._selected_column()
        if item is None:
            raise ValidationError('请先选择要分析的列')
        _name, values = item
        params = self._current_params()
        fs = float(params['fs'] or 1.0)
        if fs <= 0:
            raise ValidationError('采样率必须大于 0')
        t = self._time_vector()
        if all_methods:
            methods = ['fft', 'welch', 'stft', 'cwt', 'acf', 'jumps']
            if t is not None:
                methods.append('lomb')
        else:
            methods = [params['method']]
        return [
            {'method': m, 'y': values, 'fs': fs, 't': t, 'params': params}
            for m in methods
        ]

    def run_analysis(self, all_methods: bool = False):
        if self._compute_thread is not None:
            self._set_status('已有分析任务正在运行', 'warn')
            return
        try:
            requests = self._build_requests(all_methods)
        except ValidationError as exc:
            QMessageBox.information(self, '频谱分析', str(exc))
            return
        self._save_params()
        task_name = _TASK_NAME + ('（全分析）' if all_methods else '（单方法）')
        try:
            ensure_task_can_start(self, task_name)
        except ValueError as exc:
            self._set_status(str(exc), 'warn')
            return
        self._set_status('正在分析…', 'busy')
        self.btn_run.setEnabled(False)
        self.btn_run_all.setEnabled(False)
        thread = QThread(self)
        worker = SpectrumComputeWorker(requests)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_compute_succeeded)
        worker.failed.connect(self._on_compute_failed)
        worker.cancelled.connect(self._on_compute_failed)
        for sig in (worker.succeeded, worker.failed, worker.cancelled):
            sig.connect(thread.quit)
            sig.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_compute_thread_finished)
        self._compute_thread = thread
        self._compute_worker = worker
        self._compute_task_version = register_background_task(
            self, task_name, thread, worker, worker.cancel,
        )
        thread.start()

    def _on_compute_succeeded(self, payload):
        if not task_result_is_current(self, _TASK_NAME + '（全分析）', self._compute_task_version) and \
           not task_result_is_current(self, _TASK_NAME + '（单方法）', self._compute_task_version):
            return
        results = payload.get('results') or {}
        self._results = results
        self._render_all()
        n_done = len(results)
        self._set_status(f'分析完成（{n_done} 项结果）', 'ok')
        logger.info(f'频谱分析完成: {list(results.keys())}')

    def _on_compute_failed(self, message):
        self._set_status('分析失败', 'err')
        QMessageBox.warning(self, '频谱分析', str(message))
        logger.error(f'频谱分析失败: {message}')

    def _on_compute_thread_finished(self):
        self._compute_thread = None
        self._compute_worker = None
        self.btn_run.setEnabled(True)
        self.btn_run_all.setEnabled(True)

    # ------------------------------------------------------- 绘图
    def _render_all(self):
        self._draw_time()
        self._draw_spectrum()
        self._draw_waterfall()
        self._draw_wavelet()
        self._draw_acf()
        self._fill_peaks_table()
        self._fill_report()

    def _axes_for(self, key: str):
        fig = self._figures[key]
        fig.clear()
        return fig.add_subplot(111)

    def _finish_axes(self, key: str, ax, title: str, xlabel: str, ylabel: str):
        ax.set_title(title)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.grid(True, alpha=0.3)
        self._figures[key].tight_layout(pad=1.2)
        self._canvases[key].draw_idle()

    def _draw_time(self):
        ax = self._axes_for('time')
        item = self._selected_column()
        if item is None:
            self._finish_axes('time', ax, '时域波形', '样本', '幅值')
            return
        name, values = item
        fs = float(self._current_params()['fs'] or 1.0)
        t = self._time_vector()
        if t is not None and t.size == values.size:
            x_axis = np.asarray(t, dtype=np.float64)
            xlabel = '时间 (s)'
        else:
            x_axis = np.arange(values.size) / fs
            xlabel = '时间 (s)'
        step = max(1, values.size // 4000)
        ax.plot(x_axis[::step], values[::step], lw=0.8, color=CHART_COLORS[0])
        jumps = self._results.get('jumps')
        if jumps and np.size(jumps.get('indices')):
            idx = np.asarray(jumps['indices'], dtype=int)
            idx = idx[idx < values.size]
            ax.plot(x_axis[idx], values[idx], 'v', color=CHART_COLORS[3], ms=7,
                    label=f'跳点 ×{idx.size}')
            ax.legend(loc='upper right')
        self._finish_axes('time', ax, f'时域波形 — {name}', xlabel, '幅值')

    def _draw_spectrum(self):
        ax = self._axes_for('spectrum')
        result = None
        for key in ('welch', 'periodogram', 'lomb', 'fft'):
            if key in self._results:
                result = self._results[key]
                break
        if result is None:
            self._finish_axes('spectrum', ax, '频谱', '频率 (Hz)', '幅值')
            return
        freq = np.asarray(result['freq'])
        if result['kind'] == 'fft':
            mag = np.asarray(result['amp'])
            ylabel = '幅度'
        else:
            mag = np.asarray(result['psd'])
            ylabel = result.get('ylabel', 'PSD')
        db = bool(self._current_params()['db_scale'])
        if db:
            floor = max(float(np.max(mag)) * 1e-12, 1e-30)
            plot_y = 10.0 * np.log10(np.maximum(mag, floor))
            ylabel = f'{ylabel} (dB)'
        else:
            plot_y = mag
        ax.plot(freq, plot_y, lw=1.0, color=CHART_COLORS[1])
        for peak in (result.get('peaks') or [])[:5]:
            y_val = peak['mag']
            if db:
                floor = max(float(np.max(mag)) * 1e-12, 1e-30)
                y_val = 10.0 * np.log10(max(y_val, floor))
            ax.axvline(peak['freq'], color=CHART_COLORS[3], lw=0.8, alpha=0.6)
            ax.annotate(f"{peak['freq']:.4g} Hz\nT={peak['period']:.4g} s",
                        xy=(peak['freq'], y_val), color=CHART_COLORS[3],
                        ha='center', va='bottom')
        self._finish_axes('spectrum', ax,
                          f"频谱 — {result.get('label', '')}", '频率 (Hz)', ylabel)

    def _draw_waterfall(self):
        ax = self._axes_for('waterfall')
        result = self._results.get('stft')
        if result is None:
            self._finish_axes('waterfall', ax, '瀑布图', '时间 (s)', '频率 (Hz)')
            return
        params = self._current_params()
        mag = np.asarray(result['mag'])
        t = np.asarray(result['t'])
        f = np.asarray(result['freq'])
        db = bool(params['db_scale'])
        floor = max(float(np.max(mag)) * 1e-12, 1e-30)
        if db:
            data = 10.0 * np.log10(np.maximum(mag, floor))
            vmax = float(np.max(data))
            vmin = vmax - float(params['db_range'] or 80.0)
        else:
            data = mag
            vmax = float(np.max(data))
            vmin = max(float(np.min(data)), vmax * 1e-6) if vmax > 0 else 0.0
        extent = [float(t[0]) if t.size else 0.0,
                  float(t[-1]) if t.size else 1.0,
                  float(f[0]), float(f[-1])]
        im = ax.imshow(data, aspect='auto', origin='lower', extent=extent,
                       cmap=str(params['cmap'] or 'viridis'),
                       vmin=vmin, vmax=vmax, interpolation='nearest')
        self._figures['waterfall'].colorbar(im, ax=ax, pad=0.02).set_label(
            'dB' if db else '幅度')
        self._finish_axes('waterfall', ax, '瀑布图（STFT 时频谱）',
                          '时间 (s)', '频率 (Hz)')

    def _draw_wavelet(self):
        ax = self._axes_for('wavelet')
        result = self._results.get('cwt')
        if result is None:
            self._finish_axes('wavelet', ax, '小波尺度图', '时间 (s)', '频率 (Hz)')
            return
        params = self._current_params()
        power = np.asarray(result['power'])
        t = np.asarray(result['t'])
        f = np.asarray(result['freq'])
        data = 10.0 * np.log10(np.maximum(power, np.max(power) * 1e-12))
        vmax = float(np.max(data))
        vmin = vmax - float(params['db_range'] or 80.0)
        extent = [float(t[0]) if t.size else 0.0,
                  float(t[-1]) if t.size else 1.0,
                  0, f.size - 1]
        im = ax.imshow(data, aspect='auto', origin='lower', extent=extent,
                       cmap=str(params['cmap'] or 'viridis'),
                       vmin=vmin, vmax=vmax, interpolation='bilinear')
        n_ticks = min(6, f.size)
        if n_ticks >= 2:
            positions = np.linspace(0, f.size - 1, n_ticks)
            ax.set_yticks(positions)
            ax.set_yticklabels([f'{f[int(round(p))]:.4g}' for p in positions])
        self._figures['wavelet'].colorbar(im, ax=ax, pad=0.02).set_label('dB')
        wavelet_name = params.get('wavelet') or 'morlet'
        self._finish_axes('wavelet', ax,
                          f"小波尺度图（{'Morlet' if wavelet_name == 'morlet' else 'Mexican-hat'}）",
                          '时间 (s)', '频率 (Hz)')

    def _draw_acf(self):
        ax = self._axes_for('acf')
        result = self._results.get('acf')
        if result is None:
            self._finish_axes('acf', ax, '自相关', '滞后 (s)', 'ACF')
            return
        lag = np.asarray(result['lag'])
        acf = np.asarray(result['acf'])
        ax.plot(lag, acf, lw=1.0, color=CHART_COLORS[2])
        ax.axhline(0.0, color=CHART_COLORS[7], lw=0.8)
        dom = result.get('dominant_period')
        if dom:
            ax.axvline(dom, color=CHART_COLORS[3], lw=1.0, ls='--',
                       label=f'主周期 {dom:.4g} s')
            ax.legend(loc='upper right')
        self._finish_axes('acf', ax, '自相关（ACF）', '滞后 (s)', '归一化 ACF')

    def _fill_peaks_table(self):
        result = None
        for key in ('welch', 'periodogram', 'lomb', 'fft'):
            if key in self._results:
                result = self._results[key]
                break
        peaks = (result or {}).get('peaks') or []
        self.table_peaks.setRowCount(len(peaks))
        for row, peak in enumerate(peaks):
            cells = [
                f"{peak['freq']:.6g}",
                f"{peak['period']:.6g}" if np.isfinite(peak['period']) else '—',
                f"{peak['mag']:.6g}",
                f"{peak['prominence']:.6g}",
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                self.table_peaks.setItem(row, col, item)

    def _fill_report(self):
        lines = []
        for key, result in self._results.items():
            label = result.get('label', key)
            if key in ('fft', 'welch', 'periodogram', 'lomb'):
                peaks = result.get('peaks') or []
                if peaks:
                    top = peaks[0]
                    lines.append(f"{label}: 主峰 {top['freq']:.6g} Hz（周期 {top['period']:.6g} s）")
                else:
                    lines.append(f'{label}: 未检出显著谱峰')
            elif key == 'acf':
                dom = result.get('dominant_period')
                lines.append(
                    f"自相关: 主周期 {dom:.6g} s" if dom else '自相关: 未检出显著周期'
                )
            elif key == 'jumps':
                n = int(np.size(result.get('indices')))
                score = float(result.get('periodic_score') or 0.0)
                lines.append(f'跳点检测: 检出 {n} 个跳点，间隔规律性 {score:.0%}')
                if n:
                    times = np.asarray(result['times'])[:10]
                    lines.append('  跳点时刻(s): ' + ', '.join(f'{v:.4g}' for v in times))
            elif key in ('stft', 'cwt'):
                lines.append(f'{label}: 已生成时频矩阵')
        self.txt_report.setPlainText('\n'.join(lines) if lines else '暂无结果')

    # ------------------------------------------------------- 导出
    def _current_figure(self) -> Optional[Figure]:
        idx = self.result_tabs.currentIndex()
        if idx < 0 or idx >= 5:
            return None
        key = ('time', 'spectrum', 'waterfall', 'wavelet', 'acf')[idx]
        return self._figures[key]

    def export_current_figure(self):
        fig = self._current_figure()
        if fig is None:
            QMessageBox.information(self, '频谱分析', '请先切换到图形页签再导出')
            return
        default = f"频谱分析_{self._dataset_label or '图'}.png"
        filepath, _ = QFileDialog.getSaveFileName(
            self, '导出当前图', default, 'PNG (*.png);;SVG (*.svg);;PDF (*.pdf)'
        )
        if not filepath:
            return
        try:
            export_figure(fig, filepath, dpi=300, profile='paper')
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, '导出失败', safe_exception_message(exc, '导出失败'))
            return
        self._set_status(f'已导出: {os.path.basename(filepath)}', 'ok')
        logger.info(f'导出图形: {filepath}')

    def export_spectrum_csv(self):
        result = None
        for key in ('welch', 'periodogram', 'lomb', 'fft', 'acf'):
            if key in self._results:
                result = self._results[key]
                break
        if result is None:
            QMessageBox.information(self, '频谱分析', '还没有可导出的谱数据，请先运行分析')
            return
        rows = core.spectrum_rows(result)
        if not rows:
            QMessageBox.information(self, '频谱分析', '当前结果没有可导出的曲线数据')
            return
        default = f"频谱数据_{self._dataset_label or 'export'}.csv"
        filepath, _ = QFileDialog.getSaveFileName(
            self, '导出谱数据', default, 'CSV (*.csv)'
        )
        if not filepath:
            return
        kind = result.get('kind')
        if kind == 'fft':
            header = 'freq_hz,amplitude'
        elif kind == 'acf':
            header = 'lag_s,acf'
        else:
            header = 'freq_hz,power'
        try:
            with open(filepath, 'w', encoding='utf-8-sig', newline='') as fh:
                fh.write(header + '\n')
                for a, b in rows:
                    fh.write(f'{a!r},{b!r}\n')
        except OSError as exc:
            QMessageBox.warning(self, '导出失败', safe_exception_message(exc, '导出失败'))
            return
        self._set_status(f'已导出: {os.path.basename(filepath)}', 'ok')
        logger.info(f'导出谱数据: {filepath}')
