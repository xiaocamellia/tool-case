[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$DistributionRoot,
    [string]$Python = "python",
    [switch]$RequireSignature
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$DistributionRoot = (Resolve-Path -LiteralPath $DistributionRoot).Path
$ExecutablePath = Join-Path $DistributionRoot "PortableRadarToolbox.exe"
$IconPath = Join-Path $DistributionRoot "image\rose.ico"

if (-not (Test-Path -LiteralPath $ExecutablePath -PathType Leaf)) {
    throw "Missing packaged executable: $ExecutablePath"
}
if (-not (Test-Path -LiteralPath $IconPath -PathType Leaf)) {
    throw "Missing packaged icon resource: $IconPath"
}
$RuntimeMarkers = @(
    "PyQt5",
    "matplotlib",
    "numpy",
    "pandas",
    "scipy",
    "docx",
    "lxml"
)
foreach ($marker in $RuntimeMarkers) {
    $markerPath = Join-Path $DistributionRoot $marker
    if (-not (Test-Path -LiteralPath $markerPath)) {
        throw "Missing runtime package directory: $marker"
    }
}

$QtPlatformPlugin = Get-ChildItem -LiteralPath $DistributionRoot -Recurse -File |
    Where-Object {
        $_.Name -eq "qwindows.dll" -and
        $_.Directory.Name -eq "platforms" -and
        $_.FullName -match "PyQt5"
    } |
    Select-Object -First 1
if (-not $QtPlatformPlugin) {
    throw "PyQt5 Windows platform plugin was not packaged."
}

$MatplotlibFont = Get-ChildItem -LiteralPath $DistributionRoot -Recurse -File |
    Where-Object {
        $_.Extension -eq ".ttf" -and $_.FullName -match "matplotlib"
    } |
    Select-Object -First 1
if (-not $MatplotlibFont) {
    throw "matplotlib font data was not packaged."
}

$PortableFiles = Get-ChildItem -LiteralPath $DistributionRoot -Recurse -File |
    Where-Object { $_.Extension.ToLowerInvariant() -in @(".exe", ".dll", ".pyd") } |
    Sort-Object FullName
if ($RequireSignature) {
    foreach ($file in $PortableFiles) {
        $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
        if ($signature.Status -ne "Valid") {
            throw "Authenticode validation failed for $($file.Name): $($signature.Status)"
        }
    }
}

foreach ($requiredMetadata in @(
    "build-manifest.json",
    "sbom.cdx.json",
    "third-party-components.json"
)) {
    if (-not (Test-Path -LiteralPath (Join-Path $DistributionRoot $requiredMetadata) -PathType Leaf)) {
        throw "Missing release metadata: $requiredMetadata"
    }
}

$TempRoot = Join-Path ([IO.Path]::GetTempPath()) (
    "PortableRadarToolbox-verify-" + [guid]::NewGuid().ToString("N")
)
$InstallRoot = Join-Path $TempRoot "installed"
$AppRoot = Join-Path $InstallRoot "PortableRadarToolbox"
$DataRoot = Join-Path $TempRoot "AppData"
$StandardOutput = Join-Path $TempRoot "stdout.log"
$StandardError = Join-Path $TempRoot "stderr.log"

New-Item -ItemType Directory -Path $AppRoot -Force | Out-Null
New-Item -ItemType Directory -Path $DataRoot -Force | Out-Null
try {
    Get-ChildItem -LiteralPath $DistributionRoot -Force |
        Copy-Item -Destination $AppRoot -Recurse -Force

    $savedAppData = $env:APPDATA
    $savedPlatform = $env:QT_QPA_PLATFORM
    try {
        $env:APPDATA = $DataRoot
        $env:QT_QPA_PLATFORM = "offscreen"
        # 用 Python 启动冻结程序，避免 PowerShell 5.1 的 Start-Process 在
        # 环境变量存在大小写重复项（如 NO_PROXY / no_proxy）时抛
        # “字典中的关键字已添加”错误；Python 会按 Windows 语义归一化环境块。
        $SmokeRunner = Join-Path $TempRoot "run_smoke.py"
        @'
import subprocess
import sys

exe, cwd, out_path, err_path = sys.argv[1:5]
with open(out_path, "wb") as out, open(err_path, "wb") as err:
    result = subprocess.run(
        [exe, "--smoke-test"],
        cwd=cwd,
        stdout=out,
        stderr=err,
    )
sys.exit(result.returncode)
'@ | Set-Content -LiteralPath $SmokeRunner -Encoding Ascii
        & $Python $SmokeRunner `
            (Join-Path $AppRoot "PortableRadarToolbox.exe") `
            $AppRoot $StandardOutput $StandardError
        $smokeExitCode = $LASTEXITCODE
    }
    finally {
        $env:APPDATA = $savedAppData
        $env:QT_QPA_PLATFORM = $savedPlatform
    }

    if ($smokeExitCode -ne 0) {
        $stderr = if (Test-Path -LiteralPath $StandardError) {
            Get-Content -LiteralPath $StandardError -Raw
        } else {
            ""
        }
        throw "Packaged smoke test failed with exit code $($smokeExitCode): $stderr"
    }
}
finally {
    $tempFullPath = [IO.Path]::GetFullPath($TempRoot)
    $tempPrefix = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd(
        [IO.Path]::DirectorySeparatorChar
    ) + [IO.Path]::DirectorySeparatorChar
    if ($tempFullPath.StartsWith($tempPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $tempFullPath -Recurse -Force
    }
}

Write-Host "Release directory verified: $DistributionRoot"
