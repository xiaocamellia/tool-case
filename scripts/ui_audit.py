"""UI 几何审计 CLI。

用法::

    .venv-build\\Scripts\\python.exe scripts\\ui_audit.py --platform windows
    .venv-build\\Scripts\\python.exe scripts\\ui_audit.py --platform windows --sizes 960x640,1280x800
    python scripts/ui_audit.py --platform windows --mode structural --sizes 1024x640

输出：``artifacts/ui_audit/report.json`` + ``report.md``。
退出码：0 = windows 运行且无 error；1 = windows 运行且发现 error；2 = 平台不受支持（拒绝执行）。
只有 ``--platform windows`` 可判定几何：离屏（offscreen/minimal）缺字体目录、字体度量失真，
会给出并不存在的 error（D-14），因此本脚本在其它平台直接拒绝并打印替代命令。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _parse_sizes(text: str):
    sizes = []
    for item in text.split(","):
        item = item.strip().lower()
        if not item:
            continue
        width, _, height = item.partition("x")
        sizes.append((int(width), int(height)))
    return sizes or [(1024, 640), (1280, 800)]


def _pump(app, times: int = 30) -> None:
    for _ in range(times):
        app.processEvents()


def main() -> int:
    parser = argparse.ArgumentParser(description="UI 几何审计")
    parser.add_argument("--sizes", default="1024x640,1280x800",
                        help="逗号分隔的逻辑像素尺寸，如 1024x640,1280x800")
    parser.add_argument("--pages", default="",
                        help="逗号分隔的页面名；为空表示全部")
    parser.add_argument("--out", default=str(ROOT / "artifacts" / "ui_audit"))
    parser.add_argument("--platform", default="offscreen",
                        choices=["offscreen", "windows", "minimal"])
    parser.add_argument("--mode", default="full", choices=["full", "structural"])
    parser.add_argument("--shots", action="store_true", help="同时保存每页截图")
    args = parser.parse_args()

    if args.platform != "windows":
        # D-14：离屏环境缺字体目录，字体度量失真，几何判定结论不可用（会报出不存在的 error）。
        # 与其输出一批假告警让人误判项目状态，不如直接拒绝并给出可复制的替代命令。
        replacement = (
            ".venv-build\\Scripts\\python.exe scripts\\ui_audit.py --platform windows"
            f" --sizes {args.sizes}"
            + (f" --pages {args.pages}" if args.pages else "")
            + (f" --mode {args.mode}" if args.mode != "full" else "")
            + (" --shots" if args.shots else "")
        )
        print(
            "拒绝执行：ui_audit 的几何判定依赖 Windows 平台的字体度量。\n"
            f"  当前平台 `{args.platform}` 的字体目录不可用、度量失真，结论不可用于判定。\n"
            "  实测（同一工作树、同样的 1024x640,1280x800）：\n"
            "    --platform windows → 0 error / 10 warn，退出码 0\n"
            "    默认 offscreen     → 3 error / 13 warn（A02×4/A03×1/A04×1 的 error 都是字体度量误报）\n"
            "  请改用下面这条命令（其余参数已按本次调用拼好）：\n"
            f"    {replacement}\n"
            "  退出码语义：0=windows 运行且无 error；1=windows 运行且发现 error；2=平台不受支持（本提示）。",
            file=sys.stderr,
        )
        return 2

    os.environ.setdefault("QT_QPA_PLATFORM", args.platform)

    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication

    if args.platform == "windows":
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    from radar_tool.run import configure_matplotlib
    from radar_tool.ui_theme import apply_global_theme

    if args.platform == "windows":
        try:
            from radar_tool.run import _enable_windows_dpi_awareness
            _enable_windows_dpi_awareness()
        except Exception:
            pass

    configure_matplotlib()
    app = QApplication.instance() or QApplication([])
    apply_global_theme(app)

    from radar_tool.main_window import MainWindow
    from radar_tool.ui_audit import audit_page, summarize, write_json, write_markdown

    sizes = _parse_sizes(args.sizes)
    wanted = {name.strip() for name in args.pages.split(",") if name.strip()}

    window = MainWindow()
    window.setWindowState(Qt.WindowNoState)
    window.show()
    _pump(app, 40)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    shots_dir = out_dir / "shots"
    if args.shots:
        shots_dir.mkdir(parents=True, exist_ok=True)

    reports = []

    # 首页单独审计（不在 feature_tabs 中）
    if not wanted or "工具首页" in wanted:
        window.go_home()
        _pump(app, 30)
        for width, height in sizes:
            window.resize(width, height)
            _pump(app, 30)
            label = f"{width}x{height}"
            reports.append(audit_page(
                window.home_panel, page_name="工具首页", size_label=label,
                include_warnings=args.mode == "full",
            ))
            if args.shots:
                window.home_panel.grab().save(str(shots_dir / f"home_{label}.png"))

    for name in window._tab_names:
        if wanted and name not in wanted:
            continue
        window.open_tool(name)
        _pump(app, 30)
        panel = window.feature_tabs.currentWidget()
        for width, height in sizes:
            window.resize(width, height)
            _pump(app, 30)
            label = f"{width}x{height}"
            reports.append(audit_page(
                panel, page_name=name, size_label=label,
                include_warnings=args.mode == "full",
            ))
            if args.shots:
                panel.grab().save(
                    str(shots_dir / f"{name}_{label}.png".replace(" ", "_"))
                )

    write_json(reports, out_dir / "report.json")
    write_markdown(reports, out_dir / "report.md")

    summary = summarize(reports)
    print(f"pages={summary['pages']} errors={summary['errors']} "
          f"warnings={summary['warnings']}")
    print(f"by_code={summary['by_code']}")
    print(f"report={out_dir / 'report.md'}")
    window.close()
    _pump(app, 5)
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
