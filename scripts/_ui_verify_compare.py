# -*- coding: utf-8 -*-
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import QApplication, QGroupBox
from PyQt5.QtCore import Qt

app = QApplication(sys.argv)
import radar_tool.ui_theme as ut
ut.apply_global_theme(app)

from radar_tool.main_window import MainWindow
mw = MainWindow()
mw.resize(1200, 1500)
mw.show()
app.processEvents()

# 切到“数据真值复核”
target_index = None
for i in range(mw.feature_tabs.count()):
    if '真值复核' in mw.feature_tabs.tabText(i):
        target_index = i
        break
print('tab index', target_index)
if target_index is not None:
    mw.feature_tabs.setCurrentIndex(target_index)
    app.processEvents()
    for _ in range(3):
        app.processEvents()
    page = mw.feature_tabs.widget(target_index)
    gb = None
    for g in page.findChildren(QGroupBox):
        if '时间插值' in g.title():
            gb = g
            break
    print('group found', gb is not None)
    if gb is not None:
        gb.setAttribute(Qt.WA_DontShowOnScreen, False)
        pm = gb.grab()
        pm.save(os.path.join('artifacts', 'ui_verify', '03_compare_time_block.png'))
        print('saved', pm.width(), pm.height())
mw.close()
