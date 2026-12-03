<#
.SYNOPSIS
  Lance Mon Moodle sur http://127.0.0.1:<port> (jamais exposé sur le réseau).
.EXAMPLE
  .\start.ps1                       # console visible, ouvre le navigateur (Ctrl+C pour arrêter)
  .\start.ps1 -Background           # sans console (journal : data\server.log)
  .\start.ps1 -Background -NoBrowser   # utilisé par le démarrage avec Windows
#>
param(
    [switch]$Background,
    [switch]$NoBrowser,
    [int]$Port = 8765
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$pyw = Join-Path $root '.venv\Scripts\pythonw.exe'
$url = "http://127.0.0.1:$Port/"

if (-not (Test-Path $py)) {
    Write-Host "Environnement absent : lance d'abord .\setup.ps1" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path (Join-Path $root 'frontend\dist\index.html'))) {
    Write-Host "[attention] Front non buildé : lance .\setup.ps1 (ou npm run build dans frontend)." -ForegroundColor Yellow
}

function Test-Running {
    try {
        Invoke-WebRequest "${url}api/status" -UseBasicParsing -TimeoutSec 2 | Out-Null
        return $true
    } catch { return $false }
}

if (Test-Running) {
    Write-Host "Mon Moodle tourne déjà sur $url"
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

$env:MYMOODLE_PORT = "$Port"
$backend = Join-Path $root 'backend'

if ($Background) {
    $exe = if (Test-Path $pyw) { $pyw } else { $py }
    Start-Process -FilePath $exe -ArgumentList '-m', 'app' -WorkingDirectory $backend -WindowStyle Hidden
    for ($i = 0; $i -lt 30 -and -not (Test-Running); $i++) { Start-Sleep -Milliseconds 500 }
    if (Test-Running) {
        Write-Host "Mon Moodle lancé en arrière-plan : $url  (arrêt : .\stop.ps1)"
        if (-not $NoBrowser) { Start-Process $url }
    } else {
        Write-Host "Le serveur ne répond pas. Regarde data\server.log" -ForegroundColor Red
        exit 1
    }
} else {
    if (-not $NoBrowser) {
        # Ouvre le navigateur dès que le serveur répond
        Start-Job -ScriptBlock {
            param($u)
            for ($i = 0; $i -lt 40; $i++) {
                try { Invoke-WebRequest "${u}api/status" -UseBasicParsing -TimeoutSec 1 | Out-Null; Start-Process $u; break }
                catch { Start-Sleep -Milliseconds 500 }
            }
        } -ArgumentList $url | Out-Null
    }
    Write-Host "Mon Moodle : $url   (Ctrl+C pour arrêter)"
    Push-Location $backend
    # Les journaux du serveur passent par stderr : ne pas les traiter comme des erreurs.
    $ErrorActionPreference = 'Continue'
    try { & $py -m app } finally { Pop-Location }
}
