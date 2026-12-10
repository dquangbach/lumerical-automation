<#
.SYNOPSIS
    Registers a Windows Scheduled Task so the Lumerical EDA FastAPI server stays always-ready.
.DESCRIPTION
    Runs under the current user account on logon (avoiding Windows Session 0 Qt/Lumerical
    environment issues), disables idle/battery/execution time cutoffs, and automatically
    restarts the server every minute if it exits unexpectedly.
.EXAMPLE
    .\scripts\windows\register_autostart.ps1 -BindHost tailscale -Port 8000
#>
param(
    [string]$TaskName = "LumericalAutomationServer",
    [string]$BindHost = "tailscale",
    [int]$Port = 8000,
    [string]$PythonExe = "D:\22DT3\AI-Projects\.venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
$StartScript = (Resolve-Path (Join-Path $PSScriptRoot "start_server.ps1")).Path
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

$ArgString = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartScript`" -BindHost `"$BindHost`" -Port $Port -PythonExe `"$PythonExe`""
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $ArgString -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Always-ready FastAPI + Lumerical 2024 R1 solver worker for MacBook Agentic RAG over Tailscale." `
    -Force | Out-Null

Write-Host "Registered Windows Scheduled Task '$TaskName'."
Write-Host "To start it immediately, run: Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "To inspect status, run: .\scripts\windows\check_service_status.ps1"
