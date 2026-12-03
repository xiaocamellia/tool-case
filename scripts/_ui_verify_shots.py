# -*- coding: utf-8 -*-
"""UI 改动证据截图：用 windows 平台渲染，保证中文字形正常。"""
import os, sys
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QProgressBar, QGroupBox
from PyQt5.QtCore import Qt

app = QApplication(sys.argv)
import radar_tool.ui_theme as ut
ut.apply_global_theme(app)

OUT = os.path.join("artifacts", "ui_verify")
os.makedirs(OUT, exist_ok=True)

def save(widget, name):
    widget.setAttribute(Qt.WA_DontShowOnScreen, True)
    widget.show()
    for _ in range(3):
        app.processEvents()
    pm = widget.grab()
    pm.save(os.path.join(OUT, name))
    print("saved", name, pm.width(), "x", pm.height())
    widget.hide()

# 1) 进度条三态
host = QWidget(); lay = QVBoxLayout(host)
lay.setContentsMargins(16, 12, 16, 12); lay.setSpacing(10)
for val in (0, 40, 100):
    bar = QProgressBar(); bar.setRange(0, 100); bar.setValue(val)
    bar.setTextVisible(True)
    lay.addWidget(bar)
host.setFixedWidth(460)
save(host, "01_progressbar.png")

# 2) 阵列设计助手：自定义频率 + 单位下拉
from radar_tool.array_designer import ArrayDesignerPanel
panel = ArrayDesignerPanel()
panel.resize(1080, 360)
app.processEvents()
panel.combo_freq.setCurrentIndex(panel.combo_freq.count() - 1)
app.processEvents()
save(panel, "02_array_freq_unit.png")

# 3) 真值复核：时间插值组
from radar_tool.main_window import MainWindow
mw = MainWindow(); mw.resize(1200, 1500)
mw.show()
for _ in range(3):
    app.processEvents()
idx = None
for i in range(mw.feature_tabs.count()):
    if '真值复核' in mw.feature_tabs.tabText(i):
        idx = i; break
mw.feature_tabs.setCurrentIndex(idx)
for _ in range(5):
    app.processEvents()
page = mw.feature_tabs.widget(idx)
gb = None
for g in page.findChildren(QGroupBox):
    if '时间插值' in g.title():
        gb = g; break
print("group:", gb is not None)
if gb is not None:
    save(gb, "03_compare_time_block.png")
mw.close()
print("done")
