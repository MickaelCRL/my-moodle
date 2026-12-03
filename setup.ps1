<#
.SYNOPSIS
  Installe Mon Moodle : environnement Python 3.12+ (.venv), dépendances, build du front.
.EXAMPLE
  .\setup.ps1          # installation complète
  .\setup.ps1 -Dev     # + outils de test (pytest)
#>
param([switch]$Dev)
# 'Continue' et non 'Stop' : sous Windows PowerShell 5.1, avec 'Stop', le moindre message d'un
# programme externe sur stderr (pip, npm…) devient une erreur bloquante. On teste $LASTEXITCODE à la place.
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot

function Test-Python312([string[]]$cmd) {
    try {
        $exe, $rest = $cmd
        & $exe @rest -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
}

$venvPy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$uv = Get-Command uv -ErrorAction SilentlyContinue

if ((Test-Path $venvPy) -and (Test-Python312 @($venvPy))) {
    Write-Host "[ok] .venv existe déjà (Python 3.12+)"
} else {
    if (Test-Path '.venv') { Remove-Item -Recurse -Force '.venv' }
    if ($uv) {
        Write-Host "[..] Création du venv avec uv (télécharge Python 3.12 si besoin)"
        & uv venv --python 3.12 .venv
        if ($LASTEXITCODE -ne 0) { Write-Host "Échec de la création du venv" -ForegroundColor Red; exit 1 }
    } else {
        $candidates = @(@('py', '-3.13'), @('py', '-3.12'), @('python'))
        $found = $null
        foreach ($c in $candidates) { if (Test-Python312 $c) { $found = $c; break } }
        if (-not $found) {
            Write-Host "Python 3.12+ introuvable. Installe-le puis relance ce script, par exemple :" -ForegroundColor Red
            Write-Host "  winget install Python.Python.3.12" -ForegroundColor Yellow
            Write-Host "ou installe uv (https://docs.astral.sh/uv/) : il téléchargera Python tout seul." -ForegroundColor Yellow
            exit 1
        }
        Write-Host "[..] Création du venv avec $($found -join ' ')"
        $exe, $rest = $found
        & $exe @rest -m venv .venv
        if ($LASTEXITCODE -ne 0) { Write-Host "Échec de la création du venv" -ForegroundColor Red; exit 1 }
    }
}

$req = if ($Dev) { 'backend\requirements-dev.txt' } else { 'backend\requirements.txt' }
Write-Host "[..] Installation des dépendances Python ($req)"
if ($uv) {
    & uv pip install --python $venvPy -r $req
} else {
    & $venvPy -m pip --version 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[..] pip absent du venv : installation avec ensurepip"
        & $venvPy -m ensurepip --upgrade
        if ($LASTEXITCODE -ne 0) { Write-Host "Échec de ensurepip" -ForegroundColor Red; exit 1 }
    }
    & $venvPy -m pip install --disable-pip-version-check -r $req
}
if ($LASTEXITCODE -ne 0) { Write-Host "Échec de l'installation Python" -ForegroundColor Red; exit 1 }

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host "Node.js (npm) introuvable : installe Node 20+ (winget install OpenJS.NodeJS.LTS) puis relance." -ForegroundColor Red
    exit 1
}
Write-Host "[..] Installation et build du front"
Push-Location frontend
try {
    if (Test-Path 'package-lock.json') { npm ci --no-audit --no-fund } else { npm install --no-audit --no-fund }
    if ($LASTEXITCODE -ne 0) { Write-Host "Échec de npm install" -ForegroundColor Red; exit 1 }
    npm run build
    if ($LASTEXITCODE -ne 0) { Write-Host "Échec du build du front" -ForegroundColor Red; exit 1 }
} finally { Pop-Location }

$soffice = (Get-Command soffice -ErrorAction SilentlyContinue) -or (Test-Path "$env:ProgramFiles\LibreOffice\program\soffice.exe")
if (-not $soffice) {
    Write-Host "[info] LibreOffice non trouvé : l'aperçu Word/PowerPoint sera en texte seul (facultatif : winget install TheDocumentFoundation.LibreOffice)."
}
Write-Host "`nInstallation terminée. Lance l'appli avec :  .\start.ps1" -ForegroundColor Green
