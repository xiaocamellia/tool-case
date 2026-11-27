"""组合级 UI 容器（页面骨架层）。

与 :mod:`radar_tool.ui_layout` 的分工：

* ``ui_layout``：**基元**（栅格、表格、滚动、流式布局、splitter 分配）；
* ``ui_containers``：**组合控件**（由多个基元拼成、带状态与信号）；
* 页面只负责组装，不自己写 ``setSizes`` / 固定宽高。

当前提供 :class:`ViewSwitcher`：把"10 个页签塞不进 559px"的多视图页签，
换成"宽屏左侧列表 + 窄屏顶部下拉"的切换器，同时保留 ``QTabWidget`` 的
``count()/widget(i)/setCurrentIndex()`` 鸭子类型，避免改动调用方与测试。
"""

from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QComboBox,
    QGridLayout,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QWidget,
)

from .ui_theme import SIZES_PX

#: 切换到"列表模式"的最小宽度（右栏宽）。
LIST_MODE_MIN_W = 720
#: 模式切换滞回，避免拖动窗口时来回抖动。
MODE_HYSTERESIS = 24


class ViewSwitcher(QWidget):
    """多视图切换器：宽屏列表 + 窄屏下拉，二者共用同一个 ``QStackedWidget``。

    对外接口与 ``QTabWidget`` 兼容（``count`` / ``widget`` / ``currentIndex`` /
    ``setCurrentIndex`` / ``currentWidget`` / ``addTab`` / ``setTabText`` /
    ``currentChanged``），因此调用方与既有测试无需改写。
    """

    currentChanged = pyqtSignal(int)

    def __init__(self, parent=None, *, list_width=None):
        super().__init__(parent)
        self._titles = []
        self._mode = 'combo'
        self._list_w = int(list_width or SIZES_PX.get('viewListW', 168))

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        self._grid = grid

        self._list = QListWidget()
        self._list.setObjectName('viewSwitcherList')
        self._list.setFixedWidth(self._list_w)
        self._list.setFrameShape(QListWidget.NoFrame)
        self._list.currentRowChanged.connect(self._on_list_row)

        self._combo = QComboBox()
        self._combo.setObjectName('viewSwitcherCombo')
        self._combo.currentIndexChanged.connect(self._on_combo_index)

        self._stack = QStackedWidget()

        grid.addWidget(self._list, 0, 0)
        grid.addWidget(self._combo, 0, 1)
        grid.addWidget(self._stack, 0, 1)
        grid.setColumnStretch(1, 1)
        self._combo.hide()
        self._list.hide()
        self.set_mode('combo', force=True)

    # -- QTabWidget 兼容接口 --------------------------------------------
    def addTab(self, widget, title):
        index = self._stack.addWidget(widget)
        self._titles.append(str(title))
        self._list.addItem(QListWidgetItem(str(title)))
        self._combo.addItem(str(title))
        if index == 0:
            self._apply_current(0, emit=False)
        return index

    def count(self):
        return self._stack.count()

    def widget(self, index):
        return self._stack.widget(index)

    def currentIndex(self):
        return self._stack.currentIndex()

    def currentWidget(self):
        return self._stack.currentWidget()

    def tabText(self, index):
        if 0 <= index < len(self._titles):
            return self._titles[index]
        return ''

    def setTabText(self, index, text):
        if not 0 <= index < len(self._titles):
            return
        self._titles[index] = str(text)
        item = self._list.item(index)
        if item is not None:
            item.setText(str(text))
        self._combo.setItemText(index, str(text))

    def setCurrentIndex(self, index):
        if not 0 <= index < self._stack.count():
            return
        if index == self._stack.currentIndex():
            return
        self._apply_current(index)

    def setCurrentWidget(self, widget):
        index = self._stack.indexOf(widget)
        if index >= 0:
            self.setCurrentIndex(index)

    def indexOf(self, widget):
        return self._stack.indexOf(widget)

    # -- 模式 -----------------------------------------------------------
    def mode(self):
        return self._mode

    def set_mode(self, mode, *, force=False):
        mode = 'list' if mode == 'list' else 'combo'
        if mode == self._mode and not force:
            return
        self._mode = mode
        list_mode = mode == 'list'
        self._grid.removeWidget(self._list)
        self._grid.removeWidget(self._combo)
        self._grid.removeWidget(self._stack)
        if list_mode:
            self._grid.addWidget(self._list, 0, 0)
            self._grid.addWidget(self._stack, 0, 1)
            self._grid.setRowStretch(0, 1)
            self._grid.setRowStretch(1, 0)
            self._list.show()
            self._combo.hide()
        else:
            self._grid.addWidget(self._combo, 0, 0)
            self._grid.addWidget(self._stack, 1, 0)
            self._grid.setRowStretch(0, 0)
            self._grid.setRowStretch(1, 1)
            self._combo.show()
            self._list.hide()
        self._grid.setColumnStretch(0, 0 if list_mode else 1)
        self._grid.setColumnStretch(1, 1 if list_mode else 0)
        self._apply_current(self._stack.currentIndex(), emit=False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.width()
        if self._mode == 'combo':
            if width >= LIST_MODE_MIN_W + MODE_HYSTERESIS:
                self.set_mode('list')
        else:
            if width <= LIST_MODE_MIN_W - MODE_HYSTERESIS:
                self.set_mode('combo')

    # -- 内部 -----------------------------------------------------------
    def _apply_current(self, index, *, emit=True):
        if index < 0 or index >= self._stack.count():
            return
        self._stack.setCurrentIndex(index)
        self._list.blockSignals(True)
        self._combo.blockSignals(True)
        self._list.setCurrentRow(index)
        self._combo.setCurrentIndex(index)
        self._list.blockSignals(False)
        self._combo.blockSignals(False)
        if emit:
            self.currentChanged.emit(index)

    def _on_list_row(self, row):
        self._apply_current(row)

    def _on_combo_index(self, index):
        self._apply_current(index)
