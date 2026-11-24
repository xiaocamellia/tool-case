"""UI 主题令牌、全局 QSS 模板与按钮变体工具（SaaS 视觉方向，唯一真源）。

设计依据：本任务「便携化工具箱 UI 改版（SaaS 风 + 工具首页）」规格。
``docs/设计文档/UI视觉规范V2.md`` 不再作为视觉方向权威，其中仍成立的工程约束
（4px 栅格、语义色不滥用于普通按钮、数字等宽、容器选择器带 objectName、
禁 emoji 功能图标）继续沿用。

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
* **阴影**：最多两级（卡片 hover 一级、弹窗一级），QSS 无法做 box-shadow，
  统一用「边框 + 底色台阶」模拟（见 ``#toolCard:hover``），禁止发光/重投影。
"""

from __future__ import annotations

from string import Template

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QApplication, QStyle

# ==========================================================================
# 设计令牌（唯一真源）
# ==========================================================================

#: 字体族：中文/混排 与 纯数值（等宽）分开声明。
FONT_CJK = "'Microsoft YaHei UI', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif"
FONT_MONO = "'Cascadia Mono', 'Consolas', 'JetBrains Mono', monospace"

#: SaaS 浅色令牌。字阶收敛为 12/13/14/16/20/24 px（QSS 用 pt 等值）；
#: 旧键名（fs11/fs15/fs17/fs26/fs32）保留但值已映射到新阶，避免面板改动。
TOKENS_LIGHT = {
    # ---- 中性灰阶（冷灰 blue-cast，正文对比度 ≥4.5:1）----
    'n0': '#FFFFFF',
    'n100': '#EFF1F5',
    'n200': '#E2E6EC',
    'n300': '#D0D6DE',
    'n400': '#A6B0BC',
    'n500': '#5F6B76',      # 提示文字：对白/inset/窗口底/选中底均 ≥4.5:1
    'n600': '#5A6673',
    'n700': '#454F5B',
    'n800': '#2A323B',
    'n900': '#14191F',
    # ---- 表面与层次 ----
    'sApp': '#F6F7F9',      # L0 窗口底
    'sPanel': '#FFFFFF',    # L1/L2/L4 卡片底
    'sInset': '#F0F2F5',    # L3 内嵌凹陷（表格区/结果区/图区/只读文本）
    'sHover': '#EEF1F5',    # 悬停底
    'sSel': '#E6EEF4',      # 选中底（唯一强调色的淡色阶）
    # ---- 语义色（只表状态，不用于普通按钮填充）----
    'primary': '#2F6A8C',           # 全项目唯一强调色
    'primaryHv': '#3A7B9F',
    'primaryActive': '#24546F',
    'primaryBg': '#EAF2F7',
    'primaryBorder': '#BFD5E2',
    'primaryText': '#1F4A62',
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
    # ---- 图表色板（matplotlib 专用，按序分配；不参与界面 chrome）----
    'chart1': '#2F6A8C',
    'chart2': '#C4661F',
    'chart3': '#2E8A6E',
    'chart4': '#A34A50',
    'chart5': '#6A5AA8',
    'chart6': '#7A6B3F',
    'chart7': '#3E8BA6',
    'chart8': '#6E6259',
    # ---- 字阶（QSS 值：**整数 px**；名义 px 见 FONT_SIZES_PX）----
    # 用 px 而非 pt：高 DPI 缩放下 pt 会换算成 13.33px 这类分数尺寸，
    # 字形引擎按分数尺寸 hint 出软边（“发虚”）；整数 px 在 DPR1/2 下都是
    # 整数物理像素，ClearType/hinting 正常出锐利字。
    'fs12': '12px',        # 12px 说明/徽章
    'fs12s': '12px',
    'fs11': '12px',        # 旧键，收敛到下限 12px
    'fs13': '13px',        # 13px 正文
    'fs14': '14px',        # 14px 强调正文/卡片名
    'fs15': '16px',        # 旧键 → 16px 小节标题
    'fs16': '16px',       # 16px 区块标题
    'fs17': '20px',       # 旧键 → 20px 页面标题
    'fs20': '20px',       # 20px 大标题/KPI
    'fs26': '20px',       # 旧键 → 20px
    'fs24': '24px',       # 24px 主结果数值（字阶上限）
    'fs32': '24px',       # 旧键 → 24px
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
    'r1': '6px',          # 输入框/列表/表格
    'r2': '8px',          # 按钮/组框/chip
    'r3': '8px',          # 菜单/浮层
    'rCard': '10px',      # 卡片
    'rBtn': '8px',        # 按钮
    'rDlg': '14px',       # 弹窗
    'bw': '1px',
    # ---- 尺寸 ----
    'hSm': '28px',
    'hMd': '32px',
    'hLg': '36px',
    'hSearch': '44px',
    'hPageHeader': '44px',
    'hKpi': '76px',
    'hStatus': '26px',
    'hTab': '36px',
    # ---- 字体族（供 QSS 插值）----
    'fontCJK': FONT_CJK,
    'fontMono': FONT_MONO,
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
    'sApp': '#17181C',      # 暗色底（任务规格预留值）
    'sPanel': '#202126',    # 暗色卡片（任务规格预留值）
    'sInset': '#1B1C21',
    'sHover': '#26282F',
    'sSel': '#23394A',
    'primary': '#5B9BC4',
    'primaryHv': '#6EA9CF',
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
    return Template(MAIN_STYLESHEET_TEMPLATE).substitute(get_tokens(theme))

#: 代码里（非 QSS）需要用到数值时走这两个表，避免面板出现魔法值。
#: 键名为名义 px（12/13/14/16/20/24 字阶）；旧键保留、值已映射到新阶。
FONT_SIZES_PX = {
    'fs11': 12, 'fs12': 12, 'fs12s': 12, 'fs13': 13, 'fs14': 14,
    'fs15': 16, 'fs16': 16, 'fs17': 20, 'fs20': 20, 'fs24': 24,
    'fs26': 20, 'fs32': 24,
}

SPACING_PX = {
    'sp1': 2, 'sp2': 4, 'sp3': 6, 'sp4': 8, 'sp5': 12, 'sp6': 16,
    'sp7': 20, 'sp8': 24, 'sp9': 32, 'sp10': 40,
}

SIZES_PX = {
    'hSm': 28, 'hMd': 32, 'hLg': 36, 'hSearch': 44, 'hPageHeader': 44,
    'hKpi': 76, 'hStatus': 26, 'hTab': 36,
    'rowForm': 32, 'rowTable': 26, 'rowHead': 30,
    'iconSm': 14, 'iconMd': 16, 'navW': 216, 'navWCollapsed': 64,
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
/* §6.4：QWidget 选择器只允许写 font-family，颜色/字号逐个控件 */
QWidget {
    font-family: $fontCJK;
}
QLabel { color: $n700; font-size: $fs13; background: transparent; }
QLabel:disabled { color: $n400; }

/* ---------- §4.1 页签 ---------- */
QTabWidget::pane {
    border: none;
    border-top: 1px solid $n200;
    background: $sPanel;
}
QTabWidget::tab-bar { background: transparent; }
QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent;
    color: $n600;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 0 $sp6;
    min-height: $hTab;
    font-size: $fs13;
}
QTabBar::tab:hover { color: $n800; background: $sHover; }
QTabBar::tab:selected {
    color: $primary;
    border-bottom: 2px solid $primary;
    font-weight: 600;
}
QTabBar::tab:disabled { color: $n400; }
/* 窄屏（<1280px）：短页签名 + 12px + 8px 内边距。
   实测 Microsoft YaHei 13.3px 下 9 个全称页签共需 1471px，1024 窗口必然出
   滚动箭头；短名 + 12px 后为 942px，可完整显示。全称由 tooltip 与页头承载。 */
QTabBar[compact="true"]::tab { padding: 0 8px; font-size: $fs12s; }
QTabBar[compact="true"]::tab:selected { font-weight: 600; }
QTabBar QToolButton {
    background: $n100;
    border: 1px solid $n200;
    border-radius: $r1;
    width: 24px;
}

/* ---------- §4.2 页面标题区 ---------- */
QWidget#pageHeader {
    background: $sPanel;
    border-bottom: 1px solid $n200;
    min-height: $hPageHeader;
}
QLabel#pageTitle { font-size: $fs17; font-weight: 600; color: $n900; }
QLabel#pageSubtitle { font-size: $fs12; color: $n600; }

/* ---------- §4.3 组框 / 卡头 ---------- */
/* ---------- §4.3 组框 / 卡头（密度 token：标题带 16、内距 8/12/16） ---------- */
QGroupBox {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $r2;
    margin-top: $sp6;            /* 标题带 ≥16px，标题不再压到首行控件 */
    padding: $sp4 $sp6 $sp5 $sp6;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: $sp5;
    padding: 0 $sp3;
    background: $sPanel;
    color: $n800;
    font-size: $fs14;
    font-weight: 600;
}
QGroupBox:disabled { color: $n500; }

/* ---------- §4.7 按钮四变体（五态：default/hover/active/focus/disabled）---- */
QPushButton {
    min-height: $hMd;
    padding: 0 $sp6;             /* 左右 16px，避免文字贴按钮边 */
    background: $n0;
    color: $n800;
    border: 1px solid $n300;
    border-radius: $rBtn;
    font-size: $fs13;
}
QPushButton:hover { background: $sHover; border-color: $n400; }
QPushButton:pressed { background: $sSel; border-color: $primary; }
QPushButton:focus { border-color: $primary; }
QPushButton:disabled {
    background: $n100; border-color: $n200; color: $n400;
}
QPushButton[variant="primary"] {
    background: $primary;
    border: 1px solid $primary;
    color: $n0;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background: $primaryHv; border-color: $primaryHv;
}
QPushButton[variant="primary"]:pressed {
    background: $primaryActive; border-color: $primaryActive;
}
QPushButton[variant="primary"]:focus { border-color: $primaryActive; }
QPushButton[variant="primary"]:disabled {
    background: $n400; border-color: $n400; color: $n0;
}
QPushButton[variant="secondary"] {
    background: $n0; border: 1px solid $n300; color: $n800;
}
QPushButton[variant="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: $primaryText;
    padding: 0 8px;
}
QPushButton[variant="ghost"]:hover { background: $sHover; border-color: $n200; }
QPushButton[variant="ghost"]:pressed { background: $sSel; }
QPushButton[variant="ghost"]:focus { border-color: $primaryBorder; }
QPushButton[variant="danger"] {
    background: $n0; border: 1px solid $dangerBorder; color: $dangerText;
}
QPushButton[variant="danger"]:hover { background: $dangerBg; }
QPushButton[variant="danger"]:pressed { background: $dangerBg; border-color: $danger; }
QPushButton[variant="danger"]:focus { border-color: $danger; }
QPushButton[variant="warning"] {
    /* SaaS：警告=白底琥珀描边（语义色只表状态，不整块填充） */
    background: $n0; border: 1px solid $warningBorder; color: $warningText;
}
QPushButton[variant="warning"]:hover { background: $warningBg; border-color: $warning; }
QPushButton[variant="warning"]:pressed { background: $warningBgHv; border-color: $warning; }
QPushButton[variant="warning"]:focus { border-color: $warning; }
QPushButton[compact="true"] { min-height: 24px; padding: 0 8px; }

QToolButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $r1;
    padding: 2px 4px;
    color: $n700;
}
QToolButton:hover { background: $sHover; border-color: $n200; }
QToolButton:pressed { background: $sSel; }

/* ---------- §4.9 输入控件（五态；内距 token：横 12） ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit {
    min-height: $hSm;
    padding: 0 $sp5;
    background: $n0;
    color: $n800;
    border: 1px solid $n300;
    border-radius: $r1;
    font-size: $fs13;
    selection-background-color: $sSel;
    selection-color: $n900;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: $n400;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: $primary;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    background: $n100; border-color: $n200; color: $n400;
}
QLineEdit[state="error"] { border-color: $danger; }
QLineEdit[readOnly="true"] { background: $sInset; color: $n600; }
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 18px;
    border: none;
    background: transparent;
}
QComboBox QAbstractItemView {
    background: $n0;
    border: 1px solid $n300;
    border-radius: $r1;
    selection-background-color: $sSel;
    selection-color: $n900;
    outline: none;
}
QCheckBox, QRadioButton { spacing: $sp4; font-size: $fs13; color: $n700; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 14px; height: 14px;
    border: 1px solid $n300;
    border-radius: $r1;
    background: $n0;
}
QRadioButton::indicator { border-radius: 7px; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: $primary; border-color: $primary;
}
QCheckBox:disabled, QRadioButton:disabled { color: $n400; }

/* ---------- 只读文本 / 日志区（L3 凹陷） ---------- */
QTextEdit, QPlainTextEdit {
    background: $sInset;
    color: $n700;
    border: 1px solid $n200;
    border-radius: $r1;
    padding: 4px 6px;
    font-size: $fs13;
    selection-background-color: $sSel;
    selection-color: $n900;
}
QTextEdit[readOnly="true"], QPlainTextEdit[readOnly="true"] {
    background: $sInset; color: $n700;
}
QTextEdit[flat="true"], QPlainTextEdit[flat="true"] {
    border: none; background: transparent;
}

/* ---------- 列表 ---------- */
QListWidget, QTreeWidget, QTreeView {
    background: $n0;
    border: 1px solid $n200;
    border-radius: $r1;
    font-size: $fs13;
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
    background: $sSel; color: $n900;
}
QHeaderView { background: $n100; }
QHeaderView::section {
    background: $n100;
    color: $n600;
    border: none;
    border-bottom: 1px solid $n300;
    padding: 0 $sp5;
    min-height: 29px;
    font-size: $fs12s;
    font-weight: 600;
}

/* ---------- §4.6 表格 ---------- */
QTableWidget, QTableView {
    background: $n0;
    alternate-background-color: $sInset;
    border: 1px solid $n200;
    border-radius: $r1;
    gridline-color: transparent;
    selection-background-color: $sSel;
    selection-color: $n900;
    font-size: $fs13;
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
    background: $sSel; color: $n900;
}
QTableCornerButton::section { background: $n100; border: none; }

/* ---------- §4.10 滚动条 ---------- */
QScrollBar:vertical {
    background: transparent; width: 10px; margin: 0; border: none;
}
QScrollBar::handle:vertical {
    background: $n300; min-height: 32px; border-radius: 5px;
}
QScrollBar::handle:vertical:hover { background: $n400; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0; width: 0; border: none;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QScrollBar:horizontal {
    background: transparent; height: 10px; margin: 0; border: none;
}
QScrollBar::handle:horizontal {
    background: $n300; min-width: 32px; border-radius: 5px;
}
QScrollBar::handle:horizontal:hover { background: $n400; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0; width: 0; border: none;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: none; }

/* ---------- 分隔条 ---------- */
QSplitter::handle { background: $n200; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QSplitter::handle:hover { background: $n300; }

/* ---------- §4.11 状态栏 ---------- */
QStatusBar {
    background: $n100;
    border-top: 1px solid $n200;
    min-height: 25px;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $n600; font-size: $fs12; }
QStatusBar QLabel#statusVersion {
    font-family: $fontMono;
    padding-right: 12px;
}
QStatusBar QLabel#statusTask { color: $primary; padding: 0 6px; }
QProgressBar {
    border: none;
    background: $n200;
    border-radius: $r1;
    max-height: 6px;
    text-align: center;
    font-size: $fs11;
    color: $n600;
}
QProgressBar::chunk { background: $primary; border-radius: 2px; }

/* ---------- §4 浮层：菜单 / 提示 / 对话框 ---------- */
QMenu {
    background: $sPanel;
    border: 1px solid $n300;
    border-radius: $r3;
    padding: 4px;
}
QMenu::item {
    padding: $sp4 $sp8 $sp4 $sp5;
    border-radius: $r1;
    color: $n800;
    font-size: $fs13;
}
QMenu::item:selected { background: $sSel; color: $n900; }
QMenu::separator { height: 1px; background: $n200; margin: 4px 8px; }
QToolTip {
    background: $n800;
    color: $n0;
    border: none;
    border-radius: $r1;
    padding: 4px 6px;
    font-size: $fs12;
}

/* ---------- 结果卡（信息呈现规范 §3） ---------- */
QFrame#resultCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
}
QLabel#resultCardTitle { color: $n800; font-size: $fs14; font-weight: 600; }
QLabel#resultValue {
    color: $n900; font-size: $fs32; font-weight: 600; font-family: $fontMono;
}
QLabel#resultValue[state="empty"] { color: $n500; }
QLabel#resultValue[dense="true"] { font-size: $fs26; }
QLabel#resultValue[state="loading"] { color: $n600; font-size: $fs17; }
QLabel#resultValue[state="error"] { color: $dangerText; font-size: $fs17; }
QLabel#resultUnit { color: $n600; font-size: $fs14; }
QLabel#resultNote { color: $n600; font-size: $fs12; }
QFrame#paramRow { background: transparent; border: none; }
QFrame#paramRow[alt="true"] { background: $sInset; }
QLabel#paramKey { color: $n600; font-size: $fs13; }
QLabel#paramVal {
    color: $n800; font-size: $fs13; font-family: $fontMono;
}
QLabel#paramVal[state="muted"] { color: $n500; }
QLabel#paramGroup {
    color: $n600; font-size: $fs12s; font-weight: 600;
}
QFrame#hintBar {
    background: $infoBg;
    border: none;
    border-left: 3px solid $info;
    border-radius: $r1;
}
QFrame#hintBar[kind="warning"] {
    background: $warningBg; border-left: 3px solid $warning;
}
QFrame#hintBar[kind="danger"] {
    background: $dangerBg; border-left: 3px solid $danger;
}
QFrame#hintBar[kind="neutral"] {
    background: $n100; border-left: 3px solid $n300;
}
QLabel#hintText { color: $infoText; font-size: $fs12; }
QLabel#hintText[kind="warning"] { color: $warningText; }
QLabel#hintText[kind="danger"] { color: $dangerText; }
QLabel#hintText[kind="neutral"] { color: $n600; }

/* ---------- §4.4 KPI 卡 ---------- */
QFrame#kpiCard {
    background: $n0;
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
QLabel#kpiLabel { color: $n600; font-size: $fs12s; font-weight: 600; }
QLabel#kpiValue {
    color: $n900; font-size: $fs26; font-weight: 600; font-family: $fontMono;
}
QLabel#kpiValue[state="empty"] { color: $n500; }
QLabel#kpiUnit { color: $n600; font-size: $fs12; }
QLabel#kpiHint { color: $n500; font-size: $fs12; }

/* ---------- §4.8 徽章 ---------- */
QLabel#badge {
    min-height: 18px;
    padding: 0 6px;
    border-radius: $r1;
    border: 1px solid $n200;
    background: $n100;
    color: $n600;
    font-size: $fs11;
    font-weight: 600;
}
QLabel#badge[tone="primary"] {
    background: $primaryBg; border-color: $primaryBorder; color: $primaryText;
}
QLabel#badge[tone="success"] {
    background: $successBg; border-color: $successBorder; color: $successText;
}
QLabel#badge[tone="warning"] {
    background: $warningBg; border-color: $warningBorder; color: $warningText;
}
QLabel#badge[tone="danger"] {
    background: $dangerBg; border-color: $dangerBorder; color: $dangerText;
}

/* ---------- §4.12 空态 / §4.13 错误态 ---------- */
QFrame#emptyState {
    background: $sInset;
    border: 1px solid $n200;
    border-radius: $r2;
}
QLabel#emptyTitle { color: $n600; font-size: $fs13; }
QLabel#emptyHint { color: $n500; font-size: $fs12; }
QFrame#errorBar {
    background: $dangerBg;
    border: none;
    border-left: 3px solid $danger;
    border-radius: $r1;
    min-height: 28px;
}
QLabel#errorText { color: $dangerText; font-size: $fs12; }
QLabel#sectionTitle { color: $n800; font-size: $fs15; font-weight: 600; }
QLabel#errorPageTitle { color: $dangerText; font-size: $fs15; font-weight: 600; }
QLabel#textMuted { color: $n600; font-size: $fs12; }
QLabel#textMuted[tone="success"] { color: $successText; }
QLabel#textMuted[tone="warning"] { color: $warningText; }
QLabel#textMuted[tone="danger"] { color: $dangerText; }
QLabel#textMuted[tone="primary"] { color: $primaryText; }
QLabel#textMuted[tone="muted"] { color: $n500; }
QLabel#textHint { color: $n500; font-size: $fs12; }
QLabel#textStrong { color: $n800; font-weight: 600; }
/* 语义文字色：供状态标签使用，避免面板里再写 color: #RRGGBB */
QLabel#textPrimary { color: $primaryText; }
QLabel#textSuccess { color: $successText; }
QLabel#textWarning { color: $warningText; }
QLabel#textDanger { color: $dangerText; }
QLabel#textInfo { color: $infoText; }
QLabel#monoValue { font-family: $fontMono; color: $n800; }
QLabel#formulaLabel {
    background: $infoBg;
    color: $infoText;
    border: 1px solid $infoBorder;
    border-radius: $r1;
    padding: 6px 10px;
    font-family: $fontMono;
    font-size: $fs12;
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
    padding: 14px;
}
QFrame#featureCard:hover { background: $sInset; border-color: $n400; }
QFrame#stepCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
    padding: 4px;
    margin: 2px;
}
QLabel#summaryTile {
    background: $sInset;
    border: 1px solid $n200;
    border-radius: $r2;
    padding: 5px;
    color: $n800;
}
QLabel#statusBadge {
    background: $n100; color: $n600;
    border: 1px solid $n200; border-radius: $r2;
    padding: 6px 10px; font-weight: 600;
}
QLabel#statusBadge[tone="running"] { background: $primaryBg; color: $primaryText; border-color: $primaryBorder; }
QLabel#statusBadge[tone="success"] { background: $successBg; color: $successText; border-color: $successBorder; }
QLabel#statusBadge[tone="error"]   { background: $dangerBg;  color: $dangerText;  border-color: $dangerBorder; }
QLabel#tipBar {
    background: $sInset; color: $n600;
    border: 1px solid $n200; border-radius: $r2;
    padding: 8px; font-size: $fs12;
}
QWidget#warningBanner { background: $warningBg; border-bottom: 2px solid $warning; }
QWidget#errorBanner   { background: $dangerBg;  border-bottom: 2px solid $danger; }
QPushButton#dangerIconButton {
    background: $dangerBg; color: $dangerText;
    border: none; border-radius: $r2;
}
QPushButton#dangerIconButton:hover { background: $dangerBorder; }

/* ---------- 工具首页（布局 B）：搜索 / 分类 / 最近 / 工具卡片 ---------- */
QFrame#homeTopBar {
    background: $sPanel;
    border-bottom: 1px solid $n200;
}
QLineEdit#homeSearch {
    min-height: $hSearch;
    padding: 0 40px;
    font-size: $fs14;
    background: $n0;
    border: 1px solid $n300;
    border-radius: $rBtn;
    color: $n800;
}
QLineEdit#homeSearch:hover { border-color: $n400; }
/* 焦点 2px 环：border 变粗不改外框尺寸，同步补偿 padding 保持文字不跳 */
QLineEdit#homeSearch:focus {
    border: 2px solid $primary;
    padding: 0 39px;
}
QLineEdit#homeSearch:disabled { background: $n100; border-color: $n200; color: $n400; }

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
    min-height: 28px;
    padding: 0 8px;
    font-size: $fs12;
}
QPushButton#navCollapse:hover { background: $sHover; color: $n800; border-color: $n200; }
QPushButton#navCollapse:pressed { background: $sSel; }
QListWidget#categoryList {
    background: transparent;
    border: none;
    outline: none;
    font-size: $fs13;
}
QListWidget#categoryList::item {
    min-height: 36px;
    margin: 2px 12px;
    padding: 0 8px;
    border: none;
    border-radius: $rBtn;
    color: $n700;
    background: transparent;
}
QListWidget#categoryList::item:hover { background: $sHover; color: $n800; }
/* 分类选中：淡背景（2px 强调条二选一，本项目选淡背景） */
QListWidget#categoryList::item:selected {
    background: $sSel;
    color: $primaryText;
    font-weight: 600;
}
QListWidget#categoryList::item:selected:disabled { color: $n500; font-weight: 400; }
/* 折叠态（64px 轨）：收紧内距、字号降到 12px，保证双字短标完整可见 */
QListWidget#categoryList[collapsed="true"]::item {
    margin: 2px 4px;
    padding: 0 2px;
    font-size: $fs12;
    text-align: center;
}
QLabel#navGlyph {
    color: $n600;
    font-size: $fs14;
    font-weight: 500;
    background: transparent;
}

/* 卡片 hover 浮层内的收藏 / 更多（QToolButton） */
QToolButton#cardIconButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $r1;
    color: $n500;
    min-width: 24px;
    min-height: 24px;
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
    min-height: 36px;
    padding: 0 14px;
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rBtn;
    color: $n700;
    font-size: $fs13;
}
QPushButton#recentChip:hover {
    border-color: $primaryBorder;
    background: $n0;
    color: $n800;
}
QPushButton#recentChip:pressed { border-color: $primary; background: $sSel; }
QPushButton#recentChip:focus { border-color: $primary; }

QFrame#toolCard {
    background: $sPanel;
    border: 1px solid $n200;
    border-radius: $rCard;
}
/* 卡片 hover：一级反馈，只换边框/底色台阶，不改尺寸、不加投影 */
QFrame#toolCard:hover {
    border-color: $primaryBorder;
    background: $n0;
}
QFrame#toolCard[pressed="true"] {
    border-color: $primary;
    background: $sHover;
}
QFrame#toolCard:focus {
    border-color: $primary;
}
QLabel#toolCardName {
    color: $n800;
    font-size: $fs14;
    font-weight: 500;
    background: transparent;
}
QLabel#toolCardDesc {
    color: $n600;
    font-size: $fs12;
    background: transparent;
}
QFrame#toolCardActions {
    background: $sPanel;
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
    font-size: $fs16;
    font-weight: 600;
    background: transparent;
}
QPushButton#backHomeBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $rBtn;
    color: $primaryText;
    min-height: $hMd;
    padding: 0 12px;
    font-size: $fs13;
}
QPushButton#backHomeBtn:hover { background: $sHover; border-color: $n200; }
QPushButton#backHomeBtn:pressed { background: $sSel; }
QPushButton#backHomeBtn:focus { border-color: $primaryBorder; }
"""

MAIN_STYLESHEET = build_stylesheet('light')

#: 兼容旧名（历史上被 import 过）
STATUSBAR_STYLE = ''


# ==========================================================================
# §6.3 属性 + 重新抛光
# ==========================================================================

def repolish(widget):
    """属性变更后重新抛光，否则 QSS 属性选择器不会重绘。"""
    if widget is None:
        return
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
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
    """
    app = app or QApplication.instance()
    if app is None:
        return None
    app.setStyle('Fusion')
    app.setStyleSheet(build_stylesheet(theme))
    return app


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


_ICON_DRAWERS = {
    'open': _icon_open,
    'file': _icon_file,
    'delete': _icon_delete,
    'clear': _icon_clear,
    'reload': _icon_reload,
    'refresh': _icon_reload,
    'apply': _icon_apply,
    'save': _icon_save,
    'export': _icon_save,
    'play': _icon_play,
    'run': _icon_play,
    'copy': _icon_copy,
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


def _apply_button_icon(button):
    """按 ``iconName`` 属性重绘单色图标；未知名称回落系统标准图标。"""
    name = button.property('iconName')
    if not name:
        return
    size = int(button.property('iconSizePx') or 16)
    drawer = _ICON_DRAWERS.get(name)
    if drawer is None:
        icon_id = ICON_MAP.get(name, QStyle.SP_FileIcon)
        button.setIcon(button.style().standardIcon(icon_id))
        return
    # 按 DPR 放大光栅再标回 devicePixelRatio：16px 逻辑图标在 200% 下
    # 以 32px 物理像素绘制，避免位图拉伸造成的“发虚”图标。
    # 注意：必须**画完再** setDevicePixelRatio——先标记会让 QPainter 按
    # 逻辑尺寸（px/dpr）裁剪画布，超出部分被切掉。
    dpr = screen_device_pixel_ratio()
    px = max(1, int(round(size * dpr)))
    pix = QPixmap(px, px)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(px / 16.0, px / 16.0)
    pen = QPen(_icon_color_for(button), 1.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    drawer(painter)
    painter.end()
    pix.setDevicePixelRatio(dpr)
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
