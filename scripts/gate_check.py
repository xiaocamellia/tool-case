"""门禁一键复跑：编排 ruff / pytest / pip-check / ui_audit×2 / 锁校验，汇总成一张表。

口径与 CI（.github/workflows/tests.yml）和 build.ps1 对齐，以更严格一方为准：
- ruff：CI 目标 `radar_tool tests`，本脚本再补 `scripts`（超集）；
- pytest：`-q -W error` + `QT_QPA_PLATFORM=offscreen`（与 CI/build 相同），
  TEMP/TMP 额外指向仓库外临时目录（比 CI 更严，避免 `.pytest-temp` 落在仓库）；
- pip-check：build.ps1 有、CI 无，按更严格一方纳入；
- ui_audit：CI/build 不跑，属本地视觉门禁（比 CI 更严，见文档）；
- lock：与 CI/build 相同的 `scripts/verify_lock_hash.py`。

只做编排与结果汇总，不复制任何判定逻辑：每项都调用既有工具，数值从工具输出
或 ui_audit 的 `report.json` 读取；任何一项失败，脚本退出码非零。

用法::

    .venv-build\\Scripts\\python.exe scripts\\gate_check.py
    .venv-build\\Scripts\\python.exe scripts\\gate_check.py --skip-slow
    .venv-build\\Scripts\\python.exe scripts\\gate_check.py --only pytest
    .venv-build\\Scripts\\python.exe scripts\\gate_check.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable

STEP_RUFF = "ruff"
STEP_PYTEST = "pytest"
STEP_PIP_CHECK = "pip-check"
STEP_UI = "ui-audit"
STEP_UI_175 = "ui-audit-175"
STEP_LOCK = "lock"
STEP_NAMES = (
    STEP_RUFF, STEP_PYTEST, STEP_PIP_CHECK, STEP_UI, STEP_UI_175, STEP_LOCK,
)


@dataclass
class StepResult:
    name: str
    command: List[str]
    seconds: float = 0.0
    passed: bool = False
    detail: str = ""
    output: str = ""


def _display(command: Sequence[str]) -> str:
    return subprocess.list2cmdline(list(command))


def build_steps(
    output_root: Path, skip_slow: bool = False
) -> List[Tuple[str, List[str], Optional[Dict[str, str]]]]:
    """返回 (名字, 命令, 额外环境变量)；命令全部指向仓库内的既有工具。

    口径与 CI/构建对齐（更严格一方为准）：
    - ruff：CI 的 `--select E9,F63,F7,F82 radar_tool tests` 再补 `scripts`（更严）；
    - pytest：CI 与 build.ps1 都是 `-q -W error` 且 `QT_QPA_PLATFORM=offscreen`；
    - pip-check：build.ps1 有、CI 无，按更严格一方纳入；
    - ui_audit：CI/build 不跑，属本地视觉门禁（比 CI 更严，见文档）；
    - lock：与 CI/build 相同的 `scripts/verify_lock_hash.py`。
    """
    ui_script = str(ROOT / "scripts" / "ui_audit.py")
    # ui_audit 用 setdefault 读 QT_QPA_PLATFORM：若调用方环境里残留 offscreen/minimal，
    # 会盖过 --platform windows，得到离屏误报。这里显式把平台固定成 windows，
    # 与命令行参数保持一致（只是提供它要求的运行环境，不改变判定逻辑）。
    ui_env = os.environ.copy()
    ui_env["QT_QPA_PLATFORM"] = "windows"
    steps: List[Tuple[str, List[str], Optional[Dict[str, str]]]] = [
        (
            STEP_RUFF,
            [PYTHON, "-m", "ruff", "check", "--select", "E9,F63,F7,F82",
             "radar_tool", "tests", "scripts"],
            None,
        ),
    ]
    if not skip_slow:
        env = os.environ.copy()
        temp_dir = output_root / "pytest-temp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        env["TEMP"] = str(temp_dir)
        env["TMP"] = str(temp_dir)
        # 与 CI/build 一致：警告即失败；CI 与 build 都要求 offscreen。
        env["QT_QPA_PLATFORM"] = "offscreen"
        steps.append(
            (STEP_PYTEST, [PYTHON, "-m", "pytest", "-q", "-W", "error"], env)
        )
    steps.append((STEP_PIP_CHECK, [PYTHON, "-m", "pip", "check"], None))
    steps.append(
        (
            STEP_UI,
            [
                PYTHON, ui_script, "--platform", "windows",
                "--sizes", "1024x640,1280x800",
                "--out", str(output_root / "ui-audit-two"),
            ],
            ui_env,
        )
    )
    steps.append(
        (
            STEP_UI_175,
            [
                PYTHON, ui_script, "--platform", "windows",
                "--sizes", "1646x981",
                "--out", str(output_root / "ui-audit-175"),
            ],
            ui_env,
        )
    )
    steps.append(
        (STEP_LOCK, [PYTHON, str(ROOT / "scripts" / "verify_lock_hash.py")], None)
    )
    return steps


def _parse_pytest(output: str) -> Dict[str, int]:
    numbers = {"passed": 0, "failed": 0, "skipped": 0}
    for key in numbers:
        match = re.search(rf"(\d+) {key}\b", output)
        if match:
            numbers[key] = int(match.group(1))
    return numbers


def _count_a13(report_path: Path) -> int:
    if not report_path.is_file():
        return -1
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return -1
    reports = data.get("reports", []) if isinstance(data, dict) else []
    return sum(
        1
        for report in reports
        for violation in report.get("violations", [])
        if violation.get("code") == "A13"
    )


def _parse_ui_audit(
    name: str, output: str, report_path: Path
) -> Tuple[bool, str]:
    match = re.search(r"pages=(\d+) errors=(\d+) warnings=(\d+)", output)
    code_match = re.search(r"by_code=(\{[^}]*\})", output)
    if match is None:
        return False, "输出里找不到 pages/errors/warnings 汇总"
    pages, errors, warnings = (int(match.group(index)) for index in (1, 2, 3))
    by_code = code_match.group(1) if code_match else "{}"
    a13 = _count_a13(report_path)
    detail = (
        f"pages={pages} errors={errors} warnings={warnings} "
        f"A13={a13} by_code={by_code}"
    )
    return errors == 0, detail


def _parse_ruff(output: str, returncode: int) -> Tuple[bool, str]:
    if returncode == 0:
        return True, "All checks passed"
    first_line = output.strip().splitlines()[-1] if output.strip() else ""
    return False, first_line or f"exit={returncode}"


def _parse_lock(output: str, returncode: int) -> Tuple[bool, str]:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    detail = lines[-1] if lines else f"exit={returncode}"
    return returncode == 0, detail


def run_step(
    name: str, command: Sequence[str], env: Optional[Dict[str, str]],
    output_root: Path,
) -> StepResult:
    started = time.monotonic()
    try:
        completed = subprocess.run(
            list(command),
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            check=False,
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        returncode = completed.returncode
    except (OSError, subprocess.SubprocessError) as exc:
        elapsed = time.monotonic() - started
        return StepResult(
            name=name, command=list(command), seconds=elapsed,
            passed=False, detail=f"调用失败：{type(exc).__name__}", output="",
        )
    elapsed = time.monotonic() - started

    if name == STEP_RUFF:
        passed, detail = _parse_ruff(output, returncode)
    elif name == STEP_PYTEST:
        numbers = _parse_pytest(output)
        passed = returncode == 0 and numbers["failed"] == 0
        detail = (
            f"passed={numbers['passed']} failed={numbers['failed']} "
            f"skipped={numbers['skipped']}"
        )
    elif name == STEP_PIP_CHECK:
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        passed = returncode == 0
        detail = lines[-1] if lines else f"exit={returncode}"
    elif name in (STEP_UI, STEP_UI_175):
        folder = "ui-audit-two" if name == STEP_UI else "ui-audit-175"
        passed, detail = _parse_ui_audit(
            name, output, output_root / folder / "report.json"
        )
    else:
        passed, detail = _parse_lock(output, returncode)

    return StepResult(
        name=name, command=list(command), seconds=elapsed, passed=passed,
        detail=detail, output=output,
    )


def format_table(results: Sequence[StepResult]) -> str:
    header = f"{'步骤':<14}{'耗时':>8}  {'结果':<6}  关键数字"
    lines = [header, "-" * 78]
    for result in results:
        verdict = "PASS" if result.passed else "FAIL"
        lines.append(
            f"{result.name:<14}{result.seconds:>7.1f}s  {verdict:<6}  {result.detail}"
        )
    lines.append("-" * 78)
    total = len(results)
    passed = sum(1 for result in results if result.passed)
    verdict = "ALL PASS" if passed == total else "HAS FAILURE"
    lines.append(f"总判定: {verdict} ({passed}/{total} 项通过)")
    return "\n".join(lines)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="门禁一键复跑（ruff / pytest / ui_audit / 锁校验）"
    )
    parser.add_argument(
        "--skip-slow", action="store_true", help="跳过 pytest（最慢的一项）"
    )
    parser.add_argument(
        "--only", action="append", default=[], metavar="NAME",
        help=f"只跑指定步骤（可重复）：{', '.join(STEP_NAMES)}",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="只打印将执行的命令，不执行"
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    unknown = [name for name in args.only if name not in STEP_NAMES]
    if unknown:
        print(
            f"未知步骤：{', '.join(unknown)}；可选：{', '.join(STEP_NAMES)}",
            file=sys.stderr,
        )
        return 2

    output_root = Path(tempfile.mkdtemp(prefix="gate_check_"))
    steps = build_steps(output_root, skip_slow=args.skip_slow)
    if args.only:
        wanted = set(args.only)
        steps = [step for step in steps if step[0] in wanted]

    if args.dry_run:
        for name, command, _env in steps:
            print(f"[{name}] {_display(command)}")
        print(f"dry-run: 共 {len(steps)} 项，未执行；临时输出目录 {output_root}")
        return 0

    results: List[StepResult] = []
    for name, command, env in steps:
        print(f"==> {name}: {_display(command)}")
        result = run_step(name, command, env, output_root)
        results.append(result)
        if not result.passed:
            tail = result.output.strip().splitlines()[-15:]
            print("--- 失败输出（末尾 15 行）---")
            print("\n".join(tail))

    print()
    print(format_table(results))
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
