"""Tests for atomic, traceable, and injection-safe exports."""

from __future__ import annotations

import datetime
import os
import shutil
from unittest.mock import patch

import pandas as pd
import pytest

from radar_tool import (
    calibration_batch_store,
    exp_recorder,
    experiment_storage,
    experiment_word_export,
)
from radar_tool.export_safety import (
    APP_VERSION,
    BatchExportError,
    atomic_export_batch,
    build_export_metadata,
    escape_csv_cell,
    sanitize_dataframe_for_csv,
)


def test_formula_prefixes_are_escaped_in_headers_and_string_cells():
    dataframe = pd.DataFrame(
        {
            '=header': ['=formula', '+formula', '-formula', '@formula'],
            'numeric': [-1, 2, 3, 4],
        }
    )

    sanitized = sanitize_dataframe_for_csv(dataframe)

    assert escape_csv_cell('plain text') == 'plain text'
    assert list(sanitized.columns) == ["'=header", 'numeric']
    assert sanitized.iloc[:, 0].tolist() == [
        "'=formula",
        "'+formula",
        "'-formula",
        "'@formula",
    ]
    assert sanitized['numeric'].tolist() == [-1, 2, 3, 4]


def test_atomic_export_batch_publishes_only_after_writer_succeeds(tmp_path):
    target = tmp_path / 'batch'

    def writer(temporary_directory):
        output = os.path.join(temporary_directory, 'result.csv')
        with open(output, 'w', encoding='utf-8') as handle:
            handle.write('value\n1\n')

    result = atomic_export_batch(str(target), writer)

    assert result == str(target)
    assert (target / 'result.csv').is_file()
    assert not list(tmp_path.glob('.batch.tmp-*'))


def test_failed_writer_is_cleaned_and_target_is_not_published(tmp_path):
    target = tmp_path / 'batch'

    def writer(temporary_directory):
        with open(
            os.path.join(temporary_directory, 'partial.csv'),
            'w',
            encoding='utf-8',
        ) as handle:
            handle.write('partial')
        raise RuntimeError('write failed')

    with pytest.raises(BatchExportError) as error:
        atomic_export_batch(str(target), writer)

    assert '无残留文件' in str(error.value)
    assert error.value.residual_files == ()
    assert not target.exists()
    assert not list(tmp_path.glob('.batch.tmp-*'))


def test_cleanup_failure_lists_every_residual_file(tmp_path):
    target = tmp_path / 'batch'

    def writer(temporary_directory):
        nested = os.path.join(temporary_directory, 'nested')
        os.makedirs(nested)
        for filename in ('first.csv', os.path.join('nested', 'second.json')):
            with open(
                os.path.join(temporary_directory, filename),
                'w',
                encoding='utf-8',
            ) as handle:
                handle.write('residual')

    with patch(
        'radar_tool.export_safety.os.replace',
        side_effect=PermissionError('publish blocked'),
    ):
        with patch(
            'radar_tool.export_safety.shutil.rmtree',
            side_effect=PermissionError('locked'),
        ):
            with pytest.raises(BatchExportError) as error:
                atomic_export_batch(str(target), writer)

    assert '无法清理的残留文件' in str(error.value)
    assert 'first.csv' in str(error.value)
    assert 'second.json' in str(error.value)
    assert len(error.value.residual_files) == 2
    assert not target.exists()
    shutil.rmtree(next(tmp_path.glob('.batch.tmp-*')))


def test_export_metadata_contains_traceability_fields():
    metadata = build_export_metadata(
        input_summary={'source': 'input.csv', 'rows': 12},
        parameters={'threshold': 3},
    )

    assert metadata['version'] == APP_VERSION == '2.0.0'
    assert metadata['schema_version'] == 1
    assert metadata['input_summary'] == {'source': 'input.csv', 'rows': 12}
    assert metadata['parameters'] == {'threshold': 3}
    generated_at = datetime.datetime.fromisoformat(metadata['generated_at'])
    assert generated_at.tzinfo is not None


def test_word_metadata_lines_include_version_summary_and_parameters():
    metadata = build_export_metadata(
        input_summary={'scope': 'record', 'record_count': 1},
        parameters={'report_style': '标准正式'},
    )

    lines = experiment_word_export.WordExportMixin()._export_metadata_lines(
        metadata
    )

    assert f'"version": "{APP_VERSION}"' in lines[0]
    assert '"schema_version": 1' in lines[0]
    assert '"generated_at"' in lines[0]
    assert '"scope": "record"' in lines[1]
    assert '"record_count": 1' in lines[1]
    assert '"report_style": "标准正式"' in lines[2]


def test_word_export_rejects_absolute_path_outside_managed_images_dir(tmp_path):
    managed_images = tmp_path / 'images'
    managed_images.mkdir()
    outside_image = tmp_path / 'outside.png'
    outside_image.write_bytes(b'not an image')

    with patch.object(exp_recorder, 'IMAGES_DIR', str(managed_images)):
        with pytest.raises(ValueError, match='超出允许的图片目录'):
            experiment_word_export._safe_image_path(
                str(outside_image), validate_image=False
            )


# ---------------------------------------------------------------------------
# SEC-C-06：写盘临时文件唯一化（预存 .tmp 不被覆盖、失败无残留、目标不变）
# ---------------------------------------------------------------------------


def _leftover_temps(directory, protected_names):
    return sorted(
        name
        for name in os.listdir(directory)
        if name.endswith('.tmp') and name not in protected_names
    )


def test_calibration_batch_store_ignores_preexisting_predictable_tmp(tmp_path):
    path = tmp_path / 'batch_configs.json'
    decoy = tmp_path / 'batch_configs.json.tmp'
    decoy.write_text('decoy', encoding='utf-8')
    backup_decoy = tmp_path / 'batch_configs.json.bak.tmp'
    backup_decoy.write_text('backup-decoy', encoding='utf-8')

    store = calibration_batch_store.CalibrationBatchStore(str(path))
    profile = store.list_profiles()[0]
    profile['name'] = '临时文件安全批次'
    store.save_profile(profile)

    assert decoy.read_text(encoding='utf-8') == 'decoy'
    assert backup_decoy.read_text(encoding='utf-8') == 'backup-decoy'
    assert path.is_file()
    assert (tmp_path / 'batch_configs.json.bak').is_file()
    assert _leftover_temps(
        str(tmp_path),
        {'batch_configs.json.tmp', 'batch_configs.json.bak.tmp'},
    ) == []


def test_calibration_batch_store_failure_keeps_original_and_cleans_temp(tmp_path):
    path = tmp_path / 'batch_configs.json'
    store = calibration_batch_store.CalibrationBatchStore(str(path))
    original = path.read_bytes()
    profile = store.list_profiles()[0]
    profile['name'] = '变更后名称'

    with patch(
        'radar_tool.calibration_batch_store.json.dump',
        side_effect=OSError('disk full'),
    ):
        with pytest.raises(OSError):
            store.save_profile(profile)

    assert path.read_bytes() == original
    assert _leftover_temps(str(tmp_path), {'batch_configs.json.tmp'}) == []


def test_experiment_storage_backup_ignores_preexisting_predictable_tmp(tmp_path):
    path = tmp_path / 'experiments.json'
    path.write_text('{"schema_version": 1, "projects": {}}', encoding='utf-8')
    decoy = tmp_path / 'experiments.json.bak.tmp'
    decoy.write_text('decoy', encoding='utf-8')

    result = experiment_storage._backup_valid_json(
        str(path), lambda payload: payload
    )

    assert result is True
    assert decoy.read_text(encoding='utf-8') == 'decoy'
    backup = tmp_path / 'experiments.json.bak'
    assert backup.read_bytes() == path.read_bytes()
    extra = 'experiments.json.bak.tmp'
    assert _leftover_temps(str(tmp_path), {extra}) == []


def test_experiment_storage_backup_failure_leaves_no_temp(tmp_path):
    path = tmp_path / 'experiments.json'
    path.write_text('{"schema_version": 1, "projects": {}}', encoding='utf-8')

    with patch(
        'radar_tool.experiment_storage.shutil.copy2',
        side_effect=OSError('locked'),
    ):
        with pytest.raises(OSError):
            experiment_storage._backup_valid_json(
                str(path), lambda payload: payload
            )

    assert not (tmp_path / 'experiments.json.bak').exists()
    assert _leftover_temps(str(tmp_path), set()) == []


def test_experiment_save_ignores_preexisting_predictable_tmp(tmp_path):
    decoy = tmp_path / 'experiments.json.tmp'
    decoy.write_text('decoy', encoding='utf-8')

    with patch.object(exp_recorder, 'DATA_DIR', str(tmp_path)):
        panel = exp_recorder.ExpRecorderPanel.__new__(
            exp_recorder.ExpRecorderPanel
        )
        panel.projects = {'project': {'name': 'original'}}
        ok, error = panel._save_data()

    assert (ok, error) == (True, '')
    assert decoy.read_text(encoding='utf-8') == 'decoy'
    assert (tmp_path / 'experiments.json').is_file()
    assert _leftover_temps(str(tmp_path), {'experiments.json.tmp'}) == []


def test_experiment_save_failure_keeps_original_and_cleans_temp(tmp_path):
    with patch.object(exp_recorder, 'DATA_DIR', str(tmp_path)):
        panel = exp_recorder.ExpRecorderPanel.__new__(
            exp_recorder.ExpRecorderPanel
        )
        panel.projects = {'project': {'name': 'original'}}
        assert panel._save_data() == (True, '')
        target = tmp_path / 'experiments.json'
        original = target.read_bytes()

        panel.projects = {'project': {'name': 'changed'}}
        with patch(
            'radar_tool.exp_recorder.json.dump',
            side_effect=OSError('disk full'),
        ):
            ok, error = panel._save_data()

    assert ok is False
    assert error
    assert target.read_bytes() == original
    assert _leftover_temps(str(tmp_path), {'experiments.json.tmp'}) == []
