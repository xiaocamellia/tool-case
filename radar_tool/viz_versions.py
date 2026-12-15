"""数据版本存储：不可变版本、父子关系与磁盘持久化。

移植自「黄陵外场挂飞试验」数据处理项目的版本工作流：每个数据文件对应
一份版本清单与若干版本 CSV，**任何预处理都只新增子版本**，原始数据与
历史分支不会被覆盖，可随时回选任意版本继续处理。

磁盘布局与旧项目保持一致，放在源数据文件同级的 ``image`` 目录下：

    <数据目录>/image/<文件主名>_versions.json     # 版本清单
    <数据目录>/image/<文件主名>_vNNN.csv         # 每个版本的完整数据

因此旧项目已经处理过的数据可以直接被本工具箱识别，反之亦然。
写盘失败（只读目录、磁盘满）不会阻断处理：版本保留在内存中并给出告警。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from pandas.api.types import is_numeric_dtype

from .input_limits import MAX_COLUMNS
from .logger import get_logger

logger = get_logger('viz_versions')

MANIFEST_FORMAT = 1
VERSION_ID_PATTERN = re.compile(r'^v\d{3,}$')


class VersionError(ValueError):
    """版本操作被拒绝（范围非法、仍有子版本、清单损坏等）。"""


class VizVersion:
    """一个不可变的数据版本及其来源信息。

    从清单恢复时 ``df`` 采用**懒加载**：只记录 CSV 路径与行/列数，
    真正访问 ``.df`` 时才读取 CSV。这样导入一个已有几十个版本的大文件，
    不必把每个版本都重新解析进内存；版本树、行数等界面信息也不需要
    先读完整份 CSV。
    """

    def __init__(
        self,
        version_id: str,
        name: str,
        parent_id: Optional[str],
        operation: str,
        df: Optional[pd.DataFrame] = None,
        range_start: Optional[int] = None,
        range_end: Optional[int] = None,
        persisted: bool = True,
        *,
        loader=None,
        row_count: Optional[int] = None,
        column_count: Optional[int] = None,
        column_names: Optional[list[str]] = None,
        indices=None,
        indices_loader=None,
    ):
        self.version_id = version_id
        self.name = name
        self.parent_id = parent_id
        self.operation = operation
        self._df = df
        self._loader = loader
        self._lock = threading.RLock()
        self._row_count = (
            int(row_count) if row_count is not None
            else (int(len(df)) if df is not None else None)
        )
        self._column_count = (
            int(column_count) if column_count is not None
            else (int(df.shape[1]) if df is not None else None)
        )
        self.range_start = range_start
        self.range_end = range_end
        self.persisted = persisted
        self._column_names = (
            [str(name) for name in column_names]
            if column_names is not None else None
        )
        self._source_indices = None
        self._indices_loader = indices_loader
        if indices is not None:
            if self._row_count is not None:
                self._source_indices = _normalize_source_indices(
                    indices, self._row_count
                )
            else:
                self._source_indices = np.asarray(indices)

    @property
    def is_loaded(self) -> bool:
        """数据是否已经在内存中（懒加载版本在首次访问 ``df`` 前为 False）。"""
        return self._df is not None

    @property
    def df(self) -> pd.DataFrame:
        if self._df is None:
            with self._lock:
                if self._df is None:
                    loader = self._loader
                    if loader is None:
                        raise VersionError(
                            f'版本 {self.version_id} 的数据未加载。'
                        )
                    frame = loader()
                    self._df = frame
                    self._loader = None
                    self._row_count = int(len(frame))
                    self._column_count = int(frame.shape[1])
                    self._column_names = [
                        str(name) for name in frame.columns
                    ]
        return self._df

    @property
    def row_count(self) -> int:
        if self._row_count is None:
            return int(len(self.df))
        return self._row_count

    @property
    def column_count(self) -> int:
        if self._column_count is None:
            return int(self.df.shape[1])
        return self._column_count

    @property
    def columns(self) -> list[str]:
        if self._column_names is not None:
            return list(self._column_names)
        names = [str(name) for name in self.df.columns]
        self._column_names = names
        return list(names)

    @property
    def source_indices(self) -> np.ndarray:
        """该版本每一行在源数据文件中的原始样点索引（用于保留过滤缺口）。"""
        if self._source_indices is None:
            with self._lock:
                if self._source_indices is None:
                    loader = self._indices_loader
                    if loader is not None:
                        values = loader()
                        self._indices_loader = None
                        self._source_indices = _normalize_source_indices(
                            values, self.row_count
                        )
                    else:
                        # 旧版本清单没有索引 sidecar：退化为连续行号。
                        self._source_indices = np.arange(
                            self.row_count, dtype=np.int64
                        )
        return self._source_indices


def _stat(path: Optional[Path]) -> Optional[tuple[int, int]]:
    if path is None:
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    return int(stat.st_size), int(stat.st_mtime_ns)


def _normalize_frame(frame) -> pd.DataFrame:
    """校验并归一化待入版本的数据：二维、至少一行、列名唯一且为数值列。"""
    if not isinstance(frame, pd.DataFrame):
        raise VersionError('版本数据必须是表格（DataFrame）。')
    if frame.shape[0] == 0:
        raise VersionError('版本中没有数据行，无法创建版本。')
    if frame.shape[1] == 0:
        raise VersionError('版本中没有数据列，无法创建版本。')
    if frame.shape[1] > MAX_COLUMNS:
        raise VersionError(
            f'版本列数超限：允许 0~{MAX_COLUMNS} 列，当前 {frame.shape[1]} 列。'
        )

    names = []
    for index, name in enumerate(frame.columns):
        text = str(name).strip() or f'列--{index + 1}'
        names.append(text)
    if len(set(names)) != len(names):
        raise VersionError('版本数据存在重复列名，无法保存。')

    for column, dtype in zip(names, frame.dtypes):
        if not is_numeric_dtype(dtype):
            raise VersionError(
                f'列「{column}」不是数值列，当前版本只接受数值数据。'
            )

    # 加载器给出的表通常已经是 float64 + RangeIndex：只做浅拷贝改列名，
    # 不再整表 copy + astype 两遍（几百 MB 文件可省下秒级时间与一份内存）。
    all_float64 = all(dtype == np.float64 for dtype in frame.dtypes)
    canonical_index = (
        isinstance(frame.index, pd.RangeIndex)
        and frame.index.start == 0
        and frame.index.step == 1
        and frame.index.stop == len(frame)
    )
    data = frame.copy(deep=False)
    data.columns = names
    if not all_float64:
        data = data.astype('float64')
    if not canonical_index:
        data = data.reset_index(drop=True)
    return data


def _lazy_version_loader(csv_path: Path, version_id: str):
    """返回按需读取版本 CSV 的闭包；读取失败时抛出可读的版本错误。"""

    def load() -> pd.DataFrame:
        try:
            return _read_version_csv(csv_path)
        except VersionError:
            raise
        except Exception as exc:
            raise VersionError(
                f'版本 {version_id} 数据无法读取：{csv_path.name}'
            ) from exc

    return load


def _normalize_source_indices(values, count: int) -> np.ndarray:
    """校验版本对应的原始数据行号数组。"""
    array = np.asarray(values)
    if array.ndim != 1:
        raise VersionError('版本原始样点索引必须是一维数组。')
    if len(array) != int(count):
        raise VersionError(
            f'版本原始样点索引数量与数据行数不一致：'
            f'{len(array)} ≠ {int(count)}。'
        )
    if not np.issubdtype(array.dtype, np.integer):
        raise VersionError('版本原始样点索引必须是整数。')
    return array.astype(np.int64, copy=False)


def _read_version_indices(path: Path, version_id: str) -> np.ndarray:
    """读取版本原始样点索引 sidecar（npy，禁止 pickle）。"""
    try:
        array = np.load(path, allow_pickle=False)
    except Exception as exc:
        raise VersionError(
            f'版本 {version_id} 的原始样点索引无法读取：{path.name}'
        ) from exc
    if not isinstance(array, np.ndarray):
        raise VersionError(
            f'版本 {version_id} 的原始样点索引格式无效：{path.name}'
        )
    return array


def _lazy_indices_loader(path: Path, version_id: str):
    def load() -> np.ndarray:
        return _read_version_indices(path, version_id)

    return load


def _read_version_csv(csv_path: Path) -> pd.DataFrame:
    """读取版本 CSV（UTF-8-SIG + 表头），失败时给出明确原因。"""
    try:
        frame = pd.read_csv(
            csv_path,
            encoding='utf-8-sig',
            float_precision='round_trip',
        )
    except FileNotFoundError as exc:
        raise VersionError(f'版本数据文件不存在：{csv_path.name}') from exc
    except pd.errors.EmptyDataError as exc:
        raise VersionError(f'版本数据文件为空：{csv_path.name}') from exc
    except (OSError, UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise VersionError(f'版本数据文件无法读取：{csv_path.name}') from exc

    return _normalize_frame(frame)


class VersionStore:
    """一个数据文件的版本集合（含清单与 CSV 的读写）。"""

    def __init__(self, source_path, output_dir=None, manifest_path=None):
        self.source_path = Path(source_path).resolve()
        self.output_dir = (
            Path(output_dir)
            if output_dir is not None
            else self.source_path.parent / 'image'
        )
        self.manifest_path = (
            Path(manifest_path)
            if manifest_path is not None
            else self.output_dir / f'{self.source_path.stem}_versions.json'
        )
        self.column_filepath: Optional[Path] = None
        self._versions: list[VizVersion] = []
        self._current_id = ''
        self.source_size = -1
        self.source_mtime_ns = -1
        self.names_size = -1
        self.names_mtime_ns = -1
        self.warning = ''
        self.loaded_from_manifest = False

    # ------------------------------------------------------------------
    # 对外只读视图
    # ------------------------------------------------------------------

    @property
    def versions(self) -> list[VizVersion]:
        return list(self._versions)

    @property
    def current_version_id(self) -> str:
        return self._current_id

    @property
    def current_version(self) -> Optional[VizVersion]:
        try:
            return self.get(self._current_id) if self._current_id else None
        except VersionError:
            return None

    def __len__(self) -> int:
        return len(self._versions)

    def get(self, version_id: str) -> VizVersion:
        for version in self._versions:
            if version.version_id == version_id:
                return version
        raise VersionError(f'找不到数据版本：{version_id}')

    def has(self, version_id: str) -> bool:
        return any(item.version_id == version_id for item in self._versions)

    def children(self, version_id: str) -> list[VizVersion]:
        return [
            item for item in self._versions if item.parent_id == version_id
        ]

    def tree_rows(self) -> list[tuple[VizVersion, int]]:
        """按父子关系展开版本树，返回 ``(版本, 缩进层级)``。"""
        by_parent: dict[Optional[str], list[VizVersion]] = {}
        for version in self._versions:
            by_parent.setdefault(version.parent_id, []).append(version)
        for siblings in by_parent.values():
            siblings.sort(key=lambda item: item.version_id)

        rows: list[tuple[VizVersion, int]] = []

        def walk(parent_id: Optional[str], depth: int) -> None:
            for version in by_parent.get(parent_id, []):
                rows.append((version, depth))
                walk(version.version_id, depth + 1)

        walk(None, 0)
        return rows

    # ------------------------------------------------------------------
    # 打开 / 恢复
    # ------------------------------------------------------------------

    @classmethod
    def open(cls, source_path, dataframe, column_filepath='') -> 'VersionStore':
        """打开（或新建）数据文件的版本库。

        ``dataframe`` 是刚加载的源数据，仅在需要新建根版本时使用。
        清单损坏会被隔离并重建；任何磁盘故障都降级为内存版本 + 告警。
        """
        store = cls(source_path)
        if column_filepath:
            candidate = Path(column_filepath)
            if candidate.is_file():
                store.column_filepath = candidate.resolve()

        if store.manifest_path.is_file():
            try:
                store._restore(store.manifest_path)
                store.loaded_from_manifest = True
            except (OSError, ValueError, TypeError, KeyError) as exc:
                logger.warning('版本清单无法恢复，已隔离并重建：%s', exc)
                store._quarantine_manifest()
                store._versions = []
                store._current_id = ''
                store.warning = f'版本记录无法读取，已隔离并重建：{exc}'

        if not store._versions:
            frame = _normalize_frame(dataframe)
            store._create_root(frame, '原始数据', '导入源数据文件')
        elif store._source_changed():
            frame = _normalize_frame(dataframe)
            store._create_root(
                frame, '源文件更新', '源数据或列名文件已更新，重新导入'
            )
        else:
            store._remember_source_state()
            # 只预读当前版本（界面马上要用）；其余版本保持懒加载。
            # 旧实现会把所有版本 CSV 全部解析出来，版本一多导入就成倍变慢。
            current = store.current_version
            reused_source = False
            if (
                current is not None
                and not current.is_loaded
                and current.parent_id is None
                and current._column_names is not None
                and current._row_count is not None
                and current._column_count is not None
                and len([v for v in store._versions if v.parent_id is None])
                == 1
            ):
                # 当前版本是唯一的原始版本、且源文件未变更：刚解析出的
                # 加载结果就是这份数据，不必再读取一次根版本 CSV。
                try:
                    candidate = _normalize_frame(dataframe)
                except VersionError:
                    candidate = None
                if (
                    candidate is not None
                    and len(candidate) == current._row_count
                    and candidate.shape[1] == current._column_count
                    and [str(name) for name in candidate.columns]
                    == current._column_names
                ):
                    current._df = candidate
                    current._loader = None
                    reused_source = True
            try:
                if current is not None and not reused_source:
                    current.df
            except VersionError as exc:
                logger.warning('当前版本数据无法读取，已隔离并重建：%s', exc)
                store._quarantine_manifest()
                store._versions = []
                store._current_id = ''
                store.loaded_from_manifest = False
                store.warning = f'当前版本数据无法读取，已隔离并重建：{exc}'
                frame = _normalize_frame(dataframe)
                store._create_root(frame, '原始数据', '导入源数据文件')
            else:
                try:
                    store._save_manifest()
                except OSError as exc:
                    store._note_warning(f'版本清单写入失败：{exc}')
        return store

    def _restore(self, manifest_path: Path) -> None:
        try:
            payload = json.loads(manifest_path.read_text(encoding='utf-8'))
        except json.JSONDecodeError as exc:
            raise VersionError(f'版本清单不是有效 JSON：{exc}') from exc
        if not isinstance(payload, dict):
            raise VersionError('版本清单内容无效。')
        if payload.get('format_version') != MANIFEST_FORMAT:
            raise VersionError('版本清单格式版本不受支持。')
        try:
            recorded_source = Path(payload['source_path']).resolve()
        except (KeyError, OSError, TypeError) as exc:
            raise VersionError('版本清单缺少源文件路径。') from exc
        if recorded_source != self.source_path:
            raise VersionError('版本清单与当前数据文件不匹配。')

        records = payload.get('versions')
        if not isinstance(records, list) or not records:
            raise VersionError('版本清单中没有版本记录。')

        versions: list[VizVersion] = []
        seen_ids: set[str] = set()
        for record in records:
            if not isinstance(record, dict):
                raise VersionError('版本清单包含无效记录。')
            version_id = record.get('version_id')
            if not isinstance(version_id, str) or not VERSION_ID_PATTERN.match(
                version_id
            ):
                raise VersionError(f'版本编号无效：{version_id!r}')
            if version_id in seen_ids:
                raise VersionError(f'版本编号重复：{version_id}')
            seen_ids.add(version_id)

            csv_name = record.get('csv_file')
            if (
                not isinstance(csv_name, str)
                or csv_name in ('.', '..')
                or Path(csv_name).name != csv_name
                or Path(csv_name).suffix.lower() != '.csv'
            ):
                raise VersionError(f'版本数据文件名无效：{csv_name!r}')

            csv_path = self.output_dir / csv_name
            try:
                if not csv_path.is_file():
                    raise VersionError(f'版本数据文件不存在：{csv_name}')
                with csv_path.open('r', encoding='utf-8-sig') as handle:
                    header = handle.readline()
                if not header.strip():
                    raise VersionError(f'版本数据文件为空：{csv_name}')
            except VersionError:
                raise
            except (OSError, UnicodeDecodeError) as exc:
                raise VersionError(
                    f'版本数据文件无法读取：{csv_name}'
                ) from exc
            recorded_columns = record.get('columns')
            if not (
                isinstance(recorded_columns, list)
                and all(isinstance(name, str) for name in recorded_columns)
            ):
                recorded_columns = None
            indices_name = record.get('indices_file')
            indices_loader = None
            if indices_name is not None:
                if (
                    not isinstance(indices_name, str)
                    or indices_name in ('.', '..')
                    or Path(indices_name).name != indices_name
                    or Path(indices_name).suffix.lower() != '.npy'
                ):
                    raise VersionError(
                        f'版本原始样点索引文件名无效：{indices_name!r}'
                    )
                indices_path = self.output_dir / indices_name
                if indices_path.is_file():
                    indices_loader = _lazy_indices_loader(
                        indices_path, version_id
                    )
                else:
                    self._note_warning(
                        f'版本 {version_id} 的原始样点索引文件缺失：'
                        f'{indices_name}，已退回连续样点索引。'
                    )

            versions.append(
                VizVersion(
                    version_id=version_id,
                    name=str(record.get('name') or version_id),
                    parent_id=record.get('parent_id'),
                    operation=str(record.get('operation') or ''),
                    df=None,
                    loader=_lazy_version_loader(csv_path, version_id),
                    range_start=record.get('range_start'),
                    range_end=record.get('range_end'),
                    persisted=True,
                    row_count=record.get('row_count'),
                    column_count=record.get('column_count'),
                    column_names=recorded_columns,
                    indices_loader=indices_loader,
                )
            )

        by_id = {version.version_id: version for version in versions}
        for version in versions:
            parent_id = version.parent_id
            if parent_id is not None and parent_id not in by_id:
                raise VersionError(
                    f'版本 {version.version_id} 的父版本不存在：{parent_id}'
                )
        for version in versions:
            visited = {version.version_id}
            cursor = version
            while cursor.parent_id is not None:
                if cursor.parent_id in visited:
                    raise VersionError(
                        f'版本父子关系存在环：{version.version_id}'
                    )
                visited.add(cursor.parent_id)
                cursor = by_id[cursor.parent_id]

        current_id = payload.get('current_version_id')
        if not isinstance(current_id, str) or current_id not in by_id:
            raise VersionError('版本清单的当前版本无效。')

        self._versions = versions
        self._current_id = current_id
        self.source_size = int(payload.get('source_size', -1))
        self.source_mtime_ns = int(payload.get('source_mtime_ns', -1))
        self.names_size = int(payload.get('names_size', -1))
        self.names_mtime_ns = int(payload.get('names_mtime_ns', -1))

        recorded_column_file = payload.get('column_file')
        if (
            not self.column_filepath
            and isinstance(recorded_column_file, str)
            and recorded_column_file
        ):
            candidate = Path(recorded_column_file)
            if candidate.is_file():
                self.column_filepath = candidate.resolve()

    def _quarantine_manifest(self) -> None:
        """把无法读取的清单改名留存，避免下次继续阻塞加载。"""
        stamp = time.strftime('%Y%m%d-%H%M%S')
        target = self.manifest_path.with_name(
            f'{self.manifest_path.stem}.corrupt-{stamp}.json'
        )
        try:
            os.replace(self.manifest_path, target)
        except OSError as exc:
            logger.warning('隔离损坏版本清单失败：%s', exc)

    # ------------------------------------------------------------------
    # 预处理操作（全部生成子版本）
    # ------------------------------------------------------------------

    def create_slice(
        self, parent_id: str, start_row: int, end_row: int
    ) -> VizVersion:
        """按 1 起始且包含首尾的采样行号截取。"""
        parent = self.get(parent_id)
        row_count = parent.row_count
        try:
            start_row = int(start_row)
            end_row = int(end_row)
        except (TypeError, ValueError) as exc:
            raise VersionError('起始行和结束行必须是整数。') from exc
        if not 1 <= start_row <= end_row <= row_count:
            raise VersionError(
                f'截取范围须满足 1 ≤ 起始行 ≤ 结束行 ≤ {row_count}。'
            )
        return self._create(
            name=f'截取行 {start_row}–{end_row}',
            parent_id=parent.version_id,
            operation=f'按采样行号截取 {start_row}–{end_row}',
            df=parent.df.iloc[start_row - 1:end_row],
            range_start=start_row,
            range_end=end_row,
            source_indices=parent.source_indices[start_row - 1:end_row],
        )

    def create_filter(
        self,
        parent_id: str,
        column: str,
        minimum,
        maximum,
    ) -> VizVersion:
        """按数值区间（闭区间）筛选数据行。"""
        parent = self.get(parent_id)
        mask, operation = self._filter_mask(
            parent.df, column, minimum, maximum
        )
        filtered = parent.df[mask]
        return self._create(
            name=f'筛选 {column}',
            parent_id=parent.version_id,
            operation=operation,
            df=filtered,
            source_indices=parent.source_indices[mask.to_numpy()],
        )

    @staticmethod
    def _filter_mask(frame, column, minimum, maximum):
        """返回过滤掩码与操作说明（不修改数据）。"""
        if column not in frame.columns:
            raise VersionError(f'当前版本没有列「{column}」。')

        lower = VersionStore._parse_bound(minimum, '最小值')
        upper = VersionStore._parse_bound(maximum, '最大值')
        if lower is None and upper is None:
            raise VersionError('请至少填写最小值或最大值。')
        if lower is not None and upper is not None and lower > upper:
            raise VersionError('最小值不能大于最大值。')

        mask = pd.Series(True, index=frame.index)
        if lower is not None:
            mask &= frame[column] >= lower
        if upper is not None:
            mask &= frame[column] <= upper
        if not mask.any():
            raise VersionError('筛选后没有剩余数据行，未创建版本。')
        if mask.all():
            raise VersionError('筛选没有移除任何数据行，未创建版本。')

        bounds = []
        if lower is not None:
            bounds.append(f'≥ {lower:g}')
        if upper is not None:
            bounds.append(f'≤ {upper:g}')
        return mask, f'筛选列「{column}」 {" 且 ".join(bounds)}'

    @staticmethod
    def build_filtered_frame(frame, column, minimum, maximum):
        """规划一次过滤（不落盘）：返回 ``(过滤后数据, 操作说明)``。

        面板的「先截取再筛选」需要在不创建任何版本的前提下先校验两步，
        因此把过滤规则抽成无状态函数；``create_filter`` 也复用它。
        """
        mask, operation = VersionStore._filter_mask(
            frame, column, minimum, maximum
        )
        return (
            frame[mask],
            operation,
        )

    def create_finite_rows(self, parent_id: str) -> VizVersion:
        """移除含 NaN 或无穷值的采样行。"""
        parent = self.get(parent_id)
        finite = np.isfinite(parent.df.to_numpy(dtype='float64')).all(axis=1)
        finite_mask = pd.Series(finite, index=parent.df.index)
        removed = int((~finite_mask).sum())
        if removed == 0:
            raise VersionError('当前版本没有需要移除的 NaN 或无穷值。')
        if not finite_mask.any():
            raise VersionError('移除无效值后没有剩余数据。')
        return self._create(
            name='移除无效值行',
            parent_id=parent.version_id,
            operation=f'移除含 NaN 或无穷值的采样行 {removed} 行',
            df=parent.df[finite_mask],
            source_indices=parent.source_indices[finite],
        )

    def create_columns(
        self, parent_id: str, column_names
    ) -> VizVersion:
        """只保留指定变量（按原列顺序）。"""
        parent = self.get(parent_id)
        selected = [str(name) for name in column_names]
        if not selected:
            raise VersionError('至少需要保留一个变量。')
        if len(set(selected)) != len(selected):
            raise VersionError('保留变量不能重复。')
        missing = [name for name in selected if name not in parent.df.columns]
        if missing:
            raise VersionError(f'当前版本没有这些列：{"、".join(missing)}')

        ordered = [name for name in parent.columns if name in set(selected)]
        return self._create(
            name=f'保留 {len(ordered)} 列',
            parent_id=parent.version_id,
            operation=f'保留变量：{"、".join(ordered)}',
            df=parent.df[ordered],
            source_indices=parent.source_indices,
        )

    @staticmethod
    def _parse_bound(value, label: str) -> Optional[float]:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise VersionError(f'{label}必须是数字。') from exc
        if pd.isna(number):
            return None
        return number

    # ------------------------------------------------------------------
    # 当前版本 / 删除
    # ------------------------------------------------------------------

    def set_current(self, version_id: str) -> VizVersion:
        version = self.get(version_id)
        previous = self._current_id
        self._current_id = version_id
        try:
            self._save_manifest()
        except OSError:
            self._current_id = previous
            raise
        return version

    def delete(self, version_id: str) -> Optional[str]:
        """删除没有子版本的版本；返回需要提示的清理告警（或 None）。"""
        version = self.get(version_id)
        children = self.children(version_id)
        if children:
            raise VersionError(
                f'版本 {version_id} 仍有子版本：'
                f'{", ".join(item.version_id for item in children)}。'
            )
        if len(self._versions) == 1:
            raise VersionError('至少保留一个数据版本，不能删除最后一个版本。')

        staged: Optional[Path] = None
        staged_indices: Optional[Path] = None
        indices_path = self._indices_path(version_id)
        if version.persisted:
            version_path = self._csv_path(version_id)
            if not version_path.is_file():
                raise VersionError(f'找不到版本数据文件：{version_path.name}')
            staged = version_path.with_name(f'.{version_path.name}.deleting')
            if staged.exists():
                raise VersionError(f'版本删除临时文件已存在：{staged.name}')
            if indices_path.is_file():
                staged_indices = indices_path.with_name(
                    f'.{indices_path.name}.deleting'
                )
                if staged_indices.exists():
                    raise VersionError(
                        f'版本删除临时文件已存在：{staged_indices.name}'
                    )
            try:
                os.replace(version_path, staged)
                if staged_indices is not None:
                    os.replace(indices_path, staged_indices)
            except OSError:
                if staged.exists() and not version_path.exists():
                    os.replace(staged, version_path)
                raise

        previous_versions = self._versions
        previous_current = self._current_id
        self._versions = [
            item for item in self._versions if item.version_id != version_id
        ]
        if self._current_id == version_id:
            self._current_id = (
                version.parent_id
                if version.parent_id is not None
                else self._versions[0].version_id
            )
        try:
            self._save_manifest()
        except OSError:
            self._versions = previous_versions
            self._current_id = previous_current
            if staged is not None and staged.exists():
                os.replace(staged, self._csv_path(version_id))
            if staged_indices is not None and staged_indices.exists():
                os.replace(staged_indices, indices_path)
            raise

        for leftover in (staged, staged_indices):
            if leftover is None:
                continue
            try:
                os.remove(leftover)
            except OSError as exc:
                return (
                    '版本已从清单删除，但临时文件未能清理：'
                    f'{leftover}\n{exc}'
                )
        return None

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    def _create(
        self,
        *,
        name: str,
        parent_id: Optional[str],
        operation: str,
        df: pd.DataFrame,
        range_start: Optional[int] = None,
        range_end: Optional[int] = None,
        remember_source: bool = False,
        source_indices=None,
    ) -> VizVersion:
        if parent_id is not None:
            self.get(parent_id)
        frame = _normalize_frame(df)
        if source_indices is None:
            source_indices = np.arange(len(frame), dtype=np.int64)
        version = VizVersion(
            version_id=self._next_version_id(),
            name=str(name),
            parent_id=parent_id,
            operation=str(operation),
            df=frame,
            range_start=range_start,
            range_end=range_end,
            column_names=list(frame.columns),
            indices=source_indices,
        )
        version.persisted = self._write_csv(version)
        self._versions.append(version)
        self._current_id = version.version_id
        if remember_source:
            self._remember_source_state()
        if version.persisted:
            try:
                self._save_manifest()
            except OSError as exc:
                self._note_warning(f'版本清单写入失败：{exc}')
        else:
            self._note_warning(
                '版本数据未能写入磁盘，本次处理仅保存在当前会话中。'
            )
        return version

    def _create_root(self, frame: pd.DataFrame, name: str, operation: str):
        return self._create(
            name=name,
            parent_id=None,
            operation=operation,
            df=frame,
            remember_source=True,
        )

    def _csv_path(self, version_id: str) -> Path:
        return self.output_dir / f'{self.source_path.stem}_{version_id}.csv'

    def _indices_path(self, version_id: str) -> Path:
        return self.output_dir / (
            f'{self.source_path.stem}_{version_id}.indices.npy'
        )

    def _next_version_id(self) -> str:
        numbers = [
            int(version.version_id[1:])
            for version in self._versions
            if VERSION_ID_PATTERN.match(version.version_id)
        ]
        number = max(numbers, default=-1) + 1
        version_id = f'v{number:03d}'
        while (
            self._csv_path(version_id).exists()
            or self._indices_path(version_id).exists()
        ):
            number += 1
            version_id = f'v{number:03d}'
        return version_id

    def _write_csv(self, version: VizVersion) -> bool:
        path = self._csv_path(version.version_id)
        temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
        indices_path = self._indices_path(version.version_id)
        indices_temporary = indices_path.with_name(
            f'.{indices_path.name}.{os.getpid()}.tmp'
        )
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            version.df.to_csv(
                temporary,
                index=False,
                encoding='utf-8-sig',
                na_rep='NaN',
            )
            with indices_temporary.open('wb') as handle:
                np.save(
                    handle,
                    np.asarray(version.source_indices, dtype=np.int64),
                    allow_pickle=False,
                )
            os.replace(temporary, path)
            os.replace(indices_temporary, indices_path)
            return True
        except (OSError, ValueError, TypeError) as exc:
            logger.warning('版本数据写入失败：%s', exc)
            for leftover in (temporary, indices_temporary):
                try:
                    leftover.unlink()
                except OSError:
                    pass
            return False

    def _save_manifest(self) -> None:
        # 只要有一个版本没写盘，清单就不能引用它（否则下次恢复会因
        # 缺失 CSV 判定整份清单损坏）。此时保留上一份完整清单不动。
        if not self._versions or not all(
            version.persisted for version in self._versions
        ):
            return
        self.output_dir.mkdir(parents=True, exist_ok=True)
        records = []
        for version in self._versions:
            record = {
                'version_id': version.version_id,
                'name': version.name,
                'parent_id': version.parent_id,
                'operation': version.operation,
                'range_start': version.range_start,
                'range_end': version.range_end,
                'csv_file': self._csv_path(version.version_id).name,
                'row_count': version.row_count,
                'column_count': version.column_count,
            }
            # 列名只是元数据，写入清单可避免界面显示时读取整份 CSV。
            if version._column_names is not None:
                record['columns'] = list(version._column_names)
            indices_name = self._indices_path(version.version_id).name
            if version.persisted and (
                self.output_dir / indices_name
            ).is_file():
                record['indices_file'] = indices_name
            records.append(record)
        payload = {
            'format_version': MANIFEST_FORMAT,
            'source_path': str(self.source_path),
            'source_size': self.source_size,
            'source_mtime_ns': self.source_mtime_ns,
            'names_size': self.names_size,
            'names_mtime_ns': self.names_mtime_ns,
            'column_file': (
                str(self.column_filepath) if self.column_filepath else ''
            ),
            'current_version_id': self._current_id,
            'versions': records,
        }
        temporary = self.manifest_path.with_name(
            f'.{self.manifest_path.name}.{os.getpid()}.tmp'
        )
        with temporary.open('w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        os.replace(temporary, self.manifest_path)

    def _remember_source_state(self) -> None:
        source_stat = _stat(self.source_path)
        if source_stat is not None:
            self.source_size, self.source_mtime_ns = source_stat
        names_stat = _stat(self.column_filepath)
        if names_stat is not None:
            self.names_size, self.names_mtime_ns = names_stat

    def _source_changed(self) -> bool:
        source_stat = _stat(self.source_path)
        if source_stat is None:
            return True
        if source_stat != (self.source_size, self.source_mtime_ns):
            return True
        if self.column_filepath is not None:
            names_stat = _stat(self.column_filepath)
            if names_stat is None or names_stat != (
                self.names_size,
                self.names_mtime_ns,
            ):
                return True
        return False

    def _note_warning(self, message: str) -> None:
        if not self.warning:
            self.warning = message
        logger.warning(message)


__all__ = [
    'MANIFEST_FORMAT',
    'VersionError',
    'VersionStore',
    'VizVersion',
]
