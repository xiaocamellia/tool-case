"""工具首页（布局 B）：顶部搜索 + 左侧分类 + 最近使用 + 工具卡片网格。

职责边界
--------
* 只做「发现与打开工具」：搜索 / 分类过滤 / 最近使用 / 卡片点击，
  打开动作通过 :attr:`HomePanel.tool_opened`（参数为完整页签名）交给
  ``MainWindow`` 切换到既有页签工作区，不绕过懒加载。
* 所有颜色 / 字号 / 圆角取自 ``ui_theme.TOKENS``，组件内不写色值字面量
  （图标绘制走 TOKENS 的 QColor 转换，属代码取令牌，不是硬编码）。
* 卡片 hover 显隐的收藏 / 更多按钮位于卡片头部布局中，不改变卡片尺寸。
* 最近使用与收藏持久化在 ``settings_store``（键：``home/recent_tools`` /
  ``home/favorites``，逗号分隔的工具 key）。
"""

from __future__ import annotations

from PyQt5.QtCore import QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen
from PyQt5.QtCore import QPointF
from PyQt5.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from .settings_store import settings
from .ui_theme import (
    SIZES_PX, SPACING_PX, TOKENS, RadarEmblem, apply_font_roles,
    make_line_icon, qcolor,
    repolish, set_prop, screen_device_pixel_ratio, set_button_icon,
    set_text_tone,
)

# ==========================================================================
# 工具注册表（描述文案按 README 模块表收敛，不出现版本/评分等无关信息）
# ==========================================================================

#: key -> (完整页签名, 说明, 分类 key, 图标 glyph)
TOOL_SPECS = {
    'viz':    ('数据复核', '雷达数据版本化处理、多图绘制与 GPS 真值复核',    'data',  'viz'),
    'fmt':    ('格式转换',       'TR 幅相参数 TXT/BIN 严格转换与逐帧校验',   'data',  'fmt'),
    'spectrum': ('频谱分析',     '任意列 FFT、功率谱、瀑布图与周期性跳点诊断', 'data',  'spectrum'),
    'checksum': ('校验计算',    '多算法校验与多进制输入输出，方案可保存重算', 'calc', 'checksum'),
    'sim':    ('干涉仪测向仿真', '阵列构型配置与 DOA 估计算法性能仿真',       'sim',   'sim'),
    'array':  ('阵列设计助手',   '阵列构型搭建与方向图快速设计评估',          'sim',   'array'),
    'calib':  ('测向校正自动化', '标定数据导入、参数寻优与误差对比',          'calc',  'calib'),
    'calc':   ('指标计算器',     '天线 / 雷达 / 链路 / 测向工程计算合集',     'calc',  'calc'),
    'exp':    ('试验记录助手',   '结构化试验记录与 Word 报告一键导出',        'record', 'exp'),
    'coord':  ('坐标系账本',     '坐标系变换登记、查询与误差预算',            'record', 'coord'),
    'game':   ('摸鱼游戏',       '频谱 2048 等四款休闲小游戏',               'other',  'game'),
}

#: 分类（含全部共 6 项，满足 6–9 个；项高 36–40px，选中淡背景见 QSS；
#: 第三列为折叠态短标（双字，64px 轨可辨识），完整名由 tooltip 承载）
CATEGORIES = [
    ('all',    '全部工具', '全部'),
    ('data',   '数据处理', '数据'),
    ('sim',    '仿真设计', '仿真'),
    ('calc',   '校正计算', '校正'),
    ('record', '记录账本', '记录'),
    ('other',  '其他',     '其他'),
]

_CATEGORY_ICONS = {
    'all': 'home',
    'data': 'filter',
    'sim': 'marker',
    'calc': 'calc',
    'record': 'file',
    'other': 'play',
}

_RECENT_KEY = 'home/recent_tools'
_FAV_KEY = 'home/favorites'
_MAX_RECENT = 6
_MAX_COLS = 4

# ==========================================================================
# 持久化
# ==========================================================================

def _load_keys(key):
    raw = settings.get(key, '') or ''
    return [item for item in str(raw).split(',') if item]


def _save_keys(key, keys):
    settings.set(key, ','.join(keys))
    settings.sync()


def record_recent(tab_name):
    """把打开过的工具写入「最近使用」（去重、置顶、截断）。"""
    tool_key = next((k for k, v in TOOL_SPECS.items() if v[0] == tab_name), None)
    if tool_key is None:
        return
    keys = [k for k in _load_keys(_RECENT_KEY) if k != tool_key]
    keys.insert(0, tool_key)
    _save_keys(_RECENT_KEY, keys[:_MAX_RECENT])


# ==========================================================================
# 图标：单色线性 glyph（禁 emoji / 彩色功能图标）
# ==========================================================================

def _draw_glyph(kind, painter, rect, color=None):
    """在 rect 内绘制 1.6px 描边的线性 glyph（坐标全部相对 rect）。

    ``color``：描边色（默认主色）；工具卡按 :data:`_GLYPH_HUE` 取色相环令牌。
    """
    from PyQt5.QtCore import QPointF

    x, y = rect.x(), rect.y()
    w, h = rect.width(), rect.height()
    color = QColor(color) if color else QColor(TOKENS['primary'])
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    def pt(fx, fy):
        return QPointF(x + fx * w, y + fy * h)

    if kind == 'viz':                      # 折线图 + 真值虚线（数据复核）
        painter.drawPolyline([pt(0.08, 0.75), pt(0.32, 0.45), pt(0.52, 0.6),
                              pt(0.72, 0.3), pt(0.94, 0.42)])
        dash = QPen(color, 1.6, Qt.DashLine)
        dash.setCapStyle(Qt.RoundCap)
        painter.setPen(dash)
        painter.drawPolyline([pt(0.08, 0.82), pt(0.34, 0.56), pt(0.62, 0.68),
                              pt(0.94, 0.44)])
        painter.setPen(pen)
        painter.drawLine(QPointF(x + 0.06 * w, y + 0.2 * h), QPointF(x + 0.06 * w, y + 0.9 * h))
        painter.drawLine(QPointF(x + 0.06 * w, y + 0.9 * h), QPointF(x + 0.96 * w, y + 0.9 * h))
    elif kind == 'truth':                  # 双曲线对齐
        painter.drawPolyline([pt(0.06, 0.68), pt(0.34, 0.4), pt(0.62, 0.52), pt(0.94, 0.26)])
        dash = QPen(color, 1.6, Qt.DashLine)
        dash.setCapStyle(Qt.RoundCap)
        painter.setPen(dash)
        painter.drawPolyline([pt(0.06, 0.8), pt(0.34, 0.54), pt(0.62, 0.66), pt(0.94, 0.42)])
    elif kind == 'sim':                    # 测向波束
        painter.drawEllipse(QPointF(x + 0.2 * w, y + 0.78 * h), 2.2, 2.2)
        for scale in (0.3, 0.55, 0.8):
            path = QPainterPath(QPointF(x + 0.2 * w, y + 0.78 * h))
            path.arcTo(QRectF(x + 0.2 * w - scale * w, y + 0.78 * h - scale * h,
                              2 * scale * w, 2 * scale * h), 300, 60)
            painter.drawPath(path)
    elif kind == 'calib':                  # 准星
        painter.drawEllipse(QPointF(x + 0.5 * w, y + 0.5 * h), 0.32 * w, 0.32 * h)
        painter.drawLine(QPointF(x + 0.5 * w, y + 0.08 * h), QPointF(x + 0.5 * w, y + 0.3 * h))
        painter.drawLine(QPointF(x + 0.5 * w, y + 0.7 * h), QPointF(x + 0.5 * w, y + 0.92 * h))
        painter.drawLine(QPointF(x + 0.08 * w, y + 0.5 * h), QPointF(x + 0.3 * w, y + 0.5 * h))
        painter.drawLine(QPointF(x + 0.7 * w, y + 0.5 * h), QPointF(x + 0.92 * w, y + 0.5 * h))
    elif kind == 'array':                  # 阵元点阵
        for row in range(3):
            for col in range(3):
                cx, cy = x + (0.22 + 0.28 * col) * w, y + (0.22 + 0.28 * row) * h
                if row == 1 and col == 1:
                    painter.setBrush(color)
                    painter.drawEllipse(QPointF(cx, cy), 2.6, 2.6)
                    painter.setBrush(Qt.NoBrush)
                else:
                    painter.drawEllipse(QPointF(cx, cy), 1.8, 1.8)
    elif kind == 'calc':                   # 计算器
        path = QPainterPath()
        path.addRoundedRect(QRectF(x + 0.16 * w, y + 0.1 * h, 0.68 * w, 0.8 * h), 2, 2)
        painter.drawPath(path)
        painter.drawLine(QPointF(x + 0.26 * w, y + 0.34 * h), QPointF(x + 0.74 * w, y + 0.34 * h))
        painter.drawEllipse(QPointF(x + 0.34 * w, y + 0.56 * h), 1.6, 1.6)
        painter.drawEllipse(QPointF(x + 0.5 * w, y + 0.56 * h), 1.6, 1.6)
        painter.drawEllipse(QPointF(x + 0.66 * w, y + 0.56 * h), 1.6, 1.6)
        painter.drawLine(QPointF(x + 0.3 * w, y + 0.74 * h), QPointF(x + 0.7 * w, y + 0.74 * h))
    elif kind == 'fmt':                    # 双向转换
        painter.drawLine(QPointF(x + 0.1 * w, y + 0.36 * h), QPointF(x + 0.88 * w, y + 0.36 * h))
        painter.drawLine(QPointF(x + 0.74 * w, y + 0.22 * h), QPointF(x + 0.9 * w, y + 0.36 * h))
        painter.drawLine(QPointF(x + 0.74 * w, y + 0.5 * h), QPointF(x + 0.9 * w, y + 0.36 * h))
        painter.drawLine(QPointF(x + 0.9 * w, y + 0.68 * h), QPointF(x + 0.12 * w, y + 0.68 * h))
        painter.drawLine(QPointF(x + 0.26 * w, y + 0.54 * h), QPointF(x + 0.1 * w, y + 0.68 * h))
        painter.drawLine(QPointF(x + 0.26 * w, y + 0.82 * h), QPointF(x + 0.1 * w, y + 0.68 * h))
    elif kind == 'checksum':             # 对勾校验
        path = QPainterPath()
        path.addRoundedRect(QRectF(x + 0.08 * w, y + 0.08 * h, 0.84 * w, 0.84 * h), 3, 3)
        painter.drawPath(path)
        painter.drawPolyline([
            QPointF(x + 0.2 * w, y + 0.52 * h),
            QPointF(x + 0.42 * w, y + 0.74 * h),
            QPointF(x + 0.8 * w, y + 0.28 * h),
        ])
    elif kind == 'exp':                    # 文档
        path = QPainterPath()
        path.addRoundedRect(QRectF(x + 0.22 * w, y + 0.1 * h, 0.56 * w, 0.8 * h), 2, 2)
        painter.drawPath(path)
        painter.drawLine(QPointF(x + 0.34 * w, y + 0.36 * h), QPointF(x + 0.66 * w, y + 0.36 * h))
        painter.drawLine(QPointF(x + 0.34 * w, y + 0.54 * h), QPointF(x + 0.66 * w, y + 0.54 * h))
        painter.drawLine(QPointF(x + 0.34 * w, y + 0.72 * h), QPointF(x + 0.56 * w, y + 0.72 * h))
    elif kind == 'coord':                  # 坐标轴
        origin = QPointF(x + 0.24 * w, y + 0.76 * h)
        painter.drawLine(origin, QPointF(x + 0.9 * w, y + 0.76 * h))
        painter.drawLine(origin, QPointF(x + 0.24 * w, y + 0.12 * h))
        painter.drawLine(origin, QPointF(x + 0.72 * w, y + 0.24 * h))
    elif kind == 'spectrum':               # 频谱柱
        painter.drawLine(QPointF(x + 0.1 * w, y + 0.9 * h), QPointF(x + 0.92 * w, y + 0.9 * h))
        painter.drawLine(QPointF(x + 0.1 * w, y + 0.9 * h), QPointF(x + 0.1 * w, y + 0.12 * h))
        for cx, hh in ((0.28, 0.35), (0.44, 0.72), (0.60, 0.5), (0.76, 0.22)):
            painter.drawLine(QPointF(x + cx * w, y + 0.9 * h),
                             QPointF(x + cx * w, y + (0.9 - hh) * h))
    elif kind == 'game':                   # 播放三角
        path = QPainterPath()
        path.moveTo(pt(0.34, 0.24))
        path.lineTo(pt(0.8, 0.5))
        path.lineTo(pt(0.34, 0.76))
        path.closeSubpath()
        painter.drawPath(path)
    else:                                  # 兜底：方块
        path = QPainterPath()
        path.addRoundedRect(QRectF(x + 0.2 * w, y + 0.2 * h, 0.6 * w, 0.6 * h), 3, 3)
        painter.drawPath(path)


#: 工具图标色相环分配（icon1..8；12 工具 / 8 色相，网格相邻不同色、
#: 远距复用；《视觉层优化方案 v1》§1.6）。
_GLYPH_HUE = {
    'viz': 1, 'truth': 2, 'fmt': 3,
    'spectrum': 6, 'checksum': 4, 'sim': 5,
    'array': 8, 'calib': 7, 'calc': 1,
    'exp': 3, 'coord': 4, 'game': 5,
}


class ToolIcon(QLabel):
    """同色相 8% chip 底 + 线性 glyph（颜色全取 TOKENS 色相环）。

    ``size`` 可调（首页卡片/工作区栏默认 28）；chip 圆角与字形边距按比例缩放。
    """

    def __init__(self, kind, parent=None, size=28):
        super().__init__(parent)
        self._kind = kind
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def set_kind(self, kind):
        """切换 glyph（工作区栏随页签换身份色用）。"""
        self._kind = kind
        self.update()

    def paintEvent(self, event):
        hue = _GLYPH_HUE.get(self._kind, 1)
        size = self.width()
        margin = max(2, int(round(size * 6 / 28)))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(TOKENS[f'iconChip{hue}']))
        painter.drawRoundedRect(self.rect(), 8, 8)
        glyph = QRect(margin, margin, size - 2 * margin, size - 2 * margin)
        _draw_glyph(self._kind, painter, glyph, TOKENS[f'icon{hue}'])
        painter.end()


# ==========================================================================
# 两行省略说明文字
# ==========================================================================

class ElidedLabel(QLabel):
    """最多 max_lines 行、超出用省略号收尾的说明文字（12px）。"""

    def __init__(self, max_lines=2, parent=None):
        super().__init__(parent)
        self._max_lines = max_lines
        self._source = ''
        self.setWordWrap(False)
        self.setTextFormat(Qt.PlainText)

    def set_elided_text(self, text):
        self._source = text or ''
        self._update_elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        self._update_elide()

    def _update_elide(self):
        text = self._source
        if not text:
            self.setText('')
            return
        fm = self.fontMetrics()
        avail = max(self.width() - 2, 1)
        if fm.horizontalAdvance(text) <= avail:
            self.setText(text)
            return
        # 按字符贪心折行（中文无空格），超出 max_lines 时末行省略号收尾
        lines = []
        current = ''
        for ch in text:
            candidate = current + ch
            if fm.horizontalAdvance(candidate) <= avail:
                current = candidate
            else:
                lines.append(current)
                current = ch
        if current:
            lines.append(current)
        if len(lines) <= self._max_lines:
            self.setText('\n'.join(lines))
            return
        kept = lines[:self._max_lines - 1]
        rest = text[len(''.join(kept)):]
        last = fm.elidedText(rest, Qt.ElideRight, avail)
        self.setText('\n'.join(kept + [last]) if kept else last)


# ==========================================================================
# 工具卡片
# ==========================================================================

def _glyph_icon(kind, size=14):
    """把 ToolIcon 的线性 glyph 渲染成 QIcon（用于最近使用芯片等）。"""
    from PyQt5.QtGui import QIcon, QPixmap
    hue = _GLYPH_HUE.get(kind, 1)
    dpr = screen_device_pixel_ratio()
    px = max(1, int(round(size * dpr)))
    pix = QPixmap(px, px)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(px / float(size), px / float(size))
    _draw_glyph(kind, painter, QRect(1, 1, size - 2, size - 2), TOKENS[f'icon{hue}'])
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return QIcon(pix)


class ToolCard(QFrame):
    """整卡可点；hover 显隐收藏/更多（不改变卡片尺寸）。"""

    def __init__(self, spec_key, tab_name, desc, glyph, favorite=False, parent=None):
        super().__init__(parent)
        self._key = spec_key
        self.tab_name = tab_name
        self._pressed = False
        self._open_requested = False

        self.setObjectName('toolCard')
        self.setAttribute(Qt.WA_Hover, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(SIZES_PX['homeCardH'])

        layout = QVBoxLayout()
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(SPACING_PX['sp3'])
        self.setLayout(layout)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(SPACING_PX['sp4'])
        icon = ToolIcon(glyph, size=32)
        head.addWidget(icon)
        name = QLabel(tab_name)
        name.setObjectName('toolCardName')
        head.addWidget(name, 1)
        layout.addLayout(head)

        desc_label = ElidedLabel(2)
        desc_label.setObjectName('toolCardDesc')
        desc_label.set_elided_text(desc)
        desc_label.setToolTip(desc)
        layout.addWidget(desc_label, 1)

        spec = TOOL_SPECS.get(spec_key)
        cat_key = spec[2] if spec else 'other'
        cat_name = next((c[1] for c in CATEGORIES if c[0] == cat_key), '')
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(SPACING_PX['sp2'])
        cat_label = QLabel(cat_name)
        cat_label.setObjectName('toolCardMeta')
        meta_row.addWidget(cat_label)
        meta_row.addStretch(1)
        enter_label = QLabel('打开 →')
        enter_label.setObjectName('toolCardOpen')
        meta_row.addWidget(enter_label)
        layout.addLayout(meta_row)

        # ---- hover 操作按钮：纳入标题行，避免绝对坐标定位 ----
        self._actions = QFrame(self)
        self._actions.setObjectName('toolCardActions')
        actions_layout = QHBoxLayout()
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(SPACING_PX['sp2'])
        self._actions.setLayout(actions_layout)

        self._btn_fav = QToolButton(self._actions)
        self._btn_fav.setObjectName('cardIconButton')
        self._btn_fav.setCheckable(True)
        self._btn_fav.setChecked(favorite)
        self._btn_fav.setFixedSize(SIZES_PX['hSm'], SIZES_PX['hSm'])
        self._btn_fav.setToolTip('收藏' if not favorite else '取消收藏')
        self._fav_icon = self._make_star_icon(favorite)
        self._btn_fav.setIcon(self._fav_icon)
        self._btn_fav.clicked.connect(self._on_fav_clicked)

        self._btn_more = QToolButton(self._actions)
        self._btn_more.setObjectName('cardIconButton')
        self._btn_more.setFixedSize(SIZES_PX['hSm'], SIZES_PX['hSm'])
        self._btn_more.setPopupMode(QToolButton.InstantPopup)
        self._btn_more.setToolTip('更多操作')
        self._btn_more.setIcon(self._make_dots_icon())
        menu = QMenu(self._btn_more)
        menu.addAction('打开', self._emit_open)
        menu.addAction('复制工具名称', self._copy_name)
        self._btn_more.setMenu(menu)

        actions_layout.addWidget(self._btn_fav)
        actions_layout.addWidget(self._btn_more)
        head.addWidget(self._actions, 0, Qt.AlignRight | Qt.AlignVCenter)
        self._actions.hide()
        apply_font_roles(self)

    # ---- 图标 ----
    def _make_star_icon(self, filled):
        from PyQt5.QtGui import QIcon, QPixmap
        dpr = screen_device_pixel_ratio()
        px = max(1, int(round(16 * dpr)))
        pix = QPixmap(px, px)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.scale(px / 16.0, px / 16.0)
        color = QColor(TOKENS['primary']) if filled else QColor(TOKENS['n500'])
        pen = QPen(color, 1.4)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        if filled:
            painter.setBrush(color)
        else:
            painter.setBrush(Qt.NoBrush)
        path = QPainterPath()
        import math
        for i in range(5):
            outer = math.pi / 2 + i * 2 * math.pi / 5
            inner = outer + math.pi / 5
            ox, oy = 8 + 5.6 * math.cos(outer), 8 - 5.6 * math.sin(outer)
            ix, iy = 8 + 2.4 * math.cos(inner), 8 - 2.4 * math.sin(inner)
            if i == 0:
                path.moveTo(ox, oy)
            else:
                path.lineTo(ox, oy)
            path.lineTo(ix, iy)
        path.closeSubpath()
        painter.drawPath(path)
        painter.end()
        pix.setDevicePixelRatio(dpr)
        return QIcon(pix)

    def _make_dots_icon(self):
        from PyQt5.QtGui import QIcon, QPixmap
        dpr = screen_device_pixel_ratio()
        px = max(1, int(round(16 * dpr)))
        pix = QPixmap(px, px)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.scale(px / 16.0, px / 16.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(TOKENS['n600']))
        for dx in (3.0, 8.0, 13.0):
            painter.drawEllipse(QPointF(dx + 1.3, 9.3), 1.3, 1.3)
        painter.end()
        pix.setDevicePixelRatio(dpr)
        return QIcon(pix)

    # ---- hover 显隐 ----
    def enterEvent(self, event):
        super().enterEvent(event)
        self._actions.show()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        # 光标可能已移到浮层子控件上，延后判定
        QTimer.singleShot(0, self._maybe_hide_actions)

    def _maybe_hide_actions(self):
        if self._actions.isVisible():
            if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                self._actions.hide()

    # ---- 交互 ----
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.setProperty('pressed', 'true')
            repolish(self)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        was_pressed = self._pressed
        self._pressed = False
        self.setProperty('pressed', 'false')
        repolish(self)
        if (was_pressed and event.button() == Qt.LeftButton
                and self.rect().contains(event.pos())):
            self._emit_open()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._emit_open()
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._emit_open()
            return
        super().keyPressEvent(event)

    def _emit_open(self):
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, HomePanel):
            parent = parent.parentWidget()
        if parent is not None:
            parent._open_tool(self._key, self.tab_name)

    def _on_fav_clicked(self, checked):
        favorites = _load_keys(_FAV_KEY)
        if checked and self._key not in favorites:
            favorites.append(self._key)
        elif not checked and self._key in favorites:
            favorites.remove(self._key)
        _save_keys(_FAV_KEY, favorites)
        self._btn_fav.setIcon(self._make_star_icon(checked))
        self._btn_fav.setToolTip('取消收藏' if checked else '收藏')

    def _copy_name(self):
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(self.tab_name)


# ==========================================================================
# 首页
# ==========================================================================

class HomePanel(QWidget):
    """启动默认页：搜索 + 分类 + 最近使用 + 自适应工具卡片网格。"""

    #: 完整页签名
    tool_opened = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('homeRoot')
        self._available_names = set()
        self._category = 'all'
        self._query = ''
        self._columns = 0
        self._cards = []
        self._build_ui()

    # ---- UI 骨架 ----
    def _make_section_header(self, title):
        """区块标题行：主色强调条 + 标题 + 计数（计数空时只留标题）。"""
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACING_PX['sp4'])
        accent = QFrame()
        accent.setObjectName('sectionAccent')
        accent.setFixedSize(3, 14)
        row.addWidget(accent, 0, Qt.AlignVCenter)
        label = QLabel(title)
        label.setObjectName('sectionTitle')
        row.addWidget(label, 0, Qt.AlignVCenter)
        count = QLabel('')
        count.setObjectName('textHint')
        row.addWidget(count, 0, Qt.AlignVCenter)
        row.addStretch(1)
        apply_font_roles(host)
        return host, label, count

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)


        # 主体：左分类 + 右内容
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self._nav = QFrame()
        self._nav.setObjectName('homeNav')
        self._nav.setFixedWidth(SIZES_PX['navW'])
        nav_layout = QVBoxLayout(self._nav)
        nav_layout.setContentsMargins(8, 12, 8, 12)
        nav_layout.setSpacing(4)

        nav_head = QHBoxLayout()
        nav_head.setSpacing(4)
        self._nav_title = QLabel('工具分类')
        self._nav_title.setObjectName('textMuted')
        nav_head.addWidget(self._nav_title, 1)
        self._btn_collapse = QPushButton('«')
        self._btn_collapse.setObjectName('navCollapse')
        self._btn_collapse.setFixedWidth(28)
        self._btn_collapse.setToolTip('收起分类栏')
        self._btn_collapse.clicked.connect(self._toggle_nav)
        nav_head.addWidget(self._btn_collapse)
        nav_layout.addLayout(nav_head)

        self._category_list = QListWidget()
        self._category_list.setObjectName('categoryList')
        self._category_list.setFrameShape(QFrame.NoFrame)
        for key, label, glyph in CATEGORIES:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, key)
            item.setIcon(make_line_icon(_CATEGORY_ICONS.get(key, 'file'), TOKENS['n600'], 16))
            item.setSizeHint(QSize(0, 38))
            self._category_list.addItem(item)
        self._category_list.setCurrentRow(0)
        self._category_list.currentRowChanged.connect(self._on_category_changed)
        nav_layout.addWidget(self._category_list, 1)
        body.addWidget(self._nav)

        # 内容区（滚动）
        scroll = QScrollArea()
        scroll.setObjectName('homeScroll')
        # 首页是卡片墙，卡片数量/列数随窗口变化，整页滚动是产品语义；
        # 工具页仍受“整页不滚动”约束（见 radar_tool/ui_audit.py A01）。
        scroll.setProperty('pageScrollAllowed', True)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(24, 16, 24, 24)
        self._content_layout.setSpacing(0)
        scroll.setWidget(self._content)
        body.addWidget(scroll, 1)
        root.addLayout(body, 1)

        # 顶部 Hero 区：标题 + 副标题 + 搜索框对齐成同一视觉带
        hero = QFrame()
        hero.setObjectName('homeHero')
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(20, 12, 20, 12)
        hero_layout.setSpacing(16)

        hero_text = QVBoxLayout()
        hero_text.setContentsMargins(0, 0, 0, 0)
        hero_text.setSpacing(4)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title_row.addWidget(RadarEmblem(36, chipped=True), 0, Qt.AlignVCenter)
        hero_title = QLabel('便携化雷达工具箱')
        hero_title.setObjectName('homeTitle')
        title_row.addWidget(hero_title)
        self._home_badge = QLabel('离线单机')
        self._home_badge.setObjectName('homeBadge')
        title_row.addWidget(self._home_badge)
        title_row.addStretch(1)
        hero_text.addLayout(title_row)

        hero_sub = QLabel('面向外场试验、暗室标定与算法预演的一站式工程工作台')
        hero_sub.setObjectName('homeSubtitle')
        hero_text.addWidget(hero_sub)
        hero_layout.addLayout(hero_text, 1)

        self.search = QLineEdit()
        self.search.setObjectName('homeSearch')
        self.search.setPlaceholderText('搜索工具名称、说明或分类')
        self.search.setClearButtonEnabled(True)
        self.search.addAction(
            make_line_icon('zoom', TOKENS['n500'], 16),
            QLineEdit.LeadingPosition,
        )
        self.search.textChanged.connect(self._on_search_changed)
        self.search.returnPressed.connect(self._open_first_result)
        self.search.setMinimumWidth(240)
        self.search.setMaximumWidth(340)
        hero_layout.addWidget(self.search, 0, Qt.AlignVCenter)
        self._content_layout.addWidget(hero)
        self._content_layout.addSpacing(12)

        # 最近使用
        (self._recent_header, self._recent_title,
         self._recent_count) = self._make_section_header('最近使用')
        self._content_layout.addWidget(self._recent_header)
        recent_row = QHBoxLayout()
        recent_row.setContentsMargins(0, 8, 0, 0)
        recent_row.setSpacing(8)
        self._recent_host = QWidget()
        self._recent_layout = QHBoxLayout(self._recent_host)
        self._recent_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_layout.setSpacing(8)
        recent_row.addWidget(self._recent_host, 1)
        self._content_layout.addLayout(recent_row)
        self._recent_hint = QLabel('打开过的工具会出现在这里')
        self._recent_hint.setObjectName('textHint')
        self._recent_hint.setContentsMargins(0, 8, 0, 0)
        self._content_layout.addWidget(self._recent_hint)

        self._content_layout.addSpacing(14)

        # 区块标题 + 卡片网格
        (self._grid_header, self._grid_title,
         self._grid_count) = self._make_section_header('全部工具')
        self._content_layout.addWidget(self._grid_header)
        self._content_layout.addSpacing(10)

        self._grid_host = QWidget()
        self._grid_layout = QGridLayout(self._grid_host)
        self._grid_layout.setContentsMargins(0, 0, 0, 0)
        self._grid_layout.setSpacing(12)
        self._content_layout.addWidget(self._grid_host)

        # 空状态（搜索无结果）
        self._empty = QFrame()
        self._empty.setObjectName('emptyState')
        self._empty.setMinimumHeight(196)
        empty_layout = QVBoxLayout(self._empty)
        empty_layout.setContentsMargins(16, 16, 16, 16)
        empty_layout.setSpacing(10)
        empty_layout.addStretch(1)
        empty_layout.addWidget(RadarEmblem(52), 0, Qt.AlignHCenter)
        self._empty_title = QLabel()
        self._empty_title.setObjectName('emptyTitle')
        self._empty_title.setAlignment(Qt.AlignCenter)
        empty_layout.addWidget(self._empty_title)
        self._empty_hint = QLabel('')
        self._empty_hint.setObjectName('emptyHint')
        self._empty_hint.setAlignment(Qt.AlignCenter)
        self._empty_hint.setWordWrap(True)
        empty_layout.addWidget(self._empty_hint)
        btn_clear = QPushButton('清除搜索')
        set_button_icon(btn_clear, 'clear')
        btn_clear.setFixedWidth(120)
        btn_clear.clicked.connect(self._clear_search)
        empty_layout.addWidget(btn_clear, 0, Qt.AlignHCenter)
        empty_layout.addStretch(1)
        self._content_layout.addWidget(self._empty)
        self._empty.hide()
        apply_font_roles(self._empty)

        self._content_layout.addStretch(1)

        # 页脚：工具箱简介 + GitHub 地址（固定贴底，不悬在半空）
        self._content_layout.addSpacing(12)
        footer_sep = QFrame()
        footer_sep.setObjectName('footerSep')
        footer_sep.setFixedHeight(1)
        self._content_layout.addWidget(footer_sep)
        self._content_layout.addSpacing(8)

        footer = QLabel(
            '便携化雷达工具箱 · 面向雷达外场试验 / 暗室标定 / 算法预演的离线单机工具集，'
            '覆盖数据可视化、真值复核、干涉仪测向仿真、阵列设计、指标计算、频谱分析、'
            '格式转换、试验记录、坐标系账本等工具。数据不出本机。'
        )
        footer.setObjectName('pageSubtitle')
        footer.setWordWrap(True)
        self._content_layout.addWidget(footer)

        github_row = QHBoxLayout()
        github_row.setContentsMargins(0, 6, 0, 0)
        github_row.setSpacing(6)
        github_label = QLabel('GitHub:')
        set_text_tone(github_label, 'muted')
        github_row.addWidget(github_label, 0)
        self._github_link = QLabel('GitHub 仓库')
        set_text_tone(self._github_link, 'primary')
        self._github_link.setToolTip('点击打开：https://github.com/xiaocamellia/tool-case')
        self._github_link.setCursor(Qt.PointingHandCursor)
        self._github_link.setTextInteractionFlags(Qt.TextBrowserInteraction)

        def _open_github(event):
            if event.button() == Qt.LeftButton:
                from PyQt5.QtGui import QDesktopServices
                from PyQt5.QtCore import QUrl
                QDesktopServices.openUrl(QUrl('https://github.com/xiaocamellia/tool-case'))
            QLabel.mousePressEvent(self._github_link, event)

        self._github_link.mousePressEvent = _open_github
        self._github_link.setOpenExternalLinks(True)
        self._github_link.setTextInteractionFlags(Qt.TextBrowserInteraction)
        github_row.addWidget(self._github_link, 0)
        github_row.addStretch(1)
        self._content_layout.addLayout(github_row)

    # ---- 数据 ----
    def set_available_names(self, names):
        """由 MainWindow 注入实际存在的页签名（摸鱼游戏可能被隐藏）。"""
        self._available_names = set(names)
        if hasattr(self, '_home_badge'):
            count = sum(1 for v in TOOL_SPECS.values() if v[0] in self._available_names)
            self._home_badge.setText(f'离线单机 · {count} 项工具')
        self.refresh()

    def refresh(self):
        """重新拉取最近使用/收藏并重建网格（打开工具返回首页时调用）。"""
        self._rebuild_grid()

    # ---- 最近使用 ----
    def _rebuild_recent(self):
        while self._recent_layout.count():
            item = self._recent_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # 先脱离父级立即停绘：仅 deleteLater 时，旧件在事件泵
                # （截图 / 快速重建）下可能以默认 640×480 尺寸滞留一帧。
                widget.setParent(None)
                widget.deleteLater()
        recents = [k for k in _load_keys(_RECENT_KEY)
                   if k in TOOL_SPECS and TOOL_SPECS[k][0] in self._available_names]
        if recents:
            self._recent_header.show()
            self._recent_count.setText(f'{len(recents[:_MAX_RECENT])} 项')
            self._recent_host.show()
            self._recent_hint.hide()
            for key in recents[:_MAX_RECENT]:
                tab_name, _desc, _cat, glyph = TOOL_SPECS[key]
                chip = QPushButton(tab_name)
                chip.setObjectName('recentChip')
                chip.setIcon(_glyph_icon(glyph, 14))
                chip.setIconSize(QSize(14, 14))
                chip.setCursor(Qt.PointingHandCursor)
                chip.clicked.connect(lambda _=False, k=key, n=tab_name: self._open_tool(k, n))
                self._recent_layout.addWidget(chip)
            self._recent_layout.addStretch(1)
        else:
            self._recent_header.show()
            self._recent_count.setText('')
            self._recent_host.hide()
            self._recent_hint.show()

    # ---- 网格 ----
    def _visible_specs(self):
        favorites = set(_load_keys(_FAV_KEY))
        query = self._query.strip().lower()
        rows = []
        for key, (tab_name, desc, category, glyph) in TOOL_SPECS.items():
            if tab_name not in self._available_names:
                continue
            if self._category != 'all' and category != self._category:
                continue
            if query:
                category_label = next((c[1] for c in CATEGORIES if c[0] == category), '')
                haystack = f'{tab_name} {desc} {category_label}'.lower()
                if query not in haystack:
                    continue
            rows.append((key, tab_name, desc, glyph))
        rows.sort(key=lambda r: (0 if r[0] in favorites else 1,))
        return rows

    def _columns_for_width(self, width):
        if width >= 1440:
            return 4
        if width >= 1200:
            return 3
        return 2

    def _rebuild_grid(self):
        # 清空旧卡片（先脱离父级，避免 deleteLater 滞留期间的幽灵绘制）
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._cards = []

        rows = self._visible_specs()
        searching = bool(self._query.strip())
        # 区块标题
        if searching:
            self._grid_title.setText('搜索结果')
            self._grid_count.setText(f'{len(rows)} 项')
            self._recent_header.hide()
            self._recent_host.hide()
            self._recent_hint.hide()
        else:
            label = next((c[1] for c in CATEGORIES if c[0] == self._category), '全部工具')
            self._grid_title.setText(label)
            self._grid_count.setText(f'{len(rows)} 项')
            self._rebuild_recent()

        has_results = bool(rows)
        self._grid_host.setVisible(has_results)
        self._grid_header.setVisible(has_results)
        self._empty.setVisible(not has_results)
        if not has_results:
            if searching:
                self._empty_title.setText(f'没有匹配「{self._query.strip()}」的工具')
                self._empty_hint.setText('可尝试缩短关键词，或从左侧分类浏览全部工具')
            else:
                self._empty_title.setText('该分类下暂无可用工具')
                self._empty_hint.setText('请选择其他分类，或返回「全部工具」')

        if not has_results:
            self._columns = 0
            return

        favorites = set(_load_keys(_FAV_KEY))
        cols = self._columns_for_width(self.window().width())
        self._columns = cols
        for index, (key, tab_name, desc, glyph) in enumerate(rows):
            card = ToolCard(key, tab_name, desc, glyph, favorite=key in favorites)
            row, col = divmod(index, cols)
            self._grid_layout.addWidget(card, row, col)
            self._cards.append(card)
        for col in range(cols):
            self._grid_layout.setColumnStretch(col, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        new_cols = self._columns_for_width(self.window().width())
        if new_cols != self._columns and self._cards:
            self._rebuild_grid()

    # ---- 交互回调 ----
    def _on_search_changed(self, text):
        self._query = text
        # 搜索是全局过滤：输入时清空分类语义（不高亮任何分类，避免误读为
        # “分类已生效”）；清空后恢复当前分类的选中态（缺省回到全部工具）。
        if text.strip():
            self._category = 'all'
            self._category_list.blockSignals(True)
            self._category_list.setCurrentRow(-1)
            self._category_list.blockSignals(False)
        else:
            row = next(
                (i for i in range(self._category_list.count())
                 if self._category_list.item(i).data(Qt.UserRole) == self._category),
                0,
            )
            self._category_list.blockSignals(True)
            self._category_list.setCurrentRow(row)
            self._category_list.blockSignals(False)
        self._rebuild_grid()

    def _clear_search(self):
        self.search.clear()
        self.search.setFocus()

    def _open_first_result(self):
        rows = self._visible_specs()
        if rows:
            key, tab_name = rows[0][0], rows[0][1]
            self._open_tool(key, tab_name)

    def _on_category_changed(self, row):
        item = self._category_list.item(row)
        if item is None:
            return
        self._category = item.data(Qt.UserRole)
        if self._query.strip():
            self.search.clear()  # 搜索态下切分类 = 退出搜索
        self._rebuild_grid()

    def _open_tool(self, key, tab_name):
        self.tool_opened.emit(tab_name)

    # ---- 分类栏折叠 ----
    def _toggle_nav(self):
        collapsed = self._nav.width() > SIZES_PX['navWCollapsed']
        if collapsed:
            self._nav.setFixedWidth(SIZES_PX['navWCollapsed'])
            self._nav_title.hide()
            self._btn_collapse.setText('»')
            self._btn_collapse.setToolTip('展开分类栏')
            set_prop(self._category_list, 'collapsed', 'true')
            for row in range(self._category_list.count()):
                item = self._category_list.item(row)
                key = item.data(Qt.UserRole)
                glyph = next((c[2] for c in CATEGORIES if c[0] == key), '')
                item.setText(glyph)
                item.setIcon(make_line_icon('', TOKENS['n600'], 16))
                item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip(next((c[1] for c in CATEGORIES if c[0] == key), ''))
        else:
            self._nav.setFixedWidth(SIZES_PX['navW'])
            self._nav_title.show()
            self._btn_collapse.setText('«')
            self._btn_collapse.setToolTip('收起分类栏')
            set_prop(self._category_list, 'collapsed', 'false')
            for row in range(self._category_list.count()):
                item = self._category_list.item(row)
                key = item.data(Qt.UserRole)
                label = next((c[1] for c in CATEGORIES if c[0] == key), '')
                item.setText(label)
                item.setIcon(make_line_icon(_CATEGORY_ICONS.get(key, 'file'), TOKENS['n600'], 16))
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                item.setToolTip('')
