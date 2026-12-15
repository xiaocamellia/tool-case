"""真值复核功能区（并入「数据复核」单界面，2026-12-15）。

不再是一个整页/子页签：本类只提供两块可挂载内容——

- :meth:`controls_page`：左栏「真值」页内容（雷达接入 / 真值数据与
  版本化预处理 / 字段映射 / 对齐参数），各组独立成框、不再混为一长条；
- :meth:`results_page`：右侧「真值结果」视图（操作条 + 结果图列表 +
  指标统计）。

雷达数据默认接入「数据绘图」当前数据集与版本（手动另选文件后不再跟随）。
真值数据同样支持**版本化预处理**：按行截取、按数值过滤都生成真值子版本
（写入真值文件自己的 ``image/`` 目录），可回退，复核结果随之失效提示重算。
"""

from __future__ import annotations

import os

import pandas as pd
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .compare_analysis import CompareAnalysisMixin
from .error_ui import handle_ui_exception
from .errors import safe_exception_message
from .figure_window import FigureWindowManager
from .logger import get_logger
from .ui_layout import bounded_scroll, flow_row
from .ui_theme import (
    SPACING_PX,
    set_button_icon,
    set_text_tone,
    set_variant,
)
from .viz_versions import VersionError, VersionStore
from .viz_range_dialog import RangeSelectDialog
from .viz_version_tasks import is_heavy_frame, start_version_task

logger = get_logger('truth_review_panel')


class TruthReviewPanel(CompareAnalysisMixin, QWidget):
    """真值复核功能区；雷达数据默认使用数据绘图当前版本。"""

    def __init__(self, main_window=None, shared_provider=None, parent=None):
        QWidget.__init__(self, parent)
        # 本对象是不可见的宿主（controls/results 挂到外部布局）；
        # 挂到数据复核面板下，保证 window()/任务注册表正确归属。
        self.hide()
        self.main_window = main_window
        self.status_label = getattr(main_window, 'status_label', None) or QLabel()
        self.shared_radar_provider = shared_provider
        self.manual_radar = False
        self._shared_key = None
        self._syncing_shared = False
        self._compare_figure_windows = FigureWindowManager()
        self._controls_page = None
        self._results_page = None
        self.truth_store = None
        self._truth_version_busy = False
        self._version_task_thread = None
        self._version_task_worker = None
        self._version_task_name = ''
        self._version_task_version = 0

        # 原 MainWindow.__init__ 中的真值复核状态块（随页签合并迁入）
        self.compare_test_df = None
        self.compare_test_original_df = None
        self.compare_test_source_indices = None
        self.compare_test_original_source_indices = None
        self.compare_preprocess_revision = 0
        self.compare_truth_df = None
        self.compare_test_filepath = ''
        self.compare_truth_filepath = ''
        self.compare_meta_cols = None
        self.compare_meta_filepath = ''
        self.compare_last_result = None
        self.compare_last_output = None
        self.compare_last_metrics = None
        self.compare_last_interpolated_count = None
        self.compare_last_interpolated_valid_count = None
        self.compare_last_aligned_valid_count = None
        self.compare_last_paired_count = None
        self.compare_coarse_output = None
        self.compare_coarse_mapping = None

    # ==================================================================
    # 可挂载内容
    # ==================================================================

    def controls_page(self):
        """左栏「真值」页内容：雷达接入 → 真值与预处理 → 映射 → 对齐。"""
        if self._controls_page is not None:
            return self._controls_page

        radar_group = self._create_compare_data_group()
        radar_group.setTitle('雷达数据（复核输入）')
        self._install_shared_controls()
        truth_group = self._create_truth_preprocess_group()
        mapping_group = self._create_compare_mapping_group()
        self._create_compare_atmosphere_group()
        align_group = self._create_compare_alignment_group()

        # 隐藏的兼容控件：compare 计算内核仍读取这些值（默认全范围/不过滤）。
        # 雷达预处理由数据绘图的版本工作流承担，这里不再重复展示。
        # （保留 Python 引用，避免 group 被 GC 连带删除 combo/spin。）
        self._compare_preprocess_group = (
            self._create_compare_preprocessing_group()
        )
        self._compare_preprocess_group.hide()

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(
            SPACING_PX['sp4'], SPACING_PX['sp4'],
            SPACING_PX['sp4'], SPACING_PX['sp4'],
        )
        layout.setSpacing(SPACING_PX['sp4'])
        layout.addWidget(radar_group)
        layout.addWidget(truth_group)
        layout.addWidget(mapping_group)
        layout.addWidget(align_group)
        layout.addStretch(1)

        self._controls_page = bounded_scroll(
            page, horizontal_policy=Qt.ScrollBarAsNeeded
        )
        self._refresh_compare_column_combos()
        self._refresh_truth_version_ui()
        self.sync_shared_radar()
        logger.debug('真值复核功能区（左栏页）已构建')
        return self._controls_page

    def results_page(self):
        """右侧「真值结果」视图：操作条 + 结果图列表 + 指标统计。"""
        if self._results_page is not None:
            return self._results_page
        if getattr(self, '_compare_actions_bar', None) is None:
            # 操作条在对齐参数组里构建；保证先建 controls 再建 results。
            self.controls_page()
        if getattr(self, 'tabs_cmp_results', None) is None:
            self._create_compare_result_tabs()

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING_PX['sp2'])
        layout.addWidget(self._compare_actions_bar)

        splitter = QSplitter(Qt.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.tabs_cmp_results)
        splitter.addWidget(self._create_compare_stats_panel())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([320, 220])
        layout.addWidget(splitter, 1)

        self._results_page = page
        logger.debug('真值复核功能区（结果视图）已构建')
        return page

    # ==================================================================
    # 真值数据：版本化预处理（用户需求：真值同样可截取/过滤）
    # ==================================================================

    def _create_truth_preprocess_group(self):
        """真值数据版本化预处理：与数据绘图预处理同一套交互。"""
        group = QGroupBox('真值数据与预处理（版本化）')
        group.setProperty('dense', 'true')
        layout = QGridLayout(group)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(SPACING_PX['sp3'])
        layout.setVerticalSpacing(SPACING_PX['sp2'])

        self.lbl_truth_version = QLabel('当前真值版本：未加载真值数据')
        set_text_tone(self.lbl_truth_version, 'muted')
        self.lbl_truth_version.setWordWrap(True)
        layout.addWidget(self.lbl_truth_version, 0, 0, 1, 4)

        def _form_label(text):
            label = QLabel(text)
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            return label

        self.spin_truth_start = QSpinBox()
        self.spin_truth_start.setRange(1, 1)
        self.spin_truth_start.setEnabled(False)
        self.spin_truth_start.setToolTip('真值当前版本的采样行号（1 起始、含首尾）')
        self.spin_truth_end = QSpinBox()
        self.spin_truth_end.setRange(1, 1)
        self.spin_truth_end.setEnabled(False)

        self.combo_truth_range_col = QComboBox()
        self.combo_truth_range_col.setEnabled(False)
        self.combo_truth_range_col.setToolTip('用于图上拖选行范围的曲线列')
        layout.addWidget(_form_label('曲线列'), 1, 0)
        layout.addWidget(self.combo_truth_range_col, 1, 1, 1, 3)

        layout.addWidget(_form_label('起始行'), 2, 0)
        layout.addWidget(self.spin_truth_start, 2, 1)
        layout.addWidget(_form_label('结束行'), 2, 2)
        layout.addWidget(self.spin_truth_end, 2, 3)

        self.combo_truth_filter_col = QComboBox()
        self.combo_truth_filter_col.setEnabled(False)
        self.combo_truth_filter_col.setToolTip('按该列数值范围筛选真值行')
        layout.addWidget(_form_label('过滤列'), 3, 0)
        layout.addWidget(self.combo_truth_filter_col, 3, 1, 1, 3)

        self.edit_truth_filter_min = QLineEdit()
        self.edit_truth_filter_min.setPlaceholderText('不限制')
        self.edit_truth_filter_min.setEnabled(False)
        self.edit_truth_filter_max = QLineEdit()
        self.edit_truth_filter_max.setPlaceholderText('不限制')
        self.edit_truth_filter_max.setEnabled(False)
        layout.addWidget(_form_label('最小值'), 4, 0)
        layout.addWidget(self.edit_truth_filter_min, 4, 1)
        layout.addWidget(_form_label('最大值'), 4, 2)
        layout.addWidget(self.edit_truth_filter_max, 4, 3)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)

        self.btn_truth_pick_range = QPushButton('图上拖选')
        self.btn_truth_pick_range.setToolTip(
            '在真值曲线上拖动选取起止行号，回填到起始行/结束行'
        )
        self.btn_truth_pick_range.setEnabled(False)
        set_button_icon(self.btn_truth_pick_range, 'filter')
        self.btn_truth_pick_range.clicked.connect(self.pick_truth_range_on_plot)

        self.btn_truth_slice = QPushButton('截取为新版本')
        self.btn_truth_slice.setToolTip('按起止行把真值当前版本截取成子版本')
        self.btn_truth_slice.setEnabled(False)
        set_button_icon(self.btn_truth_slice, 'save')
        set_variant(self.btn_truth_slice, 'secondary')
        self.btn_truth_slice.clicked.connect(self.slice_truth_version)

        self.btn_truth_filter = QPushButton('筛选为新版本')
        self.btn_truth_filter.setToolTip('按过滤列数值区间生成真值子版本')
        self.btn_truth_filter.setEnabled(False)
        set_button_icon(self.btn_truth_filter, 'apply')
        set_variant(self.btn_truth_filter, 'secondary')
        self.btn_truth_filter.clicked.connect(self.filter_truth_version)

        layout.addWidget(
            flow_row(
                [self.btn_truth_pick_range, self.btn_truth_slice,
                 self.btn_truth_filter]
            ),
            5, 0, 1, 4,
        )

        self.btn_truth_parent = QPushButton('上一版本')
        self.btn_truth_parent.setToolTip('回到真值当前版本的父版本（撤销本次处理）')
        self.btn_truth_parent.setEnabled(False)
        set_button_icon(self.btn_truth_parent, 'back')
        self.btn_truth_parent.clicked.connect(self.go_truth_parent_version)

        self.btn_truth_root = QPushButton('原始版本')
        self.btn_truth_root.setToolTip('回到真值文件的第一个原始版本')
        self.btn_truth_root.setEnabled(False)
        set_button_icon(self.btn_truth_root, 'home')
        self.btn_truth_root.clicked.connect(self.go_truth_root_version)

        layout.addWidget(
            flow_row([self.btn_truth_parent, self.btn_truth_root]),
            6, 0, 1, 4,
        )

        hint = QLabel(
            '真值的截取/过滤与雷达数据同一套版本规则：每次处理生成新版本，'
            '原数据保留在真值文件目录的 image/ 下，可回退；处理后需重新对齐。'
        )
        set_text_tone(hint, 'muted')
        hint.setWordWrap(True)
        layout.addWidget(hint, 7, 0, 1, 4)
        return group

    # ------------------------------------------------------------------

    def _finish_truth_busy(self):
        if self._truth_version_busy:
            self._truth_version_busy = False
            if hasattr(self, 'lbl_truth_version'):
                self._apply_truth_button_states()

    def _run_truth_version_task(
        self, *, label, task, on_success, on_failure, heavy
    ):
        """真值版本操作：小数据同步，大数据后台执行，避免写 CSV 卡界面。"""
        if self._truth_version_busy:
            self.status_label.setText('真值版本任务正在后台处理，请稍候')
            return False
        if not heavy:
            try:
                result = task()
            except Exception as exc:
                on_failure(exc)
                return False
            on_success(result)
            return True

        self._truth_version_busy = True
        if hasattr(self, 'lbl_truth_version'):
            self._apply_truth_button_states()
        self.status_label.setText(
            f'正在后台{label}，可继续使用其它子模块'
        )

        def handle_success(result):
            self._finish_truth_busy()
            on_success(result)

        def handle_failure(exc):
            self._finish_truth_busy()
            on_failure(exc)

        started = start_version_task(
            self,
            task_name='真值版本处理',
            label=label,
            task=task,
            on_success=handle_success,
            on_failure=handle_failure,
            on_finished=self._finish_truth_busy,
        )
        if not started:
            self._finish_truth_busy()
            self.status_label.setText('真值版本任务正在后台处理，请稍候')
        return started

    def _require_truth_version(self):
        store = self.truth_store
        if store is None or store.current_version is None:
            QMessageBox.information(
                self, '提示', '请先加载真值数据文件，再进行截取或筛选。'
            )
            return None, None
        return store, store.current_version

    def pick_truth_range_on_plot(self):
        """在真值曲线上拖动选取起止行，回填到真值预处理的行号框。"""
        store, version = self._require_truth_version()
        if version is None:
            return
        column = self.combo_truth_range_col.currentText()
        if not column:
            QMessageBox.information(self, '提示', '当前真值版本没有可选的曲线列。')
            return
        values = pd.to_numeric(
            version.df[column], errors='coerce'
        ).to_numpy(dtype=float)
        try:
            dialog = RangeSelectDialog(
                self.window(),
                column_name=column,
                values=values,
                data_label=f'真值 · {version.version_id} · {version.name}',
                start_row=self.spin_truth_start.value(),
                end_row=self.spin_truth_end.value(),
            )
        except ValueError as exc:
            QMessageBox.information(self, '无法拖选', str(exc))
            return
        if dialog.exec_() != QDialog.Accepted:
            return
        self.spin_truth_start.setValue(int(dialog.start_row))
        self.spin_truth_end.setValue(int(dialog.end_row))
        self.status_label.setText(
            f'已选择真值第 {dialog.start_row}–{dialog.end_row} 行，'
            '点击「截取为新版本」完成处理。'
        )

    def slice_truth_version(self):
        """按 1 起始、含首尾的行号把真值当前版本截取成子版本。"""
        store, version = self._require_truth_version()
        if version is None:
            return
        start = int(self.spin_truth_start.value())
        end = int(self.spin_truth_end.value())
        if start > end:
            QMessageBox.information(
                self, '未截取', f'起始行（{start}）不能大于结束行（{end}）。'
            )
            return
        if start == 1 and end == version.row_count:
            QMessageBox.information(
                self,
                '无需截取',
                '当前起止行已覆盖真值版本全部数据，请先调整范围。',
            )
            return

        def task():
            return store.create_slice(version.version_id, start, end)

        def on_success(new_version):
            if self.truth_store is not store:
                return
            self._after_truth_version(new_version, version)

        def on_failure(exc):
            handle_ui_exception(self, logger, '截取真值版本', exc)

        self._run_truth_version_task(
            label='截取真值版本',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def filter_truth_version(self):
        """按过滤列数值区间把真值当前版本筛成子版本。"""
        store, version = self._require_truth_version()
        if version is None:
            return
        column = self.combo_truth_filter_col.currentText()
        if not column:
            return
        minimum = self.edit_truth_filter_min.text()
        maximum = self.edit_truth_filter_max.text()

        def task():
            return store.create_filter(
                version.version_id, column, minimum, maximum
            )

        def on_success(new_version):
            if self.truth_store is not store:
                return
            self.edit_truth_filter_min.clear()
            self.edit_truth_filter_max.clear()
            self._after_truth_version(new_version, version)

        def on_failure(exc):
            handle_ui_exception(self, logger, '筛选真值版本', exc)

        self._run_truth_version_task(
            label='筛选真值版本',
            task=task,
            on_success=on_success,
            on_failure=on_failure,
            heavy=is_heavy_frame(version),
        )

    def go_truth_parent_version(self):
        """回到真值当前版本的父版本（相当于撤销一次真值处理）。"""
        store, version = self._require_truth_version()
        if version is None or version.parent_id is None:
            self.status_label.setText('真值当前已是原始版本，没有父版本。')
            return
        self._switch_truth_version(store, version.parent_id)

    def go_truth_root_version(self):
        """回到真值文件的第一个原始版本。"""
        store, _version = self._require_truth_version()
        if store is None:
            return
        roots = [
            item for item in store.versions if item.parent_id is None
        ]
        if not roots:
            return
        root = sorted(roots, key=lambda item: item.version_id)[0]
        if root.version_id == store.current_version_id:
            self.status_label.setText('真值当前已是原始版本。')
            return
        self._switch_truth_version(store, root.version_id)

    def _switch_truth_version(self, store, version_id):
        """切换真值当前版本；懒加载的大版本在后台读取，避免卡界面。"""
        if self._truth_version_busy:
            self.status_label.setText('真值版本任务正在后台处理，请稍候')
            return
        try:
            target = store.get(version_id)
        except VersionError as exc:
            handle_ui_exception(self, logger, '切换真值版本', exc)
            return

        def on_failure(exc):
            handle_ui_exception(self, logger, '切换真值版本', exc)
            if hasattr(self, 'lbl_truth_version'):
                self._refresh_truth_version_ui()

        if not target.is_loaded and is_heavy_frame(target):
            def task():
                target.df
                store.set_current(target.version_id)
                return target

            def on_success(version):
                if self.truth_store is not store:
                    return
                self._after_truth_version(version)

            self._run_truth_version_task(
                label='加载并切换真值版本',
                task=task,
                on_success=on_success,
                on_failure=on_failure,
                heavy=True,
            )
            return
        try:
            target.df
            store.set_current(version_id)
        except (OSError, VersionError) as exc:
            on_failure(exc)
            return
        self._after_truth_version(target)

    def _after_truth_version(self, version, parent_version=None):
        """真值版本变化后同步复核输入并让结果失效。"""
        self.compare_truth_df = version.df
        self._refresh_truth_version_ui(version)
        self._invalidate_compare_result()
        logger.info(
            '用户操作: 真值版本切换到 %s（%s，%s 行）',
            version.version_id, version.name, version.row_count,
        )
        action = '已创建' if parent_version is not None else '已切换到'
        self.status_label.setText(
            f'{action}真值版本 {version.version_id} · {version.name}'
            f'（{version.row_count:,} 行），请重新执行对齐。'
        )

    def _refresh_truth_version_ui(self, version=None):
        """把真值当前版本同步到预处理控件（行范围/过滤列/导航按钮）。"""
        store = self.truth_store
        if version is None:
            version = store.current_version if store is not None else None
        if version is None:
            self.lbl_truth_version.setText('当前真值版本：未加载真值数据')
            for widget in (
                self.spin_truth_start, self.spin_truth_end,
                self.combo_truth_filter_col,
                self.combo_truth_range_col, self.btn_truth_pick_range,
                self.edit_truth_filter_min, self.edit_truth_filter_max,
                self.btn_truth_slice, self.btn_truth_filter,
                self.btn_truth_parent, self.btn_truth_root,
            ):
                widget.setEnabled(False)
            return

        row_count = max(1, version.row_count)
        for spin in (self.spin_truth_start, self.spin_truth_end):
            spin.setEnabled(True)
            spin.blockSignals(True)
            spin.setRange(1, row_count)
        self.spin_truth_start.setValue(1)
        self.spin_truth_end.setValue(row_count)
        for spin in (self.spin_truth_start, self.spin_truth_end):
            spin.blockSignals(False)

        columns = version.columns
        for combo in (
            self.combo_truth_filter_col, self.combo_truth_range_col
        ):
            previous = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(columns)
            if previous in columns:
                combo.setCurrentText(previous)
            combo.blockSignals(False)
            combo.setEnabled(bool(columns))

        state = '已保存' if version.persisted else '仅当前会话'
        self.lbl_truth_version.setText(
            f'当前真值版本：{version.version_id} · {version.name}'
            f'（{version.row_count:,} 行 × {version.column_count} 列 · {state}）'
        )
        set_text_tone(self.lbl_truth_version, '')
        self._apply_truth_button_states(version)

    def _apply_truth_button_states(self, version=None):
        """按当前真值版本与忙碌状态刷新预处理按钮，不动行号输入。"""
        if version is None:
            version = (
                self.truth_store.current_version
                if self.truth_store is not None else None
            )
        idle = not getattr(self, '_truth_version_busy', False)
        has_version = version is not None
        for widget in (
            self.edit_truth_filter_min,
            self.edit_truth_filter_max,
            self.btn_truth_pick_range,
            self.btn_truth_slice,
            self.btn_truth_filter,
            self.btn_truth_root,
        ):
            widget.setEnabled(has_version and idle)
        self.btn_truth_parent.setEnabled(
            has_version and idle and version.parent_id is not None
        )

    # ------------------------------------------------------------------

    def _apply_compare_truth_payload(self, payload):
        """真值加载统一走版本库：文件首次导入即建立原始版本。"""
        store = payload.get('version_store')
        if store is None:
            try:
                store = VersionStore.open(
                    payload['filepath'], payload['dataframe'], ''
                )
            except Exception as exc:
                logger.warning(
                    '真值版本记录初始化失败，退化为直接使用原始数据：%s',
                    safe_exception_message(exc),
                )
        elif payload.get('version_warning'):
            logger.warning(payload['version_warning'])
        self.truth_store = store
        if store is not None and store.current_version is not None:
            payload = dict(
                payload, dataframe=store.current_version.df
            )
        super()._apply_compare_truth_payload(payload)
        if store is not None:
            logger.info(
                '真值版本库已建立/恢复：%s（%s 个版本，当前 %s）',
                os.path.basename(payload['filepath']),
                len(store),
                store.current_version_id,
            )
        self._refresh_truth_version_ui()

    # ==================================================================
    # 共享雷达数据
    # ==================================================================

    def _install_shared_controls(self):
        layout = getattr(self, '_compare_data_layout', None)
        if layout is None:
            return
        row = layout.rowCount()
        self.lbl_cmp_shared = QLabel('共享数据: 未连接数据绘图')
        set_text_tone(self.lbl_cmp_shared, 'muted')
        layout.addWidget(self.lbl_cmp_shared, row, 0, 1, 2)

        self.btn_cmp_shared = QPushButton('使用当前数据版本')
        set_button_icon(self.btn_cmp_shared, 'apply')
        self.btn_cmp_shared.setToolTip(
            '把「数据绘图」当前选中的数据版本作为本区雷达数据'
        )
        self.btn_cmp_shared.clicked.connect(
            lambda: self.sync_shared_radar(force=True)
        )
        layout.addWidget(self.btn_cmp_shared, row + 1, 0, 1, 2, Qt.AlignLeft)

        if hasattr(self, 'btn_cmp_load_test'):
            self.btn_cmp_load_test.setText('另选雷达文件')

    def sync_shared_radar(self, force=False):
        """把共享数据写入真值复核的雷达数据槽位。"""
        if self.manual_radar and not force:
            # 已手动另选雷达文件：不自动跟随数据绘图的版本切换。
            return False
        if self.shared_radar_provider is None:
            if hasattr(self, 'btn_cmp_shared'):
                self.btn_cmp_shared.setEnabled(False)
            return False
        snapshot = self.shared_radar_provider()
        if not snapshot:
            if hasattr(self, 'lbl_cmp_shared'):
                self.lbl_cmp_shared.setText('共享数据: 数据绘图尚未加载数据')
                set_text_tone(self.lbl_cmp_shared, 'muted')
                self.btn_cmp_shared.setEnabled(False)
            return False

        if hasattr(self, 'btn_cmp_shared'):
            self.btn_cmp_shared.setEnabled(True)
        key = (snapshot['dataset_id'], snapshot['version_id'])
        if (
            not force
            and key == self._shared_key
            and not self.manual_radar
        ):
            return False

        payload = {
            'kind': 'radar',
            'filepath': f"{snapshot['label']} · {snapshot['version_id'] or '原始数据'}",
            'column_filepath': snapshot.get('col_filepath') or '',
            'column_names': list(snapshot['columns']),
            'dataframe': snapshot['dataframe'],
            'source_indices': snapshot.get('source_indices'),
        }
        try:
            self._syncing_shared = True
            self._apply_compare_radar_payload(payload)
        except Exception as exc:
            logger.warning('共享数据写入真值复核失败：%s', type(exc).__name__)
            if hasattr(self, 'lbl_cmp_shared'):
                self.lbl_cmp_shared.setText(f'共享数据: 写入失败（{exc}）')
                set_text_tone(self.lbl_cmp_shared, 'danger')
            return False
        finally:
            self._syncing_shared = False

        self.manual_radar = False
        self._shared_key = key
        label = (
            f"共享数据: {snapshot['label']} · "
            f"{snapshot['version_id'] or '原始数据'} "
            f"({len(snapshot['dataframe']):,} 行 × "
            f"{len(snapshot['columns'])} 列)"
        )
        if hasattr(self, 'lbl_cmp_shared'):
            self.lbl_cmp_shared.setText(label)
            set_text_tone(self.lbl_cmp_shared, 'success')
        if hasattr(self, 'lbl_cmp_meta'):
            self.lbl_cmp_meta.setText(
                f"雷达列名: 来自共享数据版本（{len(snapshot['columns'])} 列）"
            )
            set_text_tone(self.lbl_cmp_meta, 'success')
        self.status_label.setText('真值复核已接入数据绘图当前版本')
        return True

    def _apply_compare_radar_payload(self, payload):
        """手动加载与共享接入在此分流（同步/异步两条加载路径都经过这里）。"""
        if getattr(self, '_syncing_shared', False):
            super()._apply_compare_radar_payload(payload)
            return
        super()._apply_compare_radar_payload(payload)
        if hasattr(self, 'lbl_cmp_shared'):
            self.manual_radar = True
            self._shared_key = None
            self.lbl_cmp_shared.setText(
                '共享数据: 已切换为手动加载的雷达文件'
            )
            set_text_tone(self.lbl_cmp_shared, 'warning')

    def closeEvent(self, event):
        try:
            self._compare_figure_windows.close_all()
        finally:
            super().closeEvent(event)


__all__ = ['TruthReviewPanel']
