"""校验计算面板：多算法校验、多进制输入输出、方案保存与改后重算。"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .checksum_core import (
    ALGORITHMS,
    INPUT_BASES,
    OUTPUT_BASES,
    AlgorithmInfo,
    ChecksumJob,
    ChecksumPreset,
    ChecksumPresetStore,
    ChecksumResult,
    base_label,
    format_output,
    list_algorithms,
    run_checksum,
)
from .errors import ValidationError, safe_exception_message
from .logger import get_logger
from .ui_layout import ResponsiveSplitMixin, bounded_scroll, sync_form_label_width
from .ui_theme import (
    SPACING_PX,
    make_font,
    set_button_icon,
    set_prop,
    set_text_tone,
    style_primary_button,
)

logger = get_logger("checksum_panel")


class ChecksumPanel(QWidget, ResponsiveSplitMixin):
    """校验计算工作台。"""

    preset_changed = pyqtSignal()

    def __init__(self, parent=None, store: Optional[ChecksumPresetStore] = None):
        super().__init__(parent)
        self._store = store or ChecksumPresetStore()
        self._result: Optional[ChecksumResult] = None
        self._loaded_preset_name: str = ""
        self._baseline: Dict[str, object] = {}
        self._init_ui()
        self._refresh_algorithm_combo()
        self._refresh_preset_list()
        self._sync_byte_hint()
        logger.info("校验计算面板已创建")

    # ------------------------------------------------------------------ UI
    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(8)

        heading = QHBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(SPACING_PX['sp4'])
        # 布局重置 v2：页面标题由工作区栏唯一承担（I7），面板里不再重复
        # 大标题——顺带把 640 高窗口的宝贵纵向空间让给内容。副标题保留，
        # 用一行 muted 说明替代原来的"标题 + 副标题"两块。
        subtitle = QLabel("主流校验算法 · 多进制输入输出 · 方案保存与改后重算")
        set_text_tone(subtitle, "muted")
        heading.addWidget(subtitle, 1)
        self.status_badge = QLabel("等待输入")
        self.status_badge.setAlignment(Qt.AlignCenter)
        self.status_badge.setMinimumWidth(120)
        self.status_badge.setObjectName("statusBadge")
        self._set_status("等待输入", "idle")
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
        # 主操作常驻：左栏在 640 高窗口下要滚动，「计算校验」原先在滚动区
        # 底部、看不见。放到页脚固定一行。
        footer_bar = QFrame()
        footer_bar.setObjectName('toolbarCard')
        footer_layout = QHBoxLayout(footer_bar)
        footer_layout.setContentsMargins(SPACING_PX['sp5'], SPACING_PX['sp3'],
                                         SPACING_PX['sp5'], SPACING_PX['sp3'])
        footer_layout.addLayout(self._calc_row)
        root.addWidget(footer_bar)
        sync_form_label_width(self)

    def _responsive_splits(self):
        return [(self._splitter, dict(weights=[1, 2], mins=[360, 420]))]

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_responsive_split()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_split()

    def _create_control_area(self) -> QWidget:
        container = QWidget()
        container.setMinimumWidth(360)
        container.setMaximumWidth(540)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 6, 0)

        algo_box = QGroupBox("算法与宽度")
        algo_box.setProperty('dense', 'true')
        form = QFormLayout(algo_box)
        form.setLabelAlignment(Qt.AlignRight)

        self.algorithm_combo = QComboBox()
        self.algorithm_combo.currentIndexChanged.connect(self._on_algorithm_changed)
        form.addRow("算法:", self.algorithm_combo)

        width_row = QHBoxLayout()
        width_row.setSpacing(SPACING_PX['sp4'])
        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 64)
        self.width_spin.setValue(1)
        self.width_spin.setMaximumWidth(88)
        self.width_spin.setToolTip("校验结果字节数，1~64 自由设置")
        self.width_spin.valueChanged.connect(self._on_width_changed)
        width_row.addWidget(self.width_spin, 0)
        self.width_hint = QLabel("")
        set_text_tone(self.width_hint, "muted")
        self.width_hint.setWordWrap(True)
        width_row.addWidget(self.width_hint, 1)
        form.addRow("校验字节数:", width_row)

        self.endian_combo = QComboBox()
        self.endian_combo.addItem("大端 big", "big")
        self.endian_combo.addItem("小端 little", "little")
        form.addRow("字节序:", self.endian_combo)
        layout.addWidget(algo_box)

        data_box = QGroupBox("数据输入")
        data_box.setProperty('dense', 'true')
        data_form = QFormLayout(data_box)
        data_form.setLabelAlignment(Qt.AlignRight)

        self.input_base_combo = QComboBox()
        for base in INPUT_BASES:
            self.input_base_combo.addItem(base_label(base), base)
        data_form.addRow("输入进制:", self.input_base_combo)

        self.data_edit = QTextEdit()
        self.data_edit.setAcceptRichText(False)
        self.data_edit.setPlaceholderText(
            "示例（支持四种进制与文本，任选一种输入）：\n"
            "十六进制: 01 02 A0 FF 或 0102A0FF\n"
            "十进制: 1 2 160 255\n"
            "八进制: 01 02 0240 0377\n"
            "二进制: 00000001 00000010\n"
            "文本: 直接输入 UTF-8 字符"
        )
        self.data_edit.setMinimumHeight(92)
        self.data_edit.setMaximumHeight(112)
        data_form.addRow("数据:", self.data_edit)

        self.output_base_combo = QComboBox()
        for base in OUTPUT_BASES:
            self.output_base_combo.addItem(base_label(base), base)
        data_form.addRow("输出进制:", self.output_base_combo)
        layout.addWidget(data_box)

        action_box = QGroupBox("方案管理")
        action_box.setProperty('dense', 'true')
        action_layout = QVBoxLayout(action_box)

        # 「计算校验 / 清空数据」是页面主操作（见 _init_ui 的页脚固定行）。
        calc_row = QHBoxLayout()
        calc_row.setContentsMargins(0, 0, 0, 0)
        self.calc_button = QPushButton("计算校验")
        style_primary_button(self.calc_button)
        set_button_icon(self.calc_button, "calc")
        self.calc_button.clicked.connect(self._calculate)
        calc_row.addWidget(self.calc_button)

        self.clear_button = QPushButton("清空数据")
        set_button_icon(self.clear_button, "clear")
        self.clear_button.clicked.connect(self._clear_data)
        calc_row.addWidget(self.clear_button)
        calc_row.addStretch(1)
        self._calc_row = calc_row

        preset_row = QHBoxLayout()
        self.save_button = QPushButton("保存方案")
        set_button_icon(self.save_button, "save")
        self.save_button.clicked.connect(self._save_preset)
        preset_row.addWidget(self.save_button)

        self.load_button = QPushButton("载入方案")
        set_button_icon(self.load_button, "open")
        self.load_button.clicked.connect(self._load_selected_preset)
        preset_row.addWidget(self.load_button)

        self.delete_button = QPushButton("删除方案")
        set_button_icon(self.delete_button, "delete")
        self.delete_button.clicked.connect(self._delete_selected_preset)
        preset_row.addWidget(self.delete_button)
        action_layout.addLayout(preset_row)

        self.preset_list = QListWidget()
        self.preset_list.setMinimumHeight(104)
        self.preset_list.setToolTip("选中方案后可载入或删除；改数据后点「计算校验」即可重算")
        self.preset_list.itemDoubleClicked.connect(lambda _item: self._load_selected_preset())
        action_layout.addWidget(self.preset_list)

        self.preset_name_edit = QLineEdit()
        self.preset_name_edit.setPlaceholderText("方案名称（保存时可改名）")
        action_layout.addWidget(self.preset_name_edit)

        hint = QLabel(
            "流程：填数据 → 选算法/进制/字节数 → 计算 → 保存方案；\n"
            "下次载入后只改一部分数据，再点计算即可重算。"
        )
        set_text_tone(hint, "muted")
        hint.setWordWrap(True)
        action_layout.addWidget(hint)

        layout.addWidget(action_box)
        layout.addStretch(1)
        # 640 高窗口下左栏三组内容必然超出：给这一栏有界滚动（boundedPane），
        # 而不是让 QVBoxLayout 把按钮/列表挤到互相重叠。
        return bounded_scroll(container, min_width=360, max_width=540)

    def _create_result_area(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 0, 0, 0)

        result_box = QGroupBox("计算结果")
        result_layout = QVBoxLayout(result_box)

        self.result_summary = QLabel("尚未计算")
        self.result_summary.setWordWrap(True)
        # 结果摘要不是页面标题（页面标题只在工作区栏出现），改用结果区
        # 语义角色，字阶保持 fs17 加粗不变。
        self.result_summary.setObjectName("resultHeadline")
        result_layout.addWidget(self.result_summary)

        grid = QGridLayout()
        self.output_labels: Dict[str, QLabel] = {}
        row = 0
        for base in OUTPUT_BASES:
            name_label = QLabel(f"{base_label(base)}:")
            set_text_tone(name_label, "muted")
            value_label = QLabel("—")
            value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value_label.setWordWrap(True)
            grid.addWidget(name_label, row, 0, Qt.AlignTop)
            grid.addWidget(value_label, row, 1)
            self.output_labels[base] = value_label
            row += 1
        grid.setColumnStretch(1, 1)
        result_layout.addLayout(grid)

        self.hex_dump_label = QLabel("数据 HEX:")
        set_text_tone(self.hex_dump_label, "muted")
        result_layout.addWidget(self.hex_dump_label)
        self.hex_dump = QTextEdit()
        self.hex_dump.setReadOnly(True)
        self.hex_dump.setMaximumHeight(160)
        # 评审 P1-1：空态时整块 HEX 大面积浅灰留白，默认收起，算完再显示
        self.hex_dump.setVisible(False)
        self.hex_dump_label.setVisible(False)
        result_layout.addWidget(self.hex_dump)

        self.int_label = QLabel("整数值: —")
        self.int_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.int_label.setWordWrap(True)
        result_layout.addWidget(self.int_label)

        layout.addWidget(result_box)

        note_box = QGroupBox("算法说明")
        note_layout = QVBoxLayout(note_box)
        self.algo_desc = QLabel("—")
        self.algo_desc.setWordWrap(True)
        set_text_tone(self.algo_desc, "muted")
        note_layout.addWidget(self.algo_desc)
        layout.addWidget(note_box)
        layout.addStretch(1)
        return container

    # ------------------------------------------------------------- algorithms
    def _refresh_algorithm_combo(self):
        current = self.algorithm_combo.currentData() if self.algorithm_combo.count() else None
        self.algorithm_combo.blockSignals(True)
        self.algorithm_combo.clear()
        last_category = None
        for info in list_algorithms():
            if info.category != last_category:
                if last_category is not None:
                    self.algorithm_combo.insertSeparator(self.algorithm_combo.count())
                last_category = info.category
            self.algorithm_combo.addItem(f"{info.label}", info.key)
        self.algorithm_combo.blockSignals(False)
        if current and current in ALGORITHMS:
            index = self.algorithm_combo.findData(current)
            if index >= 0:
                self.algorithm_combo.setCurrentIndex(index)
        self._on_algorithm_changed()

    def _current_algorithm(self) -> AlgorithmInfo:
        key = self.algorithm_combo.currentData()
        return ALGORITHMS.get(key) or list_algorithms()[0]

    def _on_algorithm_changed(self, *_args):
        info = self._current_algorithm()
        self.algo_desc.setText(
            f'{info.label}：{info.description or "—"}（默认 {info.natural_width} 字节）'
        )
        self.width_spin.setValue(info.natural_width)
        self._sync_byte_hint()

    def _sync_byte_hint(self):
        info = self._current_algorithm()
        nbytes = self.width_spin.value()
        if info.fixed_width and nbytes != info.natural_width:
            self.width_hint.setText(
                f"算法固有 {info.natural_width} 字节，将截断/补零到 {nbytes} 字节"
            )
        elif not info.fixed_width:
            self.width_hint.setText("可变宽：按所选字节数回绕/折叠")
        else:
            self.width_hint.setText(f"固有宽度 {info.natural_width} 字节")

    # ------------------------------------------------------------- calculate
    def _build_job(self) -> ChecksumJob:
        algorithm = self.algorithm_combo.currentData()
        if not algorithm:
            raise ValidationError("请选择校验算法")
        data_text = self.data_edit.toPlainText()
        input_base = self.input_base_combo.currentData()
        output_base = self.output_base_combo.currentData()
        endian = self.endian_combo.currentData() or "big"
        return ChecksumJob(
            algorithm=algorithm,
            input_base=input_base,
            output_base=output_base,
            data_text=data_text,
            checksum_bytes=self.width_spin.value(),
            endian=endian,
        )

    def _calculate(self) -> bool:
        try:
            job = self._build_job()
            result = run_checksum(job)
        except ValidationError as exc:
            self._set_status("输入有误", "error")
            QMessageBox.warning(self, "校验计算", safe_exception_message(exc))
            return False
        except Exception as exc:
            logger.exception("校验计算失败")
            self._set_status("计算失败", "error")
            QMessageBox.critical(self, "校验计算", safe_exception_message(exc))
            return False

        self._result = result
        self._render_result(result)
        self._set_status("计算完成", "success")
        return True

    def _render_result(self, result: ChecksumResult):
        self.result_summary.setText(
            f"{result.algorithm_label} · 输入 {result.size} 字节 · "
            f"校验 {result.checksum_bytes} 字节 · {result.endian} 端"
        )
        for base, label in self.output_labels.items():
            if base == result.output_base:
                label.setText(result.output_text)
                label.setFont(make_font('fs13', bold=True))
            else:
                label.setText(format_output(result.checksum, base))
                label.setFont(make_font('fs13'))
        self.hex_dump.setVisible(True)
        self.hex_dump_label.setVisible(True)
        self.hex_dump.setPlainText(result.hex_data)
        self.int_label.setText(f"整数值: {result.checksum_int} (0x{result.checksum_int:X})")

    def _clear_data(self):
        self.data_edit.clear()
        self._result = None
        self.result_summary.setText("尚未计算")
        self.hex_dump.setVisible(False)
        self.hex_dump_label.setVisible(False)
        for label in self.output_labels.values():
            label.setText("—")
            label.setFont(make_font('fs13'))
        self.hex_dump.clear()
        self.int_label.setText("整数值: —")
        self._set_status("已清空", "idle")

    def _set_status(self, text: str, tone: str):
        self.status_badge.setText(text)
        self.status_badge.setObjectName("statusBadge")
        set_prop(self.status_badge, "tone", tone)

    # ------------------------------------------------------------- presets
    def _refresh_preset_list(self):
        self.preset_list.clear()
        try:
            presets = self._store.load_all()
        except Exception as exc:
            logger.warning("校验方案列表加载失败: %s", safe_exception_message(exc))
            presets = []
        for preset in presets:
            item = QListWidgetItem(
                f"{preset.name}  ·  {ALGORITHMS.get(preset.algorithm).label if preset.algorithm in ALGORITHMS else preset.algorithm}"
            )
            item.setData(Qt.UserRole, preset.name)
            item.setToolTip(
                f"算法: {preset.algorithm}\n"
                f"输入: {base_label(preset.input_base)}\n"
                f"字节数: {preset.checksum_bytes}\n"
                f"数据: {preset.data_text[:120]}"
            )
            self.preset_list.addItem(item)

    def _selected_preset_name(self) -> str:
        item = self.preset_list.currentItem()
        if item is None:
            return ""
        return str(item.data(Qt.UserRole) or item.text().split("·")[0].strip())

    def _apply_preset(self, preset: ChecksumPreset):
        index = self.algorithm_combo.findData(preset.algorithm)
        if index >= 0:
            self.algorithm_combo.setCurrentIndex(index)
        # 算法切换会重置宽度，随后恢复方案宽度
        self.width_spin.setValue(preset.checksum_bytes)
        input_index = self.input_base_combo.findData(preset.input_base)
        if input_index >= 0:
            self.input_base_combo.setCurrentIndex(input_index)
        output_index = self.output_base_combo.findData(preset.output_base)
        if output_index >= 0:
            self.output_base_combo.setCurrentIndex(output_index)
        endian_index = self.endian_combo.findData(preset.endian)
        if endian_index >= 0:
            self.endian_combo.setCurrentIndex(endian_index)
        self.data_edit.setPlainText(preset.data_text)
        self.preset_name_edit.setText(preset.name)
        self._loaded_preset_name = preset.name
        self._capture_baseline()
        self._set_status("已载入方案", "running")

    def _capture_baseline(self):
        self._baseline = self._snapshot_fields()

    def _snapshot_fields(self) -> Dict[str, object]:
        return {
            "algorithm": self.algorithm_combo.currentData(),
            "input_base": self.input_base_combo.currentData(),
            "output_base": self.output_base_combo.currentData(),
            "endian": self.endian_combo.currentData(),
            "checksum_bytes": self.width_spin.value(),
            "data_text": self.data_edit.toPlainText(),
            "name": self.preset_name_edit.text().strip(),
        }

    def has_unsaved_changes(self) -> bool:
        if not self._loaded_preset_name:
            return False
        return self._snapshot_fields() != self._baseline

    def confirm_close(self) -> bool:
        if not self.has_unsaved_changes():
            return True
        reply = QMessageBox.question(
            self,
            "校验方案未保存",
            f"方案「{self._loaded_preset_name}」有修改，是否保存？",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if reply == QMessageBox.Cancel:
            return False
        if reply == QMessageBox.Save:
            return self._save_preset()
        return True

    def _save_preset(self) -> bool:
        name = self.preset_name_edit.text().strip()
        if not name:
            name, ok = QInputDialog.getText(
                self,
                "保存方案",
                "方案名称:",
                text=self._loaded_preset_name or "",
            )
            if not ok or not str(name).strip():
                return False
            name = str(name).strip()

        try:
            job = self._build_job()
            # 先确保当前数据可解析
            run_checksum(job)
        except ValidationError as exc:
            QMessageBox.warning(self, "无法保存", safe_exception_message(exc))
            return False

        preset = ChecksumPreset(
            name=name,
            algorithm=job.algorithm,
            input_base=job.input_base,
            output_base=job.output_base,
            data_text=job.data_text,
            checksum_bytes=job.checksum_bytes,
            endian=job.endian,
            notes="",
            updated_at=datetime.now().isoformat(timespec="seconds"),
        )
        try:
            self._store.upsert(preset)
        except Exception as exc:
            logger.exception("保存校验方案失败")
            QMessageBox.critical(self, "保存失败", safe_exception_message(exc))
            return False

        self.preset_name_edit.setText(name)
        self._loaded_preset_name = name
        self._capture_baseline()
        self._refresh_preset_list()
        self._select_preset(name)
        self.preset_changed.emit()
        self._set_status("方案已保存", "success")
        return True

    def _select_preset(self, name: str):
        for row in range(self.preset_list.count()):
            item = self.preset_list.item(row)
            if str(item.data(Qt.UserRole)) == name:
                self.preset_list.setCurrentItem(item)
                return

    def _load_selected_preset(self):
        name = self._selected_preset_name()
        if not name:
            QMessageBox.information(self, "载入方案", "请先在列表中选择一个方案。")
            return
        try:
            presets = self._store.load_all()
        except Exception as exc:
            QMessageBox.critical(self, "载入失败", safe_exception_message(exc))
            return
        preset = next((item for item in presets if item.name == name), None)
        if preset is None:
            QMessageBox.warning(self, "载入方案", f"未找到方案：{name}")
            return
        self._apply_preset(preset)

    def _delete_selected_preset(self):
        name = self._selected_preset_name()
        if not name:
            QMessageBox.information(self, "删除方案", "请先在列表中选择一个方案。")
            return
        reply = QMessageBox.question(
            self,
            "删除方案",
            f"确认删除方案「{name}」？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            self._store.delete(name)
        except Exception as exc:
            QMessageBox.critical(self, "删除失败", safe_exception_message(exc))
            return
        if self._loaded_preset_name == name:
            self._loaded_preset_name = ""
            self._baseline = {}
        self._refresh_preset_list()
        self.preset_changed.emit()
        self._set_status("方案已删除", "idle")

    # width spin → hint
    def _on_width_changed(self, *_args):
        self._sync_byte_hint()
