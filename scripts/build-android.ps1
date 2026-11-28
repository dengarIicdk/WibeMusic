<#
.SYNOPSIS
  Сборка автономного APK WibeMusic: pwsh -File .\scripts\build-android.ps1 [-Configuration debug|release]

.DESCRIPTION
  Берёт версию из VERSION (например 0.4.0), собирает APK через Gradle и кладёт рядом готовый файл
  WibeMusic-Android-<версия>.apk. Нужны JDK 17, Android SDK (platform 34) и Gradle 8.9 — либо запускайте в CI
  (.github/workflows/android.yml), где всё это ставится само.

  Release-сборка требует keystore: переменные WIBEMUSIC_KEYSTORE / WIBEMUSIC_KEY_ALIAS / WIBEMUSIC_KEY_PASSWORD
  и подпись в mobile/app/build.gradle.kts. Без них собирайте debug — он ставится на телефон так же.
#>
[CmdletBinding()]
param(
    [ValidateSet('debug', 'release')]
    [string]$Configuration = 'debug',
    [string]$OutDir
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = (Get-Content (Join-Path $root 'VERSION') -Raw).Trim()
if (-not $version) { throw "Пустой VERSION в $root" }
$mobile = Join-Path $root 'mobile'
$out = if ($OutDir) { [IO.Path]::GetFullPath($OutDir) } else { Join-Path $root 'desktop\dist' }
New-Item -ItemType Directory -Force $out | Out-Null

Push-Location $mobile
try {
    Write-Host "Сборка APK $version ($Configuration)…"
    if (Test-Path (Join-Path $mobile 'gradlew.bat')) {
        & .\gradlew.bat "assemble$($Configuration)" --no-daemon
    } else {
        gradle "assemble$($Configuration)" --no-daemon
    }
    if ($LASTEXITCODE -ne 0) { throw "gradle завершился с ошибкой $LASTEXITCODE" }
} finally {
    Pop-Location
}

$apkDir = Join-Path $mobile "app/build/outputs/apk/$Configuration"
$apk = Get-ChildItem $apkDir -Filter '*.apk' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $apk) { throw "APK не найден в $apkDir" }
$dest = Join-Path $out "WibeMusic-Android-$version.apk"
Copy-Item $apk.FullName $dest -Force
Get-Item $dest | Select-Object FullName, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
