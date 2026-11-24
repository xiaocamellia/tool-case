"""一次性脚本：剥离面板源码中的功能 emoji（保留 ui_result_card / coord_core）。"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / 'radar_tool'

FILES = [
    'calc_ui.py', 'compare_data.py', 'coord_ledger_panel.py',
    'experiment_word_export.py', 'exp_recorder.py', 'game_panel.py',
    'interferometer_sim.py', 'visualization_panel.py',
]

EMOJI = [
    '⚠️', '🔴', '🟡', '🟢', '✅', '❌', '⭐', '✨', '🚩', '🎉', '💥', '💀',
    '🧩', '🔧', '📶', '🧭', '🔊', '🧹', '📐', '📈', '📉', '🧮', '📡',
    '📁', '📂', '📝', '🎯', '💡', '💣', '🐍', '🎮', '🗑️', '🖼️', '💾',
    '📤', '🎲', '📄', '🌿', '📦', '🔍', '📋', '📊', '➕', '➖', '✏️', '✏',
    '🗑', '🖼', '⚠', '✔', '🔄', '⚙️', '⚙', '🔓', '🔒', '📌', '🔑',
]
EMOJI_RE = re.compile('(' + '|'.join(re.escape(e) for e in EMOJI) + r')( ?)')

SPECIALS = {
    'game_panel.py': [
        ("'💣'", "'*'"),                 # 扫雷格内棋子字符
        ('吃到 📡 增加阵元', '吃到信号源增加阵元'),
    ],
}


def main():
    for name in FILES:
        path = ROOT / name
        text = path.read_text(encoding='utf-8')
        original = text
        for old, new in SPECIALS.get(name, []):
            text = text.replace(old, new)
        text = EMOJI_RE.sub('', text)
        if text != original:
            path.write_text(text, encoding='utf-8')
            print('updated', name)
        else:
            print('unchanged', name)


if __name__ == '__main__':
    sys.exit(main())
