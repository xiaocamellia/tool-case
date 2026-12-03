# -*- coding: utf-8 -*-
"""T2-T8 改动证据截图（windows 平台真实渲染）。"""
import os, sys
sys.path.insert(0, os.getcwd())
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QGroupBox, QLabel, QProgressBar
from PyQt5.QtCore import Qt
app = QApplication(sys.argv)
import radar_tool.ui_theme as ut
ut.apply_global_theme(app)

OUT = os.path.join('artifacts', 'ui_verify2')
os.makedirs(OUT, exist_ok=True)

def save(widget, name):
    widget.setAttribute(Qt.WA_DontShowOnScreen, True)
    widget.show()
    for _ in range(4):
        app.processEvents()
    pm = widget.grab()
    pm.save(os.path.join(OUT, name))
    print('saved', name, pm.width(), 'x', pm.height())
    widget.hide()

# 1) T5 进度条三态（外置百分比）
from radar_tool.ui_layout import LabeledProgressBar
host = QWidget(); lay = QVBoxLayout(host); lay.setContentsMargins(16, 12, 16, 12); lay.setSpacing(10)
for v in (0, 43, 100):
    pb = LabeledProgressBar(); pb.setRange(0, 100); pb.setValue(v); pb.bar.setFixedWidth(300)
    lay.addWidget(pb)
host.setFixedWidth(400)
save(host, '01_progress_percent.png')

# 2) T3/T6 真值复核统计键值行
from radar_tool.main_window import MainWindow
mw = MainWindow(); mw.resize(1200, 1500); mw.show()
for _ in range(3): app.processEvents()
idx = next((i for i in range(mw.feature_tabs.count()) if '真值复核' in mw.feature_tabs.tabText(i)), None)
mw.feature_tabs.setCurrentIndex(idx)
for _ in range(6): app.processEvents()
page = mw.feature_tabs.widget(idx)
gb = next((g for g in page.findChildren(QGroupBox) if '时间插值' in g.title()), None)
print('group:', gb is not None)
if gb is not None:
    gb.setFixedWidth(600)
    save(gb, '02_stats_keyvalue.png')
mw.close()

# 3) T4 阵列表字体（模板生成区）
from radar_tool.array_designer import ArrayDesignerPanel
p = ArrayDesignerPanel(); p.resize(1180, 420); p.show()
for _ in range(4): app.processEvents()
save(p, '03_array_font.png')

# 4) T7/T8 色阶：用 hint/muted 标签 + 占位文本组
host2 = QWidget(); l2 = QVBoxLayout(host2); l2.setContentsMargins(16, 12, 16, 12); l2.setSpacing(8)
from radar_tool.ui_theme import set_text_tone, make_font
for tone, txt in [('', '主文本 n900: 雷达现有帧率 128.000 ms'),
                  ('muted', 'muted n600: 雷达现有帧率 128.000 ms')]:
    lab = QLabel(txt); set_text_tone(lab, tone); l2.addWidget(lab)
hint = QLabel('textHint n500: 录入参数后自动计算'); hint.setObjectName('textHint'); l2.addWidget(hint)
empty = QLabel('emptyHint: 在左侧加载数据集并勾选参数后点击绘制'); empty.setObjectName('emptyHint'); l2.addWidget(empty)
host2.setFixedWidth(460)
save(host2, '04_color_ladder.png')
print('done')
