# Lumono

![Lumono Logo](lumono-icon.png)

[![License: MITNC-1.0](https://img.shields.io/badge/license-MITNC--1.0-blue.svg)](LICENSE)
[![Status: Experimental Self-Hosting Core](https://img.shields.io/badge/status-experimental%20self--hosting-orange.svg)](LANGUAGE_AUDIT.md)

**Lumono** is a lightweight, Python-like programming language designed for low learning cost for both humans and AI agents. It ships with a **self-hosted native compiler** (`lumoc.lum`) that compiles directly to machine code (PE32+, PE32, ELF64) with zero LLVM/GCC/MSVC dependencies, alongside a self-hosted interpreter (`lumono_self.lum`) and a pure-Python standard-library toolchain.

> **Honest status (`v0.x` Experimental Preview)**: Lumono is a working, tested self-hosting core rather than a 1.0 production platform. `lumoc.exe` compiles `lumoc.lum` to a **1,472,000-byte byte-identical fixed point** and passes **486 regression tests + 44 feature examples**. Windows x64 supports the full language; the other five native targets currently cover a well-defined phase-1 subset. Concurrency/threads, `float`, LSP, and a debugger are not implemented yet. See [LANGUAGE_AUDIT.md](LANGUAGE_AUDIT.md) and [TECHNICAL_DEBT.md](TECHNICAL_DEBT.md) for the exact boundaries.

---

## Highlights

- **Zero-dependency self-hosted native compiler**: [lumoc.lum](lumoc.lum) + [runtime.lum](runtime.lum) compile directly to standalone Windows x64 PE32+ executables and C-ABI DLLs (5 non-RWX sections, ASLR/NX, mark-sweep GC) and reproduce `lumoc.exe` byte-for-byte.
- **Six native targets from one frontend**: `windows-x64`, `windows-x86`, `linux-x64`, `linux-arm64`, `android-x64`, and `android-arm64` (including JNI `.so` libraries and Linux static PIE `--exe` binaries), with shared expression constant folding and stack-based CFG IR optimization.
- **Modules, gradual types, generics, and interfaces**: file-based `import`/`export`, package resolution (`--package`, `--registry`, `--manifest`), opt-in raw-AST and export-interface caches, coded `--typecheck` / `--typecheck=error` diagnostics with `line:col:width` spans, `Result<T,E>` control-flow narrowing, erased generic functions/classes, and nominal `interface` conformance.
- **Dual execution paths**: native Windows compilation (`lumoc.exe`), native self-hosted interpreter (`lumono_self.exe`), and a cross-platform pure-Python bootstrap host (`lumono_interp.py`) that runs `lumono_self.lum` on Windows, macOS, and Linux with only Python 3.
- **Built-in developer tooling & stdlib**: project builder (`lumono_build.py` with `lumono.toml`, `lumono.lock`, local/remote registries, offline cache), conservative formatter (`lumono_fmt.py`), AST doc generator (`lumono_doc.py`), test runner (`lumono_test.py`), JSON diagnostics (`--diagnostics=json` / `lumono_diag.py`), Android APK packager (`lumono_android.py`), and 12 modules in [lib/](lib/).
- **Low Learning Cost discipline**: every feature is tracked in [spec/features.json](spec/features.json) with runnable `basic` / `practical` / `complex` / `error` examples under [examples/features/](examples/features/) and inspectable via `lumoc.exe --explain <feature>`.

---

## Quick Start

### Windows (native compiler & interpreter)

```bat
:: Run a program via the native self-hosted interpreter (falls back to Python)
lumono.cmd hello_world.lum
lumono.cmd selfhost_demo.lum

:: Compile to a standalone Windows x64 executable
lumoc.exe selfhost_demo.lum selfhost_demo.exe
selfhost_demo.exe

:: Verify the byte-identical self-hosting fixed point (1,472,000 bytes)
lumoc.exe lumoc.lum lumoc_check.exe runtime.lum
fc /b lumoc.exe lumoc_check.exe
```

> **About `lumoc.exe` and `lumono_self.exe` in this repository**: `lumoc.lum` is fully self-hosted and uses `lumoc.exe` as its bootstrap compiler seed; running the fixed-point check above verifies that the shipped `lumoc.exe` matches `lumoc.lum` + `runtime.lum` byte-for-byte. `lumono_self.exe` can also be rebuilt directly with `lumoc.exe lumono_self.lum lumono_self.exe runtime.lum`.

### macOS / Linux (cross-platform interpreter chain)

No compiler binary is required to explore Lumono on macOS or Linux—only Python 3:

```bash
python3 lumono_interp.py lumono_self.lum hello_world.lum
python3 lumono_interp.py lumono_self.lum selfhost_demo.lum
```

Or run the published GitHub Packages container image directly:

```bash
docker run --rm ghcr.io/dawsonmatthew402/lumono:latest
```

Prebuilt Windows x64 release archives (`lumono-<version>-windows-x64.zip` + `SHA256SUMS.txt`) are published on [GitHub Releases](https://github.com/dawsonmatthew402/lumono/releases).

*(Note: `lumono_self.lum` supports functions, classes, closures, maps, lists, and strings, but does not yet load `import` modules, `interface`, or generic `<T>` declarations; those run on the `lumoc` compiler path.)*

### Cross-target compilation (Windows host)

```bat
lumoc.exe --targets
lumoc.exe --target-info android-arm64
lumoc.exe --explain variables

:: Windows x86 PE32 executable
lumoc.exe tests\cross_target.lum --target windows-x86 -o cross_x86.exe

:: Windows x64 C-ABI DLL
lumoc.exe mylib.lum --target windows-x64 --shared -o mylib.dll

:: Android ARM64 / x86-64 JNI shared libraries
lumoc.exe tests\cross_target.lum -o libdemo_arm64.so --target android-arm64 --shared --jni com.example.lumono.NativeLib
lumoc.exe tests\cross_target.lum -o libdemo_x64.so --target android-x64 --shared --jni com.example.lumono.NativeLib

:: Linux static PIE executables (no libc / no PT_INTERP)
lumoc.exe tests\cross_target.lum -o demo_linux_x64 --target linux-x64 --exe
lumoc.exe tests\cross_target.lum -o demo_linux_arm64 --target linux-arm64 --exe

:: Type checking, IR/AST inspection, and optimization reports
lumoc.exe --typecheck=error --diagnostics=json program.lum -o program.exe
lumoc.exe --emit-ir tests\ir_cfg.lum
lumoc.exe --emit-ast hello_world.lum
lumoc.exe --opt-report tests\opt_fold.lum
```

---

## Language Tour

```lumono
// Basic syntax: functions, loops, string interpolation, lists, maps
fn fib(n: int): int {
  if n < 2 { return n }
  return fib(n - 1) + fib(n - 2)
}

fn main() {
  var total = 0
  for i in 1..6 { total += i }

  val items = ["lumono", "self-hosted"]
  for item in items {
    print("item=${item}")
  }

  val scores = {"alice": 10, "bob": 20}
  print("total=${total}, fib(10)=${fib(10)}, bob=${scores["bob"]}")
}
```

```lumono
// Interfaces, generic functions, and classes (compiler path)
interface Greeter {
  fn greet(): string
}

class Person: Greeter {
  name: string
  fn init(name: string) { self.name = name }
  fn greet(): string { return "Hello, " + self.name }
}

fn announce<T: Greeter>(x: T): string {
  return x.greet()
}

fn main() {
  val p = Person("Lumono")
  print(announce(p))
}
```

See [examples/features/](examples/features/) for runnable `basic`, `practical`, `complex`, and `error` programs across every major feature.

---

## Targets & Verified Scope

| Target | Format / Output | Supported Subset | Verification Status |
|---|---|---|---|
| `windows-x64` | PE32+ EXE & `--shared` DLL | Full language, modules, GC, self-hosting | Verified: 486 tests + 44 examples + byte-identical fixed point |
| `windows-x86` | PE32 EXE (32-bit) | Phase-1 subset: ints/bools, strings/`str()`, lists, maps, closures, classes, `print`, `gc()` | Verified on Windows x64 via WOW64 (`cross_target`, strings, lists, maps, closures, `class.lum`, GC stress) |
| `android-arm64` | ELF64 `.so` + JNI | Phase-1 subset | Verified: ELF validation + AArch64 emulation + physical ARM64 Android phone JNI APK (`compute(10) = 183`); Kotlin Gradle APK ARM64 runtime still pending |
| `android-x64` | ELF64 `.so` + JNI | Phase-1 subset | Verified on Android 16 x86_64 emulator (`Lumono compute(10) = 183` in Kotlin Gradle APK) |
| `linux-arm64` | ELF64 `.so` / static PIE `--exe` | Phase-1 subset | Verified on physical ARM64 Android device & ARM64 emulator kernel; desktop Linux glibc host not tested |
| `linux-x64` | ELF64 `.so` / static PIE `--exe` | Phase-1 subset | Verified on x86_64 Android emulator kernel; desktop Linux glibc host not tested |

Phase-1 targets intentionally omit nested containers (`list`/`map` inside `list`/`map`), top-level variables, and string comparisons; cross-target portability contracts are documented and regression-tested in [SEMANTICS.md](SEMANTICS.md).

---

## Tooling, Standard Library & Android Samples

| Component | Purpose |
|---|---|
| [lumoc.lum](lumoc.lum) / [runtime.lum](runtime.lum) | Self-hosted compiler and Windows x64 GC runtime |
| [lumono_self.lum](lumono_self.lum) / [lumono_interp.py](lumono_interp.py) | Self-hosted interpreter and Python 3 bootstrap host |
| [lumono_build.py](lumono_build.py) | Project manifest (`lumono.toml`), semver resolver, lockfile (`lumono.lock`), local/remote registries, offline & incremental cache |
| [lumono_fmt.py](lumono_fmt.py) | Conservative source formatter (plus opt-in `--ast-reflow`) |
| [lumono_doc.py](lumono_doc.py) | AST-backed Markdown / JSON documentation generator |
| [lumono_test.py](lumono_test.py) | Discovery-based compiled user test runner (`--functions`, `--match`, JSON output) |
| [lumono_diag.py](lumono_diag.py) | Structured JSON / JSONL diagnostic wrapper with source context |
| [lumono_obj.py](lumono_obj.py) | Pure-Python COFF AMD64 object writer/parser/linker and non-ASLR PE packer for `--emit-obj` |
| [lumono_android.py](lumono_android.py) | Direct Android APK builder (`javac` -> `d8` -> `aapt2` -> `zipalign` -> `apksigner`) without Gradle |
| [install_lumono.ps1](install_lumono.ps1) / [uninstall_lumono.ps1](uninstall_lumono.ps1) | Windows user-scope installer with SHA-256 manifest verification and optional `.lum` association |
| [package_release.py](package_release.py) | Reproducible Windows x64 GitHub Release ZIP & `SHA256SUMS.txt` packager |
| [lib/](lib/) | Importable modules: `result`, `io`, `math`, `collections`, `strings`, `maps`, `time`, `json`, `sha256`, `registry_json`, `testkit`, `coop_future` |
| [android/](android/) & [android-tester/](android-tester/) | Kotlin/Gradle JNI demo and on-device native diagnostic app |

### Optional Windows `.lum` file association

Run `register_lumono_filetype.cmd` to associate `.lum` files with `lumono_open.cmd` under `HKCU` (no administrator rights required), and `unregister_lumono_filetype.cmd` to remove it. See [INSTALLER_REQUIREMENTS.md](INSTALLER_REQUIREMENTS.md) for packaged installer requirements.

---

## Testing & Verification

```bat
:: Full regression suite (x64 compiler, self-hosted interpreter, x86 PE32, ELF/ARM64 emulation, modules, typecheck, tooling)
python tests\run_tests.py

:: Runnable feature examples (44 cases across 9 feature packages)
python tests\run_examples.py

:: Reusable templates (language feature, compiler module, stdlib module, multi-file package)
python templates\check_templates.py

:: Documentation language policy check
python tests\check_docs_language.py

:: Self-host byte-identical fixed-point check
lumoc.exe lumoc.lum lumoc_check.exe runtime.lum
```

---

## Documentation Index

Start with [AI_GUIDE.md](AI_GUIDE.md) for a topic-indexed map of the repository. Key references:

- **Core specification**: [LANGUAGE_SPEC.md](LANGUAGE_SPEC.md), [GRAMMAR.md](GRAMMAR.md), [TYPE_SYSTEM.md](TYPE_SYSTEM.md), [SEMANTICS.md](SEMANTICS.md), [STANDARD_LIBRARY.md](STANDARD_LIBRARY.md)
- **Compiler & tooling**: [ARCHITECTURE.md](ARCHITECTURE.md), [API_REFERENCE.md](API_REFERENCE.md), [PACKAGE_SYSTEM.md](PACKAGE_SYSTEM.md), [TOOLING.md](TOOLING.md), [TESTING.md](TESTING.md)
- **Agent & learning-cost guidelines**: [AGENTS.md](AGENTS.md), [AGENTS_QUICK.md](AGENTS_QUICK.md), [LEARNING_COST.md](LEARNING_COST.md), [spec/features.json](spec/features.json), [DATASET_CARD.md](DATASET_CARD.md)
- **Audit, design docs & history**: [LANGUAGE_AUDIT.md](LANGUAGE_AUDIT.md), [TECHNICAL_DEBT.md](TECHNICAL_DEBT.md), [ROADMAP.md](ROADMAP.md), [CHANGELOG.md](CHANGELOG.md), [MODULE_SYSTEM_DESIGN.md](MODULE_SYSTEM_DESIGN.md), [TYPE_SYSTEM_DESIGN.md](TYPE_SYSTEM_DESIGN.md), [ERROR_HANDLING_DESIGN.md](ERROR_HANDLING_DESIGN.md), [CONCURRENCY_DESIGN.md](CONCURRENCY_DESIGN.md)
- **Examples & templates**: [examples/README.md](examples/README.md), [templates/README.md](templates/README.md), [android/README.md](android/README.md), [android-tester/README.md](android-tester/README.md)

*(Note: [LUMONO_SPEC.md](LUMONO_SPEC.md) is retained as an older historical draft.)*

---

## Acknowledgments

Read the author's acknowledgments and the story behind Lumono's name and open-source release in [ACKNOWLEDGMENTS.txt](ACKNOWLEDGMENTS.txt) (Chinese original).

---

## License

This project uses the **MIT + NO CLAUDE License (MITNC-1.0)** (SPDX: `LicenseRef-MITNC-1.0`). See [LICENSE](LICENSE) for the full text.

MITNC-1.0 is not the standard MIT license and is not an OSI-approved open-source license. It includes **NO CLAUDE EXCLUSION** and **NOTICE AND FLOW-DOWN** terms that must be retained in all copies, redistributions, sublicenses, and derivative works.

Third-party components (such as Apache-2.0 Gradle Wrapper files under `android/` and `android-tester/`) retain their original licenses and copyright notices; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Liability and third-party-use terms are stated in [DISCLAIMER.md](DISCLAIMER.md).
