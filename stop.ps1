<#
.SYNOPSIS
  Arrête Mon Moodle (le processus qui écoute sur 127.0.0.1:<port>).
#>
param([int]$Port = 8765)
$conns = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $conns) {
    Write-Host "Mon Moodle ne tourne pas sur le port $Port."
    exit 0
}
foreach ($c in $conns) {
    $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
    if ($p -and $p.ProcessName -like 'python*') {
        Stop-Process -Id $p.Id -Confirm:$false
        Write-Host "Arrêté (PID $($p.Id))."
    } elseif ($p) {
        Write-Host "Le port $Port est utilisé par $($p.ProcessName) (PID $($p.Id)) : pas touché." -ForegroundColor Yellow
    }
}
