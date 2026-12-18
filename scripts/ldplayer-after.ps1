$ErrorActionPreference = 'Stop'
$Python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
& $Python -X utf8 (Join-Path $PSScriptRoot 'ldplayer_after.py')
exit $LASTEXITCODE
