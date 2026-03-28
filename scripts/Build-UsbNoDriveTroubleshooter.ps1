param(
    [string]$StageRoot = "C:\build\usb-no-drive-troubleshooter-src"
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$specPath = Join-Path $projectRoot "UsbNoDriveTroubleshooter.spec"
$distSource = Join-Path $StageRoot "dist\UsbNoDriveTroubleshooter.exe"
$distTargetDir = Join-Path $projectRoot "dist"
$distTarget = Join-Path $distTargetDir "UsbNoDriveTroubleshooter.exe"

Write-Host "[1/5] Preparing stage directory: $StageRoot"
if (Test-Path $StageRoot) {
    Remove-Item -Recurse -Force $StageRoot
}
New-Item -ItemType Directory -Force -Path $StageRoot | Out-Null

Write-Host "[2/5] Copying project files"
robocopy $projectRoot $StageRoot /E /NFL /NDL /NJH /NJS /NP /XD build dist __pycache__ reports | Out-Null
if ($LASTEXITCODE -gt 7) {
    throw "robocopy failed with exit code $LASTEXITCODE"
}

Write-Host "[3/5] Building executable with PyInstaller"
Push-Location $StageRoot
try {
    pyinstaller --clean --noconfirm UsbNoDriveTroubleshooter.spec
}
finally {
    Pop-Location
}

if (-not (Test-Path $distSource)) {
    throw "Build succeeded but executable was not found: $distSource"
}

Write-Host "[4/5] Copying executable back to project dist folder"
New-Item -ItemType Directory -Force -Path $distTargetDir | Out-Null
Copy-Item -Force $distSource $distTarget

Write-Host "[5/5] Done"
Get-Item $distTarget | Select-Object FullName,Length,LastWriteTime
