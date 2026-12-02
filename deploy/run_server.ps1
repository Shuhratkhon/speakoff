# Speakoff on this PC (user, 2026-12-02): keeps the app running; if it stops, it starts again after 15 seconds.
# Started hidden at Windows login by deploy/speakoff_autostart.vbs (in the Startup folder). Log: logs/server.log
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$log = Join-Path $root "logs\server.log"
while ($true) {
    if (-not (Test-NetConnection -ComputerName 127.0.0.1 -Port 5000 -InformationLevel Quiet -WarningAction SilentlyContinue)) {
        Add-Content $log "$(Get-Date -Format s) starting Speakoff"
        & "$root\.venv\Scripts\python.exe" "$root\server\app.py" *>> $log
        Add-Content $log "$(Get-Date -Format s) Speakoff stopped (exit $LASTEXITCODE), restarting in 15 s"
    }
    Start-Sleep -Seconds 15
}
