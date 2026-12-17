"""数据绘图 · 散点 / 折线+散点绘制方式回归。"""

from __future__ import annotations

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from radar_tool.app_config import (
    DEFAULT_MARKER_SIZE,
    DRAW_MODE_LINE,
    DRAW_MODE_LINE_MARKER,
    DRAW_MODE_SCATTER,
)
from radar_tool.plotting import plot_values


_APP = None


def _app():
    global _APP
    from radar_tool.run import configure_matplotlib

    configure_matplotlib()
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def _line_axes():
    figure = Figure(figsize=(4.0, 3.0))
    axes = figure.add_subplot(111)
    return figure, axes


def test_plot_values_draw_modes():
    """折线保持默认；散点只画点；折线+散点同时画线与点。"""
    _figure, axes = _line_axes()
    values = [1.0, 3.0, 2.0, 4.0]

    line = plot_values(axes, values, '折线', '#2F6A8C', linestyle='--')[0]
    assert line.get_linestyle() == '--'
    assert line.get_marker() == 'None'
    assert list(line.get_ydata()) == values
    assert list(line.get_xdata()) == [1, 2, 3, 4]

    scatter = plot_values(
        axes, values, '散点', '#C4661F', linestyle='--',
        draw_mode=DRAW_MODE_SCATTER, marker_size=8.5,
    )[0]
    assert scatter.get_linestyle() == 'None'
    assert scatter.get_marker() == 'o'
    assert scatter.get_markersize() == 8.5
    assert list(scatter.get_ydata()) == values

    combined = plot_values(
        axes, values, '折线+散点', '#2E8A6E', linestyle='-.',
        draw_mode=DRAW_MODE_LINE_MARKER, marker_size=4.0,
    )[0]
    assert combined.get_linestyle() == '-.'
    assert combined.get_marker() == 'o'
    assert combined.get_markersize() == 4.0

    # 未指定点大小时由样式档 rcParams 决定，不强行写字面量
    default_size = plot_values(
        axes, values, '默认大小', '#2F6A8C', draw_mode=DRAW_MODE_SCATTER,
    )[0]
    assert default_size.get_marker() == 'o'


def test_plot_values_unknown_draw_mode_falls_back_to_line():
    _figure, axes = _line_axes()
    line = plot_values(
        axes, [1.0, 2.0], '未知', '#2F6A8C',
        linestyle='--', draw_mode='not-a-mode',
    )[0]
    assert line.get_linestyle() == '--'
    assert line.get_marker() == 'None'


def test_visualization_scatter_mode_per_curve(tmp_path):
    """面板：未选中时修改作为新曲线默认值；选中后修改仅作用于选中曲线。"""
    _app()
    from radar_tool.main_window import MainWindow

    window = MainWindow()
    panel = window._tab_panels[0]
    dataset_id = panel._register_loaded_dataset({
        'filepath': str(tmp_path / '散点样本.txt'),
        'label': '散点样本.txt',
        'col_file': '',
        'dataframe': pd.DataFrame({
            'alpha': [1.0, 2.0, 3.0, 4.0],
            'beta': [4.0, 3.0, 2.0, 1.0],
        }),
    })
    panel.set_active_dataset(dataset_id)

    # 默认折线：与既有行为兼容
    panel.list_columns.clearSelection()
    panel.list_columns.item(0).setCheckState(Qt.Checked)
    panel.add_selected_to_plot()
    assert panel.plot_items[0].draw_mode == DRAW_MODE_LINE
    assert panel.plot_items[0].marker_size == DEFAULT_MARKER_SIZE

    # 未选中任何曲线时改控件：只改新曲线默认值，不改已有曲线
    panel.list_plot_items.clearSelection()
    panel.combo_draw_mode.setCurrentIndex(
        panel.combo_draw_mode.findData(DRAW_MODE_SCATTER)
    )
    panel.spin_marker_size.setValue(7.5)
    assert panel.plot_items[0].draw_mode == DRAW_MODE_LINE

    panel.list_columns.item(1).setCheckState(Qt.Checked)
    panel.add_selected_to_plot()
    assert [item.col_name for item in panel.plot_items] == ['alpha', 'beta']
    assert panel.plot_items[1].draw_mode == DRAW_MODE_SCATTER
    assert panel.plot_items[1].marker_size == 7.5

    # 选中第一条曲线：控件回填该曲线设置；修改只作用于选中项
    panel.list_plot_items.setCurrentRow(0)
    assert panel.combo_draw_mode.currentData() == DRAW_MODE_LINE
    assert panel.spin_marker_size.value() == DEFAULT_MARKER_SIZE

    panel.combo_draw_mode.setCurrentIndex(
        panel.combo_draw_mode.findData(DRAW_MODE_LINE_MARKER)
    )
    panel.spin_marker_size.setValue(9.0)
    assert panel.plot_items[0].draw_mode == DRAW_MODE_LINE_MARKER
    assert panel.plot_items[0].marker_size == 9.0
    assert panel.plot_items[1].draw_mode == DRAW_MODE_SCATTER
    assert panel.plot_items[1].marker_size == 7.5
    # 选中态在刷新列表后保留
    assert len(panel.list_plot_items.selectedItems()) == 1
    assert '折线+散点' in panel.list_plot_items.item(0).text()
    assert '散点' in panel.list_plot_items.item(1).text()

    panel.plot_data()
    view = panel._get_current_plot_view()
    lines = view.canvas.axes.lines
    assert len(lines) == 2
    assert lines[0].get_linestyle() == '-'
    assert lines[0].get_marker() == 'o'
    assert lines[0].get_markersize() == 9.0
    assert lines[1].get_linestyle() == 'None'
    assert lines[1].get_marker() == 'o'
    assert lines[1].get_markersize() == 7.5
    assert np.array_equal(lines[1].get_ydata(), [4.0, 3.0, 2.0, 1.0])

    window.close()
