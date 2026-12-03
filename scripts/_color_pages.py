# -*- coding: utf-8 -*-
"""真实页面配色对比：现行 vs 报告建议。只读渲染，不写仓库源码。"""
import os, sys
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor

app = QApplication(sys.argv)
import radar_tool.ui_theme as ut
ut.apply_global_theme(app)

CUR = dict(ut.TOKENS_LIGHT)
PROP = dict(CUR)
PROP.update({
    'primary': '#2C6E94', 'primaryHv': '#255F7F', 'primaryActive': '#1F5069',
    'primaryText': '#245C7C', 'primaryBg': '#E8F1F6', 'primaryBorder': '#B7CFDC',
    'danger': '#C0392B', 'dangerText': '#A32A20', 'dangerBg': '#FBECEA', 'dangerBorder': '#E4B2AC',
    'success': '#2E7D5B', 'successText': '#236449', 'warning': '#B7791F', 'warningText': '#8A5A15',
    'sApp': '#F3F4F6', 'n100': '#F3F4F6', 'n200': '#EEF0F2', 'n300': '#DDE1E6',
    'n600': '#6B7280', 'n700': '#4B5563', 'n800': '#1F2937', 'n900': '#111827',
    'n500': '#9CA3AF',
})

OUT = os.path.join('artifacts', 'ui_color_compare')
os.makedirs(OUT, exist_ok=True)

def shoot(tokens, tag):
    ut.TOKENS_LIGHT.clear(); ut.TOKENS_LIGHT.update(tokens)
    from radar_tool.main_window import MainWindow
    mw = MainWindow(); mw.resize(1280, 800)
    mw.setAttribute(Qt.WA_DontShowOnScreen, True)
    mw.show()
    for _ in range(4): app.processEvents()
    for key, name in ((0, 'home'), (None, 'truth')):
        idx = 0 if key == 0 else next((i for i in range(mw.feature_tabs.count())
                                       if '真值复核' in mw.feature_tabs.tabText(i)), 0)
        mw.feature_tabs.setCurrentIndex(idx)
        for _ in range(6): app.processEvents()
        pm = mw.grab()
        fn = '%s_%s.png' % (tag, name)
        pm.save(os.path.join(OUT, fn))
        print('saved', fn, pm.width(), 'x', pm.height())
    mw.close()
    for _ in range(2): app.processEvents()

shoot(CUR, 'cur')
shoot(PROP, 'prop')
ut.TOKENS_LIGHT.clear(); ut.TOKENS_LIGHT.update(CUR)
print('done')
