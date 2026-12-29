# Lumono Testing

This document defines the test commands, suites, and verified scope. Do not report a target or feature as verified beyond the scope listed here.

## 1. Commands

```bat
:: Full regression (compiler, interpreter, target ELFs, IR/optimizer, spec, examples, templates)
python tests\run_tests.py

:: Runnable feature examples only (basic/practical/complex/error)
python tests\run_examples.py

:: Templates and compiler-module sample checks
python templates\check_templates.py

:: Documentation language policy (English prose outside code)
python tests\check_docs_language.py

:: Self-host fixed point check
lumoc.exe lumoc.lum tests\_build\fixedpoint.exe runtime.lum
```

Compare the self-compiled bytes with `lumoc.exe`; they must be byte-identical.

Android sample build:

```bat
android\build.cmd
```

## 2. Test Suites

| Suite | Location | Scope |
|---|---|---|
| Generic language tests | `tests/*.lum` + `*.out` / `*.err` | Full Windows x64 compiler and self-hosted interpreter; `.fail*.lum` expect compile errors |
| Target cases | `tests/target_cases/` | Windows x86, Android x64/ARM64, Linux x64/ARM64 structure/emulation; `semantic_contract_x86.lum` pins 32-bit wrap, int-style bool print, and map sentinel results |
| Semantic contract cases | `tests/semantic_contract_portable.lum`, `tests/semantic_contract_x64.lum`, `tests/semantic_contract_gc.fail.lum` | Portable subset must produce identical output on compiled x64, interpreter, and windows-x86 and compile for both Linux static PIE targets; x64-specific bool/null/64-bit/byte-index behavior; full-chain `gc()` rejection |
| Target error cases | `tests/target_errors/` | Strict string/int validation |
| IR/optimizer cases | `tests/ir_*.lum`, `tests/opt_fold.lum` | `--emit-ir`, `--opt-report`, IR execution |
| Module cases | `tests/modules/` | Namespace/named/package imports, aliases, exported mutable variables, relative parent paths, private-member rejection, cycle rejection, named-imported class inheritance, dynamic Result/Error and Result-returning read/write IO usage, math/collections/strings/maps/time helpers, `--module-cache-probe` import graph/source SHA-256 (UTF-8/BOM/CRLF/padding boundaries)/AST roundtrip/comment-only stability/negative paths, native `--module-cache` cross-target byte identity (x64/x86/linux-x64)/pre-rename raw AST boundary/partial edit/graph reshuffle/`--package` remap/typecheck text+JSON span identity and error-mode rejection/corrupt and SHA-256-valid adversarial fallback+self-heal/compiler-hash key isolation/export-visibility and cycle failure recovery/CLI and nonexistent-dir behavior, full x64/x86 targets, Linux x64 structure |
| Project build case | `tests/project_fixture/`, `tests/project_registry/`, `tests/project_registry_versions/`, `tests/registry/`, `tests/registry_versions/` + `lumono_build.py` | Manifest parsing, local semver constraints, path/registry dependencies, highest matching registry version selection, package checksums, lockfile/locked verification, build cache, remote file/HTTP registries, source priority, index caching and `--offline` cache reuse/empty-cache rejection, lockfile `registry_url`/`remote_pin` pinning (online `--locked` freshness, per-package granularity, offline cached-index tamper rejection, `--registry-cache` builds and runtime output), `--module-cache DIR` pass-through with recursive directory creation, warm/partial-edit byte-identical executables vs uncached builds, and empty-value rejection, `--module-cache-stat`/`--module-cache-clear` read-only stats, exact-namespace/containment cleanup, permission/missing-dir/root guards, `--module-fingerprints` per-module/interface/graph dry-run deltas, state write only via `--save-module-state`, probe-failure state preservation, default build unchanged, `--incremental` opt-in affected-module report/state persistence/auto raw-AST cache and flag guards, Windows x64 build |
| Tooling cases | `lumono_diag.py`, `lumono_fmt.py`, installer scripts | JSON diagnostic conversion including parse/lex columns and JSON Lines mode, conservative formatter check/write/stdin/compile and multi-line string content preservation, install/copy/reinstall/verify/compile/uninstall |
| Typecheck cases | `tests/typecheck/` | Warning/error diagnostic codes, local/global initializer, assignment, container literal inference, heterogeneous/nested container literal element/key/value shape checks (`type.literal_element_mismatch` on `container_lit_bad.lum`/`container_lit_ok.lum` with exact item `line:col:width` in text and JSON, wrapper carets, error-mode rejection, clean/dynamic literal and default-mode non-interference plus default/warn/error binary parity), explicit `: void` value-return and non-`void` bare-`return` checks (`type.return_mismatch`), class method and constructor `init` return policies (`method_ret_bad.lum`/`method_ret_ok.lum`: value return in `init` warned, bare `return` in unannotated/`: void` `init` allowed, unannotated non-`init` methods dynamic, warn/error text+JSON `line:col:width`, wrapper carets, default-mode non-interference and default/warn/error binary parity), strict operator operand typing (`op_type_bad.lum`/`op_type_ok.lum` for `type.operator_mismatch` on `- * / % & | ^ << >>`, non-string `+`, unary `-`/`~`, exact operand spans, permissive `string +` and dynamic controls, error text/JSON and wrapper carets, and default/warn/error parity), broadened Result guard-path narrowing (`result_guard_bad.lum`/`result_guard_ok.lum` for `is_err`/`not is_err` branch/else and `&&`/`||` RHS guard narrowing on `.value` with exact spans, warn/error JSON, wrapper carets, dynamic-target zero-warning controls, and default byte parity), Result callback return-type inference for unannotated/partially-annotated named callbacks (`cb_infer_bad.lum`/`cb_infer_ok.lum`: receiver-`T` parameter inference, homogeneous terminal-return inference feeding `map_ok`/`and_then` result types and `and_then` `Result`-return checks under `type.local_initializer_mismatch`/`type.argument_mismatch`, variable-indirect/local-temp/mixed/non-terminal return dynamic controls, error text/JSON and wrapper carets, and default/warn/error parity), scalar/class-expected sites receiving list/map literals (`scalar_lit_bad.lum`/`scalar_lit_ok.lum`: `tc_check_container_lit` checks `int`/`string`/`bool`/`class` expected nodes across local/global initializers, assignments, arguments, and returns with exact literal `line:col:width` under existing site mismatch codes, unannotated/dynamic controls, error text/JSON and wrapper carets, and default/warn/error parity), `while` loop and compound `&&` conjunction guard narrowing (`while_conj_bad.lum`/`while_conj_ok.lum`: loop-body and multi-guard then-branch narrowing on typed `Result` receivers, `||` disjunction non-narrowing and loop reassignment invalidation controls, error text/JSON and wrapper carets, and default/warn/error parity), missing value-return checks on annotated non-`void` zero-`return` bodies (`missing_ret_bad.lum`/`missing_ret_ok.lum`: top-level functions and class methods reported with `type.return_mismatch` at exact declaration spans, conditional-return/unannotated/`: void`/`init` controls clean, plus all-paths `if`/`elif`/`else` partial-return fallthrough analysis with bare-return de-duplication (`ret_paths_bad.lum`/`ret_paths_ok.lum`, `missing_ret_bad.lum` `partial_ret` covered), error text/JSON and wrapper carets, and default/warn/error parity), local type propagation, return, argument, class constructor/method return and argument checks, class field checks, unknown annotation types, generic annotation shape/arity, nested generic normalization (`map<string,list<int>>` vs inferred `map<string,[]int>`, nested params, `>=` token split, bare `[]` rejection, nested mismatch warn+error), typecheck-only `Result<T,E>` inference/equality, `value_or`/`map_ok`/`and_then` callback checks, `if r.ok`/`else`/`not r.ok`/`is_ok` Result control-flow narrowing (warn and error modes plus runtime), declaration/signature line:col:width spans, line diagnostics, clean annotated signature |
| Diagnostic-code cases | compile tests | `parse.error`, `module.error`, and typecheck codes in compile output |
| Diagnostic span cases | `tests/typecheck/error.lum`, `parse_col.fail.lum`, `runtime_span_idx.lum`, `runtime_span_div.lum`, `decl_span.lum` | Native JSON additive `width` (`line`/`column` unchanged), text `(line N) (col M) (width W)`, wrapper multi-caret `source_caret` and legacy width-less parsing, wrapper runtime `line`/`column`/`width` fields, compiled x64 index-range (`3:9:5`) and div-zero (`3:9:6`) runtime spans, declaration/method/field override and all type warnings carrying exact line:col:width (warn and error modes) plus wrapper multi-caret alignment; native full-x64 `--diagnostics=json` runtime JSON payload (kind/severity/code/message/line/column/width/exit_code/output) with default text parity |
| Result-returning IO text replace/prepend operations | `tests/modules/io_text_ops.lum` compiled by `tests/run_tests.py` | Missing-file `io.not_found`, multi-occurrence `replace_text` and `strings.replace` empty-pattern no-op, `prepend_text` create-on-missing and prepend-on-existing, `replace_text_ok`/`prepend_text_ok` booleans, `io.write_failed` on missing parent directory, and default/`--typecheck`/`--typecheck=error` warning-free byte-identical executables running identical output (files pre- and post-cleaned) |
| Result-returning IO file/directory operations | `tests/modules/io_file_ops.lum` compiled by `tests/run_tests.py` | Pre-cleans `BUILD/io_ops_dir` (incl. nested `sub`) and `io_ops_a.txt`/`io_ops_b.txt`/`io_ops_c.txt` before compiling so repeated runs start clean; verifies `io.not_found` on missing delete, `rename_file`/`read_text` content roundtrip, `mkdir_path` ok on first create and `io.mkdir_failed` on already-existing directory, nested `mkdir_path`, missing-source rename failure (`false`) and `*_ok` boolean helpers |
| Unhooked x64 member-assignment span hook | `tests/run_tests.py` inline `m.foo = 7` and `p.nope = 7` after prior hooked lines, plus valid `self.a`/`p.a` assignment | `rt.member_assign` and `rt.unknown_field` emit their own `(line, col, width)` (not stale `rt_err_span` line), verified via native exe run, `lumono_diag.parse_lines` and `attach_context` caret counts; positive member assignment matches on native exe and `lumono_self.exe` interpreter |
| Phase-1 runtime guard cases | `tests/run_tests.py` inline x86/ELF AST (`while ... break` non-IR path) and CFG IR `list_get`/`list_set` cases; ELF `--exe` artifacts run via `tests/elf_trap_emu.py` and checked by `tests/elf_exe_check.py` | `windows-x86` (native WOW64 run) and `linux-x64`/`linux-arm64` (end-to-end instruction-level emulation: x86-64 capstone-decoded runner, ARM64 `arm64_elf.py` `Emu` subclass with flat heap/ELF memory, ADR/LDRB/STRB/UBFM/SVC) user list index read and write in-bounds pass-through, OOB and negative-index trap with exit 1 and stdout `runtime error [rt.index_range]: index out of range`, exact AST read `line:col:width` (`3:23:5`, `3:23:6`) and assignment spans (`3:17:10`, `3:17:11`) plus `lumono_diag.parse_lines` and caret counts, IR traps with matching `line:col:width` via optional trailing `list_get`/`list_set` IR span metadata (legacy span-less IR falls back to unspanned canonical text), byte-identical low-level `XH_list_*`/`AH_list_*` helper bodies, and `list_basic`/`closure`/`class`/`ir_lists`/`ir_maps` regressions on ELF targets |
| Phase-1 IR list span metadata | `tests/run_tests.py` per-target blocks for `windows-x86`/`linux-x64`/`linux-arm64` plus updated `x86g`/`w_`/`eg_` IR expectations | IR `list_get`/`list_set` OOB/negative read/write traps carry exact `(line, col, width)` matching AST (`lumono_diag.parse_lines` + caret count), multi-block loop/`if` `cfg_opt`-lowered IR trap and in-bounds parity (`63\n` before trap, `63\n31\n` pass), AST vs IR text parity, and `--emit-ir` dump lines remaining plain `list_get`/`list_set` without span text |
| Phase-1 division/modulo-by-zero guards | `tests/run_tests.py` inline AST (`break` in loop forces non-IR) and CFG IR `/`/`%` cases on `windows-x86`, `linux-x64`, `linux-arm64` | Native WOW64 run for `windows-x86` and end-to-end `elf_trap_emu.py` for ELF targets: nonzero `/` and `%` (incl. negative operands) exact results, zero-divisor AST traps (`rt.div_zero` + exit 1 + exact `line:col:width` verified via `lumono_diag.parse_lines` and caret count, including function-body `a/b` and `a%b` after a successful nonzero call), spanned IR traps (`line:col:width` via optional trailing IR `bin` span metadata; legacy span-less IR fallback canonical unspanned), canonical message bytes in artifact, `elf_exe_check.py` for ELF AST/IR artifacts, and `blockscope`/`cross_target`/`opt_fold` `/`/`%` regressions vs `.out` |
| Module interface header cache tests | `tests/run_tests.py` `module interface cache` block (isolated fixture under `tests/_build`, cleaned in `finally`) | Opt-in `--module-interface-cache` cold/warm and standalone hits (`hits=3 misses=0`) skipping `mod_export_sigs` with byte-identical outputs, corrupt and cross-module-swapped (`module_cache.if_incompatible`) sidecar self-heal, CLI missing/empty value and nonexistent-dir fallback, probe non-interference, `lumono_build.py` pass-through and validation, and `interface_sha256`/`interface_context_sha256`/`interface_affected` invalidation across body-only edits, signature edits, and DFS `id` shifts (`MODULE_SYSTEM_DESIGN.md` §10.10), plus the `module interface context cache` block (v2 `ctx_hash` sidecar cold `0/4` and warm `4/0` byte parity, probe `export_sigs` ground-truth equality, combined raw+interface cache cold/warm parity, `--module-fingerprints` `canonical_interface_sha256` unchanged, dependency `unused_extra` signature edit invalidating 2 dependent sidecars via `module_cache.if_context` (`hits=1 misses=3`, independent sidecar bytes untouched) then `4/0`, `--typecheck=error` option salt and `--package` map salt invalidation on identical `if_` paths (`0/4`, 4 context warnings, binary parity), `--module-cache-key` salt namespace isolation without warnings while default salt still hits, synthetic legacy v1 `module_cache.if_incompatible` self-heal to v2, corrupt bytes and tampered `ctx_hash` self-heal, `linux-x64` ELF cold/warm parity and `elf_trap_emu` execution, and `lumono_build.py` default build parity) |
| Remote archive download caching tests | `tests/run_tests.py` `remote archive download caching` block (local `ThreadingHTTPServer` on `127.0.0.1` ephemeral port with request counters and in-memory ZIP/JSON routes) | Positive: pinned + unpinned `archive` specs (relative and root/wrapper ZIP layouts, binary non-`.lum` asset byte fidelity), pinned online blob cache hit with zero re-download of pinned archive URL, unpinned online fetch with content dedup (2 blobs for 3 URLs across mirror registries), `--locked` build/run of archive consumer (`41`) and stale-lock detection on archive URL edit, online tampered-blob self-heal re-download, full `--offline` (server stopped) re-materialization after deleting package dirs and `--offline --locked`. Negative: HTTP 500/404, `archive_sha256` mismatch and malformed hex, non-ZIP body with valid hash, `../`/absolute-path traversal and symlink entries, manifest identity mismatch (all leave zero new blobs/pointers/cached index/`.staging-*` or escaped files), `--offline` with tampered blob, missing blobs, or missing `by-url` pointer (`--offline` cases run with server stopped proving zero `urlopen`/network access) |
| Examples | `examples/features/` | 9 topic packages × basic/practical/complex/error plus modules/result; runnable examples compile and run (module package skips interpreter) |
| Templates | `templates/` | Single-file library, compiler-module sample, language-feature package checker |
| Feature spec validation | `spec/features.json` | JSON, unique IDs, example/semantics fields, cost range |
| Documentation language | `tests/check_docs_language.py` | All Markdown files: no CJK prose outside fenced code blocks and inline code |
| ELF/AArch64 helpers | `tests/arm64_elf.py`, `tests/elf_exe_check.py`, `tests/elf_trap_emu.py` | ELF structure and AArch64 instruction-level emulation; `tests/elf_trap_emu.py` runs static PIE ELF `--exe` binaries end-to-end (ARM64 `arm64_elf.Emu` subclass and x86-64 capstone-based user-mode interpreter, emulating `write`/`exit`/`mmap`) for runtime trap verification |

Last verified baseline at the latest documentation migration:

- `tests/run_examples.py`: **44 passed, 0 failed**
- `templates/check_templates.py`: all checks passed
- `tests/run_tests.py`: **486 passed, 0 failed**
- Self-host fixed point: **1472000 bytes, byte-identical**

Re-run these commands after changes; values may change with source updates. Keep README/ROADMAP/TESTING synchronized if the fixed-point size changes.

## 3. Verified Scope

- **Windows x64**: full-language compiler and self-host fixed point on this Windows host.
- **Windows x86**: phase-1 PE32 executable tests via WOW64.
- **x86-64 Linux static PIE**: executed on Android 16 x86_64 emulator for selected IR examples (`cross_target`, `ir_cfg`, `ir_strings`, `ir_lists`, `ir_maps`).
- **ARM64**: AArch64 instruction-level emulation for JNI/plain ABI; earlier physical Android phone runs verified JNI/static PIE behavior. Latest IR stages were not re-run on a physical ARM64 phone in the final documentation cycle.
- **Android Kotlin/Gradle**: Gradle 8.9/AGP 8.7.3/Kotlin 2.2.10 APK build verified; Kotlin APK ran on Android 16 x86_64 emulator with logcat `LumonoDemo: Lumono compute(10) = 183`. Kotlin APK ARM64 runtime is not verified.
- **Linux host glibc/dynamic-linker**: not verified; ELF tests run on Android kernels/emulation.

## 4. Examples and Error Expectations

`tests/run_examples.py` checks:

- Runnable examples compile with `lumoc.exe`, run, and match `.out`.
- If `lumono_self.exe` exists, the interpreter output must also match.
- Error examples may fail at compile time or runtime:
  - compile-time: non-zero compiler exit + `compile error` + expected text in `.err`;
  - runtime: executable non-zero exit + expected text in `.err`.

## 5. Adding Tests

- Generic feature: `<name>.lum` + `<name>.out`; expected compile error: `<name>.fail.lum` + `<name>.err`.
- Feature package: add four cases under `examples/features/<feature>/` and include a package manifest if using `templates/language-feature/`.
- Compiler module: use `templates/compiler-module/MODULE_TEMPLATE.md` and a real runnable test.
- Update `spec/features.json` for new/changed language features.
- Do not mark planned syntax as runnable; do not weaken assertions to hide failures.

## 6. Known Limits

- No ARM64 Kotlin APK runtime verification.
- No Linux host glibc/dynamic-linker execution.
- No Windows x64 CFG-IR migration yet; full x64 uses the legacy AST path.
- Class/closure are not in CFG IR; map full semantics and nested containers remain incomplete.
- Some failures are compiler-internal labels or runtime errors; preserve the real diagnostic and report it rather than rewriting the example to bypass the limit.
