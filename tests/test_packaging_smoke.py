"""Packaging-facing path and application smoke checks."""

from __future__ import annotations

import os
import subprocess
import sys
from unittest.mock import patch

import pytest

from radar_tool.runtime_paths import (
    _safe_join,
    get_resource_path,
    get_user_data_dir,
    get_user_data_root,
    get_bundle_root,
)
from radar_tool.smoke_test import run_smoke_test


def test_source_package_resource_and_user_data_paths_are_isolated(tmp_path):
    assert os.path.isfile(get_resource_path('image', 'rose.ico'))

    data_dir = get_user_data_dir('smoke-test')
    assert os.path.isdir(data_dir)
    assert os.path.commonpath(
        [os.path.abspath(data_dir), os.path.abspath(get_user_data_root())]
    ) == os.path.abspath(get_user_data_root())


def test_frozen_bundle_uses_executable_directory_and_appdata(tmp_path):
    executable = tmp_path / 'PortableRadarToolbox.exe'
    executable.write_bytes(b'executable placeholder')
    appdata = tmp_path / 'AppData'

    with patch.object(sys, 'executable', str(executable)), patch.object(
        sys, 'frozen', True, create=True
    ), patch.dict(os.environ, {'APPDATA': str(appdata)}):
        bundle_root = get_bundle_root()
        user_data_root = get_user_data_root()
        user_data_dir = get_user_data_dir('smoke-test')

    assert bundle_root == str(executable.parent)
    assert user_data_root == str(appdata / 'PortableRadarToolbox')
    assert user_data_dir.startswith(user_data_root)


def test_application_smoke_initializes_all_packaging_tabs():
    run_smoke_test()


@pytest.mark.parametrize(
    "component",
    ["", ".", "..", "../escape", "..\\escape", "/absolute", "C:\\absolute", "nested/name"],
)
def test_managed_path_components_reject_traversal_and_separators(component):
    with pytest.raises(ValueError):
        get_user_data_dir(component)
    with pytest.raises(ValueError):
        get_resource_path(component)


def _create_directory_redirect(link, target):
    """让 ``link`` 指向 ``target``，返回所用机制（symlink / junction）。

    优先符号链接（与原始用例完全一致）；Windows 无 SeCreateSymbolicLinkPrivilege
    时回退到目录联接（junction）——它不需要特权，且同样被 ``os.path.realpath``
    解析到目标目录，``_safe_join`` 的 realpath + commonpath 判定走的是同一条代码
    路径。两种重定向都不可用时才 skip（环境确实不支持，而不是懒得测）。
    """
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as symlink_error:
        if sys.platform != "win32":
            pytest.skip(f"symlink creation is unavailable: {symlink_error}")
    else:
        return "symlink"

    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        pytest.skip(
            "no directory-redirect mechanism available "
            f"(symlink and junction both failed): {detail}"
        )
    return "junction"


def _remove_directory_redirect(link):
    """只删重解析点本身：符号链接用 unlink，junction 用 rmdir（不碰目标内容）。"""
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        os.rmdir(link)


def test_realpath_escape_through_symlink_is_rejected(tmp_path):
    """``_safe_join`` 必须拒绝「解析后落到受管根之外」的路径。

    断言意图：``_safe_join`` 用 ``realpath`` + ``commonpath`` 兜住字面合法的
    逃逸路径（``..`` 之类已由 ``_validate_path_parts`` 拦掉）。发布侧同源做法是
    ``scripts/generate_release_metadata.py:56`` 用 ``is_symlink`` 跳过符号链接；
    ``verify_release.ps1`` 本身不检查重解析点。符号链接与目录联接都会被
    ``realpath`` 解析，差别只在创建方式，故本用例在无符号链接特权的 Windows 上
    用目录联接验证同一行为。
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    link = root / "link"

    _create_directory_redirect(link, outside)
    try:
        # 先证明重定向真的生效：否则下一行的 ValueError 可能来自别的原因（假绿）
        assert os.path.realpath(link) == os.path.realpath(outside)
        assert os.path.commonpath(
            [os.path.realpath(root), os.path.realpath(link)]
        ) != os.path.realpath(root)

        # 正例对照：根内的普通子目录仍必须被接受（防止「一律拒绝」式假绿）
        inside = root / "inside"
        inside.mkdir()
        assert _safe_join(str(root), "inside") == str(inside)

        with pytest.raises(ValueError):
            _safe_join(str(root), "link")
    finally:
        _remove_directory_redirect(link)
