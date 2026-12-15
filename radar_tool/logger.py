"""
日志模块 - Logging utility

在运行时数据目录创建 `日志/`，按日期生成日志并自动轮转：
跨过本地零点后的第一条日志会切换到新日期文件；启动时清理超过
``LOG_RETENTION_DAYS`` 天的旧日志。提供统一的日志记录接口，支持文件和控制台输出。
"""

import os
import re
import sys
import tempfile
import time
import logging
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler

from .errors import sanitize_sensitive_text
from .runtime_paths import (
    get_user_data_dir,
    get_user_data_fallback_active,
    get_user_data_root,
)

#: 日志文件前缀与后缀（文件名规则：运行日志_YYYYMMDD.log）
LOG_FILE_PREFIX = '运行日志_'
LOG_FILE_SUFFIX = '.log'
#: 启动时清理早于该天数的日志文件（含 .log.N 轮转产物）
LOG_RETENTION_DAYS = 30
_EXPIRED_LOG_PATTERN = re.compile(
    r'^' + re.escape(LOG_FILE_PREFIX) + r'\d{8}' + re.escape(LOG_FILE_SUFFIX) + r'(\.\d+)?$'
)


def _log_file_name(day: str) -> str:
    """按日期生成日志文件名（只改日期部分，前缀/后缀/目录由调用方决定）。"""
    return '%s%s%s' % (LOG_FILE_PREFIX, day, LOG_FILE_SUFFIX)


def _day_from_filename(path: str) -> str:
    """从 ``运行日志_YYYYMMDD.log`` 里取日期；取不到返回空串。"""
    name = os.path.basename(path)
    if not name.startswith(LOG_FILE_PREFIX) or not name.endswith(LOG_FILE_SUFFIX):
        return ''
    day = name[len(LOG_FILE_PREFIX):-len(LOG_FILE_SUFFIX)]
    return day if len(day) == 8 and day.isdigit() else ''


# 日志目录
LOG_DIR = os.path.join(get_user_data_root(), '日志')

# 日志文件路径 (按日期；跨午夜时由 handler 切换并同步本变量)
LOG_FILE = os.path.join(LOG_DIR, _log_file_name(datetime.now().strftime('%Y%m%d')))

# 日志格式
_LOG_FORMAT = '%(asctime)s | %(levelname)-7s | %(name)-15s | %(message)s'
_DATE_FORMAT = '%Y-%m-%d %H:%M:%S'


class SafeFormatter(logging.Formatter):
    """日志格式化器，隐藏异常中的敏感路径和原始数据。"""

    def format(self, record):
        original_message = record.msg
        original_args = record.args
        original_exc_info = record.exc_info
        original_exc_text = record.exc_text
        try:
            # 堆栈可能超过默认 800 字符；截断会把真正的异常行（如
            # “ModuleNotFoundError: No module named ...”）切掉，导致日志无法定位。
            message = sanitize_sensitive_text(
                record.getMessage(), max_length=1_000_000
            )
            if record.exc_info:
                stack = ''.join(
                    traceback.format_exception(
                        record.exc_info[0],
                        record.exc_info[1],
                        record.exc_info[2],
                    )
                )
                message = message + '\n' + sanitize_sensitive_text(
                    stack, max_length=1_000_000
                )
            record.msg = message
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            return super().format(record)
        finally:
            record.msg = original_message
            record.args = original_args
            record.exc_info = original_exc_info
            record.exc_text = original_exc_text


class _DailyRotatingFileHandler(RotatingFileHandler):
    """按大小轮转的同时，跨本地零点切换到新日期文件。

    只改 ``baseFilename`` 指向的文件，不改目录、前缀、4 段格式与
    5MB×5 备份策略；切换失败时回退到旧文件继续写，绝不把异常抛给
    日志调用方（线程 hook / Qt 消息回调里也不能抛）。
    """

    def __init__(self, filename, *args, **kwargs):
        super().__init__(filename, *args, **kwargs)
        self._current_day = _day_from_filename(filename) or datetime.now().strftime('%Y%m%d')

    def emit(self, record):
        self._switch_day_if_needed()
        super().emit(record)

    def _switch_day_if_needed(self):
        today = datetime.now().strftime('%Y%m%d')
        if today == self._current_day:
            return
        new_path = os.path.join(os.path.dirname(self.baseFilename), _log_file_name(today))
        old_base = self.baseFilename
        try:
            self.acquire()
            try:
                self.flush()
                self.close()
                self.baseFilename = new_path
                self.stream = self._open()
                self._current_day = today
                global LOG_FILE
                LOG_FILE = new_path
            finally:
                self.release()
        except Exception:
            # 切换失败：恢复旧文件继续写，保持日志不丢、不抛
            self.baseFilename = old_base
            try:
                if self.stream is None:
                    self.stream = self._open()
            except Exception:
                self.stream = None


def _unlink_log(path: str) -> None:
    """删除一个日志文件（单独抽出，便于测试模拟删除失败）。"""
    os.remove(path)


def _cleanup_expired_logs(
    directory: str,
    retention_days: int = LOG_RETENTION_DAYS,
    now_ts: float = None,
    logger: logging.Logger = None,
) -> list:
    """删除超过保留期的日志文件，返回已删除路径列表。

    严格限制：只匹配 ``运行日志_YYYYMMDD.log`` 与 ``...log.N``；不删目录、
    不跟随符号链接、不碰其它文件。单个文件删除失败只记一条 warning 并跳过，
    绝不抛出异常（启动流程不能因此失败）。
    """
    removed = []
    active_logger = logger or logging.getLogger('radar_tool')
    try:
        retention_days = int(retention_days)
    except (TypeError, ValueError):
        retention_days = LOG_RETENTION_DAYS
    if retention_days <= 0:
        return removed
    current_time = time.time() if now_ts is None else float(now_ts)
    cutoff = current_time - retention_days * 86400
    try:
        names = os.listdir(directory)
    except OSError as error:
        active_logger.warning(
            '清理过期日志失败：无法读取日志目录（%s）', type(error).__name__
        )
        return removed
    for name in names:
        if not _EXPIRED_LOG_PATTERN.match(name):
            continue
        path = os.path.join(directory, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            if os.path.getmtime(path) >= cutoff:
                continue
            _unlink_log(path)
            removed.append(path)
        except OSError as error:
            active_logger.warning(
                '清理过期日志失败（已跳过）：%s（%s）',
                name,
                type(error).__name__,
            )
    return removed


# 缓存已创建的 logger
_loggers = {}


def _ensure_log_dir():
    """确保日志目录存在；首选目录不可写时降级到临时目录。"""
    global LOG_DIR, LOG_FILE
    try:
        LOG_DIR = get_user_data_dir('日志')
        LOG_FILE = os.path.join(
            LOG_DIR, _log_file_name(datetime.now().strftime('%Y%m%d'))
        )
        if get_user_data_fallback_active():
            print(
                f"[日志] 首选用户数据目录不可写，已降级到临时目录: {LOG_DIR}",
                file=sys.stderr,
            )
    except Exception as e:
        print(
            f"[日志] 无法创建日志目录 '{os.path.basename(LOG_DIR)}': "
            f"{sanitize_sensitive_text(e)}。日志将无法写入文件。",
            file=sys.stderr,
        )


def _setup_root_logger():
    """初始化根 logger（仅执行一次）"""
    global LOG_FILE
    if logging.getLogger('radar_tool').handlers:
        return

    _ensure_log_dir()

    # 根 logger
    root_logger = logging.getLogger('radar_tool')
    root_logger.setLevel(logging.DEBUG)

    # 格式器
    formatter = SafeFormatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    # ——— 文件 Handler (记录全部 DEBUG+) ———
    file_handler_added = False
    for candidate_path in (
        LOG_FILE,
        os.path.join(
            tempfile.gettempdir(),
            _log_file_name(datetime.now().strftime('%Y%m%d')),
        ),
    ):
        try:
            fh = _DailyRotatingFileHandler(
                candidate_path,
                maxBytes=5 * 1024 * 1024,
                backupCount=5,
                encoding='utf-8',
            )
            fh.setLevel(logging.DEBUG)
            fh.setFormatter(formatter)
            root_logger.addHandler(fh)
            if candidate_path != LOG_FILE:
                print(
                    f"[日志] 首选日志文件不可写，已降级到临时文件: {candidate_path}",
                    file=sys.stderr,
                )
                LOG_FILE = candidate_path
            file_handler_added = True
            break
        except Exception as e:
            print(
                f"[日志] 无法创建日志文件 '{os.path.basename(candidate_path)}': "
                f"{sanitize_sensitive_text(e)}",
                file=sys.stderr,
            )
    if not file_handler_added:
        print(
            "[日志] 所有日志文件位置均不可写，本次运行仅输出到控制台/stderr。",
            file=sys.stderr,
        )

    # ——— 控制台 Handler (只显示 INFO+) ———
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(formatter)
    root_logger.addHandler(ch)

    # 启动时清理过期日志（30 天）；失败只记 warning，不影响启动
    try:
        _cleanup_expired_logs(LOG_DIR, LOG_RETENTION_DAYS, logger=root_logger)
    except Exception:
        pass

    root_logger.info('═══ 日志系统初始化完成 ═══')
    root_logger.info(f'日志目录: {LOG_DIR}')
    root_logger.info(f'日志文件: {LOG_FILE}')


def _normalize_logger_name(name: str) -> str:
    """把任意模块名归一到 ``radar_tool`` 命名空间下。

    调用方历史上传的是裸模块名（如 ``'main_window'``），它们不是
    ``logging.getLogger('radar_tool')`` 的子节点，拿不到根 handler。
    这里统一加前缀，使 ``get_logger('x')`` 与 ``get_logger('radar_tool.x')``
    指向同一个 logger。
    """
    if not name:
        return 'radar_tool'
    if name == 'radar_tool' or name.startswith('radar_tool.'):
        return name
    return 'radar_tool.' + name


def get_logger(name: str = 'radar_tool') -> logging.Logger:
    """
    获取指定名称的 logger。

    名称会归一到 ``radar_tool`` 命名空间（``get_logger('x')`` 等价于
    ``get_logger('radar_tool.x')``），保证 :func:`_setup_root_logger` 挂载的
    文件/控制台 handler 对所有模块生效。

    Args:
        name: Logger 名称，默认为 'radar_tool'

    Returns:
        配置好的 Logger 实例
    """
    normalized = _normalize_logger_name(name)
    if normalized not in _loggers:
        _setup_root_logger()
        _loggers[normalized] = logging.getLogger(normalized)
    return _loggers[normalized]
