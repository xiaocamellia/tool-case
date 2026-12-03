# -*- coding: utf-8 -*-
"""颜色方案对比：现行 TOKENS_LIGHT vs 报告建议规范。只读渲染，不改仓库文件。"""
import os, sys
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QProgressBar, QFrame, QLineEdit, QComboBox)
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


def sheet(tokens, title, filename):
    """用给定令牌渲染一张组件样张。"""
    old = dict(ut.TOKENS_LIGHT)
    ut.TOKENS_LIGHT.clear(); ut.TOKENS_LIGHT.update(tokens)
    ut.apply_global_theme(app)
    try:
        w = QWidget(); w.setStyleSheet('background: %s' % tokens['sApp'])
        lay = QVBoxLayout(w); lay.setContentsMargins(20, 16, 20, 16); lay.setSpacing(10)
        t = QLabel(title); t.setFont(ut.make_font('fs15', bold=True))
        lay.addWidget(t)
        # 表面层级
        for name, color in (('页面底 sApp', tokens['sApp']), ('卡片 sPanel', tokens['sPanel']),
                            ('行线 n200', tokens['n200'])):
            row = QHBoxLayout()
            sw = QFrame(); sw.setFixedSize(64, 22); sw.setStyleSheet('background:%s;border:1px solid %s' % (color, tokens['n300']))
            row.addWidget(sw)
            lab = QLabel('%s  %s' % (name, color)); lab.setFont(ut.make_font('fs12'))
            row.addWidget(lab); row.addStretch()
            lay.addLayout(row)
        # 按钮四档
        btns = QHBoxLayout()
        b1 = QPushButton('主操作'); b1.setProperty('variant', 'primary'); ut.repolish(b1)
        b2 = QPushButton('次操作'); b2.setProperty('variant', 'secondary'); ut.repolish(b2)
        b3 = QPushButton('危险'); b3.setProperty('variant', 'danger'); ut.repolish(b3)
        b4 = QPushButton('幽灵'); b4.setProperty('variant', 'ghost'); ut.repolish(b4)
        for b in (b1, b2, b3, b4): btns.addWidget(b)
        btns.addStretch(); lay.addLayout(btns)
        # 文字四级
        for tone, txt in (('', '主文本 n900 1F2937 / 2C353F'), ('muted', '次文本 n600'),
                          ('hint', '占位 n500')):
            lab = QLabel(txt); ut.set_text_tone(lab, tone); lay.addWidget(lab)
        # 输入控件 + 进度条
        ed = QLineEdit(); ed.setPlaceholderText('输入框占位文本'); lay.addWidget(ed)
        pb = QProgressBar(); pb.setRange(0, 100); pb.setValue(62); pb.setTextVisible(True); lay.addWidget(pb)
        cb = QComboBox(); cb.addItems(['下拉项 A', '下拉项 B']); lay.addWidget(cb)
        w.setFixedWidth(430)
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
        w.show()
        for _ in range(3): app.processEvents()
        w.adjustSize()
        for _ in range(2): app.processEvents()
        pm = w.grab(); pm.save(os.path.join(OUT, filename))
        print('saved', filename, pm.width(), 'x', pm.height())
        w.hide()
    finally:
        ut.TOKENS_LIGHT.clear(); ut.TOKENS_LIGHT.update(old)


sheet(CUR, '现行配色（TOKENS_LIGHT）', 'A_current.png')
sheet(PROP, '报告建议配色（#2C6E94 等）', 'B_proposed.png')
print('done')
