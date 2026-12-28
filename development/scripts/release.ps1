param(
    [Parameter(Mandatory=$true)][string]$Version,
    [switch]$Publish,
    [switch]$AddInstaller,
    [switch]$VerifyDownload,
    [string]$ExePath,
    [string]$Repo,
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$taskArguments = @('-B', (Join-Path $PSScriptRoot 'versioning.py'), 'release', '--version', $Version)
if ($ExePath) { $taskArguments += @('--exe', $ExePath) }
if ($Repo) { $taskArguments += @('--repo', $Repo) }
if ($Publish) { $taskArguments += '--publish' }
if ($AddInstaller) { $taskArguments += '--add-installer' }
if ($VerifyDownload) { $taskArguments += '--verify-download' }
& $Python @taskArguments
if ($LASTEXITCODE -ne 0) { throw 'SleepGate release failed; existing assets were not overwritten.' }
