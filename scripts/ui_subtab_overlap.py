"""检查每个工具页的**所有子页签**：控件矩形不得两两重叠、内容不得低于最小高。

ui_audit.py 只审当前默认子页签，DAT 导出页的标签折叠因此漏网。
本脚本补上这一层：逐页、逐子页签、逐尺寸，统计重叠对与高度不足。

用法: python scripts/ui_subtab_overlap.py [--sizes 1024x640,1280x800]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QLineEdit,
    QTabWidget, QWidget,
)

INPUT_TYPES = (QLineEdit, QComboBox, QAbstractSpinBox)


def _pump(app, times=24):
    for _ in range(times):
        app.processEvents()


def _overlaps(root: QWidget):
    """同一父容器内，标签 与 输入控件 的矩形重叠对。"""
    pairs = []
    for group in root.findChildren(QGroupBox):
        labels = [w for w in group.findChildren(QLabel) if w.parent() is group and w.isVisible()]
        inputs = [w for w in group.findChildren(INPUT_TYPES) if w.parent() is group and w.isVisible()]
        for lab in labels:
            for inp in inputs:
                inter = lab.geometry().intersected(inp.geometry())
                if inter.width() > 2 and inter.height() > 2:
                    pairs.append((group.title(), lab.text(), inter.width(), inter.height()))
    return pairs


def _squeezed(root: QWidget):
    """内容高度低于自身最小高 → 行高会被压缩，标签随之压叠。"""
    out = []
    for group in root.findChildren(QGroupBox):
        if not group.isVisible() or group.width() <= 0:
            continue
        need = group.minimumSizeHint().height()
        if group.height() + 1 < need:
            out.append((group.title(), group.height(), need))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="1024x640,1280x800")
    args = parser.parse_args()
    sizes = [tuple(int(v) for v in s.split("x")) for s in args.sizes.split(",") if s.strip()]

    from radar_tool.main_window import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow()
    window.setWindowState(Qt.WindowNoState)
    window.show()
    _pump(app, 40)

    problems = 0
    checked = 0
    for name in window._tab_names:
        window.open_tool(name)
        _pump(app)
        panel = window.feature_tabs.currentWidget()
        tabs = [t for t in panel.findChildren(QTabWidget) if t.count() > 1]
        for width, height in sizes:
            window.resize(width, height)
            _pump(app)
            label = f"{width}x{height}"
            if not tabs:
                over = _overlaps(panel)
                squat = _squeezed(panel)
                checked += 1
                if over or squat:
                    problems += 1
                    print(f"[FAIL] {name} @{label} overlap={over[:3]} squeezed={squat[:3]}")
                continue
            for tab in tabs:
                for index in range(tab.count()):
                    tab.setCurrentIndex(index)
                    _pump(app, 12)
                    page = tab.widget(index)
                    over = _overlaps(page)
                    squat = _squeezed(page)
                    checked += 1
                    if over or squat:
                        problems += 1
                        print(f"[FAIL] {name} / {tab.tabText(index)} @{label} "
                              f"overlap={over[:3]} squeezed={squat[:3]}")
            tab.setCurrentIndex(0)
    print(f"checked={checked} failed={problems}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
