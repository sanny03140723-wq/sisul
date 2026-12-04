# Register the two Windows scheduled tasks for this folder (run in PowerShell, no admin needed):
#   powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1
#
#   SisulOpinionDailyCollect     every day 01:00  python scripts\run_daily.py   (collect, judge, 30-day cleanup, preview)
#   SisulOpinionDashboardServer  at logon + every 5 min  pythonw scripts\run_server.py  (exits at once if already running)
#
# Registering again replaces the tasks, so moving the folder only needs this script to be run again.
# The tasks run only while this Windows user is logged in (a locked screen is fine).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction Stop).Source
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw = $python }
if (-not (Test-Path (Join-Path $root '.env'))) { Write-Warning '.env 파일이 없습니다. 키를 넣기 전까지 수집은 실패합니다.' }
$user = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

$collect = New-ScheduledTaskAction -Execute $python -Argument "-X utf8 `"$root\scripts\run_daily.py`"" -WorkingDirectory $root
$collectAt = New-ScheduledTaskTrigger -Daily -At '01:00'
$collectSettings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'SisulOpinionDailyCollect' -Action $collect -Trigger $collectAt -Settings $collectSettings `
    -Principal $principal -Description '서울시설공단 여론 일일 수집 (01:00)' -Force | Out-Null

$serve = New-ScheduledTaskAction -Execute $pythonw -Argument "-X utf8 `"$root\scripts\run_server.py`"" -WorkingDirectory $root
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$watch = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
$serveSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'SisulOpinionDashboardServer' -Action $serve -Trigger @($atLogon, $watch) -Settings $serveSettings `
    -Principal $principal -Description '서울시설공단 여론 대시보드 서버 (http://127.0.0.1:8765/monitor)' -Force | Out-Null
Start-ScheduledTask -TaskName 'SisulOpinionDashboardServer'

Write-Host "등록 완료: $root"
Write-Host "  매일 01:00 수집 · 대시보드 http://127.0.0.1:8765/monitor"
