"""UI 几何审计：把「布局坏了」变成可复现、可计数、可门禁的检查。

设计约束
--------
1. **只读**：不修改任何控件属性、尺寸或布局；只读取几何与 sizeHint。
2. **零误报优先**：宁可漏报，不可把 2px 取整误差报成缺陷——上一轮布局
   反复修不好，很大一部分原因是验收口径本身不可信。
3. **可分级**：``error`` 阻断合并；``warn`` 记录但不阻断，便于渐进迁移。

规则编号与《UI布局重置方案-v2》§8.2 对齐。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from typing import Iterable

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSplitter,
    QSplitterHandle,
    QTabBar,
    QTableView,
    QTableWidget,
    QToolButton,
    QWidget,
)

#: 交互控件最小宽度允许的取整误差（px）。
MIN_WIDTH_TOLERANCE = 2
#: 几何越界/重叠允许的误差（px）。
GEOMETRY_TOLERANCE = 2
#: 标签裁切缺口达到该值才判违规（px）。
LABEL_CLIP_TOLERANCE = 2
#: 小表格（行数不超过该值）应完整显示，不应出现滚动条。
SMALL_TABLE_ROWS = 6

_INTERNAL_CLASSES = {
    "QComboBoxPrivateContainer",
    "QComboBoxListView",
    "QTipLabel",
    "QMenu",
    "QScrollBar",
    "QSplitterHandle",
    "QSlider",
}

_INTERACTIVE = (QComboBox, QLineEdit, QAbstractSpinBox, QPushButton, QToolButton)


@dataclass
class Violation:
    code: str
    level: str
    page: str
    size: str
    widget: str
    detail: str
    rect: tuple = ()
    hint: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PageReport:
    page: str
    size: str
    violations: list = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for v in self.violations if v.level == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for v in self.violations if v.level == "warn")

    def to_dict(self) -> dict:
        return {
            "page": self.page,
            "size": self.size,
            "errors": self.errors,
            "warnings": self.warnings,
            "violations": [v.to_dict() for v in self.violations],
        }


# ---------------------------------------------------------------------------
# 基础判定
# ---------------------------------------------------------------------------

def _cls(widget: QWidget) -> str:
    try:
        return widget.metaObject().className()
    except RuntimeError:
        return ""


def _desc(widget: QWidget) -> str:
    name = widget.objectName()
    text = ""
    try:
        if isinstance(widget, (QLabel, QPushButton, QToolButton)):
            text = (widget.text() or "").strip().replace("\n", " ")[:40]
        elif isinstance(widget, QComboBox):
            text = (widget.currentText() or "").strip().replace("\n", " ")[:30]
        elif isinstance(widget, QLineEdit):
            text = (widget.text() or widget.placeholderText() or "").strip()[:30]
        elif isinstance(widget, QScrollArea):
            inner = widget.widget()
            text = f"inner={_cls(inner)}" if inner is not None else ""
    except RuntimeError:
        text = ""
    label = f"{_cls(widget)}#{name}" if name else _cls(widget)
    return f"{label} {text!r}" if text else label


def _is_visible(widget: QWidget) -> bool:
    try:
        return widget.isVisible() and not widget.isHidden()
    except RuntimeError:
        return False


def _is_internal(widget: QWidget) -> bool:
    """弹出层、滚动条、组合框内部控件等，不参与页面几何判定。"""
    if _cls(widget) in _INTERNAL_CLASSES:
        return True
    parent = widget.parentWidget()
    if isinstance(parent, QTabBar):
        # QTabBar 自带的左右滚动按钮：不是业务控件
        return True
    while parent is not None:
        if _cls(parent) in {
            "QComboBox",
            "QAbstractSpinBox",
            "QSpinBox",
            "QDoubleSpinBox",
            "QMenu",
            "QToolTip",
            "QScrollBar",
            "QSlider",
        }:
            return True
        parent = parent.parentWidget()
    return False


def _inside_viewport(widget: QWidget) -> bool:
    """滚动视口内的子控件允许超出可视区域（滚动语义）。"""
    parent = widget.parentWidget()
    if parent is None:
        return False
    # widget 自身就是 viewport
    if isinstance(parent, QAbstractScrollArea) and parent.viewport() is widget:
        return True
    # widget 是 viewport 的直接子控件
    grand = parent.parentWidget()
    if isinstance(grand, QAbstractScrollArea) and grand.viewport() is parent:
        return True
    return False


def _is_size_capped(widget: QWidget) -> bool:
    """开发者显式锁死/限死宽度的控件，视为有意的紧凑设计。

    典型：导航折叠按钮 28×28、matplotlib 导航按钮 28×28、
    ``_CompactDoubleSpinBox`` / 紧凑下拉的 ``setMaximumWidth``。

    另有“显式声明可压缩”的一类：``setMinimumWidth(96)`` 小于
    ``minimumSizeHint``（例如带 6 位小数 + 单位后缀的 ``QDoubleSpinBox``
    天然要 278px）。这类控件的宽度由开发者主动压过，属于设计决策而不是
    布局挤压——只要实际宽度仍 ≥ 显式下限就不报。真正的挤压（宽度 < 显式
    下限，或根本没设下限）仍会被 A03 抓住。
    """
    try:
        min_w = widget.minimumWidth()
        max_w = widget.maximumWidth()
        hint_w = widget.minimumSizeHint().width()
        if min_w < 16777215 and min_w == max_w:
            return True
        if max_w < 16777215 and widget.width() >= max_w - 1:
            return True
        if 0 < min_w < hint_w and widget.width() >= min_w - 1:
            return True
    except RuntimeError:
        return False
    return False


def _walk(page: QWidget) -> Iterable[QWidget]:
    yield page
    for child in page.findChildren(QWidget):
        yield child


def _page_scroll_areas(page: QWidget) -> list:
    return [w for w in page.findChildren(QScrollArea)]


# ---------------------------------------------------------------------------
# 规则
# ---------------------------------------------------------------------------

def _check_page_scroll(page, report, size):
    for scroll in _page_scroll_areas(page):
        if not _is_visible(scroll):
            continue
        bar = scroll.verticalScrollBar()
        if bar is None or not bar.isVisible() or bar.maximum() <= bar.minimum():
            continue
        if scroll.parentWidget() is page:
            if scroll.property("pageScrollAllowed") is True:
                continue
            report.violations.append(Violation(
                "A01", "error", report.page, size, _desc(scroll),
                f"页面根出现纵向滚动条（max={bar.maximum()}），违反“整页不滚动”约束",
                _rect(scroll),
            ))
        elif scroll.property("boundedPane") is not True:
            report.violations.append(Violation(
                "A11", "warn", report.page, size, _desc(scroll),
                f"配置栏出现纵向滚动条（max={bar.maximum()}），折叠收敛未完成",
                _rect(scroll),
            ))


def _check_hscroll(page, report, size):
    for area in page.findChildren(QAbstractScrollArea):
        if not _is_visible(area) or _is_internal(area):
            continue
        bar = area.horizontalScrollBar()
        if bar is None:
            continue
        # 关闭横向滚动条的容器会把超宽内容**静默裁掉**（没有滚动条可查）。
        # 这类缺陷比出现滚动条更隐蔽，单独按 error 报。
        if area.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff:
            inner = area.widget() if isinstance(area, QScrollArea) else None
            if inner is not None:
                need = inner.minimumSizeHint().width()
                have = area.viewport().width()
                if need > have + GEOMETRY_TOLERANCE:
                    report.violations.append(Violation(
                        "A02", "error", report.page, size, _desc(area),
                        f"横向滚动条被关闭，内容 {need}px > 视口 {have}px，右侧被裁掉",
                        _rect(area),
                    ))
            continue
        if not bar.isVisible() or bar.maximum() <= bar.minimum():
            continue
        if isinstance(area, QAbstractItemView):
            # 表格/列表的横向滚动单独按 warn 记录，避免 baseline 过于嘈杂
            report.violations.append(Violation(
                "A02", "warn", report.page, size, _desc(area),
                f"表格/列表出现横向滚动条（max={bar.maximum()}），列宽未收敛",
                _rect(area),
            ))
            continue
        inner = area.widget() if isinstance(area, QScrollArea) else None
        extra = ""
        if inner is not None:
            extra = (f"；内容最小宽 {inner.minimumSizeHint().width()}px，"
                     f"视口宽 {area.viewport().width()}px")
        report.violations.append(Violation(
            "A02", "error", report.page, size, _desc(area),
            f"容器出现横向滚动条（max={bar.maximum()}）{extra}",
            _rect(area),
        ))


def _check_min_width(page, report, size):
    for widget in page.findChildren(QWidget):
        if not isinstance(widget, _INTERACTIVE):
            continue
        if not _is_visible(widget) or _is_internal(widget):
            continue
        if _is_size_capped(widget):
            continue
        try:
            hint = widget.minimumSizeHint().width()
            width = widget.width()
        except RuntimeError:
            continue
        if hint <= 0 or width <= 0:
            continue
        if width + MIN_WIDTH_TOLERANCE < hint:
            try:
                explicit = (f"minWidth={widget.minimumWidth()} "
                            f"maxWidth={widget.maximumWidth()}")
            except RuntimeError:
                explicit = ""
            report.violations.append(Violation(
                "A03", "error", report.page, size, _desc(widget),
                f"控件被压缩：宽 {width}px < 最小 {hint}px",
                _rect(widget), f"minimumSizeHint={hint} {explicit}".strip(),
            ))


def _check_tabbar(page, report, size):
    for bar in page.findChildren(QTabBar):
        if not _is_visible(bar) or bar.count() <= 1:
            continue
        try:
            need = bar.sizeHint().width()
        except RuntimeError:
            continue
        if need > bar.width() + GEOMETRY_TOLERANCE:
            report.violations.append(Violation(
                "A04", "error", report.page, size, _desc(bar),
                f"页签超宽：{bar.count()} 项需 {need}px，实际 {bar.width()}px",
                _rect(bar),
            ))


def _check_overlap(page, report, size):
    for parent in _walk(page):
        if not _is_visible(parent) or _is_internal(parent):
            continue
        if isinstance(parent, (QAbstractScrollArea, QMenu)):
            continue
        children = [
            c for c in parent.children()
            if isinstance(c, QWidget)
            and _is_visible(c)
            and not _is_internal(c)
            and not isinstance(c, QSplitterHandle)
        ]
        if len(children) < 2:
            continue
        for i in range(len(children)):
            for j in range(i + 1, len(children)):
                a, b = children[i], children[j]
                inter = a.geometry().intersected(b.geometry())
                if inter.width() > GEOMETRY_TOLERANCE and inter.height() > GEOMETRY_TOLERANCE:
                    report.violations.append(Violation(
                        "A05", "error", report.page, size, f"{_desc(a)} ↔ {_desc(b)}",
                        f"兄弟控件重叠 {inter.width()}×{inter.height()}px",
                        (inter.x(), inter.y(), inter.width(), inter.height()),
                    ))


def _check_out_of_bounds(page, report, size):
    for widget in page.findChildren(QWidget):
        if not _is_visible(widget) or _is_internal(widget) or isinstance(widget, QSplitterHandle):
            continue
        parent = widget.parentWidget()
        if parent is None or isinstance(parent, (QAbstractScrollArea, QMenu)):
            continue
        if _inside_viewport(widget) or isinstance(parent, QSplitter):
            continue
        try:
            rect = parent.contentsRect()
            geo = widget.geometry()
        except RuntimeError:
            continue
        if (geo.x() < rect.x() - GEOMETRY_TOLERANCE
                or geo.y() < rect.y() - GEOMETRY_TOLERANCE
                or geo.right() > rect.right() + GEOMETRY_TOLERANCE
                or geo.bottom() > rect.bottom() + GEOMETRY_TOLERANCE):
            report.violations.append(Violation(
                "A06", "error", report.page, size, _desc(widget),
                f"超出父容器：{geo.getRect()} > {rect.getRect()}",
                (geo.x(), geo.y(), geo.width(), geo.height()),
            ))


def _check_tables(page, report, size):
    for table in page.findChildren((QTableWidget, QTableView)):
        if not _is_visible(table) or _is_internal(table):
            continue
        try:
            rows = table.rowCount()
            if rows <= 0:
                continue
            header_h = table.horizontalHeader().height()
            row_h = table.verticalHeader().defaultSectionSize() or table.rowHeight(0)
            frame = 2 * table.frameWidth()
            need = header_h + rows * row_h + frame
            bar = table.verticalScrollBar()
            scrollable = bar.maximum() > bar.minimum()
        except RuntimeError:
            continue
        if rows <= SMALL_TABLE_ROWS and scrollable:
            report.violations.append(Violation(
                "A07", "warn", report.page, size, _desc(table),
                f"小表格 {rows} 行需 {need}px，实际 {table.height()}px，出现滚动条",
                _rect(table),
            ))
        min_visible = header_h + min(rows, 2) * row_h + frame
        if table.height() + GEOMETRY_TOLERANCE < min_visible:
            report.violations.append(Violation(
                "A07", "error", report.page, size, _desc(table),
                f"表格高度 {table.height()}px 连 2 行都显示不下（需 {min_visible}px）",
                _rect(table),
            ))


def _check_splitters(page, report, size):
    for splitter in page.findChildren(QSplitter):
        if not _is_visible(splitter) or _is_internal(splitter):
            continue
        try:
            sizes = splitter.sizes()
        except RuntimeError:
            continue
        for index, pane_size in enumerate(sizes):
            pane = splitter.widget(index)
            if pane is None or not _is_visible(pane):
                continue
            min_w = pane.minimumWidth()
            if min_w > 0 and pane_size < min_w - GEOMETRY_TOLERANCE:
                report.violations.append(Violation(
                    "A08", "error", report.page, size, _desc(pane),
                    f"分栏被压到 {pane_size}px < minimumWidth {min_w}px",
                    _rect(pane),
                ))


def _check_duplicate_title(page, report, size):
    for label in page.findChildren(QLabel):
        try:
            if label.objectName() != "pageTitle" or not _is_visible(label):
                continue
        except RuntimeError:
            continue
        report.violations.append(Violation(
            "A09", "warn", report.page, size, _desc(label),
            "面板内出现页面标题，与工作区栏标题重复",
            _rect(label),
        ))


def _check_duplicate_status(page, report, size):
    for label in page.findChildren(QLabel):
        try:
            if label.objectName() not in {"status_label", "statusLabel"}:
                continue
            if not _is_visible(label) or label.property("inlineStatus") is True:
                continue
        except RuntimeError:
            continue
        report.violations.append(Violation(
            "A10", "warn", report.page, size, _desc(label),
            "面板内状态标签与主窗口状态栏重复",
            _rect(label),
        ))


def _check_control_heights(page, report, size):
    groups = {}
    for widget in page.findChildren(QWidget):
        if not isinstance(widget, (QComboBox, QLineEdit, QAbstractSpinBox)):
            continue
        if not _is_visible(widget) or _is_internal(widget) or _inside_viewport(widget):
            continue
        if widget.height() <= 0:
            continue
        groups.setdefault(widget.height(), []).append(widget)
    if len(groups) <= 1:
        return
    counts = sorted(((len(v), h) for h, v in groups.items()), reverse=True)
    median_h = counts[0][1]
    for height, widgets in groups.items():
        if abs(height - median_h) <= 8:
            continue
        report.violations.append(Violation(
            "A12", "warn", report.page, size,
            f"{len(widgets)} 个输入控件",
            f"控件高度 {height}px 偏离本页主流 {median_h}px",
        ))


def _text_clip_enabled() -> bool:
    """A13 仅在 Windows 平台启用。

    offscreen 环境缺字体目录，字体度量失真（实测字宽 13px vs windows 7px，
    会产生 3 error / 13 warn 的误报，见缺陷基线文档），因此直接跳过。
    """
    return os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "windows"


def _check_text_clip(page, report, size):
    """A13 文字裁切（warn 级，不阻断 CI）。

    一期启用两种情形（口径见 A13 规格文档）：
    - A13-a 高度不足：QLabel 换行按 ``heightForWidth``、不换行按
      ``fontMetrics().height()``；QAbstractButton 按行高。
    - A13-b 宽度不足：QLabel（不换行、不含 ``\\n``、不以 ``…`` 结尾、
      类名不含 ``Elided``）；QGroupBox 标题。
    同一控件最多报一条（先判高度，命中即跳过宽度），避免重复计数。

    A13-c（被同级/父级控件遮挡）**一期不启用**：与 A05（兄弟控件矩形
    相交，error）高度重叠；本次实测 12 页 × 2 档 0 命中，没有真实样本
    可校准；唯一真问题 ``emptyHint`` 与其下方按钮并不相交（该页 A05=0），
    说明「被压住」的实际机制是自身高度不够，A13-a 已覆盖。若二期要做
    「文字被覆盖」，建议单开规则并先找真实样本。
    """
    if not _text_clip_enabled():
        return
    for widget in page.findChildren(QWidget):
        try:
            if not _is_visible(widget) or _is_internal(widget):
                continue
            cls = _cls(widget)
            metrics = widget.fontMetrics()
            if isinstance(widget, QLabel):
                text = (widget.text() or "").strip()
                if not text:
                    continue
                if widget.wordWrap() and widget.hasHeightForWidth():
                    need_h = widget.heightForWidth(widget.width())
                else:
                    need_h = metrics.height()
                height = widget.height()
                if need_h > height + LABEL_CLIP_TOLERANCE:
                    report.violations.append(Violation(
                        "A13", "warn", report.page, size, _desc(widget),
                        f"高 {height}px < 文字需 {need_h}px",
                        _rect(widget),
                        "度量：heightForWidth / fontMetrics",
                    ))
                    continue
                if widget.wordWrap():
                    continue
                if "\n" in text or text.endswith("…") or "Elided" in cls:
                    continue
                need_w = metrics.horizontalAdvance(text)
                avail_w = widget.contentsRect().width()
                if need_w > avail_w + LABEL_CLIP_TOLERANCE:
                    report.violations.append(Violation(
                        "A13", "warn", report.page, size, _desc(widget),
                        f"可用宽 {avail_w}px < 文字宽 {need_w}px",
                        _rect(widget),
                        "度量：fontMetrics.horizontalAdvance",
                    ))
            elif isinstance(widget, QAbstractButton):
                text = (widget.text() or "").strip()
                if not text:
                    continue
                need_h = metrics.height()
                height = widget.height()
                if need_h > height + LABEL_CLIP_TOLERANCE:
                    report.violations.append(Violation(
                        "A13", "warn", report.page, size, _desc(widget),
                        f"高 {height}px < 文字需 {need_h}px",
                        _rect(widget),
                        "度量：fontMetrics",
                    ))
            elif isinstance(widget, QGroupBox):
                title = (widget.title() or "").strip()
                if not title or "\n" in title or title.endswith("…"):
                    continue
                need_w = metrics.horizontalAdvance(title)
                avail_w = widget.width() - 2
                if need_w > avail_w + LABEL_CLIP_TOLERANCE:
                    report.violations.append(Violation(
                        "A13", "warn", report.page, size, _desc(widget),
                        f"可用宽 {avail_w}px < 标题宽 {need_w}px",
                        _rect(widget),
                        "度量：fontMetrics.horizontalAdvance",
                    ))
        except RuntimeError:
            continue


def _rect(widget: QWidget) -> tuple:
    try:
        geo = widget.geometry()
        return (geo.x(), geo.y(), geo.width(), geo.height())
    except RuntimeError:
        return ()


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------

def audit_page(page: QWidget, *, page_name: str, size_label: str,
               include_warnings: bool = True) -> PageReport:
    report = PageReport(page=page_name, size=size_label)
    _check_page_scroll(page, report, size_label)
    _check_hscroll(page, report, size_label)
    _check_min_width(page, report, size_label)
    _check_tabbar(page, report, size_label)
    _check_overlap(page, report, size_label)
    _check_out_of_bounds(page, report, size_label)
    _check_tables(page, report, size_label)
    _check_splitters(page, report, size_label)
    _check_duplicate_title(page, report, size_label)
    _check_duplicate_status(page, report, size_label)
    _check_control_heights(page, report, size_label)
    _check_text_clip(page, report, size_label)
    if not include_warnings:
        report.violations = [v for v in report.violations if v.level == "error"]
    return report


def summarize(reports: list) -> dict:
    return {
        "pages": len(reports),
        "errors": sum(r.errors for r in reports),
        "warnings": sum(r.warnings for r in reports),
        "by_code": _by_code(reports),
    }


def _by_code(reports) -> dict:
    counts = {}
    for report in reports:
        for v in report.violations:
            counts[v.code] = counts.get(v.code, 0) + 1
    return dict(sorted(counts.items()))


def write_json(reports: list, path) -> None:
    payload = {
        "summary": summarize(reports),
        "reports": [r.to_dict() for r in reports],
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def write_markdown(reports: list, path) -> None:
    summary = summarize(reports)
    lines = [
        "# UI 几何审计报告",
        "",
        f"- 页面数：{summary['pages']}",
        f"- error：{summary['errors']}",
        f"- warn：{summary['warnings']}",
        f"- 规则分布：{summary['by_code']}",
        "",
        "| 页面 | 尺寸 | error | warn | 主要问题 |",
        "|---|---|---:|---:|---|",
    ]
    for report in reports:
        top = {}
        for v in report.violations:
            top[v.code] = top.get(v.code, 0) + 1
        summary_text = ", ".join(f"{k}×{v}" for k, v in sorted(top.items())) or "—"
        lines.append(
            f"| {report.page} | {report.size} | {report.errors} | "
            f"{report.warnings} | {summary_text} |"
        )
    lines.append("")
    lines.append("## 明细")
    for report in reports:
        if not report.violations:
            continue
        lines.append("")
        lines.append(f"### {report.page} @ {report.size}")
        for v in report.violations:
            suffix = f"（{v.hint}）" if v.hint else ""
            lines.append(f"- `{v.code}` **{v.level}** {v.widget} — {v.detail}{suffix}")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
