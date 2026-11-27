"""字体渲染修复回归（QSS 无 font-*、整数像素、角色字阶联动）。

历史问题：QSS 以 pt 声明字体 + font-weight:600 伪粗体，在 Windows 高 DPI
（125%/150%）下走样式表字体渲染路径导致发虚。修复后字体唯一落点是
ui_theme.make_font / apply_role_font。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication, QGroupBox, QHeaderView, QLabel, QPushButton

from radar_tool.ui_theme import (
    FONT_SIZES_PX,
    MAIN_STYLESHEET_TEMPLATE,
    apply_font_roles,
    apply_global_theme,
    build_stylesheet,
    font_px,
    make_font,
    set_prop,
    set_variant,
)


@pytest.fixture(scope='module')
def app():
    app = QApplication.instance() or QApplication([])
    apply_global_theme(app)
    return app


def _polish(app, widget):
    """套用角色字体（面板构建完成后调用的显式链路）。"""
    apply_font_roles(widget)


def test_qss_template_has_no_font_declarations():
    for token in ('font-size', 'font-family', 'font-weight', '$fs', '$font'):
        assert token not in MAIN_STYLESHEET_TEMPLATE, token
    # 展开后同样干净
    qss = build_stylesheet()
    for token in ('font-size', 'font-family', 'font-weight'):
        assert token not in qss, token


def test_font_px_returns_integer_pixels():
    assert font_px('fs13') == 13
    assert font_px(10) == 13          # 10pt → 13.33 → 13
    for key, px in FONT_SIZES_PX.items():
        assert font_px(key) == px
        assert isinstance(px, int)


def test_make_font_is_integer_pixel_with_hinting():
    font = make_font('fs13', mono=True)
    assert font.pixelSize() == 13
    assert font.bold() is False
    # PreferDefaultHinting：实测 @175% 真实屏幕，竖直 hinting 与 YaHei UI
    # 相性差导致发虚（锐度 2782 vs 16245）；文本度量不受 hinting 影响。
    assert font.hintingPreference() == QFont.PreferDefaultHinting
    assert make_font('fs17', bold=True).bold() is True


def test_ui_font_family_is_segoe_then_cjk_fallback():
    # 2026-11-27 用户选定：西文/数字 Segoe UI 领排，CJK 逐字回退雅黑。
    fams = make_font('fs13').families()
    assert fams[0] == 'Segoe UI'
    assert 'Microsoft YaHei UI' in fams


def test_named_roles_get_integer_pixel_fonts(app):
    title = QLabel('t')
    title.setObjectName('pageTitle')
    _polish(app, title)
    assert title.font().pixelSize() == 17
    assert title.font().bold() is True

    note = QLabel('n')
    note.setObjectName('resultNote')
    _polish(app, note)
    assert note.font().pixelSize() == 12


def test_result_value_font_tracks_properties(app):
    value = QLabel('v')
    value.setObjectName('resultValue')
    _polish(app, value)
    assert value.font().pixelSize() == 32

    set_prop(value, 'dense', 'true')
    assert value.font().pixelSize() == 26

    set_prop(value, 'state', 'loading')
    assert value.font().pixelSize() == 17


def test_primary_button_bold(app):
    btn = QPushButton('go')
    set_variant(btn, 'primary')
    assert btn.font().bold() is True
    assert btn.font().pixelSize() == 13


def test_groupbox_title_bold_does_not_leak_to_children(app):
    box = QGroupBox('g')
    _polish(app, box)
    assert box.font().bold() is True
    assert box.font().pixelSize() == 14
    inner = QLabel('inner', box)
    _polish(app, inner)
    assert inner.font().bold() is False
    assert inner.font().pixelSize() == 13


def test_header_font_is_small_bold(app):
    header = QHeaderView(1)
    _polish(app, header)
    assert header.font().pixelSize() == 12
    assert header.font().bold() is True
