"""布局基座回归测试：FlowLayout / fit_table_rows / ensure_table_rows /
bounded_scroll / ViewSwitcher。

这些基元是《UI 布局重置方案 v2》P1/P2 的落点，页面只组装不自己算几何，
所以只要基元行为稳定，逐页迁移就不会把已修的缺陷带回来。
"""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QTableWidget, QWidget

from radar_tool.ui_containers import ViewSwitcher
from radar_tool.ui_layout import (
    FlowLayout,
    bounded_scroll,
    ensure_table_rows,
    fit_columns_to_content,
    fit_table_rows,
    flow_row,
)


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _pump(self, times=8):
        for _ in range(times):
            self.app.processEvents()


class FlowLayoutTests(_Base):
    def test_keeps_natural_width_and_wraps(self):
        buttons = [QPushButton(f'按钮 {index}') for index in range(6)]
        container = flow_row(buttons)
        container.resize(320, 200)
        container.show()
        self._pump()

        widths = [button.width() for button in buttons]
        # 每个按钮保持自身 sizeHint 宽度，绝不被均分成整行
        for button, width in zip(buttons, widths):
            self.assertGreaterEqual(width, button.sizeHint().width())
            self.assertLessEqual(width, button.sizeHint().width() + 2)
        # 320 宽放不下 6 个按钮 → 必须换行
        rows = {button.geometry().y() for button in buttons}
        self.assertGreater(len(rows), 1)
        container.close()

    def test_height_for_width_grows_when_narrower(self):
        layout = FlowLayout()
        holder = QWidget()
        for index in range(8):
            layout.addWidget(QPushButton(f'操作 {index}'))
        holder.setLayout(layout)
        wide = layout.heightForWidth(900)
        narrow = layout.heightForWidth(240)
        self.assertGreaterEqual(narrow, wide)
        self.assertGreater(wide, 0)

    def test_hidden_widgets_do_not_reserve_width(self):
        layout = FlowLayout()
        container = QWidget()
        container.setLayout(layout)
        visible = QPushButton('可见')
        hidden = QPushButton('隐藏按钮占位很长')
        layout.addWidget(visible)
        layout.addWidget(hidden)
        container.resize(400, 200)
        container.show()
        self._pump()
        with_visible = layout.minimumSize().width()
        hidden.hide()
        self._pump()
        self.assertLess(layout.minimumSize().width(), with_visible)
        container.close()


class TableHeightTests(_Base):
    def test_fit_table_rows_keeps_four_rows_visible(self):
        table = QTableWidget(4, 4)
        table.setHorizontalHeaderLabels(['c1', 'c2', 'c3', 'c4'])
        fit_columns_to_content(table)
        fit_table_rows(table, 4)
        table.resize(400, 200)
        table.show()
        self._pump()

        header = table.horizontalHeader().height()
        row_h = table.verticalHeader().defaultSectionSize()
        self.assertIsNotNone(row_h)
        self.assertGreaterEqual(table.height(), header + 4 * row_h)
        self.assertFalse(table.verticalScrollBar().isVisible())
        table.close()

    def test_ensure_table_rows_sets_minimum_but_leaves_room(self):
        table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(['a', 'b', 'c'])
        table.resize(320, 600)
        table.show()
        ensure_table_rows(table, 2)
        self._pump()
        header = table.horizontalHeader().height()
        row_h = table.verticalHeader().defaultSectionSize()
        self.assertGreaterEqual(table.minimumHeight(), header + 2 * row_h)
        self.assertLessEqual(table.maximumHeight(), 16777215)
        table.close()


class BoundedScrollTests(_Base):
    def test_marks_pane_as_bounded(self):
        content = QWidget()
        scroll = bounded_scroll(content, min_width=320)
        self.assertTrue(scroll.property('boundedPane'))
        self.assertIs(scroll.widget(), content)
        self.assertEqual(scroll.minimumWidth(), 320)
        self.assertTrue(scroll.widgetResizable())


class ViewSwitcherTests(_Base):
    def _make(self):
        switcher = ViewSwitcher()
        for index in range(10):
            page = QLabel(f'view {index}')
            switcher.addTab(page, f'视图{index}')
        switcher.show()
        return switcher

    def test_tabwidget_compatible_api(self):
        switcher = self._make()
        self.assertEqual(switcher.count(), 10)
        self.assertIsNotNone(switcher.widget(3))
        switcher.setCurrentIndex(3)
        self.assertEqual(switcher.currentIndex(), 3)
        switcher.setCurrentWidget(switcher.widget(7))
        self.assertEqual(switcher.currentIndex(), 7)
        switcher.close()

    def test_narrow_width_uses_combo_wide_uses_list(self):
        switcher = self._make()
        switcher.resize(400, 400)
        self._pump()
        self.assertEqual(switcher.mode(), 'combo')

        switcher.resize(1000, 400)
        self._pump()
        self.assertEqual(switcher.mode(), 'list')

        switcher.resize(400, 400)
        self._pump()
        self.assertEqual(switcher.mode(), 'combo')
        switcher.close()

    def test_current_changed_signal_is_emitted(self):
        switcher = self._make()
        seen = []
        switcher.currentChanged.connect(seen.append)
        switcher.setCurrentIndex(4)
        self.assertEqual(seen, [4])
        switcher.close()


if __name__ == '__main__':
    unittest.main()
