<#
  Registra el servidor del panel en el Programador de tareas para que arranque solo al
  iniciar sesión (sin ventana, sin permisos de administrador).

  - Corre: .venv\Scripts\pythonw.exe -m servidor --esperar-red --log datos\servidor.log
  - --esperar-red: si al iniciar sesión todavía no está el anclaje USB, espera; cuando aparece
    (o cambia de IP) el servidor vuelve a abrir sus sockets solo.
  - Si el servidor se cae, Windows lo reinicia (hasta 3 veces, cada minuto).

  Uso (en PowerShell, desde la carpeta del proyecto):
      powershell -ExecutionPolicy Bypass -File scripts\instalar_arranque.ps1
  Para quitarlo: scripts\quitar_arranque.ps1
#>
$ErrorActionPreference = 'Stop'
$nombre = 'Panel tablet'
$raiz = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $raiz '.venv\Scripts\pythonw.exe'

if (-not (Test-Path $pythonw)) {
    throw "No existe $pythonw. Crea primero el entorno virtual (ver README, Instalación)."
}
if (-not (Test-Path (Join-Path $raiz 'config.yaml'))) {
    throw "Falta config.yaml en $raiz (copia config.example.yaml y pon tu token)."
}

$accion = New-ScheduledTaskAction -Execute $pythonw `
    -Argument '-m servidor --esperar-red --log datos\servidor.log' `
    -WorkingDirectory $raiz
$disparador = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$ajustes = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$usuario = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger $disparador -Settings $ajustes `
    -Principal $usuario -Description 'Servidor del panel de control de la tablet (panel-tablet).' -Force | Out-Null

Write-Host "Listo: '$nombre' arrancará al iniciar sesión."
Write-Host "Para arrancarlo ahora:  Start-ScheduledTask -TaskName '$nombre'"
Write-Host "Log:                    $(Join-Path $raiz 'datos\servidor.log')"
