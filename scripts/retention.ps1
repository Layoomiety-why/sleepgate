param(
    [switch]$Apply,
    [string[]]$Milestone = @(),
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$taskArguments = @('-B', (Join-Path $PSScriptRoot 'versioning.py'), 'retention')
if ($Apply) { $taskArguments += '--apply' }
foreach ($taskVersion in $Milestone) { $taskArguments += @('--milestone', $taskVersion) }
& $Python @taskArguments
if ($LASTEXITCODE -ne 0) { throw 'SleepGate retention failed. Inspect local verification receipts.' }
