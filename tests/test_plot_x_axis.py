"""数据绘图 · 自定义横坐标（如功率随距离变化）回归。"""

from __future__ import annotations

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pandas as pd
from matplotlib.figure import Figure
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from radar_tool.models import DatasetRecord, PlotDataItem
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


def test_plot_values_uses_custom_x_values():
    _figure, axes = _line_axes()
    line = plot_values(
        axes, [1.0, 4.0, 9.0], '功率', '#2F6A8C',
        x_values=[10.0, 20.0, 30.0],
    )[0]
    assert list(line.get_xdata()) == [10.0, 20.0, 30.0]
    assert list(line.get_ydata()) == [1.0, 4.0, 9.0]

    # 长度不一致按较短一侧对齐，避免错位/异常
    trimmed = plot_values(
        axes, [1.0, 2.0, 3.0], '截断', '#C4661F',
        x_values=[5.0, 6.0],
    )[0]
    assert list(trimmed.get_xdata()) == [5.0, 6.0]
    assert list(trimmed.get_ydata()) == [1.0, 2.0]


def test_plot_data_item_resolves_x_column_from_same_source():
    frame = pd.DataFrame({
        'distance': [10.0, 20.0, 30.0, 40.0],
        'power': [1.0, 4.0, 9.0, 16.0],
    })
    dataset = DatasetRecord(
        dataset_id=1, label='样本.txt', data_filepath='', col_filepath='',
        df=frame, original_df=frame, start=1, end=3,
    )
    datasets = {1: dataset}

    item = PlotDataItem(dataset_id=1, col_name='power', x_col_name='distance')
    assert list(item.get_data(datasets)) == [4.0, 9.0]
    assert list(item.get_x_data(datasets)) == [20.0, 30.0]

    # 默认（空）横坐标列返回 None，由绘图侧使用数据序列
    assert PlotDataItem(dataset_id=1, col_name='power').get_x_data(datasets) is None
    # 横坐标列缺失同样返回 None，可回退到数据序列
    assert PlotDataItem(
        dataset_id=1, col_name='power', x_col_name='不存在'
    ).get_x_data(datasets) is None


def test_visualization_custom_x_axis_per_curve(tmp_path):
    _app()
    from radar_tool.main_window import MainWindow

    window = MainWindow()
    panel = window._tab_panels[0]
    dataset_id = panel._register_loaded_dataset({
        'filepath': str(tmp_path / '功率距离.txt'),
        'label': '功率距离.txt',
        'col_file': '',
        'dataframe': pd.DataFrame({
            'distance': [10.0, 20.0, 30.0, 40.0],
            'power': [1.0, 4.0, 9.0, 16.0],
            'snr': [5.0, 6.0, 7.0, 8.0],
        }),
    })
    panel.set_active_dataset(dataset_id)

    # 下拉首项为「数据序列」，其余是当前版本的数据列
    assert panel.combo_x_column.itemText(0) == '数据序列'
    assert panel.combo_x_column.itemData(0) == ''
    assert panel.combo_x_column.findData('distance') >= 0
    assert panel.combo_x_column.findData('power') >= 0

    # 默认横坐标是数据序列（1..N），轴标题已从「采样点」改为「数据序列」
    panel.list_columns.clearSelection()
    panel.list_columns.item(1).setCheckState(Qt.Checked)  # power
    panel.add_selected_to_plot()
    assert panel.plot_items[0].x_col_name == ''
    panel.plot_data()
    view = panel._get_current_plot_view()
    assert list(view.canvas.axes.lines[0].get_xdata()) == [1.0, 2.0, 3.0, 4.0]
    assert view.canvas.axes.get_xlabel() == '数据序列'

    # 选中曲线后改横坐标：只作用于选中曲线，立即按距离重绘
    panel.list_plot_items.setCurrentRow(0)
    panel.combo_x_column.setCurrentIndex(
        panel.combo_x_column.findData('distance')
    )
    assert panel.plot_items[0].x_col_name == 'distance'
    assert 'X:distance' in panel.list_plot_items.item(0).text()
    panel.plot_data()
    assert list(view.canvas.axes.lines[0].get_xdata()) == [10.0, 20.0, 30.0, 40.0]
    assert list(view.canvas.axes.lines[0].get_ydata()) == [1.0, 4.0, 9.0, 16.0]
    assert view.canvas.axes.get_xlabel() == 'distance'
    # 列表选中态在刷新后保留
    assert len(panel.list_plot_items.selectedItems()) == 1

    # 未选中时改横坐标：作为新曲线默认值，不改已有曲线
    panel.list_plot_items.clearSelection()
    panel.combo_x_column.setCurrentIndex(
        panel.combo_x_column.findData('distance')
    )
    assert panel.plot_items[0].x_col_name == 'distance'
    panel.list_columns.item(2).setCheckState(Qt.Checked)  # snr
    panel.add_selected_to_plot()
    assert [item.col_name for item in panel.plot_items] == ['power', 'snr']
    assert panel.plot_items[1].x_col_name == 'distance'
    panel.plot_data()
    lines = view.canvas.axes.lines
    assert list(lines[1].get_xdata()) == [10.0, 20.0, 30.0, 40.0]
    # 两条曲线共用同一横坐标时，轴标题用列名
    assert view.canvas.axes.get_xlabel() == 'distance'

    # 同一子图混合不同横坐标时，轴标题退回通用的「数据序列」
    panel.list_plot_items.setCurrentRow(1)
    panel.combo_x_column.setCurrentIndex(
        panel.combo_x_column.findData('power')
    )
    assert panel.plot_items[1].x_col_name == 'power'
    panel.plot_data()
    assert list(view.canvas.axes.lines[1].get_xdata()) == [1.0, 4.0, 9.0, 16.0]
    assert view.canvas.axes.get_xlabel() == '数据序列'

    window.close()
