# Lance le test de bout en bout : faux Gemini + application (données temporaires) + Edge sans fenêtre.
# Usage : powershell -ExecutionPolicy Bypass -File tests\run_e2e.ps1
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Tmp = Join-Path $env:TEMP ("englishcoach-e2e-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force (Join-Path $Tmp 'data') | Out-Null
$env:PYTHONDONTWRITEBYTECODE = '1'
$fake = Start-Process python -ArgumentList 'tests\fake_gemini.py', '47998' -WorkingDirectory $Root -PassThru -WindowStyle Hidden
$app = Start-Process python -ArgumentList '-m', 'app.main', '--no-browser', '--no-idle-exit', '--port', '47830',
    '--data-dir', "`"$Tmp\data`"", '--gemini-url', 'http://127.0.0.1:47998', '--update-url', 'http://127.0.0.1:47998/update' -WorkingDirectory $Root -PassThru -WindowStyle Hidden
try {
    Start-Sleep 2
    node (Join-Path $Root 'tests\e2e_cdp.mjs') 'http://127.0.0.1:47830/' (Join-Path $Tmp 'out')
    Write-Host "`nCaptures d'écran : $Tmp\out"
} finally {
    Stop-Process -Id $app.Id, $fake.Id -Force -ErrorAction SilentlyContinue
}
