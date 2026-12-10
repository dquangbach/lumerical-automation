<#
.SYNOPSIS
    Stops and removes the LumericalAutomationServer Windows Scheduled Task.
#>
param(
    [string]$TaskName = "LumericalAutomationServer"
)

$ErrorActionPreference = "Stop"
$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $Existing) {
    Write-Host "Scheduled Task '$TaskName' is not registered."
    exit 0
}

Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Removed Scheduled Task '$TaskName'."
