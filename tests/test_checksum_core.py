"""校验计算核心与方案库回归测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from radar_tool.checksum_core import (
    ALGORITHMS,
    PRESET_SCHEMA_VERSION,
    ChecksumJob,
    ChecksumPreset,
    ChecksumPresetStore,
    ValidationError,
    compute_checksum,
    format_output,
    list_algorithms,
    parse_input_bytes,
    run_checksum,
)


class ParseInputTests(unittest.TestCase):
    def test_hex_with_and_without_separators(self):
        self.assertEqual(parse_input_bytes("01 02 A0 FF", "hex"), bytes([1, 2, 0xA0, 0xFF]))
        self.assertEqual(parse_input_bytes("0102a0ff", "hex"), bytes([1, 2, 0xA0, 0xFF]))
        self.assertEqual(parse_input_bytes("0x01,0x02", "hex"), bytes([1, 2]))

    def test_dec_oct_bin_text(self):
        self.assertEqual(parse_input_bytes("1 2 255", "dec"), bytes([1, 2, 255]))
        self.assertEqual(parse_input_bytes("01 02 0377", "oct"), bytes([1, 2, 255]))
        self.assertEqual(
            parse_input_bytes("00000001 11111111", "bin"),
            bytes([1, 255]),
        )
        self.assertEqual(parse_input_bytes("AB", "text"), b"AB")

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValidationError):
            parse_input_bytes("GG", "hex")
        with self.assertRaises(ValidationError):
            parse_input_bytes("999", "dec")
        with self.assertRaises(ValidationError):
            parse_input_bytes("2", "bin")  # 非法二进制字符? 2 is invalid
        with self.assertRaises(ValidationError):
            parse_input_bytes("01", "unknown")


class AlgorithmTests(unittest.TestCase):
    def test_registry_covers_mainstream(self):
        keys = set(ALGORITHMS)
        for expected in (
            "sum",
            "xor",
            "crc8",
            "crc8_maxim",
            "crc16_modbus",
            "crc16_ccitt",
            "crc32",
            "crc32_mpeg2",
            "adler32",
            "fletcher16",
            "md5",
            "sha256",
        ):
            self.assertIn(expected, keys)
        self.assertGreaterEqual(len(list_algorithms()), 20)

    def test_crc32_known_vector(self):
        # CRC-32("123456789") = 0xCBF43926
        data = b"123456789"
        value = int.from_bytes(compute_checksum(data, "crc32", 4, "big"), "big")
        self.assertEqual(value, 0xCBF43926)

    def test_crc16_modbus_known_vector(self):
        # 常见向量：01 03 00 00 00 0A → CRC 0xCDC5（低字节先发时 UI 可选小端）
        data = bytes([0x01, 0x03, 0x00, 0x00, 0x00, 0x0A])
        value = int.from_bytes(compute_checksum(data, "crc16_modbus", 2, "big"), "big")
        self.assertEqual(value, 0xCDC5)

    def test_crc8_maxim_known_vector(self):
        # Dallas CRC8 of "123456789" is 0xA1
        value = int.from_bytes(compute_checksum(b"123456789", "crc8_maxim", 1), "big")
        self.assertEqual(value, 0xA1)

    def test_crc16_ccitt_false_known_vector(self):
        # CRC-16/CCITT-FALSE("123456789") = 0x29B1
        value = int.from_bytes(compute_checksum(b"123456789", "crc16_ccitt", 2), "big")
        self.assertEqual(value, 0x29B1)

    def test_adler32_known_vector(self):
        # Adler-32("Wikipedia") = 0x11E60398
        value = int.from_bytes(compute_checksum(b"Wikipedia", "adler32", 4), "big")
        self.assertEqual(value, 0x11E60398)

    def test_sum_and_xor_custom_width(self):
        data = bytes([0xFF, 0xFF, 0xFF])
        self.assertEqual(compute_checksum(data, "sum", 1), b"\xfd")
        self.assertEqual(compute_checksum(data, "xor", 1), b"\xff")
        self.assertEqual(compute_checksum(data, "sum", 2), b"\x02\xfd")
        self.assertEqual(compute_checksum(data, "xor", 2), b"\x00\xff")

    def test_checksum_byte_length_free_setting(self):
        data = b"hello"
        one = compute_checksum(data, "sum", 1)
        four = compute_checksum(data, "sum", 4)
        eight = compute_checksum(data, "sum", 8)
        self.assertEqual(len(one), 1)
        self.assertEqual(len(four), 4)
        self.assertEqual(len(eight), 8)
        self.assertEqual(int.from_bytes(four, "big") & 0xFF, one[0])

    def test_hash_truncated_to_requested_bytes(self):
        data = b"abc"
        digest = compute_checksum(data, "sha256", 8, "big")
        self.assertEqual(len(digest), 8)
        import hashlib

        self.assertEqual(digest, hashlib.sha256(data).digest()[:8])

    def test_endian_little(self):
        data = bytes([1, 2, 3, 4])
        big = compute_checksum(data, "sum", 2, "big")
        little = compute_checksum(data, "sum", 2, "little")
        self.assertEqual(big[::-1], little)


class RunChecksumAndOutputTests(unittest.TestCase):
    def test_multi_base_output(self):
        job = ChecksumJob(
            algorithm="sum",
            input_base="hex",
            output_base="hex",
            data_text="01 02 03",
            checksum_bytes=1,
            endian="big",
        )
        result = run_checksum(job)
        self.assertEqual(result.checksum, b"\x06")
        self.assertEqual(result.output_text, "06")
        self.assertEqual(format_output(result.checksum, "dec"), "6")
        self.assertEqual(format_output(result.checksum, "bin"), "00000110")

    def test_text_input(self):
        job = ChecksumJob(
            algorithm="sum",
            input_base="text",
            output_base="dec",
            data_text="A",
            checksum_bytes=1,
        )
        result = run_checksum(job)
        self.assertEqual(result.output_text, "65")

    def test_partial_edit_recompute(self):
        base = dict(
            algorithm="crc16_modbus",
            input_base="hex",
            output_base="hex",
            data_text="01 03 00 00 00 0A",
            checksum_bytes=2,
            endian="big",
        )
        first = run_checksum(ChecksumJob(**base))
        edited = dict(base)
        edited["data_text"] = "01 03 00 00 00 0B"
        second = run_checksum(ChecksumJob(**edited))
        self.assertNotEqual(first.checksum, second.checksum)
        self.assertEqual(first.algorithm, second.algorithm)


class PresetStoreTests(unittest.TestCase):
    def test_save_load_update_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "presets.json")
            store = ChecksumPresetStore(path)
            preset = ChecksumPreset(
                name="modbus-sample",
                algorithm="crc16_modbus",
                input_base="hex",
                output_base="hex",
                data_text="01 03 00 00 00 0A",
                checksum_bytes=2,
                endian="little",
                notes="demo",
            )
            store.upsert(preset)
            loaded = store.load_all()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].name, "modbus-sample")
            self.assertEqual(loaded[0].endian, "little")

            # 修改一部分后覆盖保存
            updated = ChecksumPreset(
                name="modbus-sample",
                algorithm="crc16_modbus",
                input_base="hex",
                output_base="dec",
                data_text="01 03 00 00 00 0B",
                checksum_bytes=2,
                endian="big",
            )
            store.upsert(updated)
            loaded = store.load_all()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].data_text, "01 03 00 00 00 0B")
            self.assertEqual(loaded[0].output_base, "dec")

            store.delete("modbus-sample")
            self.assertEqual(store.load_all(), [])

    def test_from_dict_rejects_bad_algorithm(self):
        with self.assertRaises(ValidationError):
            ChecksumPreset.from_dict(
                {
                    "name": "x",
                    "algorithm": "nope",
                    "input_base": "hex",
                    "output_base": "hex",
                    "data_text": "00",
                    "checksum_bytes": 1,
                }
            )


class PresetStoreTempFileTests(unittest.TestCase):
    """SEC-C-06：写盘临时文件唯一化（预存 .tmp 不被覆盖、失败无残留、字节格式不变）。"""

    def _preset(self):
        return ChecksumPreset(
            name="temp-safety",
            algorithm="crc16_modbus",
            input_base="hex",
            output_base="hex",
            data_text="01 03 00 00 00 0A",
            checksum_bytes=2,
            endian="big",
        )

    def _leftover_temps(self, directory, protected_name):
        return sorted(
            name
            for name in os.listdir(directory)
            if name.endswith(".tmp") and name != protected_name
        )

    def test_preexisting_predictable_tmp_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "presets.json")
            decoy = path + ".tmp"
            with open(decoy, "w", encoding="utf-8") as handle:
                handle.write("decoy")

            store = ChecksumPresetStore(path)
            store.save_all([self._preset()])

            with open(decoy, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "decoy")
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(
                    json.load(handle)["presets"][0]["name"], "temp-safety"
                )
            self.assertEqual(
                self._leftover_temps(directory, "presets.json.tmp"), []
            )

    def test_failure_keeps_original_bytes_and_leaves_no_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "presets.json")
            store = ChecksumPresetStore(path)
            store.save_all([self._preset()])
            with open(path, "rb") as handle:
                original = handle.read()

            with patch(
                "radar_tool.checksum_core.json.dump",
                side_effect=RuntimeError("disk full"),
            ):
                with self.assertRaises(RuntimeError):
                    store.save_all([self._preset()])

            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), original)
            self.assertEqual(
                self._leftover_temps(directory, "presets.json.tmp"), []
            )

    def test_saved_bytes_match_documented_format(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "presets.json")
            preset = self._preset()
            ChecksumPresetStore(path).save_all([preset])

            expected = (
                json.dumps(
                    {
                        "schema": PRESET_SCHEMA_VERSION,
                        "presets": [preset.to_dict()],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), expected)


if __name__ == "__main__":
    unittest.main()
