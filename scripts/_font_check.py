# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QFontDatabase
app = QApplication(sys.argv)
fams = QFontDatabase().families()
for c in ['Cascadia Mono','Consolas','JetBrains Mono','DejaVu Sans Mono','Segoe UI','Microsoft YaHei UI']:
    print(c, '->', c in fams)
