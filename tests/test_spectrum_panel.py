"""频谱分析面板离屏冒烟测试：加载、参数、后台计算与绘图渲染。"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox

import radar_tool.spectrum_panel as spectrum_panel_module
from radar_tool.spectrum_core import DEFAULT_PARAMS
from radar_tool.spectrum_panel import SpectrumComputeWorker, SpectrumPanel


def _write_sample_csv(path: str):
    fs = 500.0
    t = np.arange(0, 1.0, 1.0 / fs)
    y = np.sin(2 * np.pi * 40 * t)
    z = np.sin(2 * np.pi * 90 * t) + 0.2
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        fh.write('time_s,ch1,ch2\n')
        for i in range(t.size):
            fh.write(f'{t[i]!r},{y[i]!r},{z[i]!r}\n')


class SpectrumPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # 快照/恢复 spectrum 设置，避免测试污染真实用户配置
        from radar_tool.settings_store import settings
        self._settings_backup = {
            key: settings.get(f'spectrum/param/{key}', None)
            for key in DEFAULT_PARAMS
        }
        self._tmp = tempfile.TemporaryDirectory()
        self.csv_path = os.path.join(self._tmp.name, 'sample.csv')
        _write_sample_csv(self.csv_path)
        self.panel = SpectrumPanel()

    def tearDown(self):
        from radar_tool.settings_store import settings
        for key, value in self._settings_backup.items():
            if value is None:
                settings._qs.remove(f'spectrum/param/{key}')
            else:
                settings.set(f'spectrum/param/{key}', value)
        settings.sync()
        self.panel.close()
        self.panel = None
        self._tmp.cleanup()

    def test_load_dataset_populates_columns(self):
        self.panel.load_dataset_path(self.csv_path)
        self.assertEqual(self.panel.list_columns.count(), 3)
        self.assertIn('sample.csv', self.panel.lbl_dataset.text())
        item = self.panel._selected_column()
        self.assertIsNotNone(item)
        self.assertEqual(item[0], 'time_s')

    def test_large_dataset_load_runs_in_background(self):
        """大文件加载在后台线程执行，完成后列信息回到 UI。"""
        with mock.patch.object(spectrum_panel_module, '_ASYNC_LOAD_BYTES', 1):
            self.panel.load_dataset_path(self.csv_path)
            self.assertIsNotNone(self.panel._load_thread)
            deadline = 0
            while self.panel._load_thread is not None and deadline < 500:
                self.app.processEvents()
                deadline += 1
            self.assertIsNone(self.panel._load_thread)
            self.assertEqual(self.panel.list_columns.count(), 3)
            self.assertTrue(self.panel.btn_load.isEnabled())

    def test_derive_fs_from_time_column(self):
        self.panel.load_dataset_path(self.csv_path)
        idx = self.panel.combo_time_col.findData('time_s')
        self.panel.combo_time_col.setCurrentIndex(idx)
        self.panel.derive_fs_from_time()
        self.assertAlmostEqual(self.panel.spin_fs.value(), 500.0, delta=1.0)

    def test_params_roundtrip(self):
        self.panel.spin_fs.setValue(250.0)
        params = self.panel._current_params()
        self.assertEqual(params['fs'], 250.0)
        self.panel._params_widgets['nperseg'].setValue(128)
        self.panel._params_widgets['window'].setCurrentText('hamming')
        params = self.panel._current_params()
        self.panel._apply_params(params)
        self.assertEqual(self.panel._params_widgets['nperseg'].value(), 128)
        self.assertEqual(self.panel._params_widgets['window'].currentText(), 'hamming')

    def test_default_params_cover_all_widgets(self):
        for key in DEFAULT_PARAMS:
            self.assertIn(key, self.panel._current_params())

    def test_advice_renders_for_column(self):
        self.panel.load_dataset_path(self.csv_path)
        self.panel.list_columns.setCurrentRow(1)   # ch1 = 40 Hz 正弦
        self.panel.refresh_advice()
        text = self.panel.txt_advice.toPlainText()
        self.assertIn('推荐', text)
        self.assertIn('体检', text)
        self.assertTrue(self.panel._recommendations)

    def test_worker_computes_all_methods_synchronously(self):
        self.panel.load_dataset_path(self.csv_path)
        self.panel.list_columns.setCurrentRow(1)
        self.panel.spin_fs.setValue(500.0)
        requests = self.panel._build_requests(all_methods=True)
        worker = SpectrumComputeWorker(requests)
        captured = {}
        worker.succeeded.connect(lambda payload: captured.update(payload))
        worker.run()
        self.assertIn('results', captured)
        self.assertIn('fft', captured['results'])
        self.assertIn('welch', captured['results'])

    def test_render_all_with_results(self):
        self.panel.load_dataset_path(self.csv_path)
        self.panel.list_columns.setCurrentRow(1)
        self.panel.spin_fs.setValue(500.0)
        requests = self.panel._build_requests(all_methods=True)
        worker = SpectrumComputeWorker(requests)
        captured = {}
        worker.succeeded.connect(lambda payload: captured.update(payload))
        worker.run()
        self.panel._results = captured['results']
        self.panel._render_all()
        self.assertGreater(self.panel.table_peaks.rowCount(), 0)
        self.assertTrue(self.panel.txt_report.toPlainText())
        # 频谱图应含一条曲线
        ax = self.panel._figures['spectrum'].axes[0]
        self.assertGreaterEqual(len(ax.lines), 1)

    def test_run_analysis_background_thread(self):
        self.panel.load_dataset_path(self.csv_path)
        self.panel.list_columns.setCurrentRow(1)
        self.panel.spin_fs.setValue(500.0)
        self.panel.combo_method.setCurrentIndex(
            self.panel.combo_method.findData('welch'))
        self.panel.run_analysis(all_methods=False)
        deadline = 0
        while self.panel._compute_thread is not None and deadline < 300:
            self.app.processEvents()
            deadline += 1
        self.assertIsNone(self.panel._compute_thread)
        self.assertIn('welch', self.panel._results)

    def test_export_spectrum_csv(self):
        self.panel.load_dataset_path(self.csv_path)
        self.panel.list_columns.setCurrentRow(1)
        self.panel.spin_fs.setValue(500.0)
        requests = self.panel._build_requests(all_methods=False)
        worker = SpectrumComputeWorker(requests)
        captured = {}
        worker.succeeded.connect(lambda payload: captured.update(payload))
        worker.run()
        self.panel._results = captured['results']
        out = os.path.join(self._tmp.name, 'spectrum.csv')
        from PyQt5.QtWidgets import QFileDialog
        with mock.patch.object(QFileDialog, 'getSaveFileName',
                                        return_value=(out, 'CSV (*.csv)')):
            self.panel.export_spectrum_csv()
        self.assertTrue(os.path.isfile(out))
        with open(out, encoding='utf-8-sig') as fh:
            header = fh.readline().strip()
        self.assertIn('freq', header)




    def test_worker_failure_reports_real_reason_not_typeerror(self):
        worker = SpectrumComputeWorker(
            [{"method": "unknown", "y": [1.0, 2.0], "fs": 1.0}]
        )
        failed = []
        worker.failed.connect(failed.append)
        worker.run()
        self.assertTrue(failed)
        self.assertIn("未知分析方法", failed[-1])
        self.assertNotIn("TypeError", failed[-1])

    def test_load_failure_reports_real_reason_not_typeerror(self):
        messages = []
        self.panel._show_error = lambda context, message: messages.append(
            (context, message)
        )
        with mock.patch.object(
            spectrum_panel_module,
            "_load_dataset_payload",
            side_effect=OSError(13, "Permission denied", self.csv_path),
        ):
            self.panel.load_dataset_path(self.csv_path)
        self.assertTrue(messages)
        context, message = messages[-1]
        self.assertEqual(context, "加载数据文件")
        self.assertIn("加载数据文件失败", message)
        self.assertIn("Permission denied", message)
        self.assertNotIn("TypeError", message)

    def test_export_figure_failure_reports_real_reason_not_typeerror(self):
        warnings = []
        with mock.patch.object(self.panel, "_current_figure", return_value=object()), \
             mock.patch.object(
                 QFileDialog,
                 "getSaveFileName",
                 return_value=(os.path.join(self._tmp.name, "x.png"), "PNG (*.png)"),
             ), \
             mock.patch.object(
                 spectrum_panel_module,
                 "export_figure",
                 side_effect=OSError(13, "Permission denied", "x.png"),
             ), \
             mock.patch.object(
                 QMessageBox,
                 "warning",
                 lambda *args, **kwargs: warnings.append(
                     args[2] if len(args) > 2 else args
                 ),
             ):
            self.panel.export_current_figure()
        self.assertTrue(warnings)
        self.assertIn("导出失败", warnings[-1])
        self.assertIn("Permission denied", warnings[-1])
        self.assertNotIn("TypeError", warnings[-1])

    def test_export_csv_failure_reports_real_reason_not_typeerror(self):
        self.panel.load_dataset_path(self.csv_path)
        self.panel.list_columns.setCurrentRow(1)
        self.panel.spin_fs.setValue(500.0)
        requests = self.panel._build_requests(all_methods=False)
        worker = SpectrumComputeWorker(requests)
        captured = {}
        worker.succeeded.connect(lambda payload: captured.update(payload))
        worker.run()
        self.panel._results = captured["results"]
        warnings = []
        with mock.patch.object(
            QFileDialog,
            "getSaveFileName",
            return_value=(self._tmp.name, "CSV (*.csv)"),
        ), mock.patch.object(
            QMessageBox,
            "warning",
            lambda *args, **kwargs: warnings.append(args[2] if len(args) > 2 else args),
        ):
            self.panel.export_spectrum_csv()
        self.assertTrue(warnings)
        self.assertIn("导出失败", warnings[-1])
        self.assertNotIn("发生未预期错误", warnings[-1])
        self.assertNotIn("TypeError", warnings[-1])


if __name__ == '__main__':
    unittest.main()
