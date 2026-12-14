"""Static and deterministic-output checks for the release pipeline."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import radar_tool


ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_release_version_and_build_environment_are_consistent():
    config = json.loads((ROOT / "build-environment.json").read_text(encoding="utf-8"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    build_script = (ROOT / "packaging/nuitka/build.ps1").read_text(encoding="utf-8")

    assert radar_tool.__version__ == config["application_version"] == "2.0.0"
    assert 'version = "2.0.0"' in pyproject
    assert "--standalone" in build_script
    assert "--onefile" not in build_script
    assert "--nofollow-import-to=*.tests" in build_script
    assert "--include-package-data=matplotlib" in build_script
    assert "--include-package-data=openpyxl" in build_script
    assert "--include-package-data=docx" in build_script
    # Config/ 已随「DAT 导出 TXT」一并移除，构建脚本不应再打包它
    assert "--include-data-dir=$ConfigRoot=Config" not in build_script
    assert "Get-AuthenticodeSignature" in build_script
    assert "scripts\\generate_release_metadata.py" in build_script
    assert "scripts\\package_release.py" in build_script


def test_dependency_lock_hashes_are_current():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/verify_lock_hash.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_release_metadata_generation_is_deterministic(tmp_path):
    release_dir = tmp_path / "release"
    command = [
        sys.executable,
        str(ROOT / "scripts/generate_release_metadata.py"),
        "--root",
        str(ROOT),
        "--release-dir",
        str(release_dir),
        "--version",
        "2.0.0",
        "--source-date-epoch",
        "1700000000",
    ]
    first = subprocess.run(command, capture_output=True, text=True, check=True)
    first_hashes = {
        path.name: _sha256(path) for path in sorted(release_dir.iterdir()) if path.is_file()
    }

    second = subprocess.run(command, capture_output=True, text=True, check=True)
    second_hashes = {
        path.name: _sha256(path) for path in sorted(release_dir.iterdir()) if path.is_file()
    }

    assert first.returncode == second.returncode == 0
    assert first_hashes == second_hashes
    assert {
        "build-manifest.json",
        "sbom.cdx.json",
        "third-party-components.json",
    } == set(second_hashes)


def test_release_zip_is_deterministic(tmp_path):
    release_dir = tmp_path / "release"
    release_dir.mkdir()
    (release_dir / "app.exe").write_bytes(b"portable executable")
    (release_dir / "image").mkdir()
    (release_dir / "image" / "rose.ico").write_bytes(b"icon")

    first_zip = tmp_path / "first.zip"
    second_zip = tmp_path / "second.zip"
    for output in (first_zip, second_zip):
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/package_release.py"),
                "--release-dir",
                str(release_dir),
                "--output",
                str(output),
                "--source-date-epoch",
                "1700000000",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    assert _sha256(first_zip) == _sha256(second_zip)
    with zipfile.ZipFile(first_zip) as archive:
        assert archive.namelist() == ["app.exe", "image/rose.ico"]

def _load_generator_module():
    spec = importlib.util.spec_from_file_location(
        "release_metadata_for_tests", ROOT / "scripts" / "generate_release_metadata.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_minimal_root(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "requirements.lock").write_text(
        (ROOT / "requirements.lock").read_text(encoding="utf-8"), encoding="utf-8"
    )
    package = root / "radar_tool"
    package.mkdir(exist_ok=True)
    (package / "app.py").write_text("print('x')\n", encoding="utf-8")


def _run_generator(root: Path, release_dir: Path):
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "generate_release_metadata.py"),
            "--root",
            str(root),
            "--release-dir",
            str(release_dir),
            "--version",
            "2.0.0",
            "--source-date-epoch",
            "1700000000",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_source_inventory_excludes_temp_and_cache_directories(tmp_path):
    module = _load_generator_module()
    package = tmp_path / "radar_tool"
    package.mkdir()
    (package / "app.py").write_text("print('x')\n", encoding="utf-8")

    excluded = {
        ".pytest-temp": "junk.txt",
        "__pycache__": "stale.pyc",
        ".pytest_cache": "state.json",
        ".mypy_cache": "data.json",
        ".ruff_cache": "cache.bin",
    }
    for directory, filename in excluded.items():
        target = tmp_path / directory
        target.mkdir()
        (target / filename).write_text("junk", encoding="utf-8")
        nested = target / "nested"
        nested.mkdir()
        (nested / filename).write_text("junk", encoding="utf-8")

    relative = {
        path.relative_to(tmp_path).as_posix()
        for path in module.iter_source_files(tmp_path)
    }

    assert "radar_tool/app.py" in relative
    for directory in excluded:
        assert not any(
            item.startswith(directory + "/") for item in relative
        ), "%s 不应进入源码清单" % directory


def test_source_inventory_keeps_real_source_directories():
    module = _load_generator_module()
    relative = [
        path.relative_to(ROOT).as_posix()
        for path in module.iter_source_files(ROOT)
    ]
    for prefix in ("radar_tool/", "tests/", "scripts/", "docs/", "packaging/"):
        assert any(item.startswith(prefix) for item in relative), prefix
    assert not any(item.startswith(".pytest-temp/") for item in relative)
    assert not any(item.startswith(".worktrees/") for item in relative)


def test_metadata_generation_ignores_locked_temp_file(tmp_path):
    root = tmp_path / "root"
    release_dir = tmp_path / "release"
    _make_minimal_root(root)
    temp_dir = root / ".pytest-temp"
    temp_dir.mkdir()

    with tempfile.TemporaryFile(dir=str(temp_dir)):
        result = _run_generator(root, release_dir)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (release_dir / "build-manifest.json").is_file()


def test_metadata_deterministic_even_when_temp_dir_changes(tmp_path):
    root = tmp_path / "root"
    release_dir = tmp_path / "release"
    _make_minimal_root(root)
    temp_dir = root / ".pytest-temp"
    temp_dir.mkdir()
    (temp_dir / "first.txt").write_text("junk", encoding="utf-8")

    first = _run_generator(root, release_dir)
    assert first.returncode == 0, first.stdout + first.stderr
    first_manifest = (release_dir / "build-manifest.json").read_bytes()
    first_sbom = (release_dir / "sbom.cdx.json").read_bytes()

    (temp_dir / "second.txt").write_text("more junk", encoding="utf-8")
    second = _run_generator(root, release_dir)
    assert second.returncode == 0, second.stdout + second.stderr

    assert (release_dir / "build-manifest.json").read_bytes() == first_manifest
    assert (release_dir / "sbom.cdx.json").read_bytes() == first_sbom

    manifest = json.loads(first_manifest.decode("utf-8"))
    sbom = json.loads(first_sbom.decode("utf-8"))
    assert manifest["build"]["source_sha256"]
    assert sbom["metadata"]["properties"][0]["value"] == manifest["build"]["source_sha256"]


def _git(root: Path, *args: str):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _commit_all(root: Path) -> None:
    assert _git(root, "init", "-q").returncode == 0
    _git(root, "config", "user.name", "Release Test")
    _git(root, "config", "user.email", "release-test@example.invalid")
    assert _git(root, "add", "-A").returncode == 0
    commit = _git(root, "commit", "-q", "-m", "init")
    assert commit.returncode == 0, commit.stdout + commit.stderr


def test_manifest_records_clean_worktree(tmp_path):
    root = tmp_path / "root"
    release_dir = tmp_path / "release"
    _make_minimal_root(root)
    _commit_all(root)

    result = _run_generator(root, release_dir)
    assert result.returncode == 0, result.stdout + result.stderr

    manifest = json.loads(
        (release_dir / "build-manifest.json").read_text(encoding="utf-8")
    )
    worktree = manifest["build"]["worktree"]
    head = _git(root, "rev-parse", "HEAD").stdout.strip()
    assert worktree["checked"] is True
    assert worktree["dirty"] is False
    assert worktree["dirty_files"] == []
    assert worktree["head"] == head


def test_manifest_records_dirty_worktree(tmp_path):
    root = tmp_path / "root"
    release_dir = tmp_path / "release"
    _make_minimal_root(root)
    _commit_all(root)
    head = _git(root, "rev-parse", "HEAD").stdout.strip()

    (root / "radar_tool" / "app.py").write_text("print('changed')\n", encoding="utf-8")
    (root / "new_file.txt").write_text("untracked\n", encoding="utf-8")

    result = _run_generator(root, release_dir)
    assert result.returncode == 0, result.stdout + result.stderr

    manifest = json.loads(
        (release_dir / "build-manifest.json").read_text(encoding="utf-8")
    )
    worktree = manifest["build"]["worktree"]
    assert worktree["checked"] is True
    assert worktree["dirty"] is True
    assert worktree["head"] == head
    assert "radar_tool/app.py" in worktree["dirty_files"]
    assert "new_file.txt" in worktree["dirty_files"]
