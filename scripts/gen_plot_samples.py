"""生成方案 A 回归样张：UI 预览 vs paper 导出，PNG/PDF/SVG 三格式。

路径: artifacts/plot_samples/
Skills 参照: icarus-figures (paper chrome), tufte-data-viz (去 chartjunk)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from radar_tool.app_config import CJK_FONT_STACK, PAPER_RC_PARAMS, UI_RC_PARAMS
from radar_tool.plotting import (
    export_figure,
    paper_style,
    restyle_figure_from_rc,
    ui_style,
)


def _ensure_cjk_font():
    """确保样张中文走 CJK 链（独立进程未跑 configure_matplotlib 时）。"""
    import matplotlib as mpl
    for key in ('font.family', 'font.sans-serif', 'font.serif'):
        mpl.rcParams[key] = list(CJK_FONT_STACK)
    mpl.rcParams['axes.unicode_minus'] = False


def _make_fig():
    fig = Figure(figsize=(7.2, 4.0))
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    t = np.linspace(0, 2 * np.pi, 500)
    ax.plot(t, np.sin(t), label='sin(t)', color='#2F6A8C')
    ax.plot(t, np.sin(t) * np.exp(-0.15 * t), label='damped', color='#C4661F',
            linestyle='--')
    ax.axhline(0, color='#6E6259', linewidth=0.8, alpha=0.8)
    ax.set_xlabel('时间 t (rad)')
    ax.set_ylabel('幅度')
    ax.set_title('衰减正弦 — 样张')
    ax.legend(loc='upper right')
    fig.tight_layout()
    return fig


def _make_subplots_fig():
    fig = Figure(figsize=(7.2, 5.0))
    FigureCanvasAgg(fig)
    axes = fig.subplots(2, 2, sharex=True)
    t = np.linspace(0, 10, 400)
    series = [
        (np.sin(t), 'sin'),
        (np.cos(t), 'cos'),
        (np.sin(t) * np.cos(0.5 * t), 'mix'),
        (t * 0.1, 'ramp'),
    ]
    flat = np.atleast_1d(axes).ravel()
    for ax, (y, name) in zip(flat, series):
        ax.plot(t, y, label=name)
        ax.set_title(name)
        ax.legend(loc='upper right', fontsize=8)
        ax.grid(True, alpha=0.25)
    flat[0].set_ylabel('y')
    flat[2].set_ylabel('y')
    flat[2].set_xlabel('t (s)')
    flat[3].set_xlabel('t (s)')
    fig.tight_layout()
    return fig


def main():
    _ensure_cjk_font()
    out_dir = ROOT / 'artifacts' / 'plot_samples'
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) UI 预览样张（PNG only，模拟屏幕）
    fig_ui = _make_fig()
    with ui_style():
        restyle_figure_from_rc(fig_ui)
        fig_ui.savefig(out_dir / 'preview_ui_style.png', dpi=160,
                       facecolor='white')
    print('UI preview:', out_dir / 'preview_ui_style.png')

    # 2) paper 三格式
    fig_p = _make_fig()
    with paper_style():
        # 重绘以固化 paper 字号
        for ax in fig_p.axes:
            ax.clear()
        ax = fig_p.axes[0]
        t = np.linspace(0, 2 * np.pi, 500)
        ax.plot(t, np.sin(t), label='sin(t)')
        ax.plot(t, np.sin(t) * np.exp(-0.15 * t), label='damped', linestyle='--')
        ax.axhline(0, linewidth=0.8, alpha=0.8)
        ax.set_xlabel('时间 t (rad)')
        ax.set_ylabel('幅度')
        ax.set_title('衰减正弦 — 样张')
        ax.legend(loc='upper right')
        fig_p.tight_layout()
        for ext in ('png', 'pdf', 'svg'):
            path = out_dir / f'paper_single.{ext}'
            export_figure(fig_p, str(path), dpi=300 if ext == 'png' else 300,
                          profile='paper')
            print(f'paper single .{ext}:', path, path.stat().st_size, 'bytes')

    # 3) 多子图 paper（2×2 sharex）
    fig_s = _make_subplots_fig()
    for ext in ('png', 'pdf', 'svg'):
        path = out_dir / f'paper_subplots_2x2.{ext}'
        export_figure(fig_s, str(path), dpi=300, profile='paper')
        print(f'paper subplots .{ext}:', path, path.stat().st_size, 'bytes')

    # 4) 对照：UI style 导出（应无内向刻度等 paper chrome）
    fig_u2 = _make_fig()
    for ext in ('png', 'pdf', 'svg'):
        path = out_dir / f'ui_single.{ext}'
        export_figure(fig_u2, str(path), dpi=300, profile='ui')
        print(f'ui single .{ext}:', path)

    print('DONE ->', out_dir)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
