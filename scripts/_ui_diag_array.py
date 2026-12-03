# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import QApplication
app = QApplication(sys.argv)
import radar_tool.ui_theme as ut
ut.apply_global_theme(app)
from radar_tool.array_designer import ArrayDesignerPanel
p = ArrayDesignerPanel()
p.resize(1180, 420)
p.show()
for _ in range(4):
    app.processEvents()
pm = p.grab()
pm.save(os.path.join('artifacts', 'ui_verify', '04_array_table_current.png'))
print('saved', pm.width(), pm.height())
# dump actual cell font
item = p.table.item(0, 0)
if item is not None:
    f = item.font()
    print('cell font:', f.families(), f.pixelSize())
hdr = p.table.horizontalHeaderItem(0)
print('header font:', hdr.font().families() if hdr else None)
