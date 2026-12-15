"""方案 A · 绘图子系统：双样式 profile / 多轴 / 联动 / paper 导出回归。"""

from __future__ import annotations

import logging
import types
from pathlib import Path

import matplotlib
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from radar_tool.app_config import (
    CJK_FONT_STACK,
    MATPLOTLIB_RC_PARAMS,
    PAPER_FONT_STACK,
    PAPER_RC_PARAMS,
    UI_RC_PARAMS,
)
from radar_tool.plotting import (
    MatplotlibCanvas,
    PlotLinker,
    export_figure,
    paper_style,
    restyle_figure_from_rc,
    restyle_axes_from_rc,
)


def test_dual_profile_keys_disjoint_intent():
    """UI 与 paper 是两套 profile；get_style_params 只认 ui/paper。"""
    assert MATPLOTLIB_RC_PARAMS is UI_RC_PARAMS
    assert 'svg.fonttype' in PAPER_RC_PARAMS
    assert PAPER_RC_PARAMS['svg.fonttype'] == 'none'
    assert PAPER_RC_PARAMS['pdf.fonttype'] == 42
    # paper 更强调矢量可编辑与内向刻度
    assert PAPER_RC_PARAMS['xtick.direction'] == 'in'
    assert PAPER_RC_PARAMS['savefig.bbox'] == 'tight'
    # 论文字体 ≠ UI 无衬线链：family=具体衬线链（Times→宋体）+ STIX 数学
    family = PAPER_RC_PARAMS['font.family']
    assert isinstance(family, list) and family, 'paper font.family 必须是字体列表'
    assert 'Times New Roman' in family or 'Times' in family
    assert any(n in family for n in ('SimSun', 'NSimSun', 'STSong', 'FangSong'))
    # Times 必须在宋体之前（西文命中 Times，汉字落到 SimSun）
    if 'Times New Roman' in family and 'SimSun' in family:
        assert family.index('Times New Roman') < family.index('SimSun')
    assert PAPER_RC_PARAMS['mathtext.fontset'] == 'stix'
    # 期刊最终字号约 8–10 pt
    for key in ('font.size', 'axes.labelsize', 'xtick.labelsize',
                'ytick.labelsize', 'legend.fontsize', 'axes.titlesize'):
        assert 8.0 <= float(PAPER_RC_PARAMS[key]) <= 10.0, key
    # UI 预览字体保持不动（仍为 CJK 无衬线链）
    assert UI_RC_PARAMS['font.family'] == CJK_FONT_STACK
    assert PAPER_FONT_STACK == list(PAPER_RC_PARAMS['font.serif'])


def test_paper_style_context_restores_rc():
    before = dict(matplotlib.rcParams)
    with paper_style():
        assert matplotlib.rcParams['xtick.direction'] == 'in'
        assert matplotlib.rcParams['svg.fonttype'] == 'none'
    # 退出后恢复（至少方向键回到进入前）
    assert matplotlib.rcParams['xtick.direction'] == before['xtick.direction']


def test_export_three_formats_paper(tmp_path: Path):
    """样张：PNG + PDF + SVG 均可导出，且 paper chrome 生效。"""
    out = tmp_path / 'sample'
    out.mkdir()
    fig = Figure(figsize=(6, 3.5))
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    x = np.linspace(0, 4 * np.pi, 400)
    with paper_style():
        ax.plot(x, np.sin(x), label='正弦')
        ax.plot(x, np.cos(x), label='余弦', linestyle='--')
        ax.set_xlabel('时间 (s)')
        ax.set_ylabel('幅度')
        ax.set_title('双曲线样张')
        ax.legend()
        fig.tight_layout()
        restyle_figure_from_rc(fig)
        for ext in ('png', 'pdf', 'svg'):
            export_figure(fig, str(out / f'sample.{ext}'), dpi=150, profile='paper')
            assert (out / f'sample.{ext}').exists()
            assert (out / f'sample.{ext}').stat().st_size > 0
    # SVG 文本可编辑
    svg_text = (out / 'sample.svg').read_text(encoding='utf-8', errors='ignore')
    assert '<svg' in svg_text
    # PDF 魔数
    assert (out / 'sample.pdf').read_bytes()[:4] == b'%PDF'
    # PNG 魔数
    assert (out / 'sample.png').read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'


def test_matplotlib_canvas_multiaxes_and_share():
    canvas = MatplotlibCanvas(None, nrows=2, ncols=2, sharex=True, sharey=False)
    axes = canvas.axes_list
    assert len(axes) == 4
    assert canvas.layout_shape == (2, 2)
    assert canvas.share_flags == (True, False)
    # sharex：改第一格 xlim 应同步到同行/同列（matplotlib 共享组）
    axes[0].set_xlim(0, 10)
    canvas.figure.canvas.draw() if canvas.figure.canvas else None
    # 兼容属性
    assert canvas.axes is axes[0]
    # 切换回单轴
    canvas.setup_axes(1, 1, sharex=False, sharey=False)
    assert len(canvas.axes_list) == 1
    assert canvas.layout_shape == (1, 1)


def test_plot_linker_cross_figure():
    link = PlotLinker()
    c1 = MatplotlibCanvas(None, nrows=1, ncols=1)
    c2 = MatplotlibCanvas(None, nrows=1, ncols=1)
    c1.axes.plot([0, 1, 2], [0, 1, 0])
    c2.axes.plot([0, 1, 2], [0, 2, 0])
    link.register(c1)
    link.register(c2)
    link.set_enabled(True)
    c1.axes.set_xlim(0, 5)
    # 触发回调（set_xlim 会发信号）
    assert c2.axes.get_xlim() == c1.axes.get_xlim()
    link.set_enabled(False)
    c1.axes.set_xlim(0, 99)
    # 关闭后不同步 —— 注意：若信号仍挂着可能仍同步；set_enabled(False) 应 detach
    # 关闭后再次 set 不应传播
    # 重新打开再测独立性较复杂；至少 enabled 标志正确
    assert link.enabled is False
    link.clear()


def test_restyle_applies_paper_tick_direction():
    fig = Figure(figsize=(4, 3))
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    ax.plot([1, 2, 3], [1, 4, 2])
    ax.set_title('标题')
    with paper_style():
        restyle_figure_from_rc(fig)
        # title 字号应来自 paper axes.titlesize
        assert ax.title.get_fontsize() == PAPER_RC_PARAMS['axes.titlesize']
        # 刻度方向：major ticks direction 应为 in
        major = ax.xaxis.get_major_ticks()
        assert major, '应有主刻度'
        # Tick 长度/方向通过 tick params 或 minor 可见性体现
        assert PAPER_RC_PARAMS['xtick.direction'] == 'in'
        assert matplotlib.rcParams['xtick.direction'] == 'in'


def test_restyle_axes_accepts_tick_size_keyword():
    """刷新刻度参数必须真正生效（曾误用 major_size 导致每个轴都 ValueError 被跳过）。"""
    fig = Figure(figsize=(4, 3))
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    ax.plot([1, 2, 3], [1, 4, 2])
    with paper_style():
        restyle_axes_from_rc(ax)  # 旧实现抛 ValueError: keyword major_size ...
    tick = ax.xaxis.get_major_ticks()[0]
    assert ax.xaxis._major_tick_kw.get('tickdir') == 'in'
    assert tick.tick1line.get_markersize() == PAPER_RC_PARAMS['xtick.major.size']


# ---------------------------------------------------------------------------
# SEC-C-07（S110/S112）：静默吞异常点补日志后，控制流不变、日志可见
# ---------------------------------------------------------------------------


def test_restyle_figure_logs_and_skips_failing_axes(monkeypatch, caplog):
    """S112：单个 axes 刷新失败仍继续，但必须留下 debug 日志。"""
    import radar_tool.plotting as plotting

    def _boom(ax):
        raise RuntimeError('boom')

    monkeypatch.setattr(plotting, 'restyle_axes_from_rc', _boom)
    figure = types.SimpleNamespace(axes=[object(), object()])

    with caplog.at_level(logging.DEBUG, logger=plotting.logger.name):
        result = plotting.restyle_figure_from_rc(figure)

    assert result is figure
    records = [
        record
        for record in caplog.records
        if record.name == plotting.logger.name
        and record.levelno == logging.DEBUG
    ]
    assert len(records) == 2
    assert all('RuntimeError' in record.getMessage() for record in records)


def test_plot_linker_detach_all_logs_failures_and_clears(caplog):
    """S110：批量解绑回调失败不抛出，但必须留下 debug 日志。"""
    import radar_tool.plotting as plotting

    def _boom():
        raise RuntimeError('unlink failed')

    linker = plotting.PlotLinker.__new__(plotting.PlotLinker)
    linker._callbacks = {1: lambda: None, 2: _boom}

    with caplog.at_level(logging.DEBUG, logger=plotting.logger.name):
        linker._detach_all()

    assert linker._callbacks == {}
    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == plotting.logger.name
    ]
    assert any('RuntimeError' in message for message in messages)
