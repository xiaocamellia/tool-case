#!/usr/bin/env python3
import sys
import os

os.environ.setdefault('RADAR_TOOL_MAX_THREADS', '2')
os.environ.setdefault('OMP_NUM_THREADS', '2')
os.environ.setdefault('MKL_NUM_THREADS', '2')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
os.environ.setdefault('NUMEXPR_NUM_THREADS', '2')
os.environ.setdefault('KMP_NUM_THREADS', '2')
os.environ.setdefault('KMP_BLOCKTIME', '0')

_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(_current_dir)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from radar_tool.runtime_paths import (
    get_launcher_dir,
    get_resource_path,
    get_user_data_dir,
    is_frozen,
    migrate_legacy_user_data,
)

os.environ['MPLCONFIGDIR'] = get_user_data_dir('.matplotlib_cache')

# 高 DPI（125%/150% 缩放）：Qt5 环境变量 + 应用属性双保险，须在 QApplication 前生效
os.environ.setdefault('QT_ENABLE_HIGHDPI_SCALING', '1')

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QIcon
from PyQt5.QtWidgets import QApplication
from radar_tool.error_ui import install_global_error_handler
from radar_tool.logger import get_logger
from radar_tool.main_window import MainWindow
from radar_tool.app_config import MATPLOTLIB_RC_PARAMS

QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)


def configure_matplotlib():
    import matplotlib.pyplot as plt

    for key, value in MATPLOTLIB_RC_PARAMS.items():
        plt.rcParams[key] = value


def main():
    if '--smoke-test' in sys.argv:
        from radar_tool.smoke_test import run_smoke_test

        run_smoke_test()
        return

    migrate_legacy_user_data()
    configure_matplotlib()
    app = QApplication(sys.argv)
    install_global_error_handler(get_logger('global_error'))
    app.setStyle('Fusion')
    # UI 基础字体：中西文同族（YaHei UI 含高质量西文字形），**整数像素**字号。
    # pt 会按 DPI 换算出 13.33px 这类分数尺寸，高 DPI 下 hint 出软边（发虚）。
    base_font = QFont('Microsoft YaHei UI')
    base_font.setPixelSize(14)
    app.setFont(base_font)

    window = MainWindow()
    icon_path = get_resource_path('image', 'rose.ico')
    window.setWindowIcon(QIcon(icon_path))
    app.setWindowIcon(QIcon(icon_path))
    window.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
