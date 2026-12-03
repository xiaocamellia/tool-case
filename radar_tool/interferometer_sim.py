"""
干涉仪测向仿真工具 - Interferometer Direction Finding Simulation Tool
基于 PyQt5 + matplotlib，用于阵列配置、DOA估计算法仿真与性能评估
"""

import numpy as np
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox,
    QPushButton, QLabel, QFileDialog, QComboBox, QDoubleSpinBox,
    QSpinBox, QMessageBox, QTextEdit, QTabWidget, QTableWidget,
    QTableWidgetItem, QHeaderView, QCheckBox, QSplitter, QLineEdit
)
from PyQt5.QtCore import Qt, QThread
from matplotlib.backends.backend_qt5agg import (
    FigureCanvasQTAgg as FigureCanvas,
)
from matplotlib.figure import Figure

from .ui_theme import make_font, set_text_tone, set_variant  # V2 语义样式工具
from .ui_theme import set_button_icon, style_primary_button, style_warning_button
from .ui_theme import SPACING_PX, SIZES_PX
from .ui_layout import (
    ResponsiveSplitMixin, bounded_scroll, fit_columns_to_content,
    form_label, limit_input_widths, make_chart_toolbar,
    set_table_height,
    sync_form_label_width,
)
from .error_ui import handle_ui_exception
from .logger import get_logger

logger = get_logger('interferometer_sim')
from .algorithms import (
    C,
    create_ula,
    create_uca,
    create_l_array,
    create_rect_array,
)
from .simulation_service import (
    SimulationWorker,
    MonteCarloWorker,
)
from .background_tasks import (
    ensure_task_can_start, register_background_task, task_result_is_current,
)
from .simulation_plot import SimulationPlotMixin
from .simulation_results import SimulationResultMixin
from .plotting import MatplotlibCanvas










class InterferometerSimPanel(SimulationResultMixin, SimulationPlotMixin,
                            QWidget, ResponsiveSplitMixin):
    """干涉仪测向仿真工具主面板"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.array_pos = None  # 当前阵列坐标
        self._custom_coords = None  # 自定义坐标缓存
        self.sim_result = None
        self.mc_errors = None
        self._sim_thread = None
        self._sim_worker = None
        self._sim_context = None
        self._mc_thread = None
        self._mc_worker = None
        self._mc_context = None
        self._sim_task_name = '干涉仪 DOA 仿真'
        self._sim_task_version = 0
        self._mc_task_name = '蒙特卡洛测向评估'
        self._mc_task_version = 0
        
        self._init_ui()
        self._load_default_array()
        logger.info('干涉仪测向仿真工具面板已创建')
    
    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        
        # ===== 顶部控制栏 =====
        ctrl_group = QGroupBox('仿真控制')
        ctrl_layout = QHBoxLayout(ctrl_group)
        
        self.btn_run = QPushButton('开始仿真')
        self.btn_run.clicked.connect(self.run_simulation)
        set_button_icon(self.btn_run, 'play')
        style_primary_button(self.btn_run)
        ctrl_layout.addWidget(self.btn_run)
        
        # 按钮四档：本页唯一主操作是「开始仿真」；评估为次操作，
        # 不再套 style_primary_button（否则两颗实心深蓝互相争抢）。
        self.btn_mc = QPushButton('蒙特卡洛评估')
        set_button_icon(self.btn_mc, 'run')
        self.btn_mc.clicked.connect(self.run_monte_carlo)
        set_variant(self.btn_mc, 'secondary')
        ctrl_layout.addWidget(self.btn_mc)
        
        self.btn_clear = QPushButton('清除结果')
        set_button_icon(self.btn_clear, 'clear')
        self.btn_clear.clicked.connect(self.clear_results)
        style_warning_button(self.btn_clear)
        ctrl_layout.addWidget(self.btn_clear)
        
        ctrl_layout.addStretch()
        main_layout.addWidget(ctrl_group)
        
        # ===== 主分割器：左配置 / 右结果 =====
        splitter = QSplitter(Qt.Horizontal)
        
        # ---- 左侧配置面板 ----
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(SPACING_PX['sp4'], SPACING_PX['sp4'],
                                     SPACING_PX['sp4'], SPACING_PX['sp4'])
        left_layout.setSpacing(SPACING_PX['sp4'])
        
        self._create_array_config(left_layout)
        self._create_signal_config(left_layout)
        self._create_algorithm_config(left_layout)
        
        # 侧栏滚动：窗口纵向不足时滚动而非压叠/裁切组框（D-02 症状类根因）。
        # 横向滚动条关闭 = 超宽内容会被静默裁掉。左栏给足 545px，
        # 让「标签 + 控件」4 列栅格完整落在视口内（1024 窗口仍放得下）。
        # A11 归零：统一走 bounded_scroll（boundedPane），不再手写 QScrollArea。
        left_scroll = bounded_scroll(left_widget, min_width=545,
                                     horizontal_policy=Qt.ScrollBarAlwaysOff)

        splitter.addWidget(left_scroll)
        
        # ---- 右侧结果面板 ----
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(SPACING_PX['sp4'], SPACING_PX['sp4'],
                                      SPACING_PX['sp4'], SPACING_PX['sp4'])
        right_layout.setSpacing(SPACING_PX['sp4'])
        
        self._create_results_panel(right_layout)
        
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        self._splitter = splitter
        
        main_layout.addWidget(splitter, 1)
        
        # 布局重构：统一本页表单标签列宽（按可见标签实测宽度），消除标签/控件重叠
        sync_form_label_width(self)
        # 左栏横向滚动条是关闭的（内容超出会被静默裁掉），必须把控件下限
        # 压到 96px：QDoubleSpinBox 默认 minimumSizeHint 148px，4 列栅格
        # 在 1024 窗口的左栏里会超出 127px。
        limit_input_widths(self, min_width=SIZES_PX['ctrlMinW'])
    
    # -- 布局重构：响应式与标签统一 --------------------------------------
    def _responsive_splits(self):
        """左配置 / 右结果两栏按可用宽度分配。"""
        return [(self._splitter, dict(weights=[1, 2], mins=[545, 420]))]

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_responsive_split()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_split()
        sync_form_label_width(self)

    # ---------- 阵列配置 ----------
    
    def _create_array_config(self, parent_layout):
        group = QGroupBox('阵列配置')
        layout = QGridLayout(group)
        layout.setHorizontalSpacing(SPACING_PX['sp4'])
        layout.setVerticalSpacing(SPACING_PX['sp4'])
        
        # ---- 第0行: 阵列类型 ----
        layout.addWidget(QLabel('阵列类型:'), 0, 0)
        self.combo_array_type = QComboBox()
        self.combo_array_type.addItems(['均匀线阵 (ULA)', '均匀圆阵 (UCA)', 'L型阵列', '矩形面阵', '自定义坐标'])
        self.combo_array_type.setCurrentIndex(1)  # 默认UCA，支持二维DOA估计
        self.combo_array_type.currentIndexChanged.connect(self.on_array_type_changed)
        layout.addWidget(self.combo_array_type, 0, 1)
        
        # ---- 第1行左侧: 阵元数(动态标签) ----
        self.lbl_element = QLabel('阵元数:')
        layout.addWidget(self.lbl_element, 1, 0)
        
        # 主阵元数 SpinBox (ULA单值 / L型X轴 / 矩形行数)
        self.spin_array_N = QSpinBox()
        self.spin_array_N.setRange(2, 64)
        self.spin_array_N.setValue(8)
        self.spin_array_N.valueChanged.connect(self.on_array_param_changed)
        layout.addWidget(self.spin_array_N, 1, 1)
        
        # L型/矩形第2个阵元数
        self.lbl_element2 = QLabel('')
        self.spin_element2 = QSpinBox()
        self.spin_element2.setRange(2, 32)
        self.spin_element2.setValue(4)
        self.spin_element2.valueChanged.connect(self.on_array_param_changed)
        layout.addWidget(self.lbl_element2, 1, 2)
        layout.addWidget(self.spin_element2, 1, 3)
        self.lbl_element2.hide()
        self.spin_element2.hide()
        
        # ---- 第2行左侧: 间距(动态标签) ----
        self.lbl_spacing = QLabel('间距(m):')
        layout.addWidget(self.lbl_spacing, 2, 0)
        self.spin_array_d = QDoubleSpinBox()
        self.spin_array_d.setRange(0.001, 10.0)
        self.spin_array_d.setDecimals(4)
        self.spin_array_d.setValue(0.0625)
        self.spin_array_d.setSingleStep(0.01)
        self.spin_array_d.valueChanged.connect(self.on_array_param_changed)
        layout.addWidget(self.spin_array_d, 2, 1)
        
        # 第2行右侧: 间距2(用于矩形的列间距)
        self.lbl_d2 = QLabel('')
        self.spin_d2 = QDoubleSpinBox()
        self.spin_d2.setRange(0.001, 10.0)
        self.spin_d2.setDecimals(4)
        self.spin_d2.setValue(0.0625)
        self.spin_d2.setSingleStep(0.01)
        self.spin_d2.valueChanged.connect(self.on_array_param_changed)
        layout.addWidget(self.lbl_d2, 2, 2)
        layout.addWidget(self.spin_d2, 2, 3)
        self.lbl_d2.hide()
        self.spin_d2.hide()
        
        # ---- 第3行左侧: 圆阵半径 ----
        self.lbl_radius = QLabel('半径(m):')
        self.spin_radius = QDoubleSpinBox()
        self.spin_radius.setRange(0.001, 10.0)
        self.spin_radius.setDecimals(4)
        self.spin_radius.setValue(0.15)
        self.spin_radius.setSingleStep(0.01)
        self.spin_radius.valueChanged.connect(self.on_array_param_changed)
        layout.addWidget(self.lbl_radius, 3, 0)
        layout.addWidget(self.spin_radius, 3, 1)
        self.lbl_radius.hide()
        self.spin_radius.hide()
        
        # 波长派生量移到「信号参数」组，紧跟载波频率（评审 P1-3）
        
        # ---- 第4行: 自定义坐标按钮 ----
        self.btn_edit_coords = QPushButton('编辑坐标')
        set_button_icon(self.btn_edit_coords, 'edit')
        self.btn_edit_coords.clicked.connect(self.edit_custom_coords)
        layout.addWidget(self.btn_edit_coords, 4, 0, 1, 2)
        self.btn_edit_coords.hide()
        
        self._align_form_labels(group)
        parent_layout.addWidget(group)
    
    @staticmethod
    def _align_form_labels(group):
        """表单标签右对齐 + 统一列宽（评审 P0#2：标签与控件基线不齐）。"""
        from PyQt5.QtWidgets import QGridLayout
        layout = group.layout()
        if not isinstance(layout, QGridLayout):
            return
        for row in range(layout.rowCount()):
            item = layout.itemAtPosition(row, 0)
            widget = item.widget() if item is not None else None
            if widget is not None and widget.__class__.__name__ == 'QLabel':
                widget.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def _create_signal_config(self, parent_layout):
        group = QGroupBox('信号参数')
        layout = QGridLayout(group)
        # 布局重构：原先标签列无宽度约束，组框被压缩时标签与控件重叠
        # （截图实证：「载波频率:」被 ComboBox 压住、「默认SNR (dB):」被 SpinBox 压住）。
        # 间距统一 8px；标签列宽由 sync_form_label_width 按可见标签实测宽度确定。
        layout.setHorizontalSpacing(SPACING_PX['sp4'])
        layout.setVerticalSpacing(SPACING_PX['sp4'])
        
        # 布局重构 v3：参数控件不再拉满整行（控件最大宽 150），四个参数收紧成
        # 两行两列；目标信号表紧接参数之后、占满整栏宽度，5 个字段全部可见。
        layout.setColumnStretch(4, 1)

        layout.addWidget(QLabel('载波频率:'), 0, 0)
        self.combo_fc = QComboBox()
        self.combo_fc.addItems(['2.4 GHz', '1.0 GHz', '5.8 GHz', '10 GHz', '自定义'])
        self.combo_fc.setCurrentIndex(0)
        self.combo_fc.setMaximumWidth(150)
        self.combo_fc.currentIndexChanged.connect(self.on_fc_changed)
        layout.addWidget(self.combo_fc, 0, 1)

        # 波长派生量：与输入量（载波频率）同组同行，避免游离在卡片右下角
        layout.addWidget(form_label('波长 λ:'), 0, 2)
        self.lbl_wavelength = QLabel('0.1250 m')
        set_text_tone(self.lbl_wavelength, 'primary')
        self.lbl_wavelength.setToolTip('由载波频率推导：λ = c / f')
        layout.addWidget(self.lbl_wavelength, 0, 3)

        layout.addWidget(QLabel('默认SNR (dB):'), 1, 0)
        self.spin_snr = QDoubleSpinBox()
        self.spin_snr.setRange(-30, 60)
        self.spin_snr.setValue(20)
        self.spin_snr.setDecimals(1)
        self.spin_snr.setMaximumWidth(110)
        self.spin_snr.setToolTip('修改后同步到目标信号表的 SNR 列')
        self.spin_snr.valueChanged.connect(self._on_default_snr_changed)
        layout.addWidget(self.spin_snr, 1, 1)

        layout.addWidget(QLabel('快拍数:'), 1, 2)
        self.spin_snapshots = QSpinBox()
        self.spin_snapshots.setRange(10, 100000)
        self.spin_snapshots.setValue(1000)
        self.spin_snapshots.setSingleStep(100)
        self.spin_snapshots.setMaximumWidth(110)
        layout.addWidget(self.spin_snapshots, 1, 3)

        self.edit_fc_custom = QLineEdit('2400000000')
        self.edit_fc_custom.setPlaceholderText('单位: Hz')
        self.edit_fc_custom.setMaximumWidth(150)
        self.edit_fc_custom.textChanged.connect(self.update_wavelength)
        self.edit_fc_custom.hide()
        layout.addWidget(self.edit_fc_custom, 2, 1)

        # 目标信号：标题与增删按钮同一行（省一行高度），表格紧接其后整宽铺开。
        target_head = QHBoxLayout()
        target_head.setContentsMargins(0, 0, 0, 0)
        target_head.addWidget(QLabel('目标信号:'))
        target_head.addStretch()
        self.btn_add_target = QPushButton('新增目标')
        set_button_icon(self.btn_add_target, 'add')
        self.btn_add_target.clicked.connect(self._add_target_row)
        target_head.addWidget(self.btn_add_target)
        self.btn_remove_target = QPushButton('删除目标')
        set_variant(self.btn_remove_target, 'danger')
        set_button_icon(self.btn_remove_target, 'delete')
        self.btn_remove_target.clicked.connect(self._remove_target_row)
        target_head.addWidget(self.btn_remove_target)
        layout.addLayout(target_head, 2, 0, 1, 4)

        self.target_table = QTableWidget()
        self.target_table.setColumnCount(5)
        self.target_table.setHorizontalHeaderLabels(['方位°', '俯仰°', '频率kHz', '幅度', 'SNR'])
        # 5 列全部可见：等分 stretch（原先按内容定宽把末两列推出视口）。
        target_header = self.target_table.horizontalHeader()
        target_header.setSectionResizeMode(QHeaderView.Stretch)
        target_header.setMinimumSectionSize(56)
        self.target_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        set_table_height(self.target_table, visible_rows=5)
        self.target_table.itemChanged.connect(self._on_target_cell_changed)
        layout.addWidget(self.target_table, 3, 0, 1, 4)
        self._sync_target_rows(1)

        nonideal_group = QGroupBox('非理想因素')
        nonideal_layout = QGridLayout(nonideal_group)
        # 布局重构：原先该组作为外层 grid 的第 5 行（addWidget(group, 5, 0, 1, 4)），
        # 外层被压缩时这一行行高塌到 ≈10px，4 行标签 + 4 个 SpinBox + 4 个单位标签
        # 竖向互压，单位列糊成一片（宽屏 wide_02 同样存在）。
        # 修法：组内间距统一 8px，并给组框设最小高度（表头 + 4 行控件）。
        nonideal_layout.setHorizontalSpacing(SPACING_PX['sp4'])
        nonideal_layout.setVerticalSpacing(SPACING_PX['sp4'])

        self.chk_phase_error = QCheckBox('阵元相位误差')
        self.spin_phase_error = QDoubleSpinBox()
        self.spin_phase_error.setRange(0, 180)
        self.spin_phase_error.setValue(3)
        self.spin_phase_error.setDecimals(1)
        nonideal_layout.addWidget(self.chk_phase_error, 0, 0)
        nonideal_layout.addWidget(self.spin_phase_error, 0, 1)
        nonideal_layout.addWidget(QLabel('deg RMS'), 0, 2)

        self.chk_amp_error = QCheckBox('阵元幅度误差')
        self.spin_amp_error = QDoubleSpinBox()
        self.spin_amp_error.setRange(0, 20)
        self.spin_amp_error.setValue(0.5)
        self.spin_amp_error.setDecimals(2)
        nonideal_layout.addWidget(self.chk_amp_error, 1, 0)
        nonideal_layout.addWidget(self.spin_amp_error, 1, 1)
        nonideal_layout.addWidget(QLabel('dB RMS'), 1, 2)

        self.chk_pos_error = QCheckBox('阵元位置误差')
        self.spin_pos_error = QDoubleSpinBox()
        self.spin_pos_error.setRange(0, 100)
        self.spin_pos_error.setValue(1)
        self.spin_pos_error.setDecimals(2)
        nonideal_layout.addWidget(self.chk_pos_error, 2, 0)
        nonideal_layout.addWidget(self.spin_pos_error, 2, 1)
        nonideal_layout.addWidget(QLabel('mm RMS'), 2, 2)

        self.chk_freq_offset = QCheckBox('频率偏差')
        self.spin_freq_offset = QDoubleSpinBox()
        self.spin_freq_offset.setRange(0, 1000000)
        self.spin_freq_offset.setValue(100)
        self.spin_freq_offset.setDecimals(1)
        nonideal_layout.addWidget(self.chk_freq_offset, 3, 0)
        nonideal_layout.addWidget(self.spin_freq_offset, 3, 1)
        nonideal_layout.addWidget(QLabel('Hz RMS'), 3, 2)

        # 组内 4 行 × (控件高 28 + 间距 8) + 组框内距 32 → 最小高 ≈ 176
        nonideal_group.setMinimumHeight(
            SIZES_PX['tableHdrH'] + 4 * (SIZES_PX['hSm'] + SPACING_PX['sp4'])
            + 2 * SPACING_PX['sp5'])
        layout.addWidget(nonideal_group, 6, 0, 1, 4)
        
        self._align_form_labels(group)
        parent_layout.addWidget(group)
    
    def _sync_target_rows(self, count):
        """Resize target table while preserving existing values."""
        if not hasattr(self, 'target_table'):
            return
        count = max(1, min(10, int(count)))
        self.target_table.blockSignals(True)
        old_count = self.target_table.rowCount()
        self.target_table.setRowCount(count)
        for row in range(old_count, count):
            self._set_target_row_defaults(row)
        self.target_table.blockSignals(False)
        if hasattr(self, 'spin_n_sources') and self.spin_n_sources.value() != count:
            self.spin_n_sources.blockSignals(True)
            self.spin_n_sources.setValue(count)
            self.spin_n_sources.blockSignals(False)
        if hasattr(self, 'array_figure'):
            self._plot_array_layout()

    def _add_target_row(self):
        self._sync_target_rows(self.target_table.rowCount() + 1)

    def _remove_target_row(self):
        row_count = self.target_table.rowCount()
        if row_count <= 1:
            QMessageBox.information(self, '提示', '至少保留一个目标信号。')
            return
        selected_rows = sorted({item.row() for item in self.target_table.selectedItems()}, reverse=True)
        if not selected_rows:
            selected_rows = [row_count - 1]
        self.target_table.blockSignals(True)
        for row in selected_rows:
            if self.target_table.rowCount() > 1:
                self.target_table.removeRow(row)
        count = self.target_table.rowCount()
        self.target_table.blockSignals(False)
        if self.spin_n_sources.value() != count:
            self.spin_n_sources.blockSignals(True)
            self.spin_n_sources.setValue(count)
            self.spin_n_sources.blockSignals(False)
        if hasattr(self, 'array_figure'):
            self._plot_array_layout()

    def _set_target_row_defaults(self, row):
        defaults = [
            30 + row * 15,
            0,
            100 * (row + 1),
            1.0,
            self.spin_snr.value() if hasattr(self, 'spin_snr') else 20,
        ]
        for col, value in enumerate(defaults):
            item = QTableWidgetItem(f'{value:g}')
            item.setTextAlignment(Qt.AlignCenter)
            self.target_table.setItem(row, col, item)

    def _on_target_cell_changed(self, item):
        if item is not None and item.row() == 0 and item.column() in (0, 1) and hasattr(self, 'array_figure'):
            self._plot_array_layout()

    def get_targets(self):
        """Read target table rows as signal dictionaries."""
        targets = []
        for row in range(self.target_table.rowCount()):
            values = []
            for col in range(self.target_table.columnCount()):
                item = self.target_table.item(row, col)
                text = item.text().strip() if item is not None else ''
                try:
                    values.append(float(text))
                except ValueError:
                    raise ValueError(f'目标 {row + 1} 的参数格式无效')
            targets.append({
                'theta': values[0],
                'phi': values[1],
                'freq': values[2] * 1000.0,
                'amp': values[3],
                'snr': values[4],
            })
        if not targets:
            raise ValueError('至少需要配置一个目标信号')
        return targets

    def get_imperfections(self):
        """Read enabled non-ideal array and oscillator settings."""
        return {
            'phase_enabled': self.chk_phase_error.isChecked(),
            'phase_std_deg': self.spin_phase_error.value(),
            'amp_enabled': self.chk_amp_error.isChecked(),
            'amp_std_db': self.spin_amp_error.value(),
            'pos_enabled': self.chk_pos_error.isChecked(),
            'pos_std': self.spin_pos_error.value() / 1000.0,
            'freq_enabled': self.chk_freq_offset.isChecked(),
            'freq_offset_std': self.spin_freq_offset.value(),
        }

    def get_primary_target(self):
        targets = self.get_targets()
        return targets[0]
    
    def _create_algorithm_config(self, parent_layout):
        group = QGroupBox('算法选择')
        layout = QGridLayout()
        layout.setContentsMargins(
            SPACING_PX['sp2'], SPACING_PX['sp2'],
            SPACING_PX['sp2'], SPACING_PX['sp2'],
        )
        layout.setHorizontalSpacing(SPACING_PX['sp2'])
        layout.setVerticalSpacing(SPACING_PX['sp2'])
        group.setLayout(layout)
        
        self.combo_algorithm = QComboBox()
        self.combo_algorithm.addItems([
            'Bartlett (传统相关法)',
            'MUSIC (多信号分类)',
            'ESPRIT (旋转不变子空间)',
        ])
        self.combo_algorithm.setCurrentIndex(1)
        self.combo_algorithm.currentIndexChanged.connect(self._on_algorithm_changed)  # IF-02
        layout.addWidget(self.combo_algorithm, 0, 0, 1, 2)
        
        self.chk_2d = QCheckBox('二维估计(同时估计方位+俯仰)')
        self.chk_2d.setChecked(True)
        layout.addWidget(self.chk_2d, 0, 2, 1, 2)
        
        layout.addWidget(QLabel('信号源数:'), 1, 0)
        self.spin_n_sources = QSpinBox()
        self.spin_n_sources.setRange(1, 10)
        self.spin_n_sources.setValue(1)
        self.spin_n_sources.valueChanged.connect(self._sync_target_rows)
        layout.addWidget(self.spin_n_sources, 1, 1)
        
        layout.addWidget(form_label('扫描步长°:'), 1, 2)
        self.spin_scan_step = QDoubleSpinBox()
        self.spin_scan_step.setRange(0.01, 5.0)
        self.spin_scan_step.setValue(0.5)
        self.spin_scan_step.setDecimals(2)
        layout.addWidget(self.spin_scan_step, 1, 3)
        
        self._align_form_labels(group)
        parent_layout.addWidget(group)
    
    # ---------- 结果面板 ----------
    
    def _create_results_panel(self, parent_layout):
        # 结果Tabs
        self.result_tabs = QTabWidget()
        
        # Tab1: 阵列布局（默认显示）
        array_tab = QWidget()
        array_layout = QVBoxLayout(array_tab)
        
        self.array_figure = Figure(figsize=(6, 4), dpi=120, facecolor='white')
        self.array_canvas = FigureCanvas(self.array_figure)
        self.array_toolbar = make_chart_toolbar(self.array_canvas, self)
        array_layout.addWidget(self.array_toolbar)
        array_layout.addWidget(self.array_canvas, 1)
        
        self.result_tabs.addTab(array_tab, '阵列布局 (3D)')
        
        # Tab2: 空间谱
        spectrum_tab = QWidget()
        spectrum_layout = QVBoxLayout(spectrum_tab)
        
        self.spectrum_figure = Figure(figsize=(6, 4), dpi=120, facecolor='white')
        self.spectrum_canvas = FigureCanvas(self.spectrum_figure)
        self.spectrum_toolbar = make_chart_toolbar(self.spectrum_canvas, self)
        spectrum_layout.addWidget(self.spectrum_toolbar)
        spectrum_layout.addWidget(self.spectrum_canvas, 1)
        
        self.result_tabs.addTab(spectrum_tab, '空间谱')

        # IF-02: ESPRIT 估计页（仅 ESPRIT 算法时显示）
        esprit_tab = QWidget()
        esprit_layout = QVBoxLayout(esprit_tab)
        self.esprit_canvas = MatplotlibCanvas(esprit_tab)
        esprit_layout.addWidget(self.esprit_canvas)
        self.result_tabs.addTab(esprit_tab, 'ESPRIT 估计')
        self._esprit_tab_index = self.result_tabs.indexOf(esprit_tab)
        
        # Tab3: 蒙特卡洛结果
        mc_tab = QWidget()
        mc_layout = QVBoxLayout(mc_tab)
        
        self.mc_figure = Figure(figsize=(6, 4), dpi=120, facecolor='white')
        self.mc_canvas = FigureCanvas(self.mc_figure)
        self.mc_toolbar = make_chart_toolbar(self.mc_canvas, self)
        mc_layout.addWidget(self.mc_toolbar)
        mc_layout.addWidget(self.mc_canvas, 1)
        
        self.result_tabs.addTab(mc_tab, '蒙特卡洛分析')
        
        parent_layout.addWidget(self.result_tabs, 1)
        
        # 统计信息
        self.txt_stats = QTextEdit()
        self.txt_stats.setMaximumHeight(150)
        self.txt_stats.setReadOnly(True)
        self.txt_stats.setFont(make_font('fs12', mono=True))
        self.txt_stats.setText('配置阵列和信号参数后，点击"开始仿真"运行。')
        parent_layout.addWidget(self.txt_stats)
    
    # ---------- 事件处理 ----------
    
    def on_fc_changed(self, idx):
        self.edit_fc_custom.setVisible(idx == self.combo_fc.count() - 1)
        self.update_wavelength()

    def get_fc(self):
        idx = self.combo_fc.currentIndex()
        if idx == 0:
            return 2.4e9
        elif idx == 1:
            return 1.0e9
        elif idx == 2:
            return 5.8e9
        elif idx == 3:
            return 10e9
        else:
            text = self.edit_fc_custom.text().strip().replace(',', '')
            try:
                fc = float(text)
            except ValueError:
                raise ValueError('自定义载波频率必须是数值（单位 Hz）')
            if not np.isfinite(fc) or fc <= 0:
                raise ValueError('自定义载波频率必须是大于 0 的有限数值（单位 Hz）')
            return fc

    def update_wavelength(self):
        try:
            fc = self.get_fc()
        except ValueError:
            self.lbl_wavelength.setText('—')
            return
        lambda_ = C / fc
        self.lbl_wavelength.setText(f'{lambda_:.4f} m')

    def _on_default_snr_changed(self, value):
        """IF-01: 默认 SNR 仅作用于选中行；无选中时弹确认。"""
        if not hasattr(self, 'target_table'):
            return
        selected_rows = set()
        for idx in self.target_table.selectionModel().selectedRows():
            selected_rows.add(idx.row())
        n_rows = self.target_table.rowCount()
        if selected_rows:
            # 仅更新选中行
            rows_to_update = sorted(selected_rows)
        else:
            # 无选中：弹确认
            from PyQt5.QtWidgets import QMessageBox
            reply = QMessageBox.question(
                self,
                '应用默认 SNR',
                f'当前无选中行。是否将默认 SNR {value:g} 应用到全部 {n_rows} 行？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
            rows_to_update = list(range(n_rows))
        self.target_table.blockSignals(True)
        for row in rows_to_update:
            item = QTableWidgetItem(f'{value:g}')
            item.setTextAlignment(Qt.AlignCenter)
            self.target_table.setItem(row, 4, item)
        self.target_table.blockSignals(False)
    
    def _on_algorithm_changed(self, idx):
        """IF-02: 选 ESPRIT 时隐藏空间谱页，显示 ESPRIT 估计页。"""
        is_esprit = (idx == 2)
        spectrum_idx = 1
        if not hasattr(self, 'result_tabs'):
            return
        try:
            if is_esprit:
                self.result_tabs.setTabVisible(spectrum_idx, False)
                self.result_tabs.setTabVisible(self._esprit_tab_index, True)
            else:
                self.result_tabs.setTabVisible(spectrum_idx, True)
                self.result_tabs.setTabVisible(self._esprit_tab_index, False)
        except AttributeError:
            pass  # Qt < 5.15 不支持 setTabVisible

    def on_array_type_changed(self, idx):
        """阵列类型切换时显示/隐藏对应参数"""
        # 先全部隐藏
        for w in [self.lbl_element, self.spin_array_N,
                  self.lbl_element2, self.spin_element2,
                  self.lbl_spacing, self.spin_array_d,
                  self.spin_d2, self.lbl_d2,
                  self.lbl_radius, self.spin_radius,
                  self.btn_edit_coords]:
            w.hide()
        
        if idx == 0:  # ULA — 阵元数, 间距
            self.lbl_element.setText('阵元数:')
            self.lbl_element.show()
            self.spin_array_N.show()
            self.spin_array_d.show()
            
        elif idx == 1:  # UCA — 阵元数, 半径
            self.lbl_element.setText('阵元数:')
            self.lbl_element.show()
            self.spin_array_N.show()
            self.lbl_radius.show()
            self.spin_radius.show()
            
        elif idx == 2:  # L型阵列 — X轴阵元, Y轴阵元, 间距
            self.lbl_element.setText('X轴阵元:')
            self.lbl_element.show()
            self.spin_array_N.show()
            self.lbl_element2.setText('Y轴阵元:')
            self.lbl_element2.show()
            self.spin_element2.show()
            self.spin_array_d.show()
            
        elif idx == 3:  # 矩形面阵 — 行数, 列数, 行间距, 列间距
            self.lbl_element.setText('行数:')
            self.lbl_element.show()
            self.spin_array_N.show()
            self.lbl_element2.setText('列数:')
            self.lbl_element2.show()
            self.spin_element2.show()
            self.lbl_spacing.setText('行间距:')
            self.lbl_spacing.show()
            self.spin_array_d.show()
            self.lbl_d2.setText('列间距:')
            self.lbl_d2.show()
            self.spin_d2.show()
            
        elif idx == 4:  # 自定义坐标
            self.btn_edit_coords.show()
        
        self.update_wavelength()
        self._load_default_array()
    
    def on_array_param_changed(self):
        self._load_default_array()
    
    def _on_source_angle_changed(self):
        """角度变化时实时更新3D布局图中的来波方向箭头"""
        self._plot_array_layout()
    
    def get_array_positions(self):
        """根据当前配置获取阵列坐标"""
        idx = self.combo_array_type.currentIndex()
        N = self.spin_array_N.value()
        d = self.spin_array_d.value()
        
        if idx == 0:  # ULA
            return create_ula(N, d)
        elif idx == 1:  # UCA
            radius = self.spin_radius.value()
            return create_uca(N, radius)
        elif idx == 2:  # L阵: X轴阵元=N, Y轴阵元=spin_element2
            Ny = self.spin_element2.value()
            return create_l_array(N, Ny, d)
        elif idx == 3:  # 矩形面阵: 行数=N, 列数=spin_element2, 行间距=d, 列间距=spin_d2
            cols = self.spin_element2.value()
            dx = d
            dy = self.spin_d2.value()
            return create_rect_array(N, cols, dx, dy)
        else:
            # 自定义坐标：使用用户编辑的坐标
            if self._custom_coords is not None and len(self._custom_coords) > 0:
                return np.array(self._custom_coords, dtype=float)
            return create_ula(4, C / 2.4e9 / 2)
    
    def _load_default_array(self):
        """加载默认阵列并更新阵列布局图"""
        self.array_pos = self.get_array_positions()
        self._plot_array_layout()
    
    def edit_custom_coords(self):
        """打开自定义坐标编辑对话框"""
        from PyQt5.QtWidgets import QDialog, QTableWidget

        dialog = QDialog(self)
        dialog.setWindowTitle('自定义阵元坐标编辑')
        dialog.setMinimumSize(500, 400)
        dlg_layout = QVBoxLayout(dialog)
        
        # 提示信息
        info_label = QLabel(
            '坐标系说明：右手系 XYZ，X轴为阵面法线方向，Y轴向右，Z轴向上。\n'
            '阵元安装在 Y-Z 平面（X=0），输入 Y 和 Z 坐标即可。'
        )
        set_text_tone(info_label, '')
        dlg_layout.addWidget(info_label)
        
        # 表格
        self.coords_table = QTableWidget()
        self.coords_table.setColumnCount(2)
        self.coords_table.setHorizontalHeaderLabels(['Y (m)', 'Z (m)'])
        self.coords_table.horizontalHeader().setStretchLastSection(True)
        self.coords_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        dlg_layout.addWidget(self.coords_table, 1)
        
        # 按钮
        btn_layout = QHBoxLayout()
        btn_add = QPushButton('添加行')
        set_button_icon(btn_add, 'add')
        btn_add.clicked.connect(lambda: self._coords_table_add_row())
        btn_layout.addWidget(btn_add)
        
        btn_remove = QPushButton('删除选中')
        set_button_icon(btn_remove, 'delete')
        btn_remove.clicked.connect(lambda: self._coords_table_remove_row())
        btn_layout.addWidget(btn_remove)
        
        btn_layout.addStretch()
        
        btn_import = QPushButton('从CSV导入')
        set_button_icon(btn_import, 'open')
        btn_import.clicked.connect(self._coords_import_csv)
        btn_layout.addWidget(btn_import)
        
        dlg_layout.addLayout(btn_layout)
        
        # 确定/取消
        okcancel = QHBoxLayout()
        okcancel.addStretch()
        btn_ok = QPushButton('确定')
        btn_ok.clicked.connect(lambda: self._coords_table_apply(dialog))
        style_primary_button(btn_ok)
        okcancel.addWidget(btn_ok)
        
        btn_cancel = QPushButton('取消')
        btn_cancel.clicked.connect(dialog.reject)
        okcancel.addWidget(btn_cancel)
        dlg_layout.addLayout(okcancel)
        
        # 加载当前坐标
        if self._custom_coords is not None and len(self._custom_coords) > 0:
            self.coords_table.setRowCount(len(self._custom_coords))
            for i, (y, z) in enumerate(self._custom_coords):
                self.coords_table.setItem(i, 0, QTableWidgetItem(f'{y:.6f}'))
                self.coords_table.setItem(i, 1, QTableWidgetItem(f'{z:.6f}'))
        else:
            # 默认4个阵元L形
            self.coords_table.setRowCount(4)
            default_coords = [[0, 0], [0.0625, 0], [0, 0.0625], [0.125, 0]]
            for i, (y, z) in enumerate(default_coords):
                self.coords_table.setItem(i, 0, QTableWidgetItem(f'{y:.6f}'))
                self.coords_table.setItem(i, 1, QTableWidgetItem(f'{z:.6f}'))
        
        dialog.exec_()
    
    def _coords_table_add_row(self):
        """在自定义坐标表格中添加一行"""
        row = self.coords_table.rowCount()
        self.coords_table.insertRow(row)
        self.coords_table.setItem(row, 0, QTableWidgetItem('0.000000'))
        self.coords_table.setItem(row, 1, QTableWidgetItem('0.000000'))
    
    def _coords_table_remove_row(self):
        """删除选中的行"""
        rows = set()
        for item in self.coords_table.selectedItems():
            rows.add(item.row())
        for row in sorted(rows, reverse=True):
            self.coords_table.removeRow(row)
    
    def _coords_import_csv(self):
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
                self.coords_table.setRowCount(len(data))
                for i, row in enumerate(data):
                    self.coords_table.setItem(i, 0, QTableWidgetItem(f'{row[0]:.6f}'))
                    self.coords_table.setItem(i, 1, QTableWidgetItem(f'{row[1]:.6f}'))
                QMessageBox.information(self, '导入成功', f'已导入 {len(data)} 个阵元坐标')
            else:
                QMessageBox.warning(self, '格式错误', 'CSV文件至少需要2列数据 (Y, Z)')
        except Exception as e:
            handle_ui_exception(self, logger, '导入仿真数据', e)
    
    def _coords_table_apply(self, dialog):
        """应用自定义坐标"""
        rows = self.coords_table.rowCount()
        if rows < 2:
            QMessageBox.warning(self, '错误', '至少需要2个阵元')
            return
        coords = []
        for i in range(rows):
            try:
                y = float(self.coords_table.item(i, 0).text())
                z = float(self.coords_table.item(i, 1).text())
                coords.append([y, z])
            except (ValueError, AttributeError):
                QMessageBox.warning(self, '格式错误', f'第 {i+1} 行坐标格式无效')
                return
        
        self._custom_coords = np.array(coords)
        self.array_pos = np.array(coords)
        self.combo_array_type.setCurrentIndex(4)  # 切换到自定义模式
        self._plot_array_layout()
        dialog.accept()
        
        N = len(coords)
        logger.info(f'自定义坐标已应用: {N} 个阵元')
        self._show_status(f'已加载自定义坐标: {N} 个阵元')
    
    # ---------- 绘图函数 ----------
    
    
    
    
    # ---------- 核心功能 ----------
    






    
    def run_simulation(self):
        """运行单次仿真"""
        if self.combo_array_type.currentIndex() == 4 and self._custom_coords is None:
            QMessageBox.warning(self, '错误', '请先点击「编辑坐标」设置自定义阵元坐标')
            return
        if self.array_pos is None:
            QMessageBox.warning(self, '错误', '请先配置阵列')
            return
        if self._sim_thread is not None:
            QMessageBox.information(self, '提示', '仿真正在运行，请稍候。')
            return

        try:
            fc = self.get_fc()
        except ValueError as e:
            QMessageBox.warning(self, '错误', str(e))
            return

        try:
            fs = 100e6
            T = self.spin_snapshots.value() / fs
            signals = self.get_targets()
            primary_target = signals[0]
            SNR = primary_target.get('snr', self.spin_snr.value())
            N_signals = len(signals)
            do_2d = self.chk_2d.isChecked()
            
            theta_true = primary_target['theta']
            phi_true = primary_target['phi']
            algo_idx = self.combo_algorithm.currentIndex()
            theta_range = (-90, 90)
            theta_step = self.spin_scan_step.value()
            imperfections = self.get_imperfections()

            if do_2d and algo_idx == 2:
                QMessageBox.warning(self, '错误', 'ESPRIT不支持二维估计，请切换到 Bartlett 或 MUSIC。')
                return
            if algo_idx in (1, 2) and N_signals >= len(self.array_pos):
                QMessageBox.warning(self, '错误', 'MUSIC/ESPRIT要求目标数小于阵元数，请减少目标或增加阵元。')
                return
            if not self._validate_scan_load(do_2d, theta_step):
                return

            self._sim_context = {
                'fc': fc,
                'SNR': SNR,
                'snapshots': self.spin_snapshots.value(),
                'array_name': self.combo_array_type.currentText(),
                'array_count': len(self.array_pos),
            }
            params = {
                'array_pos': self.array_pos.copy(),
                'signals': signals,
                'fc': fc,
                'fs': fs,
                'T': T,
                'SNR': SNR,
                'N_signals': N_signals,
                'do_2d': do_2d,
                'algo_idx': algo_idx,
                'theta_range': theta_range,
                'theta_step': theta_step,
                'theta_true': theta_true,
                'phi_true': phi_true,
                'array_spacing': self.spin_array_d.value(),
                'imperfections': imperfections,
            }

            self.btn_run.setEnabled(False)
            self.btn_run.setText('仿真计算中…')
            self.txt_stats.setText(
                f'仿真正在后台运行...\n快拍数: {self.spin_snapshots.value()}\n扫描步长: {theta_step}°'
            )
            self._show_status('仿真正在后台运行...')

            ensure_task_can_start(self, self._sim_task_name)
            self._sim_thread = QThread(self)
            self._sim_worker = SimulationWorker(params)
            self._sim_worker.moveToThread(self._sim_thread)
            self._sim_thread.started.connect(self._sim_worker.run)
            self._sim_worker.finished.connect(self._on_simulation_finished)
            self._sim_worker.failed.connect(self._on_simulation_failed)
            self._sim_worker.cancelled.connect(self._on_simulation_cancelled)
            self._sim_worker.finished.connect(self._sim_thread.quit)
            self._sim_worker.failed.connect(self._sim_thread.quit)
            self._sim_worker.cancelled.connect(self._sim_thread.quit)
            self._sim_worker.finished.connect(self._sim_worker.deleteLater)
            self._sim_worker.failed.connect(self._sim_worker.deleteLater)
            self._sim_worker.cancelled.connect(self._sim_worker.deleteLater)
            self._sim_thread.finished.connect(self._sim_thread.deleteLater)
            self._sim_thread.finished.connect(self._cleanup_simulation_worker)
            self._sim_task_version = register_background_task(
                self,
                self._sim_task_name,
                self._sim_thread,
                self._sim_worker,
                self._sim_worker.cancel,
            )
            self._sim_thread.start()
            
        except Exception as e:
            logger.error(f'仿真失败: {e}')
            handle_ui_exception(self, logger, '执行仿真', e)

    def _validate_scan_load(self, do_2d, theta_step):
        """Prevent accidental huge 2D grids that would exhaust time or memory."""
        if not do_2d:
            return True
        n_theta = int(np.floor(180 / theta_step)) + 1
        grid_points = n_theta * n_theta
        if grid_points <= 1_000_000:
            return True

        recommended_step = np.sqrt((180 * 180) / 1_000_000)
        QMessageBox.warning(
            self,
            '扫描步长过小',
            f'当前二维扫描约 {grid_points:,} 个网格点，计算量过大。\n'
            f'请把扫描步长调到 {recommended_step:.2f}° 或更大，或先关闭二维估计。'
        )
        return False

    def _on_simulation_finished(self, result):
        """Render a simulation result after worker completion."""
        if not task_result_is_current(
            self, self._sim_task_name, self._sim_task_version
        ):
            return
        ctx = self._sim_context or {}
        SNR = ctx.get('SNR', 0)
        fc = ctx.get('fc', 0)
        P = result['P']

        if result.get('do_2d'):
            theta_est = result['theta_est']
            phi_est = result['phi_est']
            theta_ests = result.get('theta_ests') or [theta_est]
            phi_ests = result.get('phi_ests') or [phi_est]
            theta_true = result['theta_true']
            phi_true = result['phi_true']
            targets = result.get('targets') or [{'theta': theta_true, 'phi': phi_true, 'freq': 0, 'snr': SNR}]
            self._plot_spectrum_2d(P, result['thetas'], result['phis'], theta_ests, phi_ests, targets)
            is_esprit = 'ESPRIT' in str(result.get('algo_name', ''))
            stats_text = (
                f"算法: {result['algo_name']}\n"
                f"{self._format_targets_text(targets)}\n"
                f"{self._format_estimates_2d_text(theta_ests, phi_ests, is_esprit=is_esprit)}\n"
                f"{self._format_matched_errors_2d_text(targets, theta_ests, phi_ests)}\n"
                f"阵列: {ctx.get('array_name', '')}\n"
                f"阵元数: {ctx.get('array_count', 0)}\n"
                f"载波频率: {fc/1e9:.2f} GHz\n"
                f"SNR: {SNR:.1f} dB\n"
                f"快拍数: {ctx.get('snapshots', 0)}\n"
                f"{self._signal_quality_text(P, SNR)}"
            )
            self.txt_stats.setText(stats_text)
            self.sim_result = {
                'theta_est': theta_est,
                'phi_est': phi_est,
                'theta_ests': theta_ests,
                'phi_ests': phi_ests,
                'theta_true': theta_true,
                'phi_true': phi_true,
                'algorithm': result['algo_name'],
            }
            self._show_status(f'2D DOA完成: θ={theta_est:.2f}°, φ={phi_est:.2f}°')
        else:
            theta_est = result['theta_est']
            theta_ests = result.get('theta_ests') or [theta_est]
            theta_true = result['theta_true']
            targets = result.get('targets') or [{'theta': theta_true, 'phi': 0, 'freq': 0, 'snr': SNR}]
            self._plot_spectrum(P, result['thetas'], theta_ests, targets)
            is_esprit = 'ESPRIT' in str(result.get('algo_name', ''))
            stats_text = (
                f"算法: {result['algo_name']}\n"
                f"{self._format_targets_text(targets)}\n"
                f"{self._format_estimates_1d_text(theta_ests, is_esprit=is_esprit)}\n"
                f"{self._format_matched_errors_1d_text(targets, theta_ests)}\n"
                f"阵列: {ctx.get('array_name', '')}\n"
                f"阵元数: {ctx.get('array_count', 0)}\n"
                f"载波频率: {fc/1e9:.2f} GHz\n"
                f"SNR: {SNR:.1f} dB\n"
                f"快拍数: {ctx.get('snapshots', 0)}\n"
                f"{self._signal_quality_text(P, SNR)}"
            )
            self.txt_stats.setText(stats_text)
            self.sim_result = {
                'theta_est': theta_est,
                'theta_ests': theta_ests,
                'theta_true': theta_true,
                'algorithm': result['algo_name'],
            }
            self._show_status(f'DOA估计完成: {theta_est:.2f}°')

        logger.info(f"仿真完成: 算法={result['algo_name']}")

    def _on_simulation_failed(self, message):
        """Show simulation worker errors on the UI thread."""
        if not task_result_is_current(
            self, self._sim_task_name, self._sim_task_version
        ):
            return
        logger.error(f'仿真失败: {message}')
        QMessageBox.warning(self, '仿真错误', message)

    def _on_simulation_cancelled(self, message):
        if not task_result_is_current(
            self, self._sim_task_name, self._sim_task_version
        ):
            return
        self._show_status(message)
        logger.info(message)

    def _cleanup_simulation_worker(self):
        self.btn_run.setEnabled(True)
        self.btn_run.setText('▶ 开始仿真')
        self._sim_thread = None
        self._sim_worker = None
        self._sim_context = None
    
    def run_monte_carlo(self):
        """运行蒙特卡洛仿真"""
        if self.combo_array_type.currentIndex() == 4 and self._custom_coords is None:
            QMessageBox.warning(self, '错误', '请先点击「编辑坐标」设置自定义阵元坐标')
            return
        if self.array_pos is None:
            QMessageBox.warning(self, '错误', '请先配置阵列')
            return
        if self._mc_thread is not None:
            QMessageBox.information(self, '提示', '蒙特卡洛分析正在运行，请稍候。')
            return

        try:
            fc = self.get_fc()
        except ValueError as e:
            QMessageBox.warning(self, '错误', str(e))
            return

        try:
            fs = 100e6
            T = self.spin_snapshots.value() / fs
            signals = self.get_targets()
            primary_target = signals[0]
            SNR = primary_target.get('snr', self.spin_snr.value())
            N_signals = len(signals)
            do_2d = self.chk_2d.isChecked()
            
            theta_true = primary_target['theta']
            phi_true = primary_target['phi']
            
            algo_idx = self.combo_algorithm.currentIndex()
            if do_2d and algo_idx == 2:
                QMessageBox.warning(self, '错误', 'ESPRIT不支持二维蒙特卡洛估计，请切换到 Bartlett 或 MUSIC。')
                return
            if algo_idx in (1, 2) and N_signals >= len(self.array_pos):
                QMessageBox.warning(self, '错误', 'MUSIC/ESPRIT要求目标数小于阵元数，请减少目标或增加阵元。')
                return

            N_trials = 30 if do_2d else 200
            theta_step = self.spin_scan_step.value()
            mc_step = max(theta_step, 2.0) if do_2d else theta_step
            imperfections = self.get_imperfections()
            self._mc_context = {
                'theta_true': theta_true,
                'phi_true': phi_true,
                'N_trials': N_trials,
                'mc_step': mc_step,
                'array_name': self.combo_array_type.currentText(),
                'array_count': len(self.array_pos),
                'SNR': SNR,
                'snapshots': self.spin_snapshots.value(),
            }
            params = {
                'array_pos': self.array_pos.copy(),
                'signals': signals,
                'fc': fc,
                'fs': fs,
                'T': T,
                'SNR': SNR,
                'N_trials': N_trials,
                'do_2d': do_2d,
                'algo_idx': algo_idx,
                'theta_step': mc_step,
                'phi_true': phi_true,
                'imperfections': imperfections,
            }

            self.btn_mc.setEnabled(False)
            self.btn_mc.setText('蒙特卡洛计算中…')
            self.txt_stats.setText(f'蒙特卡洛分析正在后台运行...\n试验次数: {N_trials}\n扫描步长: {mc_step}°')
            self._show_status('蒙特卡洛分析正在后台运行...')

            ensure_task_can_start(self, self._mc_task_name)
            self._mc_thread = QThread(self)
            self._mc_worker = MonteCarloWorker(params)
            self._mc_worker.moveToThread(self._mc_thread)
            self._mc_thread.started.connect(self._mc_worker.run)
            self._mc_worker.finished.connect(self._on_monte_carlo_finished)
            self._mc_worker.failed.connect(self._on_monte_carlo_failed)
            self._mc_worker.cancelled.connect(self._on_monte_carlo_cancelled)
            self._mc_worker.finished.connect(self._mc_thread.quit)
            self._mc_worker.failed.connect(self._mc_thread.quit)
            self._mc_worker.cancelled.connect(self._mc_thread.quit)
            self._mc_worker.finished.connect(self._mc_worker.deleteLater)
            self._mc_worker.failed.connect(self._mc_worker.deleteLater)
            self._mc_worker.cancelled.connect(self._mc_worker.deleteLater)
            self._mc_thread.finished.connect(self._mc_thread.deleteLater)
            self._mc_thread.finished.connect(self._cleanup_monte_carlo_worker)
            self._mc_task_version = register_background_task(
                self,
                self._mc_task_name,
                self._mc_thread,
                self._mc_worker,
                self._mc_worker.cancel,
            )
            self._mc_thread.start()
                
        except Exception as e:
            logger.error(f'蒙特卡洛仿真失败: {e}')
            handle_ui_exception(self, logger, '执行仿真', e)

    def _on_monte_carlo_finished(self, result):
        """Render Monte Carlo results after worker completion."""
        if not task_result_is_current(
            self, self._mc_task_name, self._mc_task_version
        ):
            return
        ctx = self._mc_context or {}
        theta_true = ctx.get('theta_true', 0)
        phi_true = ctx.get('phi_true', 0)
        N_trials = ctx.get('N_trials', 0)
        mc_step = ctx.get('mc_step', 0)

        if result.get('do_2d'):
            errors_t = result['errors_t']
            errors_p = result['errors_p']
            self.mc_errors = errors_t
            self._plot_mc_results(errors_t, theta_true, errors_phi=errors_p, phi_true=phi_true)
            stats_text = (
                f"算法: {result['algo_name']}\n"
                f"蒙特卡洛试验次数: {N_trials}\n"
                f"扫描步长: {mc_step}°\n"
                f"真实方位角: {theta_true}°\n"
                f"--- 方位角性能 ---\n"
                f"RMSE: {result['rmse_t']:.4f}°  偏差: {result['bias_t']:.4f}°  标准差: {result['std_t']:.4f}°\n"
                f"--- 俯仰角性能 ---\n"
                f"RMSE: {result['rmse_p']:.4f}°\n"
                f"--- 配置 ---\n"
                f"阵列: {ctx.get('array_name', '')}\n"
                f"阵元数: {ctx.get('array_count', 0)}\n"
                f"SNR: {ctx.get('SNR', 0):.1f} dB\n"
                f"快拍数: {ctx.get('snapshots', 0)}\n"
                f"说明: 高SNR或快拍数较大时，RMSE可能稳定为0"
            )
            self.txt_stats.setText(stats_text)
            self._show_status(f"2D蒙特卡洛完成: RMSE_θ={result['rmse_t']:.4f}°, RMSE_φ={result['rmse_p']:.4f}°")
        else:
            errors = result['errors']
            self.mc_errors = errors
            self._plot_mc_results(errors, theta_true)
            stats_text = (
                f"算法: {result['algo_name']}\n"
                f"蒙特卡洛试验次数: {N_trials}\n"
                f"扫描步长: {mc_step}°\n"
                f"真实角度: {theta_true}°\n"
                f"--- 性能指标 ---\n"
                f"RMSE: {result['rmse']:.4f}°\n"
                f"偏差 (Bias): {result['bias']:.4f}°\n"
                f"标准差 (Std): {result['std_dev']:.4f}°\n"
                f"--- 配置 ---\n"
                f"阵列: {ctx.get('array_name', '')}\n"
                f"阵元数: {ctx.get('array_count', 0)}\n"
                f"SNR: {ctx.get('SNR', 0):.1f} dB\n"
                f"快拍数: {ctx.get('snapshots', 0)}\n"
                f"说明: 高SNR或快拍数较大时，RMSE可能稳定为0"
            )
            self.txt_stats.setText(stats_text)
            self._show_status(f"蒙特卡洛评估完成: RMSE={result['rmse']:.4f}°")

        logger.info(f"蒙特卡洛完成: 算法={result['algo_name']}, 次数={N_trials}, 步长={mc_step}°")

    def _on_monte_carlo_failed(self, message):
        """Show Monte Carlo worker errors on the UI thread."""
        if not task_result_is_current(
            self, self._mc_task_name, self._mc_task_version
        ):
            return
        logger.error(f'蒙特卡洛仿真失败: {message}')
        QMessageBox.warning(self, '仿真错误', message)

    def _on_monte_carlo_cancelled(self, message):
        if not task_result_is_current(
            self, self._mc_task_name, self._mc_task_version
        ):
            return
        self._show_status(message)
        logger.info(message)

    def _cleanup_monte_carlo_worker(self):
        self.btn_mc.setEnabled(True)
        self.btn_mc.setText('蒙特卡洛评估')
        self._mc_thread = None
        self._mc_worker = None
        self._mc_context = None
    
    def clear_results(self):
        """清除所有结果"""
        for fig in [self.spectrum_figure, self.array_figure, self.mc_figure]:
            fig.clear()
            fig.canvas.draw()
        
        self.txt_stats.setText('结果已清除。')
        self.sim_result = None
        self.mc_errors = None
        logger.info('用户操作: 清除仿真结果')
        self._show_status('结果已清除')

    def _show_status(self, message):
        """Show a message when the panel is attached to a main window."""
        status_bar = self.statusBar()
        if status_bar is not None:
            status_bar.showMessage(message)
    
    def statusBar(self):
        """获取父窗口的状态栏"""
        parent = self.parent()
        while parent is not None:
            if hasattr(parent, 'statusBar'):
                return parent.statusBar()
            parent = parent.parent()
        return None
