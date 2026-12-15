"""独立出图窗口：绘图不再嵌入主界面。

用户要求与旧「挂飞试验数据处理」项目一致：图窗单独打开、可缩放/平移、
一键导出 PNG + PDF，默认使用「论文·紧凑」样式（MATLAB 版式 + Times/宋体）。
"""

from __future__ import annotations

import os
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .plotting import export_figure
from .ui_layout import make_chart_toolbar
from .ui_theme import SPACING_PX, set_button_icon, set_variant


def save_figure_png_pdf(
    figure,
    base_path,
    *,
    dpi=600,
    profile='paper_compact',
):
    """把图窗保存为同名 PNG + PDF，返回两个路径。"""
    base = Path(base_path)
    base.parent.mkdir(parents=True, exist_ok=True)
    png_path = base.with_suffix('.png')
    pdf_path = base.with_suffix('.pdf')
    export_figure(figure, str(png_path), dpi=dpi, profile=profile)
    export_figure(figure, str(pdf_path), dpi=dpi, profile=profile)
    return [str(png_path), str(pdf_path)]


def is_qt_object_alive(obj) -> bool:
    """判断 Qt 包装对象是否仍有效（被 deleteLater 后返回 False）。"""
    if obj is None:
        return False
    try:
        from PyQt5 import sip
        return not sip.isdeleted(obj)
    except (ImportError, TypeError, RuntimeError):
        return True


def clear_figure_safely(figure, canvas=None):
    """清空 Figure，同时清理已失效的导航工具栏引用。

    ``Figure.clear`` 会同步调用 ``canvas.toolbar.update()``。如果图窗曾被
    销毁而画布仍被面板持有，工具栏里的 QAction 已删除，这里先探测并断开
    失效工具栏，避免 ``wrapped C/C++ object of type QAction has been deleted``。
    """
    if canvas is None:
        canvas = getattr(figure, 'canvas', None)
    toolbar = getattr(canvas, 'toolbar', None) if canvas is not None else None
    if toolbar is not None:
        try:
            toolbar.update()
        except RuntimeError:
            try:
                canvas.toolbar = None
            except RuntimeError:
                pass
    figure.clear()


class FigureWindow(QWidget):
    """无模态独立图窗：画布 + 导航工具栏 + 保存按钮。

    关闭时只隐藏窗口，不销毁画布，这样再次「绘制」可以复用同一图窗，
    不会每次弹出新窗口。
    """

    saved = pyqtSignal(list)

    def __init__(
        self,
        canvas,
        title,
        *,
        parent=None,
        profile='paper_compact',
        default_base=None,
        save_callback=None,
    ):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(str(title))
        self.canvas = canvas
        self.profile = profile
        self.default_base = default_base
        self._save_callback = save_callback
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.resize(1080, 720)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            SPACING_PX['sp2'], SPACING_PX['sp2'],
            SPACING_PX['sp2'], SPACING_PX['sp2'],
        )
        layout.setSpacing(SPACING_PX['sp2'])

        self.toolbar = make_chart_toolbar(canvas, self)
        layout.addWidget(self.toolbar)
        layout.addWidget(canvas, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(SPACING_PX['sp4'])
        self.lbl_hint = QLabel(
            '独立图窗 · 可缩放/平移 · 鼠标悬停曲线读数值 · '
            '工具栏「绘图工具」可加容限/标记 · 导出 600 dpi PNG + PDF'
        )
        self.lbl_hint.setObjectName('textMuted')
        footer.addWidget(self.lbl_hint, 1)

        self.btn_save = QPushButton('保存 PNG + PDF')
        set_button_icon(self.btn_save, 'save')
        set_variant(self.btn_save, 'primary')
        self.btn_save.clicked.connect(self._on_save_clicked)
        footer.addWidget(self.btn_save)

        self.btn_close = QPushButton('关闭')
        set_button_icon(self.btn_close, 'clear')
        self.btn_close.clicked.connect(self.hide)
        footer.addWidget(self.btn_close)
        layout.addLayout(footer)

    # ------------------------------------------------------------------

    def set_title(self, title):
        self.setWindowTitle(str(title))

    def show_and_raise(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def detach_canvas(self):
        """把画布从图窗摘出来，避免销毁图窗时连带销毁仍被其它页面引用的画布。

        画布会被数据集/结果图长期保存并在独立图窗中反复打开。如果直接
        ``deleteLater`` 整个图窗，Qt 会连同子对象画布和工具栏一起删除，
        后续 ``figure.clear()`` 或再次打开图窗就会访问已删除的 C++ 对象。
        """
        canvas = self.canvas
        if canvas is not None:
            layout = self.layout()
            if layout is not None:
                layout.removeWidget(canvas)
            try:
                canvas.setParent(None)
            except RuntimeError:
                pass
            try:
                # Figure.clear 会通过 canvas.toolbar.update() 刷新导航按钮；
                # 断开旧工具栏引用，防止引用已删除的 QAction。
                canvas.toolbar = None
            except RuntimeError:
                pass
            canvas.hide()
        toolbar = getattr(self, 'toolbar', None)
        if toolbar is not None:
            try:
                toolbar.setParent(None)
            except RuntimeError:
                pass
            toolbar.deleteLater()
        self.toolbar = None
        self.canvas = None

    def closeEvent(self, event):
        # 保留画布与图窗实例，再次打开时不丢缩放状态。
        event.ignore()
        self.hide()

    def _on_save_clicked(self):
        if self._save_callback is not None:
            try:
                paths = self._save_callback(self)
            except Exception as exc:
                QMessageBox.warning(
                    self, '保存图窗失败', f'无法保存图窗：\n{exc}'
                )
                return
            if paths:
                self.saved.emit(list(paths))
                self.lbl_hint.setText(
                    '已保存：' + '、'.join(os.path.basename(path) for path in paths)
                )
            return
        self._save_with_dialog()

    def _save_with_dialog(self):
        default = self.default_base or 'figure'
        filepath, _ = QFileDialog.getSaveFileName(
            self,
            '保存图窗',
            f'{default}.png',
            'PNG 图片 (*.png);;PDF 矢量图 (*.pdf)',
        )
        if not filepath:
            return
        base = Path(filepath).with_suffix('')
        try:
            paths = save_figure_png_pdf(
                self.canvas.figure, base, profile=self.profile
            )
        except Exception as exc:
            QMessageBox.warning(self, '保存图窗失败', f'无法保存图窗：\n{exc}')
            return
        self.saved.emit(paths)
        self.lbl_hint.setText(
            '已保存：' + '、'.join(os.path.basename(path) for path in paths)
        )


class FigureWindowManager:
    """按 key 复用图窗，避免重复弹出。"""

    def __init__(self):
        self._windows = {}

    def show(
        self,
        key,
        canvas,
        title,
        *,
        parent=None,
        profile='paper_compact',
        default_base=None,
        save_callback=None,
    ):
        window = self._windows.get(key)
        if window is not None:
            try:
                same_canvas = window.canvas is canvas
            except RuntimeError:
                # 旧图窗/画布已被 Qt 删除（例如外部代码提前销毁窗口）。
                same_canvas = False
            if not same_canvas:
                # 画布被替换过（例如结果图重建）时旧图窗不能继续复用。
                try:
                    window.hide()
                except RuntimeError:
                    pass
                self._windows.pop(key, None)
                window = None
        if window is None:
            window = FigureWindow(
                canvas,
                title,
                parent=parent,
                profile=profile,
                default_base=default_base,
                save_callback=save_callback,
            )
            self._windows[key] = window
        else:
            window.set_title(title)
        window.show_and_raise()
        return window

    def get(self, key):
        return self._windows.get(key)

    def close_for(self, key):
        window = self._windows.pop(key, None)
        if window is not None:
            window.detach_canvas()
            window.hide()
            window.deleteLater()

    def close_all(self):
        """隐藏全部图窗，但保留窗口/画布供下一次绘制或打开复用。

        不能在这里 deleteLater 窗口：结果图/图组画布仍由面板持有，Qt 会
        把子对象画布和工具栏一并销毁，后续 clear()/打开全部图窗时会报
        “wrapped C/C++ object ... has been deleted”。窗口随父面板销毁时
        由 Qt 统一回收。
        """
        for window in list(self._windows.values()):
            window.hide()


__all__ = [
    'FigureWindow',
    'FigureWindowManager',
    'clear_figure_safely',
    'is_qt_object_alive',
    'save_figure_png_pdf',
]
