@echo off
setlocal
set "ROOT=%~dp0.."
if not defined ANDROID_HOME if defined ANDROID_SDK_ROOT set "ANDROID_HOME=%ANDROID_SDK_ROOT%"
if not defined ANDROID_HOME (
  echo ANDROID_HOME is not set. Set ANDROID_HOME ^(or ANDROID_SDK_ROOT^) to your Android SDK path.
  exit /b 1
)
if not defined JAVA_HOME (
  echo JAVA_HOME is not set. Set JAVA_HOME to your JDK 17/21 installation path.
  exit /b 1
)
if not defined ANDROID_SDK_ROOT set "ANDROID_SDK_ROOT=%ANDROID_HOME%"

if not exist "%~dp0app\src\main\jniLibs\arm64-v8a" mkdir "%~dp0app\src\main\jniLibs\arm64-v8a"
if not exist "%~dp0app\src\main\jniLibs\x86_64" mkdir "%~dp0app\src\main\jniLibs\x86_64"

"%ROOT%\lumoc.exe" "%ROOT%\android-tester\native\android_tester.lum" -o "%~dp0app\src\main\jniLibs\arm64-v8a\liblumono_tester.so" --target android-arm64 --shared --jni com.example.lumonotester.NativeLib
if errorlevel 1 exit /b 1
"%ROOT%\lumoc.exe" "%ROOT%\android-tester\native\android_tester.lum" -o "%~dp0app\src\main\jniLibs\x86_64\liblumono_tester.so" --target android-x64 --shared --jni com.example.lumonotester.NativeLib
if errorlevel 1 exit /b 1

pushd "%~dp0"
call gradlew.bat assembleDebug --console=plain
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" exit /b %RC%
echo Built: %~dp0app\build\outputs\apk\debug\app-debug.apk
exit /b 0
