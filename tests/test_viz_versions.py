"""数据版本存储：创建、持久化、恢复与危险输入。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from radar_tool.viz_versions import VersionError, VersionStore


def _frame(rows=6, cols=2):
    return pd.DataFrame(
        {f'c{index}': np.arange(rows, dtype=float) + index for index in range(cols)}
    )


def _source(tmp_path: Path, text='1 2\n3 4\n') -> Path:
    path = tmp_path / '样本数据.txt'
    path.write_text(text, encoding='utf-8')
    return path


def test_open_creates_root_version_and_persists(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame())

    assert len(store) == 1
    root = store.current_version
    assert root.version_id == 'v000'
    assert root.name == '原始数据'
    assert root.persisted is True
    assert (tmp_path / 'image' / '样本数据_versions.json').is_file()
    assert (tmp_path / 'image' / '样本数据_v000.csv').is_file()

    reopened = VersionStore.open(source, _frame())
    assert len(reopened) == 1
    assert reopened.loaded_from_manifest is True


def test_slice_creates_child_and_reloads_versions(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(rows=10))
    child = store.create_slice('v000', 3, 6)

    assert child.parent_id == 'v000'
    assert child.row_count == 4
    assert child.range_start == 3
    assert child.range_end == 6
    assert store.current_version_id == child.version_id
    assert [row[1] for row in store.tree_rows()] == [0, 1]

    reopened = VersionStore.open(source, _frame(rows=10))
    assert len(reopened) == 2
    assert reopened.get(child.version_id).df.equals(child.df)
    assert reopened.current_version_id == child.version_id


def test_filter_creates_version_and_rejects_noop(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(rows=10))
    child = store.create_filter('v000', 'c0', 4, 7)

    assert sorted(child.df['c0'].tolist()) == [4.0, 5.0, 6.0, 7.0]
    with pytest.raises(VersionError, match='没有移除任何数据行'):
        store.create_filter('v000', 'c0', 0, 100)
    with pytest.raises(VersionError, match='最小值不能大于最大值'):
        store.create_filter('v000', 'c0', 8, 2)


def test_build_filtered_frame_is_dry_run(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(rows=10))

    filtered, operation = store.build_filtered_frame(
        store.current_version.df, 'c0', 4, 7
    )

    assert len(filtered) == 4
    assert '筛选列「c0」' in operation
    assert len(store) == 1, '试算过滤不得创建版本'


def test_finite_rows_removes_nan_and_inf(tmp_path):
    source = _source(tmp_path)
    frame = _frame(rows=5)
    frame.loc[1, 'c0'] = np.nan
    frame.loc[3, 'c1'] = np.inf
    store = VersionStore.open(source, frame)

    child = store.create_finite_rows('v000')
    assert child.row_count == 3
    assert np.isfinite(child.df.to_numpy()).all()
    with pytest.raises(VersionError, match='没有需要移除'):
        store.create_finite_rows(child.version_id)


def test_create_columns_keeps_parent_order(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(cols=3))
    child = store.create_columns('v000', ['c2', 'c0'])

    assert child.columns == ['c0', 'c2']
    with pytest.raises(VersionError, match='至少需要保留一个变量'):
        store.create_columns('v000', [])
    with pytest.raises(VersionError, match='没有这些列'):
        store.create_columns('v000', ['不存在'])


def test_delete_only_leaf_and_keeps_one(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame())
    child = store.create_slice('v000', 1, 2)

    with pytest.raises(VersionError, match='仍有子版本'):
        store.delete('v000')
    assert store.delete(child.version_id) is None
    assert [version.version_id for version in store.versions] == ['v000']
    assert store.current_version_id == 'v000'
    with pytest.raises(VersionError, match='至少保留一个'):
        store.delete('v000')


def test_source_change_creates_new_root(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(rows=4))
    child = store.create_slice('v000', 1, 2)
    assert len(store) == 2

    source.write_text('1 2\n3 4\n5 6\n', encoding='utf-8')
    reopened = VersionStore.open(source, _frame(rows=3))

    assert len(reopened) == 3
    newest = reopened.current_version
    assert newest.parent_id is None
    assert newest.name == '源文件更新'
    assert reopened.get(child.version_id).row_count == 2


def test_corrupt_manifest_is_quarantined(tmp_path):
    source = _source(tmp_path)
    manifest = tmp_path / 'image' / '样本数据_versions.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{not json', encoding='utf-8')

    store = VersionStore.open(source, _frame())

    assert len(store) == 1
    assert store.warning
    assert list(manifest.parent.glob('*.corrupt-*.json'))


def test_manifest_rejects_path_traversal(tmp_path):
    source = _source(tmp_path)
    stats = source.stat()
    manifest = tmp_path / 'image' / '样本数据_versions.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                'format_version': 1,
                'source_path': str(source.resolve()),
                'source_size': stats.st_size,
                'source_mtime_ns': stats.st_mtime_ns,
                'names_size': -1,
                'names_mtime_ns': -1,
                'current_version_id': 'v000',
                'versions': [
                    {
                        'version_id': 'v000',
                        'name': '原始数据',
                        'parent_id': None,
                        'operation': '导入',
                        'csv_file': '../escape.csv',
                    }
                ],
            }
        ),
        encoding='utf-8',
    )

    store = VersionStore.open(source, _frame())

    assert len(store) == 1
    assert store.warning
    assert list(manifest.parent.glob('*.corrupt-*.json'))


def test_reads_legacy_manifest_without_column_file(tmp_path):
    """旧项目（仅 TXT + 列名文件）的清单应可直接恢复。"""
    source = _source(tmp_path)
    column_file = tmp_path / '样本数据列名.txt'
    column_file.write_text('甲\n乙\n', encoding='utf-8')
    image = tmp_path / 'image'
    image.mkdir()
    data = _frame(rows=4)
    data.to_csv(image / '样本数据_v000.csv', index=False, encoding='utf-8-sig')
    source_stat = source.stat()
    names_stat = column_file.stat()
    (image / '样本数据_versions.json').write_text(
        json.dumps(
            {
                'format_version': 1,
                'source_path': str(source.resolve()),
                'source_size': source_stat.st_size,
                'source_mtime_ns': source_stat.st_mtime_ns,
                'names_size': names_stat.st_size,
                'names_mtime_ns': names_stat.st_mtime_ns,
                'current_version_id': 'v000',
                'versions': [
                    {
                        'version_id': 'v000',
                        'name': '原始数据',
                        'parent_id': None,
                        'operation': '导入源文件',
                        'range_start': None,
                        'range_end': None,
                        'csv_file': '样本数据_v000.csv',
                    }
                ],
            }
        ),
        encoding='utf-8',
    )

    store = VersionStore.open(source, _frame(rows=4), str(column_file))

    assert len(store) == 1
    assert store.current_version.df.equals(data)
    assert store.loaded_from_manifest is True


def test_manifest_is_atomic_and_readable(tmp_path):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame())
    store.create_slice('v000', 1, 2)
    payload = json.loads(
        (tmp_path / 'image' / '样本数据_versions.json').read_text(encoding='utf-8')
    )
    assert payload['current_version_id'] == 'v001'
    assert payload['versions'][1]['range_start'] == 1
    assert not list((tmp_path / 'image').glob('*.tmp'))
    assert not list((tmp_path / 'image').glob('*.deleting'))


def test_manifest_skips_write_when_a_version_is_not_persisted(
    monkeypatch, tmp_path
):
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame())
    monkeypatch.setattr(store, '_write_csv', lambda _version: False)

    bad = store.create_slice('v000', 1, 2)
    assert bad.persisted is False

    payload = json.loads(
        (tmp_path / 'image' / '样本数据_versions.json').read_text(encoding='utf-8')
    )
    assert [record['version_id'] for record in payload['versions']] == ['v000']


def test_version_csv_round_trip_preserves_precision(tmp_path):
    source = _source(tmp_path)
    frame = pd.DataFrame(
        {'时间': [0.1, 1.0 / 3.0, 12345678.123456789], '值': [-0.0, 1e-12, 1e12]}
    )
    VersionStore.open(source, frame)
    reopened = VersionStore.open(source, frame)
    assert reopened.current_version.df.equals(frame)
    assert os.path.exists(tmp_path / 'image' / '样本数据_v000.csv')


def test_reopen_only_reads_current_version_until_accessed(tmp_path, monkeypatch):
    """恢复版本库不再一次解析所有版本 CSV（大数据导入的关键路径）。"""
    from radar_tool import viz_versions

    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(rows=10))
    child = store.create_slice('v000', 3, 6)

    calls = []
    original = viz_versions._read_version_csv

    def counting_read(path):
        calls.append(path.name)
        return original(path)

    monkeypatch.setattr(
        'radar_tool.viz_versions._read_version_csv', counting_read
    )

    reopened = VersionStore.open(source, _frame(rows=10))

    assert reopened.current_version_id == child.version_id
    assert calls == [f'样本数据_{child.version_id}.csv']
    parent = reopened.get('v000')
    assert parent.is_loaded is False
    assert len(parent.df) == 10
    assert calls[-1] == '样本数据_v000.csv'


def test_normalize_frame_skips_copy_when_already_float64(tmp_path):
    """已是 float64 + RangeIndex 的加载结果只浅拷贝改列名，不整表复制。"""
    from radar_tool.viz_versions import _normalize_frame

    frame = _frame(rows=5)
    frame.columns = [' 甲 ', '乙']
    normalized = _normalize_frame(frame)

    assert list(normalized.columns) == ['甲', '乙']
    assert normalized is not frame
    assert np.shares_memory(
        normalized['甲'].to_numpy(), frame[' 甲 '].to_numpy()
    )


def test_reopen_root_reuses_loaded_source_without_reading_csv(
    tmp_path, monkeypatch
):
    """当前版本是唯一根版本且源文件未变：直接复用刚加载的数据。"""
    from radar_tool import viz_versions

    source = _source(tmp_path)
    VersionStore.open(source, _frame(rows=4))
    calls = []
    original = viz_versions._read_version_csv

    def counting_read(path):
        calls.append(path.name)
        return original(path)

    monkeypatch.setattr(
        'radar_tool.viz_versions._read_version_csv', counting_read
    )

    reopened = VersionStore.open(source, _frame(rows=4))

    assert reopened.current_version.is_loaded is True
    assert calls == []


def test_filter_and_slice_keep_original_source_indices_across_reopen(tmp_path):
    """过滤掉的中间样点不会压缩时间轴：版本携带并持久化原始行号。"""
    source = _source(tmp_path)
    store = VersionStore.open(source, _frame(rows=10))
    filtered = store.create_filter('v000', 'c0', 2, 7)
    child = store.create_slice(filtered.version_id, 2, 4)

    assert filtered.source_indices.tolist() == [2, 3, 4, 5, 6, 7]
    assert child.source_indices.tolist() == [3, 4, 5]
    assert (tmp_path / 'image' / '样本数据_v001.indices.npy').is_file()

    reopened = VersionStore.open(source, _frame(rows=10))
    assert reopened.get('v001').source_indices.tolist() == [
        2, 3, 4, 5, 6, 7
    ]
    assert reopened.get('v002').source_indices.tolist() == [3, 4, 5]
    assert reopened.get('v000').source_indices.tolist() == list(range(10))

    reopened.delete('v002')
    reopened.delete('v001')
    assert not (tmp_path / 'image' / '样本数据_v001.indices.npy').exists()
    assert not (tmp_path / 'image' / '样本数据_v002.indices.npy').exists()
