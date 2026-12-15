"""交互式图表工具：鼠标悬停读数、容限/参考线/标记与中文图表配置。

本模块只负责交互与叠加图层，不修改调用的业务数据：

- :class:`HoverInspector`：鼠标靠近曲线时显示“曲线名 + X/Y 数值”提示；
- :func:`add_tolerance` / :func:`add_reference_line` / :func:`add_marker`：
  在坐标轴内添加容限带、参考线与标记点（可被 :func:`clear_overlays` 清除）；
- :class:`ChartNavigationToolbar`：替换 matplotlib 英文配置弹窗，提供中文
  “图表设置 / 子图边距 / 绘图工具”入口。

所有叠加图元都用 ``gid='radar-overlay:...'`` 标记，导出与悬停识别时据此过滤。
"""

from __future__ import annotations

import math
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass

import matplotlib as mpl
import numpy as np
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure as MplFigure
from matplotlib.legend import Legend
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .ui_theme import CHART_COLORS

OVERLAY_PREFIX = 'radar-overlay:'
TOLERANCE_GID = OVERLAY_PREFIX + 'tolerance'
REFERENCE_GID = OVERLAY_PREFIX + 'reference'
MARKER_GID = OVERLAY_PREFIX + 'marker'
HOVER_GID = 'radar-hover'
PICK_HINT_GID = 'radar-pick-hint'

_OVERLAY_GIDS = (TOLERANCE_GID, REFERENCE_GID, MARKER_GID)
_HOVER_GIDS = (HOVER_GID, PICK_HINT_GID)
_HOVER_EXCLUDE_GIDS = set(_OVERLAY_GIDS) | set(_HOVER_GIDS)
_PAREN_UNIT_RE = re.compile(r'^(.*?)\s*[（(]\s*([^()（）]+?)\s*[)）]\s*$')
_UNIT_ONLY_RE = re.compile(r'^[A-Za-zµμ°%/²³·\-\^0-9]+$')

COLOR_CHOICES = (
    ('红色', CHART_COLORS[3]),
    ('橙色', CHART_COLORS[1]),
    ('绿色', CHART_COLORS[2]),
    ('蓝色', CHART_COLORS[0]),
    ('紫色', CHART_COLORS[4]),
    ('灰色', CHART_COLORS[7]),
)

LEGEND_LOCATIONS = (
    ('右上', 'upper right'),
    ('左上', 'upper left'),
    ('右下', 'lower right'),
    ('左下', 'lower left'),
    ('中上', 'upper center'),
    ('中下', 'lower center'),
    ('中间', 'center'),
    ('中左', 'center left'),
    ('中右', 'center right'),
)

_LOCATION_LABELS = {value: label for label, value in LEGEND_LOCATIONS}


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def _split_label_unit(label):
    """把 ``'时间 (s)'`` 拆成 ``('时间', 's')``；纯单位标签返回 ``('', 'm')``。"""
    text = str(label or '').strip()
    if not text:
        return '', ''
    match = _PAREN_UNIT_RE.match(text)
    if match:
        name, unit = match.group(1).strip(), match.group(2).strip()
        if unit and len(unit) <= 16:
            return name, unit
    if (
        len(text) <= 8
        and _UNIT_ONLY_RE.match(text)
        and not re.search(r'[\u4e00-\u9fff]', text)
    ):
        return '', text
    return text, ''


def _unit_from_label(label):
    _name, unit = _split_label_unit(label)
    return unit


def _format_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return '—'
    return f'{number:.6g}'


def _format_with_unit(value, unit=''):
    text = _format_number(value)
    if unit:
        return f'{text} {unit}'
    return text


def _rc_font_size():
    """rcParams 的 fontsize 可能是字号名（如 ``'medium'``），统一转成数字。"""
    for key in ('legend.fontsize', 'font.size'):
        try:
            return float(mpl.rcParams.get(key))
        except (TypeError, ValueError):
            continue
    return 8.0


def plottable_axes(figure):
    """返回可交互/可叠加的 2D 子图（跳过 3D 与 colorbar）。"""
    axes = []
    for axis in list(getattr(figure, 'axes', ()) or ()):
        try:
            if getattr(axis, 'name', '') == '3d':
                continue
            if axis.get_label() == '<colorbar>':
                continue
        except Exception:
            continue
        axes.append(axis)
    return axes


def _axes_label(axis, index):
    title = ''
    try:
        title = str(axis.get_title() or '').strip()
    except Exception:
        title = ''
    if not title:
        try:
            title = str(axis.get_ylabel() or '').strip()
        except Exception:
            title = ''
    return f'{index + 1}. {title}' if title else f'子图 {index + 1}'


def _data_lines(axis):
    """返回坐标轴上的数据曲线（排除参考线/叠加层/悬停图元）。"""
    lines = []
    trans_data = getattr(axis, 'transData', None)
    for line in list(getattr(axis, 'lines', ()) or ()):
        try:
            gid = str(line.get_gid() or '')
        except Exception:
            gid = ''
        if gid.startswith(OVERLAY_PREFIX) or gid in _HOVER_GIDS:
            continue
        try:
            if trans_data is not None and line.get_transform() is not trans_data:
                # axhline/axvline 等参考线使用混合坐标系，不参与数据悬停
                continue
        except Exception:
            continue
        lines.append(line)
    return lines


def _line_display_label(line, index):
    try:
        label = str(line.get_label() or '')
    except Exception:
        label = ''
    if not label or label.startswith('_'):
        return f'曲线 {index + 1}'
    return label


def _hoverable_line(line, axis):
    try:
        if not line.get_visible():
            return False
        gid = str(line.get_gid() or '')
        if gid.startswith(OVERLAY_PREFIX) or gid in _HOVER_GIDS:
            return False
        trans_data = getattr(axis, 'transData', None)
        if trans_data is not None and line.get_transform() is not trans_data:
            return False
    except Exception:
        return False
    return True


def _finite_xy(line):
    """返回 ``(x, y, 原始索引)``，非数值/空曲线返回 ``None``。"""
    try:
        x = np.asarray(line.get_xdata(orig=False), dtype=float).ravel()
        y = np.asarray(line.get_ydata(orig=False), dtype=float).ravel()
    except (TypeError, ValueError):
        return None
    if x.size == 0 or y.size == 0 or x.size != y.size:
        return None
    mask = np.isfinite(x) & np.isfinite(y)
    if not np.any(mask):
        return None
    if np.all(mask):
        return x, y, np.arange(x.size)
    return x[mask], y[mask], np.flatnonzero(mask)


def _candidate_positions(x, axis, x_pixel, max_pixels):
    """超大曲线只在鼠标附近取点，避免每次移动都遍历上百万点。"""
    count = x.size
    if count <= 30000:
        return None
    increasing = bool(np.all(x[1:] >= x[:-1]))
    decreasing = bool(np.all(x[1:] <= x[:-1]))
    if increasing or decreasing:
        try:
            inverse = axis.transData.inverted()
            x0 = inverse.transform((x_pixel - max_pixels, 0.0))[0]
            x1 = inverse.transform((x_pixel + max_pixels, 0.0))[0]
            low, high = sorted((float(x0), float(x1)))
        except Exception:
            low, high = -np.inf, np.inf
        if increasing:
            start = int(np.searchsorted(x, low, side='left'))
            stop = int(np.searchsorted(x, high, side='right'))
        else:
            start = int(np.searchsorted(-x, -high, side='left'))
            stop = int(np.searchsorted(-x, -low, side='right'))
        if stop > start:
            return np.arange(start, stop)
        value = 0.5 * (low + high)
        if increasing:
            center = int(np.searchsorted(x, value))
        else:
            center = int(np.searchsorted(-x, -value))
        return np.array(
            [min(max(center + delta, 0), count - 1) for delta in (-2, -1, 0, 1, 2)],
            dtype=int,
        )
    stride = max(1, count // 20000)
    return np.arange(0, count, stride, dtype=int)


@dataclass
class HoverPoint:
    line: object
    x: float
    y: float
    index: int
    distance: float


def find_nearest_line_point(axis, x_pixel, y_pixel, *, max_pixels=22.0):
    """在坐标轴的数据曲线中找离鼠标最近的数据点（屏幕像素距离）。"""
    if axis is None or x_pixel is None or y_pixel is None:
        return None
    if getattr(axis, 'name', '') == '3d':
        return None
    best = None
    limit_sq = float(max_pixels) ** 2
    for line in _data_lines(axis):
        if not _hoverable_line(line, axis):
            continue
        finite = _finite_xy(line)
        if finite is None:
            continue
        x, y, original = finite
        positions = _candidate_positions(x, axis, x_pixel, max_pixels)
        if positions is None:
            x_sel, y_sel = x, y
            original_sel = original
        else:
            x_sel, y_sel = x[positions], y[positions]
            original_sel = original[positions]
        try:
            display = line.get_transform().transform(
                np.column_stack((x_sel, y_sel))
            )
        except Exception:
            continue
        dx = display[:, 0] - float(x_pixel)
        dy = display[:, 1] - float(y_pixel)
        distance_sq = dx * dx + dy * dy
        index = int(np.argmin(distance_sq))
        distance = float(distance_sq[index])
        if distance > limit_sq:
            continue
        if best is None or distance < best.distance:
            best = HoverPoint(
                line=line,
                x=float(x_sel[index]),
                y=float(y_sel[index]),
                index=int(original_sel[index]),
                distance=distance,
            )
    return best


def _hover_text(point, axis):
    try:
        label = str(point.line.get_label() or '')
    except Exception:
        label = ''
    if not label or label.startswith('_'):
        label = '曲线'
    x_unit = _unit_from_label(axis.get_xlabel())
    y_unit = _unit_from_label(axis.get_ylabel())
    return (
        f'{label}\n'
        f'X: {_format_with_unit(point.x, x_unit)}\n'
        f'Y: {_format_with_unit(point.y, y_unit)}'
    )


# ---------------------------------------------------------------------------
# 悬停读数
# ---------------------------------------------------------------------------


class HoverInspector:
    """给一个 FigureCanvas 安装悬停读数工具提示。

    鼠标靠近曲线时，在最近点显示标记点和“曲线名 / X / Y”提示框；
    离开图区、开始拖拽或曲线被清空后自动隐藏。
    """

    def __init__(self, canvas):
        self.canvas = canvas
        self.figure = canvas.figure
        self._annotation = None
        self._marker_line = None
        self._current_key = None
        self._cids = [
            canvas.mpl_connect('motion_notify_event', self._on_motion),
            canvas.mpl_connect('figure_leave_event', self._on_leave),
            canvas.mpl_connect('axes_leave_event', self._on_leave),
        ]

    def _on_leave(self, _event):
        self.hide()

    def _on_motion(self, event):
        if event is None:
            return
        if getattr(event, 'button', None) is not None:
            self.hide()
            return
        axis = getattr(event, 'inaxes', None)
        if axis is None or axis not in self.figure.axes:
            self.hide()
            return
        point = find_nearest_line_point(
            axis, getattr(event, 'x', None), getattr(event, 'y', None)
        )
        if point is None:
            self.hide()
            return
        key = (id(point.line), point.index, point.x, point.y)
        if key == self._current_key:
            return
        self._show(axis, point)
        self._current_key = key

    def _artists_valid(self, axis):
        return (
            self._annotation is not None
            and self._marker_line is not None
            and self._annotation.axes is axis
            and self._marker_line.axes is axis
            and axis in self.figure.axes
        )

    def _reset_artists(self):
        self._annotation = None
        self._marker_line = None
        self._current_key = None

    def _show(self, axis, point):
        text = _hover_text(point, axis)
        color = point.line.get_color()
        if not self._artists_valid(axis):
            self._reset_artists()
            fontsize = _rc_font_size()
            self._annotation = axis.annotate(
                text,
                xy=(point.x, point.y),
                xytext=(12, 12),
                textcoords='offset points',
                fontsize=fontsize,
                color=mpl.rcParams.get('text.color', '#1F2933'),
                bbox={
                    'boxstyle': 'round,pad=0.35',
                    'facecolor': 'white',
                    'edgecolor': '#8A94A0',
                    'linewidth': 0.6,
                    'alpha': 0.94,
                },
                arrowprops={
                    'arrowstyle': '-',
                    'color': color,
                    'lw': 0.7,
                    'alpha': 0.8,
                    'shrinkA': 1,
                    'shrinkB': 2,
                },
                zorder=1000,
            )
            self._annotation.set_gid(HOVER_GID)
            marker = axis.plot(
                [point.x],
                [point.y],
                linestyle='none',
                marker='o',
                markersize=5.5,
                markerfacecolor=color,
                markeredgecolor='white',
                markeredgewidth=0.9,
                label='_nolegend_',
                zorder=1001,
            )[0]
            marker.set_gid(HOVER_GID)
            self._marker_line = marker
            self._style_annotation_position(axis, point)
        else:
            self._annotation.set_text(text)
            self._annotation.xy = (point.x, point.y)
            self._annotation.set_visible(True)
            self._annotation.arrow_patch and self._annotation.arrow_patch.set_color(color)
            self._marker_line.set_data([point.x], [point.y])
            self._marker_line.set_markerfacecolor(color)
            self._marker_line.set_visible(True)
            self._style_annotation_position(axis, point)
        self.canvas.draw_idle()

    def _style_annotation_position(self, axis, point):
        if self._annotation is None:
            return
        try:
            bbox = axis.get_window_extent()
            display = axis.transData.transform((point.x, point.y))
        except Exception:
            return
        right_half = display[0] > bbox.x0 + 0.6 * bbox.width
        top_half = display[1] > bbox.y0 + 0.6 * bbox.height
        dx = -14 if right_half else 14
        dy = -14 if top_half else 14
        self._annotation.set_position((dx, dy))
        self._annotation.set_ha('right' if right_half else 'left')
        self._annotation.set_va('top' if top_half else 'bottom')

    def hide(self):
        changed = False
        if self._annotation is not None and self._annotation.get_visible():
            try:
                self._annotation.set_visible(False)
                changed = True
            except Exception:
                pass
        if self._marker_line is not None and self._marker_line.get_visible():
            try:
                self._marker_line.set_visible(False)
                changed = True
            except Exception:
                pass
        if changed:
            self._current_key = None
            self.canvas.draw_idle()


def install_hover_inspector(canvas):
    """幂等地给画布安装 :class:`HoverInspector`。"""
    inspector = getattr(canvas, '_hover_inspector', None)
    if inspector is None or getattr(inspector, 'canvas', None) is not canvas:
        inspector = HoverInspector(canvas)
        canvas._hover_inspector = inspector
    return inspector


def _iter_tagged_artists(figure, gids):
    wanted = set(gids)
    for axis in list(getattr(figure, 'axes', ()) or ()):
        try:
            children = list(axis.get_children())
        except Exception:
            continue
        for artist in children:
            try:
                if str(artist.get_gid() or '') in wanted:
                    yield artist
            except Exception:
                continue
    for text in list(getattr(figure, 'texts', ()) or ()):
        try:
            if str(text.get_gid() or '') in wanted:
                yield text
        except Exception:
            continue


@contextmanager
def hover_artifacts_hidden(figure):
    """导出时临时隐藏悬停提示/点选提示，避免把交互层写进图片。"""
    states = []
    for artist in _iter_tagged_artists(figure, _HOVER_GIDS):
        try:
            states.append((artist, bool(artist.get_visible())))
            artist.set_visible(False)
        except Exception:
            continue
    try:
        yield
    finally:
        for artist, visible in states:
            try:
                artist.set_visible(visible)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 容限 / 参考线 / 标记
# ---------------------------------------------------------------------------


def _tag_artist(artist, gid):
    try:
        artist.set_gid(gid)
    except Exception:
        pass
    return artist


def _remove_existing(axis, gids):
    wanted = set(gids)
    removed = 0
    for artist in list(axis.get_children()):
        try:
            if str(artist.get_gid() or '') in wanted:
                artist.remove()
                removed += 1
        except Exception:
            continue
    return removed


def clear_overlays(figure_or_axes, kinds=('tolerance', 'reference', 'marker')):
    """清除容限/参考线/标记叠加层，返回移除的图元数量。"""
    if isinstance(figure_or_axes, MplFigure):
        axes = plottable_axes(figure_or_axes)
    elif hasattr(figure_or_axes, 'transData'):
        axes = [figure_or_axes]
    else:
        axes = list(figure_or_axes or ())
    mapping = {
        'tolerance': (TOLERANCE_GID,),
        'reference': (REFERENCE_GID,),
        'marker': (MARKER_GID,),
    }
    gids = []
    for kind in kinds:
        gids.extend(mapping.get(kind, ()))
    removed = 0
    for axis in axes:
        removed += _remove_existing(axis, gids)
    return removed


def _draw_canvas_for(axis):
    canvas = getattr(getattr(axis, 'figure', None), 'canvas', None)
    if canvas is not None:
        try:
            canvas.draw_idle()
        except Exception:
            pass


def add_tolerance(
    axis,
    *,
    center=0.0,
    upper=0.0,
    lower=0.0,
    axis_name='y',
    label='容限',
    color=CHART_COLORS[3],
):
    """在坐标轴内添加容限带（上/下容限相对标称值中心）。"""
    if axis_name not in ('x', 'y'):
        raise ValueError('容限方向必须是 X 或 Y')
    center = float(center)
    upper = float(upper or 0.0)
    lower = float(lower or 0.0)
    if not all(math.isfinite(value) for value in (center, upper, lower)):
        raise ValueError('容限数值必须是有限数字')
    if upper < 0 or lower < 0:
        raise ValueError('上容限和下容限不能为负数')
    if upper == 0 and lower == 0:
        raise ValueError('上容限和下容限至少填写一个大于 0 的值')
    low = center - lower
    high = center + upper
    unit = _unit_from_label(
        axis.get_ylabel() if axis_name == 'y' else axis.get_xlabel()
    )
    fontsize = _rc_font_size()
    if axis_name == 'y':
        band = axis.axhspan(low, high, color=color, alpha=0.10, zorder=0.4)
        _tag_artist(band, TOLERANCE_GID)
        for value, name, enabled in (
            (low, '下限', lower > 0), (high, '上限', upper > 0)
        ):
            if not enabled:
                continue
            line = axis.axhline(value, color=color, linewidth=1.0,
                                linestyle='--', zorder=2.5)
            _tag_artist(line, TOLERANCE_GID)
            text = axis.annotate(
                f'{label}{name} {_format_with_unit(value, unit)}',
                xy=(1.0, value),
                xycoords=('axes fraction', 'data'),
                xytext=(-3, 3),
                textcoords='offset points',
                ha='right',
                va='bottom',
                fontsize=fontsize,
                color=color,
                alpha=0.95,
                zorder=100,
            )
            _tag_artist(text, TOLERANCE_GID)
    else:
        band = axis.axvspan(low, high, color=color, alpha=0.10, zorder=0.4)
        _tag_artist(band, TOLERANCE_GID)
        for value, name, enabled in (
            (low, '下限', lower > 0), (high, '上限', upper > 0)
        ):
            if not enabled:
                continue
            line = axis.axvline(value, color=color, linewidth=1.0,
                                linestyle='--', zorder=2.5)
            _tag_artist(line, TOLERANCE_GID)
            text = axis.annotate(
                f'{label}{name} {_format_with_unit(value, unit)}',
                xy=(value, 1.0),
                xycoords=('data', 'axes fraction'),
                xytext=(3, -3),
                textcoords='offset points',
                ha='left',
                va='top',
                fontsize=fontsize,
                color=color,
                alpha=0.95,
                zorder=100,
            )
            _tag_artist(text, TOLERANCE_GID)
    center_line = (
        axis.axhline(center, color=color, linewidth=0.8, linestyle=':',
                     alpha=0.85, zorder=2.4)
        if axis_name == 'y'
        else axis.axvline(center, color=color, linewidth=0.8, linestyle=':',
                          alpha=0.85, zorder=2.4)
    )
    _tag_artist(center_line, TOLERANCE_GID)
    _draw_canvas_for(axis)
    return {'low': low, 'high': high, 'center': center}


def add_reference_line(
    axis,
    *,
    value=0.0,
    axis_name='y',
    label='参考线',
    color=CHART_COLORS[3],
):
    """添加水平/垂直参考线并在坐标轴内标注数值。"""
    if axis_name not in ('x', 'y'):
        raise ValueError('参考线方向必须是 X 或 Y')
    value = float(value)
    if not math.isfinite(value):
        raise ValueError('参考线数值必须是有限数字')
    unit = _unit_from_label(
        axis.get_ylabel() if axis_name == 'y' else axis.get_xlabel()
    )
    fontsize = _rc_font_size()
    if axis_name == 'y':
        line = axis.axhline(value, color=color, linewidth=1.0,
                            linestyle='--', zorder=2.5)
        text = axis.annotate(
            f'{label} {_format_with_unit(value, unit)}',
            xy=(1.0, value),
            xycoords=('axes fraction', 'data'),
            xytext=(-3, 3),
            textcoords='offset points',
            ha='right',
            va='bottom',
            fontsize=fontsize,
            color=color,
            zorder=100,
        )
    else:
        line = axis.axvline(value, color=color, linewidth=1.0,
                            linestyle='--', zorder=2.5)
        text = axis.annotate(
            f'{label} {_format_with_unit(value, unit)}',
            xy=(value, 1.0),
            xycoords=('data', 'axes fraction'),
            xytext=(3, -3),
            textcoords='offset points',
            ha='left',
            va='top',
            fontsize=fontsize,
            color=color,
            zorder=100,
        )
    _tag_artist(line, REFERENCE_GID)
    _tag_artist(text, REFERENCE_GID)
    _draw_canvas_for(axis)
    return value


def add_marker(
    axis,
    *,
    x,
    y,
    label='',
    color=CHART_COLORS[0],
):
    """在指定坐标添加持久标记点与数值注释。"""
    x, y = float(x), float(y)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError('标记坐标必须是有限数字')
    x_unit = _unit_from_label(axis.get_xlabel())
    y_unit = _unit_from_label(axis.get_ylabel())
    text_value = str(label or '').strip() or '标记'
    fontsize = _rc_font_size()
    marker = axis.plot(
        [x],
        [y],
        linestyle='none',
        marker='o',
        markersize=7.0,
        markerfacecolor=color,
        markeredgecolor='white',
        markeredgewidth=1.0,
        label='_nolegend_',
        zorder=1002,
    )[0]
    _tag_artist(marker, MARKER_GID)
    annotation = axis.annotate(
        f'{text_value}\nX: {_format_with_unit(x, x_unit)}\n'
        f'Y: {_format_with_unit(y, y_unit)}',
        xy=(x, y),
        xytext=(8, 8),
        textcoords='offset points',
        fontsize=fontsize,
        color=mpl.rcParams.get('text.color', '#1F2933'),
        bbox={
            'boxstyle': 'round,pad=0.35',
            'facecolor': 'white',
            'edgecolor': color,
            'linewidth': 0.6,
            'alpha': 0.94,
        },
        arrowprops={'arrowstyle': '-', 'color': color, 'lw': 0.7},
        zorder=1003,
    )
    _tag_artist(annotation, MARKER_GID)
    _draw_canvas_for(axis)
    return marker, annotation


class ChartOverlayController:
    """负责某个画布上的“点选曲线加标记”交互。"""

    def __init__(self, canvas):
        self.canvas = canvas
        self._picking = False
        self._pick_label = ''
        self._pick_callback = None
        self._pick_hint = None
        self._marker_counter = 0
        self._cids = [
            canvas.mpl_connect('button_press_event', self._on_click),
            canvas.mpl_connect('key_press_event', self._on_key),
        ]

    @property
    def picking(self):
        return self._picking

    @property
    def figure(self):
        return self.canvas.figure

    def add_marker(self, axis, x, y, *, label='', color=CHART_COLORS[0]):
        self._marker_counter += 1
        text = str(label or '').strip() or f'标记 {self._marker_counter}'
        return add_marker(axis, x=x, y=y, label=text, color=color)

    def begin_pick(self, label='', callback=None):
        self.cancel_pick(draw=False)
        self._picking = True
        self._pick_label = str(label or '').strip()
        self._pick_callback = callback
        self._show_pick_hint('请在曲线上点击添加标记（右键或 Esc 取消）')
        try:
            self.canvas.setCursor(Qt.CrossCursor)
        except Exception:
            pass
        self.canvas.draw_idle()

    def _show_pick_hint(self, message):
        if self._pick_hint is not None:
            try:
                self._pick_hint.remove()
            except Exception:
                pass
        fontsize = _rc_font_size()
        self._pick_hint = self.figure.text(
            0.5,
            0.985,
            message,
            ha='center',
            va='top',
            fontsize=fontsize,
            bbox={
                'boxstyle': 'round,pad=0.35',
                'facecolor': '#FFF7E6',
                'edgecolor': '#C4661F',
                'linewidth': 0.7,
                'alpha': 0.96,
            },
            zorder=2000,
        )
        self._pick_hint.set_gid(PICK_HINT_GID)
        self.canvas.draw_idle()

    def _remove_pick_hint(self):
        if self._pick_hint is not None:
            try:
                self._pick_hint.remove()
            except Exception:
                pass
        self._pick_hint = None

    def _finish_pick(self):
        self._picking = False
        self._pick_label = ''
        self._pick_callback = None
        self._remove_pick_hint()
        try:
            self.canvas.unsetCursor()
        except Exception:
            pass
        self.canvas.draw_idle()

    def cancel_pick(self, draw=True):
        if not self._picking and self._pick_hint is None:
            return
        self._picking = False
        self._pick_label = ''
        self._pick_callback = None
        self._remove_pick_hint()
        try:
            self.canvas.unsetCursor()
        except Exception:
            pass
        if draw:
            self.canvas.draw_idle()

    def _on_key(self, event):
        if self._picking and getattr(event, 'key', '') in ('escape', 'esc'):
            self.cancel_pick()

    def _on_click(self, event):
        if not self._picking or event is None:
            return
        if getattr(event, 'button', None) == 3:
            self.cancel_pick()
            return
        if getattr(event, 'button', None) != 1:
            return
        axis = getattr(event, 'inaxes', None)
        if axis is None:
            return
        point = find_nearest_line_point(
            axis, getattr(event, 'x', None), getattr(event, 'y', None),
            max_pixels=40.0,
        )
        if point is None:
            self._show_pick_hint(
                '未选中曲线：请把鼠标移到曲线上再点击（右键或 Esc 取消）'
            )
            return
        label = self._pick_label
        callback = self._pick_callback
        self._finish_pick()
        self.add_marker(axis, point.x, point.y, label=label)
        if callback is not None:
            try:
                callback(point)
            except Exception:
                pass


def ensure_overlay_controller(canvas):
    controller = getattr(canvas, '_overlay_controller', None)
    if controller is None or getattr(controller, 'canvas', None) is not canvas:
        controller = ChartOverlayController(canvas)
        canvas._overlay_controller = controller
    return controller


def _legend_location_label(legend):
    if legend is None:
        return 'upper right'
    code = getattr(legend, '_loc', None)
    codes = getattr(Legend, 'codes', {}) or {}
    for name, value in codes.items():
        if value == code:
            return name
    return 'upper right'


def _refresh_legend_after_label_change(axis, previous_legend):
    from .plotting import style_axes_legend

    handles, _labels = axis.get_legend_handles_labels()
    if not handles:
        if previous_legend is not None:
            try:
                previous_legend.remove()
            except Exception:
                pass
        return None
    location = _legend_location_label(previous_legend)
    return style_axes_legend(axis, loc=location)


# ---------------------------------------------------------------------------
# 中文图表配置对话框
# ---------------------------------------------------------------------------


class SubplotMarginsDialog(QDialog):
    """中文版“子图边距”设置（替代 matplotlib SubplotToolQt）。"""

    def __init__(self, figure, parent=None):
        super().__init__(parent)
        self.setWindowTitle('子图边距设置')
        self._figure = figure
        self._spinboxes = {}
        self._defaults = {}
        main_layout = QHBoxLayout(self)
        for group_title, names, buttons in (
            (
                '边距',
                (('top', '上边距'), ('bottom', '下边距'),
                 ('left', '左边距'), ('right', '右边距')),
                (('复制参数', self._copy_values),),
            ),
            (
                '间距',
                (('hspace', '水平间距'), ('wspace', '垂直间距')),
                (
                    ('紧凑布局', self._tight_layout),
                    ('恢复初始', self._reset),
                    ('关闭', self.close),
                ),
            ),
        ):
            column = QVBoxLayout()
            main_layout.addLayout(column)
            box = QGroupBox(group_title)
            column.addWidget(box)
            form = QFormLayout(box)
            for name, text in names:
                spin = QDoubleSpinBox()
                spin.setRange(0, 1)
                spin.setDecimals(3)
                spin.setSingleStep(0.005)
                spin.setKeyboardTracking(False)
                spin.valueChanged.connect(self._on_value_changed)
                self._spinboxes[name] = spin
                form.addRow(text, spin)
            column.addStretch(1)
            for text, method in buttons:
                button = QPushButton(text)
                button.setAutoDefault(False)
                button.clicked.connect(method)
                column.addWidget(button)
        self.update_from_current_subplotpars()

    def update_from_current_subplotpars(self):
        self._defaults = {
            spinbox: getattr(self._figure.subplotpars, name)
            for name, spinbox in self._spinboxes.items()
        }
        self._reset()

    def _copy_values(self):
        names = {
            'top': '上边距', 'bottom': '下边距', 'left': '左边距',
            'right': '右边距', 'hspace': '水平间距', 'wspace': '垂直间距',
        }
        text = '，'.join(
            f'{names.get(name, name)}={spin.value():.3f}'
            for name, spin in self._spinboxes.items()
        )
        QApplication.clipboard().setText(text)

    def _on_value_changed(self):
        spinboxes = self._spinboxes
        for lower, higher in (('bottom', 'top'), ('left', 'right')):
            spinboxes[higher].setMinimum(spinboxes[lower].value() + 0.001)
            spinboxes[lower].setMaximum(spinboxes[higher].value() - 0.001)
        try:
            self._figure.subplots_adjust(
                **{name: spin.value() for name, spin in spinboxes.items()}
            )
        except Exception:
            return
        self._figure.canvas.draw_idle()

    def _tight_layout(self):
        try:
            self._figure.tight_layout()
        except Exception as exc:
            QMessageBox.warning(self, '紧凑布局', f'无法执行紧凑布局：\n{exc}')
            return
        for name, spin in self._spinboxes.items():
            spin.blockSignals(True)
            spin.setValue(getattr(self._figure.subplotpars, name))
            spin.blockSignals(False)
        self._figure.canvas.draw_idle()

    def _reset(self):
        for spin, value in self._defaults.items():
            spin.setRange(0, 1)
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self._on_value_changed()


class PlotSettingsDialog(QDialog):
    """中文图表设置：坐标轴/标题/范围/网格/图例/字号/曲线样式。"""

    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.setWindowTitle('图表设置')
        self.setMinimumWidth(430)
        self.canvas = canvas
        self._axes = []
        self._lines = []
        self._curve_color = CHART_COLORS[0]

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        # --- 坐标轴页 ---
        axis_page = QWidget()
        axis_layout = QVBoxLayout(axis_page)
        form = QFormLayout()
        self.combo_axes = QComboBox()
        self.combo_axes.currentIndexChanged.connect(self._load_axes_fields)
        form.addRow('子图', self.combo_axes)
        self.edit_title = QLineEdit()
        self.edit_xlabel = QLineEdit()
        self.edit_ylabel = QLineEdit()
        form.addRow('标题', self.edit_title)
        form.addRow('横轴名称', self.edit_xlabel)
        form.addRow('纵轴名称', self.edit_ylabel)
        self.edit_xmin = QLineEdit()
        self.edit_xmax = QLineEdit()
        self.edit_ymin = QLineEdit()
        self.edit_ymax = QLineEdit()
        self.edit_xmin.setPlaceholderText('留空保持当前值')
        self.edit_xmax.setPlaceholderText('留空保持当前值')
        self.edit_ymin.setPlaceholderText('留空保持当前值')
        self.edit_ymax.setPlaceholderText('留空保持当前值')
        form.addRow('横轴最小值', self.edit_xmin)
        form.addRow('横轴最大值', self.edit_xmax)
        form.addRow('纵轴最小值', self.edit_ymin)
        form.addRow('纵轴最大值', self.edit_ymax)
        self.chk_grid = QCheckBox('显示网格')
        form.addRow('网格', self.chk_grid)
        self.chk_legend = QCheckBox('显示图例')
        form.addRow('图例', self.chk_legend)
        self.combo_legend = QComboBox()
        for label, _loc in LEGEND_LOCATIONS:
            self.combo_legend.addItem(label)
        form.addRow('图例位置', self.combo_legend)
        self.spin_font = QDoubleSpinBox()
        self.spin_font.setRange(5.0, 32.0)
        self.spin_font.setDecimals(1)
        self.spin_font.setSingleStep(0.5)
        form.addRow('字号', self.spin_font)
        axis_layout.addLayout(form)
        axis_buttons = QHBoxLayout()
        self.btn_apply_axes = QPushButton('应用坐标轴设置')
        self.btn_auto_range = QPushButton('自动范围')
        self.btn_apply_axes.clicked.connect(self._apply_axes)
        self.btn_auto_range.clicked.connect(self._auto_range)
        axis_buttons.addWidget(self.btn_apply_axes)
        axis_buttons.addWidget(self.btn_auto_range)
        axis_buttons.addStretch(1)
        axis_layout.addLayout(axis_buttons)
        tabs.addTab(axis_page, '坐标轴')

        # --- 曲线页 ---
        curve_page = QWidget()
        curve_layout = QVBoxLayout(curve_page)
        curve_form = QFormLayout()
        self.combo_curves = QComboBox()
        self.combo_curves.currentIndexChanged.connect(self._load_curve_fields)
        curve_form.addRow('曲线', self.combo_curves)
        self.edit_curve_label = QLineEdit()
        curve_form.addRow('图例名称', self.edit_curve_label)
        color_row = QWidget()
        color_layout = QHBoxLayout(color_row)
        color_layout.setContentsMargins(0, 0, 0, 0)
        self.btn_color = QPushButton('选择颜色…')
        self.btn_color.clicked.connect(self._pick_color)
        self.lbl_color = QLabel()
        color_layout.addWidget(self.btn_color, 1)
        color_layout.addWidget(self.lbl_color)
        curve_form.addRow('颜色', color_row)
        self.combo_linestyle = QComboBox()
        for label, value in (
            ('实线', '-'), ('虚线', '--'), ('点划线', '-.'),
            ('点线', ':'), ('不画线', 'none'),
        ):
            self.combo_linestyle.addItem(label, value)
        curve_form.addRow('线型', self.combo_linestyle)
        self.spin_linewidth = QDoubleSpinBox()
        self.spin_linewidth.setRange(0.0, 10.0)
        self.spin_linewidth.setDecimals(2)
        self.spin_linewidth.setSingleStep(0.1)
        curve_form.addRow('线宽', self.spin_linewidth)
        self.combo_marker = QComboBox()
        for label, value in (
            ('无', None), ('圆点', 'o'), ('方块', 's'), ('上三角', '^'),
            ('下三角', 'v'), ('菱形', 'D'), ('叉号', 'x'),
            ('加号', '+'), ('星号', '*'),
        ):
            self.combo_marker.addItem(label, value)
        curve_form.addRow('数据点标记', self.combo_marker)
        self.spin_markersize = QDoubleSpinBox()
        self.spin_markersize.setRange(0.0, 30.0)
        self.spin_markersize.setDecimals(1)
        self.spin_markersize.setSingleStep(0.5)
        curve_form.addRow('标记大小', self.spin_markersize)
        curve_layout.addLayout(curve_form)
        self.btn_apply_curve = QPushButton('应用曲线设置')
        self.btn_apply_curve.clicked.connect(self._apply_curve)
        curve_layout.addWidget(self.btn_apply_curve, 0, Qt.AlignLeft)
        tabs.addTab(curve_page, '曲线')

        self.lbl_status = QLabel('')
        self.lbl_status.setObjectName('textMuted')
        layout.addWidget(self.lbl_status)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        self.btn_close = QPushButton('关闭')
        self.btn_close.clicked.connect(self.close)
        close_row.addWidget(self.btn_close)
        layout.addLayout(close_row)
        self._set_color(CHART_COLORS[0])

    # ------------------------------------------------------------------

    def reload(self):
        self._refresh_axes()
        self.lbl_status.setText('')

    def _refresh_axes(self):
        previous = self.combo_axes.currentIndex()
        self.combo_axes.blockSignals(True)
        self.combo_axes.clear()
        self._axes = plottable_axes(self.canvas.figure)
        for index, axis in enumerate(self._axes):
            self.combo_axes.addItem(_axes_label(axis, index))
        if self._axes:
            self.combo_axes.setCurrentIndex(
                min(max(previous, 0), len(self._axes) - 1)
            )
        self.combo_axes.blockSignals(False)
        self._load_axes_fields()

    def _current_axis(self):
        index = self.combo_axes.currentIndex()
        if 0 <= index < len(self._axes):
            return self._axes[index]
        return None

    def _load_axes_fields(self, *_args):
        axis = self._current_axis()
        if axis is None:
            for widget in (
                self.edit_title, self.edit_xlabel, self.edit_ylabel,
                self.edit_xmin, self.edit_xmax, self.edit_ymin, self.edit_ymax,
            ):
                widget.clear()
            self._refresh_curves()
            return
        self.edit_title.setText(axis.get_title() or '')
        self.edit_xlabel.setText(axis.get_xlabel() or '')
        self.edit_ylabel.setText(axis.get_ylabel() or '')
        xlim = axis.get_xlim()
        ylim = axis.get_ylim()
        self.edit_xmin.setText(_format_number(xlim[0]))
        self.edit_xmax.setText(_format_number(xlim[1]))
        self.edit_ymin.setText(_format_number(ylim[0]))
        self.edit_ymax.setText(_format_number(ylim[1]))
        gridlines = list(axis.get_xgridlines()) + list(axis.get_ygridlines())
        self.chk_grid.setChecked(
            bool(gridlines) and any(line.get_visible() for line in gridlines)
        )
        legend = axis.get_legend()
        self.chk_legend.setChecked(legend is not None)
        loc = _legend_location_label(legend)
        index = self.combo_legend.findText(
            _LOCATION_LABELS.get(loc, '右上')
        )
        self.combo_legend.setCurrentIndex(max(index, 0))
        self.spin_font.setValue(float(axis.title.get_fontsize()))
        self._refresh_curves()

    def _refresh_curves(self):
        previous = self.combo_curves.currentIndex()
        self.combo_curves.blockSignals(True)
        self.combo_curves.clear()
        axis = self._current_axis()
        self._lines = _data_lines(axis) if axis is not None else []
        for index, line in enumerate(self._lines):
            self.combo_curves.addItem(_line_display_label(line, index))
        if self._lines:
            self.combo_curves.setCurrentIndex(
                min(max(previous, 0), len(self._lines) - 1)
            )
        self.combo_curves.blockSignals(False)
        self._load_curve_fields()

    def _current_line(self):
        index = self.combo_curves.currentIndex()
        if 0 <= index < len(self._lines):
            return self._lines[index]
        return None

    def _load_curve_fields(self, *_args):
        line = self._current_line()
        if line is None:
            self.edit_curve_label.clear()
            return
        label = str(line.get_label() or '')
        self.edit_curve_label.setText('' if label.startswith('_') else label)
        try:
            color = line.get_color()
            self._set_color(color)
        except Exception:
            pass
        style = str(line.get_linestyle() or '-')
        if style.lower() == 'none':
            style = 'none'
        style_index = self.combo_linestyle.findData(style)
        if style_index < 0:
            style_index = 0
        self.combo_linestyle.setCurrentIndex(style_index)
        self.spin_linewidth.setValue(float(line.get_linewidth()))
        marker = line.get_marker()
        marker_index = self.combo_marker.findData(marker)
        if marker_index < 0:
            marker_index = 0
        self.combo_marker.setCurrentIndex(marker_index)
        self.spin_markersize.setValue(float(line.get_markersize()))

    def _set_color(self, color_text):
        try:
            rgba = to_rgba(color_text)
            hex_color = mpl.colors.to_hex(rgba)
        except Exception:
            hex_color = CHART_COLORS[0]
        self._curve_color = hex_color
        self.lbl_color.setText(hex_color.upper())
        qcolor = QColor(hex_color)
        text_color = '#111111' if qcolor.lightness() > 150 else '#FFFFFF'
        self.btn_color.setStyleSheet(
            f'background-color: {hex_color}; color: {text_color};'
        )

    def _pick_color(self):
        color = QColorDialog.getColor(
            QColor(self._curve_color), self, '选择曲线颜色'
        )
        if color.isValid():
            self._set_color(color.name())

    @staticmethod
    def _parse_limit(text, name):
        text = str(text or '').strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError as exc:
            raise ValueError(f'{name}不是有效数字：{text}') from exc
        if not math.isfinite(value):
            raise ValueError(f'{name}必须是有限数字')
        return value

    def _apply_axes(self):
        axis = self._current_axis()
        if axis is None:
            QMessageBox.information(self, '图表设置', '当前图没有可配置的坐标轴。')
            return
        try:
            xmin = self._parse_limit(self.edit_xmin.text(), '横轴最小值')
            xmax = self._parse_limit(self.edit_xmax.text(), '横轴最大值')
            ymin = self._parse_limit(self.edit_ymin.text(), '纵轴最小值')
            ymax = self._parse_limit(self.edit_ymax.text(), '纵轴最大值')
            if xmin is not None and xmax is not None and xmin >= xmax:
                raise ValueError('横轴最小值必须小于最大值')
            if ymin is not None and ymax is not None and ymin >= ymax:
                raise ValueError('纵轴最小值必须小于最大值')
        except ValueError as exc:
            QMessageBox.warning(self, '图表设置', str(exc))
            return
        axis.set_title(self.edit_title.text())
        axis.set_xlabel(self.edit_xlabel.text())
        axis.set_ylabel(self.edit_ylabel.text())
        if xmin is not None or xmax is not None:
            current = axis.get_xlim()
            axis.set_xlim(
                current[0] if xmin is None else xmin,
                current[1] if xmax is None else xmax,
            )
        if ymin is not None or ymax is not None:
            current = axis.get_ylim()
            axis.set_ylim(
                current[0] if ymin is None else ymin,
                current[1] if ymax is None else ymax,
            )
        axis.grid(bool(self.chk_grid.isChecked()))
        axis.set_axisbelow(True)
        if self.chk_legend.isChecked():
            from .plotting import style_axes_legend
            location = self.combo_legend.currentText()
            loc_value = 'upper right'
            for label, value in LEGEND_LOCATIONS:
                if label == location:
                    loc_value = value
                    break
            legend = style_axes_legend(axis, loc=loc_value)
            if legend is None:
                self.lbl_status.setText('当前子图没有可显示图例的曲线')
        else:
            legend = axis.get_legend()
            if legend is not None:
                legend.remove()
        size = float(self.spin_font.value())
        axis.title.set_fontsize(size)
        axis.xaxis.label.set_fontsize(size)
        axis.yaxis.label.set_fontsize(size)
        axis.tick_params(axis='both', which='major', labelsize=size)
        legend = axis.get_legend()
        if legend is not None:
            legend.prop.set_size(size)
        axis.figure.canvas.draw_idle()
        self.lbl_status.setText('已应用坐标轴设置')

    def _auto_range(self):
        axis = self._current_axis()
        if axis is None:
            return
        axis.relim()
        axis.autoscale_view()
        axis.figure.canvas.draw_idle()
        self._load_axes_fields()
        self.lbl_status.setText('已恢复自动坐标范围')

    def _apply_curve(self):
        axis = self._current_axis()
        line = self._current_line()
        if axis is None or line is None:
            QMessageBox.information(self, '图表设置', '当前子图没有可配置的曲线。')
            return
        previous_legend = axis.get_legend()
        label = self.edit_curve_label.text().strip()
        line.set_label(label if label else '_nolegend_')
        try:
            line.set_color(self._curve_color)
            line.set_linestyle(self.combo_linestyle.currentData() or '-')
            line.set_linewidth(float(self.spin_linewidth.value()))
            marker = self.combo_marker.currentData()
            line.set_marker(marker if marker else 'None')
            line.set_markersize(float(self.spin_markersize.value()))
        except Exception as exc:
            QMessageBox.warning(self, '图表设置', f'应用曲线设置失败：\n{exc}')
            return
        if previous_legend is not None or label:
            _refresh_legend_after_label_change(axis, previous_legend)
        axis.figure.canvas.draw_idle()
        self.lbl_status.setText('已应用曲线设置')


class PlotToolsDialog(QDialog):
    """容限 / 参考线 / 数据标记工具。"""

    def __init__(self, canvas, parent=None, toolbar=None):
        super().__init__(parent)
        self.setWindowTitle('绘图工具 · 容限与标记')
        self.setMinimumWidth(460)
        self.canvas = canvas
        self.toolbar = toolbar
        self._axes = []
        self._controller = ensure_overlay_controller(canvas)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.combo_axes = QComboBox()
        form.addRow('子图', self.combo_axes)
        layout.addLayout(form)

        tabs = QTabWidget()
        layout.addWidget(tabs)

        tolerance_page = QWidget()
        tolerance_layout = QVBoxLayout(tolerance_page)
        tolerance_form = QFormLayout()
        self.combo_kind = QComboBox()
        for label, value in (
            ('水平容限带（Y 轴）', ('tolerance', 'y')),
            ('垂直容限带（X 轴）', ('tolerance', 'x')),
            ('水平参考线（Y 轴）', ('reference', 'y')),
            ('垂直参考线（X 轴）', ('reference', 'x')),
        ):
            self.combo_kind.addItem(label, value)
        tolerance_form.addRow('类型', self.combo_kind)
        self.spin_center = self._number_spin()
        self.spin_upper = self._number_spin(minimum=0.0)
        self.spin_lower = self._number_spin(minimum=0.0)
        tolerance_form.addRow('标称值 / 参考线位置', self.spin_center)
        tolerance_form.addRow('上容限', self.spin_upper)
        tolerance_form.addRow('下容限', self.spin_lower)
        self.edit_label = QLineEdit('容限')
        tolerance_form.addRow('标注文字', self.edit_label)
        self.combo_color = QComboBox()
        for label, color in COLOR_CHOICES:
            self.combo_color.addItem(label, color)
        tolerance_form.addRow('颜色', self.combo_color)
        self.chk_all = QCheckBox('应用到全部子图')
        tolerance_form.addRow('范围', self.chk_all)
        tolerance_layout.addLayout(tolerance_form)
        tolerance_buttons = QHBoxLayout()
        self.btn_add_tolerance = QPushButton('添加容限 / 参考线')
        self.btn_clear_tolerance = QPushButton('清除容限与参考线')
        self.btn_add_tolerance.clicked.connect(self._add_tolerance)
        self.btn_clear_tolerance.clicked.connect(self._clear_tolerance)
        tolerance_buttons.addWidget(self.btn_add_tolerance)
        tolerance_buttons.addWidget(self.btn_clear_tolerance)
        tolerance_buttons.addStretch(1)
        tolerance_layout.addLayout(tolerance_buttons)
        tabs.addTab(tolerance_page, '容限 / 参考线')

        marker_page = QWidget()
        marker_layout = QVBoxLayout(marker_page)
        marker_form = QFormLayout()
        self.edit_marker_label = QLineEdit()
        self.edit_marker_label.setPlaceholderText('可选，留空自动编号')
        marker_form.addRow('标记说明', self.edit_marker_label)
        self.combo_marker_color = QComboBox()
        for label, color in COLOR_CHOICES:
            self.combo_marker_color.addItem(label, color)
        self.combo_marker_color.setCurrentIndex(3)
        marker_form.addRow('颜色', self.combo_marker_color)
        self.spin_marker_x = self._number_spin()
        self.spin_marker_y = self._number_spin()
        marker_form.addRow('X', self.spin_marker_x)
        marker_form.addRow('Y', self.spin_marker_y)
        marker_layout.addLayout(marker_form)
        marker_buttons = QHBoxLayout()
        self.btn_pick_marker = QPushButton('在曲线上点选添加')
        self.btn_numeric_marker = QPushButton('按数值添加')
        self.btn_clear_markers = QPushButton('清除本图标记')
        self.btn_pick_marker.clicked.connect(self._begin_pick)
        self.btn_numeric_marker.clicked.connect(self._add_numeric_marker)
        self.btn_clear_markers.clicked.connect(self._clear_markers)
        marker_buttons.addWidget(self.btn_pick_marker)
        marker_buttons.addWidget(self.btn_numeric_marker)
        marker_buttons.addWidget(self.btn_clear_markers)
        marker_buttons.addStretch(1)
        marker_layout.addLayout(marker_buttons)
        hint = QLabel(
            '“点选添加”会在工具栏中进入取点状态：把鼠标移到曲线上单击即可'
            '放置标记，右键或 Esc 取消。'
        )
        hint.setObjectName('textMuted')
        hint.setWordWrap(True)
        marker_layout.addWidget(hint)
        tabs.addTab(marker_page, '数据标记')

        bottom = QHBoxLayout()
        self.lbl_status = QLabel('')
        self.lbl_status.setObjectName('textMuted')
        bottom.addWidget(self.lbl_status, 1)
        self.btn_clear_all = QPushButton('清除全部叠加')
        self.btn_clear_all.clicked.connect(self._clear_all)
        self.btn_close = QPushButton('关闭')
        self.btn_close.clicked.connect(self.close)
        bottom.addWidget(self.btn_clear_all)
        bottom.addWidget(self.btn_close)
        layout.addLayout(bottom)

    @staticmethod
    def _number_spin(minimum=-1e12):
        spin = QDoubleSpinBox()
        spin.setRange(minimum, 1e12)
        spin.setDecimals(6)
        spin.setSingleStep(0.1)
        return spin

    def reload(self):
        self._refresh_axes()
        self.lbl_status.setText('')

    def _refresh_axes(self):
        previous = self.combo_axes.currentIndex()
        self.combo_axes.blockSignals(True)
        self.combo_axes.clear()
        self._axes = plottable_axes(self.canvas.figure)
        for index, axis in enumerate(self._axes):
            self.combo_axes.addItem(_axes_label(axis, index))
        if self._axes:
            self.combo_axes.setCurrentIndex(
                min(max(previous, 0), len(self._axes) - 1)
            )
        self.combo_axes.blockSignals(False)

    def _current_axis(self):
        index = self.combo_axes.currentIndex()
        if 0 <= index < len(self._axes):
            return self._axes[index]
        return None

    def _target_axes(self):
        if self.chk_all.isChecked():
            return list(plottable_axes(self.canvas.figure))
        axis = self._current_axis()
        return [axis] if axis is not None else []

    def _add_tolerance(self):
        axes = self._target_axes()
        if not axes:
            QMessageBox.information(self, '绘图工具', '当前图没有可用的子图。')
            return
        kind, axis_name = self.combo_kind.currentData()
        color = self.combo_color.currentData() or CHART_COLORS[3]
        label = self.edit_label.text().strip() or (
            '容限' if kind == 'tolerance' else '参考线'
        )
        try:
            for axis in axes:
                if kind == 'tolerance':
                    add_tolerance(
                        axis,
                        center=self.spin_center.value(),
                        upper=self.spin_upper.value(),
                        lower=self.spin_lower.value(),
                        axis_name=axis_name,
                        label=label,
                        color=color,
                    )
                else:
                    add_reference_line(
                        axis,
                        value=self.spin_center.value(),
                        axis_name=axis_name,
                        label=label,
                        color=color,
                    )
        except ValueError as exc:
            QMessageBox.warning(self, '绘图工具', str(exc))
            return
        self.lbl_status.setText(f'已添加到 {len(axes)} 个子图')

    def _clear_tolerance(self):
        removed = clear_overlays(self.canvas.figure, ('tolerance', 'reference'))
        self.canvas.draw_idle()
        self.lbl_status.setText(f'已清除容限/参考线（{removed} 个图元）')

    def _begin_pick(self):
        if self.toolbar is not None:
            self.toolbar.clear_nav_mode()
        label = self.edit_marker_label.text().strip()
        self._controller.begin_pick(
            label=label,
            callback=lambda point: self.lbl_status.setText(
                f'已添加标记：X={_format_number(point.x)}，'
                f'Y={_format_number(point.y)}'
            ),
        )
        self.hide()

    def _add_numeric_marker(self):
        axis = self._current_axis()
        if axis is None:
            QMessageBox.information(self, '绘图工具', '请先选择子图。')
            return
        color = self.combo_marker_color.currentData() or CHART_COLORS[0]
        label = self.edit_marker_label.text().strip()
        try:
            self._controller.add_marker(
                axis,
                self.spin_marker_x.value(),
                self.spin_marker_y.value(),
                label=label,
                color=color,
            )
        except ValueError as exc:
            QMessageBox.warning(self, '绘图工具', str(exc))
            return
        self.lbl_status.setText('已添加数值标记')

    def _clear_markers(self):
        removed = clear_overlays(self.canvas.figure, ('marker',))
        self._controller._marker_counter = 0
        self.canvas.draw_idle()
        self.lbl_status.setText(f'已清除标记（{removed} 个图元）')

    def _clear_all(self):
        removed = clear_overlays(self.canvas.figure)
        self._controller._marker_counter = 0
        self.canvas.draw_idle()
        self.lbl_status.setText(f'已清除全部叠加（{removed} 个图元）')


# ---------------------------------------------------------------------------
# 中文导航工具栏
# ---------------------------------------------------------------------------


_FILE_TYPE_LABELS = {
    'png': 'PNG 图片',
    'pdf': 'PDF 文档',
    'svg': 'SVG 矢量图',
    'svgz': 'SVG 压缩矢量图',
    'eps': 'EPS 矢量图',
    'ps': 'PS 文档',
    'jpeg': 'JPEG 图片',
    'jpg': 'JPEG 图片',
    'tif': 'TIFF 图片',
    'tiff': 'TIFF 图片',
    'webp': 'WebP 图片',
    'bmp': 'BMP 图片',
    'gif': 'GIF 图片',
    'pgf': 'PGF 矢量图',
    'raw': 'RAW 数据',
    'rgba': 'RGBA 数据',
}


def _filetype_label(name):
    return _FILE_TYPE_LABELS.get(str(name).lower(), str(name))


def _make_chart_toolbar_class():
    from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT

    class ChartNavigationToolbar(NavigationToolbar2QT):
        """在 matplotlib 导航栏上替换英文弹窗并追加“绘图工具”。"""

        def __init__(self, canvas, parent=None):
            super().__init__(canvas, parent)
            self._plot_tools_dialog = None
            self._plot_settings_dialog = None
            self.tools_action = self.addAction('绘图工具', self.show_plot_tools)
            self.tools_action.setToolTip(
                '添加容限带、参考线与数据标记（鼠标悬停曲线可读数值）'
            )
            self.tools_action.setObjectName('chartToolsAction')

        def clear_nav_mode(self):
            """取消缩放/平移模式，避免与取点标记冲突。"""
            for name in ('pan', 'zoom'):
                action = getattr(self, '_actions', {}).get(name)
                if action is not None and action.isChecked():
                    action.trigger()

        def _dialog_parent(self):
            return self.parentWidget() or self.window()

        def edit_parameters(self):
            axes = plottable_axes(self.canvas.figure)
            if not axes:
                QMessageBox.warning(
                    self._dialog_parent(), '图表设置',
                    '当前图没有可配置的坐标轴。'
                )
                return
            dialog = self._plot_settings_dialog
            if dialog is None:
                dialog = PlotSettingsDialog(
                    self.canvas, self._dialog_parent()
                )
                self._plot_settings_dialog = dialog
            dialog.reload()
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        def configure_subplots(self):
            dialog = getattr(self, '_subplot_dialog', None)
            if dialog is None:
                dialog = SubplotMarginsDialog(
                    self.canvas.figure, self._dialog_parent()
                )
                self._subplot_dialog = dialog
            dialog.update_from_current_subplotpars()
            dialog.setModal(True)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        def show_plot_tools(self):
            dialog = self._plot_tools_dialog
            if dialog is None:
                dialog = PlotToolsDialog(
                    self.canvas, self._dialog_parent(), toolbar=self
                )
                self._plot_tools_dialog = dialog
            dialog.reload()
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        def save_figure(self, *args):
            del args
            figure = self.canvas.figure
            filetypes = self.canvas.get_supported_filetypes_grouped()
            sorted_filetypes = sorted(filetypes.items())
            default_filetype = self.canvas.get_default_filetype()
            startpath = os.path.expanduser(mpl.rcParams['savefig.directory'])
            start = os.path.join(startpath, self.canvas.get_default_filename())
            filters = []
            selected_filter = None
            for name, exts in sorted_filetypes:
                ext_list = ' '.join(f'*.{ext}' for ext in exts)
                filter_text = f'{_filetype_label(name)} ({ext_list})'
                if default_filetype in exts:
                    selected_filter = filter_text
                filters.append(filter_text)
            filename, _selected = QFileDialog.getSaveFileName(
                self._dialog_parent(),
                '保存图片',
                start,
                ';;'.join(filters),
                selected_filter,
            )
            if not filename:
                return
            if startpath:
                mpl.rcParams['savefig.directory'] = os.path.dirname(filename)
            try:
                with hover_artifacts_hidden(figure):
                    figure.savefig(filename)
            except Exception as exc:
                QMessageBox.critical(
                    self._dialog_parent(), '保存图片失败',
                    f'无法保存图片：\n{exc}'
                )

    return ChartNavigationToolbar


_TOOLBAR_CLASS = None


def chart_navigation_toolbar_class():
    global _TOOLBAR_CLASS
    if _TOOLBAR_CLASS is None:
        _TOOLBAR_CLASS = _make_chart_toolbar_class()
    return _TOOLBAR_CLASS


__all__ = [
    'ChartOverlayController',
    'HoverInspector',
    'HoverPoint',
    'OVERLAY_PREFIX',
    'PlotSettingsDialog',
    'PlotToolsDialog',
    'SubplotMarginsDialog',
    'add_marker',
    'add_reference_line',
    'add_tolerance',
    'chart_navigation_toolbar_class',
    'clear_overlays',
    'ensure_overlay_controller',
    'find_nearest_line_point',
    'hover_artifacts_hidden',
    'install_hover_inspector',
    'plottable_axes',
]
