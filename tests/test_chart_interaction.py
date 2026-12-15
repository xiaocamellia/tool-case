"""图表交互回归：悬停读数、容限/标记叠加层、中文图表工具栏。"""

from __future__ import annotations

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from radar_tool.chart_interaction import (
    MARKER_GID,
    REFERENCE_GID,
    TOLERANCE_GID,
    add_marker,
    add_reference_line,
    add_tolerance,
    clear_overlays,
    ensure_overlay_controller,
    find_nearest_line_point,
    hover_artifacts_hidden,
    install_hover_inspector,
)


def _canvas():
    figure = Figure(figsize=(6, 4), dpi=100)
    canvas = FigureCanvasAgg(figure)
    axis = figure.add_subplot(111)
    x = np.linspace(0, 10, 101)
    axis.plot(x, np.sin(x), label='正弦')
    axis.plot(x, np.cos(x), label='余弦')
    axis.set_xlabel('时间 (s)')
    axis.set_ylabel('幅度 (m)')
    canvas.draw()
    return figure, canvas, axis


def _gids(axis):
    return [
        str(artist.get_gid() or '')
        for artist in axis.get_children()
        if str(artist.get_gid() or '').startswith('radar-overlay:')
    ]


def test_hover_shows_nearest_curve_value_and_hides_on_leave():
    _figure, canvas, axis = _canvas()
    inspector = install_hover_inspector(canvas)
    assert install_hover_inspector(canvas) is inspector

    x, y = 5.0, float(np.sin(5.0))
    px, py = axis.transData.transform((x, y))
    point = find_nearest_line_point(axis, px, py)
    assert point is not None
    assert abs(point.x - x) < 1e-9
    assert abs(point.y - y) < 1e-9

    canvas.callbacks.process(
        'motion_notify_event',
        MouseEvent('motion_notify_event', canvas, px, py),
    )
    assert inspector._annotation is not None
    assert inspector._annotation.get_visible()
    text = inspector._annotation.get_text()
    assert '正弦' in text
    assert 'X: 5 s' in text
    assert 'Y:' in text and 'm' in text

    # 光标移出坐标轴 → 提示隐藏
    canvas.callbacks.process(
        'motion_notify_event',
        MouseEvent('motion_notify_event', canvas, 1.0, 1.0),
    )
    assert not inspector._annotation.get_visible()


def test_hover_ignores_reference_lines_and_works_for_axhline():
    _figure, canvas, axis = _canvas()
    axis.axhline(0.25, color='red')
    canvas.draw()
    point = find_nearest_line_point(
        axis, *axis.transData.transform((5.0, 0.25))
    )
    # 悬停只识别数据曲线，不把 axhline 参考线当成曲线
    assert point is not None
    assert point.line.get_label() in ('正弦', '余弦')


def test_tolerance_reference_marker_overlays_are_tagged_and_clearable():
    figure, _canvas_obj, axis = _canvas()
    add_tolerance(axis, center=0, upper=2, lower=2, label='容限')
    add_reference_line(axis, value=1.0, label='告警线')
    add_marker(axis, x=5.0, y=0.5, label='测试点')
    gids = _gids(axis)
    assert TOLERANCE_GID in gids
    assert REFERENCE_GID in gids
    assert MARKER_GID in gids

    removed = clear_overlays(figure, ('tolerance',))
    assert removed > 0
    assert TOLERANCE_GID not in _gids(axis)
    assert REFERENCE_GID in _gids(axis)
    assert MARKER_GID in _gids(axis)

    removed = clear_overlays(figure, ('reference', 'marker'))
    assert removed > 0
    assert _gids(axis) == []


def test_pick_mode_adds_marker_at_clicked_curve_point():
    _figure, canvas, axis = _canvas()
    controller = ensure_overlay_controller(canvas)
    controller.begin_pick('点选标记')
    assert controller.picking
    px, py = axis.transData.transform((5.0, float(np.sin(5.0))))
    canvas.callbacks.process(
        'button_press_event',
        MouseEvent('button_press_event', canvas, px, py, button=1),
    )
    assert not controller.picking
    marker_texts = [
        artist.get_text()
        for artist in axis.texts
        if str(artist.get_gid() or '') == MARKER_GID
    ]
    assert any('点选标记' in text for text in marker_texts)


def test_hover_artifacts_hidden_during_export_and_restored():
    figure, canvas, axis = _canvas()
    inspector = install_hover_inspector(canvas)
    px, py = axis.transData.transform((5.0, float(np.sin(5.0))))
    canvas.callbacks.process(
        'motion_notify_event',
        MouseEvent('motion_notify_event', canvas, px, py),
    )
    assert inspector._annotation.get_visible()
    with hover_artifacts_hidden(figure):
        assert not inspector._annotation.get_visible()
        assert not inspector._marker_line.get_visible()
    assert inspector._annotation.get_visible()
    assert inspector._marker_line.get_visible()


_APP = None


def _qt_app():
    global _APP
    from radar_tool.run import configure_matplotlib

    configure_matplotlib()
    if _APP is None:
        from PyQt5.QtWidgets import QApplication

        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_toolbar_and_dialogs_are_chinese_and_apply_settings():
    _qt_app()
    from PyQt5.QtWidgets import QLabel

    from radar_tool.chart_interaction import (
        PlotSettingsDialog,
        PlotToolsDialog,
        SubplotMarginsDialog,
    )
    from radar_tool.plotting import MatplotlibCanvas
    from radar_tool.ui_layout import make_chart_toolbar

    canvas = MatplotlibCanvas()
    axis = canvas.axes
    axis.plot([0, 1, 2], [0, 1, 0], label='曲线A')
    axis.plot([0, 1, 2], [1, 0, 1], label='曲线B')
    canvas.figure.tight_layout()
    canvas.draw()

    toolbar = make_chart_toolbar(canvas, None)
    tips = {action.text(): action.toolTip() for action in toolbar.actions()}
    assert '图表设置' in tips['Customize']
    assert '子图边距' in tips['Subplots']
    assert toolbar.tools_action.text() == '绘图工具'
    assert '容限' in toolbar.tools_action.toolTip()
    assert getattr(canvas, '_hover_inspector', None) is not None

    settings = PlotSettingsDialog(canvas, None)
    settings.reload()
    settings.edit_title.setText('新标题')
    settings.edit_xlabel.setText('时间 (s)')
    settings.edit_ylabel.setText('幅值 (m)')
    settings.chk_grid.setChecked(True)
    settings.chk_legend.setChecked(True)
    settings._apply_axes()
    assert axis.get_title() == '新标题'
    assert axis.get_xlabel() == '时间 (s)'
    assert axis.get_legend() is not None

    settings.combo_curves.setCurrentIndex(0)
    settings.edit_curve_label.setText('改名A')
    settings.spin_linewidth.setValue(2.5)
    settings.combo_linestyle.setCurrentIndex(1)
    settings._apply_curve()
    assert axis.lines[0].get_label() == '改名A'
    assert axis.lines[0].get_linewidth() == 2.5
    assert axis.lines[0].get_linestyle() == '--'

    tools = PlotToolsDialog(canvas, None, toolbar)
    tools.reload()
    tools.edit_label.setText('容限')
    tools.spin_upper.setValue(0.2)
    tools.spin_lower.setValue(0.2)
    tools._add_tolerance()
    assert TOLERANCE_GID in _gids(axis)

    margins = SubplotMarginsDialog(canvas.figure, None)
    assert margins.windowTitle() == '子图边距设置'
    margin_texts = {label.text() for label in margins.findChildren(QLabel)}
    assert {'上边距', '下边距', '左边距', '右边距'} <= margin_texts

    settings.close()
    tools.close()
    margins.close()
