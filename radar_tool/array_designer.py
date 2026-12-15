"""
阵列设计助手 - Array Design Assistant
基于 PyQt5 + matplotlib，用于阵列方向图快速设计与评估
"""

import math
import re
import warnings

import numpy as np
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFileDialog, QComboBox, QDoubleSpinBox,
    QSpinBox, QMessageBox, QSplitter,
    QFrame, QAbstractItemView,
    QLineEdit, QTableWidget,
    QTableWidgetItem, QHeaderView, QCheckBox
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor

from matplotlib.backends.backend_qt5agg import (
    FigureCanvasQTAgg as FigureCanvas,
)
from matplotlib.figure import Figure

from .ui_theme import (
    CHART_COLORS, TOKENS, make_font, repolish, set_button_icon, set_prop, set_variant,
    style_primary_button,
)
from .ui_layout import (
    FlowLayout, ResponsiveSplitMixin,
    ensure_table_rows, fill_tooltip, make_chart_toolbar,
)
from .ui_result_card import PageHeader
from .fmt import MISSING, num_fixed
from .plotting import style_axes_legend
from .error_ui import handle_ui_exception
from .errors import safe_exception_message
from .logger import get_logger

logger = get_logger('array_designer')

C = 3e8


def _validate_elements(elements):
    """Validate array element coordinates, amplitudes, and phases."""

    if len(elements) < 2:
        raise ValueError('自定义阵列至少需要 2 个有效阵元')
    for index, element in enumerate(elements, 1):
        for field in ('x', 'y', 'amp', 'phase'):
            try:
                value = float(element.get(field))
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError(f'阵元 {index} 的{field}必须是有限数值') from exc
            if not math.isfinite(value):
                raise ValueError(f'阵元 {index} 的{field}必须是有限数值')
        if abs(float(element.get('amp'))) == 0:
            raise ValueError(f'阵元 {index} 的幅度不能为零')
    return elements


class ArrayDesignerPanel(QWidget, ResponsiveSplitMixin):
    """阵列设计助手主面板"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.elements = []      # [(x, y, amp, phase), ...]
        self.fc = 10e9
        self.weight_type = 'uniform'
        self._custom_coords = None  # 自定义坐标: [(x, y), ...]
        self._init_default_array()
        self._init_ui()
        logger.info('阵列设计助手已创建')

    def _init_default_array(self):
        """8元均匀线阵，半波长间距"""
        N = 8
        d_lam = 0.5
        lam = C / self.fc
        self.elements = []
        for i in range(N):
            x = (i - (N-1)/2) * d_lam * lam
            self.elements.append({'x': x, 'y': 0.0, 'amp': 1.0, 'phase': 0.0})

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # 页头（V2 §4.2）
        header = PageHeader(
            '阵列设计助手',
            '阵列构型搭建 · 方向图仿真与主瓣 / 副瓣指标实时评估',
        )
        layout.addWidget(header)

        # 控制栏：收入 toolbarCard，加宽控件间距，避免标签贴边
        ctrl_card = QFrame()
        ctrl_card.setObjectName('toolbarCard')
        ctrl_card_lay = QVBoxLayout(ctrl_card)
        ctrl_card_lay.setContentsMargins(14, 10, 14, 10)
        ctrl_card_lay.setSpacing(0)
        ctrl_layout = FlowLayout(margin=0, h_spacing=12, v_spacing=8)
        self.combo_template = QComboBox()
        self.combo_template.addItems(['均匀线阵 (ULA)', '均匀圆阵 (UCA)', '矩形面阵', 'L型阵列', '十字阵', '自定义'])
        self.combo_template.setMaximumWidth(200)
        self.combo_template.currentIndexChanged.connect(self._on_template_change)
        _type_label = QLabel('阵列类型')
        _type_label.setObjectName('textMuted')
        ctrl_layout.addWidget(_type_label)
        ctrl_layout.addWidget(self.combo_template)

        _n_label = QLabel('阵元数')
        _n_label.setObjectName('textMuted')
        ctrl_layout.addWidget(_n_label)
        self.spin_N = QSpinBox()
        self.spin_N.setRange(2, 128)
        self.spin_N.setValue(8)
        self.spin_N.setMaximumWidth(80)
        self.spin_N.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.spin_N)

        _d_label = QLabel('间距 (λ)')
        _d_label.setObjectName('textMuted')
        ctrl_layout.addWidget(_d_label)
        self.spin_d = QDoubleSpinBox()
        self.spin_d.setRange(0.1, 5.0)
        self.spin_d.setValue(0.5)
        self.spin_d.setSingleStep(0.1)
        self.spin_d.setMaximumWidth(90)
        self.spin_d.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.spin_d)

        self.uca_radius_label = QLabel('UCA 半径 (λ)')
        self.uca_radius_label.setObjectName('textMuted')
        self.spin_radius = QDoubleSpinBox()
        self.spin_radius.setRange(0.1, 100.0)
        self.spin_radius.setValue(2.0)
        self.spin_radius.setSingleStep(0.1)
        self.spin_radius.setMaximumWidth(90)
        self.spin_radius.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.uca_radius_label)
        ctrl_layout.addWidget(self.spin_radius)

        self.rect_rows_label = QLabel('行数:')
        self.spin_rows = QSpinBox()
        self.spin_rows.setRange(1, 128)
        self.spin_rows.setValue(2)
        self.spin_rows.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.rect_rows_label)
        ctrl_layout.addWidget(self.spin_rows)

        self.rect_cols_label = QLabel('列数:')
        self.spin_cols = QSpinBox()
        self.spin_cols.setRange(1, 128)
        self.spin_cols.setValue(4)
        self.spin_cols.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.rect_cols_label)
        ctrl_layout.addWidget(self.spin_cols)

        self.rect_dx_label = QLabel('X间距(λ):')
        self.spin_dx = QDoubleSpinBox()
        self.spin_dx.setRange(0.1, 5.0)
        self.spin_dx.setValue(0.5)
        self.spin_dx.setSingleStep(0.1)
        self.spin_dx.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.rect_dx_label)
        ctrl_layout.addWidget(self.spin_dx)

        self.rect_dy_label = QLabel('Y间距(λ):')
        self.spin_dy = QDoubleSpinBox()
        self.spin_dy.setRange(0.1, 5.0)
        self.spin_dy.setValue(0.5)
        self.spin_dy.setSingleStep(0.1)
        self.spin_dy.valueChanged.connect(self._on_param_change)
        ctrl_layout.addWidget(self.rect_dy_label)
        ctrl_layout.addWidget(self.spin_dy)

        for widget in (
            self.uca_radius_label, self.spin_radius,
            self.rect_rows_label, self.spin_rows,
            self.rect_cols_label, self.spin_cols,
            self.rect_dx_label, self.spin_dx,
            self.rect_dy_label, self.spin_dy,
        ):
            widget.hide()

        ctrl_layout.addWidget(QLabel('频率:'))
        self.combo_freq = QComboBox()
        self.combo_freq.addItems(['10 GHz', '2.4 GHz', '5.8 GHz', '1 GHz', '自定义'])
        self.combo_freq.currentIndexChanged.connect(self._on_freq_change)
        ctrl_layout.addWidget(self.combo_freq)

        self.edit_freq_custom = QLineEdit('10000000000')
        self.edit_freq_custom.setPlaceholderText('数值或带单位, 如 3.5e9 / 3.5 GHz')
        self.edit_freq_custom.setToolTip('支持 Hz / kHz / MHz / GHz，也可直接输入纯数值（Hz）')
        self.edit_freq_custom.setMaximumWidth(170)
        self.edit_freq_custom.editingFinished.connect(self._on_freq_change)
        self.edit_freq_custom.hide()
        ctrl_layout.addWidget(self.edit_freq_custom)

        # 自定义频率单位选择（Hz / MHz / GHz），与数值框配套显示
        self.combo_freq_unit = QComboBox()
        self.combo_freq_unit.addItems(['Hz', 'MHz', 'GHz'])
        self.combo_freq_unit.setCurrentIndex(2)
        self.combo_freq_unit.setMaximumWidth(96)
        self._freq_unit_index = 2
        self.combo_freq_unit.currentIndexChanged.connect(self._on_freq_unit_change)
        self.combo_freq_unit.hide()
        ctrl_layout.addWidget(self.combo_freq_unit)

        self.combo_weight = QComboBox()
        self.combo_weight.addItems(['均匀加权', '余弦加权', '汉明加权', '切比雪夫近似（副瓣约束暂未实现）'])
        self.combo_weight.setMaximumWidth(240)
        self.combo_weight.currentIndexChanged.connect(self._on_param_change)
        _w_label = QLabel('加权')
        _w_label.setObjectName('textMuted')
        ctrl_layout.addWidget(_w_label)
        ctrl_layout.addWidget(self.combo_weight)

        self.btn_edit_custom = QPushButton('编辑自定义')
        set_button_icon(self.btn_edit_custom, 'edit')
        set_variant(self.btn_edit_custom, 'secondary')
        self.btn_edit_custom.clicked.connect(self._edit_custom_coords)
        self.btn_edit_custom.hide()
        ctrl_layout.addWidget(self.btn_edit_custom)

        ctrl_card_lay.addLayout(ctrl_layout)
        layout.addWidget(ctrl_card)

        # 主区域
        splitter = QSplitter(Qt.Horizontal)

        # 左侧：阵列布局 + 坐标表格
        left_widget = QFrame()
        left_widget.setObjectName('card')
        left_widget.setMinimumWidth(340)   # W1：4 列坐标表 + 图，1024 下不横向滚动
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)

        # 阵列俯视图
        self.array_figure = Figure(figsize=(3, 3), dpi=100, facecolor='white')
        self.array_canvas = FigureCanvas(self.array_figure)
        left_layout.addWidget(QLabel('阵列俯视图'))
        left_layout.addWidget(self.array_canvas)

        # 坐标表格
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(['X (m)', 'Y (m)', '幅度', '相位 (°)'])
        # §4.6 / §5.2 ②：按内容定宽，禁止手写固定列宽。
        # 实测 Consolas 10pt 下 "-0.052" 占 78px，加 QSS 的左右 padding 需要
        # ≥90px；手写 88px 列会被 Qt elide 成 "-0...."，数字就失去了可读性。
        # ResizeToContents + 末列 stretch 在 1024 / 1560 两档都不会 elide。
        _header = self.table.horizontalHeader()
        _header.setSectionResizeMode(QHeaderView.ResizeToContents)
        _header.setMinimumSectionSize(72)
        _header.setStretchLastSection(True)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setAlternatingRowColors(True)
        # 640 高窗口里表格会被压到 64px（连表头+2 行都放不下）：
        # 只设**下限**（2 行），高度仍随窗口弹性变化。
        ensure_table_rows(self.table, 2)
        self.table.itemChanged.connect(self._on_table_edit)
        left_layout.addWidget(QLabel('阵元坐标'))
        # AR-01: 坐标来源标签与恢复按钮
        mode_row = QHBoxLayout()
        self._lbl_mode = QLabel('来源：模板生成')
        self._lbl_mode.setObjectName('textMuted')
        mode_row.addWidget(self._lbl_mode)
        self._btn_restore_template = QPushButton('恢复模板')
        set_button_icon(self._btn_restore_template, 'reload')
        set_variant(self._btn_restore_template, 'secondary')
        self._btn_restore_template.setProperty('compact', 'true')
        self._btn_restore_template.clicked.connect(self._restore_template)
        self._btn_restore_template.hide()
        mode_row.addWidget(self._btn_restore_template)
        mode_row.addStretch()
        left_layout.addLayout(mode_row)
        left_layout.addWidget(self.table, 1)

        splitter.addWidget(left_widget)

        # 右侧：方向图 + 指标
        right_widget = QFrame()
        right_widget.setObjectName('card')
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(12, 12, 12, 12)
        right_layout.setSpacing(8)

        # 方向图
        self.pattern_figure = Figure(figsize=(5, 3.5), dpi=120, facecolor='white')
        self.pattern_canvas = FigureCanvas(self.pattern_figure)
        self.pattern_toolbar = make_chart_toolbar(self.pattern_canvas, self)
        right_layout.addWidget(self.pattern_toolbar)
        right_layout.addWidget(self.pattern_canvas, 1)

        # 显示控制
        view_layout = QHBoxLayout()
        view_layout.setContentsMargins(0, 4, 0, 4)
        view_layout.setSpacing(8)
        self.chk_polar = QCheckBox('极坐标')
        view_layout.addWidget(self.chk_polar)
        self.combo_cut = QComboBox()
        # AR-02b: 文案如实描述投影轴（路径 B）
        self.combo_cut.addItems(['方位面 (XY)', 'XZ 切面（沿 Y 投影）'])
        self.combo_cut.setToolTip('单轴投影，非真实俯仰面；XZ 切面为沿 Y 轴的 sin(θ) 投影')
        view_layout.addWidget(self.combo_cut)
        self.combo_cut.currentIndexChanged.connect(self._refresh_all)  # AR-02
        self.chk_polar.stateChanged.connect(self._replot)
        view_layout.addStretch()
        right_layout.addLayout(view_layout)

        # 指标表（V2 §4.6 / 呈现规范 §4.4：真表格，不再用空格填充）
        # 属性名保持 metrics_text（其它模块可能引用），类型由 QTextEdit 改为 QTableWidget
        self.metrics_text = QTableWidget()
        self.metrics_text.setObjectName('metricsTable')
        self.metrics_text.setColumnCount(3)
        self.metrics_text.setHorizontalHeaderLabels(['指标', '数值', '说明'])
        _mheader = self.metrics_text.horizontalHeader()
        # 指标名如 "3dB 波束宽度" 在 10pt 下超过固定 132px，会被 elide 成
        # "3dB 波..."；前两列按内容定宽，说明列 stretch 吸收剩余空间。
        _mheader.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        _mheader.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        _mheader.setSectionResizeMode(2, QHeaderView.Stretch)
        _mheader.setMinimumSectionSize(72)
        self.metrics_text.verticalHeader().setVisible(False)
        # 评审 P1-3：行高 26 → 32，数值与说明不再挤在一行
        self.metrics_text.verticalHeader().setDefaultSectionSize(32)
        self.metrics_text.setAlternatingRowColors(True)
        self.metrics_text.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.metrics_text.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.metrics_text.setWordWrap(False)
        self.metrics_text.setMinimumHeight(140)
        self.metrics_text.setMaximumHeight(220)
        self.metrics_table = self.metrics_text
        right_layout.addWidget(self.metrics_text)

        # 表格编辑错误条（同一错误只出现在这一处）
        self._metrics_error = QFrame()
        self._metrics_error.setObjectName('errorBar')
        _err_layout = QHBoxLayout(self._metrics_error)
        _err_layout.setContentsMargins(8, 4, 8, 4)
        self._metrics_error_label = QLabel('')
        self._metrics_error_label.setObjectName('errorText')
        self._metrics_error_label.setWordWrap(True)
        _err_layout.addWidget(self._metrics_error_label, 1)
        self._metrics_error.setVisible(False)
        right_layout.addWidget(self._metrics_error)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)
        self._splitter = splitter
        layout.addWidget(splitter, 1)

        self._update_all()

    def _responsive_splits(self):
        return [(self._splitter, dict(weights=[1, 2], mins=[340, 420]))]

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_responsive_split()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_split()

    def _freq_unit_factor(self, index=None):
        """单位下拉框 → Hz 换算系数。"""
        idx = self.combo_freq_unit.currentIndex() if index is None else index
        return (1.0, 1e6, 1e9)[max(0, min(2, int(idx)))]

    def _get_freq(self):
        idx = self.combo_freq.currentIndex()
        if idx < 4:
            return [10e9, 2.4e9, 5.8e9, 1e9][idx]
        text = str(self.edit_freq_custom.text()).strip().replace(',', '').replace(' ', '')
        if not text:
            raise ValueError('频率不能为空')
        if re.search(r'(?i)(ghz|mhz|khz|hz|g|m|k)$', text):
            return self._parse_custom_freq(text)
        try:
            value = float(text)
        except ValueError:
            raise ValueError('频率必须是数值')
        freq = value * self._freq_unit_factor()
        if not math.isfinite(freq) or freq <= 0:
            raise ValueError('频率必须是大于 0 的有限数值')
        return freq

    def _on_freq_unit_change(self, *args):
        """单位切换时换算显示值，保证物理频率不变。"""
        try:
            value = float(str(self.edit_freq_custom.text()).strip().replace(',', ''))
        except ValueError:
            self._freq_unit_index = self.combo_freq_unit.currentIndex()
            return
        old_factor = self._freq_unit_factor(self._freq_unit_index)
        new_factor = self._freq_unit_factor()
        self._freq_unit_index = self.combo_freq_unit.currentIndex()
        if old_factor and new_factor and old_factor != new_factor:
            self.edit_freq_custom.setText('%g' % (value * old_factor / new_factor))
        self._on_freq_change()

    @staticmethod
    def _parse_custom_freq(text):
        """解析自定义频率，支持纯数值（Hz）或带 Hz/kHz/MHz/GHz 后缀。"""
        s = str(text).strip().replace(',', '').replace(' ', '')
        if not s:
            raise ValueError('频率不能为空')
        match = re.fullmatch(
            r'(?i)([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(ghz|mhz|khz|hz|g|m|k)?',
            s,
        )
        if not match:
            raise ValueError('频率必须是数值，可选单位 Hz/kHz/MHz/GHz')
        value = float(match.group(1))
        unit = (match.group(2) or 'hz').lower()
        factor = {'hz': 1.0, 'khz': 1e3, 'k': 1e3,
                  'mhz': 1e6, 'm': 1e6, 'ghz': 1e9, 'g': 1e9}[unit]
        freq = value * factor
        if not math.isfinite(freq) or freq <= 0:
            raise ValueError('频率必须是大于 0 的有限数值')
        return freq

    def _on_freq_change(self, *args):
        is_custom = self.combo_freq.currentIndex() == self.combo_freq.count() - 1
        self.edit_freq_custom.setVisible(is_custom)
        self.combo_freq_unit.setVisible(is_custom)
        try:
            self.fc = self._get_freq()
        except ValueError as exc:
            set_prop(self.edit_freq_custom, 'state', 'error')
            self.edit_freq_custom.setToolTip(str(exc))
            logger.warning('频率设置无效: %s', exc)
            return
        set_prop(self.edit_freq_custom, 'state', '')
        self.edit_freq_custom.setToolTip('支持 Hz / kHz / MHz / GHz，也可直接输入纯数值（Hz）')
        self._on_param_change()

    def _on_template_change(self):
        # AR-01: 手工态下切模板需确认
        if getattr(self, '_is_manual_mode', False):
            from PyQt5.QtWidgets import QMessageBox
            reply = QMessageBox.question(
                self,
                '切换模板',
                '当前为手工坐标模式，切换模板将重置所有坐标。\n\n确定切换？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                # 恢复原来的模板选择
                self.combo_template.blockSignals(True)
                self.combo_template.setCurrentIndex(getattr(self, '_last_template_idx', 0))
                self.combo_template.blockSignals(False)
                return
            self._is_manual_mode = False
        self._last_template_idx = self.combo_template.currentIndex()
        idx = self.combo_template.currentIndex()
        is_custom = (idx == 5)
        is_uca = (idx == 1)
        is_rect = (idx == 2)
        self.spin_N.setVisible(not is_custom)
        self.btn_edit_custom.setVisible(is_custom)
        self.spin_d.setVisible(not is_custom and not is_rect)

        self.uca_radius_label.setVisible(is_uca)
        self.spin_radius.setVisible(is_uca)
        for widget in (
            self.rect_rows_label, self.spin_rows,
            self.rect_cols_label, self.spin_cols,
            self.rect_dx_label, self.spin_dx,
            self.rect_dy_label, self.spin_dy,
        ):
            widget.setVisible(is_rect)

        if is_rect:
            self._sync_rect_count()
        self._generate_template()
        self._update_all()

    def _sync_rect_count(self):
        count = self.spin_rows.value() * self.spin_cols.value()
        if self.spin_N.value() != count:
            self.spin_N.blockSignals(True)
            self.spin_N.setValue(count)
            self.spin_N.blockSignals(False)

    def _on_param_change(self):
        # AR-01: 手工态下参数变化不重建坐标
        if getattr(self, '_is_manual_mode', False):
            return
        if self.combo_template.currentIndex() == 2:
            self._sync_rect_count()
        self._generate_template()
        self._update_all()

    def _generate_template(self):
        """根据模板生成阵元坐标"""
        idx = self.combo_template.currentIndex()
        N = self.spin_N.value()
        d_lam = self.spin_d.value()
        lam = C / self.fc

        if idx == 0:  # ULA
            self.elements = []
            for i in range(N):
                x = (i - (N-1)/2) * d_lam * lam
                self.elements.append({'x': x, 'y': 0.0, 'amp': 1.0, 'phase': 0.0})
        elif idx == 1:  # UCA
            radius = self.spin_radius.value() * lam
            self.elements = []
            for i in range(N):
                angle = 2 * math.pi * i / N
                self.elements.append({
                    'x': radius * math.cos(angle),
                    'y': radius * math.sin(angle),
                    'amp': 1.0, 'phase': 0.0
                })
        elif idx == 2:  # 矩形面阵
            rows = self.spin_rows.value()
            cols = self.spin_cols.value()
            dx_lam = self.spin_dx.value()
            dy_lam = self.spin_dy.value()
            self.elements = []
            for r in range(rows):
                for c in range(cols):
                    x = (c - (cols - 1) / 2) * dx_lam * lam
                    y = (r - (rows - 1) / 2) * dy_lam * lam
                    self.elements.append({'x': x, 'y': y, 'amp': 1.0, 'phase': 0.0})
        elif idx == 3:  # L阵
            Nx = max(N // 2, 2)
            Ny = N - Nx + 1
            self.elements = []
            for i in range(Nx):
                x = i * d_lam * lam
                self.elements.append({'x': x, 'y': 0.0, 'amp': 1.0, 'phase': 0.0})
            for i in range(1, Ny):
                y = i * d_lam * lam
                self.elements.append({'x': 0.0, 'y': y, 'amp': 1.0, 'phase': 0.0})
        elif idx == 4:  # 十字阵 (AR-03: 中心+四臂对称，使实际数=N)
            self.elements = [{'x': 0.0, 'y': 0.0, 'amp': 1.0, 'phase': 0.0}]  # 中心
            n_arms = (N - 1) // 4  # 每臂元素数
            remaining = (N - 1) - n_arms * 4  # 余数分给前几臂
            arm_sizes = [n_arms] * 4
            for i in range(remaining):
                arm_sizes[i] += 1
            # 四臂: +x, -x, +y, -y
            for arm_idx, (dx, dy) in enumerate([(1, 0), (-1, 0), (0, 1), (0, -1)]):
                for j in range(1, arm_sizes[arm_idx] + 1):
                    self.elements.append({
                        'x': dx * j * d_lam * lam,
                        'y': dy * j * d_lam * lam,
                        'amp': 1.0, 'phase': 0.0,
                    })
        else:  # 自定义
            pass

    def _compute_weights(self):
        """计算加权系数"""
        N = len(self.elements)
        if N == 0:
            return np.array([], dtype=float)
        w_idx = self.combo_weight.currentIndex()
        if w_idx == 0:
            amps = np.ones(N)
        elif w_idx == 1:
            amps = np.cos(np.linspace(-math.pi / 2, math.pi / 2, N)) + 0.1
        elif w_idx == 2:
            amps = 0.54 - 0.46 * np.cos(
                2 * math.pi * np.arange(N) / max(N - 1, 1))
        elif w_idx == 3:
            amps = self._chebyshev(N, 30)  # AR-04: 合并为一项，副瓣约束暂未实现
        else:
            amps = np.ones(N)
        scale = float(np.max(np.abs(amps)))
        return amps / scale if scale > 0 else np.zeros(N)

    def _chebyshev(self, N, sidelobe_db):
        """切比雪夫加权近似（AR-04: 副瓣约束暂未实现，当前为均匀/余弦近似）"""
        if N < 2:
            return np.ones(max(N, 0))
        # beta=0.5 为固定值，真正的 Dolph-Chebyshev 需要反解 beta 并配置零点
        beta = 0.5
        x0 = np.cosh(1.0 / N * np.arccosh(10 ** (sidelobe_db / 20)))
        amps = []
        for n in range(N):
            val = 0
            for m in range(N):
                angle = math.pi * (2 * m + 1) / (2 * N)
                val += np.cos((n - (N - 1) / 2) * angle) * np.cos(
                    beta * math.pi * m / N)
            amps.append(abs(val))
        return np.array(amps)

    def _calc_pattern(self, theta_deg):
        """计算方向图，包含阵元幅度和相位。"""
        _validate_elements(self.elements)
        lam = C / self.fc
        k = 2 * math.pi / lam
        theta = np.deg2rad(theta_deg)
        amps = self._compute_weights()
        cut = self.combo_cut.currentIndex()

        pattern = np.zeros_like(theta, dtype=complex)
        for ei, elem in enumerate(self.elements):
            u = elem['x'] if cut == 0 else elem['y']
            geometric_phase = k * u * np.sin(theta)
            element_phase = math.radians(float(elem['phase']))
            pattern += (
                amps[ei] * np.exp(1j * geometric_phase)
                * float(elem['amp']) * np.exp(1j * element_phase)
            )

        gain = 20 * np.log10(np.abs(pattern) + 1e-30)
        return gain - np.max(gain)

    @staticmethod
    def _local_peak_indices(gains, start, end):
        peaks = []
        for index in range(max(1, start), min(len(gains) - 1, end + 1)):
            if gains[index] >= gains[index - 1] and gains[index] > gains[index + 1]:
                peaks.append(index)
            elif gains[index] > gains[index - 1] and gains[index] >= gains[index + 1]:
                peaks.append(index)
        return peaks

    def _extract_metrics(self, angles, gains):
        """提取主瓣边界、左右副瓣和构型相关指标。"""
        angles = np.asarray(angles, dtype=float)
        gains = np.asarray(gains, dtype=float)
        if len(angles) != len(gains) or len(gains) < 3:
            raise ValueError('方向图采样点不足')

        max_gain_db = float(np.max(gains))
        max_idx = int(np.argmax(gains))
        threshold = max_gain_db - 3

        left_boundary = max_idx
        while left_boundary > 0 and gains[left_boundary - 1] >= threshold:
            left_boundary -= 1
        right_boundary = max_idx
        while right_boundary < len(gains) - 1 and gains[right_boundary + 1] >= threshold:
            right_boundary += 1
        beamwidth = float(angles[right_boundary] - angles[left_boundary])

        left_peaks = self._local_peak_indices(gains, 1, left_boundary - 1)
        right_peaks = self._local_peak_indices(
            gains, right_boundary + 1, len(gains) - 2)
        sidelobe_indices = left_peaks + right_peaks
        left_sll = (
            float(gains[left_peaks[np.argmax(gains[left_peaks])]] - max_gain_db)
            if left_peaks else -99.0
        )
        right_sll = (
            float(gains[right_peaks[np.argmax(gains[right_peaks])]] - max_gain_db)
            if right_peaks else -99.0
        )
        first_sll = max(left_sll, right_sll)

        grating_candidates = [
            index for index in sidelobe_indices
            if gains[index] - max_gain_db > -15
        ]
        if grating_candidates:
            grating_index = max(grating_candidates, key=lambda index: gains[index])
            grating_level = float(gains[grating_index] - max_gain_db)
            grating_angle = float(angles[grating_index])
        else:
            grating_level = -99.0
            grating_angle = 0.0

        template_idx = self.combo_template.currentIndex()
        lam = C / self.fc
        N = len(self.elements)
        d_lam = self.spin_d.value()
        array_type = (
            'ULA' if template_idx == 0 else
            'UCA' if template_idx == 1 else
            'RECT' if template_idx == 2 else
            'CUSTOM'
        )

        if template_idx == 0:
            aperture_x = (N - 1) * d_lam
            aperture_y = 0.0
            aperture = aperture_x
            beamwidth_formula = f'50.8/(N*d) = {50.8 / max(N * d_lam, 1e-12):.2f}°'
            theoretical_beamwidth = 50.8 / max(N * d_lam, 1e-12)
            from .calc_formulas import unambiguous_fov_deg  # AR-05+CC-08
            if d_lam > 1:
                grating_formula = f'asin(1/d) = {math.degrees(math.asin(min(1 / d_lam, 1))):.1f}°'
            else:
                grating_formula = 'd≤1λ，无栅瓣'
            unambig = unambiguous_fov_deg(d_lam)  # AR-05+CC-08
        elif template_idx == 1:
            radius_lam = self.spin_radius.value()
            aperture_x = aperture_y = 2 * radius_lam
            aperture = aperture_x
            theoretical_beamwidth = 50.8 / max(2 * radius_lam, 1e-12)
            beamwidth_formula = (
                f'50.8/(2R) = {theoretical_beamwidth:.2f}°'
            )
            grating_formula = '圆阵无一维线阵栅瓣公式'
            unambig = 180.0
        elif template_idx == 2:
            rows = self.spin_rows.value()
            cols = self.spin_cols.value()
            dx_lam = self.spin_dx.value()
            dy_lam = self.spin_dy.value()
            aperture_x = (cols - 1) * dx_lam
            aperture_y = (rows - 1) * dy_lam
            aperture = math.hypot(aperture_x, aperture_y)
            theoretical_beamwidth = min(
                50.8 / max(cols * dx_lam, 1e-12),
                50.8 / max(rows * dy_lam, 1e-12),
            )
            beamwidth_formula = (
                f'方位 {50.8 / max(cols * dx_lam, 1e-12):.2f}° / '
                f'俯仰 {50.8 / max(rows * dy_lam, 1e-12):.2f}°'
            )
            if dx_lam > 1 or dy_lam > 1:
                spacing = max(dx_lam, dy_lam)
                grating_formula = (
                    f'asin(1/dmax) = '
                    f'{math.degrees(math.asin(min(1 / spacing, 1))):.1f}°'
                )
            else:
                grating_formula = 'dx,dy≤1λ，无一维栅瓣'
            unambig = min(
                90.0 if dx_lam > 0.5 else 180.0,
                90.0 if dy_lam > 0.5 else 180.0,
            )
        else:
            xs = [float(element['x']) / lam for element in self.elements]
            ys = [float(element['y']) / lam for element in self.elements]
            aperture_x = max(xs) - min(xs)
            aperture_y = max(ys) - min(ys)
            aperture = math.hypot(aperture_x, aperture_y)
            theoretical_beamwidth = beamwidth
            beamwidth_formula = '由数值方向图测量'
            grating_formula = '自定义阵列按数值峰值判断'
            unambig = 180.0

        from .calc_formulas import array_gain_db  # AR-05+CC-08
        array_gain = array_gain_db(max(N, 1), element_gain_dbi=3.0)  # AR-05+CC-08
        return {
            'gain': array_gain,
            'beamwidth': beamwidth,
            'theoretical_beamwidth': theoretical_beamwidth,
            'beamwidth_formula': beamwidth_formula,
            'first_sll': first_sll,
            'left_sll': left_sll,
            'right_sll': right_sll,
            'main_left': float(angles[left_boundary]),
            'main_right': float(angles[right_boundary]),
            'grating_level': grating_level,
            'grating_angle': grating_angle,
            'grating_formula': grating_formula,
            'aperture': aperture,
            'aperture_x': aperture_x,
            'aperture_y': aperture_y,
            'unambig': unambig,
            'array_type': array_type,
            'N': N,
            'd_lam': d_lam,
        }

    def _plot_array(self):
        """绘制阵列俯视图"""
        self.array_figure.clear()
        ax = self.array_figure.add_subplot(111)

        xs = [e['x'] for e in self.elements]
        ys = [e['y'] for e in self.elements]
        amps = self._compute_weights()

        for i, (x, y) in enumerate(zip(xs, ys)):
            size = max(20, amps[i] * 80)
            ax.scatter(x, y, s=size, c=CHART_COLORS[0], marker='o', alpha=0.75, zorder=5)
            ax.annotate(str(i+1), (x, y), xytext=(4, 4),
                       textcoords='offset points', fontsize=6)

        # 坐标轴
        margin = max(np.ptp(xs) * 0.3 if len(xs) > 1 else 0.05, 0.02)
        ax.set_xlim(min(xs) - margin, max(xs) + margin)
        ax.set_ylim(min(ys) - margin, max(ys) + margin)
        ax.set_xlabel('X (m)', fontsize=8)
        ax.set_ylabel('Y (m)', fontsize=8)
        ax.set_aspect('equal')
        ax.grid(True, linestyle='--', alpha=0.3)
        # 3×3 小图不留边距会把竖排的 Y 轴标签裁到画布外，只看到半截 "(m)"
        self.array_figure.tight_layout(pad=0.8)
        self.array_canvas.draw()

    def _refresh_all(self):
        """AR-02: 切面变更时重绘 + 重算指标 + 更新极坐标视图，三者同源。"""
        self._replot()
        self._update_metrics()
        if hasattr(self, '_update_polar_view'):
            self._update_polar_view()

    def _replot(self):
        self._plot_pattern()

    def _plot_pattern(self):
        """绘制方向图"""
        fig = self.pattern_figure
        fig.clear()

        if self.chk_polar.isChecked():
            ax = fig.add_subplot(111, projection='polar')
            theta_deg = np.arange(-180, 181, 1)
            gains = self._calc_pattern(theta_deg)
            theta_rad = np.deg2rad(theta_deg)
            ax.plot(theta_rad, gains, color=CHART_COLORS[0], linewidth=1.4)
            ax.set_theta_offset(np.pi/2)
            ax.set_theta_direction(-1)
            ax.set_thetamin(-90)
            ax.set_thetamax(90)
            ax.set_title('方向图 (极坐标)', fontsize=11, fontweight='bold')
        else:
            cut = self.combo_cut.currentIndex()
            if cut == 0:
                theta_deg = np.arange(-90, 91, 0.5)
                label = '方位角 (°)'
            else:
                theta_deg = np.arange(-90, 91, 0.5)
                label = '俯仰角 (°)'

            gains = self._calc_pattern(theta_deg)

            ax = fig.add_subplot(111)
            ax.plot(theta_deg, gains, color=CHART_COLORS[0], linewidth=1.4, label='方向图')

            # 3dB线
            max_g = np.max(gains)
            ax.axhline(max_g - 3, color=CHART_COLORS[2], linestyle=(0, (4, 3)),
                       linewidth=1.2, alpha=0.9, label='-3 dB')

            # 评审 P1-2：Y 轴标题与 0 / -50 刻度贴在一起，labelpad 拉开
            ax.set_xlabel(label, fontsize=10, labelpad=8)
            ax.set_ylabel('归一化增益 (dB)', fontsize=10, labelpad=12)
            ax.set_title('阵列方向图', fontsize=12, fontweight='bold')
            ax.grid(True, linestyle='--', alpha=0.3)
            ax.set_xlim(-90, 90)
            ax.set_ylim(max(-50, np.min(gains) - 2), 3)
            style_axes_legend(ax, loc='upper right')

        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            fig.tight_layout()
            self.pattern_canvas.draw()

    def _update_metrics(self):
        """更新指标表（3 列：指标 / 数值 / 说明，数值列右对齐等宽）。"""
        theta_deg = np.arange(-90, 91, 0.5)
        gains = self._calc_pattern(theta_deg)
        metrics = self._extract_metrics(theta_deg, gains)

        if metrics['grating_level'] > -10:
            warning, warning_tone = '栅瓣严重', 'danger'
        elif metrics['grating_level'] > -20:
            warning, warning_tone = '注意栅瓣', 'warning'
        else:
            warning, warning_tone = '栅瓣正常', 'success'

        type_labels = {
            'ULA': '均匀线阵',
            'UCA': '均匀圆阵',
            'RECT': '矩形面阵',
            'CUSTOM': '自定义/复合阵',
        }
        aperture_value = num_fixed(metrics['aperture'], 2, unit='λ')
        aperture_note = '构型相关'
        if metrics['array_type'] == 'RECT':
            aperture_value = (
                f'{num_fixed(metrics["aperture_x"], 2)}λ / '
                f'{num_fixed(metrics["aperture_y"], 2)}λ'
            )
            aperture_note = 'X / Y 孔径'
        unambig_value = (
            f'±{num_fixed(metrics["unambig"], 1, unit="°")}'
            if metrics['array_type'] not in ('UCA', 'CUSTOM')
            else MISSING
        )
        unambig_note = (
            '间距相关的无模糊范围'
            if metrics['array_type'] not in ('UCA', 'CUSTOM')
            else '圆阵/自定义按数值方向图判断'
        )
        sidelobe_note = (
            f'左 {num_fixed(metrics["left_sll"], 1)} / '
            f'右 {num_fixed(metrics["right_sll"], 1)} dB'
        )
        rows = [
            ('阵列类型', type_labels.get(metrics['array_type'],
                                       str(metrics['array_type'])), '构型模板'),
            ('阵元数', num_fixed(metrics['N'], 0), MISSING),
            ('阵列增益', num_fixed(metrics['gain'], 1, unit='dBi'),
             '近似 10·log10(N) + 3'),
            ('3dB 波束宽度', num_fixed(metrics['beamwidth'], 1, unit='°'),
             str(metrics['beamwidth_formula'])),
            ('第一副瓣', num_fixed(metrics['first_sll'], 1, unit='dB'),
             sidelobe_note),
            ('主瓣边界',
             f'{num_fixed(metrics["main_left"], 1)}° ~ '
             f'{num_fixed(metrics["main_right"], 1)}°',
             '-3 dB 连续区域'),
            ('阵列孔径', aperture_value, aperture_note),
            ('无模糊范围', unambig_value, unambig_note),
            ('栅瓣电平', num_fixed(metrics['grating_level'], 1, unit='dB'),
             warning),
            ('栅瓣公式', MISSING, str(metrics['grating_formula'])),
        ]
        if metrics['grating_level'] > -20 and metrics['array_type'] != 'UCA':
            rows.append((
                '栅瓣角度',
                num_fixed(metrics['grating_angle'], 1, unit='°'),
                '间距需 ≤ 1λ',
            ))

        table = self.metrics_table
        table.setRowCount(len(rows))
        for row_index, (key, value, note) in enumerate(rows):
            for column, text in enumerate((key, value, note)):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                if column == 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                else:
                    item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                if column == 2:
                    # 说明列降一档文字色（评审 P1-3）：与数值列拉开层级
                    item.setForeground(QColor(TOKENS['n600']))
                table.setItem(row_index, column, item)
        # 栅瓣状态用右下角徽章表达（不用 emoji 染色）
        self._grating_tone = warning_tone
        fill_tooltip(table)

    def _show_metrics_error(self, message):
        """阵元表输入错误：内联错误条（与输入框错误态一一对应）。"""
        has_error = bool(message)
        self._metrics_error.setVisible(has_error)
        if has_error:
            self._metrics_error_label.setText(f'阵元表输入无效：{message}')

    def _update_all(self):
        """全部更新"""
        self._update_table()
        self._plot_array()
        self._plot_pattern()
        self._update_metrics()

    def _update_table(self):
        """更新坐标表格"""
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.elements))
        for i, e in enumerate(self.elements):
            values = (
                num_fixed(e['x'], 3),
                num_fixed(e['y'], 3),
                num_fixed(e['amp'], 2),
                num_fixed(e['phase'], 1),
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                # 全局字体规范 §2.5：西文/数字 Segoe UI 领排——表头、右侧指标表、
                # 自定义坐标对话框均用 FONT_UI，此表曾独用等宽（Cascadia Mono
                # 斜杠零）与全页字体割裂，即用户反馈的"字体很奇怪"。
                # 列宽已改 ResizeToContents 自适应，无需等宽字体防 elide。
                item.setFont(make_font('fs12'))
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(i, column, item)
        self.table.blockSignals(False)
        fill_tooltip(self.table)

    def _on_table_edit(self):
        """表格编辑后立即校验并更新方向图和指标。"""
        parsed = []
        try:
            for i in range(self.table.rowCount()):
                x = float(self.table.item(i, 0).text())
                y = float(self.table.item(i, 1).text())
                amp = float(self.table.item(i, 2).text())
                phase = float(self.table.item(i, 3).text())
                parsed.append({'x': x, 'y': y, 'amp': amp, 'phase': phase})
            _validate_elements(parsed)
        except (ValueError, TypeError, AttributeError) as exc:
            self._show_metrics_error(safe_exception_message(exc))
            logger.warning('阵元表格输入无效: %s', exc)
            self._update_table()
            return
        self._show_metrics_error(None)

        self.elements = parsed
        # AR-01: 手工编辑后进入手工态
        self._is_manual_mode = True
        self._update_mode_label()
        self._plot_array()
        self._plot_pattern()
        self._update_metrics()

    def _update_mode_label(self):
        """AR-01: 显示当前坐标来源与恢复按钮。"""
        if not hasattr(self, '_lbl_mode'):
            return
        if getattr(self, '_is_manual_mode', False):
            self._lbl_mode.setText('来源：手工坐标')
            self._lbl_mode.setProperty('tone', 'warning')
            repolish(self._lbl_mode)
            if hasattr(self, '_btn_restore_template'):
                self._btn_restore_template.show()
        else:
            self._lbl_mode.setText('来源：模板生成')
            self._lbl_mode.setProperty('tone', 'success')
            repolish(self._lbl_mode)
            if hasattr(self, '_btn_restore_template'):
                self._btn_restore_template.hide()

    def _restore_template(self):
        """AR-01: 恢复模板坐标。"""
        self._is_manual_mode = False
        self._generate_template()
        self._update_mode_label()

    def _edit_custom_coords(self):
        """打开自定义阵元坐标编辑对话框（参考干涉仪模块设计）"""
        from PyQt5.QtWidgets import QDialog

        dialog = QDialog(self)
        dialog.setWindowTitle('自定义阵元坐标编辑')
        dialog.setMinimumSize(500, 400)
        dlg_layout = QVBoxLayout(dialog)

        # 提示信息
        info_label = QLabel(
            '坐标系说明：XY 平面，阵元位于 Z=0 平面。\n'
            '输入 X (m) 和 Y (m) 坐标即可。每次编辑完成后点击确定生效。'
        )
        info_label.setObjectName('textMuted')
        info_label.setWordWrap(True)
        dlg_layout.addWidget(info_label)

        # 表格
        self.custom_coords_table = QTableWidget()
        self.custom_coords_table.setColumnCount(4)
        self.custom_coords_table.setHorizontalHeaderLabels(
            ['X (m)', 'Y (m)', '幅度', '相位 (°)'])
        _dheader = self.custom_coords_table.horizontalHeader()
        _dheader.setSectionResizeMode(QHeaderView.ResizeToContents)
        _dheader.setMinimumSectionSize(56)
        _dheader.setStretchLastSection(True)
        dlg_layout.addWidget(self.custom_coords_table, 1)

        # 按钮行
        btn_layout = QHBoxLayout()
        btn_add = QPushButton('添加行')
        set_button_icon(btn_add, 'add')
        btn_add.clicked.connect(self._custom_add_row)
        btn_layout.addWidget(btn_add)

        btn_remove = QPushButton('删除选中')
        set_variant(btn_remove, 'danger')
        set_button_icon(btn_remove, 'delete')
        btn_remove.clicked.connect(self._custom_remove_row)
        btn_layout.addWidget(btn_remove)

        btn_layout.addStretch()

        btn_import = QPushButton('导入 CSV')
        set_button_icon(btn_import, 'open')
        btn_import.clicked.connect(self._custom_import_csv)
        btn_layout.addWidget(btn_import)
        dlg_layout.addLayout(btn_layout)

        # 确定/取消
        okcancel = QHBoxLayout()
        okcancel.addStretch()
        btn_ok = QPushButton('确定')
        btn_ok.clicked.connect(lambda: self._custom_apply(dialog))
        style_primary_button(btn_ok)
        okcancel.addWidget(btn_ok)

        btn_cancel = QPushButton('取消')
        btn_cancel.clicked.connect(dialog.reject)
        okcancel.addWidget(btn_cancel)
        dlg_layout.addLayout(okcancel)

        # 始终加载当前阵元，保留已编辑的幅度和相位。
        self.custom_coords_table.setRowCount(len(self.elements))
        for i, element in enumerate(self.elements):
            self.custom_coords_table.setItem(
                i, 0, QTableWidgetItem(num_fixed(float(element["x"]), 3)))
            self.custom_coords_table.setItem(
                i, 1, QTableWidgetItem(num_fixed(float(element["y"]), 3)))
            self.custom_coords_table.setItem(
                i, 2, QTableWidgetItem(num_fixed(float(element["amp"]), 2)))
            self.custom_coords_table.setItem(
                i, 3, QTableWidgetItem(num_fixed(float(element["phase"]), 1)))

        dialog.exec_()

    def _custom_add_row(self):
        """在自定义坐标表格中添加一行"""
        row = self.custom_coords_table.rowCount()
        self.custom_coords_table.insertRow(row)
        self.custom_coords_table.setItem(row, 0, QTableWidgetItem('0.000000'))
        self.custom_coords_table.setItem(row, 1, QTableWidgetItem('0.000000'))
        self.custom_coords_table.setItem(row, 2, QTableWidgetItem('1.0000'))
        self.custom_coords_table.setItem(row, 3, QTableWidgetItem('0.0'))

    def _custom_remove_row(self):
        """删除选中的行"""
        rows = set()
        for item in self.custom_coords_table.selectedItems():
            rows.add(item.row())
        for row in sorted(rows, reverse=True):
            self.custom_coords_table.removeRow(row)

    def _custom_import_csv(self):
        """从CSV文件导入坐标"""
        filepath, _ = QFileDialog.getOpenFileName(
            self, '导入阵元坐标 (CSV)', '', 'CSV文件 (*.csv);;文本文件 (*.txt);;所有文件 (*.*)'
        )
        if not filepath:
            return
        try:
            data = np.loadtxt(filepath, delimiter=',')
            if data.ndim == 1:
                data = data.reshape(-1, 1)
            if data.shape[1] >= 2:
                if len(data) < 2:
                    raise ValueError('自定义阵列至少需要 2 个有效阵元')
                self.custom_coords_table.setRowCount(len(data))
                for i, row in enumerate(data):
                    self.custom_coords_table.setItem(
                        i, 0, QTableWidgetItem(num_fixed(float(row[0]), 3)))
                    self.custom_coords_table.setItem(
                        i, 1, QTableWidgetItem(num_fixed(float(row[1]), 3)))
                    amp = float(row[2]) if data.shape[1] >= 3 else 1.0
                    phase = float(row[3]) if data.shape[1] >= 4 else 0.0
                    self.custom_coords_table.setItem(
                        i, 2, QTableWidgetItem(num_fixed(amp, 2)))
                    self.custom_coords_table.setItem(
                        i, 3, QTableWidgetItem(num_fixed(phase, 1)))
                QMessageBox.information(self, '导入成功', f'已导入 {len(data)} 个阵元')
            else:
                QMessageBox.warning(self, '格式错误', 'CSV文件至少需要2列数据 (X, Y)')
        except Exception as e:
            handle_ui_exception(self, logger, '导入阵列坐标', e)

    def _custom_apply(self, dialog):
        """应用自定义坐标"""
        try:
            coords = []
            elements = []
            for i in range(self.custom_coords_table.rowCount()):
                x = float(self.custom_coords_table.item(i, 0).text())
                y = float(self.custom_coords_table.item(i, 1).text())
                amp = float(self.custom_coords_table.item(i, 2).text())
                phase = float(self.custom_coords_table.item(i, 3).text())
                coords.append((x, y))
                elements.append({'x': x, 'y': y, 'amp': amp, 'phase': phase})
            _validate_elements(elements)
            self._custom_coords = coords
            self.elements = elements
            self._update_all()
            dialog.accept()
            QMessageBox.information(self, '编辑完成', f'已应用 {len(coords)} 个阵元的自定义坐标')
            return True
        except (ValueError, TypeError, AttributeError) as e:
            handle_ui_exception(self, logger, '应用阵列坐标', e)
            return False

    def statusBar(self):
        parent = self.parent()
        while parent is not None:
            if hasattr(parent, 'statusBar'):
                return parent.statusBar()
            parent = parent.parent()
        return None
