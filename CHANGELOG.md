# Lumono Development Changelog (Historical Milestones)

> Note: Entries below preserve historical milestone snapshots from early
> compiler and interpreter rounds. Binary sizes, test counts, and limitations
> listed under older rounds reflect the state at that time. For the current
> verified baseline, see [README.md](README.md), [LANGUAGE_AUDIT.md](LANGUAGE_AUDIT.md),
> and [TECHNICAL_DEBT.md](TECHNICAL_DEBT.md).

## Current Baseline (v0.x Self-Hosting Core)

- **Self-hosted compiler fixed point**: `lumoc.exe` is 1,472,000 bytes and
  reproduces itself byte-for-byte (`lumoc.exe lumoc.lum out.exe runtime.lum`)
  using the normal runtime GC (including the `RT_ALLOC_GROWN` 64 MB commit
  boundary fix, removal of temporary parser/dispatch GC roots, and
  monotonic/wall-clock OS time intrinsics).
- **Regression suite**: 486 tests passed (0 failed), 44 runnable feature
  examples, reusable template checks, and documentation language validation.
- **Language & frontend**:
  - Module system: relative namespace/named imports, `--package` and native
    `--registry` / `--constraint` / `--manifest`, top-level `export`, cycle
    rejection, opt-in raw-AST (`--module-cache`) and export-signature
    (`--module-interface-cache`) caches.
  - Gradual type checking (`--typecheck`, `--typecheck=error`): structured type
    nodes, `Result<T,E>` control-flow narrowing, erased generic functions and
    classes (`fn name<T>`, `class Box<T>`), nominal `interface` declarations
    (`export interface`, `T: Iface` bounds), and `line:col:width` spans.
  - Native JSON diagnostics (`--diagnostics=json`), AST export (`--emit-ast`),
    CFG IR emission (`--emit-ir`), constant-folding report (`--opt-report`),
    and toy COFF `.obj` emission (`--emit-obj` + `lumono_obj.py`).
- **Targets**:
  - `windows-x64`: PE32+ EXE and `--shared` C-ABI DLL with 5 sections (no RWX),
    ASLR/NX, checksum, manifest, and `VS_VERSION_INFO`.
  - `windows-x86`, `linux-x64`, `linux-arm64`, `android-x64`, `android-arm64`:
    phase-1 language subset (integers, booleans, strings/print, lists, maps,
    closures, classes, GC), shared CFG IR lowering/optimization for core
    subsets, and JNI / static PIE `--exe` outputs.
- **Tooling & stdlib**: `lumono_build.py` (manifests, lockfiles, local/remote
  registries, offline cache), `lumono_fmt.py`, `lumono_doc.py`, `lumono_test.py`,
  `lumono_diag.py`, `lumono_android.py`, PowerShell installer scripts, and 12
  importable modules under `lib/`.

---

## Historical Compiler & Interpreter Rounds

### Lumono 2.0 Multi-Target Foundation

- Unified target registry (`target_specs()` / `--targets` / `--target-info`)
  and shared frontend (`lex` -> `parse_program` -> `rename_program`).
- Added `windows-x86` PE32 backend (`y_*`), AArch64 ELF64 backend (`arm_*`),
  and x86-64 ELF64 backend (`x_*`) with JNI (`--jni`) and Linux static PIE
  (`--exe`) support.
- Added shared expression constant folding (`--opt-report`) and stack-based
  CFG IR (`--emit-ir`) with `cfg_opt` dead-drop removal, constant propagation,
  constant branch folding, identity peepholes, and unreachable block
  elimination.
- Extended phase-1 backends with strings/print, dynamic allocation + mark-sweep
  GC (`gc()`), lists, maps (lazy 64-bucket hash on x86-64), closures, and
  classes (`Class(...)`, `init`, inheritance, `super`, bound methods, `str()`).
- Added Android Kotlin/Gradle sample (`android/`) and Android native diagnostic
  app (`android-tester/`), verified on an Android 16 x86_64 emulator and a
  physical ARM64 Android device.

### Round 7: Compiler Block Scoping and Loop Semantic Alignment

- Added lexical rename pass for function/method/block scopes (`$f`/`$b`/`$B`),
  ensuring shadowing, block-local isolation, and per-entry/per-iteration
  closure capture match the interpreter.
- Aligned `for` upper-bound and `for-in` length single-evaluation semantics and
  hidden loop counters.
- Added `tests/blockscope.lum` and `tests/block_immutable.failall.lum` (11
  tests passing at that milestone; self-host fixed point 210,432 bytes).

### Round 6: Interpreter Semantic Alignment and Compile Line Diagnostics

- Unified fail-fast error handling (`fail(msg)` + exit code 1) and runtime
  `val`/`const` immutability enforcement across `lumono_self.lum` and
  `lumono_interp.py`.
- Added source line numbers to compiler lexical, parse, and semantic errors,
  adjusting for the `runtime.lum` prefix.
- Expanded `tests/run_tests.py` to dual-check both the compiled chain and the
  self-hosted interpreter chain (9 tests passing; self-host fixed point
  192,000 bytes).

### Round 5: 16 Parameters and Persistent Regression Suite

- Extended direct calling convention and dynamic dispatcher (`__rt_dispatch`)
  from 4 parameters to 16 parameters across functions, closures, methods, and
  constructors.
- Created `tests/` and `tests/run_tests.py` with initial feature and compile
  failure cases (6 cases passing; self-host fixed point 186,880 bytes).

### Round 4: Closure Environment Inlining and Direct Method Calls

- Inlined environment-frame slot reads/writes in machine code instead of
  calling runtime lookup helpers on every access.
- Excluded internal `rt_*`/`__rt_*` functions from `__rt_dispatch` and added
  direct method dispatch (`__rt_mcall`), improving closure/method benchmark
  runtime by ~13% (5485 ms -> 4773 ms; self-host fixed point 184,832 bytes).

### Native Closures, Classes, and Maps + GC Free-Table Optimization

- Implemented closures (nested `fn` capture frames and per-iteration loop
  capture), `class` (fields, `init`, inheritance, `super`, bound methods), and
  `map` (`{}`, indexing, `has`/`get`/`remove`/`keys`, `for-in`) in both the
  self-hosted interpreter and the Windows x64 compiler.
- Replaced linear first-fit GC free list in `runtime.lum` with a 256-bucket
  size-indexed free table, reducing a 300k string-concat loop from 534 s to
  ~2–4 s.

### Round 3: Codegen Fast Paths and Lazy Interpreter Environments

- Added register-direct last-argument emission, integer-literal comparison fast
  path, lazy interpreter environment table allocation, `is_list` builtin, and
  GC pointer range/alignment prefiltering (`fib(30)` compiled ~24 ms -> 12.7 ms;
  self-host fixed point 128,512 bytes).

### Early Foundations: Self-Hosting, Native Interpreter, and Mark-Sweep GC

- Built Python bootstrap host (`lumono_interp.py`), self-hosted interpreter
  (`lumono_self.lum`), native compiler (`lumoc.lum`), and Lumono-written
  runtime (`runtime.lum`) with 16 GB reserved dynamic heap and conservative
  mark-sweep GC (2M string loop peak memory 181.1 MB -> 36.5 MB).
- Achieved byte-identical self-compilation of `lumoc.lum` -> `lumoc.exe` and
  compiled `lumono_self.lum` -> `lumono_self.exe` (~65x faster than Python
  bootstrap execution on `fib(25)`).
