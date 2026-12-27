[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet('check','build','test','verify','flash','usb','ping','adc')]
    [string]$Action = 'check',
    [string]$Port = 'auto',
    [string]$SerialNumber,
    [string]$CubeRoot = 'D:\stm32cubeide',
    [switch]$Lab
)
$ErrorActionPreference = 'Stop'
$oldPath = $env:Path
Push-Location -LiteralPath $PSScriptRoot
try {
    $bins = Get-ChildItem -Directory -Path "$CubeRoot\*\STM32CubeIDE\plugins\com.st.stm32cube.ide.mcu.externaltools.*\tools\bin" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending
    if ($bins) { $env:Path = ($bins.FullName -join ';') + ';' + $env:Path }
    if ($Action -in 'ping','usb','adc') {
        $scriptFile = if ($Action -ne 'usb') { 'tests/h2_ping.py' } else { 'tests/test_protocol.py' }
        $usbArgs = @($Port)
        if ($Action -eq 'adc') { $usbArgs += '--adc' }
        python -B $scriptFile @usbArgs
        if ($LASTEXITCODE -ne 0) { throw 'USB CDC check failed.' }
        return
    }
    if ($Action -in 'check','test','flash') {
        python -B tests/test_protocol.py
        if ($LASTEXITCODE -ne 0) { throw 'Offline tests failed.' }
        python -B tests/test_approach.py
        if ($LASTEXITCODE -ne 0) { throw 'Approach tests failed.' }
        if ($Action -eq 'test') { return }
    }
    $build = if ($Lab) { 'build-lab' } else { 'build-win' }
    if ($Lab) { Write-Warning 'H2 v1.8 LAB: full Z range, baseline, polarity and lock-loss stops disabled.' }
    cmake -S . -B $build -G Ninja -DCMAKE_EXPORT_COMPILE_COMMANDS=ON "-DSTM_LAB=$($Lab.IsPresent)"
    if ($LASTEXITCODE -ne 0) { throw 'CMake configure failed.' }
    cmake --build $build --parallel 8
    if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
    $image = "$build/stm32h7_self_controller.bin"
    Get-FileHash -LiteralPath $image -Algorithm SHA256 | Format-List
    if ($Action -in 'flash','verify') {
        $options = @()
        if ($SerialNumber) { $options += @('--sn', $SerialNumber) }
        python -B tools/program_h7.py $Action $image @options
        if ($LASTEXITCODE -ne 0) { throw 'ST-LINK operation failed.' }
    }
} finally {
    $env:Path = $oldPath
    Pop-Location
}
