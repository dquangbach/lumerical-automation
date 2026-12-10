<#
.SYNOPSIS
    Starts the Lumerical EDA Automation FastAPI server in headless mode and appends logs.
.EXAMPLE
    .\scripts\windows\start_server.ps1 -BindHost tailscale -Port 8000
#>
param(
    [string]$BindHost = "",
    [int]$Port = 0,
    [string]$PythonExe = "D:\22DT3\AI-Projects\.venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$LogsDir = Join-Path $RepoRoot "logs"
New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null
$LogFile = Join-Path $LogsDir "server.log"

if (-not (Test-Path $PythonExe)) {
    $LocalVenv = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $LocalVenv) {
        $PythonExe = $LocalVenv
    } else {
        throw "Python executable not found at '$PythonExe' or '$LocalVenv'."
    }
}

$env:LUMERICAL_HIDE_GUI = "true"
Set-Location $RepoRoot

$ScriptArgs = @("scripts\run_server.py")
if ($BindHost -ne "") {
    $ScriptArgs += @("--host", $BindHost)
}
if ($Port -gt 0) {
    $ScriptArgs += @("--port", "$Port")
}

$Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content -Path $LogFile -Value "=== [$Timestamp] Launching Lumerical EDA Automation Server ==="

& $PythonExe @ScriptArgs *>> $LogFile
exit $LASTEXITCODE
