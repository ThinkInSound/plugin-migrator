# Builds "dist/Plugin-Migrator-<version>-windows-x64.zip". Needs Rust (rustup), the Visual C++ build tools and uv.
# Run: powershell -ExecutionPolicy Bypass -File build_win.ps1
param([string]$Version = '0.1.0-beta')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Assert-Ok($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed" } }
rustup target add x86_64-pc-windows-msvc; Assert-Ok 'rustup'
Push-Location probe
# Rust's standard library records its source paths; keep the builder's user name out of the .exe.
cargo --config "target.x86_64-pc-windows-msvc.rustflags=['--remap-path-prefix=$env:USERPROFILE=~']" win; Assert-Ok 'cargo'
Pop-Location
# x64 Python, so that the app runs on ordinary PCs even when built on an ARM one.
uv run --no-project --python 3.13-x86_64 --managed-python --with pyinstaller pyinstaller --noconfirm --clean --windowed `
    --name 'Plugin Migrator' --specpath build --workpath build/work --distpath dist `
    --add-binary "$PSScriptRoot\probe\target\x86_64-pc-windows-msvc\release\vst3probe.exe;." 'Plugin Migrator.pyw'
Assert-Ok 'pyinstaller'
Copy-Item LICENSE, 'docs\Read me first.txt' 'dist\Plugin Migrator'
# Not Compress-Archive: it writes backslashes into the zip, which some unzip tools mishandle.
& "$env:SystemRoot\System32\tar.exe" -a -c -f "dist\Plugin-Migrator-$Version-windows-x64.zip" -C dist 'Plugin Migrator'
Assert-Ok 'zip'
