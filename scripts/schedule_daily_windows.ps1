# Schedules TORC's after-close routine (python -m options_analyst.cli daily)
# every weekday. Run once from the project folder in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\schedule_daily_windows.ps1
# Optional: -Time "16:45"  (your computer's local time; pick ~15 min after the
# 4:00pm New York close, e.g. "13:45" on Pacific time).
# It runs while you are signed in to Windows (no password is stored). If the
# laptop was off or signed out at that time, it runs at your next sign-in.
# Remove it later with:  Unregister-ScheduledTask -TaskName "TORC daily" -Confirm:$false
param([string]$Time = "16:45")

$project = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $project ".venv\Scripts\python.exe"
if (Test-Path $venvPython) { $python = $venvPython }
else {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { Write-Error "Python not found. Install it or create .venv first."; exit 1 }
    $python = $cmd.Source
}
New-Item -ItemType Directory -Force -Path (Join-Path $project "var") | Out-Null
$log = Join-Path $project "var\daily.log"

$action = New-ScheduledTaskAction -Execute "cmd.exe" `
    -Argument "/c `"`"$python`" -m options_analyst.cli daily >> `"$log`" 2>&1`"" `
    -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "TORC daily" -Action $action -Trigger $trigger -Settings $settings `
    -Description "TORC: refresh rates, VIX and earnings, record option chains, probation, news and briefing" -Force | Out-Null

Write-Host "Scheduled 'TORC daily' on weekdays at $Time. Output goes to $log"
Write-Host "Runs while you are signed in. If the laptop was off or asleep at that time, it runs as soon as it is back on."
