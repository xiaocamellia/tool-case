Add-Type -AssemblyName System.IO.Compression.FileSystem
$items = @('reports/T1/UI评审落实-第一批P0-2026-12-03.md','reports/T1/已落实14条-证据索引.md')
Compress-Archive -Path $items -DestinationPath 'artifacts/ui_review_batch1_20261203.zip' -Force
$p = (Resolve-Path 'artifacts/ui_review_batch1_20261203.zip').Path
$z = [System.IO.Compression.ZipFile]::OpenRead($p)
Write-Output ('entries=' + $z.Entries.Count + ' size=' + (Get-Item $p).Length)
$z.Dispose()