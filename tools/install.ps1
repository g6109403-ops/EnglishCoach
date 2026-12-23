# Installation d'English Coach : copie l'application dans un dossier permanent, puis crée les
# raccourcis Bureau et menu Démarrer. Les raccourcis ne doivent jamais viser le dossier d'origine :
# lancé depuis un ZIP non extrait, c'est un dossier temporaire que Windows supprime ensuite.
param([switch]$Uninstall, [switch]$Quiet)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Dest = Join-Path $env:LOCALAPPDATA 'Programs\EnglishCoach'  # distinct des données (EnglishLearning)
# Même liste que ITEMS dans app/updater.py
$Items = @('app', 'web', 'tools', 'EnglishCoach.pyw', 'Installer.bat', 'Desinstaller.bat', 'README.md')
$Name = 'English Coach'
$Desktop = [Environment]::GetFolderPath('Desktop')
$Programs = [Environment]::GetFolderPath('Programs')
$Links = @((Join-Path $Desktop "$Name.lnk"), (Join-Path $Programs "$Name.lnk"))

function Say($msg, $color = 'Gray') { Write-Host $msg -ForegroundColor $color }

if ($Uninstall) {
    foreach ($l in $Links) { if (Test-Path $l) { Remove-Item $l -Force; Say "Supprimé : $l" } }
    foreach ($i in $Items + '.update') {
        $p = Join-Path $Dest $i
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
    }
    if ((Test-Path -LiteralPath $Dest) -and -not (Get-ChildItem -LiteralPath $Dest -Force)) { Remove-Item -LiteralPath $Dest -Force }
    Say "`nApplication et raccourcis supprimés. Vos données de progression sont conservées dans :" 'Green'
    Say "  $env:LOCALAPPDATA\EnglishLearning"
    Say "Supprimez ce dossier manuellement si vous souhaitez tout effacer."
    return
}

Say "=== Installation d'English Coach ===`n" 'Cyan'

# 1. Trouver Python 3.10+ (pythonw.exe : lancement sans fenêtre de console)
function Find-Pythonw {
    $candidates = @()
    try {
        $py = (Get-Command py.exe -ErrorAction Stop).Source
        $exe = & $py -3 -c "import sys; print(sys.executable)" 2>$null
        if ($exe) { $candidates += $exe.Trim() }
    } catch {}
    try { $candidates += (Get-Command python.exe -ErrorAction Stop).Source } catch {}
    $candidates += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object FullName
    foreach ($c in $candidates) {
        if (-not $c -or $c -like '*WindowsApps*') { continue }  # alias du Microsoft Store (pas un vrai Python)
        $ok = & $c -c "import sys; print(1 if sys.version_info >= (3, 10) else 0)" 2>$null
        if ($ok -eq '1') {
            $w = Join-Path (Split-Path $c) 'pythonw.exe'
            if (Test-Path $w) { return $w }
        }
    }
    return $null
}

$pyw = Find-Pythonw
if (-not $pyw) {
    Say "Python 3.10 ou plus récent est nécessaire (gratuit, environ 30 Mo)." 'Yellow'
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($winget) {
        $ans = Read-Host "L'installer maintenant avec winget ? (O/N)"
        if ($ans -match '^[oOyY]') {
            & winget install --id Python.Python.3.13 -e --scope user --accept-package-agreements --accept-source-agreements
            $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
            $pyw = Find-Pythonw
        }
    }
    if (-not $pyw) {
        Say "`nInstallez Python depuis https://www.python.org/downloads/ (cochez « Add python.exe to PATH »)," 'Yellow'
        Say "puis relancez « Installer.bat »." 'Yellow'
        Start-Process 'https://www.python.org/downloads/'
        exit 1
    }
}
Say "Python trouvé : $pyw" 'Green'

# 2. Copier l'application dans son dossier permanent (remplace la version précédente)
if ($Root.TrimEnd('\') -ne $Dest) {
    $missing = @($Items | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Root $_)) })
    if ($missing) {
        Say "Fichiers manquants : $($missing -join ', ')" 'Red'
        Say "Extrayez tout le ZIP (clic droit > Extraire tout), puis relancez « Installer.bat »." 'Yellow'
        exit 1
    }
    New-Item -ItemType Directory -Force $Dest | Out-Null
    foreach ($i in $Items) {
        $p = Join-Path $Dest $i
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
        Copy-Item -LiteralPath (Join-Path $Root $i) -Destination $p -Recurse -Force
    }
    Say "Application copiée dans : $Dest" 'Green'
}

# 3. Créer les raccourcis
$shell = New-Object -ComObject WScript.Shell
foreach ($l in $Links) {
    $s = $shell.CreateShortcut($l)
    $s.TargetPath = $pyw
    $s.Arguments = '"' + (Join-Path $Dest 'EnglishCoach.pyw') + '"'
    $s.WorkingDirectory = $Dest
    $s.IconLocation = (Join-Path $Dest 'web\EnglishCoach.ico') + ',0'
    $s.Description = "English Coach - votre professeur d'anglais"
    $s.Save()
    Say "Raccourci créé : $l" 'Green'
}

Say "`nInstallation terminée !" 'Cyan'
Say "Lancez « English Coach » depuis le Bureau ou le menu Démarrer."
Say "La clé API Gemini se configure dans l'application : Paramètres > Intelligence artificielle."
if (-not $Quiet) {
    $ans = Read-Host "`nOuvrir English Coach maintenant ? (O/N)"
    if ($ans -match '^[oOyY]') { Start-Process $pyw -ArgumentList ('"' + (Join-Path $Dest 'EnglishCoach.pyw') + '"') -WorkingDirectory $Dest }
}
