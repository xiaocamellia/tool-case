"""UI 验收截图（离屏渲染）：首页三档宽度、搜索态、工作区、hover 尺寸检查。

用法::

    .venv-build\\Scripts\\python.exe scripts\\ui_shots.py [输出目录]

输出目录默认 ``artifacts/ui_check``。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# 注意：本机 offscreen 平台不渲染 Qt 文字（QLabel/按钮全空白，matplotlib 正常），
# 截图必须走真实 windows 平台；需要无头时可显式设 QT_QPA_PLATFORM=offscreen。
os.environ.setdefault('QT_QPA_PLATFORM', 'windows')

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main():
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'artifacts' / 'ui_check'
    out_dir.mkdir(parents=True, exist_ok=True)

    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication

    from radar_tool.run import configure_matplotlib
    from radar_tool.ui_theme import apply_global_theme

    configure_matplotlib()
    app = QApplication.instance() or QApplication([])
    apply_global_theme(app)

    from radar_tool.main_window import MainWindow

    def pump(times=25):
        for _ in range(times):
            app.processEvents()

    def new_window():
        win = MainWindow()
        win.setWindowState(Qt.WindowNoState)
        win.show()
        return win

    def shot(win, name):
        pump()
        path = out_dir / name
        win.grab().save(str(path))
        print('saved', path)

    # ---- 1. 首页三档宽度 ----
    win = new_window()
    win.resize(1440, 900)
    shot(win, 'home_1440.png')
    cols_1440 = win.home_panel._columns

    win.resize(1280, 800)
    shot(win, 'home_1280.png')
    cols_1280 = win.home_panel._columns

    win.resize(960, 640)
    shot(win, 'home_960.png')
    cols_960 = win.home_panel._columns

    # ---- 2. 搜索态 + 空态 ----
    win.resize(1440, 900)
    win.home_panel.search.setText('仿真')
    shot(win, 'home_search_1440.png')
    win.home_panel.search.setText('不存在的工具zzz')
    shot(win, 'home_search_empty.png')
    win.home_panel.search.clear()

    # ---- 3. 分类选中 + 折叠 ----
    win.home_panel._category_list.setCurrentRow(2)
    shot(win, 'home_category_sim.png')
    win.home_panel._category_list.setCurrentRow(0)
    win.home_panel._toggle_nav()
    shot(win, 'home_nav_collapsed.png')
    win.home_panel._toggle_nav()

    # ---- 4. hover 浮层：显隐与尺寸不变 ----
    pump()
    card = win.home_panel._cards[0]
    pump(5)                       # 先让布局落定
    before = card.size()
    card.enterEvent(None)
    pump(3)
    after = card.size()
    actions_visible = card._actions.isVisible()
    card._maybe_hide_actions()  # 光标不在卡上（离屏），应隐藏
    pump(3)
    hidden_again = not card._actions.isVisible()
    print('hover: size stable =', before == after,
          '| actions show on enter =', actions_visible,
          '| hide on leave =', hidden_again)
    # 保存一张 hover 展开图（直接显示浮层）
    card._actions.show()
    shot(win, 'home_card_hover_actions.png')
    card._actions.hide()

    # ---- 4b. 首屏可见卡片数（几何判定）----
    def first_screen_count(target_win):
        from PyQt5.QtCore import QPoint
        panel = target_win.home_panel
        pump()
        limit = panel.height()
        count = 0
        for c in panel._cards:
            top = c.mapTo(panel, QPoint(0, 0)).y()
            bottom = top + c.height()
            if top >= 0 and bottom <= limit:
                count += 1
        return count

    win.resize(960, 640)
    shot(win, 'home_960.png')
    fs_960 = first_screen_count(win)
    win.resize(1440, 900)
    shot(win, 'home_1440.png')
    # 诊断：抓图后最近行实际子件与压在该区域的所有可见控件
    items = []
    lay = win.home_panel._recent_layout
    for i in range(lay.count()):
        it = lay.itemAt(i)
        if it.widget() is not None:
            items.append((it.widget().metaObject().className(),
                          repr(it.widget().text()), str(it.widget().size())))
        else:
            items.append(('spacer' if it.spacerItem() else '?', '', ''))
    print('recent row:', items)
    from PyQt5.QtCore import QPoint as _QPoint
    from PyQt5.QtWidgets import QWidget as _QWidget
    for child in win.home_panel.findChildren(_QWidget):
        if not child.isVisible():
            continue
        top = child.mapTo(win.home_panel, _QPoint(0, 0))
        if 100 <= top.y() <= 160 and child.width() > 300:
            print('wide widget in recent row:',
                  child.metaObject().className(), '#' + child.objectName(),
                  top, child.size(), repr(child.text() if hasattr(child, 'text') else ''))
    fs_1440 = first_screen_count(win)

    # ---- 5. 工作区：可视化 / 真值复核(960 密集面板) / 计算器 ----
    win.open_tool('数据复核')
    shot(win, 'workspace_viz_1440.png')

    win2 = new_window()
    win2.resize(960, 640)
    win2.open_tool('数据复核')
    pump(20)
    # 真值复核是「数据复核」页内的左栏「真值」功能区页
    viz_panel = win2._tab_panels[0]
    viz_panel.left_tabs.setCurrentIndex(viz_panel.TRUTH_TAB_INDEX)
    pump(40)
    shot(win2, 'workspace_compare_960.png')
    sb = viz_panel.truth_panel.compare_left_scroll.verticalScrollBar()
    print('compare@960 left width:', viz_panel.truth_panel.compare_splitter.sizes(),
          '| scrollbar max:', sb.maximum())

    win2.open_tool('指标计算器')
    pump(40)
    shot(win2, 'workspace_calc_960.png')

    win2.open_tool('格式转换')
    pump(40)
    shot(win2, 'workspace_format_960.png')

    # ---- 6. 返回首页（最近使用应更新）----
    win2.go_home()
    shot(win2, 'home_recent_960.png')
    recents = [
        item.widget().text()
        for item in (win2.home_panel._recent_layout.itemAt(i)
                     for i in range(win2.home_panel._recent_layout.count()))
        if item.widget() is not None
    ]
    print('recents:', recents)

    # ---- 7. 五态状态板：default / hover / active / focus / disabled ----
    from PyQt5.QtCore import QEvent, QPoint as _QP
    from PyQt5.QtGui import QMouseEvent
    from PyQt5.QtWidgets import (
        QLabel as _QL, QLineEdit as _QLE, QPushButton as _QB,
        QVBoxLayout as _VL, QWidget as _QWidget,
    )

    from radar_tool.home_panel import ToolCard as _ToolCard

    def _enter(widget):
        QApplication.sendEvent(widget, QEvent(QEvent.Enter))
        widget.update()

    def _press(widget, pos):
        QApplication.sendEvent(widget, QMouseEvent(
            QEvent.MouseButtonPress, pos, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))

    def _release(widget, pos):
        QApplication.sendEvent(widget, QMouseEvent(
            QEvent.MouseButtonRelease, pos, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))

    board = _QWidget()
    board.setWindowTitle('states')
    board_layout = _VL(board)
    board_layout.setContentsMargins(16, 16, 16, 16)
    board_layout.setSpacing(10)

    def _row(label_text, widget):
        from PyQt5.QtWidgets import QHBoxLayout as _HL
        row = _HL()
        lab = _QL(label_text)
        lab.setFixedWidth(110)
        row.addWidget(lab)
        row.addWidget(widget)
        board_layout.addLayout(row)
        return widget

    _row('按钮 default', _QB('操作'))
    b_hover = _row('按钮 hover', _QB('操作'))
    b_active = _row('按钮 active', _QB('操作'))
    b_focus = _row('按钮 focus', _QB('操作'))
    b_disabled = _row('按钮 disabled', _QB('操作'))
    p_hover = _row('主按钮 hover', _QB('执行'))
    from radar_tool.ui_theme import set_variant as _sv
    _sv(p_hover, 'primary')
    b_disabled.setEnabled(False)

    e_focus = _row('输入 focus', _QLE())
    e_focus.setText('焦点 2px 环')

    card_default = _ToolCard('viz', '数据复核', '雷达数据版本化处理、多图绘制与 GPS 真值复核', 'viz')
    card_hover = _ToolCard('sim', '干涉仪测向仿真', '阵列构型配置与 DOA 估计算法性能仿真', 'sim')
    card_focus = _ToolCard('fmt', '格式转换', 'TR 幅相参数 TXT/BIN 严格转换与逐帧校验', 'fmt')
    from PyQt5.QtWidgets import QHBoxLayout as _HL2
    cards_row = _HL2()
    cards_row.addWidget(card_default)
    cards_row.addWidget(card_hover)
    cards_row.addWidget(card_focus)
    board_layout.addLayout(cards_row)
    board_layout.addWidget(_QL('卡片：default / hover(浮层出现) / focus'))

    board.resize(760, 560)
    board.show()
    pump()
    _enter(b_hover)
    _enter(p_hover)
    _press(b_active, _QP(20, 10))
    b_focus.setFocus()
    card_hover.enterEvent(None)
    pump(5)
    shot(board, 'states_five.png')          # 按钮五态 + 卡片 default/hover/focus
    e_focus.setFocus()
    pump(5)
    shot(board, 'states_input_focus.png')   # 输入框焦点 2px 环
    _release(b_active, _QP(20, 10))
    card_hover._actions.hide()
    board.close()

    print('columns: 1440=%s(4) 1280=%s(3) 960=%s(2)'
          % (cols_1440, cols_1280, cols_960))
    print('first-screen cards: 960x640=%s, 1440x900=%s (need >=6)'
          % (fs_960, fs_1440))

    win.close()
    win2.close()
    pump(5)
    print('done ->', out_dir)


if __name__ == '__main__':
    main()
