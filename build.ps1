param(
    [switch]$KeepBuild
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    throw "找不到 .venv\Scripts\python.exe，请先运行: python -m venv .venv && .venv\Scripts\python -m pip install -r requirements.txt"
}
if (-not (Test-Path (Join-Path $PSScriptRoot "bin\SimConnect.dll"))) {
    throw "缺少 bin\SimConnect.dll"
}

& $py -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name OpenVR_MSFS_Adapter `
    --add-binary "bin\SimConnect.dll;bin" `
    --add-data "SimConnect.cfg;." `
    --collect-all openvr `
    --collect-all SimConnect `
    "main.py"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 失败，退出码 $LASTEXITCODE"
}

$dist = Join-Path $PSScriptRoot "dist"
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "SimConnect.cfg") -Destination (Join-Path $dist "SimConnect.cfg") -Force
# Keep the distributable folder self-contained: README and license text
# travel with the executable.
foreach ($doc in @("readme.md", "CONTRIBUTORS.md", "LICENSE", "THIRD_PARTY_NOTICES.md")) {
    $srcDoc = Join-Path $PSScriptRoot $doc
    if (Test-Path $srcDoc) {
        Copy-Item -LiteralPath $srcDoc -Destination (Join-Path $dist $doc) -Force
    }
}
$licenseDir = Join-Path $PSScriptRoot "licenses"
if (Test-Path $licenseDir) {
    $distLicenseDir = Join-Path $dist "licenses"
    if (-not (Test-Path $distLicenseDir)) {
        New-Item -ItemType Directory -Path $distLicenseDir | Out-Null
    }
    Copy-Item -Path (Join-Path $licenseDir "*") -Destination $distLicenseDir -Recurse -Force
}
if (-not (Test-Path (Join-Path $dist "config.json"))) {
    & $py -c "import sys; sys.path.insert(0, r'$PSScriptRoot'); from ovrmsfs.config import default_config, save_config; save_config(r'$dist\config.json', default_config())"
}
Write-Host "构建完成: $dist\OpenVR_MSFS_Adapter.exe"
