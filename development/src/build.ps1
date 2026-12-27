param([string]$Python = 'python', [string]$Destination = "$PSScriptRoot\dist")
$ErrorActionPreference = 'Stop'
$taskBuildEnv = Join-Path $PSScriptRoot '.build-venv'
if (-not (Test-Path -LiteralPath "$taskBuildEnv\Scripts\python.exe")) {
    & $Python -m venv $taskBuildEnv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create build environment' }
}
$taskBuildPython = Join-Path $taskBuildEnv 'Scripts\python.exe'
& $taskBuildPython -m pip install 'pyinstaller==6.17.0' 'pystray==0.19.5' 'Pillow==11.3.0' 'tkTimePicker==2.0.2'
if ($LASTEXITCODE -ne 0) { throw 'Could not install PyInstaller' }
& $taskBuildPython -m PyInstaller --noconfirm --clean --onefile --windowed --name SleepGate --distpath $Destination --workpath "$PSScriptRoot\.build" --specpath "$PSScriptRoot\.build" --icon "$PSScriptRoot\icon.ico" --add-data "$PSScriptRoot\about.png;." --add-data "$PSScriptRoot\icon.ico;." --add-data "$PSScriptRoot\TKTIMEPICKER_LICENSE.txt;." --copy-metadata tkTimePicker --hidden-import pystray._win32 "$PSScriptRoot\app.py"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Write-Host "Built: $Destination\SleepGate.exe"
