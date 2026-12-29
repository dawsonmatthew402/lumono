# Lumono Android Demo (ARM64 / JNI)

This example shows a Kotlin app calling a native function compiled by Lumono.

## 1. Compile the Lumono source to an Android ARM64 shared library

From the repository root:

```bat
lumoc.exe tests\cross_target.lum -o android\app\src\main\jniLibs\arm64-v8a\liblumono_demo.so --target android-arm64 --shared --jni com.example.lumono.NativeLib
lumoc.exe tests\cross_target.lum -o android\app\src\main\jniLibs\x86_64\liblumono_demo.so --target android-x64 --shared --jni com.example.lumono.NativeLib
```

The resulting ELF64 shared object exports JNI symbols for every top-level
function except `main`:

- `Java_com_example_lumono_NativeLib_fib`
- `Java_com_example_lumono_NativeLib_sum_to`
- `Java_com_example_lumono_NativeLib_compute`

The second JNI argument (`jclass` for static / `jobject` for instance methods) is
ignored; int parameters arrive in `x2..x7` (at most 6 per JNI export in phase 1).

## 2. Build the APK (Gradle Wrapper)

The repository includes a Gradle 8.9 Wrapper. The verified toolchain is:

- JDK 21 (or JDK 17)
- Android SDK with `platforms/android-36` and `build-tools/36.0.0`
- Android Gradle Plugin `8.7.3`
- Kotlin Android Plugin `2.2.10`

One-command reproducible build (compiles both JNI libraries first):

```bat
set JAVA_HOME=C:\path\to\jdk-21
set ANDROID_HOME=C:\path\to\android-sdk
android\build.cmd
```

`android\build.ps1` is also available; if PowerShell script execution is not
enabled on the machine, run it with:

```powershell
powershell -ExecutionPolicy Bypass -File .\android\build.ps1
```

Or manually:

```bat
cd android
set JAVA_HOME=C:\path\to\jdk-21
set ANDROID_HOME=C:\path\to\android-sdk
.\gradlew.bat assembleDebug
```

Output: `app/build/outputs/apk/debug/app-debug.apk`.
Install it on an Android device/emulator; `MainActivity` displays
`Lumono compute(10) = 183` and also logs `LumonoDemo: Lumono compute(10) = 183`.

## Verification status (honest scope)

Verified in the development environment:

- `lumoc.exe` produces ELF64 `ET_DYN` shared objects for arm64-v8a (`EM_AARCH64`)
  and x86_64 (`EM_X86_64`).
- `python tests\arm64_elf.py liblumono_demo.so` validates ELF headers, program
  headers, dynamic section, SysV hash, dynsym/dynstr and the JNI symbols, then
  emulates the generated AArch64 instructions for the JNI stub and functions:
  `compute(1)=1`, `compute(5)=26`, `compute(10)=183`.
- Kotlin/Gradle build: `android\build.cmd` / `gradlew.bat assembleDebug` succeeded (Gradle 8.9,
  AGP 8.7.3, Kotlin 2.2.10, compileSdk/targetSdk 36), producing
  `app-debug.apk` (972,020 bytes).
- Real Android 16 x86_64 emulator (API 36, WHPX), Kotlin Gradle APK: installed
  successfully; native loader loaded `lib/x86_64/liblumono_demo.so` (`ok`);
  logcat showed `LumonoDemo: Lumono compute(10) = 183`; the activity text also
  showed `Lumono compute(10) = 183`.
- Physical Android 17 ARM64 phone: an earlier minimal Java Activity APK using
  the same ARM64 JNI library loaded `liblumono_demo.so` (`ok`) and logged
  `LumonoDemo: Lumono compute(10) = 183`.
- The same source `tests\cross_target.lum` compiled to Windows x64 prints 183,
  matching the emulated ARM64 result.

NOT verified in this environment:

- Kotlin Gradle APK on an ARM64 Android runtime: the ARM64 TCG emulator had
  unstable `system_server`/package service during install, and the physical
  phone was disconnected when the Kotlin APK was built. The ARM64 JNI `.so`
  itself was verified earlier on the physical phone via the Java Activity APK.
- Linux host dlopen/run of `linux-arm64`/`linux-x64` shared libraries.

These must be validated on a machine with Android Studio / SDK / device.
