"""Deterministic malformed-input and resource-boundary regression tests."""

from __future__ import annotations

import random

import pytest

from radar_tool.data_loader import read_numeric_table
from radar_tool.errors import ValidationError
from radar_tool.format_conversion import (
    FRAME_SIZE,
    FormatConversionError,
    decode_tr_amplitude_phase,
)


def test_text_file_size_limit_no_longer_blocks_data_loading(tmp_path, monkeypatch):
    """数据绘图加载链路自 V1.2.2 起取消 512 MB 文件大小上限（回归）。"""
    path = tmp_path / 'large.csv'
    path.write_text('1,2\n3,4\n', encoding='utf-8')
    monkeypatch.setattr('radar_tool.input_limits.MAX_FILE_SIZE', 4)

    table = read_numeric_table(path)
    assert table.shape == (2, 2)


def test_corrupt_xlsx_is_rejected_as_structural_error(tmp_path):
    path = tmp_path / 'broken.xlsx'
    path.write_bytes(b'PK\x03\x04not-a-real-workbook')

    with pytest.raises(ValidationError, match='结构损坏'):
        read_numeric_table(path)


@pytest.mark.parametrize('payload', [
    b'',
    b'\x00' * (FRAME_SIZE - 1),
    b'\xff' * FRAME_SIZE,
    b'\x00' * (FRAME_SIZE * 25),
])
def test_bin_decoder_rejects_known_boundary_payloads(payload):
    with pytest.raises(FormatConversionError):
        decode_tr_amplitude_phase(payload)


def test_bin_decoder_contains_deterministic_malformed_fuzz_corpus():
    random_source = random.Random(20261105)

    for _ in range(256):
        payload = bytes(
            random_source.randrange(256) for _ in range(FRAME_SIZE)
        )
        try:
            decode_tr_amplitude_phase(payload)
        except FormatConversionError:
            continue
        else:
            raise AssertionError('随机损坏的 BIN 帧不应通过严格解析')


# ---------------------------------------------------------------------------
# SEC-C-04：limits/max_file_mb 夹紧与「大文件在解析前被拦截」
# ---------------------------------------------------------------------------


def test_max_file_mb_is_clamped_to_supported_range(monkeypatch):
    import radar_tool.input_limits as limits
    from radar_tool import settings_store

    monkeypatch.setattr(limits, '_WARNED_MAX_FILE_MB', set())
    cases = [
        (0, limits.MAX_FILE_MB_MIN),
        (-5, limits.MAX_FILE_MB_MIN),
        (99999, limits.MAX_FILE_MB_MAX),
        ('not-a-number', limits.DEFAULT_MAX_FILE_MB),
    ]

    for raw, expected_mb in cases:
        monkeypatch.setattr(
            settings_store.settings,
            'get_int',
            lambda key, default=None, _raw=raw: _raw,
        )
        effective = limits._default_max_file_bytes()
        assert effective == expected_mb * 1024 * 1024
        assert effective > 0


def test_invalid_max_file_mb_logs_exactly_one_warning(monkeypatch, caplog):
    import logging

    import radar_tool.input_limits as limits
    from radar_tool import settings_store

    monkeypatch.setattr(limits, '_WARNED_MAX_FILE_MB', set())
    monkeypatch.setattr(
        settings_store.settings, 'get_int', lambda key, default=None: 0
    )

    with caplog.at_level(logging.WARNING, logger='radar_tool.input_limits'):
        limits._default_max_file_bytes()
        limits._default_max_file_bytes()

    records = [
        record
        for record in caplog.records
        if record.name == 'radar_tool.input_limits'
        and 'max_file_mb' in record.getMessage()
    ]
    assert len(records) == 1
    message = records[0].getMessage()
    assert '配置值 0 小于下限 1' in message
    assert '本次按 1 MB 生效' in message


def test_one_mb_limit_blocks_large_csv_before_parsing(tmp_path, monkeypatch):
    import pandas as pd

    import radar_tool.input_limits as limits
    from radar_tool.coord_core import Ledger

    monkeypatch.setattr(limits, 'MAX_FILE_SIZE', 1024 * 1024)
    path = tmp_path / 'big_transforms.csv'
    path.write_bytes(b'id,from,to,tx,ty,tz\n' + b'x' * (2 * 1024 * 1024))

    calls = {'count': 0}
    real_read_csv = pd.read_csv

    def counting_read_csv(*args, **kwargs):
        calls['count'] += 1
        return real_read_csv(*args, **kwargs)

    monkeypatch.setattr(pd, 'read_csv', counting_read_csv)

    with pytest.raises(limits.InputResourceError, match='超过上限 1 MB'):
        Ledger.blank().import_transforms_csv(str(path))

    assert calls['count'] == 0
