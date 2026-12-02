"""图表色板两处同步守卫：``app_config.CHART_PALETTE`` ↔ ``ui_theme.CHART_COLORS``。

新建本文件的原因：现有测试文件没有这个主题。两处定义同源同值
（``app_config.py:9-11`` 写明「保留自包含定义以避免 CLI/计算模块反向依赖 PyQt5，
修改时必须两处同步」），但此前只有这一行注释约束，没有任何测试会红——谁改了图表
配色只改一处，图表观感的漂移会在无人察觉时发生。

比对口径（与两侧真实结构一致，而不是「看起来一样」）：
- ``app_config.CHART_PALETTE``：8 个十六进制字符串的列表；
- ``ui_theme.CHART_COLORS``：同样 8 个字符串，但**由** ``ui_theme.TOKENS['chart1'..'chart8']``
  派生（``ui_theme.py:328-331``）。所以只比两个列表还不够——直接改 ``TOKENS`` 而
  漏了 ``app_config`` 时，两个列表仍相等。本守卫把 ``TOKENS`` 源值也钉住。
"""

from __future__ import annotations

import re

from radar_tool import app_config, ui_theme

_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _drift_report():
    """返回两侧（含 ``TOKENS`` 源）不一致的明细；空列表代表同步。"""
    app_palette = list(app_config.CHART_PALETTE)
    ui_colors = list(ui_theme.CHART_COLORS)
    problems = []

    if len(app_palette) != len(ui_colors):
        problems.append(
            f"长度不一致：app_config.CHART_PALETTE={len(app_palette)} 项，"
            f"ui_theme.CHART_COLORS={len(ui_colors)} 项"
        )

    for index, (app_value, ui_value) in enumerate(
        zip(app_palette, ui_colors), start=1
    ):
        token_name = f"chart{index}"
        if app_value != ui_value:
            problems.append(
                f"第 {index} 色（{token_name}）不一致："
                f"app_config={app_value!r}，ui_theme.CHART_COLORS={ui_value!r}"
            )
        token_value = ui_theme.TOKENS.get(token_name)
        if token_value is None:
            problems.append(f"ui_theme.TOKENS 缺少 {token_name}")
        elif app_value != token_value:
            problems.append(
                f"第 {index} 色（{token_name}）与 TOKENS 源不一致："
                f"app_config={app_value!r}，TOKENS={token_value!r}"
            )
    return problems


def test_chart_palette_is_in_sync_with_ui_theme():
    """两侧 8 个色值与 ``TOKENS['chartN']`` 必须逐项相等。"""
    assert _drift_report() == []


def test_chart_palette_entries_are_hex_colors():
    """色板项必须是 ``#RRGGBB`` 形式的字符串（防止误塞非颜色值）。"""
    for source_name, palette in (
        ("app_config.CHART_PALETTE", app_config.CHART_PALETTE),
        ("ui_theme.CHART_COLORS", ui_theme.CHART_COLORS),
    ):
        for index, value in enumerate(palette, start=1):
            assert isinstance(value, str), f"{source_name} 第 {index} 项不是字符串"
            assert _HEX_COLOR.match(value), (
                f"{source_name} 第 {index} 项不是 #RRGGBB：{value!r}"
            )


def test_guard_detects_single_character_drift(monkeypatch):
    """守卫必须真会红：只改一个字符，``_drift_report`` 就要报出来。

    这里用 monkeypatch 改模块属性而不是改源码：``_drift_report`` 在调用时读取
    模块属性，与「源码被改后重新 import」执行的是同一段比较逻辑；且另有
    「真改源码再跑」的实测记录（见交付文档 §4）。
    """
    drifted = list(ui_theme.CHART_COLORS)
    original = drifted[0]
    replacement = original[:-1] + (
        "0" if original[-1].lower() != "0" else "1"
    )
    drifted[0] = replacement
    monkeypatch.setattr(ui_theme, "CHART_COLORS", drifted)

    problems = _drift_report()

    assert problems, "改了一个字符后守卫仍通过，说明断言无效"
    assert any("chart1" in item for item in problems)
    assert any(replacement in item for item in problems)


def test_guard_detects_tokens_drift(monkeypatch):
    """``TOKENS`` 是 ``ui_theme.CHART_COLORS`` 的源：只改 TOKENS 也必须红。"""
    tokens = dict(ui_theme.TOKENS)
    original = tokens["chart2"]
    tokens["chart2"] = original[:-1] + (
        "0" if original[-1].lower() != "0" else "1"
    )
    monkeypatch.setattr(ui_theme, "TOKENS", tokens)

    problems = _drift_report()

    assert problems, "只改 TOKENS 而两个列表未变时守卫仍通过，说明源值没被覆盖"
    assert any("chart2" in item and "TOKENS" in item for item in problems)
