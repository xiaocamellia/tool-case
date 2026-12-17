"""Shared Matplotlib canvas and figure-format helpers (legend, font, size, naming).

样式双 profile（方案 A · 步骤 ①）：
- 屏幕预览：全局 UI rcParams（``run.configure_matplotlib``）
- 导出：``paper_style()`` 上下文内重绘 + savefig（icarus paperfig chrome）
面板不得手写字号/线宽/rcParams 字面量，一律走本模块与 ``app_config``。
"""
from __future__ import annotations

import os
from contextlib import contextmanager

import numpy as np
from matplotlib import rc_context
from matplotlib.artist import Artist
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Circle
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.transforms import IdentityTransform

from .app_config import (
    DRAW_MODE_LABELS,
    DRAW_MODE_LINE,
    DRAW_MODE_LINE_MARKER,
    DRAW_MODE_SCATTER,
    PAPER_RC_PARAMS,
    UI_RC_PARAMS,
    get_style_params,
)
from .logger import get_logger

logger = get_logger('plotting')

# 图片尺寸预设（宽、高，单位英寸）
FIG_SIZE_PRESETS = {
    '默认': (11.0, 6.8),
    '窄幅': (8.0, 5.0),
    '宽幅': (14.0, 8.5),
    '方形': (9.0, 9.0),
    '紧凑': (7.2, 4.2),
}

#: 新建绘图页的默认尺寸档：紧凑档与旧项目出图观感一致。
DEFAULT_FIG_PRESET = '紧凑'

# 纵横比预设：None 表示沿用预设尺寸自带比例
ASPECT_PRESETS = {
    '自动': None,
    '4:3': 4 / 3,
    '16:9': 16 / 9,
    '1:1': 1.0,
}

# 导出宽度预设（厘米）：None 表示跟随绘图尺寸
EXPORT_WIDTH_PRESETS_CM = {
    '跟随绘图尺寸': None,
    '12 cm': 12.0,
    '16 cm': 16.0,
    '20 cm': 20.0,
    '24 cm': 24.0,
}

LEGEND_FONT_SIZE = 8.0  # 预览图例；导出走 paper rc 的 legend.fontsize
_SERIES_LABEL_STEM_LIMIT = 16


@contextmanager
def paper_style():
    """论文导出样式上下文（临时覆盖 rcParams，退出后恢复）。"""
    with rc_context(rc=dict(PAPER_RC_PARAMS)):
        yield


@contextmanager
def ui_style():
    """屏幕预览样式上下文（与全局 UI rcParams 同源）。"""
    with rc_context(rc=dict(UI_RC_PARAMS)):
        yield


@contextmanager
def style_profile(profile: str = 'ui'):
    """按 ``'ui'`` / ``'paper'`` 切换样式 profile。"""
    with rc_context(rc=get_style_params(profile)):
        yield


def savefig_paper(figure, filepath, dpi=None, **kwargs):
    """在 paper_style 下导出（不改全局 rcParams）。

    注意：rc_context 只影响 savefig 时仍读取 rc 的属性（如部分文本布局）；
    **已绘制 artist 的字号/线宽在绘制时已固化**。因此导出前应在
    ``paper_style()`` 内先 ``redraw`` 再调用本函数；若 figure 已按
    paper 重绘，本函数仅负责参数与落盘。
    """
    rc = dict(PAPER_RC_PARAMS)
    if dpi is not None:
        rc['savefig.dpi'] = dpi
    kwargs.setdefault('bbox_inches', 'tight')
    kwargs.setdefault('facecolor', 'white')
    kwargs.setdefault('edgecolor', 'none')
    with rc_context(rc=rc):
        from .chart_interaction import hover_artifacts_hidden
        with hover_artifacts_hidden(figure):
            figure.savefig(filepath, **kwargs)


# 兜底色（仅在 rc 为 'auto'/None 时生效）：墨色打印兜底，不进 UI 令牌体系
def _safe_color(value, fallback='#1A1A1A'):
    """rc 中 color 可能为 'auto'，不能直接喂给 set_* color=。"""
    if value is None or (isinstance(value, str) and value == 'auto'):
        return fallback
    return value


def restyle_axes_from_rc(ax):
    """把**当前 rcParams** 的字号/颜色/chrome 刷到已存在的 axes 上。

    用于「figure 已画完、导出前才切 paper_style」的路径：
    显式传入的 fontsize 在绘制时已固化，rc_context 不会改它们。
    """
    import matplotlib as mpl
    rp = mpl.rcParams
    title = ax.get_title()
    if title:
        ax.set_title(
            title,
            fontsize=rp['axes.titlesize'],
            fontweight=rp.get('axes.titleweight', 'normal'),
            # 兜底色 #111111：rc 缺省时的标题墨色（打印/论文观感），不进 UI 令牌
            color=_safe_color(rp.get('axes.titlecolor', rp['text.color']),
                              _safe_color(rp['text.color'], '#111111')),
        )
    if ax.get_xlabel():
        ax.set_xlabel(ax.get_xlabel(), fontsize=rp['axes.labelsize'],
                      color=_safe_color(rp['axes.labelcolor']))
    if ax.get_ylabel():
        ax.set_ylabel(ax.get_ylabel(), fontsize=rp['axes.labelsize'],
                      color=_safe_color(rp['axes.labelcolor']))
    for axis in (ax.xaxis, ax.yaxis):
        tick_size = rp['xtick.labelsize'] if axis is ax.xaxis else rp['ytick.labelsize']
        tick_color = _safe_color(rp['xtick.color'] if axis is ax.xaxis else rp['ytick.color'])
        tick_dir = rp['xtick.direction'] if axis is ax.xaxis else rp['ytick.direction']
        tick_major = rp['xtick.major.size'] if axis is ax.xaxis else rp['ytick.major.size']
        for label in axis.get_ticklabels():
            label.set_fontsize(tick_size)
            label.set_color(tick_color)
        axis.set_tick_params(direction=tick_dir, size=tick_major,
                             color=tick_color)
    for side in ('top', 'right', 'bottom', 'left'):
        spine = ax.spines.get(side)
        if spine is None:
            continue
        spine.set_visible(bool(rp.get(f'axes.spines.{side}', side not in ('top', 'right'))))
        if spine.get_visible():
            # 兜底色 #3A3A3A：rc 的 axes.edgecolor 为 'auto' 时的轴线灰，不进 UI 令牌
            spine.set_color(_safe_color(rp['axes.edgecolor'], '#3A3A3A'))
            spine.set_linewidth(rp['axes.linewidth'])
    legend = ax.get_legend()
    if legend is not None:
        legend.prop.set_size(rp['legend.fontsize'])
        legend.set_frameon(bool(rp['legend.frameon']))
        if rp['legend.frameon']:
            frame = legend.get_frame()
            frame.set_facecolor(_safe_color(rp['legend.facecolor'], 'white'))
            # 兜底色 #CCCCCC：rc 图例边框为 'auto' 时的打印浅灰，不进 UI 令牌
            frame.set_edgecolor(_safe_color(rp['legend.edgecolor'], '#CCCCCC'))
            frame.set_alpha(float(rp['legend.framealpha']))
    for line in ax.lines:
        lw = float(line.get_linewidth())
        if lw >= 1.0:
            line.set_linewidth(max(rp['lines.linewidth'] * (lw / 1.4), 0.8))
    if bool(rp['axes.grid']):
        ax.grid(
            True,
            linestyle=rp['grid.linestyle'],
            alpha=rp['grid.alpha'],
            # 兜底色 #C2C2C2：rc 的 grid.color 为 'auto' 时的网格浅灰，不进 UI 令牌
            color=_safe_color(rp['grid.color'], '#C2C2C2'),
            linewidth=rp['grid.linewidth'],
        )
        ax.set_axisbelow(bool(rp.get('axes.axisbelow', True)))


def restyle_figure_from_rc(figure):
    """按当前 rc 刷新 figure 内全部 axes（导出前在 paper_style 内调用）。"""
    for ax in figure.axes:
        # colorbar 等非数据轴可能没有 title 语义，仍安全
        try:
            restyle_axes_from_rc(ax)
        except Exception as exc:
            # 单个 axes 刷新失败属可容忍降级（colorbar/非标准轴），不中断导出
            logger.debug('刷新 axes 样式失败，已跳过该轴：%s', type(exc).__name__)
            continue
    return figure


def export_figure(figure, filepath, dpi=600, profile='paper'):
    """统一导出入口：按 profile 刷样式后 savefig。"""
    ctx = paper_style if profile == 'paper' else ui_style
    with ctx():
        restyle_figure_from_rc(figure)
        rc = get_style_params(profile)
        if dpi is not None:
            pass  # dpi 走参数
        from .chart_interaction import hover_artifacts_hidden
        with hover_artifacts_hidden(figure):
            figure.savefig(
                filepath,
                dpi=dpi if dpi is not None else rc.get('savefig.dpi', 600),
                bbox_inches='tight',
                facecolor='white',
                edgecolor='none',
            )


def compact_series_label(file_label, col_name):
    """紧凑图例标签：文件主名 | 字段名（不带采样区间，避免图例过大遮挡）。"""
    stem = os.path.splitext(os.path.basename(str(file_label)))[0] or str(file_label)
    if len(stem) > _SERIES_LABEL_STEM_LIMIT:
        stem = stem[:_SERIES_LABEL_STEM_LIMIT - 1] + '…'
    return f'{stem} | {col_name}'


def default_export_basename(file_label, col_names):
    """导出图默认文件名：数据文件名 + 字段名。"""
    stem = os.path.splitext(os.path.basename(str(file_label)))[0] or 'plot'
    cols = [str(c) for c in col_names if str(c).strip()]
    name = '_'.join([stem] + cols) if cols else stem
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, '_')
    name = name.strip(' .')
    if len(name) > 120:
        name = name[:120]
    return name or 'plot'


def style_axis_ticks(ax):
    """主刻度可读性：稀疏化 + 大数 k 缩写（175000 → 175k）。

    实测密集采样点轴默认刻度挤成一片、Y 轴只给 -2000/0/2000 三档
    不利于密集波形读数。
    """
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    ax.xaxis.set_major_locator(MaxNLocator(nbins=8))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=7))

    def _fmt(value, _pos):
        if abs(value) >= 1000:
            return f'{value / 1000:g}k'
        return f'{value:g}'

    ax.xaxis.set_major_formatter(FuncFormatter(_fmt))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f'{v:g}'))


def style_axes_legend(ax, fontsize=None, loc='upper right'):
    """统一图例样式。默认置于**图区右上角内侧**：不占用绘图区外的横向空间，
    避免多子图时图例挤占相邻子图的内容展示区；显式传 ``loc`` 可改到其他位置。

    ``fontsize=None`` 时跟随当前 rcParams（预览 UI / 导出 paper 各自的
    legend.fontsize），面板不再传字面字号。颜色来自 rc，不写字面色值。
    """
    handles, labels = ax.get_legend_handles_labels()
    if not handles:
        return None
    legend = ax.get_legend()
    if legend is not None:
        legend.remove()
    kwargs = {'loc': loc, 'frameon': False}
    if fontsize is not None:
        kwargs['fontsize'] = fontsize
    legend = ax.legend(handles, labels, **kwargs)
    return legend


def plot_values(
    ax,
    values,
    label,
    color,
    linestyle='-',
    start=1,
    draw_mode=DRAW_MODE_LINE,
    marker_size=None,
    x_values=None,
):
    """把一条数值序列画到指定轴。

    ``draw_mode`` 控制绘制方式：

    * ``'line'``（默认）：折线，保持既有行为；
    * ``'scatter'``：散点，仅画数据点，不连线；
    * ``'line_marker'``：折线 + 数据点标记。

    横坐标默认按数据序列序号（从 1 起，与旧项目一致）；传入 ``x_values``
    时改用该数据列作为横坐标（例如「功率随距离变化」），长度不一致时
    按较短的一侧对齐。

    散点沿用 ``ax.plot`` 的 Line2D（而非 ``ax.scatter``），这样悬停读数、
    图表设置（线型/标记/大小）、子图分配与统计都无需改动即可继续工作。

    ``marker_size`` 为标记大小（pt）；``None`` 时跟随当前样式档的
    ``lines.markersize``。只负责“把数据画上去”；字号/线宽/网格全部交给
    当前样式档（``style_profile``）与 :func:`finish_axis_style`。
    """
    values = np.asarray(values, dtype=float)
    if x_values is None:
        x = np.arange(int(start), int(start) + len(values))
    else:
        x = np.asarray(x_values, dtype=float).ravel()
        values = values.ravel()
        count = min(x.size, values.size)
        if count != x.size or count != values.size:
            x = x[:count]
            values = values[:count]
    mode = str(draw_mode or DRAW_MODE_LINE).strip().lower()
    if mode not in DRAW_MODE_LABELS:
        mode = DRAW_MODE_LINE
    plot_linestyle = linestyle
    marker = 'None'
    if mode == DRAW_MODE_SCATTER:
        plot_linestyle = 'None'
        marker = 'o'
    elif mode == DRAW_MODE_LINE_MARKER:
        marker = 'o'
    marker_kwargs = {}
    if marker != 'None':
        marker_kwargs['marker'] = marker
        if marker_size is not None:
            try:
                size = float(marker_size)
            except (TypeError, ValueError):
                size = 0.0
            if size > 0:
                marker_kwargs['markersize'] = size
    line = ax.plot(
        x,
        values,
        color=color,
        linestyle=plot_linestyle,
        label=label,
        antialiased=True,
        **marker_kwargs,
    )
    return line


def finish_axis_style(ax, *, grid=True, xlabel='数据序列', ylabel='数值',
                      legend=True, legend_loc='upper right'):
    """统一坐标轴收尾：网格、边距、刻度、图例、轴标签。

    图例默认置于图区右上角内侧，避免挤占内容展示区；
    无边框样式由当前 rc（紧凑档 ``legend.frameon=False``）决定。
    """
    ax.grid(bool(grid))
    ax.margins(x=0.01)
    style_axis_ticks(ax)
    if xlabel:
        ax.set_xlabel(xlabel)
    if ylabel:
        ax.set_ylabel(ylabel)
    if legend:
        handles, _labels = ax.get_legend_handles_labels()
        if handles:
            style_axes_legend(ax, loc=legend_loc)


def resolve_figure_size(preset_name='默认', aspect_name='自动'):
    """返回 (宽, 高) 英寸；纵横比预设优先于预设尺寸自带比例。"""
    width, height = FIG_SIZE_PRESETS.get(preset_name, FIG_SIZE_PRESETS['默认'])
    aspect = ASPECT_PRESETS.get(aspect_name, None)
    if aspect:
        height = width / aspect
    return width, height


def apply_figure_size(figure, preset_name='默认', aspect_name='自动'):
    width, height = resolve_figure_size(preset_name, aspect_name)
    figure.set_size_inches(width, height, forward=True)
    return width, height


def scaled_size_for_width(figure, width_cm):
    """按目标宽度（厘米）缩放当前图形，保持纵横比。"""
    width_in = width_cm / 2.54
    current_w, current_h = figure.get_size_inches()
    if current_w <= 0:
        return width_in, width_in
    scale = width_in / current_w
    return width_in, current_h * scale


class MatplotlibCanvas(FigureCanvas):
    """Embedded matplotlib canvas.

    默认单轴 ``axes``（步骤 ② 起可通过 ``setup_axes`` 换成 GridSpec 多轴；
    在此之前保持与旧代码兼容的 ``.axes`` 属性）。
    """

    def __init__(self, parent=None, nrows: int = 1, ncols: int = 1,
                 sharex: bool = False, sharey: bool = False):
        self.figure = Figure(figsize=FIG_SIZE_PRESETS['默认'], dpi=160, facecolor='white')
        self._nrows = max(1, int(nrows))
        self._ncols = max(1, int(ncols))
        self._sharex = bool(sharex)
        self._sharey = bool(sharey)
        self._axes_list = []
        self.axes = None
        self._build_axes_grid()
        super().__init__(self.figure)
        self.setParent(parent)
        # 所有数据绘图页共用悬停读数（与图表工具栏的安装幂等）。
        from .chart_interaction import install_hover_inspector
        install_hover_inspector(self)
        self.figure.tight_layout(pad=1.2)
        # 初始态即空态：否则 matplotlib 会画出 0.0~1.0 占位刻度，
        # 被误读成"已有数据"（评审 P0#1）。
        mark_empty(self)

    def resizeEvent(self, event):
        """画布尺寸变化后重排边距，避免刻度标签贴边被裁（实测顶格 "2.0" 显示为 ".0"）。"""
        super().resizeEvent(event)
        self.figure.tight_layout(pad=1.2)
        self.draw_idle()

    @property
    def axes_list(self):
        """按行优先顺序的全部子图轴。"""
        return list(self._axes_list)

    @property
    def layout_shape(self):
        return (self._nrows, self._ncols)

    def _build_axes_grid(self):
        self.figure.clear()
        self._axes_list = []
        if self._nrows == 1 and self._ncols == 1:
            ax = self.figure.add_subplot(111)
            self._axes_list = [ax]
            self.axes = ax
            return
        share_kw = {}
        if self._sharex:
            share_kw['sharex'] = True
        if self._sharey:
            share_kw['sharey'] = True
        # matplotlib subplots(sharex=True) 在 True 时共享；False 时不传
        if self._sharex and self._sharey:
            axes = self.figure.subplots(self._nrows, self._ncols, sharex=True, sharey=True)
        elif self._sharex:
            axes = self.figure.subplots(self._nrows, self._ncols, sharex=True)
        elif self._sharey:
            axes = self.figure.subplots(self._nrows, self._ncols, sharey=True)
        else:
            axes = self.figure.subplots(self._nrows, self._ncols)
        flat = np.atleast_1d(axes).ravel().tolist()
        self._axes_list = flat
        # 兼容旧代码：.axes 指向左上角（或第一格），多轴时另用 axes_list
        self.axes = flat[0]

    def setup_axes(self, nrows: int = 1, ncols: int = 1,
                   sharex: bool = False, sharey: bool = False):
        """重建子图网格；返回 axes_list。布局或共享轴变化时调用。"""
        nrows = max(1, int(nrows))
        ncols = max(1, int(ncols))
        sharex = bool(sharex)
        sharey = bool(sharey)
        if (nrows, ncols, sharex, sharey) == (
            self._nrows, self._ncols, self._sharex, self._sharey
        ) and self._axes_list:
            return self.axes_list
        self._nrows, self._ncols = nrows, ncols
        self._sharex, self._sharey = sharex, sharey
        self._build_axes_grid()
        self.figure.tight_layout(pad=1.2)
        self.draw_idle()
        return self.axes_list

    @property
    def share_flags(self):
        return (self._sharex, self._sharey)

    def clear_all_axes(self):
        mark_empty(self)


class _EmptyEmblemArtist(Artist):
    """空态坐标轴中央的极简雷达同心圆徽记（屏幕像素坐标，随窗口缩放）。"""

    _RING = '#D5DFEA'
    _ACCENT = '#8FB0C8'

    def __init__(self, ax, *, y_fraction=0.60, radius_fraction=0.11):
        super().__init__()
        self._ax = ax
        self._y_fraction = float(y_fraction)
        self._radius_fraction = float(radius_fraction)
        self.set_zorder(0)

    def draw(self, renderer):
        if not self.get_visible():
            return
        bbox = self._ax.bbox
        if bbox.width <= 0 or bbox.height <= 0:
            return
        cx = bbox.x0 + bbox.width * 0.5
        cy = bbox.y0 + bbox.height * self._y_fraction
        radius = min(bbox.width, bbox.height) * self._radius_fraction
        figure = self.get_figure()
        for factor, width in ((1.0, 1.0), (0.64, 1.0), (0.32, 1.0)):
            ring = Circle(
                (cx, cy), radius * factor,
                transform=IdentityTransform(),
                fill=False, edgecolor=self._RING, linewidth=width,
                clip_on=False,
            )
            ring.set_figure(figure)
            ring.draw(renderer)
        import math
        angle = math.radians(38.0)
        sweep = Line2D(
            [cx, cx + radius * math.cos(angle)],
            [cy, cy + radius * math.sin(angle)],
            transform=IdentityTransform(),
            color=self._ACCENT, linewidth=1.5,
            solid_capstyle='round', clip_on=False,
        )
        sweep.set_figure(figure)
        sweep.draw(renderer)
        dot_radius = max(1.6, min(bbox.width, bbox.height) * 0.008)
        for dx, dy, dot_radius, color in (
            (0.0, 0.0, dot_radius, self._ACCENT),
            (-0.18 * radius, 0.18 * radius, dot_radius * 0.62, '#B9CDDC'),
        ):
            dot = Circle(
                (cx + dx, cy + dy), dot_radius,
                transform=IdentityTransform(),
                fill=True, edgecolor='none', facecolor=color,
                clip_on=False,
            )
            dot.set_figure(figure)
            dot.draw(renderer)


def draw_empty_state_emblem(ax, *, text_y=0.36):
    """给空态坐标轴加雷达徽记并把提示文字下移（统一空态视觉语言）。"""
    emblem = _EmptyEmblemArtist(ax)
    ax.add_artist(emblem)
    return text_y


def mark_empty(canvas, message='暂无数据 · 请先加载数据集'):
    """把画布置为空态：隐藏刻度与边框 + 居中提示。

    只 ax.clear() 时 matplotlib 会保留默认 0.0~1.0 刻度，容易被误读成
    "已经有数据、只是很小"。空态必须显式去掉坐标轴（评审报告 P0#1）。
    """
    axes_list = list(getattr(canvas, 'axes_list', None) or [getattr(canvas, 'axes', None)])
    for ax in axes_list:
        if ax is None:
            continue
        ax.clear()
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)
        draw_empty_state_emblem(ax)
        ax.text(0.5, 0.36, message, ha='center', va='center',
                transform=ax.transAxes, color='#8592A2', fontsize=12)
    canvas.draw_idle()

class PlotLinker:
    """跨 Figure 页签同步 xlim/ylim（联动开/关可选）。

    同图 sharex/sharey 由 matplotlib 原生处理；本类只管跨 Figure，
    用 ``_syncing`` 防止回调递归。
    """

    def __init__(self):
        self._canvases = []
        self._enabled = False
        self._syncing = False
        self._callbacks = {}

    @property
    def enabled(self):
        return self._enabled

    def set_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            for c in list(self._canvases):
                self._attach_canvas(c)
        else:
            self._detach_all()

    def register(self, canvas):
        if canvas is None or any(c is canvas for c in self._canvases):
            return
        self._canvases.append(canvas)
        if self._enabled:
            self._attach_canvas(canvas)

    def unregister(self, canvas):
        self._detach_canvas(canvas)
        self._canvases = [c for c in self._canvases if c is not canvas]

    def clear(self):
        self._detach_all()
        self._canvases = []

    def _iter_axes(self, canvas):
        axes_list = getattr(canvas, 'axes_list', None)
        if axes_list:
            for ax in axes_list:
                if ax is not None:
                    yield ax
        else:
            ax = getattr(canvas, 'axes', None)
            if ax is not None:
                yield ax

    def _attach_canvas(self, canvas):
        for ax in self._iter_axes(canvas):
            key = id(ax)
            if key in self._callbacks:
                continue

            def on_xlim(changed_ax):
                self._propagate('x', changed_ax)

            def on_ylim(changed_ax):
                self._propagate('y', changed_ax)

            cx = ax.callbacks.connect('xlim_changed', on_xlim)
            cy = ax.callbacks.connect('ylim_changed', on_ylim)

            def _disconnect(cx=cx, cy=cy, ax=ax):
                try:
                    ax.callbacks.disconnect(cx)
                    ax.callbacks.disconnect(cy)
                except Exception as exc:
                    # 断开回调是销毁期尽力而为的清理，失败不影响后续流程
                    logger.debug(
                        '断开坐标轴回调失败，已忽略：%s', type(exc).__name__
                    )
                    pass

            self._callbacks[key] = _disconnect

    def _detach_canvas(self, canvas):
        for ax in self._iter_axes(canvas):
            disconnect = self._callbacks.pop(id(ax), None)
            if disconnect:
                disconnect()

    def _detach_all(self):
        for disconnect in list(self._callbacks.values()):
            try:
                disconnect()
            except Exception as exc:
                # 批量解绑同属销毁期清理，单条失败不应阻断其余回调
                logger.debug(
                    '批量断开绘图回调失败，已忽略：%s', type(exc).__name__
                )
                pass
        self._callbacks.clear()

    def _propagate(self, axis: str, source_ax):
        if not self._enabled or self._syncing:
            return
        self._syncing = True
        try:
            if axis == 'x':
                lo, hi = source_ax.get_xlim()
            else:
                lo, hi = source_ax.get_ylim()
            for canvas in self._canvases:
                for ax in self._iter_axes(canvas):
                    if ax is source_ax:
                        continue
                    if axis == 'x':
                        if ax.get_xlim() != (lo, hi):
                            ax.set_xlim(lo, hi)
                    else:
                        if ax.get_ylim() != (lo, hi):
                            ax.set_ylim(lo, hi)
                canvas.draw_idle()
        finally:
            self._syncing = False


# 进程内单例：各绘图页共用
PLOT_LINKER = PlotLinker()
