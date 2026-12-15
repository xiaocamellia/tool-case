"""「在图上拖选采样行范围」对话框。

移植自旧项目的 SpanSelector 拖选交互，但不再另开独立 matplotlib 窗口：
曲线、拖选和起止行号在同一个对话框里完成，确定后回填主面板。
"""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.widgets import SpanSelector
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from .app_config import CHART_PALETTE
from .plotting import finish_axis_style, plot_values, style_profile
from .ui_theme import SPACING_PX, TOKENS, make_font


class RangeSelectDialog(QDialog):
    """显示一列曲线，拖动选取闭区间的起止采样行（1 起始）。"""

    def __init__(
        self,
        parent,
        *,
        column_name,
        values,
        data_label='',
        start_row=1,
        end_row=0,
    ):
        super().__init__(parent)
        self.setWindowTitle('在图上拖选行范围')
        self.setMinimumSize(640, 420)

        self._values = np.asarray(values, dtype=float)
        self._row_count = int(len(self._values))
        row_count = self._row_count
        if row_count <= 0:
            raise ValueError('当前版本没有可拖选的数据行。')

        start_row = max(1, min(int(start_row or 1), row_count))
        end_row = int(end_row or row_count)
        end_row = max(start_row, min(end_row, row_count))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            SPACING_PX['sp5'], SPACING_PX['sp4'],
            SPACING_PX['sp5'], SPACING_PX['sp4'],
        )
        layout.setSpacing(SPACING_PX['sp4'])

        title = QLabel(
            f'{data_label or "当前版本"} · {column_name}'
        )
        title.setFont(make_font('fs14', bold=True))
        layout.addWidget(title)

        hint = QLabel(
            '在曲线上按住左键横向拖选，起止行号会自动填入下方；'
            '也可以直接微调行号。行号从 1 开始，包含首尾两行。'
        )
        hint.setObjectName('textMuted')
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.figure = Figure(figsize=(7.2, 3.4), dpi=110, facecolor='white')
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setMinimumHeight(230)
        layout.addWidget(self.canvas, 1)
        from .chart_interaction import install_hover_inspector
        install_hover_inspector(self.canvas)

        self.axis = self.figure.add_subplot(111)
        with style_profile('compact'):
            plot_values(
                self.axis,
                self._values,
                label=str(column_name),
                color=CHART_PALETTE[0],
            )
            finish_axis_style(
                self.axis,
                xlabel='采样行号（从 1 开始）',
                ylabel=str(column_name),
                legend=False,
            )
            self.axis.set_xlim(1, row_count)
            self.figure.tight_layout(pad=0.9)
        self.canvas.draw_idle()

        row = QHBoxLayout()
        row.setSpacing(SPACING_PX['sp4'])
        row.addWidget(QLabel('起始行'))
        self.spin_start = QSpinBox()
        self.spin_start.setRange(1, row_count)
        self.spin_start.setValue(start_row)
        row.addWidget(self.spin_start)
        row.addWidget(QLabel('结束行'))
        self.spin_end = QSpinBox()
        self.spin_end.setRange(1, row_count)
        self.spin_end.setValue(end_row)
        row.addWidget(self.spin_end)
        self.label_rows = QLabel(f'将截取 {end_row - start_row + 1} 行')
        self.label_rows.setObjectName('textMuted')
        row.addWidget(self.label_rows, 1)
        layout.addLayout(row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.button(QDialogButtonBox.Ok).setText('使用该范围')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._selector = SpanSelector(
            self.axis,
            self._on_range_selected,
            'horizontal',
            useblit=True,
            props={
                'facecolor': TOKENS['primary'],
                'alpha': 0.18,
            },
            interactive=False,
        )
        try:
            self._selector.extents = (start_row, end_row)
        except (AttributeError, ValueError):
            # 旧版 matplotlib 没有可写 extents：保持无初始选区即可。
            pass

        self.spin_start.valueChanged.connect(self._on_spin_changed)
        self.spin_end.valueChanged.connect(self._on_spin_changed)
        self._sync_labels()

    # ------------------------------------------------------------------

    @property
    def start_row(self):
        return int(min(self.spin_start.value(), self.spin_end.value()))

    @property
    def end_row(self):
        return int(max(self.spin_start.value(), self.spin_end.value()))

    def _on_range_selected(self, x_min, x_max):
        low = max(1, int(np.ceil(min(x_min, x_max))))
        high = min(self._row_count, int(np.floor(max(x_min, x_max))))
        if high < low:
            return
        for spin, value in ((self.spin_start, low), (self.spin_end, high)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self._sync_labels()
        self.canvas.draw_idle()

    def _on_spin_changed(self, _value=None):
        if self.spin_end.value() < self.spin_start.value():
            sender = self.sender()
            if sender is self.spin_start:
                self.spin_end.blockSignals(True)
                self.spin_end.setValue(self.spin_start.value())
                self.spin_end.blockSignals(False)
            else:
                self.spin_start.blockSignals(True)
                self.spin_start.setValue(self.spin_end.value())
                self.spin_start.blockSignals(False)
        try:
            self._selector.extents = (self.start_row, self.end_row)
        except (AttributeError, ValueError):
            pass
        self._sync_labels()

    def _sync_labels(self):
        count = self.end_row - self.start_row + 1
        self.label_rows.setText(f'将截取 {count} 行')
        self.spin_start.setToolTip(f'1 ~ {self._row_count}')
        self.spin_end.setToolTip(f'1 ~ {self._row_count}')


__all__ = ['RangeSelectDialog']
