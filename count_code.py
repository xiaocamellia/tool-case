# -*- coding: utf-8 -*-
"""统计工具箱真实代码规模（仅项目自有源码，排除编译产物/虚拟环境）。"""
import pathlib
from collections import defaultdict

ROOT = pathlib.Path(r"C:\xiaoye\5.research_data\13.code_git\work_tool\tool\tool")

def stat(paths):
    files = 0
    total = 0
    code = 0
    comment = 0
    blank = 0
    for p in paths:
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            continue
        files += 1
        total += len(lines)
        in_doc = False
        for ln in lines:
            s = ln.strip()
            if not s:
                blank += 1
            elif s.startswith("#"):
                comment += 1
            elif s.startswith(('"""', "'''")):
                comment += 1
                if s.count('"""') == 1 and s.count('"""') > 0:
                    in_doc = not in_doc
            elif in_doc:
                comment += 1
            else:
                code += 1
    return files, total, code, comment, blank

groups = {
    "radar_tool（主程序包）": list(ROOT.glob("radar_tool/**/*.py")),
    "tests（自动化测试）": list(ROOT.glob("tests/**/*.py")),
    "scripts（构建/校验脚本）": list(ROOT.glob("scripts/**/*.py")),
    "packaging（打包配置）": [p for p in ROOT.glob("packaging/**/*") if p.is_file()],
    "docs（设计与优化文档）": [p for p in ROOT.glob("docs/**/*.md") if ".workbuddy" not in str(p)],
    "Config（协议字段定义 CSV）": list(ROOT.glob("Config/**/*.csv")),
}

print("=== 分组代码量 ===")
for name, paths in groups.items():
    if not paths:
        continue
    if name.startswith("Config") or name.startswith("docs"):
        n = len(paths)
        lines = sum(len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
                    for p in paths)
        print(f"{name}: {n} 文件 / {lines} 行")
    elif name.startswith("packaging"):
        lines = 0
        for p in paths:
            try:
                lines += len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
            except Exception:
                pass
        print(f"{name}: {len(paths)} 文件 / {lines} 行")
    else:
        f, t, c, cm, b = stat(paths)
        print(f"{name}: {f} 文件 / {t} 总行 / {c} 代码行 / {cm} 注释行 / {b} 空行")

# 主程序包按子目录/层次拆分
print("\n=== radar_tool 内部构成 ===")
top = sorted(ROOT.glob("radar_tool/*.py"))
f, t, c, cm, b = stat(top)
print(f"顶层面板/模块: {f} 文件 / {t} 行 / {c} 代码行")
subs = defaultdict(list)
for p in ROOT.glob("radar_tool/**/*.py"):
    if p.parent != ROOT / "radar_tool":
        subs[p.relative_to(ROOT).parts[1]].append(p)
for name, paths in sorted(subs.items()):
    f, t, c, cm, b = stat(paths)
    print(f"  {name}/: {f} 文件 / {t} 行 / {c} 代码行")

print("\n=== 最大的 12 个源码文件 ===")
all_py = list(ROOT.glob("radar_tool/**/*.py"))
rank = []
for p in all_py:
    n = len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
    rank.append((n, p.relative_to(ROOT).as_posix()))
for n, name in sorted(rank, reverse=True)[:12]:
    print(f"  {n:>5} 行  {name}")

print("\n=== 测试规模 ===")
tfiles = list(ROOT.glob("tests/test_*.py"))
print("测试文件数:", len(tfiles))
print("测试总行数:", sum(len(p.read_text(encoding='utf-8', errors='ignore').splitlines()) for p in tfiles))
fn = 0
for p in tfiles:
    fn += p.read_text(encoding="utf-8", errors="ignore").count("def test_")
print("test_ 函数数:", fn)
