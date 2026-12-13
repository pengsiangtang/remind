#Requires -Version 5.1
param([switch]$StartNow)

$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$venv = Join-Path $project '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'

if (!(Test-Path -LiteralPath $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m venv $venv
    } else {
        & python -m venv $venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
}

& $python -c "import sys, struct, tkinter; assert sys.version_info >= (3, 10) and struct.calcsize('P') == 8, 'Install 64-bit Python 3.10 or newer with Tk support.'"
if ($LASTEXITCODE -ne 0) { throw 'The virtual environment needs 64-bit Python 3.10+ with Tk.' }
& $python -m pip install -r (Join-Path $project 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }

$taskName = 'Remind Bedtime'
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$daemon = Join-Path $project 'daemon.py'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"{0}"' -f $daemon) -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
& (Join-Path $project 'shortcut.ps1') -Project $project

$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($userPath -split ';') -notcontains $project) {
    $updatedPath = (@($userPath, $project) | Where-Object { $_ }) -join ';'
    [Environment]::SetEnvironmentVariable('Path', $updatedPath, 'User')
}
if (($env:Path -split ';') -notcontains $project) {
    $env:Path += ";$project"
}

if ($StartNow) {
    Start-ScheduledTask -TaskName $taskName
    Write-Host 'Remind is registered at sign-in and Task Scheduler was asked to start it.'
} else {
    Write-Host 'Remind is registered and will start at your next sign-in.'
}
Write-Host 'Run remind status. Sign out and back in if an existing terminal cannot find remind.'
