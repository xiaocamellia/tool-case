Add-Type -AssemblyName System.IO.Compression.FileSystem
$p = (Resolve-Path 'artifacts/ui_screenshots_20261203.zip').Path
$z = [System.IO.Compression.ZipFile]::OpenRead($p)
Write-Output ('entries=' + $z.Entries.Count)
$z.Entries | Select-Object -First 4 | ForEach-Object { Write-Output $_.FullName }
$z.Dispose()