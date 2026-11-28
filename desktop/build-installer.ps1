# Builds the Windows installer WibeMusic-Setup.exe without Docker, system Python or Node on the target PC.
# Needs on the build machine: uv, Node.js + npm (the desktop shell), Inno Setup 6, internet. Output: desktop\dist\WibeMusic-Setup.exe
param(
    [string]$Uv = "uv",
    [string]$Navidrome = "0.64.2",
    [string]$Deno = "2.9.8",
    [string]$Ffmpeg = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
)

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$work = Join-Path $env:LOCALAPPDATA "Temp\opencode\build\installer"
$stage = Join-Path $work "stage"
$dist = Join-Path $PSScriptRoot "dist"
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 не найден" }

Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
# A running copy of the app holds files in the stage: the removal then fails silently and every later copy nests
# (python\cpython-…\ inside python\), producing an installer whose python cannot find its own stdlib.
if (Test-Path $stage) { throw "Папка стадии не удалилась: закройте запущенный WibeMusic и повторите сборку ($stage)" }
New-Item -ItemType Directory -Force "$stage\bin", "$stage\hub", "$stage\navidrome", $work, $dist | Out-Null

# Python 3.12 from uv, with Hub dependencies installed into site\
$env:UV_PYTHON_INSTALL_DIR = Join-Path $work "py"
$uvArgs = @()
$uvExe = $Uv
if ([System.IO.Path]::GetFileNameWithoutExtension($Uv) -eq "python") {
    $uvArgs = @("-m", "uv")
    $uvExe = (Get-Command $Uv).Source
}
& $uvExe @uvArgs python install 3.12 --no-bin | Out-Null
if ($LASTEXITCODE -ne 0) { throw "uv python install завершился с ошибкой $LASTEXITCODE" }
$py = Get-ChildItem $env:UV_PYTHON_INSTALL_DIR -Directory -Filter "cpython-3.12.*-windows-x86_64-none" |
    Sort-Object Name | Select-Object -Last 1
# Copied as a folder into a name that must not exist yet, or PowerShell nests it: python\cpython-…\python.exe
Copy-Item -LiteralPath $py.FullName -Destination "$stage\python" -Recurse -Force
if (-not (Test-Path "$stage\python\python.exe")) { throw "python не распаковался плоско: $stage\python" }
Push-Location "$root\hub"
& $Uv @uvArgs export --frozen --no-dev --no-hashes --no-emit-project -o "$work\req.txt" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "uv export завершился с ошибкой $LASTEXITCODE" }
Pop-Location
# Windows has no system time zone database: zoneinfo needs the tzdata package (Europe/Moscow etc.)
Add-Content -Path "$work\req.txt" -Value "tzdata"
& $Uv @uvArgs pip install --python "$stage\python\python.exe" --target "$stage\site" -r "$work\req.txt" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "uv pip install завершился с ошибкой $LASTEXITCODE" }

# Navidrome, Deno, ffmpeg
$ndZip = "$work\nd.zip"
if (-not (Test-Path $ndZip)) { Invoke-WebRequest "https://github.com/navidrome/navidrome/releases/download/v$Navidrome/navidrome_${Navidrome}_windows_amd64.zip" -OutFile $ndZip -UseBasicParsing }
Expand-Archive "$work\nd.zip" -DestinationPath "$work\nd" -Force
Copy-Item "$work\nd\navidrome.exe" "$stage\bin\" -Force
if (-not (Test-Path "$work\deno.zip")) { Invoke-WebRequest "https://github.com/denoland/deno/releases/download/v$Deno/deno-x86_64-pc-windows-msvc.zip" -OutFile "$work\deno.zip" -UseBasicParsing }
Expand-Archive "$work\deno.zip" -DestinationPath "$stage\bin" -Force
if (-not (Test-Path "$work\ffmpeg.zip")) { Invoke-WebRequest $Ffmpeg -OutFile "$work\ffmpeg.zip" -UseBasicParsing }
Expand-Archive "$work\ffmpeg.zip" -DestinationPath "$work\ffmpeg" -Force
Get-ChildItem "$work\ffmpeg" -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination "$stage\bin\" -Force

# Application files
$appVersion = (Get-Content "$root\VERSION" -Raw).Trim()
if (-not $appVersion) { throw "Пустой или отсутствующий VERSION в $root" }
Copy-Item "$root\VERSION" "$stage\VERSION" -Force
@{ built_at = (Get-Date).ToString("o"); version = $appVersion } |
    ConvertTo-Json | Set-Content -LiteralPath "$stage\BUILD_INFO.json" -Encoding utf8
Copy-Item "$root\hub\app" "$stage\hub\app" -Recurse -Force
Copy-Item "$root\hub\migrations" "$stage\hub\migrations" -Recurse -Force
Copy-Item "$root\hub\alembic.ini" "$stage\hub\" -Force
Copy-Item "$root\config.example.yaml" "$stage\" -Force
Copy-Item "$root\navidrome\navidrome.toml" "$stage\navidrome\" -Force
Copy-Item "$PSScriptRoot\launcher.py" "$stage\" -Force
Copy-Item "$root\LICENSE" "$stage\" -Force -ErrorAction SilentlyContinue

Get-ChildItem $stage -Recurse -Filter __pycache__ | Remove-Item -Recurse -Force

# Desktop shell (Electron): a native window over the Hub instead of a browser tab.
# `npm ci` needs the lockfile; `--dir` gives an unpacked app (win-unpacked), no installer of its own.
Push-Location "$PSScriptRoot\shell"
npm ci
if ($LASTEXITCODE -ne 0) { throw "npm ci (shell) завершился с ошибкой $LASTEXITCODE" }
npx electron-builder --dir
if ($LASTEXITCODE -ne 0) { throw "electron-builder завершился с ошибкой $LASTEXITCODE" }
Pop-Location
if (-not (Test-Path "$PSScriptRoot\shell\win-unpacked\WibeMusic.exe")) { throw "shell\win-unpacked\WibeMusic.exe не собран" }
New-Item -ItemType Directory -Force "$stage\shell" | Out-Null
Copy-Item "$PSScriptRoot\shell\win-unpacked" "$stage\shell\win-unpacked" -Recurse -Force
# The tray icon and the window icon are loaded from the install root by main.js: without the file Electron gets an
# empty image and the tray cannot be created.
Copy-Item "$PSScriptRoot\wibemusic.ico" "$stage\wibemusic.ico" -Force

# Integrity of the staging: an interrupted build must never become a broken installer
# (the old failure: navidrome.exe copied, but hub/static and the rest missing).
$required = @(
    "$stage\hub\app\static\index.html",
    "$stage\bin\navidrome.exe",
    "$stage\bin\ffmpeg.exe",
    "$stage\bin\deno.exe",
    "$stage\python\python.exe",
    "$stage\launcher.py",
    "$stage\VERSION",
    "$stage\wibemusic.ico",
    "$stage\shell\win-unpacked\WibeMusic.exe"
)
foreach ($f in $required) {
    if (-not (Test-Path $f)) { throw "в staging нет $f — сборка неполная, прерываю" }
}
Write-Host "Staging integrity: OK ($($required.Count) обязательных файлов)"

& $iscc "/O$dist" "/DStageDir=$stage" "/DRoot=$root" "/DAppVersion=$appVersion" "$PSScriptRoot\WibeMusic.iss"
if ($LASTEXITCODE -ne 0) { throw "ISCC завершился с ошибкой $LASTEXITCODE" }
Get-Item "$dist\WibeMusic-Setup.exe" | Select-Object FullName, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
