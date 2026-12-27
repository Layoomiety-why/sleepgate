$ErrorActionPreference = 'Stop'
$taskTools = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\.tools'))
$taskSavedEnv = @{}
foreach ($taskVar in 'PATH','CARGO_HOME','RUSTUP_HOME','RUSTFLAGS') {
    $taskSavedEnv[$taskVar] = [Environment]::GetEnvironmentVariable($taskVar,'Process')
}
Push-Location $PSScriptRoot
try {
    if (Test-Path "$taskTools\cargo\bin\cargo.exe") {
        $env:CARGO_HOME = "$taskTools\cargo"
        $env:RUSTUP_HOME = "$taskTools\rustup"
        $env:Path = "$env:CARGO_HOME\bin;$env:Path"
    }
    $taskSysroot = rustc --print sysroot
    if ($LASTEXITCODE -or (rustc -vV) -notcontains 'host: x86_64-pc-windows-gnu') { throw 'Rust x86_64-pc-windows-gnu required' }
    $env:Path = "$taskSysroot\lib\rustlib\x86_64-pc-windows-gnu\bin;$env:Path"
    $env:RUSTFLAGS = '-Clink-self-contained=yes'
    Get-Command windres.exe -ErrorAction Stop | Out-Null
    cargo test --locked
    if ($LASTEXITCODE) { throw 'Rust tests failed' }
    cargo build --release --locked
    if ($LASTEXITCODE) { throw 'Cargo build failed' }
    New-Item -ItemType Directory -Path dist -Force | Out-Null
    Copy-Item -LiteralPath target\release\sleepgate.exe -Destination dist\SleepGate.exe -Force
} finally {
    Pop-Location
    foreach ($taskVar in $taskSavedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($taskVar,$taskSavedEnv[$taskVar],'Process')
    }
}
