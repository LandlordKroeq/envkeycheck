[CmdletBinding()]
param(
    [ValidateSet('Release', 'Debug')]
    [string]$Configuration = 'Release',
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
$cmakeCommand = Get-Command cmake -ErrorAction SilentlyContinue
$cmakeExe = if ($cmakeCommand) { $cmakeCommand.Source } else { $null }
if (-not $cmakeExe) {
    $vswhereExe = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (Test-Path -LiteralPath $vswhereExe) {
        $installation = & $vswhereExe -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
        if ($installation) {
            $candidate = Join-Path $installation 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
            if (Test-Path -LiteralPath $candidate) { $cmakeExe = $candidate }
        }
    }
}
if (-not $cmakeExe) { throw 'CMake was not found. Install CMake or the Visual Studio C++ CMake tools.' }
$buildDir = Join-Path $PSScriptRoot 'build'
$testing = if ($SkipTests) { 'OFF' } else { 'ON' }
& $cmakeExe -S $PSScriptRoot -B $buildDir -A x64 "-DBUILD_TESTING=$testing"
if ($LASTEXITCODE -ne 0) { throw "CMake configure failed: $LASTEXITCODE" }
& $cmakeExe --build $buildDir --config $Configuration
if ($LASTEXITCODE -ne 0) { throw "Build failed: $LASTEXITCODE" }
if (-not $SkipTests) {
    $ctestExe = Join-Path (Split-Path -Parent $cmakeExe) 'ctest.exe'
    if (-not (Test-Path -LiteralPath $ctestExe)) {
        $ctestCommand = Get-Command ctest -ErrorAction Stop
        $ctestExe = $ctestCommand.Source
    }
    & $ctestExe --test-dir $buildDir -C $Configuration --output-on-failure
    if ($LASTEXITCODE -ne 0) { throw "Tests failed: $LASTEXITCODE" }
}
Write-Output "Built: $(Join-Path $buildDir "$Configuration\envkeycheck.exe")"
