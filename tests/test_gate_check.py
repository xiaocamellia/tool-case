"""门禁编排脚本的参数解析、dry-run 与结果解析测试。

新建原因：`scripts/gate_check.py` 是本轮新增的编排工具，现有测试文件没有对应主题；
这些用例不依赖真实跑全部门禁，只验证「命令序列、dry-run 输出、解析与摘要」。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "gate_check_for_tests", ROOT / "scripts" / "gate_check.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_dry_run_lists_all_steps_without_executing(monkeypatch, capsys):
    module = _load_module()

    def _fail(*args, **kwargs):
        raise AssertionError("dry-run 不应执行任何命令")

    monkeypatch.setattr(module.subprocess, "run", _fail)
    code = module.main(["--dry-run"])

    assert code == 0
    out = capsys.readouterr().out
    for name in module.STEP_NAMES:
        assert f"[{name}]" in out
    assert "ruff check --select E9,F63,F7,F82 radar_tool tests scripts" in out
    assert "-m pytest -q -W error" in out
    assert "-m pip check" in out
    assert "--platform windows --sizes 1024x640,1280x800" in out
    assert "--platform windows --sizes 1646x981" in out
    assert "verify_lock_hash.py" in out
    assert "dry-run" in out


def test_pytest_step_matches_ci_flags(tmp_path):
    """pytest 步骤必须与 CI/build 一致：-q -W error + offscreen。"""
    module = _load_module()
    steps = {name: (command, env) for name, command, env in module.build_steps(tmp_path)}
    command, env = steps["pytest"]
    assert command[-5:] == ["-m", "pytest", "-q", "-W", "error"]
    assert env is not None
    assert env["QT_QPA_PLATFORM"] == "offscreen"
    assert env["TEMP"] == str(tmp_path / "pytest-temp")


def test_ruff_step_covers_ci_targets_plus_scripts(tmp_path):
    module = _load_module()
    steps = {name: command for name, command, _ in module.build_steps(tmp_path)}
    command = steps["ruff"]
    assert command[-4:] == ["E9,F63,F7,F82", "radar_tool", "tests", "scripts"]


def test_only_filter_selects_single_step(monkeypatch, capsys):
    module = _load_module()
    monkeypatch.setattr(
        module.subprocess, "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应执行")),
    )

    assert module.main(["--dry-run", "--only", "pytest"]) == 0
    out = capsys.readouterr().out
    assert "[pytest]" in out
    assert "[ruff]" not in out


def test_skip_slow_omits_pytest(monkeypatch, capsys):
    module = _load_module()
    monkeypatch.setattr(
        module.subprocess, "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应执行")),
    )

    assert module.main(["--dry-run", "--skip-slow"]) == 0
    out = capsys.readouterr().out
    assert "[pytest]" not in out
    assert "[pip-check]" in out
    assert "[ruff]" in out


def test_unknown_only_name_is_rejected(capsys):
    module = _load_module()
    assert module.main(["--only", "no-such-step"]) == 2
    err = capsys.readouterr().err
    assert "未知步骤" in err
    assert "no-such-step" in err


def test_format_table_reports_pass_and_failure():
    module = _load_module()
    results = [
        module.StepResult("ruff", ["x"], 0.2, True, "All checks passed"),
        module.StepResult("pytest", ["x"], 12.5, False, "passed=1 failed=2"),
    ]
    table = module.format_table(results)
    assert "PASS" in table
    assert "FAIL" in table
    assert "HAS FAILURE (1/2 项通过)" in table


def test_parsers_extract_numbers():
    module = _load_module()
    numbers = module._parse_pytest("416 passed, 1 skipped in 70.1s")
    assert numbers == {"passed": 416, "failed": 0, "skipped": 1}

    passed, detail = module._parse_ui_audit(
        "ui-audit",
        "pages=24 errors=0 warnings=10\nby_code={'A11': 10}",
        ROOT / "does-not-exist-report.json",
    )
    assert passed is True
    assert "errors=0" in detail and "warnings=10" in detail
    assert "A13=-1" in detail  # 报告不存在时 A13 记为 -1，不伪装成 0


@pytest.mark.parametrize(
    "name",
    ["ruff", "pytest", "pip-check", "ui-audit", "ui-audit-175", "lock"],
)
def test_build_steps_contains_expected_names(tmp_path, name):
    module = _load_module()
    steps = module.build_steps(tmp_path)
    names = [step[0] for step in steps]
    assert names == list(module.STEP_NAMES)
    assert name in names
