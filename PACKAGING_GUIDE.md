# Portable Radar Toolbox 打包流程

本文档是本项目 Windows 发布打包的标准流程。后续执行打包时，应优先阅读本文档和 `packaging/nuitka/build.ps1`，不要自行改用其他入口或打包方式。

## 1. 打包目标

- 平台：Windows x86_64
- 打包方式：Nuitka standalone
- 输出形式：包含依赖目录的 ZIP，不使用 onefile
- 程序入口：`radar_tool/run.py`
- 应用版本：以 `build-environment.json`、`pyproject.toml` 和 `radar_tool/__init__.py` 中的一致版本为准
- 默认输出目录：`artifacts/nuitka/`

最终交付给用户的是：

```text
artifacts/nuitka/PortableRadarToolbox-<版本>-win64.zip
artifacts/nuitka/PortableRadarToolbox-<版本>-win64.zip.sha256
```

## 2. 打包前检查

必须在项目根目录执行 PowerShell 命令。先确认当前目录包含 `pyproject.toml`、`build-environment.json` 和 `packaging/nuitka/build.ps1`。

```powershell
Get-Location
Test-Path .\pyproject.toml
Test-Path .\build-environment.json
Test-Path .\packaging\nuitka\build.ps1
```

检查构建配置：

```powershell
Get-Content .\build-environment.json
```

当前构建配置要求（以 `build-environment.json` 为准）：

- Python `3.12.7`、64 位 CPython
- Nuitka `4.1.3`
- MSVC：配置字段 `msvc_version` 必须为 `latest`（脚本会传给 Nuitka 的 `--msvc=latest`，再导入本机已安装的最新工具集；当前机器验证为 `14.44`）
- 运行依赖和构建依赖必须匹配 `requirements.lock` 与 `requirements-build.lock`

注意：不要把 `msvc_version` 写成过时的固定版本（如 `14.3`）。若本机只装了 `14.44` 而配置仍是 `14.3`，构建会在 scons 阶段报 `MSVC version '14.3' was not found` 并失败。发现不一致时改配置为 `latest`，不要改锁文件或降级工具集。

## 3. 选择正确的 Python 环境

不要直接使用 Anaconda base 环境进行正式构建。正式构建应使用项目已有的隔离环境：

```text
.venv-build/Scripts/python.exe
```

检查环境版本：

```powershell
$Python = ".\.venv-build\Scripts\python.exe"
& $Python --version
& $Python -m pip check
& $Python -m pip show lxml nuitka zstandard
```

不要在未导入 MSVC 环境时单独执行 `python -m nuitka --version` 作为构建前检查（见 7.1）；Nuitka 版本校验由 `build.ps1` 在正确环境下完成。

如果锁定检查报错，例如 `lxml` 版本不匹配，说明使用了错误的 Python 环境。不要修改锁文件来绕过错误，应切换到 `.venv-build/Scripts/python.exe`，或者重新创建一个完全匹配锁定版本的隔离环境。

## 4. 推荐打包命令

### 4.1 本地验证包

本地没有签名证书时执行：

```powershell
$Python = ".\.venv-build\Scripts\python.exe"
& .\packaging\nuitka\build.ps1 `
    -Python $Python `
    -AllowUnsigned
```

该流程会依次执行：

1. 校验依赖锁文件哈希和精确版本
2. 执行 `pip check`
3. 执行全量 pytest
4. 导入 MSVC（`vcvars64.bat` + 配置中的 `--msvc=latest`）并用 Nuitka 构建 standalone 目录
5. 复制图标和运行时资源
6. 生成构建清单、SBOM 和第三方组件清单
7. 运行发布目录验证和冻结程序 smoke test
8. 生成确定性 ZIP 和 SHA256 文件

完整流程（含全量测试与 C 编译）在本机约需 15～20 分钟；命令超时应至少预留 30 分以上，避免编译中途被杀掉。

### 4.2 构建环境未安装 pytest 时

如果隔离构建环境只有运行依赖，没有 pytest，可以使用：

```powershell
$Python = ".\.venv-build\Scripts\python.exe"
& .\packaging\nuitka\build.ps1 `
    -Python $Python `
    -AllowUnsigned `
    -SkipTests
```

此时必须另外使用开发环境执行全量测试：

```powershell
python -m pytest -q -W error --basetemp .\var\pytest-temp-final
```

如果 Windows 没有创建符号链接的权限，允许出现与 symlink 相关的单个 skipped；其他测试必须全部通过。

## 5. 正式签名包

正式发布不应使用 `-AllowUnsigned`。签名时二选一：证书指纹或证书文件路径。

使用证书指纹：

```powershell
$Python = ".\.venv-build\Scripts\python.exe"
& .\packaging\nuitka\build.ps1 `
    -Python $Python `
    -CertificateThumbprint "证书SHA1指纹"
```

使用 PFX 证书文件：

```powershell
$Python = ".\.venv-build\Scripts\python.exe"
& .\packaging\nuitka\build.ps1 `
    -Python $Python `
    -CertificatePath "C:\path\to\release.pfx" `
    -CertificatePassword "证书密码"
```

注意：

- 不要同时传 `-CertificateThumbprint` 和 `-CertificatePath`
- 正式发布需要 Windows SDK 中的 `signtool.exe`
- 签名文件包括发布目录内的 `.exe`、`.dll` 和 `.pyd`
- 时间戳服务默认使用 `http://timestamp.digicert.com`，必要时可通过 `-TimestampUrl` 覆盖
- 不要把证书、密码或私钥提交到仓库

## 6. 产物检查

构建成功后确认以下文件存在：

```powershell
Get-Item `
    .\artifacts\nuitka\PortableRadarToolbox-*-win64.zip, `
    .\artifacts\nuitka\PortableRadarToolbox-*-win64.zip.sha256
```

检查 SHA256：

```powershell
Get-Content .\artifacts\nuitka\PortableRadarToolbox-1.1.1-win64.zip.sha256
Get-FileHash .\artifacts\nuitka\PortableRadarToolbox-1.1.1-win64.zip -Algorithm SHA256
```

若交付前把 ZIP 改成特殊文件名，应同步重算并改写同名 `.sha256`（内容格式：`<hash> *<文件名>`），不要只改名不改校验文件。

也可以直接检查 standalone 目录：

```powershell
Test-Path .\artifacts\nuitka\release\PortableRadarToolbox.exe
Test-Path .\artifacts\nuitka\release\image\rose.ico
Test-Path .\artifacts\nuitka\release\build-manifest.json
Test-Path .\artifacts\nuitka\release\sbom.cdx.json
Test-Path .\artifacts\nuitka\release\third-party-components.json
Test-Path .\artifacts\nuitka\release\PyQt5\qt-plugins\platforms\qwindows.dll
```

发送给别人时，发送 ZIP 文件即可。接收方解压后直接运行：

```text
PortableRadarToolbox.exe
```

不要只发送 `PortableRadarToolbox.exe`，因为 standalone 运行需要同目录的 DLL、Python 运行时、Qt、matplotlib 和其他依赖目录。

## 7. 常见错误与处理方式

### 7.1 MSVC 或 gcc 检测失败

不要在未导入 VS 环境时单独运行 `python -m nuitka --version` 作为构建前检查，也不要手动把 `--msvc` 写死成 `14.3` 等过时版本。Nuitka 在未激活 Visual Studio 环境或指定不存在的工具集版本时，可能回退探测 MinGW 并触发 gcc 下载；scons 也可能直接报 `MSVC version '...' was not found`。

先确认 Build Tools 已安装，并核对 `build-environment.json` 的 `msvc_version` 为 `latest`：

```powershell
$vswhere = "C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"
& $vswhere -latest -products * `
  -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 `
  -property installationPath
Test-Path "C:\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
Get-Content .\build-environment.json
# 期望： "msvc_version": "latest"
```

然后只通过项目脚本打包。脚本会自动调用 `vcvars64.bat`，导入 `cl.exe`、`link.exe` 和 Windows SDK 环境，并使用配置中的 `latest` MSVC：

```powershell
$Python = ".\.venv-build\Scripts\python.exe"
& .\packaging\nuitka\build.ps1 -Python $Python -AllowUnsigned -Jobs 2
```

如果失败，先查看最新日志，而不是重复运行：

```powershell
$log = Get-ChildItem .\artifacts\nuitka\*.log.native |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1
Get-Content $log.FullName -Tail 120
```

### 7.2 依赖版本不匹配

错误示例：

```text
Locked dependency mismatch for lxml
```

原因通常是使用了 Anaconda base 环境。改用：

```powershell
.venv-build/Scripts/python.exe
```

不要修改 `requirements.lock` 或跳过锁定检查。

### 7.3 隔离环境缺少 pytest

使用 `-SkipTests` 完成构建，然后在开发环境执行：

```powershell
python -m pytest -q -W error --basetemp .\var\pytest-temp-final
```

### 7.4 Nuitka 报 `--jobs` 参数错误

Nuitka `4.1.3` 的 `--jobs` 只接受整数。脚本中的默认 `Jobs=auto` 表示不传 `--jobs`，使用 Nuitka 默认并行策略；只有需要限制并行数时才传整数，例如：

```powershell
& .\packaging\nuitka\build.ps1 `
    -Python .\.venv-build\Scripts\python.exe `
    -AllowUnsigned `
    -Jobs 4
```

不要手动传 `-Jobs auto` 给 Nuitka 参数本身。

### 7.5 PowerShell 把 Nuitka 的 stderr 当成错误

不要自行把构建命令改成复杂的 `Start-Process -ArgumentList` 拼接。当前 `build.ps1` 已对 PowerShell 5.1 的原生 stderr 做了兼容处理，应该直接调用脚本。

### 7.6 校验缺少纯 Python 依赖目录

Nuitka 可能把 `openpyxl`、`et_xmlfile`、`xlrd` 等纯 Python 依赖编译进主程序，而不是生成同名目录。应使用仓库现有的 `verify_release.ps1`，不要根据目录数量自行判断依赖是否缺失。

### 7.7 smoke test 或 Qt 启动失败

先确认构建使用的是 `.venv-build/Scripts/python.exe`，并检查发布目录是否包含：

- `PortableRadarToolbox.exe`
- `PyQt5/qt-plugins/platforms/qwindows.dll`（Nuitka 实际布局；不要写成 `PyQt5/platforms/qwindows.dll`。`verify_release.ps1` 会在 `PyQt5` 下递归查找名为 `qwindows.dll` 且位于 `platforms` 目录的插件）
- `image/rose.ico`
- matplotlib 字体文件
- `docx`、`lxml` 等实际需要的运行时内容

不要把开发目录中的 `var/`、源码目录或 Anaconda 环境目录复制进发布包。

## 8. 修改打包流程时的原则

- 优先修改 `packaging/nuitka/build.ps1` 和 `packaging/nuitka/verify_release.ps1`
- 不要为了打包修改业务源码或删除依赖
- 修改打包脚本后，至少执行一次 `-AllowUnsigned` 构建验证
- 修改发布校验后，必须重新运行冻结程序 smoke test
- 发布包为 unsigned 时必须明确标注“仅本地验证，不可作为正式签名发布物”
- 不要提交 `artifacts/`、`var/`、构建缓存、证书和密码
