"""版本化工作流、拖选对话框与高清导出的面板级回归。"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication


_APP = None


def _app():
    global _APP
    from radar_tool.run import configure_matplotlib

    configure_matplotlib()
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def _write_dataset(directory: Path):
    data_path = directory / '版本样本.txt'
    data_path.write_text(
        '\n'.join(
            f'{row * 1.5:.3f} {row * 2.0:.3f}'
            for row in range(1, 11)
        )
        + '\n',
        encoding='utf-8',
    )
    (directory / '版本样本列名.txt').write_text(
        '距离\n速度\n', encoding='utf-8'
    )
    return data_path


def test_versioned_slice_filter_and_plot(tmp_path):
    _app()
    from radar_tool.main_window import MainWindow
    from radar_tool.visualization_panel import _load_dataset_payload

    window = MainWindow()
    panel = window._tab_panels[0]
    data_path = _write_dataset(tmp_path)
    payload = _load_dataset_payload(str(data_path))
    dataset_id = panel._register_loaded_dataset(payload)
    panel.set_active_dataset(dataset_id)

    store = panel._active_store()
    assert store is not None
    assert [version.version_id for version in store.versions] == ['v000']

    panel.spin_start.setValue(2)
    panel.spin_end.setValue(5)
    panel.slice_current_version()

    assert panel._active_version().version_id == 'v001'
    assert panel._active_version().row_count == 4
    assert panel.tree_versions.topLevelItem(0).childCount() == 1

    panel.list_columns.item(0).setCheckState(Qt.Checked)
    panel.add_selected_to_plot()
    assert panel.plot_items[-1].version_id == 'v001'

    panel.plot_data()
    view = panel._get_current_plot_view()
    assert len(view.canvas.axes.lines) == 1
    # 紧凑档下同一数据源只显示变量名，不重复文件主名
    assert view.canvas.axes.lines[0].get_label() == '距离'

    # 处理后版本写入源目录 image/ 且清单可读
    assert (tmp_path / 'image' / '版本样本_v001.csv').is_file()
    assert (tmp_path / 'image' / '版本样本_versions.json').is_file()

    # 回到父版本（撤销）
    panel.go_parent_version()
    assert panel._active_version().version_id == 'v000'
    window.close()


def test_large_version_slice_runs_in_background(tmp_path, monkeypatch):
    """大数据版本截取在后台线程写盘，UI 不阻塞、完成后自动切到新版本。"""
    from radar_tool import viz_version_tasks

    _app()
    # 测试数据很小，调低阈值强制走后台路径
    monkeypatch.setattr(viz_version_tasks, 'VERSION_ASYNC_CELLS', 1)
    from radar_tool.main_window import MainWindow
    from radar_tool.visualization_panel import _load_dataset_payload

    window = MainWindow()
    panel = window._tab_panels[0]
    payload = _load_dataset_payload(str(_write_dataset(tmp_path)))
    panel.set_active_dataset(panel._register_loaded_dataset(payload))

    panel.spin_start.setValue(2)
    panel.spin_end.setValue(5)
    panel.slice_current_version()

    # 后台路径立即返回，版本尚未切换，控件进入忙碌态
    assert panel._version_busy is True
    assert panel._active_version().version_id == 'v000'

    assert window.task_registry.wait_for_tasks(window, timeout_ms=10000)
    window.task_registry.wait_for_tasks(
        window, timeout_ms=1000
    )
    _app().processEvents()

    assert panel._version_busy is False
    assert panel._active_version().version_id == 'v001'
    assert panel._active_version().row_count == 4
    assert (tmp_path / 'image' / '版本样本_v001.csv').is_file()
    window.close()


def test_export_worker_writes_png_and_pdf(tmp_path):
    _app()
    from radar_tool.plotting import MatplotlibCanvas
    from radar_tool.visualization_panel import FigureExportWorker

    canvas = MatplotlibCanvas()
    canvas.axes.plot([1, 2, 3], [2, 1, 3])
    canvas.draw()
    paths = [str(tmp_path / 'figure.png'), str(tmp_path / 'figure.pdf')]
    worker = FigureExportWorker(
        canvas.figure, paths, dpi=120, profile='compact'
    )
    done = []
    worker.succeeded.connect(done.append)
    worker.run()

    assert done == [paths[-1]]
    for path in paths:
        assert Path(path).is_file()
        assert Path(path).stat().st_size > 0
    assert Path(paths[0]).read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
    assert Path(paths[1]).read_bytes()[:4] == b'%PDF'


def test_figure_window_close_all_keeps_canvas_reusable():
    """关闭全部图窗只隐藏：画布/工具栏仍可再次 clear 和复用（防已删除对象崩溃）。"""
    _app()
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    from radar_tool.figure_window import FigureWindowManager

    canvas = FigureCanvasQTAgg(Figure())
    manager = FigureWindowManager()
    window = manager.show('cmp_raw', canvas, '测试图窗', parent=None)

    manager.close_all()
    assert manager.get('cmp_raw') is window
    canvas.figure.clear()  # 旧实现会因 toolbar 的 QAction 已删除而抛 RuntimeError

    reopened = manager.show('cmp_raw', canvas, '测试图窗2', parent=None)
    assert reopened is window
    canvas.draw()

    manager.close_for('cmp_raw')
    assert manager.get('cmp_raw') is None
    canvas.figure.clear()  # 图窗销毁后画布仍可安全使用


def test_range_dialog_clamps_and_returns_rows():
    _app()
    from radar_tool.viz_range_dialog import RangeSelectDialog

    dialog = RangeSelectDialog(
        None,
        column_name='距离',
        values=np.arange(10, dtype=float),
        data_label='样本 · v000',
        start_row=2,
        end_row=7,
    )
    assert dialog.start_row == 2
    assert dialog.end_row == 7

    dialog.spin_start.setValue(6)
    dialog.spin_end.setValue(3)
    assert dialog.start_row == dialog.end_row
    dialog.close()


def test_style_switch_marks_view_and_figure_size_preset():
    _app()
    from radar_tool.main_window import MainWindow

    window = MainWindow()
    panel = window._tab_panels[0]
    view = panel._get_current_plot_view()
    # 默认档是用户指定的「论文·紧凑」（MATLAB 版式 + Times/宋体）
    assert view.style == 'paper_compact'

    panel.combo_style.setCurrentIndex(1)
    assert view.style == 'compact'

    panel.combo_fig_size.setCurrentText('宽幅')
    width, height = view.canvas.figure.get_size_inches()
    assert (round(width, 1), round(height, 1)) == (14.0, 8.5)
    window.close()


def test_compact_style_profile_is_context_scoped():
    _app()
    import matplotlib

    from radar_tool.app_config import COMPACT_RC_PARAMS
    from radar_tool.plotting import style_profile

    before = matplotlib.rcParams['font.size']
    with style_profile('compact'):
        assert matplotlib.rcParams['font.size'] == COMPACT_RC_PARAMS['font.size']
        assert matplotlib.rcParams['axes.spines.top'] is False
        assert matplotlib.rcParams['legend.frameon'] is False
    assert matplotlib.rcParams['font.size'] == before


def test_paper_compact_profile_blends_matlab_layout_with_paper_fonts():
    """「论文·紧凑」= 紧凑版式 + Times/宋体：两套关键属性各取所需。"""
    _app()
    import matplotlib

    from radar_tool.app_config import (
        COMPACT_RC_PARAMS, PAPER_FONT_STACK, PAPER_COMPACT_RC_PARAMS,
        STYLE_PROFILE_LABELS,
    )
    from radar_tool.plotting import style_profile

    assert STYLE_PROFILE_LABELS['论文·紧凑'] == 'paper_compact'

    # 版式沿用紧凑档：细线、内向刻度、浅网格、无框图例、小字号
    for key in (
        'font.size', 'lines.linewidth', 'xtick.direction', 'ytick.direction',
        'grid.alpha', 'grid.linewidth', 'legend.frameon', 'axes.linewidth',
        'axes.spines.top', 'axes.spines.right', 'savefig.dpi',
    ):
        assert PAPER_COMPACT_RC_PARAMS[key] == COMPACT_RC_PARAMS[key], key

    # 字体换成论文链：Latin→Times，CJK→宋体；数学字体同族
    assert PAPER_COMPACT_RC_PARAMS['font.family'] == list(PAPER_FONT_STACK)
    assert PAPER_COMPACT_RC_PARAMS['font.family'][0] == 'Times New Roman'
    assert any(name in PAPER_COMPACT_RC_PARAMS['font.family'] for name in
               ('SimSun', 'NSimSun', 'STSong', 'FangSong'))
    assert PAPER_COMPACT_RC_PARAMS['mathtext.fontset'] == 'stix'

    before = matplotlib.rcParams['font.family']
    with style_profile('paper_compact'):
        assert matplotlib.rcParams['lines.linewidth'] == \
            COMPACT_RC_PARAMS['lines.linewidth']
        assert matplotlib.rcParams['legend.frameon'] is False
    assert matplotlib.rcParams['font.family'] == before


def test_combined_slice_then_filter_creates_two_versions(tmp_path):
    _app()
    from radar_tool.main_window import MainWindow
    from radar_tool.visualization_panel import _load_dataset_payload

    window = MainWindow()
    panel = window._tab_panels[0]
    payload = _load_dataset_payload(str(_write_dataset(tmp_path)))
    panel.set_active_dataset(panel._register_loaded_dataset(payload))
    store = panel._active_store()
    assert len(store) == 1

    panel.spin_start.setValue(2)
    panel.spin_end.setValue(5)
    panel.combo_filter_col.setCurrentText('距离')
    panel.edit_filter_min.setText('4')

    # 过滤条件会筛空截取后的数据：两步都不应落任何版本
    panel.edit_filter_min.setText('1000')
    with patch('radar_tool.visualization_panel.QMessageBox.information'):
        panel.slice_then_filter()
    assert len(store) == 1

    # 有效组合：先截取（4 行）再筛选（3 行），两步各一个版本
    panel.edit_filter_min.setText('4')
    panel.slice_then_filter()

    versions = store.versions
    assert [version.version_id for version in versions] == [
        'v000', 'v001', 'v002'
    ]
    assert versions[1].row_count == 4
    assert versions[2].parent_id == 'v001'
    assert versions[2].row_count == 3
    assert panel._active_version().version_id == 'v002'
    window.close()
