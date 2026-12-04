# Remove the two scheduled tasks and stop the dashboard server:
#   powershell -ExecutionPolicy Bypass -File scripts\uninstall_tasks.ps1
foreach ($name in 'SisulOpinionDailyCollect', 'SisulOpinionDashboardServer') {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "삭제: $name"
    }
}
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*run_server.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -Confirm:$false }
