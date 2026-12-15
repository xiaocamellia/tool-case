"""日志命名空间归一与会话内落盘回归测试。

本卡修复的是「模块用裸名拿 logger，导致日志进不了文件」：这里不依赖任何 UI，
直接通过 ``get_logger`` 写标记行，再从当天日志文件里读回来验证。
"""

from __future__ import annotations

import logging
import uuid

import radar_tool.logger as log_module
from radar_tool.logger import get_logger


def _marker(prefix: str) -> str:
    return "%s_%s" % (prefix, uuid.uuid4().hex[:12])


def _read_log_text() -> str:
    get_logger("test_logger_bootstrap")
    with open(log_module.LOG_FILE, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def test_bare_and_prefixed_names_share_one_logger():
    bare = get_logger("test_logger_shared")
    prefixed = get_logger("radar_tool.test_logger_shared")

    assert bare is prefixed
    assert bare.name == "radar_tool.test_logger_shared"
    root = logging.getLogger("radar_tool")
    assert root.handlers, "radar_tool 根 logger 必须已挂上文件/控制台 handler"
    assert bare.hasHandlers(), "归一后的 logger 必须能沿父链拿到 handler"


def test_info_line_lands_in_file_with_four_segment_format():
    marker = _marker("LOGGER_FILE")
    get_logger("test_logger_file").info(marker)

    lines = [line for line in _read_log_text().splitlines() if marker in line]
    assert lines, "get_logger('test_logger_file') 的 INFO 没有写入日志文件"
    parts = [part.strip() for part in lines[-1].split(" | ")]
    assert len(parts) >= 4, "日志行应为 4 段格式：时间 | 级别 | 模块 | 消息"
    assert parts[1] == "INFO"
    assert parts[2] == "radar_tool.test_logger_file"
    assert marker in parts[3]


def test_already_normalized_name_is_not_prefixed_twice():
    once = get_logger("radar_tool.test_logger_once")
    twice = get_logger("test_logger_once")

    assert once is twice
    assert once.name == "radar_tool.test_logger_once"
    assert "radar_tool.radar_tool.test_logger_once" not in log_module._loggers
    assert logging.getLogger("radar_tool.radar_tool.test_logger_once").handlers == []


def test_sensitive_path_is_still_sanitized_in_file():
    marker = _marker("LOGGER_SANITIZE")
    raw_path = r"D:\secret_folder\private_data.dat"
    get_logger("test_logger_sanitize").info("%s 无法读取 %s", marker, raw_path)

    lines = [line for line in _read_log_text().splitlines() if marker in line]
    assert lines, "脱敏用例的日志没有写入文件"
    line = lines[-1]
    assert raw_path not in line
    assert "<文件路径>" in line


def test_traceback_message_is_not_truncated_at_default_limit():
    """异常堆栈必须完整落盘：真正的异常行不能被 800 字截断吃掉。"""
    from radar_tool.errors import log_exception

    marker = _marker("LOGGER_TRACEBACK")
    try:
        raise ModuleNotFoundError(
            "No module named 'matplotlib.backends.backend_pdf'"
        )
    except ModuleNotFoundError as exc:
        log_exception(get_logger("test_logger_traceback"), marker, exc)

    text = _read_log_text()
    block = text[text.rfind(marker):]
    assert "No module named 'matplotlib.backends.backend_pdf'" in block


def test_threading_excepthook_logs_and_keeps_stderr(capsys):
    import threading

    from radar_tool.run import install_threading_excepthook

    marker = _marker("THREAD_HOOK")
    previous = threading.excepthook
    install_threading_excepthook(get_logger("test_threading_hook"))
    try:
        thread = threading.Thread(
            target=lambda: (_ for _ in ()).throw(RuntimeError(marker))
        )
        thread.start()
        thread.join()
    finally:
        threading.excepthook = previous

    stderr = capsys.readouterr().err
    assert marker in stderr, "默认 hook 的 stderr 输出必须保留"

    all_lines = _read_log_text().splitlines()
    headers = [
        index
        for index, line in enumerate(all_lines)
        if "未捕获线程异常（错误编号" in line
    ]
    assert headers, "线程异常没有写入日志文件"
    block = "\n".join(all_lines[headers[-1]:headers[-1] + 40])
    assert marker in block
    parts = [part.strip() for part in all_lines[headers[-1]].split(" | ")]
    assert parts[1] == "ERROR"
    assert parts[2] == "radar_tool.test_threading_hook"


def test_qt_message_handler_logs_once_and_keeps_stderr(capsys):
    from PyQt5.QtCore import qInstallMessageHandler, qWarning

    from radar_tool.run import install_qt_message_handler

    marker = _marker("QT_HOOK")
    previous = install_qt_message_handler(get_logger("test_qt_messages"))
    try:
        qWarning(marker)
    finally:
        qInstallMessageHandler(previous)

    stderr = capsys.readouterr().err
    assert stderr.count(marker) == 1, "Qt 消息在 stderr 上不得重复"

    lines = [line for line in _read_log_text().splitlines() if marker in line]
    assert len(lines) == 1, "同一条 Qt 消息不得重复记录到日志文件"
    parts = [part.strip() for part in lines[0].split(" | ")]
    assert parts[1] == "WARNING"
    assert parts[2] == "radar_tool.test_qt_messages"


def test_cli_failure_is_logged_without_changing_output(capsys, tmp_path):
    from radar_tool import coord_ledger_cli

    missing = tmp_path / "missing_ledger.json"
    exit_code = coord_ledger_cli.main(
        ["query", "--ledger", str(missing), "--from", "1", "--to", "2"]
    )
    captured = capsys.readouterr()

    assert exit_code == 2
    assert captured.out == ""
    assert captured.err.strip().splitlines()[-1] == (
        "错误: 账本文件不存在: missing_ledger.json"
    )
    assert "CLI 子命令失败" not in captured.err

    lines = [
        line
        for line in _read_log_text().splitlines()
        if "CLI 子命令失败" in line and "missing_ledger.json" in line
    ]
    assert lines, "CLI 失败没有写入日志文件"
    parts = [part.strip() for part in lines[-1].split(" | ")]
    assert parts[1] == "ERROR"
    assert parts[2] == "radar_tool.coord_ledger_cli"
    assert "command=query" in lines[-1]

def _make_record(message):
    return logging.LogRecord(
        "radar_tool.test_daily", logging.INFO, __file__, 0, message, None, None
    )


def test_daily_handler_switches_file_after_midnight(tmp_path, monkeypatch):
    from datetime import datetime as real_datetime

    class FakeDateTime:
        current = real_datetime(2031, 1, 1, 23, 59, 0)

        @classmethod
        def now(cls, tz=None):
            return cls.current

    monkeypatch.setattr(log_module, "datetime", FakeDateTime)
    original_log_file = log_module.LOG_FILE
    handler = log_module._DailyRotatingFileHandler(
        str(tmp_path / "运行日志_20310101.log"),
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setFormatter(
        log_module.SafeFormatter(log_module._LOG_FORMAT, datefmt=log_module._DATE_FORMAT)
    )
    try:
        handler.emit(_make_record("DAY_ONE_MARKER"))
        day_one = tmp_path / "运行日志_20310101.log"
        assert "DAY_ONE_MARKER" in day_one.read_text(encoding="utf-8")
        original_day_one = day_one.read_bytes()

        FakeDateTime.current = real_datetime(2031, 1, 2, 0, 0, 1)
        handler.emit(_make_record("DAY_TWO_MARKER"))

        day_two = tmp_path / "运行日志_20310102.log"
        assert day_two.is_file(), "跨午夜后应创建新日期文件"
        day_two_text = day_two.read_text(encoding="utf-8")
        assert "DAY_TWO_MARKER" in day_two_text
        assert "DAY_ONE_MARKER" not in day_two_text
        assert day_one.read_bytes() == original_day_one, "旧日期文件内容不得被改写"
    finally:
        handler.close()
        log_module.LOG_FILE = original_log_file


def test_cleanup_expired_logs_only_removes_old_matching_files(tmp_path):
    import os
    import time

    now = time.time()
    old = now - 40 * 86400
    fresh = now - 5 * 86400
    fixtures = {
        "运行日志_20240101.log": old,
        "运行日志_20240101.log.1": old,
        "运行日志_20240102.log": old,
        "运行日志_20241201.log": fresh,
        "运行日志_20241202.log": fresh,
        "unrelated.log": old,
        "other.txt": old,
    }
    for name, mtime in fixtures.items():
        path = tmp_path / name
        path.write_text("x", encoding="utf-8")
        os.utime(path, (mtime, mtime))
    subdir = tmp_path / "运行日志_20240101.log.d"
    subdir.mkdir()

    removed = log_module._cleanup_expired_logs(
        str(tmp_path),
        retention_days=30,
        now_ts=now,
        logger=get_logger("test_cleanup"),
    )
    removed_names = {os.path.basename(path) for path in removed}

    assert removed_names == {
        "运行日志_20240101.log",
        "运行日志_20240101.log.1",
        "运行日志_20240102.log",
    }
    assert (tmp_path / "运行日志_20241201.log").is_file()
    assert (tmp_path / "运行日志_20241202.log").is_file()
    assert (tmp_path / "unrelated.log").is_file()
    assert (tmp_path / "other.txt").is_file()
    assert subdir.is_dir(), "清理不得删除目录"


def test_cleanup_permission_error_logs_warning_and_continues(
    tmp_path, monkeypatch, caplog
):
    import os
    import time

    now = time.time()
    old = now - 40 * 86400
    for name in ("运行日志_20240101.log", "运行日志_20240102.log"):
        path = tmp_path / name
        path.write_text("x", encoding="utf-8")
        os.utime(path, (old, old))

    def _raise_permission_error(_path):
        raise PermissionError("file in use")

    monkeypatch.setattr(log_module, "_unlink_log", _raise_permission_error)
    caplog.set_level(logging.WARNING)

    removed = log_module._cleanup_expired_logs(
        str(tmp_path),
        retention_days=30,
        now_ts=now,
        logger=get_logger("test_cleanup_permission"),
    )

    assert removed == []
    assert (tmp_path / "运行日志_20240101.log").is_file()
    assert any(
        "清理过期日志失败" in record.getMessage() for record in caplog.records
    ), "删除失败必须记 warning"
