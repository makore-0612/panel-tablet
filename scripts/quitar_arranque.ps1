<#
  Quita el arranque automático del panel (y detiene el servidor si lo arrancó la tarea).
  Uso: powershell -ExecutionPolicy Bypass -File scripts\quitar_arranque.ps1
#>
$ErrorActionPreference = 'Stop'
$nombre = 'Panel tablet'
$tarea = Get-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue
if ($null -eq $tarea) {
    Write-Host "No hay ninguna tarea '$nombre'."
    exit 0
}
Stop-ScheduledTask -TaskName $nombre
Unregister-ScheduledTask -TaskName $nombre -Confirm:$false
Write-Host "Listo: se quitó '$nombre'."
