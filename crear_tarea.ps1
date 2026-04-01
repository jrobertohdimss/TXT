# Ejecuta este script UNA SOLA VEZ como Administrador
# Crea una tarea que arranca el portal automaticamente al iniciar Windows

$carpeta  = "C:\Users\jose.hernandezdia\Documents\Supervicion Personal\movimientos plantilla\txt"
$bat      = "$carpeta\iniciar_portal.bat"
$venv     = "C:\Users\jose.hernandezdia\Documents\Supervicion Personal\movimientos plantilla\.venv\Scripts\python.exe"

# Accion: ejecutar uvicorn directamente con el python del venv (mas confiable que el .bat)
$accion = New-ScheduledTaskAction `
    -Execute $venv `
    -Argument "-m uvicorn app_micros:app --host 0.0.0.0 --port 8022" `
    -WorkingDirectory $carpeta

# Disparador: al iniciar sesion del usuario actual
$disparador = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

# Configuracion: ejecutar aunque no haya red, no detener si lleva mucho tiempo
$config = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Hours 0) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable

# Registrar la tarea
Register-ScheduledTask `
    -TaskName "PortalMicros" `
    -Action $accion `
    -Trigger $disparador `
    -Settings $config `
    -RunLevel Highest `
    -Force

Write-Host ""
Write-Host "Tarea creada correctamente." -ForegroundColor Green
Write-Host "El portal arrancara automaticamente cada vez que inicies sesion." -ForegroundColor Green
Write-Host ""
Write-Host "Para iniciarlo ahora sin reiniciar:" -ForegroundColor Yellow
Write-Host '  Start-ScheduledTask -TaskName "PortalMicros"' -ForegroundColor Cyan
