"""UI 视觉规范 V2 的令牌、全局 QSS 模板与按钮变体工具。

约定
----
* **颜色 / 字号 / 间距 / 圆角只有一个来源**：``TOKENS``（浅色）。任何面板都不得
  写 ``#RRGGBB`` 字面值，也不得写 ``setStyleSheet(...)``（``game_panel.py``
  的画布/棋盘配色豁免）。
* 需要"变体"时用属性选择器：``set_variant(btn, 'primary')`` 内部即
  ``setProperty('variant', ...)`` + ``repolish()``，QSS 侧是
  ``QPushButton[variant="primary"]``。
* 全局样式由 :func:`apply_global_theme` 挂到 ``QApplication`` 上，这样
  ``TaskCenterDialog`` 这类独立顶层窗口也能拿到同一套样式。
* **主题**：本期仅落地浅色；``DARK_TOKENS`` 保留同结构的暗色占位，
  通过 :func:`get_tokens` / :func:`build_stylesheet` 取用，避免写死无法扩展。
* **阴影**：QSS 无法做 box-shadow，层级仍以「边框 + 底色台阶」为主；
  按《视觉层优化方案 v1》§0.3（C1）收窄旧禁令：**键盘焦点环**允许
  ``QGraphicsDropShadowEffect``（token 量化：``ringFocus``，见
  :func:`install_visual_effects`）；浮层阴影走 **Windows 原生 DWM 阴影**
  （顶层弹窗挂 QGraphicsDropShadowEffect 会被窗口矩形裁切成黑边并顶掉
  原生阴影，2026-11-27 样张实测否决），浮层区分 = 原生阴影 + 1px
  ``borderCtl`` 描边 + ``sFloat`` 底。其余控件禁止发光/重投影。
"""

from __future__ import annotations

import os
import re
from string import Template

from PyQt5.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QGraphicsDropShadowEffect,
    QGroupBox,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QTabBar,
    QTextEdit,
    QWidget,
)

# ==========================================================================
# 设计令牌（唯一真源）
# ==========================================================================

#: 字体族：西文/数字首选 Segoe UI（Windows 程序标准字体，2026-11-27 用户
#: 五候选实拍对比后选定），CJK 逐字回退雅黑；纯数值（等宽）单独声明。
#: QSS 不再承担字体（高 DPI 下 pt/样式表字体走模糊渲染路径，见
#: QTBUG-72734），字体唯一落点是 :func:`make_font` / :func:`apply_role_font`。
FONT_UI = ['Segoe UI', 'Microsoft YaHei UI', 'Microsoft YaHei',
           'PingFang SC', 'Noto Sans CJK SC']
FONT_MONO = ['Cascadia Mono', 'Consolas', 'JetBrains Mono', 'DejaVu Sans Mono']

#: UI 视觉规范 V2 浅色令牌。QSS 字阶使用规范指定的磅值；
#: 旧键名（fs11/fs15/fs17/fs26/fs32）保留但值已映射到新阶，避免面板改动。
TOKENS_LIGHT = {
    # ---- 中性灰阶（冷灰 blue-cast，正文对比度 ≥4.5:1）----
    'n0': '#FFFFFF',
    'n100': '#F4F6FA',
    'n200': '#E2E8F0',
    'n300': '#CBD5E1',
    'n400': '#94A3B8',
    'n500': '#64748B',
    'n600': '#475569',
    'n700': '#334155',
    'n800': '#1E293B',
    'n900': '#0F172A',
    # ---- 表面与层次（去色后 L* 阶梯：canvas 95.8 → inset 97.2 → 卡片 100）----
    'sApp': '#EDF1F6',      # L0 窗口底（与白卡片形成清晰层级对比）
    'sPanel': '#FFFFFF',    # L1 卡片底
    'sFloat': '#FFFFFF',    # L2 浮层底：靠阴影+描边与卡片区分
    'sInset': '#F5F7FA',    # L-1 内嵌凹陷（表格表头/结果区/图区/只读文本）
    'sHover': '#EEF4F9',    # 悬停底（向主色相靠拢）
    'sSel': '#E2EFF8',      # 选中底（唯一强调色的淡色阶）
    'bgDisabled': '#F4F6FA',
    'textDisabled': '#94A3B8',
    'tipBg': '#1E293B',        # Tooltip 反色底
    'tipText': '#FFFFFF',
    # ---- 语义色（只表状态，不用于普通按钮填充）----
    'primary': '#2F6A8C',           # 全项目唯一强调色
    'primaryHv': '#265A78',         # hover
    'primaryActive': '#1E4A64',
    'primaryBg': '#EBF3F8',
    'primaryBorder': '#B6D0E0',
    'primaryText': '#1E4A64',
    'success': '#1F7A57',
    'successBg': '#EAF3EE',
    'successBorder': '#A8CDBC',
    'successText': '#175C42',
    'warning': '#B07C16',
    'warningBg': '#FBF2DE',
    'warningBorder': '#E4C88C',
    'warningText': '#7A5409',
    'warningBgHv': '#F7E7CB',
    'danger': '#AC3B41',
    'dangerBg': '#FBEBEC',
    'dangerBorder': '#E2B0B3',
    'dangerText': '#85272C',
    'info': '#33668F',
    'infoBg': '#EDF2F8',
    'infoBorder': '#B9CCDF',
    'infoText': '#244C6D',
    # ---- 描边 / 焦点环 / 透明度（rgba 语言）----
    'borderCtl': '#B8C4D4',    # 柔和控件描边，消除生硬黑框感
    'borderHover': '#8FA0B5',  # 控件 hover 描边
    'ringFocus': 'rgba(47, 106, 140, 0.14)',     # 键盘焦点环 3px 光环
    'shadowFloat': 'rgba(17, 24, 32, 0.08)',     # 浮层阴影 0 4px 16px
    'overlayMask': 'rgba(17, 24, 32, 0.45)',     # 模态遮罩
    'stripeZebra': 'rgba(17, 24, 32, 0.02)',     # 表格斑马纹（可选）
    # ---- 工具图标色相环（S≈60%；chip=同色相 8% 透明底；图标/白底 ≥3:1）----
    'icon1': '#3B91CE', 'icon2': '#21A181', 'icon3': '#27A239', 'icon4': '#AE8C29',
    'icon5': '#CE783B', 'icon6': '#CE3B47', 'icon7': '#CE3BA9', 'icon8': '#783BCE',
    'iconChip1': 'rgba(59, 145, 206, 0.08)', 'iconChip2': 'rgba(33, 161, 129, 0.08)',
    'iconChip3': 'rgba(39, 162, 57, 0.08)',  'iconChip4': 'rgba(174, 140, 41, 0.08)',
    'iconChip5': 'rgba(206, 120, 59, 0.08)', 'iconChip6': 'rgba(206, 59, 71, 0.08)',
    'iconChip7': 'rgba(206, 59, 169, 0.08)', 'iconChip8': 'rgba(120, 59, 206, 0.08)',
    # ---- 图表色板（matplotlib 专用，按序分配；不参与界面 chrome）----
    'chart1': '#2F6A8C',
    'chart2': '#C4661F',
    'chart3': '#2E8A6E',
    'chart4': '#A34A50',
    'chart5': '#6A5AA8',
    'chart6': '#7A6B3F',
    'chart7': '#3E8BA6',
    'chart8': '#6E6259',
    # ---- 间距（4 的倍数）/ 圆角 / 描边 ----
    'sp1': '2px',
    'sp2': '4px',
    'sp3': '6px',
    'sp4': '8px',
    'sp5': '12px',
    'sp6': '16px',
    'sp7': '20px',
    'sp8': '24px',
    'sp9': '32px',
    'sp10': '40px',
    'r1': '4px',
    'r2': '6px',
    'r3': '8px',
    'rCard': '8px',
    'rBtn': '6px',
    'rDlg': '8px',
    'bw': '1px',
    'bw2': '2px',
    'bw3': '3px',
    'iconSm': '14px',
    'iconMd': '16px',
    'scrollbarW': '10px',
    'hBadge': '20px',
    # ---- 尺寸 ----
    'hSm': '28px',
    'hMd': '32px',
    'hLg': '36px',
    'hSearch': '40px',
    'hPageHeader': '44px',
    'hTableHeader': '30px',
    'hKpi': '76px',
    'hStatus': '28px',
    'hTab': '36px',
}

#: 暗色令牌占位：与浅色同键同结构，本期未接线（范围外）。
#: 接入方式：``build_stylesheet('dark')`` + ``apply_global_theme(theme=...)``，
#: 面板侧只允许引用 TOKENS/语义工具，因此无需改动即可扩展。
DARK_TOKENS = dict(TOKENS_LIGHT, **{
    'n0': '#F5F6F8',
    'n100': '#26272D',
    'n200': '#2E3037',
    'n300': '#3A3D45',
    'n400': '#565B66',
    'n500': '#8A93A0',
    'n600': '#A8B1BC',
    'n700': '#C6CCD4',
    'n800': '#E2E6EB',
    'n900': '#F2F4F7',
    'sApp': '#17181C',      # 暗色底（非纯黑，深灰三层阶梯）
    'sPanel': '#202126',    # 暗色卡片
    'sFloat': '#26272D',    # 暗色浮层：黑影 + 浅色内描边（浅色黑影在深底隐形）
    'sInset': '#1B1C21',
    'sHover': '#26282F',
    'sSel': '#23394A',
    'bgDisabled': '#1B1C21',
    'textDisabled': '#565B66',
    'tipBg': '#33383F',
    'tipText': '#F2F4F7',
    'primary': '#5B9BC4',       # 暗底提亮约 12% 明度补偿
    'primaryHv': '#649ECE',
    'primaryActive': '#4A87AF',
    'primaryBg': '#1E2C36',
    'primaryBorder': '#33505F',
    'primaryText': '#9CC6DF',
    'successBg': '#1A2A24',
    'successBorder': '#2F5245',
    'successText': '#7FCDAE',
    'warningBg': '#2E2617',
    'warningBorder': '#5A4A24',
    'warningText': '#E0BA6F',
    'warningBgHv': '#3A301D',
    'dangerBg': '#2E1D1F',
    'dangerBorder': '#5C3336',
    'dangerText': '#E8959A',
    'infoBg': '#1C2530',
    'infoBorder': '#33465C',
    'infoText': '#9DBBD6',
    # ---- 功能色基准值提亮（暗底可见性）----
    'success': '#3FA97C',
    'warning': '#D9A63F',
    'danger': '#E8959A',
    'info': '#9DBBD6',
    # ---- 描边 / 焦点环 / 透明度（暗色反转）----
    'borderCtl': '#6E7683',    # 暗色控件描边（/卡片 3.51:1）
    'borderHover': '#8A93A0',
    'ringFocus': 'rgba(91, 155, 196, 0.20)',
    'shadowFloat': 'rgba(0, 0, 0, 0.50)',
    'overlayMask': 'rgba(0, 0, 0, 0.55)',
    'stripeZebra': 'rgba(255, 255, 255, 0.03)',
    # ---- 工具图标色相环（暗色提亮）----
    'icon1': '#6FB2E2', 'icon2': '#4FC0A2', 'icon3': '#5CC46B', 'icon4': '#C7AC5C',
    'icon5': '#DE9A6B', 'icon6': '#DE737D', 'icon7': '#DE73C4', 'icon8': '#A277DE',
    'iconChip1': 'rgba(111, 178, 226, 0.10)', 'iconChip2': 'rgba(79, 192, 162, 0.10)',
    'iconChip3': 'rgba(92, 196, 107, 0.10)',  'iconChip4': 'rgba(199, 172, 92, 0.10)',
    'iconChip5': 'rgba(222, 154, 107, 0.10)', 'iconChip6': 'rgba(222, 115, 125, 0.10)',
    'iconChip7': 'rgba(222, 115, 196, 0.10)', 'iconChip8': 'rgba(162, 119, 222, 0.10)',
})

#: 当前生效令牌（浅色）。历史名，外部面板可能 import。
TOKENS = TOKENS_LIGHT


def get_tokens(theme='light'):
    """按主题名取令牌字典；未知主题回落浅色。"""
    if theme == 'dark':
        return DARK_TOKENS
    return TOKENS_LIGHT


def build_stylesheet(theme='light'):
    """用指定主题的令牌展开全局 QSS 模板。"""
    tokens = get_tokens(theme)
    return Template(MAIN_STYLESHEET_TEMPLATE).substitute(tokens) + _input_arrow_css(tokens)


# ==========================================================================
# 输入控件字形（QSS 只能 image: url(文件)，仓库没有 .qrc 链路）
# ==========================================================================
# 背景：一旦控件命中 QSS，绘制就走 QStyleSheetStyle，它**不会**回落到
# Fusion 画 PE_IndicatorSpinUp/Down；而 QSS 又不支持 data URI，仓库也没有
# .qrc。结果就是所有 SpinBox/ComboBox 只剩按钮框、没有箭头（2026-12-02
# 样张实测：QProxyStyle 完全不被调用）。故运行时把箭头渲染成 2x PNG，
# 再用绝对路径放进 QSS；目录不可写时静默放弃，不影响启动。

_ARROW_GLYPH_CACHE: dict = {}


def _arrow_glyph_dir():
    """箭头 PNG 的落盘目录（用户数据目录优先，回退系统临时目录）。"""
    candidates = []
    try:
        from .runtime_paths import get_user_data_dir
        candidates.append(os.path.join(str(get_user_data_dir()), 'ui_glyphs'))
    except Exception:
        pass
    import tempfile
    candidates.append(os.path.join(tempfile.gettempdir(), 'radar_toolbox_ui_glyphs'))
    for d in candidates:
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, '.w')
            with open(probe, 'w', encoding='utf-8') as fh:
                fh.write('1')
            os.remove(probe)
            return d
        except Exception:
            continue
    return ''


def _arrow_glyph(direction, color, out_dir):
    """渲染一枚 20x20 抗锯齿 chevron PNG（QSS 按 10px 显示 = 2x 清晰度）。"""
    key = (direction, color, out_dir)
    cached = _ARROW_GLYPH_CACHE.get(key)
    if cached:
        return cached
    name = 'chevron_%s_%s.png' % (direction, str(color).lstrip('#').lower())
    target = os.path.join(out_dir, name)
    if not os.path.exists(target):
        pm = QPixmap(20, 20)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor(color))
            pen.setWidthF(3.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            cx, cy, half_w, half_h = 10.0, 10.5, 7.0, 4.0
            if direction == 'up':
                pts = [QPointF(cx - half_w, cy + half_h),
                       QPointF(cx, cy - half_h),
                       QPointF(cx + half_w, cy + half_h)]
            else:
                pts = [QPointF(cx - half_w, cy - half_h),
                       QPointF(cx, cy + half_h),
                       QPointF(cx + half_w, cy - half_h)]
            painter.drawPolyline(QPolygonF(pts))
        finally:
            painter.end()
        if not pm.save(target, 'PNG'):
            return ''
    url = target.replace('\\', '/')
    _ARROW_GLYPH_CACHE[key] = url
    return url


def _indicator_glyph(kind, color, out_dir):
    """渲染勾选/单选指示器 PNG（28x28，QSS 按 14px 显示 = 2x 清晰度）。

    ``kind``：'check' 白色对勾 / 'dot' 白色圆点（选中态叠在主色底上）。
    """
    key = (kind, color, out_dir)
    cached = _ARROW_GLYPH_CACHE.get(key)
    if cached:
        return cached
    name = 'indicator_%s_%s.png' % (kind, str(color).lstrip('#').lower())
    target = os.path.join(out_dir, name)
    if not os.path.exists(target):
        pm = QPixmap(28, 28)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            if kind == 'check':
                pen = QPen(QColor(color))
                pen.setWidthF(3.6)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                painter.setPen(pen)
                painter.drawPolyline(QPolygonF([
                    QPointF(6.2, 14.4), QPointF(11.6, 19.8), QPointF(21.8, 8.4),
                ]))
            else:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color))
                painter.drawEllipse(QPointF(14.0, 14.0), 5.2, 5.2)
        finally:
            painter.end()
        if not pm.save(target, 'PNG'):
            return ''
    url = target.replace('\\', '/')
    _ARROW_GLYPH_CACHE[key] = url
    return url


def _input_arrow_css(tokens):
    """补输入控件箭头与勾选/单选选中态字形：只在有 QApplication 时生效。"""
    if QApplication.instance() is None:
        return ''
    out_dir = _arrow_glyph_dir()
    if not out_dir:
        return ''
    try:
        up = _arrow_glyph('up', tokens['n700'], out_dir)
        down = _arrow_glyph('down', tokens['n700'], out_dir)
        check = _indicator_glyph('check', tokens['n0'], out_dir)
        dot = _indicator_glyph('dot', tokens['n0'], out_dir)
    except Exception:
        return ''
    if not up or not down:
        return ''
    values = {
        'up': up, 'down': down,
        'check': check, 'dot': dot,
        'line': tokens['n200'], 'hover': tokens['sHover'],
        'r': tokens['r1'], 'w': tokens['iconMd'],
        'primary': tokens['primary'], 'primaryHv': tokens['primaryHv'],
        'primaryBg': tokens['primaryBg'], 'primaryBorder': tokens['primaryBorder'],
    }
    return """
/* ---------- 输入控件箭头（运行时生成字形，见 _input_arrow_css） ---------- */
QSpinBox, QDoubleSpinBox { padding-right: 18px; }
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 18px; height: 13px;
    border: none; border-left: 1px solid $line; background: transparent;
    border-top-right-radius: $r;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 18px; height: 13px;
    border: none; border-left: 1px solid $line; background: transparent;
    border-bottom-right-radius: $r;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background: $hover; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url($up); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url($down); width: 10px; height: 10px; }
QComboBox::drop-down { width: 18px; border: none; background: transparent; }
QComboBox::down-arrow { image: url($down); width: 10px; height: 10px; }
/* ---------- 勾选/单选选中态（QSS 背景色块补白色勾/点） ---------- */
QCheckBox::indicator:checked {
    image: url($check);
    background: $primary; border-color: $primary;
}
QCheckBox::indicator:checked:hover {
    background: $primaryHv; border-color: $primaryHv;
}
QCheckBox::indicator:checked:disabled {
    background: $primaryBg; border-color: $primaryBorder; image: none;
}
QRadioButton::indicator:checked {
    image: url($dot);
    background: $primary; border-color: $primary;
}
QRadioButton::indicator:checked:hover {
    background: $primaryHv; border-color: $primaryHv;
}
QRadioButton::indicator:checked:disabled {
    background: $primaryBg; border-color: $primaryBorder; image: none;
}
""".replace('$line', values['line']).replace('$hover', values['hover']) \
   .replace('$r', values['r']).replace('$up', values['up']).replace('$down', values['down']) \
   .replace('$check', values['check']).replace('$dot', values['dot']) \
   .replace('$primaryHv', values['primaryHv']).replace('$primaryBg', values['primaryBg']) \
   .replace('$primaryBorder', values['primaryBorder']).replace('$primary', values['primary'])

#: 代码里（非 QSS）需要用到字号数值时走本表，避免面板出现魔法值。
#: 键名为名义 px（与旧字阶同名）；QSS 不再声明任何 font-*，
#: 字体一律经 :func:`make_font` 以整数像素设置（高 DPI 下不发虚）。
FONT_SIZES_PX = {
    'fs11': 11, 'fs12': 12, 'fs12s': 12, 'fs13': 13, 'fs14': 14,
    'fs15': 15, 'fs16': 16, 'fs17': 17, 'fs20': 20, 'fs24': 24,
    'fs26': 26, 'fs32': 32,
}


def font_px(size):
    """字号键（``'fs13'``）或磅值（``10``）→ 整数像素。"""
    if isinstance(size, str):
        return int(FONT_SIZES_PX[size])
    return int(round(float(size) * 96.0 / 72.0))


def make_font(size='fs13', *, mono=False, bold=False):
    """构造界面字体：Segoe UI 西文 + 雅黑中文，整数像素 + 默认 hinting。

    ``size`` 取 :data:`FONT_SIZES_PX` 键名或磅值/像素数值；``mono`` 切等宽族。
    字族走 :data:`FONT_UI`（西文 Segoe UI 领排、CJK 逐字回退雅黑，2026-11-27
    五候选真实屏幕实拍对比后由用户选定；Segoe UI 西文比雅黑拉丁更窄，
    文本度量变化由 ui_audit 实测预算兜底）。

    hinting 用 ``PreferDefaultHinting`` 而不是竖直 hinting：实测（真实屏幕
    PrintWindow 抓取 @175% 缩放，拉普拉斯方差）YaHei UI 13px 在
    ``PreferVerticalHinting`` 下锐度 2782，切默认 hinting 后 16245（5.8 倍），
    "发虚"即源于此；而同字族下 YaHei / Segoe 两种 hinting 差异 <10%，
    说明竖直 hinting 与 YaHei UI 的字形栅格化相性差。字号与字族不变，
    文本度量（宽度/行高）不受 hinting 影响，布局预算继续有效。
    """
    font = QFont()
    font.setFamilies(list(FONT_MONO if mono else FONT_UI))
    font.setPixelSize(font_px(size))
    font.setWeight(QFont.Bold if bold else QFont.Normal)
    font.setHintingPreference(QFont.PreferDefaultHinting)
    return font


def apply_font(widget, size='fs13', *, mono=False, bold=False):
    """给控件设置 :func:`make_font` 字体。"""
    if widget is not None:
        widget.setFont(make_font(size, mono=mono, bold=bold))

SPACING_PX = {
    'sp1': 2, 'sp2': 4, 'sp3': 6, 'sp4': 8, 'sp5': 12, 'sp6': 16,
    'sp7': 20, 'sp8': 24, 'sp9': 32, 'sp10': 40,
}

SIZES_PX = {
    'hSm': 28, 'hMd': 32, 'hLg': 36, 'hSearch': 40, 'hPageHeader': 44,
    'hKpi': 76, 'hStatus': 28, 'hTab': 36,
    'rowForm': 32, 'rowTable': 26, 'rowHead': 30,
    'iconSm': 14, 'iconMd': 16, 'navW': 216, 'navWCollapsed': 64,
    # ---- 布局重构新增（布局基元唯一取值来源，见 radar_tool/ui_layout.py）----
    'labelColW': 120,       # 表单标签列宽默认值（实际由可见标签实测决定）
    'labelColMinW': 96,     # 标签列宽下限
    'ctrlMinW': 96,         # 主控件列宽下限
    'ctrlMaxW': 320,        # 主控件列宽上限
    'colNumW': 96,          # 表格数值列宽
    'colTextW': 128,        # 表格文字列宽
    'tableHdrH': 30,        # 表格表头行高
    'tableRowH': 26,        # 表格数据行高
    'tableVisibleRows': 6,  # 表格默认可见行数（超出走自身滚动条，表头常驻）
    'btnMinW': 96,          # 工具栏按钮最小宽（窄屏换行防压扁）
    'tableFitPad': 4,       # 表格限高的边框补偿（实测表头/行高之外的取整余量）
    'collapsibleHeaderH': 32,  # 折叠区收起后的标题行高
    'paneMaxW': 320,        # 配置栏默认上限
    'contentMinW': 480,     # 主内容区最小宽（图表/结果）
    'plotMinH': 320,        # 绘图画布最小高
    'formMaxW': 560,        # 表单容器最大宽
    'viewListW': 168,       # 多视图切换的左侧列表宽
    'emptyStateH': 120,     # 空态卡高度
    'homeCardH': 106,       # 首页工具卡高度
    'recentChipH': 60,      # 首页最近使用条高度
    'toolCardDescH': 140,   # 首页工具卡描述区高度
}

#: 图表色板（供 ``plotting`` / ``app_config`` / 3D 场景使用，禁止面板自取色）。
CHART_COLORS = [
    TOKENS['chart1'], TOKENS['chart2'], TOKENS['chart3'], TOKENS['chart4'],
    TOKENS['chart5'], TOKENS['chart6'], TOKENS['chart7'], TOKENS['chart8'],
]

# ==========================================================================
# §4 组件 QSS 模板（$name 占位，string.Template 插值）
# ==========================================================================

MAIN_STYLESHEET_TEMPLATE = """
/* ---------- 外壳 ---------- */
QMainWindow, QDialog {
    background: $sApp;
}
/* §6.4：QSS 只管颜色/边框/间距/圆角；字体一律走 make_font（高 DPI 不发虚） */
QLabel { color: $n700; background: transparent; }
QLabel:disabled { color: $n400; }

/* ---------- §4.1 页签 ---------- */
QTabWidget::pane {
    border: none;
    border-top: 1px solid $n200;
    background: transparent;
}
QTabWidget::tab-bar { background: transparent; }
QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent;
    color: $n600;
    border: none;
    border-bottom: 2px solid transparent;
    border-top-left-radius: $r1;
    border-top-right-radius: $r1;
    padding: 0 $sp6;
    margin-right: $sp1;
    min-height: $hLg;
    }
QTabBar::tab:hover { color: $n800; background: $sHover; }
QTabBar::tab:selected {
    color: $primary;
    border-bottom: 2px solid $primary;
    }
QTabBar::tab:disabled { color: $n400; }
/* 窄屏（<1280px）：短页签名 + 12px + 8px 内边距。
   实测 Microsoft YaHei 13.3px 下 9 个全称页签共需 1471px，1024 窗口必然出
   滚动箭头；短名 + 12px 后为 942px，可完整显示。全称由 tooltip 与页头承载。 */
QTabBar[compact="true"]::tab { padding: 0 $sp4; }
QTabBar QToolButton {
    background: $n100;
    border: 1px solid $n200;
    border-radius: $r1;
    width: $sp8;
}

/* ---------- §4.2 页面标题区 ---------- */
QWidget#pageHeader {
    background: $sPanel;
    border-bottom: 1px solid $n200;
    min-height: $hPageHeader;
}
QLabel#pageTitle { color: $n900; }
/* 页面说明条：只放一行说明 + 右侧操作；页面大标题由工作区栏承担。 */
QWidget#pageInfoBar { background: transparent; border: none; }
/* 结果卡标题与页标题同色系，但**不**参与“页面标题重复”审计：
   pageTitle 的语义是页面级标题（由工作区栏唯一承担）。 */
QLabel#resultCardTitle { color: $n900; }
/* 结果区主标题（例如“校验结果摘要”）：字阶与页标题一致，但语义属于结果。 */
QLabel#resultHeadline { color: $n900; }
QLabel#pageSubtitle { color: $n600; }
QFrame#footerSep { background: $n200; border: none; }

/* ---------- §4.3 组框 / 卡头 ---------- */
/* ---------- §4.3 组框 / 卡头（密度 token：标题带 16、内距 8/12/16） ---------- */
QGroupBox {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
    margin-top: 0;
    padding: 32px $sp6 $sp5 $sp6;
    }
QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: $sp6;
    top: $sp4;
    padding: 0;
    background: transparent;
    color: $n800;
    }
QGroupBox:disabled { color: $n500; }

/* dense 变体：配置栏/左栏的小组框。标题带收紧但保留呼吸感。 */
QGroupBox[dense="true"] {
    margin-top: 0;
    padding: 26px $sp5 $sp4 $sp5;
    }
QGroupBox[dense="true"]::title {
    left: $sp5;
    top: $sp2;
    padding: 0;
    }

QFrame#toolbarCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
}

/* ---------- §4.7 按钮四变体（五态：default/hover/active/focus/disabled）---- */
QPushButton {
    min-height: $hMd;
    padding: 0 $sp6;             /* 左右 16px，避免文字贴按钮边 */
    background: $sPanel;
    color: $n800;
    border: 1px solid $borderCtl;
    border-radius: $rBtn;
    }
QPushButton:hover { background: $sHover; border-color: $borderHover; }
QPushButton:pressed { background: $sSel; border-color: $primary; }
QPushButton:focus { border-color: $primary; }
QPushButton:disabled {
    background: $bgDisabled; border-color: $n200; color: $textDisabled
}
QPushButton[variant="primary"] {
    background: $primary;
    border: 1px solid $primary;
    color: $n0;
    }
QPushButton[variant="primary"]:hover {
    background: $primaryHv; border-color: $primaryHv
}
QPushButton[variant="primary"]:pressed {
    background: $primaryActive; border-color: $primaryActive
}
QPushButton[variant="primary"]:focus { border-color: $primaryActive; }
QPushButton[variant="primary"]:disabled {
    /* 禁用三件套（显式色值，不用 opacity 洗白） */
    background: $primaryBg; border-color: $primaryBorder; color: $n500
}
QPushButton[variant="secondary"] {
    background: $sPanel; border: 1px solid $borderCtl; color: $n800
}
QPushButton[variant="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: $primaryText;
    padding: 0 $sp4;
}
QPushButton[variant="ghost"]:hover { background: $sHover; border-color: $n200; }
QPushButton[variant="ghost"]:pressed { background: $sSel; }
QPushButton[variant="ghost"]:focus { border-color: $primaryBorder; }
QPushButton[variant="danger"] {
    background: $sPanel; border: 1px solid $dangerBorder; color: $dangerText
}
QPushButton[variant="danger"]:hover { background: $dangerBg; border-color: $danger; }
QPushButton[variant="danger"]:pressed { background: $dangerBg; border-color: $danger; }
QPushButton[variant="danger"]:focus { border-color: $danger; }
QPushButton[variant="warning"] {
    /* SaaS：警告=白底琥珀描边（语义色只表状态，不整块填充） */
    background: $sPanel; border: 1px solid $warningBorder; color: $warningText
}
QPushButton[variant="warning"]:hover { background: $warningBg; border-color: $warning; }
QPushButton[variant="warning"]:pressed { background: $warningBgHv; border-color: $warning; }
QPushButton[variant="warning"]:focus { border-color: $warning; }
/* compact 档收编进 hSm(28)：24px 低于所有其它控件，且与 32px 按钮
   并存会造成尺度断层；28px 与输入控件同高同栅格。 */
QPushButton[compact="true"] { min-height: $hSm; padding: 0 $sp4; }

QToolButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $r1;
    padding: $sp1 $sp2;
    color: $n700;
}
QToolButton:hover { background: $sHover; border-color: $n200; }
QToolButton:pressed { background: $sSel; }

/* ---------- §4.9 输入控件（五态；内距 token） ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit {
    min-height: $hSm;
    padding: 0 $sp4;
    background: $sPanel;
    color: $n800;
    border: 1px solid $borderCtl;
    border-radius: $r1;
    selection-background-color: $sSel;
    selection-color: $n900;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: $borderHover;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: $primary;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    background: $bgDisabled; border-color: $n200; color: $textDisabled
}
QLineEdit[state="error"] { border-color: $danger; }
QLineEdit[readOnly="true"] { background: $sInset; color: $n600; }
QLineEdit QToolButton {
    background: transparent;
    border: none;
    padding: 0;
    margin: 0;
    min-width: 16px;
    min-height: 16px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: $iconMd;
    border: none;
    background: transparent;
}
QComboBox QAbstractItemView {
    background: $sFloat;
    border: 1px solid $borderCtl;
    border-radius: $r1;
    selection-background-color: $sSel;
    selection-color: $n900;
    outline: none;
}
QCheckBox, QRadioButton { spacing: $sp4; color: $n700; }
QCheckBox::indicator, QRadioButton::indicator {
    width: $iconSm; height: $iconSm;
    border: 1px solid $borderCtl;
    border-radius: $r1;
    background: $sPanel;
}
QRadioButton::indicator { border-radius: $r3; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: $primary; border-color: $primary
}
QCheckBox:disabled, QRadioButton:disabled { color: $n400; }
/* 焦点态：改边框色不改粗细，避免尺寸跳变 */
QCheckBox:focus, QRadioButton:focus { color: $n900; }
QCheckBox:focus::indicator, QRadioButton:focus::indicator {
    border-color: $primary;
}

/* ---------- 只读文本 / 日志区（L3 凹陷） ---------- */
QTextEdit, QPlainTextEdit {
    background: $sInset;
    color: $n700;
    border: 1px solid $n200;
    border-radius: $r1;
    padding: $sp2 $sp3;
        selection-background-color: $sSel;
    selection-color: $n900;
}
QTextEdit[readOnly="true"], QPlainTextEdit[readOnly="true"] {
    background: $sInset; color: $n700
}
QTextEdit[flat="true"], QPlainTextEdit[flat="true"] {
    border: none; background: transparent
}

/* ---------- 列表 ---------- */
QListWidget, QTreeWidget, QTreeView {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $r1;
        outline: none;
    alternate-background-color: $sInset;
}
QListWidget::item, QTreeWidget::item {
    min-height: $hSm;
    padding: $sp2 $sp5;
    border: none;
    color: $n700;
}
QListWidget::item:hover, QTreeWidget::item:hover { background: $sHover; }
QListWidget::item:selected, QTreeWidget::item:selected {
    background: $sSel; color: $n900
}
/* 勾选态（参数多选列表）：左缘强调条 + 深色文字，浅底不足以标示已勾选 */
QListWidget::item:checked {
    background: $sSel;
    border-left: 3px solid $primary;
    color: $n900;
}
/* 焦点态：列表 / 树此前完全缺失，键盘浏览时无视觉指示 */
QListWidget:focus, QTreeWidget:focus, QTreeView:focus {
    border-color: $primary;
}
QHeaderView { background: $sInset; }
QHeaderView::section {
    background: $sInset;
    color: $n700;
    border: none;
    border-bottom: 1px solid $n300;
    padding: 0 $sp5;
    min-height: $hTableHeader;
        }

/* ---------- §4.6 表格 ---------- */
QTableWidget, QTableView {
    background: $sPanel;
    alternate-background-color: $sInset;
    border: 1px solid $n200;
    border-radius: $r1;
    gridline-color: transparent;
    selection-background-color: $sSel;
    selection-color: $n900;
        outline: none;
}
QTableWidget::item, QTableView::item {
    /* 横向 8px：数值列在 13px 等宽字体下 "-0.052" 占 78px，
       过多 padding 会把 88px 列的有效内容区压到 68px 并触发 Qt elide。 */
    padding: 0 $sp4;
    border: none;
    border-bottom: 1px solid $n200;
}
QTableWidget::item:selected, QTableView::item:selected {
    background: $sSel; color: $n900
}
/* 焦点态：表格此前完全缺失，方向键移动时无法区分焦点格与选中格 */
QTableWidget:focus, QTableView:focus { border-color: $primary; }
QTableCornerButton::section { background: $sInset; border: none; }

/* ---------- §4.10 滚动条 ---------- */
QScrollBar:vertical {
    background: transparent; width: $scrollbarW; margin: 0; border: none
}
QScrollBar::handle:vertical {
    background: $n400; min-height: $hMd; border-radius: $r2
}
QScrollBar::handle:vertical:hover { background: $n500; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0; width: 0; border: none
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QScrollBar:horizontal {
    background: transparent; height: $scrollbarW; margin: 0; border: none
}
QScrollBar::handle:horizontal {
    background: $n400; min-width: $hMd; border-radius: $r2
}
QScrollBar::handle:horizontal:hover { background: $n500; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0; width: 0; border: none
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: none; }

/* ---------- 分隔条 ---------- */
QSplitter::handle { background: $n200; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QSplitter::handle:hover { background: $n300; }
/* 焦点态：分隔条此前无焦点指示，键盘用户无法调整分栏 */
QSplitter::handle:focus { background: $primaryBorder; }

/* ---------- §4.11 状态栏 ---------- */
QStatusBar {
    background: $sPanel;
    border-top: 1px solid $n200;
    min-height: $hStatus;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $n600; }
QStatusBar QLabel#statusVersion {
        padding-right: $sp5;
}
QStatusBar QLabel#statusTask { color: $primary; padding: 0 $sp3; }
QProgressBar {
    border: none;
    background: $n200;
    border-radius: $r2;
    min-height: $sp6;
    max-height: $sp6;
    text-align: center;
    color: $n700;
}
QProgressBar:disabled { background: $n100; color: $textDisabled; }
QProgressBar::chunk { background: $primary; border-radius: $r2; }
QProgressBar::chunk:disabled { background: $n300; }

/* ---------- §4 浮层：菜单 / 提示 / 对话框 ---------- */
QMenu {
    background: $sFloat;
    border: 1px solid $borderCtl;
    border-radius: $r3;
    padding: $sp2;
}
QMenu::item {
    padding: $sp4 $sp8 $sp4 $sp5;
    border-radius: $r1;
    color: $n800;
    }
QMenu::item:selected { background: $sSel; color: $n900; }
QMenu::separator { height: 1px; background: $n200; margin: $sp2 $sp4; }
QToolTip {
    background: $tipBg;
    color: $tipText;
    border: none;
    border-radius: $r1;
    padding: $sp2 $sp3;
    }

/* ---------- 结果卡（信息呈现规范 §3） ---------- */
QFrame#resultCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
}
QLabel#resultCardTitle { color: $n800; }
QLabel#resultValue {
    color: $n900; }
QLabel#resultValue[state="empty"] { color: $n500; }
QLabel#resultValue[state="loading"] { color: $n600; }
QLabel#resultValue[state="error"] { color: $dangerText; }
QLabel#resultUnit { color: $n600; }
QLabel#resultNote { color: $n600; }
QFrame#paramRow { background: transparent; border: none; }
QFrame#paramRow[alt="true"] { background: $sInset; }
QLabel#paramKey { color: $n600; }
QLabel#paramVal {
    color: $n800; }
QLabel#paramVal[state="muted"] { color: $n500; }
QLabel#paramGroup {
    color: $n600; }
QFrame#hintBar {
    background: $infoBg;
    border: none;
    border-left: $bw3 solid $info;
    border-radius: $r1;
}
QFrame#hintBar[kind="warning"] {
    background: $warningBg; border-left: $bw3 solid $warning
}
QFrame#hintBar[kind="danger"] {
    background: $dangerBg; border-left: $bw3 solid $danger
}
QFrame#hintBar[kind="neutral"] {
    background: $n100; border-left: $bw3 solid $n300
}
QLabel#hintText { color: $infoText; }
QLabel#hintText[kind="warning"] { color: $warningText; }
QLabel#hintText[kind="danger"] { color: $dangerText; }
QLabel#hintText[kind="neutral"] { color: $n600; }

/* ---------- §4.4 KPI 卡 ---------- */
QFrame#kpiCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
}
QFrame#kpiAccent {
    border: none;
    border-radius: 0;
    /* 左侧条与卡片 10px 圆角同弧，避免方角戳出卡片圆角 */
    border-top-left-radius: $rCard;
    border-bottom-left-radius: $rCard;
}
QFrame#kpiAccent[tone="primary"] { background: $primary; }
QFrame#kpiAccent[tone="success"] { background: $success; }
QFrame#kpiAccent[tone="warning"] { background: $warning; }
QFrame#kpiAccent[tone="neutral"] { background: $n300; }
QLabel#kpiLabel { color: $n600; }
QLabel#kpiValue {
    color: $n900; }
QLabel#kpiValue[state="empty"] { color: $n500; }
QLabel#kpiUnit { color: $n600; }
QLabel#kpiHint { color: $n500; }

/* ---------- §4.8 徽章 ---------- */
QLabel#badge {
    min-height: $hBadge;
    padding: 0 $sp3;
    border-radius: $r1;
    border: 1px solid $n200;
    background: $n100;
    color: $n600;
        }
QLabel#badge[tone="primary"] {
    background: $primaryBg; border-color: $primaryBorder; color: $primaryText
}
QLabel#badge[tone="success"] {
    background: $successBg; border-color: $successBorder; color: $successText
}
QLabel#badge[tone="warning"] {
    background: $warningBg; border-color: $warningBorder; color: $warningText
}
QLabel#badge[tone="danger"] {
    background: $dangerBg; border-color: $dangerBorder; color: $dangerText
}

/* ---------- §4.12 空态 / §4.13 错误态 ---------- */
QFrame#emptyState {
    background: $sInset;
    border: 1px dashed $n300;
    border-radius: $rCard;
}
QLabel#emptyTitle { color: $n600; }
QLabel#emptyHint { color: $n500; }
QFrame#errorBar {
    background: $dangerBg;
    border: none;
    border-left: 3px solid $danger;
    border-radius: $r1;
    min-height: $hSm;
}
QLabel#errorText { color: $dangerText; }
QLabel#sectionTitle { color: $n800; }
QLabel#errorPageTitle { color: $dangerText; }
QLabel#textMuted { color: $n600; }
QLabel#textMuted[tone="success"] { color: $successText; }
QLabel#textMuted[tone="warning"] { color: $warningText; }
QLabel#textMuted[tone="danger"] { color: $dangerText; }
QLabel#textMuted[tone="primary"] { color: $primaryText; }
QLabel#textMuted[tone="muted"] { color: $n500; }
QLabel#textHint { color: $n500; }
QLabel#textStrong { color: $n800; }
QLabel#progressPercent { color: $n700; }
/* 语义文字色：供状态标签使用，避免面板里再写 color: #RRGGBB */
QLabel#textPrimary { color: $primaryText; }
QLabel#textSuccess { color: $successText; }
QLabel#textWarning { color: $warningText; }
QLabel#textDanger { color: $dangerText; }
QLabel#textInfo { color: $infoText; }
QLabel#monoValue { color: $n800; }
QLabel#formulaLabel {
    background: $infoBg;
    color: $infoText;
    border: 1px solid $infoBorder;
    border-radius: $r1;
    padding: $sp3 $sp4;
        }
QFrame#card { background: $sPanel; border: 1px solid $n200; border-radius: $rCard; }
QFrame#inset { background: $sInset; border: 1px solid $n200; border-radius: $r1; }

/* ---- 面板级语义组件：供各页替换历史内联 setStyleSheet 使用 ---- */
/* 语义文字色。tone 用 set_text_tone() / set_prop() 切换并自动 repolish。 */
QLabel#textTone { color: $n700; }
QLabel#textTone[tone="muted"]   { color: $n600; }
QLabel#textTone[tone="hint"]    { color: $n500; }
QLabel#textTone[tone="primary"] { color: $primaryText; }
QLabel#textTone[tone="success"] { color: $successText; }
QLabel#textTone[tone="warning"] { color: $warningText; }
QLabel#textTone[tone="danger"]  { color: $dangerText; }
QLabel#textBody { color: $n700; }

QFrame#featureCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
    padding: $sp6;
}
QFrame#featureCard:hover { background: $sInset; border-color: $n400; }
QFrame#stepCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
    padding: $sp2;
    margin: $sp1;
}
QLabel#summaryTile {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $r2;
    padding: $sp4 $sp3;
    color: $n800;
}
/* 统计卡四态（评审 P1-2）：等待白卡 / 处理中蓝 / 成功绿 / 失败红 */
QLabel#summaryTile[tone="idle"]    { background: $sPanel;    color: $n700; border-color: $n200; }
QLabel#summaryTile[tone="running"] { background: $primaryBg; color: $primaryText; border-color: $primaryBorder; }
QLabel#summaryTile[tone="success"] { background: $successBg; color: $successText; border-color: $successBorder; }
QLabel#summaryTile[tone="danger"]  { background: $dangerBg;  color: $dangerText;  border-color: $dangerBorder; }
QLabel#statusBadge {
    background: $n100; color: $n600;
    border: 1px solid $n200; border-radius: $r3;
    padding: $sp1 $sp5; min-height: $hBadge; }
QLabel#statusBadge[tone="running"] { background: $primaryBg; color: $primaryText; border-color: $primaryBorder; }
QLabel#statusBadge[tone="success"] { background: $successBg; color: $successText; border-color: $successBorder; }
QLabel#statusBadge[tone="error"]   { background: $dangerBg;  color: $dangerText;  border-color: $dangerBorder; }
QLabel#tipBar {
    background: $sInset; color: $n600;
    border: 1px solid $n200; border-radius: $r2;
    padding: $sp4; }
QWidget#warningBanner { background: $warningBg; border-bottom: $bw2 solid $warning; }
QWidget#errorBanner   { background: $dangerBg;  border-bottom: $bw2 solid $danger; }
QPushButton#dangerIconButton {
    background: $dangerBg; color: $dangerText;
    border: none; border-radius: $r2
}
QPushButton#dangerIconButton:hover { background: $dangerBorder; }

/* ---------- 工具首页（布局 B）：搜索 / 分类 / 最近 / 工具卡片 ---------- */
QFrame#homeTopBar {
    background: $sPanel;
    border-bottom: 1px solid $n200;
}
QFrame#homeHero {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 $sPanel, stop:0.6 $sPanel, stop:1 $primaryBg);
    border: 1px solid $n200;
    border-radius: $rCard;
}
QLabel#homeTitle {
    color: $n900;
    background: transparent;
}
QLabel#homeSubtitle {
    color: $n600;
    background: transparent;
}
QLabel#homeBadge {
    background: $primaryBg;
    color: $primaryText;
    border: 1px solid $primaryBorder;
    border-radius: 10px;
    padding: $sp1 $sp5;
}
QLineEdit#homeSearch {
    min-height: $hSearch;
    padding: 0 $sp5;
    background: $n100;
    border: 1px solid $n200;
    border-radius: $r3;
    color: $n800;
}
QLineEdit#homeSearch:hover { border-color: $borderHover; background: $sPanel; }
QLineEdit#homeSearch:focus { border-color: $primary; background: $sPanel; }
QLineEdit#homeSearch:disabled { background: $bgDisabled; border-color: $n200; color: $textDisabled; }

QFrame#homeNav {
    background: $sPanel;
    border-right: 1px solid $n200;
}
QScrollArea#homeScroll { background: transparent; border: none; }
QScrollArea#homeScroll > QWidget > QWidget { background: transparent; }
QPushButton#navCollapse {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $rBtn;
    color: $n600;
    min-height: $hSm;
    padding: 0 $sp4;
    }
QPushButton#navCollapse:hover { background: $sHover; color: $n800; border-color: $n200; }
QPushButton#navCollapse:pressed { background: $sSel; }
QListWidget#categoryList {
    background: transparent;
    border: none;
    outline: none;
    }
QListWidget#categoryList::item {
    min-height: $hLg;
    margin: $sp1 $sp4;
    padding: 0 $sp5;
    border: none;
    border-left: 3px solid transparent;
    border-radius: $rBtn;
    color: $n700;
    background: transparent;
}
QListWidget#categoryList::item:hover { background: $sHover; color: $n900; }
QListWidget#categoryList::item:selected {
    background: $primaryBg;
    border-left: 3px solid $primary;
    color: $primaryText;
    }
QListWidget#categoryList::item:selected:disabled { color: $n500; }
/* 折叠态（64px 轨）：收紧内距，保证双字短标完整可见 */
QListWidget#categoryList[collapsed="true"]::item {
    margin: $sp1 $sp2;
    padding: 0 $sp1;
    border-left: none;
    text-align: center;
}
QLabel#navGlyph {
    color: $n600;
    background: transparent;
}

/* 卡片 hover 浮层内的收藏 / 更多（QToolButton） */
QToolButton#cardIconButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $r1;
    color: $n500;
    min-width: $hSm;
    min-height: $hSm;
    padding: 0;
}
QToolButton#cardIconButton:hover { background: $sHover; border-color: $n200; color: $n800; }
QToolButton#cardIconButton:pressed { background: $sSel; }
QToolButton#cardIconButton:focus { border-color: $primaryBorder; }
QToolButton#cardIconButton:checked {
    background: $primaryBg;
    border-color: $primaryBorder;
    color: $primary;
}
QToolButton#cardIconButton:disabled { color: $n400; background: transparent; }
/* 更多按钮用菜单但不显示下拉小箭头（避免 24px 内拥挤） */
QToolButton#cardIconButton::menu-indicator { width: 0; height: 0; image: none; }

QPushButton#recentChip {
    min-height: $hMd;
    padding: 0 $sp5;
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rBtn;
    color: $n700;
    }
QPushButton#recentChip:hover {
    border-color: $primaryBorder;
    background: $primaryBg;
    color: $primaryText;
}
QPushButton#recentChip:pressed { border-color: $primary; background: $sSel; }
QPushButton#recentChip:focus { border-color: $primary; }

QFrame#toolCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
}
/* 卡片 hover：一级反馈，换边框与淡底台阶 */
QFrame#toolCard:hover {
    border-color: $primaryBorder;
    background: $sHover;
}
QFrame#toolCard[pressed="true"] {
    border-color: $primary;
    background: $sSel;
}
QFrame#toolCard:focus {
    border-color: $primary;
}
QFrame#toolCard:hover QLabel#toolCardName,
QFrame#toolCard:focus QLabel#toolCardName { color: $primaryText; }
QFrame#toolCard:hover QLabel#toolCardOpen,
QFrame#toolCard:focus QLabel#toolCardOpen { color: $primary; }
QLabel#toolCardName {
    color: $n900;
    background: transparent;
}
QLabel#toolCardDesc {
    color: $n600;
    background: transparent;
}
QLabel#toolCardMeta {
    color: $n500;
    background: transparent;
}
QLabel#toolCardOpen {
    color: $n500;
    background: transparent;
}
/* 首页区块标题左侧强调条 */
QFrame#sectionAccent {
    background: $primary;
    border: none;
    border-radius: $bw2;
}
QFrame#toolCardActions {
    background: transparent;
    border: none;
    border-radius: $r1;
}

/* ---------- 页签工作区轻量工具条 ---------- */
QFrame#workspaceBar {
    background: $sPanel;
    border-bottom: 1px solid $n200;
}
QLabel#workspaceTitle {
    color: $n900;
    background: transparent;
}
QPushButton#backHomeBtn {
    background: $n100;
    border: 1px solid $n200;
    border-radius: $rBtn;
    color: $n700;
    min-height: $hMd;
    padding: 0 $sp5;
    }
QPushButton#backHomeBtn:hover { background: $sHover; border-color: $primaryBorder; color: $primaryText; }
QPushButton#backHomeBtn:pressed { background: $sSel; }
QPushButton#backHomeBtn:focus { border-color: $primaryBorder; }
"""

MAIN_STYLESHEET = build_stylesheet('light')

#: 兼容旧名（历史上被 import 过）
STATUSBAR_STYLE = ''


# ==========================================================================
# §6.3 属性 + 重新抛光 + 角色字体
# ==========================================================================

#: objectName → (字号键, 等宽, 加粗)。QSS 不含 font-*，具名控件的字阶
#: 唯一由本表 + :func:`apply_role_font` 决定（polish 过滤器与 repolish 钩子同源）。
_ROLE_FONTS = {
    'pageTitle': ('fs17', False, True),
    'pageSubtitle': ('fs12', False, False),
    'sectionTitle': ('fs15', False, True),
    'errorPageTitle': ('fs15', False, True),
    'resultCardTitle': ('fs14', False, True),
    'resultHeadline': ('fs17', False, True),
    'resultValue': ('fs32', True, True),
    'resultUnit': ('fs14', False, False),
    'resultNote': ('fs12', False, False),
    'paramVal': ('fs13', True, False),
    'paramGroup': ('fs12s', False, True),
    'badge': ('fs12s', False, True),
    'hintText': ('fs12', False, False),
    'kpiLabel': ('fs12s', False, True),
    'kpiValue': ('fs26', True, True),
    'kpiUnit': ('fs12', False, False),
    'kpiHint': ('fs12', False, False),
    'emptyHint': ('fs12', False, False),
    'errorText': ('fs12', False, False),
    'textMuted': ('fs12', False, False),
    'textHint': ('fs12', False, False),
    'textStrong': ('fs13', False, True),
    'monoValue': ('fs13', True, False),
    'formulaLabel': ('fs12', True, False),
    'statusBadge': ('fs13', False, True),
    'tipBar': ('fs12', False, False),
    'homeTitle': ('fs20', False, True),
    'homeSubtitle': ('fs13', False, False),
    'homeBadge': ('fs12', False, False),
    'homeSearch': ('fs14', False, False),
    'navCollapse': ('fs12', False, False),
    'categoryList': ('fs13', False, False),
    'navGlyph': ('fs14', False, False),
    'toolCardName': ('fs14', False, True),
    'toolCardDesc': ('fs12', False, False),
    'toolCardMeta': ('fs11', False, False),
    'toolCardOpen': ('fs11', False, False),
    'workspaceTitle': ('fs16', False, True),
    'statusText': ('fs12', False, False),
    'statusTask': ('fs12', False, False),
    'statusVersion': ('fs12', True, False),
}


def _font_signature(font):
    """字体指纹：只比较生效像素/字重/首族，避免 resolve 掩码差异造成永不相等。"""
    families = font.families()
    return (font.pixelSize(), font.bold(), families[0] if families else '')


def role_font_for(widget):
    """按 objectName/类/属性算出该控件的角色字体；无角色返回 None。

    返回的字体总是**应当生效**的（含等宽/加粗语义），供 :func:`apply_role_font`
    直接套用。``QApplication.setFont(f, className)`` 不影响新建控件，
    类级字阶（组框标题、表头）只能在这里落地。
    """
    name = widget.objectName()
    role = _ROLE_FONTS.get(name)
    size = mono = bold = None
    if role is not None:
        size, mono, bold = role
        if name == 'resultValue':
            state = widget.property('state')
            if state in ('loading', 'error'):
                size = 'fs17'
            elif widget.property('dense') == 'true':
                size = 'fs26'
        elif name == 'categoryList' and widget.property('collapsed') == 'true':
            size = 'fs12'
    elif isinstance(widget, QGroupBox):
        size, mono, bold = 'fs14', False, True     # 组框标题带
    elif isinstance(widget, QHeaderView):
        size, mono, bold = 'fs12s', False, True    # 表头
    elif isinstance(widget, QTabBar):
        size = 'fs12s' if widget.property('compact') == 'true' else 'fs13'
        mono, bold = False, False
    elif isinstance(widget, QPushButton):
        primary = widget.property('variant') == 'primary'
        size, mono, bold = 'fs13', False, primary
    if size is None:
        return None
    return make_font(size, mono=bool(mono), bold=bool(bold))


def apply_role_font(widget):
    """有角色则按角色设置字体（幂等；供过滤器与 repolish 调用）。

    无角色的控件仅当字体沿父级继承时补默认体字——阻断组框加粗标题
    经继承传染给子控件；显式 ``setFont`` 过的控件（等宽日志等）不覆盖。
    """
    if not isinstance(widget, QWidget):
        return
    font = role_font_for(widget)
    if font is None:
        parent = widget.parentWidget()
        if parent is None:
            return
        if _font_signature(widget.font()) != _font_signature(parent.font()):
            return  # 显式设置过，尊重调用方
        font = make_font('fs13')
    if _font_signature(widget.font()) != _font_signature(font):
        widget.setFont(font)


def apply_font_roles(root):
    """递归套用角色字体；面板/组件构建完成后调用一次（延迟创建的组件自带）。

    不走事件过滤器：应用级过滤器在长会话下持有悬空 sip 包装会导致堆损坏，
    且 Polish 中 setFont 会触发 QSS 重抛光递归。显式调用最稳。
    """
    if root is None:
        return
    apply_role_font(root)
    hook_focus_ring(root)
    for child in root.findChildren(QWidget):
        apply_role_font(child)
        hook_focus_ring(child)


def repolish(widget):
    """属性变更后重新抛光 + 重套角色字体，否则 QSS 属性选择器/字阶不会更新。

    角色字体必须在 style.polish **之后**套用：抛光会把字体重解析回类默认值。
    """
    if widget is None:
        return
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    apply_role_font(widget)
    hook_focus_ring(widget)
    widget.update()


def set_variant(widget, variant):
    """设置 QSS 变体：``primary`` / ``secondary`` / ``ghost`` / ``danger`` / ``warning``。"""
    if widget is None:
        return
    widget.setProperty('variant', variant)
    repolish(widget)
    # 变体决定图标颜色（primary 上白 / 语义变体取字色），切换后重绘
    if widget.property('iconName'):
        _apply_button_icon(widget)


def set_prop(widget, name, value):
    """设置任意 QSS 属性并重新抛光。"""
    if widget is None:
        return
    widget.setProperty(name, value)
    repolish(widget)


def set_text_tone(label, tone=''):
    """设置语义文字色，替代面板里的 ``setStyleSheet('color: #RRGGBB')``。

    ``tone`` ∈ {'', 'muted', 'hint', 'primary', 'success', 'warning', 'danger'}。
    内部走 ``set_prop`` 重新抛光，因此同一 label 在运行时反复切换状态也能生效。
    """
    if label is None:
        return
    label.setObjectName('textTone')
    set_prop(label, 'tone', tone)


def apply_global_theme(app=None, theme='light'):
    """把主题挂到 ``QApplication``（独立窗口也能拿到样式）。

    ``theme``：``'light'``（默认，本期唯一落地）或 ``'dark'``（令牌已预留）。
    字体：全局体字 13px；具名/类级字阶（组框标题 14 粗、表头 12 粗等）由
    :data:`_ROLE_FONTS` + :func:`apply_font_roles` 决定，面板构建完调用一次。
    """
    app = app or QApplication.instance()
    if app is None:
        return None
    app.setStyle('Fusion')
    app.setFont(make_font('fs13'))
    app.setStyleSheet(build_stylesheet(theme))
    if os.environ.get('DSH_DISABLE_VISUAL_FX') != '1':
        install_visual_effects(app, theme)
    return app


# ==========================================================================
# 浮层阴影 / 键盘焦点环（QGraphicsDropShadowEffect；token 量化，只加视觉）
# ==========================================================================

def qcolor(value):
    """令牌色值（``#RRGGBB`` 或 ``rgba(r, g, b, a)``）→ :class:`QColor`。"""
    value = (value or '').strip()
    if value.startswith('#'):
        return QColor(value)
    m = re.match(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*'
                 r'(?:,\s*([\d.]+)\s*)?\)', value)
    if m:
        r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        a = 255 if m.group(4) is None else int(round(float(m.group(4)) * 255))
        return QColor(r, g, b, a)
    return QColor(value)


class RadarEmblem(QWidget):
    """极简雷达同心圆徽记（品牌与空态用，纯 QPainter，无外部图片）。

    ``chipped=True`` 时画成圆角方形色块（首页 Hero 品牌位）；
    否则为透明底的同心圆 + 扫描指针（空态引导）。
    全部颜色取自 :data:`TOKENS`，随主题切换；不接收鼠标事件、不占焦点。
    """

    def __init__(self, size=56, *, chipped=False, parent=None):
        super().__init__(parent)
        self._chipped = bool(chipped)
        self.setFixedSize(int(size), int(size))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def paintEvent(self, event):
        del event
        import math

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w = min(self.width(), self.height())
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self._chipped:
            painter.setPen(QPen(QColor(TOKENS['primaryBorder']), 1.0))
            painter.setBrush(QColor(TOKENS['primaryBg']))
            painter.drawRoundedRect(
                QRectF(0.5, 0.5, w - 1.0, w - 1.0),
                w * 0.26, w * 0.26,
            )
            ring = QColor(TOKENS['primary'])
            ring.setAlpha(95)
            ring_color = ring
            outer = w * 0.27
        else:
            ring_color = QColor(TOKENS['n300'])
            outer = w * 0.34
        accent = QColor(TOKENS['primary'])

        ring_pen = QPen(ring_color, 1.4)
        ring_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.NoBrush)
        for factor in (1.0, 0.64, 0.32):
            painter.drawEllipse(QPointF(cx, cy), outer * factor, outer * factor)

        angle = math.radians(38.0)
        sweep_pen = QPen(accent, 1.7)
        sweep_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(sweep_pen)
        painter.drawLine(
            QPointF(cx, cy),
            QPointF(cx + outer * math.cos(angle),
                    cy - outer * math.sin(angle)),
        )
        dot_r = max(1.5, w * 0.042)
        painter.setPen(Qt.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(cx, cy), dot_r, dot_r)
        target = math.radians(-20.0)
        painter.drawEllipse(
            QPointF(cx + outer * 0.64 * math.cos(target),
                    cy - outer * 0.64 * math.sin(target)),
            dot_r * 0.62, dot_r * 0.62,
        )
        painter.end()


class _VisualEffectsFilter(QObject):
    """键盘焦点环（只加视觉，不改任何几何）。**按控件安装**（见
    :func:`hook_focus_ring`），绝不装到 QApplication 上。

    * 焦点环：只给**键盘导航**获得焦点的输入/按钮类控件画 ``ringFocus``
      光环，对齐 ``:focus-visible`` 语义；鼠标点击/弹窗抢焦点不画环
      （Qt 无 KeyboardFocusReason，键盘导航 = Tab/Backtab/Shortcut；
      OtherFocusReason 含析构期焦点跳动，必须排除）。
      容器类（表格/列表/分栏）不画，避免整框发光。
    * 浮层阴影：**不挂 QGraphicsDropShadowEffect**——实测（2026-11-27 样张）
      它在 QMenu/下拉这类顶层弹窗上会被窗口矩形裁切成一圈黑边，还会顶掉
      Windows 原生 DWM 阴影。浮层层级改由「原生 DWM 阴影 + 1px ``borderCtl``
      描边 + ``sFloat`` 底」承担；``shadowFloat`` 令牌保留给未来嵌入式浮层。
    """

    _RING_WIDGETS = (QAbstractButton, QComboBox, QLineEdit, QTextEdit,
                     QPlainTextEdit, QAbstractSpinBox)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tokens = TOKENS_LIGHT
        self._active = True
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._deactivate)

    def _deactivate(self):
        """退出阶段停用：避免焦点事件落到析构中的控件上（0xC0000005）。"""
        self._active = False

    def eventFilter(self, obj, event):
        if not self._active or QApplication.closingDown():
            return False
        try:
            kind = event.type()
            if kind == QEvent.FocusIn:
                # 只认真键盘导航（Tab/Backtab/Shortcut）。OtherFocusReason
                # 会在控件析构时的焦点跳动中出现，排除。
                keyboard = event.reason() in (
                    Qt.TabFocusReason, Qt.BacktabFocusReason,
                    Qt.ShortcutFocusReason)
                if (isinstance(obj, self._RING_WIDGETS) and not obj.isWindow()
                        and keyboard
                        and not obj.property('_ringFx')):
                    ring = QGraphicsDropShadowEffect(obj)
                    ring.setBlurRadius(6)
                    ring.setOffset(0, 0)
                    ring.setColor(qcolor(self.tokens['ringFocus']))
                    ring.setProperty('_fxKind', 'ring')
                    obj.setGraphicsEffect(ring)
                    obj.setProperty('_ringFx', True)
            elif kind == QEvent.FocusOut:
                fx = obj.graphicsEffect()
                if fx is not None and fx.property('_fxKind') == 'ring':
                    obj.setGraphicsEffect(None)
                    obj.setProperty('_ringFx', False)
        except RuntimeError:
            # 控件已在析构中（sip 包装失效）：静默跳过，退出期防 0xC0000005
            pass
        return False


_VISUAL_EFFECTS = None


def _active_visual_effects():
    """返回仍存活的 _VisualEffectsFilter；若底层 QApplication 已销毁则清空引用。"""
    global _VISUAL_EFFECTS
    if _VISUAL_EFFECTS is None:
        return None
    try:
        _VISUAL_EFFECTS.objectName()
    except RuntimeError:
        _VISUAL_EFFECTS = None
    return _VISUAL_EFFECTS


def install_visual_effects(app=None, theme='light'):
    """初始化键盘焦点环效果器（幂等；随主题换色）。

    **不装应用级事件过滤器**：应用级过滤器在控件销毁期的事件分发会间歇
    0xC0000005（2026-11-27 二分实锤 2/3 复现），且 ``apply_font_roles``
    docstring 早有结论「应用级过滤器在长会话下持有悬空 sip 包装会导致
    堆损坏」。焦点环过滤器改由 :func:`hook_focus_ring` **按控件安装**：
    只接收自身事件，控件销毁时 Qt 自动摘除。安全开关
    ``DSH_DISABLE_VISUAL_FX=1`` 可整体停用。
    """
    global _VISUAL_EFFECTS
    app = app or QApplication.instance()
    if app is None or os.environ.get('DSH_DISABLE_VISUAL_FX') == '1':
        return None
    fx = _active_visual_effects()
    if fx is None:
        fx = _VisualEffectsFilter(app)
        _VISUAL_EFFECTS = fx
    fx.tokens = get_tokens(theme)
    return fx


def hook_focus_ring(widget):
    """给可画焦点环的控件按件挂过滤器（幂等；无害于其它控件）。"""
    fx = _active_visual_effects()
    if (fx is None or widget is None
            or not isinstance(widget, _VisualEffectsFilter._RING_WIDGETS)
            or widget.property('_fxHooked')):
        return
    try:
        widget.installEventFilter(fx)
        widget.setProperty('_fxHooked', True)
    except RuntimeError:
        pass


# ==========================================================================
# 图标：单色线性工厂（禁彩色系统图标；颜色随按钮变体自动切换）
# ==========================================================================

ICON_MAP = {
    'open': QStyle.SP_DialogOpenButton,
    'file': QStyle.SP_FileIcon,
    'delete': QStyle.SP_TrashIcon,
    'clear': QStyle.SP_DialogResetButton,
    'reload': QStyle.SP_BrowserReload,
    'apply': QStyle.SP_DialogApplyButton,
    'save': QStyle.SP_DialogSaveButton,
    'play': QStyle.SP_MediaPlay,
    'refresh': QStyle.SP_BrowserReload,
    'export': QStyle.SP_DialogSaveButton,
    'run': QStyle.SP_MediaPlay,
    'copy': QStyle.SP_FileDialogDetailedView,
}


def _icon_open(p):
    path = QPainterPath()
    path.moveTo(1.8, 4.6)
    path.lineTo(6.2, 4.6)
    path.lineTo(7.6, 6.3)
    path.lineTo(14.2, 6.3)
    path.lineTo(14.2, 12.6)
    path.lineTo(1.8, 12.6)
    path.closeSubpath()
    p.drawPath(path)


def _icon_file(p):
    path = QPainterPath()
    path.addRoundedRect(QRectF(4, 2.4, 8, 11.2), 1.2, 1.2)
    p.drawPath(path)
    p.drawLine(QPointF(6.2, 7.6), QPointF(9.8, 7.6))
    p.drawLine(QPointF(6.2, 10.2), QPointF(9.8, 10.2))


def _icon_delete(p):
    p.drawLine(QPointF(3.4, 4.6), QPointF(12.6, 4.6))
    p.drawLine(QPointF(6.4, 2.6), QPointF(9.6, 2.6))
    p.drawLine(QPointF(7, 2.6), QPointF(7, 4.6))
    p.drawLine(QPointF(9, 2.6), QPointF(9, 4.6))
    path = QPainterPath()
    path.moveTo(4.6, 4.6)
    path.lineTo(5.4, 13.2)
    path.lineTo(10.6, 13.2)
    path.lineTo(11.4, 4.6)
    p.drawPath(path)
    p.drawLine(QPointF(6.9, 6.8), QPointF(7.1, 11.2))
    p.drawLine(QPointF(9.1, 6.8), QPointF(8.9, 11.2))


def _icon_clear(p):
    p.drawEllipse(QPointF(8, 8), 5.4, 5.4)
    p.drawLine(QPointF(4.2, 11.8), QPointF(11.8, 4.2))


def _icon_reload(p):
    p.drawArc(QRectF(3, 3, 10, 10), 40 * 16, 275 * 16)
    # 缺口处箭头
    p.drawLine(QPointF(9.2, 3.6), QPointF(12.2, 4.4))
    p.drawLine(QPointF(12.2, 4.4), QPointF(11.6, 7.3))


def _icon_apply(p):
    p.drawLine(QPointF(3.4, 8.6), QPointF(6.6, 11.8))
    p.drawLine(QPointF(6.6, 11.8), QPointF(12.6, 4.6))


def _icon_save(p):
    path = QPainterPath()
    path.addRoundedRect(QRectF(2.6, 2.6, 10.8, 10.8), 1.4, 1.4)
    p.drawPath(path)
    p.drawLine(QPointF(5.4, 2.6), QPointF(5.4, 6.2))
    p.drawLine(QPointF(10.6, 2.6), QPointF(10.6, 6.2))
    p.drawLine(QPointF(5.4, 6.2), QPointF(10.6, 6.2))
    p.drawLine(QPointF(5, 10.8), QPointF(11, 10.8))


def _icon_play(p):
    path = QPainterPath()
    path.moveTo(5.4, 3.4)
    path.lineTo(13, 8)
    path.lineTo(5.4, 12.6)
    path.closeSubpath()
    p.drawPath(path)


def _icon_export(p):
    path = QPainterPath()
    path.addRoundedRect(QRectF(3, 8.4, 10, 5.2), 1.2, 1.2)
    p.drawPath(path)
    p.drawLine(QPointF(8, 6.6), QPointF(8, 2.8))
    p.drawLine(QPointF(5.8, 5), QPointF(8, 2.8))
    p.drawLine(QPointF(10.2, 5), QPointF(8, 2.8))


def _icon_copy(p):
    path1 = QPainterPath()
    path1.addRoundedRect(QRectF(2.6, 4.8, 7.6, 8.6), 1.2, 1.2)
    p.drawPath(path1)
    path2 = QPainterPath()
    path2.addRoundedRect(QRectF(5.8, 2.6, 7.6, 8.6), 1.2, 1.2)
    p.drawPath(path2)


def _icon_add(p):
    p.drawLine(QPointF(8, 3.2), QPointF(8, 12.8))
    p.drawLine(QPointF(3.2, 8), QPointF(12.8, 8))


def _icon_home(p):
    path = QPainterPath()
    path.moveTo(2.8, 8.4)
    path.lineTo(8, 3.4)
    path.lineTo(13.2, 8.4)
    p.drawPath(path)
    path2 = QPainterPath()
    path2.addRoundedRect(QRectF(4.6, 8.4, 6.8, 4.4), 0.8, 0.8)
    p.drawPath(path2)


def _icon_back(p):
    p.drawLine(QPointF(12.4, 8), QPointF(3.6, 8))
    p.drawLine(QPointF(7.2, 4.4), QPointF(3.6, 8))
    p.drawLine(QPointF(7.2, 11.6), QPointF(3.6, 8))


def _icon_forward(p):
    p.drawLine(QPointF(3.6, 8), QPointF(12.4, 8))
    p.drawLine(QPointF(8.8, 4.4), QPointF(12.4, 8))
    p.drawLine(QPointF(8.8, 11.6), QPointF(12.4, 8))


def _icon_pan(p):
    p.drawLine(QPointF(8, 2.8), QPointF(8, 13.2))
    p.drawLine(QPointF(2.8, 8), QPointF(13.2, 8))
    for a, b in (((8, 2.8), (6.4, 4.6)), ((8, 2.8), (9.6, 4.6)),
                 ((8, 13.2), (6.4, 11.4)), ((8, 13.2), (9.6, 11.4)),
                 ((2.8, 8), (4.6, 6.4)), ((2.8, 8), (4.6, 9.6)),
                 ((13.2, 8), (11.4, 6.4)), ((13.2, 8), (11.4, 9.6))):
        p.drawLine(QPointF(*a), QPointF(*b))


def _icon_zoom(p):
    p.drawEllipse(QPointF(7, 7), 4.2, 4.2)
    p.drawLine(QPointF(10.2, 10.2), QPointF(13.4, 13.4))


def _icon_config(p):
    for y, kx in ((4.6, 10.4), (8.0, 5.6), (11.4, 9.2)):
        p.drawLine(QPointF(3, y), QPointF(13, y))
        p.drawEllipse(QPointF(kx, y), 1.5, 1.5)


def _icon_marker(p):
    p.drawEllipse(QPointF(8, 6), 3.1, 3.1)
    p.drawLine(QPointF(8, 9.1), QPointF(8, 13.4))
    p.drawLine(QPointF(5.4, 6), QPointF(10.6, 6))


def _icon_filter(p):
    path = QPainterPath()
    path.moveTo(3, 3.4)
    path.lineTo(13, 3.4)
    path.lineTo(9.2, 8.2)
    path.lineTo(9.2, 12.8)
    path.lineTo(6.8, 11.2)
    path.lineTo(6.8, 8.2)
    path.closeSubpath()
    p.drawPath(path)


def _icon_edit(p):
    p.drawLine(QPointF(4.2, 11.8), QPointF(6.8, 10.6))
    p.drawLine(QPointF(6.8, 10.6), QPointF(12.6, 4.8))
    p.drawLine(QPointF(12.6, 4.8), QPointF(11.2, 3.4))
    p.drawLine(QPointF(11.2, 3.4), QPointF(5.4, 9.2))
    p.drawLine(QPointF(5.4, 9.2), QPointF(4.2, 11.8))


def _icon_clock(p):
    p.drawEllipse(QPointF(8, 8), 5.4, 5.4)
    p.drawLine(QPointF(8, 4.8), QPointF(8, 8))
    p.drawLine(QPointF(8, 8), QPointF(10.6, 9.4))


def _icon_calc(p):
    path = QPainterPath()
    path.addRoundedRect(QRectF(3.6, 2.6, 8.8, 10.8), 1.2, 1.2)
    p.drawPath(path)
    p.drawLine(QPointF(5.6, 5), QPointF(10.4, 5))
    for r in (7.6, 10.0):
        for c in (5.8, 8.0, 10.2):
            p.drawEllipse(QPointF(c, r), 0.7, 0.7)


_ICON_DRAWERS = {
    'open': _icon_open,
    'file': _icon_file,
    'delete': _icon_delete,
    'remove': _icon_delete,
    'clear': _icon_clear,
    'reload': _icon_reload,
    'refresh': _icon_reload,
    'apply': _icon_apply,
    'check': _icon_apply,
    'save': _icon_save,
    'export': _icon_save,
    'play': _icon_play,
    'run': _icon_play,
    'copy': _icon_copy,
    'add': _icon_add,
    'home': _icon_home,
    'back': _icon_back,
    'forward': _icon_forward,
    'pan': _icon_pan,
    'zoom': _icon_zoom,
    'config': _icon_config,
    'settings': _icon_config,
    'marker': _icon_marker,
    'filter': _icon_filter,
    'edit': _icon_edit,
    'clock': _icon_clock,
    'calc': _icon_calc,
}


def screen_device_pixel_ratio():
    """当前屏幕设备像素比（离屏/单屏取 primaryScreen；拿不到回 1.0）。"""
    screen = QApplication.primaryScreen()
    return float(screen.devicePixelRatio()) if screen is not None else 1.0


def _icon_color_for(button):
    """图标颜色 = 按钮当前文本角色（primary 白 / 语义变体取其字色 / 默认次要灰）。"""
    variant = button.property('variant') or ''
    if variant == 'primary':
        return QColor(TOKENS['n0'])
    if variant == 'warning':
        return QColor(TOKENS['warningText'])
    if variant == 'danger':
        return QColor(TOKENS['dangerText'])
    if variant == 'ghost':
        return QColor(TOKENS['primaryText'])
    if not button.isEnabled():
        return QColor(TOKENS['n400'])
    return QColor(TOKENS['n600'])


def line_icon_pixmap(name, color, size=16):
    """按名称绘制单色线性图标位图（16px 逻辑画布，按 DPR 放大光栅）。

    按 DPR 放大光栅再标回 devicePixelRatio：16px 逻辑图标在 200% 下
    以 32px 物理像素绘制，避免位图拉伸造成的“发虚”图标。
    注意：必须**画完再** setDevicePixelRatio——先标记会让 QPainter 按
    逻辑尺寸（px/dpr）裁剪画布，超出部分被切掉。未知名称返回 None。
    """
    drawer = _ICON_DRAWERS.get(name)
    if drawer is None:
        return None
    dpr = screen_device_pixel_ratio()
    px = max(1, int(round(size * dpr)))
    pix = QPixmap(px, px)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(px / 16.0, px / 16.0)
    pen = QPen(QColor(color), 1.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    drawer(painter)
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def make_line_icon(name, color=None, size=16):
    """单色线性图标 → :class:`QIcon`（默认当前主题文字色；未知名称返回空图标）。"""
    pix = line_icon_pixmap(name, QColor(color) if color else QColor(TOKENS['n600']), size)
    return QIcon(pix) if pix is not None else QIcon()


def _apply_button_icon(button):
    """按 ``iconName`` 属性重绘单色图标；未知名称回落系统标准图标。"""
    name = button.property('iconName')
    if not name:
        return
    size = int(button.property('iconSizePx') or 16)
    pix = line_icon_pixmap(name, _icon_color_for(button), size)
    if pix is None:
        icon_id = ICON_MAP.get(name, QStyle.SP_FileIcon)
        button.setIcon(button.style().standardIcon(icon_id))
        return
    button.setIcon(QIcon(pix))
    button.setIconSize(QSize(size, size))


def set_button_icon(button, icon_name, size=16):
    """给按钮设置单色线性图标（记录 iconName，变体切换时自动换色重绘）。"""
    button.setProperty('iconName', icon_name)
    button.setProperty('iconSizePx', size)
    _apply_button_icon(button)


# ==========================================================================
# 按钮变体助手（函数名保持不变，内部改为 property + repolish）
# ==========================================================================

def style_primary_button(button):
    """主操作按钮（每页最多 1 个 primary 实心按钮）。"""
    set_variant(button, 'primary')
    button.setCursor(Qt.PointingHandCursor)


def style_warning_button(button):
    """警告/需确认动作：描边形态，不整块填充。"""
    set_variant(button, 'warning')
    button.setCursor(Qt.PointingHandCursor)


def style_calc_button(button):
    """计算器主执行按钮：primary 变体 + 36px 高（--h-lg）。

    V2 §4.7 / §8 禁止「控件拉满整行」：主按钮按内容定宽，上限 240px，
    而不是跟着 1000px 宽的表单容器一起拉伸。
    """
    set_variant(button, 'primary')
    button.setMinimumHeight(SIZES_PX['hLg'])
    button.setMaximumWidth(240)
    button.setCursor(Qt.PointingHandCursor)


# 历史常量：保留名字以免外部 import 失败，内容改为"空样式"提示。
PRIMARY_BUTTON_STYLE = ''
WARNING_BUTTON_STYLE = ''
CALC_BUTTON_STYLE = ''
