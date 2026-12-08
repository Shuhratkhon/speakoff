# Copy the newest Speakoff database backup from the Tokyo VPS to this PC (user, 2026-12-07: "every 2 weeks, on this PC").
# Run by the Windows task "Speakoff backup" every 14 days (if the PC is off then, it runs the next time it's on).
# Saved in D:\SpeakoffBackups. Only the 2 newest are kept: the privacy policy promises deleted accounts leave the
# backups within 30 days. The files are encrypted; opening one needs server\data\keys\backup.key (copied there too).
# Restore: python -m server.backup restore D:\SpeakoffBackups\app-YYYY-MM-DD.db.enc   (with the server stopped)
$ErrorActionPreference = "Stop"
$dest = "D:\SpeakoffBackups"
$key = "$env:USERPROFILE\.ssh\speakoff_vps"
$hostName = "root@204.57.35.205"
$ssh = "$env:WINDIR\System32\OpenSSH"
New-Item -ItemType Directory -Force $dest | Out-Null
$log = Join-Path $dest "backup.log"
try {
    $newest = (& "$ssh\ssh.exe" -i $key -o BatchMode=yes $hostName "ls -1 /opt/speakoff/server/data/backups/app-*.db.enc | sort | tail -1").Trim()
    if (-not $newest) { throw "no backup found on the server" }
    & "$ssh\scp.exe" -i $key -o BatchMode=yes -q "${hostName}:$newest" $dest
    if ($LASTEXITCODE -ne 0) { throw "scp failed ($LASTEXITCODE)" }
    $root = Split-Path -Parent $PSScriptRoot
    Copy-Item "$root\server\data\keys\backup.key" (Join-Path $dest "backup.key") -Force
    Get-ChildItem $dest -Filter "app-*.db.enc" | Sort-Object Name -Descending | Select-Object -Skip 2 | Remove-Item -Force
    Add-Content $log "$(Get-Date -Format s) ok $(Split-Path -Leaf $newest)"
} catch {
    Add-Content $log "$(Get-Date -Format s) FAILED $($_.Exception.Message)"
    exit 1
}
