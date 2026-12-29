# Lumono Language and Compiler Audit

Date: 2026-12-22
Scope: current repository state; source, tests, build scripts, and implementation docs.
Status: audit and design input only. No compiler or runtime change was made for this audit.

## 1. Executive Summary

Lumono is no longer a toy prototype: it has a self-hosted native compiler, a self-hosted interpreter, a shared frontend, a small shared IR/optimizer, six native targets, a GC/runtime, examples/templates, and a reproducible regression suite. The current implementation should be treated as a **stable core subset**, not as a complete language platform.

The primary gaps are structural rather than local bugs:

- The module system has an initial core (relative namespace/named imports, aliases, top-level export, visibility, cycle rejection, named-imported class inheritance, whole-program lowering), `--package` package-qualified imports, and an opt-in cross-process raw-AST parse cache (`--module-cache <dir>`); native `--registry <dir>` local package lookup (direct `<pkg>/lumono.toml` and highest numeric `<pkg>/<version>/` subdirectories) and native `--constraint` / `--manifest` are supported alongside `--package`, while remote registry resolution inside native `lumoc` and separate compilation remain future work. Opt-in `--module-interface-cache <dir>` caches export-signature headers; whole-program lowering still runs on every build.
- Type annotations are now stored as frontend metadata and `--typecheck` provides coded warning/error diagnostics for local/global initializers, assignments (including field and index assignment), index key/type checks, container literal/method inference and argument/count checks, builtin return typing, string index typing, function/constructor/method argument-count checks, numeric for-bound and for-in container type checks, strict builtin string-arg literal checks on unknown-kind list/map literals, loop-variable type propagation, signatures/returns, class constructor/method/field types and arguments, inherited/self/super method/field lookup, method override checks, generic shapes, unknown-type mismatches, unknown class member fields/methods, unknown list/map/string/int/bool methods, and inferred local initializer types with `line:col:width` diagnostics; annotated and inferred local types propagate into return/argument checks. Erased generic functions/classes, nominal interfaces, and `T: Iface` bounds exist. There is still no fully AST-integrated static type system.
- Fatal runtime errors still print and exit. A library-level `Result`/`Error` model exists in `lib/result.lum`; there is no language-level catch/unwind path.
- The standard library is built-in functions plus container methods and importable `lib/` helper modules; there is still no implicit `std.*` namespace.
- A first project manifest / lockfile / local registry layer exists in `lumono_build.py`, and native `lumoc` accepts `--package`, `--registry`, `--constraint`, and opt-in `--manifest`.
- Concurrency/async is absent, and GC/runtime are single-threaded.
- Developer tooling is partial: `lumono_fmt.py`, `lumono_diag.py`, native `lumoc --diagnostics=json`, `lumono_doc.py`, `lumono_test.py`, and `lib/testkit.lum` exist; LSP and debugger are absent.
- The three phase-1 backends do not have identical map, GC, and diagnostic behavior.

The main architectural risk is that `lumoc.lum` is a single ~23,400-line self-hosting file with three repeated backend/runtime-helper families. Adding modules, types, and errors directly into it without a staged frontend design would multiply duplication and increase the risk to the Windows x64 fixed point.

## 2. Verified Repository Snapshot

| Item | Current state | Evidence |
|---|---|---|
| Compiler source | 23,445 lines, single `lumoc.lum` | source count |
| Compiler binary | `lumoc.exe`, 1472000-byte self-host fixed point (normal runtime GC, `RT_ALLOC_GROWN` 64 MB commit-boundary fix, no temporary parser/dispatch roots) | `README.md`, latest build |
| Runtime source | `runtime.lum`, 1,213 lines | source count |
| Self-hosted interpreter | `lumono_self.lum`, 1,380 lines | source count |
| Bootstrap host | `lumono_interp.py`, 725 lines | source count |
| Test harness | `tests/run_tests.py`, 17,105 lines | source count |
| Regression baseline | 486 passed, 0 failed; 44 runnable examples | last recorded test run |
| Targets | windows-x64, windows-x86, linux-x64, linux-arm64, android-x64, android-arm64 | `lumoc --targets` |
| Feature inventory | 24 records: 14 implemented, 10 partial | `spec/features.json` |
| Feature examples | 9 packages / 44 cases | `examples/features/` |
| Documentation | current implementation docs plus historical draft | `AI_GUIDE.md`, `LUMONO_SPEC.md` |

The 24 feature records are: variables, integers/booleans/operators, functions, control flow, for loops, print, strings, string interpolation, compound assignment, const, lists, maps, classes, closures, GC, type annotations, modules/imports, dynamic Result/Error values, standard-library helper modules, local package/build manifests, JSON diagnostic tooling, conservative source formatting, PowerShell installer scripts, and parse/lex plus type diagnostic columns. Maps, type annotations, modules/imports, dynamic Result/Error, helper modules, package/build, JSON diagnostic tooling, formatting, installer scripts, and diagnostic columns are the ten partial records. `deferred_or_rejected` currently records `float_any`, `destructuring`, and `operator_overloading`.

## 3. What Is Actually Implemented

### Language surface

- `var`/`val`/`const`, integers, booleans, arithmetic/bitwise/comparison/compound assignment.
- Functions, recursion, nested functions/closures, indirect function values.
- `if`/`elif`/`else`, `while`, numeric `for`, iterable `for`, `break`, `continue`, `return`.
- Strings with `${...}` interpolation, `+`, `len`, `str`, `print`.
- Lists and maps with indexing, assignment, methods, and key iteration.
- Classes with fields, `init`, inheritance, `super`, `self`, bound methods.
- Relative namespace/named/package-qualified imports, top-level `export`, `interface`, and erased generic functions/classes on the compiler path.
- Automatic GC; no manual-free syntax.

### Current compiler behavior

- Windows x64 uses the full AST backend plus `runtime.lum` and self-hosts.
- Windows x86, x86-64 ELF, and ARM64 ELF use shared CFG IR for an int/string/list/map subset and fall back to their AST backends for classes, closures, and unsupported constructs.
- x86-64 phase-1 uses a lazy hash map and a 1MB bump arena.
- The full x64 runtime has a lazy hash map and a size-bucketed free table.
- All three phase-1 GCs keep freed blocks in a free list before fresh allocation.

No part of this inventory proves that a target supports the complete language. The target-specific limitations in `LANGUAGE_SPEC.md`, `SEMANTICS.md`, and `TESTING.md` remain authoritative.

## 4. Findings

### P0 — Module system (core implemented; remaining gaps)

- Relative namespace imports (`import "./path.lum" as alias`), named imports (`import { add } from "./path.lum"`), package-qualified imports through `--package` / native `--registry`, and top-level `export` exist; the parser, loader, visibility checks, cycle rejection, and whole-program lowering are implemented and covered by module tests.
- Exported `fn`, `class`, and `val`/`const` work across modules; exported classes can be constructed through an alias or a named import.
- Remaining gaps: separate compilation/linking (object ABI/linker) and remote registry fetching inside native `lumoc`. Opt-in `--module-cache <dir>` and `--module-interface-cache <dir>` skip unchanged parse/header work only; whole-program lowering/typecheck/codegen still run on every build. See `MODULE_SYSTEM_DESIGN.md` §10.7.

Impact: basic multi-file programs work, but a complete library/package ecosystem is still blocked by the remaining gaps.

### P0 — Type annotations are not a type system

- Annotation text is parsed for top-level function/method parameters/returns, global declarations, and local `var`/`val` side-table entries keyed by line/original name; generic shapes such as `[]T`, `list<T>`, and `map<K,V>` are validated; `--typecheck` warns, `--typecheck=error` rejects, and diagnostics include `(line N) (col N) (width N)` where a span is available.
- Annotation text is parsed into a structured type-node layer (`tc_type_node`: none/int/string/bool/void/list/map/class/bad) backing validity and structural equality, with `[]T` ≡ `list<T>` normalization at any nesting depth; nested generic annotations parse on all three parsers after the `>>`/`>=` annotation tokenization fix. A fully AST-integrated static type system is still not implemented.
- `infer_string_types` / `infer_list_info` / `infer_map_info` are flow-insensitive, bounded inference passes used mainly for backend selection and print/type validation.
- `validate_string_program` is limited to non-class programs and is not active on the full Windows x64 historical path.
- Erased generic functions (`fn id<T>`), generic classes (`class Box<T>`), nominal interfaces, and `T: Iface` bounds are implemented. Explicit call-site `<T>`, generic-class generic bases, interface inheritance, and a formal subtyping relation for classes and containers remain unimplemented.
- Runtime value kinds include integers, booleans, strings, lists, maps, instances, and closures, but there is no general `any`/`float` user type in the current implementation.

Impact: `--typecheck` can reject many annotated mismatches, but execution remains dynamic and type errors are still inconsistent across targets.

### P1 — No unified error handling

- Compile-time diagnostics print coded `compile error [...]` text with location spans and exit; native `--diagnostics=json` and `lumono_diag.py` provide a structured JSON channel.
- Runtime fatal errors call `rt_die` and exit with status 1; there is no catch/unwind path.
- Missing map values, `remove` results, and boolean printing differ by runtime.
- Builtin `read_file` / `write_bytes` still use empty-string/zero conventions; `lib/io.lum` and `lib/result.lum` provide Result-returning helpers on top of those builtins.

Impact: builtin file APIs still use sentinel returns, while `lib/result.lum` and `lib/io.lum` provide recoverable Result helpers; runtime traps remain fatal.

### P1 — Minimal standard library

The source-level built-ins verified in the interpreter/runtime include:

- `print`, `len`, `str`, `gc` (target-specific), `argv`, `read_file`, `write_bytes`.

`STANDARD_LIBRARY.md` documents built-ins plus importable `lib/` helper modules (`result`, `io`, `math`, `collections`, `strings`, `maps`, `time`, and others). There is still no implicit `std.*` namespace, no complete network/concurrency API, and no exception-based error contract. Some file APIs are available on the full x64/interpreter path but are not part of the verified phase-1 subset.

### P1 — Package/build system remains partial

- `lumono_build.py` reads `lumono.toml`, resolves local and registry dependencies, writes `lumono.lock`, and invokes `lumoc`.
- Native `lumoc` resolves package-qualified imports through `--package`, local `--registry` (direct manifest or highest version subdirectory), `--constraint`, and opt-in `--manifest`.
- Remote `registry.json` fetching stays in `lumono_build.py`. Separate compilation is not implemented.
- Target configuration can still be passed through `lumoc` CLI flags.

Impact: local multi-package builds are possible; remote native registry fetching and separate compilation remain unfinished.

### P2 — No concurrency/async architecture

- No thread, task, async/await, Future/Promise, or scheduler syntax exists.
- The GC and runtime helpers assume a single execution context.
- `CONCURRENCY_DESIGN.md` records a design draft; no thread-safe runtime or GC implementation exists.

Impact: concurrency cannot be added safely as a syntax-only feature; the design draft exists, but the runtime and GC implementation is still required.

### P2 — Developer tooling is incomplete

- Present: conservative formatter `lumono_fmt.py`, JSON wrapper `lumono_diag.py`, native `--diagnostics=json`, documentation extractor `lumono_doc.py`, compiled test runner `lumono_test.py`, and assertion library `lib/testkit.lum`.
- Diagnostics carry codes and `line:col:width` spans on parse/type paths; LSP and debugger are absent.
- Compiler regression remains `tests/run_tests.py`; there is no CI configuration in the repository.
- `--emit-ir`, `--emit-ast`, and `--opt-report` are useful internal tools; they are not a complete user-facing IDE toolchain.

### Cross-target consistency findings

| Area | Difference / risk |
|---|---|
| Full-language target | Windows x64 uses the full AST backend + `runtime.lum`; other targets are partial |
| IR coverage | x86-64/ARM64/Windows x86 IR covers int/string/list/map, not class/closure/`&&`/`||` |
| Integer width | 32-bit on Windows x86; 64-bit on x64/ARM64 |
| Maps | Full x64 and x86-64 phase-1 use lazy hash; ARM64/Windows x86 phase-1 still linear-scan list payloads |
| GC | Full x64 has size-bucketed free table; x64 phase-1 has free list + 1MB arena; ARM64/Windows x86 have free list + per-object allocation |
| Runtime errors | Missing map `get` returns `null` on the full interpreter/runtime and `0` on phase-1; `remove` return value also differs |
| Printing | Boolean formatting differs between full and phase-1 runtimes |
| `gc()` | Available as an intrinsic on phase-1 paths, not exposed by the full Windows x64 compiler |
| Verification | Android x86-64 emulator coverage is strong; ARM64 physical/Kotlin-APK and Linux host glibc coverage are incomplete |

Do not infer full target parity from one successful target test. Cross-target semantics must be tested explicitly.

### Documentation inconsistencies

1. `LUMONO_SPEC.md` is a historical target draft: it contains `float`, `any`, `void`, and an example `import lumen.android`. The current compiler implements relative namespace imports, named imports, and package-qualified imports through `--package` / `--registry`; it still has no `float` and no general `any`. It is marked historical in `AI_GUIDE.md` but still reads as a target specification.
2. `STANDARD_LIBRARY.md` documents implemented `argv`, `read_file`, and `write_bytes` as full x64/interpreter builtins; they are not part of the verified phase-1 subset.
3. `README.md` contains historical engineering logs with old test counts and fixed-point sizes; the current baseline is the 486-test, 1472000-byte fixed point recorded above (not historical log counts).
4. `LUMONO_SPEC.md` now has an implementation-status table covering multi-target compilation and the phase-1 backends; the file remains a historical draft rather than the current implementation authority.

The audit Recommendation is to keep `LUMONO_SPEC.md` clearly historical, correct the current implementation docs where they under-report behavior, and make design proposals live in the new design documents rather than duplicate them in `LUMONO_SPEC.md`.

## 5. Architecture and Process Risks

- **Monolithic compiler:** `lumoc.lum` contains lexer, parser, validator, optimizer, three AST backends, three IR backends, object writers, and CLI. A module loader or type checker added here without a frontend boundary will increase coupling and self-host build risk.
- **Duplicated backends:** x86-64, ARM64, and x86 have separate AST paths and separate runtime helper emitters. Semantic fixes must be applied three times.
- **Partial IR migration:** Windows x64 full language is not on the shared IR. Class/closure support is not represented in the IR, so the optimizer cannot cover the full language.
- **Bootstrap dependency:** the self-hosted compiler is bootstrapped via the old Python host and the fixed-point discipline. The first implementation stage of any frontend change must preserve this path and be verified with byte-identical self-compilation.
- **Global state:** parser/type/backend state is stored in module globals, which makes isolated module compilation and unit testing harder.
- **Verification asymmetry:** many language tests run only on the Windows x64 full path, while target tests lean on structural checks and selected runtime scenarios.

## 6. Recommended Order (for approval)

1. **Guardrails first:** preserve the regression baseline, self-host fixed point, examples/templates, and docs language checks; add new tests before changing semantics.
2. **Module system P0:** core file-as-module model, namespace/named imports, explicit exports, graph resolution, cycle rejection, named-imported class inheritance, whole-program flattening, `--package` / native `--registry` package-qualified imports, and opt-in `--module-cache` / `--module-interface-cache` are implemented; remote native registry fetching and separate compilation remain.
3. **Gradual type system P0:** optional annotations, local inference, generic containers/functions, nominal interfaces, and type-erased runtime exist as a partial checked layer; a fully AST-integrated static type system remains.
4. **Error handling P1:** library-level `Result`/`Error` exists; exceptions remain deferred until evidence justifies the runtime cost.
5. **Standard library P1:** define stable cross-platform core APIs on top of modules and the error model; avoid speculative libraries.
6. **Package/build system P1:** manifest, dependency graph, lockfile, target configuration; file/module semantics must be stable first.
7. **Concurrency P2:** thread-safe GC/runtime model before syntax.
8. **Tooling P2:** formatter, JSON diagnostics, documentation extraction, and the compiled test runner exist; debugger/LSP remain.

These are proposals. No large implementation should start until the design documents are reviewed and approved, per the project's Low Learning Cost and self-host requirements.

## 7. Audit Limitations

This was a static repository review plus previously recorded regression evidence. It did not introduce or run new compiler tests for this report. Before implementing any item, rerun:

```bat
python tests\run_tests.py
python tests\run_examples.py
python templates\check_templates.py
python tests\check_docs_language.py
lumoc.exe lumoc.lum tests\_build\fixedpoint.exe runtime.lum
```

The recorded baseline is 486 tests passed, 44 examples passed, and a 1472000-byte byte-identical self-host fixed point.
