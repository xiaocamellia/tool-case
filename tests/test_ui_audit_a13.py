"""ui_audit 规则 A13（文字裁切）回归测试。

新建本文件的原因：现有测试没有 ``ui_audit`` 的规则级覆盖（其余 UI 测试都在
测面板行为）；A13 的判定依赖字体度量与平台开关，集中放一个文件便于整文件
复跑，也便于后续把 A13 升级为 error 时只改一处断言。

判定口径见 ``docs/优化文档/体验/审计规则/A13-文字裁切规则规格.md``：
- A13-a 高度不足：``need > height + LABEL_CLIP_TOLERANCE``；
- A13-b 宽度不足：``need_w > avail_w + LABEL_CLIP_TOLERANCE``，排除
  自绘省略（类名含 ``Elided``）、含换行、已以省略号结尾；
- 平台：仅 ``QT_QPA_PLATFORM=windows`` 生效，offscreen 直接跳过。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

from radar_tool import ui_audit  # noqa: E402

_APP = None


def _app():
    """PyQt 必须持有 QApplication 引用，否则 GC 销毁实例导致原生崩溃。"""
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def _container():
    _app()
    box = QWidget()
    box.resize(320, 200)
    box.show()
    QApplication.processEvents()
    return box


def _add(box, widget, x=0, y=0):
    widget.setParent(box)
    widget.move(x, y)
    widget.show()
    QApplication.processEvents()
    return widget


def _audit(box, monkeypatch, platform="windows"):
    monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    report = ui_audit.PageReport(page="A13 测试页", size="320x200")
    ui_audit._check_text_clip(box, report, "320x200")
    return report


def _a13_violations(report):
    return [v for v in report.violations if v.code == "A13"]


def test_a13_height_short_label_is_reported(monkeypatch):
    """① 高度装不下换行文字 → A13-a warn 级命中。"""
    box = _container()
    label = QLabel("新建项目 / 任务 / 记录，或在左侧选择一条已有记录后在此编辑")
    label.setWordWrap(True)
    label.setFixedSize(160, 12)
    _add(box, label)

    violations = _a13_violations(_audit(box, monkeypatch))

    assert len(violations) == 1
    assert violations[0].level == "warn"
    assert "文字需" in violations[0].detail
    assert "heightForWidth" in violations[0].hint


def test_a13_width_overflow_label_is_reported(monkeypatch):
    """① 的补充：宽度装不下单行文字 → A13-b warn 级命中。"""
    box = _container()
    label = QLabel("这一段文字明显比可用宽度更长所以会被裁掉")
    label.setWordWrap(False)
    label.setFixedSize(40, 30)
    _add(box, label)

    violations = _a13_violations(_audit(box, monkeypatch))

    assert len(violations) == 1
    assert violations[0].level == "warn"
    assert "可用宽" in violations[0].detail
    assert "horizontalAdvance" in violations[0].hint


class ElidedLabel(QLabel):
    """模拟 home_panel.ElidedLabel：组件自绘折行 + 省略。"""


def test_a13_self_elided_label_is_not_reported(monkeypatch):
    """② 类名含 Elided 的自绘省略组件不得误报。"""
    box = _container()
    label = ElidedLabel("工具卡描述文字很长很长需要省略显示")
    label.setWordWrap(False)
    label.setFixedSize(40, 30)
    _add(box, label)

    assert _a13_violations(_audit(box, monkeypatch)) == []


def test_a13_normal_label_is_clean(monkeypatch):
    """③ 尺寸足够的普通标签零命中。"""
    box = _container()
    label = QLabel("短标签")
    label.setWordWrap(False)
    label.adjustSize()
    _add(box, label)
    label.setFixedSize(label.sizeHint())
    QApplication.processEvents()

    assert _a13_violations(_audit(box, monkeypatch)) == []


def test_a13_is_disabled_offscreen(monkeypatch):
    """④ offscreen 平台整条规则不启用（字体度量失真会误报）。"""
    box = _container()
    label = QLabel("新建项目 / 任务 / 记录，或在左侧选择一条已有记录后在此编辑")
    label.setWordWrap(True)
    label.setFixedSize(160, 12)
    _add(box, label)

    assert _a13_violations(_audit(box, monkeypatch, platform="offscreen")) == []


@pytest.mark.parametrize("text", ["第一行\n第二行", "已省略的说明…"])
def test_a13_wrapped_or_elided_text_is_skipped(monkeypatch, text):
    """② 的补充：含换行 / 已以省略号结尾的单行标签不做宽度判定。"""
    box = _container()
    label = QLabel(text)
    label.setWordWrap(False)
    label.setFixedSize(30, 40)
    _add(box, label)

    assert _a13_violations(_audit(box, monkeypatch)) == []
