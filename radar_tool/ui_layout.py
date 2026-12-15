"""布局基元（便携化工具箱 · 布局重构唯一落点）。

职责边界
--------
只提供**布局构造与几何计算**：不含业务逻辑，不改动任何面板的对外 API，
不引入新的 UI 框架。所有尺寸取自 :mod:`radar_tool.ui_theme` 的
``SPACING_PX`` / ``SIZES_PX``，本模块不新增魔法值。

被测试锁定的属性名（``result_text`` / ``metrics_text`` / ``metrics_table`` /
``table_cmp_metrics`` / ``txt_stats`` / ``custom_coords_table`` /
``data_table`` / ``frame_table``）一律由各面板自己持有，本模块不参与命名。

设计依据
--------
1. **表单标签列**：实测证明 ``QGridLayout`` 本身能对齐（同一栅格内控件左缘
   恒定），漂移真因是**标签列被拉伸填满剩余空间**——控件列有
   ``setMaximumWidth(320)`` 上限，多余横向空间全被标签列吸收，导致
   不同栅格的标签列宽从 219px 到 342px 不等，控件左缘随之漂移 106px。
   修复方式：标签列**固定宽度**，标签控件 ``setFixedWidth`` + 右对齐。
2. **长标签**：``QLabel`` 没有 ``setTextElideMode``，放不下就是直接裁字
   （无省略号）。因此标签列宽必须按**可见标签**的最长值确定；随构型切换
   显隐的动态标签，需在切换时重算（见 :func:`sync_form_label_width`）。
3. **表格**：Qt 5.15 的 ``QTableView`` 表头**不属于 viewport**，只要表格
   高度受限，超出部分走表格自身的垂直滚动条，表头永远可见——所以
   "表头固定" 的正确实现是**限制表格高度**，而非 detached header。
   整表 ``Stretch`` 会把长表头挤成竖排（实测 6 列表被均分为
   ``[104,104,103,103,103,103]``，导致「平移σ(mm)」被截断），必须改为
   **按内容定宽 + 末列 stretch**。
4. **长文本省略**：Qt **不会**为被省略的文本自动生成 tooltip，
   数据填充后必须调用 :func:`fill_tooltip`。
"""

from __future__ import annotations

from PyQt5.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QToolButton,
    QWidget,
)

from .ui_theme import (SIZES_PX, SPACING_PX, TOKENS, make_font,
                      make_line_icon)

# ---------------------------------------------------------------------------
# 尺寸常量（语义命名，值全部落到 ui_theme 令牌）
# ---------------------------------------------------------------------------

#: 表单标签列宽默认值。实际生效值由 :func:`sync_form_label_width` 按
#: 可见标签实测宽度动态确定，本值仅作为下限与兜底。
LABEL_COL_W = SIZES_PX.get('labelColW', 120)
#: 标签列宽下限（与 ``ui_result_card._make_row`` 的 paramKey 96px 同源）。
LABEL_COL_MIN_W = SIZES_PX.get('labelColMinW', 96)
#: 主控件列宽下限。
CTRL_MIN_W = SIZES_PX.get('ctrlMinW', 96)
#: 主控件列宽上限。
CTRL_MAX_W = SIZES_PX.get('ctrlMaxW', 320)
#: 表格数值列宽。
COL_NUM_W = SIZES_PX.get('colNumW', 96)
#: 表格文字列宽。
COL_TEXT_W = SIZES_PX.get('colTextW', 128)
#: 表格表头行高。
HEADER_H = SIZES_PX.get('tableHdrH', 30)
#: 表格数据行高。
ROW_H = SIZES_PX.get('tableRowH', 28)
#: 表格默认可见行数（超出走表格自身滚动条，表头常驻）。
TABLE_VISIBLE_ROWS = SIZES_PX.get('tableVisibleRows', 6)
#: 工具栏按钮最小宽度（窄屏换行时防止被压扁）。
BTN_MIN_W = SIZES_PX.get('btnMinW', 96)

#: 布局间距白名单（4/8 刻度）。组件内 padding 可另用 sp1(2)/sp3(6)。
SPACING_ALLOWED = (0, 4, 8, 12, 16, 24, 32, 40)

#: 表单行/列间距（sp4 = 8px）。
GAP = SPACING_PX['sp4']


# ---------------------------------------------------------------------------
# 表单栅格
# ---------------------------------------------------------------------------

def form_label(text, *, tooltip=None, width=None):
    """构造一个右对齐的表单标签。

    宽度默认不写死——由 :func:`sync_form_label_width` 按可见标签统一确定；
    传入 ``width`` 可强制指定。
    """
    label = QLabel(str(text))
    label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    label.setToolTip(str(tooltip if tooltip is not None else text))
    if width:
        label.setFixedWidth(int(width))
    return label


def _iter_form_grids(root):
    """产出 ``(grid, rows)``：rows 为 ``{row: {col: widget}}``，仅含第 0 列
    存在标签的栅格（排除纯表格/纯按钮网格）。"""
    for grid in root.findChildren(QGridLayout):
        by_row: dict[int, dict[int, object]] = {}
        for index in range(grid.count()):
            item = grid.itemAt(index)
            if item is None:
                continue
            widget = item.widget()
            if widget is None:
                continue
            row, col, rowspan, colspan = grid.getItemPosition(index)
            if rowspan > 1 or colspan > 1:
                continue
            by_row.setdefault(row, {})[col] = widget
        rows = {
            row: cols for row, cols in by_row.items()
            if isinstance(cols.get(0), QLabel)
        }
        if rows:
            yield grid, rows


def _visible_label_widths(rows):
    """返回该栅格内**可见**标签的实测宽度列表。"""
    widths = []
    for cols in rows.values():
        label = cols.get(0)
        if not isinstance(label, QLabel) or label.isHidden():
            continue
        widths.append(label.fontMetrics().horizontalAdvance(label.text()))
    return widths


def sync_form_label_width(root, *, min_width=LABEL_COL_MIN_W, max_width=None):
    """统一 root 下所有表单栅格的标签列宽，并让标签右对齐。

    宽度取「可见标签实测宽度」的最大值（下限 ``min_width``）——
    **不是**按控件列剩余空间自适应，因为那正是漂移的根因。

    随构型切换显隐的动态标签，需要在切换后重新调用本函数。

    返回生效的标签列宽。
    """
    grids = list(_iter_form_grids(root))
    if not grids:
        return min_width

    target = min_width
    for _grid, rows in grids:
        for width in _visible_label_widths(rows):
            target = max(target, width)
    if max_width:
        target = min(target, max_width)

    for grid, rows in grids:
        grid.setColumnMinimumWidth(0, target)
        for cols in rows.values():
            label = cols.get(0)
            if not isinstance(label, QLabel):
                continue
            # 隐藏标签（随构型切换显隐）不设固定宽——它已从布局中移除，
            # 残留的固定宽会在下次切换回来时造成列宽失真。
            if label.isHidden():
                continue
            label.setFixedWidth(target)
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return target


def lock_form_grid(grid, *, label_width=None, spacing=GAP):
    """把既有 ``QGridLayout`` 原地锁成「固定标签列 + 统一间距」。

    适用于不想重排结构的页面（如 ``calc_ui`` 的 6 个子计算器）：
    建完 grid 调一次即可消除标签列拉伸漂移。

    ``label_width`` 为 ``None`` 时只统一间距与列下限，宽度交由
    :func:`sync_form_label_width` 在整页层面统一。
    """
    grid.setHorizontalSpacing(spacing)
    grid.setVerticalSpacing(spacing)
    if label_width:
        grid.setColumnMinimumWidth(0, int(label_width))
    return grid


def apply_control_width(widget, *, min_width=CTRL_MIN_W, max_width=CTRL_MAX_W):
    """统一输入控件的宽度区间。"""
    widget.setMinimumWidth(int(min_width))
    widget.setMaximumWidth(int(max_width))
    return widget


def compact_combo(combo, *, min_chars=8):
    """让下拉框的**最小**宽度只按 ``min_chars`` 个字符算，而不是最长选项。

    默认 ``minimumSizeHint`` 会把最长选项（实测 ``camera_panchro`` 需要
    146px）当作下限，于是多控件同排时把整行撑爆、兄弟控件互相重叠。
    改为 ``AdjustToMinimumContentsLengthWithIcon`` 后，下拉框可以被压到
    ~110px，长选项靠 ``ElideRight`` 省略 + tooltip 看全文。
    """
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(int(min_chars))
    return combo


def limit_input_widths(root, *, max_width=CTRL_MAX_W, min_width=None):
    """限制页面内输入控件宽度；显式标记为路径的输入框保持原宽度策略。

    ``min_width`` 给定时同时把下限压到该值——很多输入控件的
    ``minimumSizeHint`` 会被后缀/长内容撑到 278px，多控件同排时把整栏
    撑出横向滚动条；显式设下限后布局才能压缩（这是"控件宽度收敛"的
    另一半，只设上限不管用）。
    """
    for widget_type in (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox):
        for widget in root.findChildren(widget_type):
            if isinstance(widget, QLineEdit) and widget.property('pathInput'):
                continue
            widget.setMaximumWidth(min(widget.maximumWidth(), int(max_width)))
            if min_width:
                widget.setMinimumWidth(int(min_width))
    return root


def toggle_grid_row(grid, row, visible, *, cells=None):
    """显隐一个表单行，并把它**移出/移回**布局。

    为什么不能只用 ``hide()``
    ----------------------
    ``QLayout`` 会给**所有** item 分配几何，包括被 ``hide()`` 的 widget——
    实测隐藏标签仍占 640px 宽，会把标签列撑开并让控件左缘漂移。
    正确做法是 ``removeWidget()`` 移出布局，显示时再 ``addWidget()`` 移回。

    ``cells`` 为 ``[(widget, column), ...]``，显式给出该行各控件所在列，
    避免 removeWidget 后无法反查列号。传 ``None`` 时按第 0 列标签 + 其余
    控件顺序推断。
    """
    if cells is None:
        cells = []
        for index in range(grid.count()):
            item = grid.itemAt(index)
            if item is None:
                continue
            widget = item.widget()
            if widget is None:
                continue
            r, col, _rs, _cs = grid.getItemPosition(index)
            if r == row:
                cells.append((widget, col))
        cells.sort(key=lambda pair: pair[1])

    if not visible:
        for widget, _col in cells:
            grid.removeWidget(widget)
            widget.hide()
    else:
        for widget, col in cells:
            widget.show()
            grid.addWidget(widget, row, col)
    return grid


def align_labels(root, *, exclude_object_names=()):
    """把 root 下所有 QLabel 改为右对齐 + 垂直居中（批量收敛对齐基线）。

    ``exclude_object_names`` 列出需要跳过的 objectName
    （标题类标签不该右对齐）。
    """
    excluded = set(exclude_object_names) | {
        'pageTitle', 'pageSubtitle', 'sectionTitle', 'badge', 'emptyTitle',
        'emptyHint', 'resultValue', 'resultUnit', 'resultNote', 'kpiLabel',
        'kpiValue', 'kpiUnit', 'kpiHint', 'paramKey', 'paramVal', 'paramGroup',
        'textMuted', 'textHint', 'textStrong', 'textTone', 'textBody',
        'formulaLabel', 'toolCardName', 'toolCardDesc', 'workspaceTitle',
        'statusBadge', 'navGlyph', 'hintText', 'errorText', 'errorPageTitle',
        'monoValue',
    }
    for label in root.findChildren(QLabel):
        if label.objectName() in excluded:
            continue
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return root


# ---------------------------------------------------------------------------
# 表格
# ---------------------------------------------------------------------------

def set_table_height(table, visible_rows=TABLE_VISIBLE_ROWS, min_rows=2):
    """按可见行数限制表格高度 → 超出走**表格自身**滚动条。

    ``QTableView`` 的表头不属于 viewport，故页面滚动时表头常驻。
    """
    header = table.horizontalHeader()
    head = header.height() or HEADER_H
    table.setMinimumHeight(head + min_rows * ROW_H)
    table.setMaximumHeight(head + visible_rows * ROW_H)
    return table


def fit_table_rows(table, rows=None, *, pad=None, min_height=None):
    """按**实测**表头高/行高把表格锁死到恰好显示 ``rows`` 行。

    为什么不能按令牌算
    ------------------
    实测表头约 30px、行高约 26~28px，但 QSS 的 item padding 与 DPI 取整会让
    两者都比令牌大 1~2px。写死 ``setMaximumHeight(140)`` 时第 4 行被裁掉
    （实测需 146px），这类"差 2px"的缺陷靠估算永远修不准。

    实现要点：
    1. 先把 ``verticalHeader().defaultSectionSize`` 统一到 ``ROW_H``；
    2. 高度 = 表头实测 + rows × 行高实测 + ``2 × frameWidth`` + ``pad``；
    3. 同时设 min/max，避免父布局把它拉长或压扁；
    4. 首次显示时表头高度可能为 0，用 ``QTimer.singleShot(0, ...)`` 重算一次。
    """
    pad = SIZES_PX.get('tableFitPad', 4) if pad is None else pad
    vertical = table.verticalHeader()
    vertical.setDefaultSectionSize(int(ROW_H))
    count = table.rowCount() if rows is None else int(rows)

    def _apply():
        try:
            head = table.horizontalHeader().height() or HEADER_H
            row_h = vertical.defaultSectionSize() or ROW_H
            height = head + max(0, count) * row_h + 2 * table.frameWidth() + pad
            if min_height:
                height = max(height, int(min_height))
            table.setMinimumHeight(height)
            table.setMaximumHeight(height)
        except RuntimeError:
            pass  # 控件已析构

    _apply()
    if table.horizontalHeader().height() <= 0:
        QTimer.singleShot(0, _apply)
    return table


def ensure_table_rows(table, rows=2, *, pad=None):
    """保证表格至少能看到 ``rows`` 行；高度本身仍可由布局弹性伸缩。

    与 :func:`fit_table_rows`（锁死到恰好 N 行）互补：坐标表/指标表这类
    需要随窗口长大的表格只设**下限**，否则 640 高窗口里会被压到 64px，
    连表头 + 2 行都显示不下（审计 A07）。
    """
    pad = SIZES_PX.get('tableFitPad', 4) if pad is None else pad
    header = table.horizontalHeader()
    vertical = table.verticalHeader()
    vertical.setDefaultSectionSize(int(ROW_H))

    def _apply():
        try:
            head = header.height() or HEADER_H
            row_h = vertical.defaultSectionSize() or ROW_H
            table.setMinimumHeight(
                head + max(1, int(rows)) * row_h + 2 * table.frameWidth() + pad
            )
        except RuntimeError:
            pass

    _apply()
    if header.height() <= 0:
        QTimer.singleShot(0, _apply)
    return table


def bounded_scroll(content, *, min_width=None, max_width=None,
                   horizontal_policy=Qt.ScrollBarAsNeeded):
    """把一栏内容包进**有界滚动**容器（``boundedPane``）。

    页面根禁止整页滚动（《v2》§1.3），但配置栏在 640 高窗口下无论如何都会
    超出：折叠收敛之后仍溢出时，允许这一栏自己滚。审计靠
    ``boundedPane`` 属性把它与"整页滚动"区分开。
    """
    scroll = QScrollArea()
    scroll.setObjectName('boundedPane')
    scroll.setProperty('boundedPane', True)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.NoFrame)
    scroll.setHorizontalScrollBarPolicy(horizontal_policy)
    scroll.setContentsMargins(0, 0, 0, 0)
    if min_width:
        scroll.setMinimumWidth(int(min_width))
    if max_width:
        scroll.setMaximumWidth(int(max_width))
    scroll.setWidget(content)
    return scroll


# ---------------------------------------------------------------------------
# 流式布局（按钮/标签按自身宽度换行，绝不均分整行）
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 复合展示件（布局角色，不承载业务逻辑）
# ---------------------------------------------------------------------------

class KeyValueLabel(QWidget):
    """键值状态行：整串 '键: 值' 拆为右对齐键列 + 左对齐值列的结构化展示。

    对外保持 QLabel 的最小读写面（text() / setText() / setToolTip()），
    既有面板与测试按整串读写不受影响；渲染时才在第一个 ': ' 处拆分。
    键列固定 LABEL_COL_MIN_W 宽、右对齐，与同栅格表单标签列共用右基线；
    键用 fs12 辅助灰，值保持全局 fs13 正文色。
    """

    def __init__(self, text='', parent=None, *, key_width=LABEL_COL_MIN_W):
        super().__init__(parent)
        self._text = ''
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACING_PX['sp3'])
        self._key = QLabel(self)
        self._key.setFixedWidth(int(key_width))
        self._key.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._key.setWordWrap(False)
        self._key.setFont(make_font('fs12'))
        self._key.setObjectName('textMuted')
        self._value = QLabel(self)
        self._value.setWordWrap(False)
        self._value.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        row.addWidget(self._key, 0)
        row.addWidget(self._value, 1)
        self.setText(text)

    def text(self):
        '返回原始整串（与 QLabel.text() 同义，供测试与导出读取）。'
        return self._text

    def setText(self, text):
        self._text = str(text)
        if ': ' in self._text:
            key, value = self._text.split(': ', 1)
        else:
            key, value = '', self._text
        self._key.setText(key)
        self._value.setText(value)

    def setToolTip(self, tip):
        '提示同时挂到整行与两列，避免子标签吃掉悬停提示。'
        super().setToolTip(tip)
        self._key.setToolTip(tip)
        self._value.setToolTip(tip)


class LabeledProgressBar(QWidget):
    """进度条 + 外置百分比标签（QSS 无法把文字画到条槽之外）。

    100% 时文字压在蓝块上对比度不足，故文字移出条外。对外保持
    setRange / setValue / setVisible；setFormat 保留为兼容空操作。
    条本体宽度单独用 setBarFixedWidth 指定，
    总宽 = 条宽 + 间距 + 标签 40px。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bar = QProgressBar(self)
        self._bar.setTextVisible(False)
        self._label = QLabel('0%', self)
        self._label.setObjectName('progressPercent')
        self._label.setFixedWidth(40)
        self._label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACING_PX['sp3'])
        row.addWidget(self._bar, 1)
        row.addWidget(self._label, 0)
        self._bar.valueChanged.connect(self._sync_label)

    @property
    def bar(self):
        return self._bar

    def _sync_label(self, value):
        self._label.setText('%d%%' % max(int(value), 0))

    def setRange(self, lo, hi):
        self._bar.setRange(int(lo), int(hi))

    def setValue(self, value):
        self._bar.setValue(int(value))

    def setFormat(self, fmt):
        '兼容旧 QProgressBar.setFormat；百分比恒由外置标签承担。'

    def setBarFixedWidth(self, width):
        self._bar.setFixedWidth(int(width))

class FlowLayout(QLayout):
    """按控件自身 ``sizeHint`` 从左到右排列，放不下自动换行。

    ``wrap_buttons`` 的固定列网格会把 9 个按钮均分成 5 列（每个 ~180px，
    文字间留白巨大）；流式布局保持按钮自身宽度，行尾留白而不是把按钮拉宽。
    """

    def __init__(self, parent=None, margin=0, h_spacing=None, v_spacing=None):
        super().__init__(parent)
        self._items = []
        self._h_space = SPACING_PX['sp4'] if h_spacing is None else int(h_spacing)
        self._v_space = SPACING_PX['sp2'] if v_spacing is None else int(v_spacing)
        self.setContentsMargins(margin, margin, margin, margin)

    # -- QLayout 接口 ---------------------------------------------------
    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def _visible_items(self):
        items = []
        for item in self._items:
            if self._is_collapsed(item.widget()):
                continue
            items.append(item)
        return items

    @staticmethod
    def _is_collapsed(widget):
        """只跳过**显式收起**的控件。

        注意：``QWidget.isHidden()`` 在控件尚未 show 过时也是 True。若直接
        用它，页面首次布局会把所有子控件当隐藏项、把最小宽算成 0，反而
        让布局在显示瞬间跳一次。因此只有"窗口已经显示、控件仍隐藏"才算
        用户收起的项。
        """
        if widget is None or not widget.isHidden():
            return False
        try:
            return widget.window().isVisible()
        except RuntimeError:
            return True

    def minimumSize(self):
        size = QSize()
        for item in self._visible_items():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    def addWidget(self, widget):
        super().addWidget(widget)
        return widget

    # -- 内部 -----------------------------------------------------------
    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(),
                                  -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0
        right = effective.right()
        for item in self._visible_items():
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > right and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_space
                next_x = x + hint.width() + self._h_space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y),
                                       QSize(hint.width(), hint.height())))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()


def flow_row(widgets, *, h_spacing=None, v_spacing=None, margin=0):
    """把一组控件放进 :class:`FlowLayout`（外层 QWidget 可直接 addWidget）。"""
    container = QWidget()
    layout = FlowLayout(container, margin=margin,
                        h_spacing=h_spacing, v_spacing=v_spacing)
    for widget in widgets:
        layout.addWidget(widget)
    return container


def fit_columns_to_content(table, *, extra=16, min_section=56, content_floor=None):
    """按内容定宽 + 末列 stretch（**废除整表 Stretch**）。

    规则（实测：6 列表在 622px 容器内 → ``[67,135,118,84,101,115]``，
    总宽 620 ≤ 容器 622，全表头无截断；对比整表 Stretch →
    ``[104,104,103,103,103,103]``，「平移σ(mm)」被截断）：

    1. 每列宽 = ``max(min_section, 表头文字实测宽 + extra)``；
    2. ``content_floor`` 给定时再取 ``max(表头宽+extra, content_floor)``；
    3. ``setStretchLastSection(True)``：末列吸收剩余宽度。

    ``extra=16`` 对应 QSS ``QTableWidget::item{padding:0 8px}``。
    """
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Interactive)
    header.setMinimumSectionSize(int(min_section))
    metrics = table.fontMetrics()
    for col in range(table.columnCount()):
        item = table.horizontalHeaderItem(col)
        text = item.text() if item is not None else ''
        width = metrics.horizontalAdvance(text) + extra
        if content_floor:
            width = max(width, content_floor)
        table.setColumnWidth(col, max(int(min_section), width))
    header.setStretchLastSection(True)
    return table


def make_table(rows=0, cols=0, headers=None, *, parent=None,
               numeric_from=1, numeric_width=COL_NUM_W, text_width=COL_TEXT_W,
               visible_rows=TABLE_VISIBLE_ROWS):
    """统一构造 QTableWidget：固定表头高 / 行高 / 省略 / 按内容定宽。

    列宽策略（**禁止整表 Stretch**：会把长表头挤成竖排）：

    * ``0..numeric_from-1`` 列为文字列 → ``text_width``；
    * 其后为数值列 → ``numeric_width``；
    * 全部 ``Interactive``（用户可拖），``minimumSectionSize`` = 56；
    * ``stretch_last`` → 最后一列吸收剩余宽度。
    """
    table = QTableWidget(rows, cols, parent)
    if headers:
        table.setHorizontalHeaderLabels([str(h) for h in headers])
    table.setWordWrap(False)
    table.setTextElideMode(Qt.ElideRight)
    table.setAlternatingRowColors(True)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

    vertical = table.verticalHeader()
    vertical.setSectionResizeMode(QHeaderView.Fixed)
    vertical.setDefaultSectionSize(ROW_H)
    table.horizontalHeader().setFixedHeight(HEADER_H)

    for col in range(table.columnCount()):
        table.setColumnWidth(
            col, text_width if col < numeric_from else numeric_width
        )
    fit_columns_to_content(table)
    set_table_height(table, visible_rows)
    return table


#: matplotlib NavigationToolbar 动作文 → 中文 tooltip（纯图标认知成本高）。
NAV_TOOLBAR_TIPS = {
    'Home': '重置视图', 'Back': '后退', 'Forward': '前进',
    'Pan': '平移拖动', 'Zoom': '框选缩放',
    'Customize': '图表设置（标题、坐标轴、网格、图例、曲线）',
    'Subplots': '子图边距设置', 'Save': '保存图片',
    '绘图工具': '添加容限带、参考线与数据标记',
}


def label_nav_toolbar(toolbar):
    """给导航工具栏图标补中文 tooltip，并隐藏右上角 (x,y) 小字坐标显示
    （坐标改为画布内跟随鼠标提示，见可视化面板）。"""
    for action in toolbar.actions():
        tip = NAV_TOOLBAR_TIPS.get(action.text())
        if tip:
            action.setToolTip(tip)
    loc_label = getattr(toolbar, 'locLabel', None)
    if loc_label is not None:
        loc_label.hide()
    return toolbar


def set_elided_text(label, text):
    """长文本中段省略 + tooltip 显示全文（顶栏文件名等）。"""
    full = str(text)
    label.setToolTip(full)
    avail = max(60, label.width() - 8)
    label.setText(label.fontMetrics().elidedText(full, Qt.ElideMiddle, avail))
    return label


def hug_list_height(list_widget, *, empty_h=72, min_h=72):
    """空列表收成 ``empty_h`` 高，有行时恢复弹性。

    ``QListWidget`` 默认垂直 Expanding，空态会吃掉组内全部多余高度，
    呈现为一大块空白框。本函数按模型增删自动切换上限，构建时调用一次即可。
    """
    def _sync(*_args):
        try:
            list_widget.setMaximumHeight(16777215 if list_widget.count() else int(empty_h))
        except RuntimeError:
            pass  # 析构阶段模型信号触发，控件已销毁
    model = list_widget.model()
    model.rowsInserted.connect(_sync)
    model.rowsRemoved.connect(_sync)
    model.modelReset.connect(_sync)
    list_widget.setMinimumHeight(int(min_h))
    _sync()
    return list_widget


def fill_tooltip(table, text_of=None):
    """给所有单元格补 tooltip。

    Qt **不会**为被省略的文本自动生成 tooltip（全工程原 0 处设置），
    数据填充后必须调用。``QToolTip`` 走 ``setData(ToolTipRole)``，会触发
    ``itemChanged``——必须屏蔽信号，否则编辑型表格在循环中途重入业务槽
    （实测 array_designer 因此踩堆），这是本函数的硬约束。
    """
    text_of = text_of or (lambda item: item.text())
    table.blockSignals(True)
    try:
        for row in range(table.rowCount()):
            for col in range(table.columnCount()):
                item = table.item(row, col)
                if item is not None:
                    item.setToolTip(text_of(item))
    finally:
        table.blockSignals(False)
    return table


# ---------------------------------------------------------------------------
# 响应式 splitter
# ---------------------------------------------------------------------------

def split_panes(splitter, *, weights, mins):
    """按当前可用宽度重算 splitter 各栏宽度（响应式唯一入口）。

    算法
    ----
    1. ``avail = splitter.width() - handleWidth * (n-1)``；
    2. 先给每栏留出 ``mins``，余量按 ``weights`` 分配；
    3. 余量为负（窗口过窄）→ 按 ``mins`` 比例压缩，下限 1px；
    4. 取整误差补给最后一栏。

    必须在控件显示后调用（懒加载页用 ``QTimer.singleShot(0, ...)``）。
    """
    count = splitter.count()
    if count == 0 or len(weights) != count or len(mins) != count:
        return []
    avail = max(1, splitter.width() - splitter.handleWidth() * (count - 1))
    base = list(mins)
    spare = avail - sum(base)
    if spare > 0:
        weight_sum = float(sum(weights)) or 1.0
        sizes = [
            b + int(round(spare * (w / weight_sum)))
            for b, w in zip(base, weights)
        ]
    else:
        min_sum = float(sum(mins)) or 1.0
        sizes = [max(1, int(avail * (m / min_sum))) for m in mins]
    diff = avail - sum(sizes)
    if diff:
        sizes[-1] = max(1, sizes[-1] + diff)
    splitter.setSizes(sizes)
    return sizes


class ResponsiveSplitMixin:
    """面板侧接线：子类实现 ``_responsive_splits()`` 返回
    ``[(splitter, kwargs)]``。"""

    def _responsive_splits(self):
        return []

    def _schedule_responsive_split(self):
        QTimer.singleShot(0, self._apply_responsive_split)

    def _apply_responsive_split(self):
        for splitter, kwargs in self._responsive_splits():
            split_panes(splitter, **kwargs)


# ---------------------------------------------------------------------------
# 工具栏按钮换行（窄屏防压扁）
# ---------------------------------------------------------------------------

def wrap_buttons(buttons, columns, *, spacing_h=None, spacing_v=None,
                 min_width=BTN_MIN_W):
    """把一排按钮放进**固定列数**的网格，窄屏换行而非压扁。

    坐标账本 11 个按钮同排时实测被压到 3~4px 宽（文字完全不可见），
    改为 6 列 × 2 行即可完整显示。**不改文案、不改图标、不删功能。**
    """
    from PyQt5.QtWidgets import QGridLayout

    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(
        SPACING_PX['sp4'] if spacing_h is None else spacing_h
    )
    grid.setVerticalSpacing(
        SPACING_PX['sp2'] if spacing_v is None else spacing_v
    )
    for index, button in enumerate(buttons):
        button.setMinimumWidth(int(min_width))
        grid.addWidget(button, index // columns, index % columns)
    return grid


# ---------------------------------------------------------------------------
# matplotlib 导航栏尺寸收敛（只改尺寸，不改图标）
# ---------------------------------------------------------------------------

def compact_nav_toolbar(toolbar, icon_px=24):
    """把 matplotlib NavigationToolbar 压到与 32px 按钮同一尺度。

    matplotlib 默认导航图标 40px+，与本项目 32px 按钮不在同一尺度。
    这里只改**尺寸**；图标内容由 :func:`make_chart_toolbar` 统一替换。
    24px 而非 16px：保证可点区域不小于 24px。
    """
    toolbar.setIconSize(QSize(icon_px, icon_px))
    for button in toolbar.findChildren(QToolButton):
        button.setIconSize(QSize(icon_px, icon_px))
        button.setFixedSize(icon_px + 4, icon_px + 4)
    toolbar.setFixedHeight(icon_px + 8)
    return toolbar


#: NavigationToolbar 动作文 → 本项目线性图标名（统一图标语言）。
NAV_TOOLBAR_ICONS = {
    'Home': 'home', 'Back': 'back', 'Forward': 'forward',
    'Pan': 'pan', 'Zoom': 'zoom', 'Customize': 'config',
    'Subplots': 'config', 'Save': 'save', '绘图工具': 'marker',
}


def make_chart_toolbar(canvas, parent, icon_px=24):
    """统一的图表导航工具栏：尺寸收敛 + 中文 tooltip + 单色线性图标。

    matplotlib 自带黑色 PNG 图标与本项目线性图标语言冲突（视觉层统一
    2026-11-28 用户拍板），按动作名换成 :mod:`radar_tool.ui_theme` 的
    线性图标；功能与动作集不改。
    """
    from .chart_interaction import (
        chart_navigation_toolbar_class,
        install_hover_inspector,
    )
    install_hover_inspector(canvas)
    toolbar = chart_navigation_toolbar_class()(canvas, parent)
    toolbar.setObjectName('chartToolbar')
    compact_nav_toolbar(toolbar, icon_px)
    label_nav_toolbar(toolbar)
    for action in toolbar.actions():
        name = NAV_TOOLBAR_ICONS.get(action.text())
        if name:
            action.setIcon(make_line_icon(name, TOKENS['n600'], icon_px))
    return toolbar
