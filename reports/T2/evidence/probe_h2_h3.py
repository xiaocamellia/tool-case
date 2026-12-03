
# -*- coding: utf-8 -*-
"""T2 实证 B：圆角容器裁剪（H3）像素级验证 + H2 结果落盘（UTF-8 JSON）。"""
import os, sys, json, math, glob, re, ast
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
ROOT = r'C:\Users\23902\Desktop\projeect\tool-case'
OUT = os.path.join(ROOT, 'reports', 'T2', 'evidence')
sys.path.insert(0, ROOT)
from PyQt5.QtWidgets import QApplication, QFrame, QPushButton, QVBoxLayout, QWidget
from PyQt5.QtGui import QImage, QColor, QRegion, QPainterPath
from PyQt5.QtCore import Qt, QRect, QPoint
import radar_tool.ui_theme as T

app = QApplication(sys.argv)
app.setStyle('Fusion')
res = {}

# ---------- H2 ----------
labels = set()
for p in glob.glob(os.path.join(ROOT, 'radar_tool', '*.py')):
    src = open(p, encoding='utf-8').read()
    for m in re.finditer(r"QPushButton\(\s*['\"]([^'\"]{1,40})['\"]", src):
        labels.add(m.group(1))
rows = []
for txt in labels:
    b = QPushButton(txt); b.setFont(T.make_font('fs13'))
    rows.append([b.sizeHint().width(), txt])
rows.sort(reverse=True)
q = QPushButton('国' * 10); q.setFont(T.make_font('fs13'))
w10 = q.sizeHint().width()
res['H2'] = {
    'unique_labels': len(rows),
    'over_220': [[w, t] for w, t in rows if w > 220],
    'over_220_count': len([1 for w, _ in rows if w > 220]),
    'top10': rows[:10],
    'width_10_cjk': w10,
    'chars_fit_220': round(220.0 * 10 / w10, 2),
    'ctrlMaxW': T.SIZES_PX['ctrlMaxW'],
}

# AST：43 处 setMaximumWidth 的接收者类型（按属性名解析）
recv = {}
for p in glob.glob(os.path.join(ROOT, 'radar_tool', '*.py')):
    tree = ast.parse(open(p, encoding='utf-8').read())
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        local = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
                f = n.value.func
                cname = getattr(f, 'id', None) or getattr(f, 'attr', None)
                if cname and cname[:1].isupper():
                    for tg in n.targets:
                        try:
                            local[ast.unparse(tg)] = cname
                        except Exception:
                            pass
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and getattr(n.func, 'attr', '') == 'setMaximumWidth':
                try:
                    key = ast.unparse(n.func.value)
                except Exception:
                    key = '?'
                cls = local.get(key, 'unresolved')
                recv.setdefault(cls, []).append(os.path.basename(p) + ':' + str(n.lineno))
res['H2_ast'] = {k: {'n': len(v), 'sites': v} for k, v in recv.items()}

# ---------- H3：圆角裁剪像素级实测 ----------
CHILD = QColor(43, 43, 43)
CARD = QColor(247, 247, 247)

class Child(QWidget):
    def paintEvent(self, e):
        p = __import__('PyQt5.QtGui', fromlist=['QPainter']).QPainter(self)
        p.fillRect(self.rect(), CHILD)
        p.end()

def build(radius, margin, use_mask):
    f = QFrame(); f.setObjectName('card'); f.resize(240, 160)
    f.setStyleSheet('QFrame#card{background:#F7F7F7;border:1px solid #DDDDDD;border-radius:%dpx;}' % radius)
    lay = QVBoxLayout(f); lay.setContentsMargins(margin, margin, margin, margin); lay.setSpacing(0)
    c = Child(); c.setFixedSize(240 - 2 * margin, 160 - 2 * margin)
    lay.addWidget(c)
    if use_mask:
        path = QPainterPath(); path.addRoundedRect(0.0, 0.0, 240.0, 160.0, radius, radius)
        reg = QRegion(path.toFillPolygon().toPolygon())
        f.setMask(reg)
    return f

def sample(img, radius, tag, margin, use_mask):
    img.save(os.path.join(OUT, 'h3_%s.png' % tag))
    # 角落 12x12 内与子控件色一致的像素数（越大=圆角越被方角子控件吃掉）
    eaten = 0
    for y in range(12):
        for x in range(12):
            if img.pixelColor(x, y) == CHILD:
                eaten += 1
    # 解析圆角在角落应排除的面积（r^2 - pi r^2/4）
    theory = radius * radius * (1 - math.pi / 4)
    # 遮罩锯齿：mask 区域与解析圆角在 20x20 角落的逐像素差异
    jag = None
    return {'tag': tag, 'radius': radius, 'margin': margin, 'mask': use_mask,
            'corner_child_px': eaten, 'theory_uncovered_px': round(theory, 2),
            'corner_pixels': [[x, y, img.pixelColor(x, y).name()] for x, y in [(0,0),(1,1),(2,2),(4,4),(8,8)]]}

cases = [('r4_m0', 4, 0, False), ('r10_m0', 10, 0, False), ('r10_m16', 10, 16, False), ('r10_m0_mask', 10, 0, True)]
h3 = []
for tag, r, m, mk in cases:
    w = build(r, m, mk)
    w.show()
    img = w.grab().toImage()
    h3.append(sample(img, r, tag, m, mk))
    w.close()

# 遮罩锯齿量化：1bit 掩码 vs 解析内圆（半径10，角落20x20）
w = build(10, 0, True); w.show()
mask = w.mask()
mismatch = 0
for y in range(20):
    for x in range(20):
        cx, cy = 10.0, 10.0
        inside = (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= 100.0
        if mask.contains(QPoint(x, y)) != inside:
            mismatch += 1
h3.append({'tag': 'mask_jagged', 'radius': 10, 'corner_mismatch_px': mismatch, 'corner_area': 400})
res['H3'] = h3
w.close()

with open(os.path.join(OUT, 'probe_result.json'), 'w', encoding='utf-8') as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print('OK wrote probe_result.json; H3 corner_child_px=', [c['corner_child_px'] for c in h3 if 'corner_child_px' in c],
      'mask_mismatch=', mismatch)
print('H2 over220=', res['H2']['over_220_count'], 'QPushButton receivers=', res['H2_ast'].get('QPushButton', {}).get('n', 0))
