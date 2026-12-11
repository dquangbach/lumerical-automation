<#
.SYNOPSIS
    Operator dashboard: checks Ansys License port 1055, Tailscale IP, Scheduled Task, and /health.
#>
param(
    [string]$TaskName = "LumericalAutomationServer",
    [string]$HealthUrl = ""
)

$ErrorActionPreference = "Continue"
Write-Host "========================================================================"
Write-Host "Lumerical EDA Automation - Always-Ready Status Check"
Write-Host "========================================================================"

# 1. Ansys License Manager TCP port 1055
$LicOk = $false
try {
    $Tcp = New-Object System.Net.Sockets.TcpClient
    $Async = $Tcp.BeginConnect("127.0.0.1", 1055, $null, $null)
    if ($Async.AsyncWaitHandle.WaitOne(500, $false) -and $Tcp.Connected) {
        $LicOk = $true
    }
    $Tcp.Close()
} catch {}
Write-Host ("Ansys License (127.0.0.1:1055) : " + ($(if ($LicOk) { "REACHABLE" } else { "NOT REACHABLE (Start ANSYS License Manager)" })))

# 2. Tailscale IPv4
$TailscaleIp = $null
$TailscaleExe = "C:\Program Files\Tailscale\tailscale.exe"
if (Test-Path $TailscaleExe) {
    $Out = & $TailscaleExe ip -4 2>$null
    if ($LASTEXITCODE -eq 0 -and $Out) {
        $TailscaleIp = ($Out | Select-Object -First 1).Trim()
    }
}
Write-Host ("Tailscale IPv4                 : " + ($(if ($TailscaleIp) { $TailscaleIp } else { "unavailable (check Tailscale daemon)" })))

# 3. Scheduled Task status
$Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $Task) {
    Write-Host ("Scheduled Task ($TaskName) : " + $Task.State)
} else {
    Write-Host "Scheduled Task ($TaskName) : NOT REGISTERED"
}

# 4. FastAPI /health check
if ($HealthUrl -eq "") {
    if ($TailscaleIp) {
        $HealthUrl = "http://${TailscaleIp}:8000/health"
    } else {
        $HealthUrl = "http://127.0.0.1:8000/health"
    }
}
Write-Host "Probing FastAPI health         : $HealthUrl"
try {
    $Resp = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 10
    Write-Host ("Server status                  : " + $Resp.status + " (ready_for_simulation=" + $Resp.ready_for_simulation + ")")
    Write-Host ("Available solvers              : " + ($Resp.available_solvers -join ", "))
    Write-Host ("MIT Meep backend               : available=" + $Resp.meep.available + ", mode=" + $Resp.meep.mode + ", version=" + $Resp.meep.version + ", mpb=" + $Resp.meep.mpb_available)
    Write-Host ("Queue                          : running=" + $Resp.queue.running_jobs + ", queued=" + $Resp.queue.queued_jobs + ", max=" + $Resp.queue.max_concurrent_jobs)
    if ($Resp.warnings.Count -gt 0) {
        Write-Host "Warnings:"
        foreach ($w in $Resp.warnings) { Write-Host "  - $w" }
    }
} catch {
    Write-Host "Server status                  : UNREACHABLE ($($_.Exception.Message))"
}
Write-Host "========================================================================"
