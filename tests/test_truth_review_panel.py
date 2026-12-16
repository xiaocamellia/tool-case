"""Offscreen integration tests for responsive truth review analysis."""

import json
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pandas as pd
from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication, QLabel, QMainWindow

from radar_tool.compare_analysis import (
    CompareAnalysisMixin, MAX_PLOT_POINTS, find_metric_column,
)
from radar_tool.compare_data import _load_compare_radar_payload
from radar_tool.main_window import MainWindow
from radar_tool.run import configure_matplotlib


class TruthReviewHost(QMainWindow, CompareAnalysisMixin):
    def __init__(self):
        super().__init__()
        self.compare_test_df = None
        self.compare_test_original_df = None
        self.compare_truth_df = None
        self.compare_test_filepath = ''
        self.compare_truth_filepath = ''
        self.compare_meta_cols = None
        self.compare_last_result = None
        self.compare_last_metrics = None
        self.status_label = QLabel()
        self.setCentralWidget(self._create_compare_analysis_page())


class TruthReviewPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_matplotlib()
        cls.app = QApplication.instance() or QApplication([])
        # 必须挂全局主题：否则本文件单独跑时测的是“无 QSS”的幽灵布局，
        # 与全量套件（test_qt_panels 先建 MainWindow 已挂主题）结果不一致，
        # 布局断言会随测试顺序翻转。
        from radar_tool.ui_theme import apply_global_theme
        apply_global_theme(cls.app)

    def _wait_for_worker(self, host):
        thread = host._compare_thread
        completed = []
        thread.finished.connect(lambda: completed.append(True))
        deadline = time.monotonic() + 10
        while not completed and time.monotonic() < deadline:
            self.app.processEvents(QEventLoop.AllEvents, 50)
            time.sleep(0.001)
        self.app.processEvents()
        self.assertTrue(
            completed,
            "数据真值复核后台任务超过 10 秒仍未结束",
        )

    def _wait_for_compare_file_load(self, host):
        deadline = time.monotonic() + 10
        while getattr(host, '_compare_load_thread', None) is not None:
            self.assertLess(time.monotonic(), deadline, '数据加载线程超时')
            self.app.processEvents(QEventLoop.AllEvents, 20)

    def _wait_for_dataset_load(self, panel):
        deadline = time.monotonic() + 10
        while getattr(panel, '_dataset_load_thread', None) is not None:
            self.assertLess(time.monotonic(), deadline, '数据集加载线程超时')
            self.app.processEvents(QEventLoop.AllEvents, 20)
            time.sleep(0.001)
        self.app.processEvents()

    def _run_two_stages(self, host):
        host.run_compare_coarse_alignment()
        self._wait_for_worker(host)
        self.assertIsNotNone(host.compare_coarse_mapping)
        host.run_compare_fine_alignment()
        self._wait_for_worker(host)

    def test_analysis_runs_in_background_and_decimates_plots(self):
        host = TruthReviewHost()
        radar_time = np.arange(20_000, dtype=float) * 0.128
        truth_time = np.arange(5_000, dtype=float) * 0.512
        host.compare_test_df = pd.DataFrame({
            'distance': 100.0 + np.sin(0.01 * radar_time),
            'speed': np.cos(0.01 * radar_time),
            'elevation': 2.0 * np.sin(0.005 * radar_time),
            'azimuth': 5.0 * np.cos(0.004 * radar_time),
        })
        host.compare_truth_df = pd.DataFrame({
            'time': truth_time,
            'x': np.zeros(len(truth_time)),
            'y': np.zeros(len(truth_time)),
            'z': np.zeros(len(truth_time)),
            'distance': 100.0 + np.sin(0.01 * truth_time),
            'speed': np.cos(0.01 * truth_time),
            'azimuth': 5.0 * np.cos(0.004 * truth_time),
            'elevation': 2.0 * np.sin(0.005 * truth_time),
        })
        host._refresh_compare_column_combos()

        host.run_compare_analysis()
        self.assertTrue(host._compare_thread.isRunning())
        self.assertFalse(host.btn_cmp_run.isEnabled())
        self.assertTrue(host.spin_cmp_range_start.isEnabled())
        self.assertTrue(host.btn_cmp_apply_filter.isEnabled())

        responsive = []
        QTimer.singleShot(0, lambda: responsive.append(True))
        self._wait_for_worker(host)

        self.assertTrue(responsive)
        self.assertIsNotNone(host.compare_coarse_mapping)
        self.assertIsNone(host.compare_last_result)
        self.assertTrue(host.btn_cmp_run_fine.isEnabled())
        host.run_compare_fine_alignment()
        self._wait_for_worker(host)
        self.assertEqual(len(host.compare_last_result), 20_000)
        np.testing.assert_array_equal(
            host.compare_last_result['radar_sample_index'].to_numpy(),
            np.arange(20_000),
        )
        self.assertNotIn('aligned_time_s', host.compare_last_result.columns)
        self.assertTrue(host.btn_cmp_run.isEnabled())
        # 结果图不再嵌入页签：10 张结果图（含大气修正量） + 页内结果列表
        self.assertEqual(len(host.compare_figures), 10)
        self.assertEqual(host.list_cmp_results.count(), 10)
        self.assertLessEqual(
            host.list_cmp_results.currentRow(), 9,
        )
        plotted_lengths = [
            len(line.get_xdata())
            for axis in host.compare_figures['overview'].axes
            for line in axis.lines
        ]
        self.assertLessEqual(max(plotted_lengths), MAX_PLOT_POINTS)
        host.close()
        self.app.processEvents()

    def test_initial_split_shows_complete_left_control_panel(self):
        host = TruthReviewHost()
        # SaaS 密度改版（组框留白/表单行距放宽）后，带主题的完整左栏需要
        # ~1140 高的常规大窗（字体修复后测试与生产同为 13px 体字，此前测试
        # 用系统默认 ~11px 校准偏矮）；断言强度不变（带主题下无纵向/横向滚动）。
        host.resize(1400, 1140)
        host.show()
        self.app.processEvents()
        QTimer.singleShot(0, lambda: None)
        self.app.processEvents()

        left_width, _right_width = host.compare_splitter.sizes()
        self.assertGreaterEqual(left_width, 680)
        self.assertEqual(host.compare_left_scroll.verticalScrollBar().maximum(), 0)
        self.assertEqual(host.compare_left_scroll.horizontalScrollBar().maximum(), 0)
        host.close()

    def test_radar_load_matches_visualization_flow_and_auto_maps_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            data_path = os.path.join(directory, 'RADAR.txt')
            columns_path = os.path.join(directory, 'RADAR列名.txt')
            np.savetxt(data_path, np.arange(60, dtype=float).reshape(10, 6))
            with open(columns_path, 'w', encoding='utf-8') as handle:
                handle.write('时间\n目标距离\n目标速度\n目标俯仰角\n目标方位角\n方位角速度\n')

            host = TruthReviewHost()
            truth_time = np.arange(10, dtype=float)
            host.compare_truth_df = pd.DataFrame({
                f'列--{index + 1}': values
                for index, values in enumerate([
                    truth_time, np.zeros(10), np.zeros(10), np.zeros(10),
                    np.arange(10), np.arange(10), np.arange(10), np.arange(10),
                ])
            })
            with patch(
                'radar_tool.compare_analysis.QFileDialog.getOpenFileName',
                return_value=(data_path, ''),
            ):
                host.load_compare_test_data()

            self.assertEqual(host.compare_meta_filepath, columns_path)
            self.assertEqual(
                list(host.compare_test_df.columns),
                ['时间', '目标距离', '目标速度', '目标俯仰角', '目标方位角', '方位角速度'],
            )
            expected = {
                'distance': '目标距离', 'speed': '目标速度',
                'azimuth': '目标方位角', 'elevation': '目标俯仰角',
            }
            for key, column in expected.items():
                widgets = host.compare_mapping_widgets[key]
                self.assertEqual(widgets['radar'].currentData(), column)
                self.assertEqual(
                    widgets['enabled'].isChecked(), True,
                )
            host.close()

    def test_large_radar_load_runs_in_background(self):
        with tempfile.TemporaryDirectory() as directory:
            data_path = os.path.join(directory, 'RADAR.txt')
            np.savetxt(data_path, np.arange(60, dtype=float).reshape(10, 6))
            host = TruthReviewHost()
            release_loader = threading.Event()

            def delayed_loader(filepath):
                release_loader.wait(2)
                return _load_compare_radar_payload(filepath)

            with patch(
                'radar_tool.compare_data.ASYNC_COMPARE_LOAD_BYTES', 0
            ), patch(
                'radar_tool.compare_analysis.QFileDialog.getOpenFileName',
                return_value=(data_path, ''),
            ), patch(
                'radar_tool.compare_data._load_compare_radar_payload',
                side_effect=delayed_loader,
            ):
                host.load_compare_test_data()
                self.assertIsNotNone(host._compare_load_thread)
                release_loader.set()
                self._wait_for_compare_file_load(host)

            self.assertEqual(len(host.compare_test_df), 10)
            host.close()

    def test_only_checked_distance_is_analyzed(self):
        host = TruthReviewHost()
        radar_time = np.arange(100, dtype=float) * 0.128
        truth_time = np.arange(50, dtype=float) * 0.256
        host.compare_test_df = pd.DataFrame({
            '目标距离': 100.0 + np.sin(radar_time),
            '目标速度': np.cos(radar_time),
            '目标方位角': np.sin(radar_time),
            '目标俯仰角': np.cos(radar_time),
        })
        host.compare_truth_df = pd.DataFrame({
            '时间': truth_time,
            '距离': 100.0 + np.sin(truth_time),
            '速度': np.cos(truth_time),
            '方位角': np.sin(truth_time),
            '俯仰角': np.cos(truth_time),
        })
        host._refresh_compare_column_combos()
        for key in ('speed', 'azimuth', 'elevation'):
            widgets = host.compare_mapping_widgets[key]
            widgets['enabled'].setChecked(False)

        self._run_two_stages(host)

        self.assertEqual(
            list(host.compare_last_result.columns),
            [
                'radar_sample_index', 'paired_sample_kept', 'radar_distance',
                'gps_aligned_distance', 'error_distance',
            ],
        )
        self.assertEqual(set(host.compare_last_metrics['metrics']), {'distance'})
        self.assertEqual(host.table_cmp_metrics.rowCount(), 1)
        host.close()

    def test_additional_outlier_settings_accept_all_enabled_non_reference_metrics(self):
        host = TruthReviewHost()
        sample = np.arange(20, dtype=float)
        host.compare_test_df = pd.DataFrame({
            '目标距离': sample,
            '目标速度': sample * 0.5,
            '目标方位角': sample * 0.2,
            '目标俯仰角': sample * 0.1,
        })
        host.compare_truth_df = pd.DataFrame({
            '时间': sample * 0.128,
            '距离': sample,
            '速度': sample * 0.5,
            '方位角': sample * 0.2,
            '俯仰角': sample * 0.1,
        })
        host._refresh_compare_column_combos()

        self.assertEqual(host.combo_cmp_reference.currentData(), 'distance')
        self.assertTrue(host.btn_cmp_outlier_dimensions.isEnabled())
        self.assertEqual(host.lbl_cmp_outlier_dimensions.text(), '备选: 未启用')
        with patch(
            'radar_tool.compare_analysis.QDialog.exec_', return_value=0
        ):
            host.configure_compare_outlier_dimensions()
        host._set_compare_additional_outlier_settings({
            'speed': {'enabled': True, 'threshold': 1.5},
            'azimuth': {'enabled': True, 'threshold': 2.5},
            'elevation': {'enabled': True, 'threshold': 0.0},
        })
        self.assertEqual(
            [item['key'] for item in host._selected_compare_additional_outlier_dimensions()],
            ['speed', 'azimuth', 'elevation'],
        )
        self.assertIn('速度', host.lbl_cmp_outlier_dimensions.text())
        self.assertIn('方位角', host.lbl_cmp_outlier_dimensions.text())
        self.assertIn('俯仰角', host.lbl_cmp_outlier_dimensions.text())
        self.assertEqual(host.spin_cmp_outlier_threshold.suffix(), ' m')
        host.close()

    def test_raw_plot_uses_irregular_gps_timestamps(self):
        host = TruthReviewHost()
        sample = np.arange(12, dtype=float)
        host.compare_test_df = pd.DataFrame({'目标距离': sample})
        host.compare_truth_df = pd.DataFrame({
            '时间': [0.0, 100.0, 101.0, 900.0, 901.0, 5000.0],
            '距离': np.arange(6, dtype=float) * 2.0,
        })
        host._refresh_compare_column_combos()
        for key in ('speed', 'azimuth', 'elevation'):
            widgets = host.compare_mapping_widgets[key]
            widgets['enabled'].setChecked(False)

        host.plot_compare_raw_data()
        axis = host.compare_figures['raw'].axes[0]
        # Radar x is relative seconds (existing rate 128 ms).
        np.testing.assert_allclose(
            axis.lines[0].get_xdata(), np.arange(12) * 0.128
        )
        # GPS x is elapsed seconds from the time column (unit=s).
        np.testing.assert_allclose(
            axis.lines[1].get_xdata(),
            np.asarray([0.0, 100.0, 101.0, 900.0, 901.0, 5000.0]),
        )
        self.assertIn('相对时间', axis.get_xlabel())
        self.assertEqual(host.combo_cmp_truth_time.currentData(), '时间')
        host.close()

    def test_radar_filter_and_range_are_applied_and_can_be_reset(self):
        host = TruthReviewHost()
        host.compare_test_df = pd.DataFrame({
            '目标距离': [-100.0, 10.0, 20.0, 30.0, 40.0, 999.0],
            '目标速度': np.arange(6, dtype=float),
        })
        host.compare_truth_df = pd.DataFrame({'距离': np.arange(10, dtype=float)})
        host._refresh_compare_column_combos()

        host.combo_cmp_filter_col.setCurrentIndex(
            host.combo_cmp_filter_col.findData('目标距离')
        )
        host.edit_cmp_filter_min.setText('0')
        host.edit_cmp_filter_max.setText('100')
        host.apply_compare_filter()
        self.assertEqual(host.compare_test_df['目标距离'].tolist(), [10.0, 20.0, 30.0, 40.0])
        self.assertEqual(len(host.compare_test_original_df), 6)
        self.assertEqual(host.lbl_cmp_stat_radar_original.text(), '雷达原始: 6 点')
        self.assertEqual(host.lbl_cmp_stat_radar_filtered.text(), '雷达过滤后: 4 点')
        self.assertEqual(
            host.lbl_cmp_stat_radar_selected.text(), '雷达过滤截取后: 4 点'
        )

        host.spin_cmp_range_start.setValue(1)
        host.spin_cmp_range_end.setValue(3)
        self.assertEqual(host._current_compare_radar_df()['目标距离'].tolist(), [10.0, 20.0])
        self.assertIn('2 / 原始 6', host.lbl_cmp_range_count.text())
        self.assertEqual(
            host.lbl_cmp_stat_radar_selected.text(), '雷达过滤截取后: 2 点'
        )

        host.plot_compare_raw_data()
        range_axis = host.compare_figures['range'].axes[0]
        np.testing.assert_array_equal(range_axis.lines[0].get_xdata(), np.arange(6))
        np.testing.assert_array_equal(range_axis.lines[1].get_xdata(), [1, 2])

        host.clear_compare_filter()
        self.assertEqual(host.compare_test_df['目标距离'].tolist(), [-100.0, 10.0, 20.0, 30.0, 40.0, 999.0])
        self.assertEqual(host.spin_cmp_range_start.value(), 1)
        self.assertEqual(host.spin_cmp_range_end.value(), 3)
        self.assertEqual(
            host.lbl_cmp_stat_radar_selected.text(), '雷达过滤截取后: 2 点'
        )
        host.close()

    def test_selected_range_controls_analysis_length(self):
        host = TruthReviewHost()
        radar = np.sin(np.arange(20, dtype=float) / 3.0)
        truth = np.sin(np.arange(10, dtype=float) * 2.0 / 3.0)
        host.compare_test_df = pd.DataFrame({'目标距离': radar})
        host.compare_truth_df = pd.DataFrame({
            '时间': np.arange(10, dtype=float) * 0.256,
            '距离': truth,
        })
        host._refresh_compare_column_combos()
        for key in ('speed', 'azimuth', 'elevation'):
            widgets = host.compare_mapping_widgets[key]
            widgets['enabled'].setChecked(False)
        host.spin_cmp_range_start.setValue(4)
        host.spin_cmp_range_end.setValue(14)

        self._run_two_stages(host)

        self.assertEqual(len(host.compare_last_result), 10)
        np.testing.assert_array_equal(
            host.compare_last_result['radar_sample_index'].to_numpy(), np.arange(10)
        )
        self.assertNotIn('aligned_time_s', host.compare_last_result.columns)
        overview_axis = host.compare_figures['overview'].axes[0]
        np.testing.assert_array_equal(overview_axis.lines[0].get_xdata(), np.arange(10))
        self.assertEqual(overview_axis.get_xlabel(), '对齐后雷达样点索引')
        alignment = host.compare_last_metrics['alignment']
        self.assertIn('query_offset_samples', alignment)
        self.assertIn('manual_offset_samples', alignment)
        self.assertNotIn('query_offset_s', alignment)
        self.assertNotIn('manual_offset_s', alignment)
        self.assertEqual(host.lbl_cmp_stat_truth_original.text(), 'GPS 插值前: 10 点')
        interpolated = host.compare_last_metrics['truth_samples_after_interpolation']
        interpolated_valid = host.compare_last_metrics[
            'truth_valid_samples_after_interpolation'
        ]
        self.assertEqual(
            host.lbl_cmp_stat_truth_aligned.text(),
            f'GPS 插值后: {interpolated} 点（有效 {interpolated_valid}）',
        )
        aligned_valid = host.compare_last_metrics['truth_valid_samples_after_alignment']
        self.assertEqual(
            host.lbl_cmp_stat_alignment_valid.text(),
            f'GPS 对齐后有效: {aligned_valid} 点',
        )
        interpolation_axis = host.compare_figures['interpolation'].axes[0]
        self.assertEqual(len(interpolation_axis.lines), 2)
        self.assertIn('GPS 时间插值后', interpolation_axis.lines[1].get_label())
        # GPS source times in seconds (256 ms cadence) and target grid (128 ms).
        np.testing.assert_allclose(
            interpolation_axis.lines[0].get_xdata(), np.arange(10) * 0.256
        )
        np.testing.assert_allclose(
            interpolation_axis.lines[1].get_xdata(), np.arange(19) * 0.128
        )
        host.close()

    def test_radar_filter_is_applied_before_alignment(self):
        host = TruthReviewHost()
        host.compare_test_df = pd.DataFrame({
            '目标距离': [-999.0, 10.0, 20.0, 30.0, 999.0],
        })
        host.compare_truth_df = pd.DataFrame({
            '时间': np.arange(3, dtype=float) * 0.128,
            '距离': [10.0, 20.0, 30.0],
        })
        host._refresh_compare_column_combos()
        for key in ('speed', 'azimuth', 'elevation'):
            host.compare_mapping_widgets[key]['enabled'].setChecked(False)
        host.combo_cmp_filter_col.setCurrentIndex(
            host.combo_cmp_filter_col.findData('目标距离')
        )
        host.edit_cmp_filter_min.setText('0')
        host.edit_cmp_filter_max.setText('100')
        host.apply_compare_filter()

        self._run_two_stages(host)

        np.testing.assert_array_equal(
            host.compare_last_result['radar_distance'].to_numpy(),
            [10.0, 20.0, 30.0],
        )
        self.assertEqual(len(host.compare_last_result), 3)

        host.spin_cmp_range_end.setValue(2)
        self.assertIsNone(host.compare_last_result)
        self.assertEqual(len(host.compare_figures['overview'].axes[0].lines), 0)
        self.assertIn('重新执行', host.txt_cmp_stats.toPlainText())
        host.close()

    def test_filter_does_not_reset_original_sample_range(self):
        host = TruthReviewHost()
        host.compare_test_df = pd.DataFrame({
            '目标距离': [-999.0, 10.0, 20.0, 30.0, 40.0, 999.0],
        })
        host.compare_truth_df = pd.DataFrame({'距离': [20.0, 30.0, 40.0]})
        host._refresh_compare_column_combos()
        host.spin_cmp_range_start.setValue(2)
        host.spin_cmp_range_end.setValue(5)
        host.combo_cmp_filter_col.setCurrentIndex(
            host.combo_cmp_filter_col.findData('目标距离')
        )
        host.edit_cmp_filter_min.setText('0')
        host.edit_cmp_filter_max.setText('100')

        host.apply_compare_filter()

        self.assertEqual(host.spin_cmp_range_start.value(), 2)
        self.assertEqual(host.spin_cmp_range_end.value(), 5)
        self.assertEqual(
            host._current_compare_radar_df()['目标距离'].tolist(),
            [20.0, 30.0, 40.0],
        )
        self.assertEqual(host.lbl_cmp_stat_radar_original.text(), '雷达原始: 6 点')
        self.assertEqual(host.lbl_cmp_stat_radar_filtered.text(), '雷达过滤后: 4 点')
        self.assertEqual(
            host.lbl_cmp_stat_radar_selected.text(), '雷达过滤截取后: 3 点'
        )
        host.close()

    def test_truth_review_shares_visualization_dataset_until_manual_load(self):
        """合并后契约：真值复核默认接入「数据绘图」当前版本，
        手动另选雷达文件后不再自动跟随。"""
        with tempfile.TemporaryDirectory() as directory:
            data_path = os.path.join(directory, 'RADAR.txt')
            columns_path = os.path.join(directory, 'RADAR列名.txt')
            np.savetxt(data_path, np.arange(40, dtype=float).reshape(10, 4))
            with open(columns_path, 'w', encoding='utf-8') as handle:
                handle.write('目标距离\n目标速度\n目标方位角\n目标俯仰角\n')

            window = MainWindow()
            visualization = window._tab_panels[0]
            visualization.load_dataset_paths([data_path])
            self._wait_for_dataset_load(visualization)

            # 打开真值复核工作区：应自动接入共享数据版本
            # 真值复核是「数据复核」单界面内的左栏「真值」页
            visualization.left_tabs.setCurrentIndex(
                visualization.TRUTH_TAB_INDEX
            )
            self.app.processEvents()
            truth = visualization.truth_panel
            self.assertIsNotNone(truth)
            self.assertIsNotNone(truth.compare_test_df)
            self.assertFalse(truth.manual_radar)
            self.assertEqual(len(truth.compare_test_df), 10)

            # 手动另选雷达文件后进入手动模式，不再跟随共享数据
            with patch(
                'radar_tool.compare_data.QFileDialog.getOpenFileName',
                return_value=(data_path, ''),
            ):
                truth.load_compare_test_data()
            self._wait_for_compare_file_load(truth)

            self.assertTrue(truth.manual_radar)
            truth.sync_shared_radar()
            self.assertTrue(truth.manual_radar)
            window.close()

    def test_truth_preprocessing_creates_versions_and_updates_input(self):
        """真值数据同样可截取/过滤（版本化），复核输入随之更新。"""
        with tempfile.TemporaryDirectory() as directory:
            truth_path = os.path.join(directory, 'GPS.txt')
            rows = 40
            sample = np.arange(rows, dtype=float)
            np.savetxt(
                truth_path,
                np.column_stack([
                    1_700_000_000.0 + sample * 0.128,
                    100.0 + sample,
                    sample * 0.5,
                ]),
            )

            window = MainWindow()
            visualization = window._tab_panels[0]
            visualization.left_tabs.setCurrentIndex(
                visualization.TRUTH_TAB_INDEX
            )
            truth = visualization.truth_panel
            self.assertIsNotNone(truth)

            with patch(
                'radar_tool.compare_data.QFileDialog.getOpenFileName',
                return_value=(truth_path, ''),
            ):
                truth.load_compare_truth_data()
            self._wait_for_compare_file_load(truth)

            store = truth.truth_store
            self.assertIsNotNone(store)
            self.assertEqual(len(store), 1)
            self.assertEqual(truth.compare_truth_df.shape[0], rows)

            # ① 截取：行 5–24 生成真值子版本
            truth.spin_truth_start.setValue(5)
            truth.spin_truth_end.setValue(24)
            truth.slice_truth_version()
            self.assertEqual(len(store), 2)
            self.assertEqual(truth.compare_truth_df.shape[0], 20)
            self.assertEqual(store.current_version_id, 'v001')
            self.assertEqual(
                store.current_version.range_start, 5,
            )

            # ② 过滤：按第 2 列（100 + 行号）数值区间再筛
            truth.combo_truth_filter_col.setCurrentIndex(1)
            truth.edit_truth_filter_min.setText('110')
            truth.filter_truth_version()
            self.assertEqual(len(store), 3)
            self.assertLess(truth.compare_truth_df.shape[0], 20)
            self.assertEqual(truth.compare_truth_df.shape[1], 3)

            # 撤销两步：回到原始版本
            truth.go_truth_root_version()
            self.assertEqual(store.current_version_id, 'v000')
            self.assertEqual(truth.compare_truth_df.shape[0], rows)

            # 版本写入真值文件自己的 image/ 目录
            image_dir = os.path.join(directory, 'image')
            self.assertTrue(
                os.path.isfile(os.path.join(image_dir, 'GPS_v000.csv'))
            )
            self.assertTrue(
                os.path.isfile(os.path.join(image_dir, 'GPS_versions.json'))
            )
            window.close()

    def test_large_truth_slice_runs_in_background(self):
        """大数据真值截取在后台写盘，界面不冻结，完成后输入随版本更新。"""
        from radar_tool import viz_version_tasks

        with tempfile.TemporaryDirectory() as directory:
            truth_path = os.path.join(directory, 'GPS_large.txt')
            sample = np.arange(40, dtype=float)
            np.savetxt(
                truth_path,
                np.column_stack([
                    1_700_000_000.0 + sample * 0.128,
                    100.0 + sample,
                ]),
            )
            window = MainWindow()
            visualization = window._tab_panels[0]
            visualization.left_tabs.setCurrentIndex(
                visualization.TRUTH_TAB_INDEX
            )
            truth = visualization.truth_panel
            with patch(
                'radar_tool.compare_data.QFileDialog.getOpenFileName',
                return_value=(truth_path, ''),
            ):
                truth.load_compare_truth_data()
            self._wait_for_compare_file_load(truth)

            store = truth.truth_store
            self.assertIsNotNone(store)
            with patch.object(
                viz_version_tasks, 'VERSION_ASYNC_CELLS', 1
            ):
                truth.spin_truth_start.setValue(5)
                truth.spin_truth_end.setValue(24)
                truth.slice_truth_version()
                self.assertTrue(truth._truth_version_busy)
                self.assertEqual(len(store), 1)

                finished = window.task_registry.wait_for_tasks(
                    window, timeout_ms=10000
                )
                self.assertTrue(finished)
                self.app.processEvents(QEventLoop.AllEvents, 50)

                self.assertFalse(truth._truth_version_busy)
                self.assertEqual(len(store), 2)
                self.assertEqual(store.current_version_id, 'v001')
                self.assertEqual(truth.compare_truth_df.shape[0], 20)
            window.close()

    def test_gps_existing_rate_is_editable_and_auto_derived_from_time_column(self):
        """GPS 现有帧率在时间列模式下也可输入，并会按时间列间隔自动推导。"""
        host = TruthReviewHost()
        self.addCleanup(host.close)
        times = np.arange(20, dtype=float) * 0.5
        dataframe = pd.DataFrame({
            '时间': times,
            '距离': np.arange(20, dtype=float) + 100.0,
        })
        host._apply_compare_truth_payload({
            'kind': 'truth', 'filepath': 'GPS.txt', 'dataframe': dataframe,
        })

        spin = host.spin_cmp_gps_existing
        self.assertTrue(spin.isEnabled())
        self.assertAlmostEqual(spin.value(), 500.0, places=3)

        # 手动修改允许保留（不被下一次普通刷新覆盖）
        spin.setValue(250.0)
        self.assertEqual(spin.value(), 250.0)

        # 切换 GPS 时间来源到帧率后仍可编辑
        source = host.combo_cmp_gps_time_source
        source.setCurrentIndex(source.findData('rate'))
        self.assertTrue(spin.isEnabled())
        spin.setValue(128.0)
        self.assertEqual(spin.value(), 128.0)

    def test_shared_version_source_indices_keep_filter_gap(self):
        """共享过滤版本时保留原始样点索引；默认范围覆盖缺口后的尾部样点。"""
        host = TruthReviewHost()
        self.addCleanup(host.close)
        indices = np.array([0, 1, 2, 5, 6, 7, 8, 9, 10, 11], dtype=np.int64)
        dataframe = pd.DataFrame({
            '距离': np.arange(len(indices), dtype=float) + 100.0,
            '速度': np.arange(len(indices), dtype=float),
        })
        host._apply_compare_radar_payload({
            'kind': 'radar',
            'filepath': '雷达.txt',
            'column_filepath': '',
            'column_names': None,
            'dataframe': dataframe,
            'source_indices': indices,
        })

        self.assertEqual(
            host._current_compare_radar_source_indices().tolist(),
            indices.tolist(),
        )
        self.assertEqual(len(host._current_compare_radar_df()), len(indices))
        # 默认“末尾”=12（最大原始索引 11 + 1），不能只按行数 10 截断尾部
        self.assertEqual(host.spin_cmp_range_end.maximum(), 12)
        self.assertEqual(
            host._current_compare_radar_df()['距离'].tolist(),
            dataframe['距离'].tolist(),
        )

    def test_truth_range_picker_fills_start_and_end_rows(self):
        """真值同样支持「图上拖选」：对话框确定后回填起止行。"""
        with tempfile.TemporaryDirectory() as directory:
            truth_path = os.path.join(directory, 'GPS_pick.txt')
            sample = np.arange(30, dtype=float)
            np.savetxt(
                truth_path,
                np.column_stack([
                    1_700_000_000.0 + sample * 0.128,
                    100.0 + sample,
                ]),
            )
            window = MainWindow()
            visualization = window._tab_panels[0]
            visualization.left_tabs.setCurrentIndex(
                visualization.TRUTH_TAB_INDEX
            )
            truth = visualization.truth_panel
            with patch(
                'radar_tool.compare_data.QFileDialog.getOpenFileName',
                return_value=(truth_path, ''),
            ):
                truth.load_compare_truth_data()
            self._wait_for_compare_file_load(truth)

            captured = {}

            class _FakeRangeDialog:
                def __init__(self, parent, *, column_name, values,
                             data_label='', start_row=1, end_row=0):
                    captured['column'] = column_name
                    captured['rows'] = len(values)
                    captured['start'] = start_row
                    captured['end'] = end_row
                    self.start_row = 7
                    self.end_row = 15

                def exec_(self):
                    return 1  # QDialog.Accepted

            with patch(
                'radar_tool.truth_review_panel.RangeSelectDialog',
                _FakeRangeDialog,
            ):
                truth.pick_truth_range_on_plot()

            self.assertEqual(captured['rows'], 30)
            self.assertEqual(
                captured['column'],
                truth.combo_truth_range_col.currentText(),
            )
            self.assertEqual(truth.spin_truth_start.value(), 7)
            self.assertEqual(truth.spin_truth_end.value(), 15)
            window.close()

    def test_complete_export_creates_named_batch_with_bilingual_csv_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            host = TruthReviewHost()
            sample = np.arange(20, dtype=float)
            host.compare_test_filepath = os.path.join(directory, 'RADAR_A.txt')
            host.compare_truth_filepath = os.path.join(directory, 'GPS_A.txt')
            utc_time = 1_700_000_000.0 + sample * 0.128
            host.compare_test_df = pd.DataFrame({
                '目标距离': 100.0 + sample,
                '目标速度': sample * 0.5,
            })
            host.compare_truth_df = pd.DataFrame({
                '时间': utc_time,
                '距离': 100.0 + sample,
                '速度': sample * 0.5,
            })
            host._refresh_compare_column_combos()
            host.compare_mapping_widgets['speed']['enabled'].setChecked(False)
            host.combo_cmp_method.setCurrentIndex(
                host.combo_cmp_method.findData('single_point')
            )
            self._run_two_stages(host)

            export_root = os.path.join(directory, '完整结果')
            os.makedirs(export_root)
            with patch(
                'radar_tool.compare_analysis.QFileDialog.getExistingDirectory',
                return_value=export_root,
            ):
                host.export_compare_result()

            batches = [
                os.path.join(export_root, name)
                for name in os.listdir(export_root)
                if os.path.isdir(os.path.join(export_root, name))
            ]
            self.assertEqual(len(batches), 1)
            batch = batches[0]
            self.assertRegex(os.path.basename(batch), r'^\d{8}_\d{6}_RADAR_A_真值复核$')
            expected_files = {
                '01_真值复核结果.csv', '02_真值复核有效配对.csv',
                '03_雷达测量数据.csv', '04_GPS原始真值数据.csv',
                '05_GPS时间插值数据.csv', '06_粗对齐结果.csv',
                '07_误差指标.csv', '08_对齐算法比较.csv',
                '00_导出元数据.json', '09_复核配置.json',
                '图件_04_粗对齐差值.png',
                '图件_05_精对齐曲线.png',
                '图件_10_大气修正量.png',
            }
            self.assertTrue(expected_files.issubset(set(os.listdir(batch))))
            self.assertFalse([
                name for name in os.listdir(export_root)
                if name.startswith('.batch.tmp-')
            ])
            with open(
                os.path.join(batch, '00_导出元数据.json'),
                encoding='utf-8',
            ) as handle:
                metadata = json.load(handle)
            self.assertEqual(metadata['version'], '2.0.1')
            self.assertEqual(metadata['schema_version'], 1)
            self.assertIn('generated_at', metadata)
            self.assertEqual(metadata['input_summary']['radar_file'], 'RADAR_A.txt')
            self.assertIn('alignment_mapping', metadata['parameters'])
            with open(
                os.path.join(batch, '09_复核配置.json'),
                encoding='utf-8',
            ) as handle:
                configuration = json.load(handle)
            self.assertEqual(
                configuration['export_metadata'],
                metadata,
            )

            final_table = pd.read_csv(
                os.path.join(batch, '01_真值复核结果.csv'), encoding='utf-8-sig'
            )
            self.assertIn('雷达距离原始(radar_distance_raw)', final_table.columns)
            self.assertIn(
                'GPS距离粗对齐(gps_distance_coarse_aligned)', final_table.columns
            )
            self.assertIn(
                'GPS距离精对齐(gps_distance_fine_aligned)', final_table.columns
            )
            self.assertIn(
                'GPS精对齐UTC时间(gps_fine_aligned_utc_time)', final_table.columns
            )
            self.assertIn('GPS UTC时间单位(gps_utc_time_unit)', final_table.columns)
            np.testing.assert_allclose(
                final_table['GPS精对齐UTC时间(gps_fine_aligned_utc_time)'],
                utc_time,
            )
            self.assertEqual(
                set(final_table['GPS UTC时间单位(gps_utc_time_unit)']), {'s'}
            )
            self.assertTrue(all('(' in column and ')' in column for column in final_table.columns))

            radar_table = pd.read_csv(
                os.path.join(batch, '03_雷达测量数据.csv'), encoding='utf-8-sig'
            )
            self.assertIn('雷达距离原始(radar_distance_raw)', radar_table.columns)
            self.assertIn(
                'GPS精对齐UTC时间(gps_fine_aligned_utc_time)', radar_table.columns
            )
            self.assertFalse(any('speed' in column for column in radar_table.columns))

            gps_raw_table = pd.read_csv(
                os.path.join(batch, '04_GPS原始真值数据.csv'), encoding='utf-8-sig'
            )
            np.testing.assert_allclose(
                gps_raw_table['GPS原始UTC时间(gps_utc_time_raw)'], utc_time
            )
            gps_interpolated_table = pd.read_csv(
                os.path.join(batch, '05_GPS时间插值数据.csv'), encoding='utf-8-sig'
            )
            np.testing.assert_allclose(
                gps_interpolated_table['GPS插值UTC时间(gps_interpolated_utc_time)'],
                utc_time,
            )
            # 05 grid is the GPS target-rate grid: index 0..m-1, step = 1000/gps_target_hz ms.
            gps_index = gps_interpolated_table[
                'GPS插值样点索引(gps_interpolated_sample_index)'
            ].to_numpy()
            np.testing.assert_array_equal(gps_index, np.arange(len(gps_index)))
            time_ms = gps_interpolated_table[
                'GPS插值相对时间毫秒(gps_interpolated_time_ms)'
            ].to_numpy()
            if len(time_ms) > 1:
                step_ms = float(np.median(np.diff(time_ms)))
                self.assertAlmostEqual(step_ms, 1000.0 / (1000.0 / 128.0), places=6)
            # Dual-rate configuration is recorded in export metadata.
            rate_cfg = metadata['parameters']['rate_configuration']
            self.assertAlmostEqual(rate_cfg['radar_target_hz'], 1000.0 / 128.0)
            self.assertAlmostEqual(rate_cfg['gps_target_hz'], 1000.0 / 128.0)
            self.assertEqual(rate_cfg['gps_time_source'], 'column')
            self.assertEqual(rate_cfg['interpolation'], 'linear')
            # 03 carries radar relative time seconds.
            radar_table = pd.read_csv(
                os.path.join(batch, '03_雷达测量数据.csv'), encoding='utf-8-sig'
            )
            self.assertIn('雷达相对时间秒(radar_relative_time_s)', radar_table.columns)
            host.close()

    def test_rate_mode_export_writes_nan_utc_columns(self):
        """GPS 时间来源=帧率: all *_utc_time columns must be NaN in the batch."""
        with tempfile.TemporaryDirectory() as directory:
            host = TruthReviewHost()
            sample = np.arange(20, dtype=float)
            host.compare_test_filepath = os.path.join(directory, 'RADAR_R.txt')
            host.compare_truth_filepath = os.path.join(directory, 'GPS_R.txt')
            host.compare_test_df = pd.DataFrame({
                '目标距离': 100.0 + sample,
                '目标速度': sample * 0.5,
            })
            host.compare_truth_df = pd.DataFrame({
                # Column exists but must be ignored in rate mode.
                '时间': 1_700_000_000.0 + sample * 0.256,
                '距离': 100.0 + sample,
                '速度': sample * 0.5,
            })
            host._refresh_compare_column_combos()
            host.compare_mapping_widgets['speed']['enabled'].setChecked(False)
            host.combo_cmp_method.setCurrentIndex(
                host.combo_cmp_method.findData('single_point')
            )
            host.combo_cmp_gps_time_source.setCurrentIndex(
                host.combo_cmp_gps_time_source.findData('rate')
            )
            host.spin_cmp_gps_existing.setValue(256.0)  # ms → 0.256 s cadence
            host.spin_cmp_radar_existing.setValue(128.0)
            host.spin_cmp_radar_target.setValue(128.0)
            host.spin_cmp_gps_target.setValue(128.0)
            self._run_two_stages(host)
            self.assertEqual(
                host.compare_last_metrics['gps_time_source'], 'rate'
            )

            export_root = os.path.join(directory, '完整结果')
            os.makedirs(export_root)
            with patch(
                'radar_tool.compare_analysis.QFileDialog.getExistingDirectory',
                return_value=export_root,
            ):
                host.export_compare_result()

            batches = [
                os.path.join(export_root, name)
                for name in os.listdir(export_root)
                if os.path.isdir(os.path.join(export_root, name))
            ]
            self.assertEqual(len(batches), 1)
            batch = batches[0]
            final_table = pd.read_csv(
                os.path.join(batch, '01_真值复核结果.csv'), encoding='utf-8-sig'
            )
            self.assertTrue(
                final_table['GPS精对齐UTC时间(gps_fine_aligned_utc_time)'].isna().all()
            )
            self.assertTrue(
                final_table['GPS粗对齐UTC时间(gps_coarse_aligned_utc_time)'].isna().all()
            )
            gps_raw_table = pd.read_csv(
                os.path.join(batch, '04_GPS原始真值数据.csv'), encoding='utf-8-sig'
            )
            self.assertTrue(
                gps_raw_table['GPS原始UTC时间(gps_utc_time_raw)'].isna().all()
            )
            gps_interp_table = pd.read_csv(
                os.path.join(batch, '05_GPS时间插值数据.csv'), encoding='utf-8-sig'
            )
            self.assertTrue(
                gps_interp_table['GPS插值UTC时间(gps_interpolated_utc_time)'].isna().all()
            )
            with open(
                os.path.join(batch, '00_导出元数据.json'), encoding='utf-8'
            ) as handle:
                metadata = json.load(handle)
            self.assertEqual(
                metadata['parameters']['rate_configuration']['gps_time_source'],
                'rate',
            )
            host.close()

    def test_export_zero_five_grid_uses_gps_target_not_radar_cadence(self):
        """Discriminating: GPS target 50 Hz ≠ radar target 100 Hz → 05 step = 20 ms."""
        with tempfile.TemporaryDirectory() as directory:
            host = TruthReviewHost()
            duration_s = 1.0
            radar_existing_hz = 1.0 / 0.128
            n_radar = int(duration_s * radar_existing_hz) + 1
            radar_t = np.arange(n_radar, dtype=float) / radar_existing_hz
            signal = lambda t: 100.0 + np.sin(2 * np.pi * 0.5 * t)
            host.compare_test_filepath = os.path.join(directory, 'RADAR_D.txt')
            host.compare_truth_filepath = os.path.join(directory, 'GPS_D.txt')
            host.compare_test_df = pd.DataFrame({'目标距离': signal(radar_t)})
            gps_t = np.arange(0.0, duration_s + 1e-9, 0.256)
            host.compare_truth_df = pd.DataFrame({
                '时间': gps_t,
                '距离': signal(gps_t),
            })
            host._refresh_compare_column_combos()
            for key in ('speed', 'azimuth', 'elevation'):
                host.compare_mapping_widgets[key]['enabled'].setChecked(False)
            host.combo_cmp_method.setCurrentIndex(
                host.combo_cmp_method.findData('single_point')
            )
            # ms units: radar target 100 Hz → 10 ms; GPS target 50 Hz → 20 ms.
            host.spin_cmp_radar_target.setValue(10.0)
            host.spin_cmp_gps_target.setValue(20.0)
            self._run_two_stages(host)
            summary = host.compare_last_metrics
            self.assertAlmostEqual(summary['radar_target_hz'], 100.0)
            self.assertAlmostEqual(summary['gps_target_hz'], 50.0)

            export_root = os.path.join(directory, '完整结果')
            os.makedirs(export_root)
            with patch(
                'radar_tool.compare_analysis.QFileDialog.getExistingDirectory',
                return_value=export_root,
            ):
                host.export_compare_result()

            batches = [
                os.path.join(export_root, name)
                for name in os.listdir(export_root)
                if os.path.isdir(os.path.join(export_root, name))
            ]
            self.assertEqual(len(batches), 1)
            batch = batches[0]
            gps_interp = pd.read_csv(
                os.path.join(batch, '05_GPS时间插值数据.csv'), encoding='utf-8-sig'
            )
            index = gps_interp[
                'GPS插值样点索引(gps_interpolated_sample_index)'
            ].to_numpy()
            np.testing.assert_array_equal(index, np.arange(len(index)))
            time_ms = gps_interp[
                'GPS插值相对时间毫秒(gps_interpolated_time_ms)'
            ].to_numpy()
            self.assertGreater(len(time_ms), 1)
            step_ms = float(np.median(np.diff(time_ms)))
            # GPS target 50 Hz → 20 ms; radar target would be 10 ms.
            self.assertAlmostEqual(step_ms, 20.0, places=6)
            self.assertNotAlmostEqual(step_ms, 10.0, places=6)
            # Radar-side relative time on 01 uses radar target cadence (10 ms).
            final_table = pd.read_csv(
                os.path.join(batch, '01_真值复核结果.csv'), encoding='utf-8-sig'
            )
            radar_time = final_table[
                '雷达相对时间秒(radar_relative_time_s)'
            ].to_numpy()
            self.assertGreater(len(radar_time), 1)
            radar_step_s = float(np.median(np.diff(radar_time)))
            self.assertAlmostEqual(radar_step_s, 0.01, places=6)
            with open(
                os.path.join(batch, '00_导出元数据.json'), encoding='utf-8'
            ) as handle:
                metadata = json.load(handle)
            rate_cfg = metadata['parameters']['rate_configuration']
            self.assertAlmostEqual(rate_cfg['radar_target_hz'], 100.0)
            self.assertAlmostEqual(rate_cfg['gps_target_hz'], 50.0)
            host.close()

    def test_rate_unit_toggle_converts_between_ms_and_hz(self):
        host = TruthReviewHost()
        self.assertEqual(host.combo_cmp_rate_unit.currentData(), 'ms')
        self.assertAlmostEqual(host.spin_cmp_radar_existing.value(), 128.0)
        host.combo_cmp_rate_unit.setCurrentIndex(
            host.combo_cmp_rate_unit.findData('Hz')
        )
        self.assertAlmostEqual(host.spin_cmp_radar_existing.value(), 1000.0 / 128.0, places=6)
        self.assertAlmostEqual(host.spin_cmp_gps_target.value(), 1000.0 / 128.0, places=6)
        self.assertEqual(host.spin_cmp_radar_existing.suffix(), ' Hz')
        host.spin_cmp_radar_existing.setValue(10.0)
        self.assertAlmostEqual(host._compare_rate_to_hz(host.spin_cmp_radar_existing), 10.0)
        host.combo_cmp_rate_unit.setCurrentIndex(
            host.combo_cmp_rate_unit.findData('ms')
        )
        self.assertAlmostEqual(host.spin_cmp_radar_existing.value(), 100.0, places=6)
        self.assertAlmostEqual(host._compare_rate_to_hz(host.spin_cmp_radar_existing), 10.0)
        host.close()

    def test_gps_time_source_rate_disables_column_and_runs_without_it(self):
        host = TruthReviewHost()
        radar_time = np.arange(60, dtype=float) * 0.128
        truth_idx = np.arange(30, dtype=float)
        host.compare_test_df = pd.DataFrame({
            '目标距离': 100.0 + np.sin(radar_time),
        })
        host.compare_truth_df = pd.DataFrame({
            # Column present but unused in rate mode.
            '时间': truth_idx * 0.256,
            '距离': 100.0 + np.sin(truth_idx * 0.256),
        })
        host._refresh_compare_column_combos()
        for key in ('speed', 'azimuth', 'elevation'):
            host.compare_mapping_widgets[key]['enabled'].setChecked(False)
        host.combo_cmp_gps_time_source.setCurrentIndex(
            host.combo_cmp_gps_time_source.findData('rate')
        )
        self.assertFalse(host.combo_cmp_truth_time.isEnabled())
        self.assertTrue(host.spin_cmp_gps_existing.isEnabled())
        host.spin_cmp_gps_existing.setValue(256.0)
        host.spin_cmp_gps_target.setValue(128.0)
        host.spin_cmp_radar_target.setValue(128.0)

        self._run_two_stages(host)

        summary = host.compare_last_metrics
        self.assertEqual(summary['gps_time_source'], 'rate')
        self.assertEqual(summary['gps_time_column'], '')
        self.assertAlmostEqual(summary['gps_target_hz'], 1000.0 / 128.0)
        self.assertGreater(summary['metrics']['distance']['count'], 10)
        host.close()

    def test_different_target_frequencies_end_to_end(self):
        """Radar target 100 Hz vs GPS target 50 Hz through the full panel flow."""
        host = TruthReviewHost()
        duration_s = 1.5
        radar_existing_hz = 1.0 / 0.128
        n_radar = int(duration_s * radar_existing_hz) + 1
        radar_t = np.arange(n_radar, dtype=float) / radar_existing_hz
        signal = lambda t: 100.0 + np.sin(2 * np.pi * 0.4 * t)
        host.compare_test_df = pd.DataFrame({'目标距离': signal(radar_t)})
        gps_t = np.arange(0.0, duration_s + 1e-9, 0.256)
        host.compare_truth_df = pd.DataFrame({
            '时间': gps_t,
            '距离': signal(gps_t),
        })
        host._refresh_compare_column_combos()
        for key in ('speed', 'azimuth', 'elevation'):
            host.compare_mapping_widgets[key]['enabled'].setChecked(False)
        host.combo_cmp_method.setCurrentIndex(
            host.combo_cmp_method.findData('single_point')
        )
        # Default unit is ms: 100 Hz → 10 ms, 50 Hz → 20 ms; GPS existing
        # default 256 ms matches the 0.256 s source cadence.
        host.spin_cmp_radar_target.setValue(10.0)
        host.spin_cmp_gps_target.setValue(20.0)

        self._run_two_stages(host)

        summary = host.compare_last_metrics
        self.assertAlmostEqual(summary['radar_target_hz'], 100.0)
        self.assertAlmostEqual(summary['gps_target_hz'], 50.0)
        result = host.compare_last_result
        expected_rows = int(np.floor(radar_t[-1] * 100.0)) + 1
        self.assertEqual(len(result), expected_rows)
        # Same underlying signal → small residual after time-domain alignment.
        self.assertLess(summary['metrics']['distance']['rmse'], 0.08)
        host.close()

    def test_atmosphere_correction_site_preset_and_invalidation(self):
        host = TruthReviewHost()
        sample = np.arange(20, dtype=float)
        radar_time = sample * 0.128
        delay = 276.77e-6 * 10_000.0  # appendix-B N at 1 km × 10 km
        truth_distance = 10_000.0 + 20.0 * np.sin(radar_time)
        host.compare_test_df = pd.DataFrame({
            '本地测距': truth_distance + delay,
        })
        host.compare_truth_df = pd.DataFrame({
            '时间': 1_700_000_000.0 + radar_time,
            '距离': truth_distance,
        })
        host._refresh_compare_column_combos()
        host.combo_cmp_method.setCurrentIndex(
            host.combo_cmp_method.findData('single_point')
        )
        host.check_cmp_atmo_enabled.setChecked(True)
        host.combo_cmp_atmo_site.setCurrentIndex(
            host.combo_cmp_atmo_site.findData('北京')
        )
        self.assertEqual(host.spin_cmp_atmo_altitude.value(), 44.0)
        host.spin_cmp_atmo_altitude.setValue(0.0)
        host.combo_cmp_atmo_model.setCurrentIndex(
            host.combo_cmp_atmo_model.findData('refractivity_at_target')
        )
        host.spin_cmp_atmo_target_altitude.setValue(1000.0)

        self._run_two_stages(host)

        summary = host.compare_last_metrics
        atmosphere = summary['atmosphere_correction']
        self.assertTrue(atmosphere['enabled'])
        self.assertEqual(atmosphere['site_altitude_m'], 0.0)
        self.assertEqual(atmosphere['target_altitude_m'], 1000.0)
        self.assertAlmostEqual(atmosphere['n_site'], 318.82, places=2)
        self.assertLess(
            abs(summary['metrics']['distance']['mean_error']), 0.05
        )
        self.assertIn('atmosphere_delay_distance', host.compare_last_result)
        self.assertIsNotNone(host.compare_last_result)
        self.assertIn('atmosphere', host.compare_figures)
        self.assertTrue(
            host.compare_figures['atmosphere'].axes
            and host.compare_figures['atmosphere'].axes[0].lines
        )
        tables = host._build_compare_export_tables()
        final_table = tables['01_真值复核结果.csv']
        radar_table = tables['03_雷达测量数据.csv']
        self.assertIn('大气时延修正量(atmosphere_delay_distance_m)', final_table.columns)
        self.assertIn(
            '雷达距离大气修正后(radar_distance_atmosphere_corrected)',
            radar_table.columns,
        )

        # Changing a site preset updates altitude/model info and invalidates
        # both coarse and fine results because atmosphere is applied pre-align.
        host.combo_cmp_atmo_site.setCurrentIndex(
            host.combo_cmp_atmo_site.findData('拉萨')
        )
        self.assertEqual(host.spin_cmp_atmo_altitude.value(), 3650.0)
        self.assertIn('N≈', host.lbl_cmp_atmo_info.text())
        self.assertIsNone(host.compare_last_result)
        self.assertIsNone(host.compare_coarse_mapping)
        host.close()


class MetricColumnMatchingTests(unittest.TestCase):
    def test_angle_columns_do_not_match_angular_velocity(self):
        columns = ['目标距离', '目标速度', '方位角速度', '俯仰角速度', '目标方位角', '目标俯仰角']
        self.assertEqual(find_metric_column(columns, 'distance'), '目标距离')
        self.assertEqual(find_metric_column(columns, 'speed'), '目标速度')
        self.assertEqual(find_metric_column(columns, 'azimuth'), '目标方位角')
        self.assertEqual(find_metric_column(columns, 'elevation'), '目标俯仰角')

    def test_local_ranging_column_is_recognised_as_radar_distance(self):
        self.assertEqual(
            find_metric_column(['本地测距'], 'distance'), '本地测距'
        )
        self.assertEqual(
            find_metric_column(['时间', '本地距离', '目标速度'], 'distance'),
            '本地距离',
        )


if __name__ == '__main__':
    unittest.main()
