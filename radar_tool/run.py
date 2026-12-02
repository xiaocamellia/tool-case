#!/usr/bin/env python3
import sys
import os
import ctypes
import logging
import threading
import uuid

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
    get_resource_path,
    get_user_data_dir,
    migrate_legacy_user_data,
)

os.environ['MPLCONFIGDIR'] = get_user_data_dir('.matplotlib_cache')

# 高 DPI（125%/150% 缩放）：Qt5 环境变量 + 应用属性双保险，须在 QApplication 前生效
os.environ.setdefault('QT_ENABLE_HIGHDPI_SCALING', '1')

from PyQt5.QtCore import (
    Qt,
    QtCriticalMsg,
    QtDebugMsg,
    QtFatalMsg,
    QtInfoMsg,
    QtWarningMsg,
    qInstallMessageHandler,
)
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication
from radar_tool.error_ui import install_global_error_handler
from radar_tool.errors import safe_traceback
from radar_tool.logger import get_logger
from radar_tool.main_window import MainWindow
from radar_tool.app_config import MATPLOTLIB_RC_PARAMS
from radar_tool.ui_theme import make_font

QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
# 显式分数倍缩放（PassThrough），避免版本差异回退到整数取整；
# 字体清晰度由 make_font（整数像素 + hinting）保证，见 ui_theme。
QApplication.setHighDpiScaleFactorRoundingPolicy(
    Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

logger = get_logger('run')


def _emit_file_record(logger, level: int, message: str) -> bool:
    """只写日志文件通道，避免控制台重复。

    stderr 由调用方（线程默认 hook / Qt 默认行为）保留；这里若走
    ``logger.error`` 会再经控制台 handler 打一遍，违反「同一条消息不得
    重复记两遍」。因此直接构造记录并交给文件 handler，格式化与脱敏仍由
    SafeFormatter 完成。
    """
    record = logging.LogRecord(
        logger.name,
        level,
        __file__,
        0,
        message,
        None,
        None,
    )
    written = False
    for handler in logging.getLogger('radar_tool').handlers:
        if isinstance(handler, logging.FileHandler):
            handler.handle(record)
            written = True
    return written


def install_threading_excepthook(logger) -> None:
    """把未捕获的线程异常记入日志，同时保留 Python 默认的 stderr 输出。"""
    original = threading.__excepthook__

    def _handler(args):
        exc_type = args.exc_type
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            original(args)
            return
        error_id = uuid.uuid4().hex[:12]
        message = "未捕获线程异常（错误编号 %s） [%s]\n%s" % (
            error_id,
            exc_type.__name__,
            safe_traceback(args.exc_value),
        )
        _emit_file_record(logger, logging.ERROR, message)
        original(args)

    threading.excepthook = _handler


def install_qt_message_handler(logger):
    """把 Qt 消息映射到 logging 级别写入文件，并保留原有的 stderr 输出。

    返回安装前的 handler（可能为 ``None``），便于测试或调用方恢复。
    """
    levels = {
        QtDebugMsg: logging.DEBUG,
        QtInfoMsg: logging.INFO,
        QtWarningMsg: logging.WARNING,
        QtCriticalMsg: logging.ERROR,
        QtFatalMsg: logging.CRITICAL,
    }
    previous = [None]

    def _handler(mode, context, message):
        _emit_file_record(
            logger, levels.get(mode, logging.WARNING), str(message)
        )
        if callable(previous[0]):
            previous[0](mode, context, message)
        else:
            sys.stderr.write(str(message) + "\n")
            sys.stderr.flush()

    previous[0] = qInstallMessageHandler(_handler)
    return previous[0]


def _enable_windows_dpi_awareness():
    if sys.platform != 'win32':
        return

    user32 = ctypes.windll.user32
    try:
        set_context = user32.SetProcessDpiAwarenessContext
    except AttributeError:
        set_context = None
    if set_context is not None:
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_bool
        if set_context(ctypes.c_void_p(-4)):
            return

    try:
        shcore = ctypes.windll.shcore
        set_awareness = shcore.SetProcessDpiAwareness
        set_awareness.argtypes = [ctypes.c_int]
        set_awareness.restype = ctypes.c_long
        if set_awareness(2) == 0:
            return

        awareness = ctypes.c_int()
        get_awareness = shcore.GetProcessDpiAwareness
        get_awareness.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        get_awareness.restype = ctypes.c_long
        if get_awareness(None, ctypes.byref(awareness)) == 0 and awareness.value == 2:
            return
    except AttributeError:
        pass

    logger.warning('无法启用 Windows 每显示器 DPI 感知；将使用 Qt 高 DPI 缩放')


_enable_windows_dpi_awareness()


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
    install_threading_excepthook(get_logger('threading'))
    install_qt_message_handler(get_logger('qt_message'))
    app.setStyle('Fusion')
    # 体字整数像素 + 默认 hinting（竖直 hinting 在 YaHei UI 下会发虚，见 ui_theme.make_font），
    # 字阶唯一落点见 ui_theme。
    app.setFont(make_font('fs13'))

    window = MainWindow()
    icon_path = get_resource_path('image', 'rose.ico')
    window.setWindowIcon(QIcon(icon_path))
    app.setWindowIcon(QIcon(icon_path))
    window.showNormal()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
