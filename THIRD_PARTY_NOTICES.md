# Third-party notices

Lumono's own source code is licensed under **MIT + NO CLAUDE License (MITNC-1.0)** unless a file says otherwise. The following third-party components retain their original licenses and copyright notices; they are not relicensed under MITNC-1.0.

## Gradle Wrapper

The following files are part of the Gradle Wrapper and retain their original headers:

- `android/gradlew`
- `android/gradlew.bat`
- `android/gradle/wrapper/gradle-wrapper.jar`
- `android-tester/gradlew`
- `android-tester/gradlew.bat`
- `android-tester/gradle/wrapper/gradle-wrapper.jar`

The scripts contain `SPDX-License-Identifier: Apache-2.0` notices. The Gradle Wrapper is distributed under the **Apache License, Version 2.0**:

- License text: https://www.apache.org/licenses/LICENSE-2.0
- Project: https://gradle.org/

## Build-time dependencies

The Android sample in `android/` uses the following tools/plugins for building. They are not vendored into this repository except for the Gradle Wrapper above, but their licenses continue to apply to those components:

| Component | Version used by this project | License |
|---|---|---|
| Gradle | 8.9 | Apache License 2.0 |
| Android Gradle Plugin | 8.7.3 | Apache License 2.0 |
| Kotlin Gradle Plugin / Kotlin stdlib | 2.2.10 | Apache License 2.0 |
| Android SDK platforms/build-tools | platform 36 / build-tools 36.0.0 | Android SDK licenses |
| JDK used for local builds | 21 | GPLv2 with Classpath Exception (vendor-specific terms may apply) |

If a built APK contains Kotlin runtime/stdlib classes, redistributors should include the applicable Kotlin/Apache-2.0 notices alongside the APK.

## Package-manager metadata audit

No Node.js `package.json`, Rust `Cargo.toml`, or Python `pyproject.toml` / `setup.py` was found in the project. The Python sources import only the standard library. Therefore no Node/Rust/Python license metadata fields were added or changed.

## Source audit

A repository-wide search found no other third-party copyright/license headers in the project source files. Compiler/runtime sources are project files; if any external code is later imported, its original license and copyright notice must be preserved and recorded here rather than relicensed under MITNC-1.0.
