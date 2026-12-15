"""把大数据的版本创建/懒加载放到后台线程，避免写 CSV 时卡住界面。

版本操作（截取、筛选、清理、保留列）的数据本身按需处理，真正耗时的是
``DataFrame.to_csv``：几百 MB 数据一次落盘就要数秒到数十秒。小数据仍走
同步路径保持瞬时响应；超过 ``VERSION_ASYNC_CELLS`` 个单元格的版本交给
``QThread`` 执行，界面只显示状态与进度，结果通过信号回到 UI 线程。
"""

from __future__ import annotations

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from .background_tasks import (
    ensure_task_can_start,
    register_background_task,
    task_result_is_current,
)
from .logger import get_logger

logger = get_logger('viz_version_tasks')

# 行×列超过该规模（约 3 MB CSV）就把版本操作放到后台线程。
VERSION_ASYNC_CELLS = 400_000


def frame_cell_count(frame) -> int:
    """DataFrame 或 VizVersion（按元数据，无需加载数据）的单元格数。"""
    if frame is None:
        return 0
    if hasattr(frame, 'row_count') and hasattr(frame, 'column_count'):
        try:
            return int(frame.row_count) * int(frame.column_count)
        except (TypeError, ValueError):
            return 0
    shape = getattr(frame, 'shape', None)
    if not shape or len(shape) < 2:
        return 0
    return int(shape[0]) * int(shape[1])


def is_heavy_frame(frame) -> bool:
    return frame_cell_count(frame) >= VERSION_ASYNC_CELLS


class VersionTaskWorker(QObject):
    """在后台线程执行一个返回结果、可能抛异常的版本操作。"""

    succeeded = pyqtSignal(object)
    failed = pyqtSignal(object)
    progress = pyqtSignal(int, str)

    def __init__(self, task, label):
        super().__init__()
        self.task = task
        self.label = label

    def run(self):
        try:
            self.progress.emit(5, f'正在{self.label}')
            result = self.task()
            self.progress.emit(100, f'{self.label}完成')
            self.succeeded.emit(result)
        except Exception as exc:
            logger.debug('后台版本任务失败：%s', type(exc).__name__)
            self.failed.emit(exc)


def start_version_task(
    owner,
    *,
    task_name,
    label,
    task,
    on_success,
    on_failure,
    on_finished=None,
):
    """启动后台版本任务；返回 ``False`` 表示同名任务已在进行。

    回调均在 UI 线程执行。``on_success`` / ``on_failure`` 只在结果仍属于
    最新任务时调用；``on_finished`` 在 QThread 真正结束后调用，用于清理
    忙碌状态与控件。
    """
    try:
        ensure_task_can_start(owner, task_name)
    except ValueError:
        return False

    thread = QThread(owner)
    worker = VersionTaskWorker(task, label)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    version = register_background_task(owner, task_name, thread, worker)

    def handle_success(result):
        if not task_result_is_current(owner, task_name, version):
            return
        on_success(result)

    def handle_failure(exc):
        if not task_result_is_current(owner, task_name, version):
            return
        on_failure(exc)

    def handle_finished():
        if getattr(owner, '_version_task_thread', None) is not thread:
            return
        owner._version_task_thread = None
        owner._version_task_worker = None
        if on_finished is not None:
            try:
                on_finished()
            except Exception:
                logger.exception('版本任务收尾失败')

    worker.succeeded.connect(handle_success)
    worker.failed.connect(handle_failure)
    worker.succeeded.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.succeeded.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.finished.connect(handle_finished)

    owner._version_task_thread = thread
    owner._version_task_worker = worker
    owner._version_task_name = task_name
    owner._version_task_version = version
    thread.start()
    return True


__all__ = [
    'VERSION_ASYNC_CELLS',
    'VersionTaskWorker',
    'frame_cell_count',
    'is_heavy_frame',
    'start_version_task',
]
