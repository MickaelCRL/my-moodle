<#
.SYNOPSIS
  Démarre Mon Moodle à l'ouverture de session Windows (tâche planifiée « MonMoodle »).
.EXAMPLE
  .\install-autostart.ps1              # crée/maj la tâche planifiée
  .\install-autostart.ps1 -Remove      # supprime la tâche
  .\install-autostart.ps1 -Startup     # alternative sans tâche : raccourci dans le dossier Démarrage
#>
param(
    [switch]$Remove,
    [switch]$Startup,
    [int]$Port = 8765
)
$ErrorActionPreference = 'Stop'
$taskName = 'MonMoodle'
$start = Join-Path $PSScriptRoot 'start.ps1'
$psArgs = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$start`" -Background -NoBrowser -Port $Port"
$shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'Mon Moodle.lnk'

if ($Remove) {
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
        Write-Host "Tâche planifiée « $taskName » supprimée."
    }
    if (Test-Path $shortcut) { Remove-Item $shortcut; Write-Host "Raccourci de démarrage supprimé." }
    exit 0
}

if ($Startup) {
    $wsh = New-Object -ComObject WScript.Shell
    $lnk = $wsh.CreateShortcut($shortcut)
    $lnk.TargetPath = 'powershell.exe'
    $lnk.Arguments = $psArgs
    $lnk.WorkingDirectory = $PSScriptRoot
    $lnk.WindowStyle = 7  # réduit
    $lnk.Save()
    Write-Host "Raccourci créé : $shortcut"
    exit 0
}

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $psArgs -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT30S'  # laisse le réseau se connecter
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
try {
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description "Mon Moodle (serveur local 127.0.0.1:$Port)" -Force | Out-Null
    Write-Host "Tâche planifiée « $taskName » créée : Mon Moodle démarrera à chaque ouverture de session." -ForegroundColor Green
    Write-Host "Tester tout de suite :  Start-ScheduledTask -TaskName $taskName"
} catch {
    Write-Host "Impossible de créer la tâche planifiée : $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Relance ce script dans un PowerShell « Exécuter en tant qu'administrateur »,"
    Write-Host "ou utilise l'alternative sans droits admin :  .\install-autostart.ps1 -Startup"
    exit 1
}
