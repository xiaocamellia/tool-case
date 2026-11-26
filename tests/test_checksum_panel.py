"""Offscreen workflow tests for the checksum panel."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from radar_tool.checksum_core import ChecksumPresetStore
from radar_tool.checksum_panel import ChecksumPanel


class ChecksumPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make_panel(self):
        self._tmp = tempfile.TemporaryDirectory()
        store = ChecksumPresetStore(os.path.join(self._tmp.name, "presets.json"))
        panel = ChecksumPanel(store=store)
        return panel

    def tearDown(self):
        if getattr(self, "_tmp", None):
            self._tmp.cleanup()
            self._tmp = None

    def test_calculate_sum_hex(self):
        panel = self._make_panel()
        try:
            index = panel.algorithm_combo.findData("sum")
            self.assertGreaterEqual(index, 0)
            panel.algorithm_combo.setCurrentIndex(index)
            panel.input_base_combo.setCurrentIndex(panel.input_base_combo.findData("hex"))
            panel.output_base_combo.setCurrentIndex(panel.output_base_combo.findData("hex"))
            panel.width_spin.setValue(1)
            panel.data_edit.setPlainText("01 02 03")
            self.assertTrue(panel._calculate())
            self.assertEqual(panel.output_labels["hex"].text(), "06")
            self.assertIn("3 字节", panel.result_summary.text())
        finally:
            panel.close()

    def test_save_load_recompute_after_partial_edit(self):
        panel = self._make_panel()
        try:
            panel.algorithm_combo.setCurrentIndex(panel.algorithm_combo.findData("crc16_modbus"))
            panel.input_base_combo.setCurrentIndex(panel.input_base_combo.findData("hex"))
            panel.output_base_combo.setCurrentIndex(panel.output_base_combo.findData("hex"))
            panel.width_spin.setValue(2)
            panel.data_edit.setPlainText("01 03 00 00 00 0A")
            panel.preset_name_edit.setText("modbus-a")
            self.assertTrue(panel._calculate())
            first = panel.output_labels["hex"].text()
            self.assertTrue(panel._save_preset())

            # 载入后只改一个字节再计算
            panel.data_edit.setPlainText("01 03 00 00 00 0B")
            self.assertTrue(panel._calculate())
            second = panel.output_labels["hex"].text()
            self.assertNotEqual(first, second)

            # 清空后从方案恢复，再计算应与 first 一致
            panel._clear_data()
            panel._load_selected_preset()
            self.assertEqual(panel.data_edit.toPlainText(), "01 03 00 00 00 0A")
            self.assertTrue(panel._calculate())
            self.assertEqual(panel.output_labels["hex"].text(), first)
        finally:
            panel.close()

    def test_multi_base_output_display(self):
        panel = self._make_panel()
        try:
            panel.algorithm_combo.setCurrentIndex(panel.algorithm_combo.findData("sum"))
            panel.input_base_combo.setCurrentIndex(panel.input_base_combo.findData("dec"))
            panel.output_base_combo.setCurrentIndex(panel.output_base_combo.findData("hex"))
            panel.width_spin.setValue(1)
            panel.data_edit.setPlainText("10 20 30")
            self.assertTrue(panel._calculate())
            self.assertEqual(panel.output_labels["hex"].text(), "3C")
            self.assertEqual(panel.output_labels["dec"].text(), "60")
            self.assertEqual(panel.output_labels["oct"].text(), "074")
            self.assertEqual(panel.output_labels["bin"].text(), "00111100")
        finally:
            panel.close()

    def test_invalid_input_shows_warning(self):
        panel = self._make_panel()
        try:
            panel.algorithm_combo.setCurrentIndex(panel.algorithm_combo.findData("sum"))
            panel.input_base_combo.setCurrentIndex(panel.input_base_combo.findData("hex"))
            panel.data_edit.setPlainText("ZZ")
            with patch("radar_tool.checksum_panel.QMessageBox.warning"):
                self.assertFalse(panel._calculate())
        finally:
            panel.close()


if __name__ == "__main__":
    unittest.main()
