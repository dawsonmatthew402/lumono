# Lumono Android Test Tool

A small Android diagnostic app that loads Lumono-compiled JNI libraries for both
ARM64 and x86_64 and runs deterministic native checks on the device.

It displays:

- device model, Android release/API, supported ABIs;
- PASS/FAIL results for `add(2,3)`, `fib(10)`, `gcd(48,18)`, `sum_to(1000)`, `compute(10)`;
- the native result log on screen and in logcat under tag `LumonoTester`.

## Build

From the repository root:

```bat
android-tester\build.cmd
```

or:

```powershell
powershell -ExecutionPolicy Bypass -File .\android-tester\build.ps1
```

The build script compiles `native/android_tester.lum` to both JNI libraries before Gradle:

- `app/src/main/jniLibs/arm64-v8a/liblumono_tester.so` (`android-arm64`)
- `app/src/main/jniLibs/x86_64/liblumono_tester.so` (`android-x64`)

Output APK: `android-tester/app/build/outputs/apk/debug/app-debug.apk`.

Set `ANDROID_HOME` (or `ANDROID_SDK_ROOT`) and `JAVA_HOME` before running the
build scripts (or pass `-AndroidHome` / `-JavaHome` to `build.ps1`).

## Direct APK build without Gradle

The compiler toolchain now includes `lumono_android.py`, which drives the
Android SDK build-tools directly (`javac` -> `d8` -> `aapt2` -> `zipalign` ->
`apksigner`) and generates a minimal Java Activity shell automatically:

```bat
python lumono_android.py android-tester\native\android_tester.lum ^
  -o android-tester\direct-demo.apk ^
  --package com.example.lumonotester ^
  --entry compute --arg 10 --label "Lumono Tester"
```

This produces a smaller APK whose Activity displays `compute(10) = 183` and
logs the same result under tag `LumonoApp`; it does not require Gradle or
Kotlin, only the Android SDK build-tools and a JDK. The Gradle build above
remains the fuller tester UI (five checks plus device info).

## Use

Install and launch `Lumono Tester` on a device or emulator. It runs the native
checks immediately and provides a **Run native tests** button to rerun them.
The screen shows `ALL PASS (5/5)` when all checks succeed, or the failing lines.

Example logcat command:

```bat
adb logcat -s LumonoTester
```
