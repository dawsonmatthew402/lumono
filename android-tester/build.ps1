param(
    [string]$AndroidHome = $env:ANDROID_HOME,
    [string]$JavaHome = $env:JAVA_HOME
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $AndroidHome) { $AndroidHome = $env:ANDROID_SDK_ROOT }
if (-not $AndroidHome) {
    throw 'ANDROID_HOME is not set. Set ANDROID_HOME (or ANDROID_SDK_ROOT), or pass -AndroidHome.'
}
if (-not $JavaHome) {
    throw 'JAVA_HOME is not set. Set JAVA_HOME to your JDK 17/21 path, or pass -JavaHome.'
}

$lumoc = Join-Path $root 'lumoc.exe'
$src = Join-Path $PSScriptRoot 'native\android_tester.lum'
$armLib = Join-Path $PSScriptRoot 'app\src\main\jniLibs\arm64-v8a\liblumono_tester.so'
$x64Lib = Join-Path $PSScriptRoot 'app\src\main\jniLibs\x86_64\liblumono_tester.so'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $armLib) | Out-Null
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $x64Lib) | Out-Null

& $lumoc $src -o $armLib --target android-arm64 --shared --jni com.example.lumonotester.NativeLib
if ($LASTEXITCODE -ne 0) { throw 'Failed to compile the ARM64 JNI library.' }
& $lumoc $src -o $x64Lib --target android-x64 --shared --jni com.example.lumonotester.NativeLib
if ($LASTEXITCODE -ne 0) { throw 'Failed to compile the x86_64 JNI library.' }

$env:JAVA_HOME = $JavaHome
$env:ANDROID_HOME = $AndroidHome
$env:ANDROID_SDK_ROOT = $AndroidHome

Push-Location $PSScriptRoot
try {
    & .\gradlew.bat assembleDebug --console=plain
    if ($LASTEXITCODE -ne 0) { throw 'Gradle assembleDebug failed.' }
} finally {
    Pop-Location
}

$apk = Join-Path $PSScriptRoot 'app\build\outputs\apk\debug\app-debug.apk'
Write-Host "Built: $apk"
