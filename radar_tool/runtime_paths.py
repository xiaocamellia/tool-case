"""Runtime path helpers for source and bundled executions."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile


APP_NAME = "PortableRadarToolbox"
LEGACY_DATA_NAMES = (
    '日志',
    '测向校正',
    '试验数据',
    '校验计算',
    '坐标系账本',
    '.matplotlib_cache',
)


def is_frozen() -> bool:
    """Return True when running from a frozen/bundled executable.

    - PyInstaller/cx_Freeze set ``sys.frozen``.
    - Nuitka 2.x compiles modules with a ``__compiled__`` built-in constant
      and exposes it on ``sys.modules['__main__']``; it does not set
      ``sys.frozen`` and does not set ``sys.__compiled__``.
    """
    main_module = sys.modules.get("__main__")
    return bool(
        getattr(sys, "frozen", False)
        or hasattr(main_module, "__compiled__")
        or "__compiled__" in globals()
    )


def get_bundle_root() -> str:
    if hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    if is_frozen():
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_launcher_dir() -> str:
    if is_frozen():
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_user_data_root() -> str:
    if is_frozen():
        base_dir = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base_dir, APP_NAME)
    return os.path.join(get_launcher_dir(), "var")


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def _legacy_user_data_candidates(parts: tuple[str, ...]) -> list[str]:
    """旧版布局可能的两处来源：``<launcher>/<name>``（更早）与 ``<launcher>/var/<name>``（V1.1.1 起）。"""
    launcher = get_launcher_dir()
    candidates: list[str] = []
    for path in (_safe_join(launcher, *parts), _safe_join(launcher, "var", *parts)):
        if all(os.path.abspath(path) != os.path.abspath(item) for item in candidates):
            candidates.append(path)
    return candidates


_MIGRATION_WARNING_ACTIVE = False


def _log_migration_failure(legacy: str, error: OSError) -> None:
    """记录迁移失败；防止 logger 初始化反向触发迁移造成递归。"""
    global _MIGRATION_WARNING_ACTIVE
    if _MIGRATION_WARNING_ACTIVE:
        return
    _MIGRATION_WARNING_ACTIVE = True
    message = '旧版用户数据迁移失败，已保留原目录：%s（%s）'
    try:
        from .logger import get_logger

        get_logger('runtime_paths').warning(message, legacy, type(error).__name__)
    except Exception:  # noqa: BLE001 - 日志失败不能反过来影响启动
        logging.getLogger(__name__).warning(message, legacy, type(error).__name__)
    finally:
        _MIGRATION_WARNING_ACTIVE = False


def _migrate_legacy_user_data(parts: tuple[str, ...], target: str) -> None:
    """Move first-run data from the source tree into the ignored runtime folder."""
    for legacy in _legacy_user_data_candidates(parts):
        if os.path.abspath(legacy) == os.path.abspath(target):
            continue
        if not os.path.exists(legacy) or os.path.exists(target):
            continue
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(legacy, target)
            return
        except OSError as error:
            # Keep the legacy copy if migration is blocked; never delete user data.
            # 迁移失败此前完全静默（用户只会看到空数据），这里补一条 warning 留痕；
            # 不弹窗、不改文案、不阻断启动、不删旧数据。
            _log_migration_failure(legacy, error)


def migrate_legacy_user_data() -> None:
    """Move known legacy runtime folders into ``var`` during application startup."""
    for name in LEGACY_DATA_NAMES:
        target = os.path.join(get_user_data_root(), name)
        _migrate_legacy_user_data((name,), target)


def _validate_path_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    normalized = tuple(str(part) for part in parts)
    for part in normalized:
        if not part or part in {".", ".."}:
            raise ValueError("path component must be a non-empty relative name")
        if "\x00" in part or "/" in part or "\\" in part:
            raise ValueError("path component must not contain separators")
        if os.path.isabs(part) or os.path.splitdrive(part)[0]:
            raise ValueError("path component must be relative")
    return normalized


def _safe_join(root: str, *parts: str) -> str:
    normalized_parts = _validate_path_parts(parts)
    root_path = os.path.abspath(root)
    target = os.path.abspath(os.path.join(root_path, *normalized_parts))
    root_real = os.path.realpath(root_path)
    target_real = os.path.realpath(target)
    if os.path.commonpath([root_real, target_real]) != root_real:
        raise ValueError("path escapes its managed root")
    return target


_USER_DATA_FALLBACK_ACTIVE = False
_USER_DATA_FALLBACK_WARNED = False


def get_user_data_fallback_active() -> bool:
    """Return True if user data has fallen back to a temp directory."""
    return _USER_DATA_FALLBACK_ACTIVE


def _fallback_user_data_root() -> str:
    """Return a writable fallback root when the preferred root is unavailable."""
    return os.path.join(tempfile.gettempdir(), APP_NAME)


def _warn_user_data_fallback(preferred_root: str, fallback_root: str, error: OSError) -> None:
    global _USER_DATA_FALLBACK_WARNED
    if _USER_DATA_FALLBACK_WARNED:
        return
    _USER_DATA_FALLBACK_WARNED = True
    message = (
        f"[PortableRadarToolbox] 用户数据目录不可写，将降级使用临时目录。"
        f" 首选: {preferred_root}；降级: {fallback_root}；原因: {type(error).__name__}"
    )
    print(message, file=sys.stderr)


def get_user_data_dir(*parts: str) -> str:
    normalized_parts = _validate_path_parts(tuple(parts))
    preferred_root = get_user_data_root()
    target = _safe_join(preferred_root, *normalized_parts)
    try:
        _migrate_legacy_user_data(normalized_parts, target)
        created = ensure_dir(target)
        if os.path.commonpath(
            [os.path.realpath(preferred_root), os.path.realpath(created)]
        ) != os.path.realpath(preferred_root):
            raise ValueError("path escapes its managed root")
        return created
    except OSError as error:
        fallback_root = _fallback_user_data_root()
        fallback_target = _safe_join(fallback_root, *normalized_parts)
        fallback_created = ensure_dir(fallback_target)
        if os.path.commonpath(
            [os.path.realpath(fallback_root), os.path.realpath(fallback_created)]
        ) != os.path.realpath(fallback_root):
            raise ValueError("path escapes its managed root")
        global _USER_DATA_FALLBACK_ACTIVE
        _USER_DATA_FALLBACK_ACTIVE = True
        _warn_user_data_fallback(preferred_root, fallback_root, error)
        return fallback_created


def get_resource_path(*parts: str) -> str:
    return _safe_join(get_bundle_root(), *parts)
