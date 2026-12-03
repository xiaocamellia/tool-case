
import sys
from PyQt5.QtWidgets import QApplication
app = QApplication(sys.argv)
from radar_tool.ui_theme import build_stylesheet
css = build_stylesheet('light')
import re, os
imgs = re.findall(r'image: url\(([^)]+)\)', css)
print('arrow_rules=', css.count('::up-arrow') + css.count('::down-arrow'))
print('imgs=', imgs)
print('all_exist=', all(os.path.exists(p) for p in imgs), 'count=', len(imgs))
print('fontsize_in_css=', css.count('font-size'))
print('has_spinbutton_rule=', 'QSpinBox::up-button' in css)
