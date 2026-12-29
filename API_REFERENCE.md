# Lumono API Reference

Technical reference for the compiler CLI and cross-target interfaces. Language semantics are in `LANGUAGE_SPEC.md` and `SEMANTICS.md`; library functions are in `STANDARD_LIBRARY.md`.

## 1. `lumoc.exe` CLI

### Legacy Windows x64 form

```bat
lumoc.exe <input.lum> <output.exe> [runtime.lum]
```

Compiles the full-language Windows x64 path. If the runtime path is omitted, `runtime.lum` is used.

### Unified target form

```bat
lumoc.exe <input.lum> -o <output> --target <name> [--shared | --exe] [--jni <package.Class>] [--runtime <runtime.lum>]
```

| Option | Meaning |
|---|---|
| `--target <name>` | Target from `--targets` (default: `windows-x64`) |
| `-o <path>` | Output path; target-specific default extension is used when omitted |
| `--shared` | Build a shared library (ELF targets) |
| `--exe` | Build a static PIE executable (Linux targets) |
| `--jni <package.Class>` | Generate `Java_<package>_<Class>_<fn>` JNI exports for shared targets |
| `--runtime <path>` | Runtime source path for the full Windows x64 path |
| `--targets` | Print the target registry |
| `--target-info <name>` | Print target metadata as JSON |
| `--explain [<feature_id>]` | Query `spec/features.json` features (self-contained table mirrored into the binary; no source file required). No id: prints all 24 feature ids one per line, exit 0. With id: prints `feature`, `level`, `status`, `cost` (`learning`/`implementation`/`maintenance`/`token`), `syntax`, and `semantics` lines, exit 0. Unknown id or extra args print an `explain error:` message and exit 1. Must be the first argument (`lumoc --explain ...`). `--explain modules_import` semantics match live `--registry` lookup: a direct `<pkg>/lumono.toml` is preferred, otherwise the highest local `<pkg>/<version>/` subdirectory is selected |
| `--emit-ir <input.lum>` | Print the CFG-style linear IR for supported constructs |
| `--emit-ast <input.lum>` | Print a pre-rename JSON AST span tree to stdout (Task 59) and write no executable (even if `-o` is passed). Exit 0: stdout is a single strict JSON object (`format: "lumono-ast-v1"`). Lex/parse/module failure: exit 1 and stdout is JSON Lines compile diagnostics (`--diagnostics=json` format). Must not be combined with a compile output expectation |
| `--emit-obj <input.lum> [-o <out.obj>]` | Opt-in toy compiler COFF AMD64 object emitter (Task 71; parameter subset added Task 78) for separate-compilation integration validation. Restricts input to a single module with no imports and only top-level `fn` functions with 0, 1 or 2 parameters and a single `return` of: (a) integer literal in `0..2147483647` (`B8 imm32 C3`); (b) first parameter `a` for 1–2 params (`89 C8 C3`, `mov eax, ecx; ret`); (c) `a + b` or `b + a` for 2 params (`89 C8 01 D0 C3`, `mov eax, ecx; add eax, edx; ret`); (d) zero-argument direct call `callee()` (for 0 params: `E8 00000000 C3` with `REL32` disp at byte 1 as originally); or (e) one-argument forwarding call `callee(a)` for 1 param (`sub rsp,40` + `E8 rel32` + `add rsp,40` + `ret`, 14 bytes, `REL32` disp at byte 5 and ABI shadow space/alignment). Symbol names must be 1..8 chars of `[A-Za-z0-9_]`; functions padded with `0x90` NOP to 16 bytes in `.text`. Calls to functions not defined in same object emit undefined `EXTERNAL` symbol records resolved by the linker. Emits canonical COFF matching `lumono_obj.py` layout (byte-exact round-trip through `lumono_obj.write_coff` and CPU-executed cross-object links verified). Default output `<input>.obj` when `-o` omitted; prints `compile error:` and exit 1 without writing `.obj` on unsupported input. Never alters default `build_pe` compilation |
| `--module-cache-probe` (with `<input.lum>` and optional `--package`) | Read-only JSON feasibility probe: module paths, topological `order`, import `edges`, raw source-byte SHA-256, export names, and AST serialization length/SHA-256/roundtrip flag (no cache files written, no code generation; disables `--module-cache` even if both flags are passed) |
| `--module-cache <dir>` | Opt-in cross-process raw-AST module cache in existing directory `<dir>`: skips lex/parse of unchanged modules while still running whole-program rename/typecheck/codegen; missing `--module-cache` value fails (`--module-cache needs a directory`); missing/unwritable `<dir>` falls back gracefully to source |
| `--module-cache-key <text>` | Extra caller salt mixed into the module-cache key alongside compiler binary SHA-256, source SHA-256, schema, and `base` |
| `--module-cache-stats` | After a successful `--module-cache` compile, print trailing `module cache: hits=H misses=M` line (default compile stdout unchanged) |
| `--registry <dir>` (repeatable) | Local registry root lookup for non-relative `<pkg>/<path.lum>` imports not mapped by `--package`: per root in `--registry` order uses direct `<dir>/<pkg>/lumono.toml` if present (subject to `--constraint` when given for that package), else highest matching numeric version `<dir>/<pkg>/<version>/lumono.toml` (manifest `version` or subdir name, `name` must equal `<pkg>`, strict `major.minor[.patch]`). Preserves source-order root priority and `--package` precedence; remote `registry.json` fetching stays in `lumono_build.py` (`MODULE_SYSTEM_DESIGN.md` §10.11) |
| `--constraint <pkg>=<semver_range>` (repeatable) | Opt-in native `--registry` version constraint filter (Task 56): comma-separated AND clauses with operators `>=`, `<=`, `==`, `!=`, `>`, `<`, `^`, `~`, bare version (`==`), whole-clause `*` (matching `lumono_build.version_matches` grammar). Direct `<root>/<pkg>` manifest is still first choice when its `version` satisfies all constraints (otherwise falls through to version subdirs in the same root); first `--registry` root with any satisfying version wins; `--package` still overrides. No match fails with `package constraint not satisfied: <pkg>`; malformed specs fail immediately with `compile error: invalid --constraint`. Constraints are mixed into `--module-interface-cache` context salt (unconstrained salt unchanged) |
| `--manifest <lumono.toml>` (repeatable) | Opt-in native manifest `[dependencies]` loader (Task 57, applied after all options so flag order never matters): matches `lumono_build` spec shapes — string `dep = "libs/x"` is a local path relative to the manifest directory, `{ path = ..., version = ... }` is a local path with version constraint checked against the target manifest's `version`, and `{ version = ... }` without `path` adds a `--registry` semver range constraint. Bare/quoted keys, single/double-quoted strings with basic escapes, single-line inline tables with extra fields (`features`, etc.) and `#` trailers supported. Precedence: explicit `--package` > manifest local path > `--registry`. Unsupported forms (`[dependencies.x]` subtables, dotted `dep.version` keys, multi-line inline tables, duplicate keys, non-string `path`/`version`, invalid escapes, trailing commas in inline tables) fail before compilation with `compile error: ...` and exit 1 |
| `--opt-report <input.lum>` | Print the number of expression constants folded |
| `--time` | Opt-in compile phase timing for the full Windows x64 pipeline (Task 87). Appends `time: <phase> <ms> ms` lines on stdout after the normal `compiled:` line and changes nothing else: without the flag no clock is read, no extra line is printed, and the emitted program bytes are identical. Fixed phase order: `read`, `lex_parse`, `module_rename`, `module_hash`, `frontend_prep`, `infer_strings`, `typecheck`, `ir_opt`, `codegen`, `lay_data`, `other`, `total`; phases accumulate across modules and `other` is `total` minus the measured phases. Values come from `__os_time_ms` (~15.6 ms tick), so short phases may report `0`. Non-full-x64 targets print one `time: phase timing is only reported for the windows-x64 (full-x64) compile pipeline` line instead of numbers, and query modes that return before compiling (`--opt-report`, `--emit-ir`, `--emit-ast`, `--emit-obj`, `--target-info`) print no timing. `--time=<value>` is rejected as an unknown option and `--time` without an input prints usage and exits 1 |
| `--typecheck`, `--typecheck=warn` | Enable warning-only checks for annotated declarations/signatures; diagnostics include stable codes such as `type.return_mismatch` and line numbers where available |
| `--typecheck=error` | Treat the same coded annotated-type diagnostics as compile errors |
| `--diagnostics=json` | Emit compile/type/lex diagnostics as JSON Lines; other status text may remain |
| `lumono_diag.py --json-lines` | Wrapper output: one JSON diagnostic per line plus a final summary object |
| `lumono_diag.py --context` | Attach `source_line` text and, when a column is known, a `source_caret` line to diagnostics that have a line number |
| `lumono_fmt.py --ast-reflow [--lumoc <path>]` | Opt-in AST-assisted continuation indentation over `lumoc --emit-ast` (Task 60): re-indents interior lines of multi-line `call`/`mcall`/`list`/`map`/`index` spans and multi-line `fn`/`method` parameter lists (Task 70) that contain no `"` and no `//` comment on any span line, aligning closing delimiters with the opening line. Strings (including multi-line strings) and comment-bearing spans are left exactly as default `format_text` leaves them. Supports stdout/`--check`/`--write`; rejects stdin `-`, syntax errors, or missing `lumoc` with `formatter error:` exit 2 (never modifying files on error). Default `lumono_fmt.py` output bytes are unchanged |
| `lumono_doc.py <input.lum> [--json] [--all] [--lumoc <path>]` | Standalone read-only API doc extractor over `lumoc --emit-ast` (Task 62): exported `fn`/`class`/`val`/`var` symbols by default (`--all` adds internal top-level symbols), exact type-annotated signatures from source header spans, class fields and method signatures. `--json` emits deterministic `lumono-doc-v1` JSON; default emits Markdown. Errors print `docgen error:` on stderr and exit 2 with empty stdout (Task 62) |
| `lumono_test.py [--dir <dir>] [--json] [--lumoc <path>] [--runtime <path>] [--typecheck] [--timeout <sec>] [files.lum ...]` | Discovery-based compiled user test runner (Task 77): runs non-recursive `test_*.lum` (sorted by name) or explicit files; compiles into a temporary directory cleaned in `finally` and executes with working directory set to each test's directory (so relative imports work) and timeout. Reports statuses `passed`/`failed`/`timeout`/`compile_error` in deterministic text or `--json` (`sort_keys=True`, no timing fields, byte-identical across runs). With opt-in `--functions` (Task 79), scans `*.lum` (or explicit files) via `--emit-ast` and runs each exported zero-arg `test_*` function (`int` return, 0 pass) in an isolated temporary driver importing the module namespace, reporting `<file>::<fn>` names with `--match` filtering (ignoring non-exported/non-`test_` functions and module `main`); syntax-broken modules report file-level `compile_error` alongside good functions. Exit 0 iff all pass, 1 on any non-passing test, 2 with `test runner error:` on CLI errors or zero matching functions (Task 77/79) |
| `--diagnostics=text` | Use the default human-readable diagnostic format |
| `--help`, `-h` | Usage |

The legacy positional form remains supported. `--shared` and `--exe` cannot be combined.

### Exit behavior

- Compiler CLI returns 0 on success and non-zero on compile/usage errors.
- Typecheck diagnostics have stable codes (`type.return_mismatch`, `type.argument_mismatch`, `type.assignment_mismatch`, `type.local_initializer_mismatch`, `type.initializer_mismatch`, `type.unknown_type`, `type.override_mismatch`, `type.argument_count_mismatch`, `type.index_key_mismatch`, `type.index_type_mismatch`, `type.for_bound_mismatch`, `type.forin_container_mismatch`); lex/parse/module compile errors expose codes such as `lex.error`, `parse.error`, `module.error`; runtime fatal diagnostics expose codes such as `rt.index_range`, `rt.unknown_method`, and `rt.div_zero`.
- Generated programs use `main`'s result as the process exit code where the target/runtime supports it.
- Diagnostics may occur at compile time or runtime; see `SEMANTICS.md`.


## `--emit-ast` JSON AST Schema (`lumono-ast-v1`)

`lumoc --emit-ast <input.lum>` loads modules (entry plus transitive relative/package/registry imports) and prints a single compact JSON object on stdout:

- Top-level keys: `format` (`"lumono-ast-v1"`), `entry` (normalized entry path), `order` (module ids in topological load order), `modules` (array in module-id order).
- Each module object: `id` (int), `path` (string), `is_entry` (bool), `exports` (array of export name/kind pairs as in `--module-cache-probe`), `decls` (array of top-level declaration nodes), plus the additive Task 83 `types` array of stable symbol/type records owned by that module in declaration order: `{"kind":"fn","name","line","params","ret"[,"tparams"[,"bounds"]]}`, `{"kind":"method","class","name","line","params","ret"}`, `{"kind":"field","class","name","line","type"}`, `{"kind":"var","name","line","type"}`, `{"kind":"iface","name","line","exported","methods":[{"name","params","ret"}]}`, `{"kind":"cls_ifaces","class","line","ifaces"}` and `{"kind":"cls_tparams","class","line","tparams"[,"bounds"]}`. Names are raw source names (never `__mN_` internal names), ownership comes from the module rename prefix or the Task 82 interface owner field, `local` declarations are excluded, and consumers must ignore unknown keys (`format` stays `lumono-ast-v1`).
- AST nodes with a known span are objects `{"k": kind, "s": [line, col, width], "f": [field...]}` where `s` is 1-based line/column and token/header width (from inline expression `@span` or recorded `g_node_spans` header/method/field spans). Non-spanned or plain data lists (parameter name lists, import name lists, map key/value arrays, statement body lists) are JSON arrays; numbers, booleans, and `null` map to JSON primitives. Parser metadata (`@span` tags and `@col:` trailer strings / trailing statement line integers) is removed from `f` (`s` carries the span instead). Identifiers and declarations are **pre-rename** source names (never `__mN_` internal names).
- JSON string escaping is strict: quotes, backslashes, `\n`, `\r`, `\t`, `\b`, `\f`, and all other `<0x20` bytes as `\u00XX` are escaped, so standard `json.loads` parses every stdout byte stream on exit 0 (and parses each JSONL line on error).
- Span-less fallback is `[0, 0, 0]`; consumers must treat `line == 0` as unknown and never guess byte offsets from it. Query mode does not run typecheck, optimizer, or code generation and leaves default compile behavior and bytes unchanged.

## 2. Target Metadata (`--target-info`)

Example:

```json
{"name":"android-arm64","os":"android","arch":"aarch64","abi":"aapcs64","format":"elf64","outputs":"shared","backend":"arm64","ptr_size":8}
```

Authoritative target records: `target_specs()` in `lumoc.lum`. Fields:

```text
[name, os, arch, abi, format, outputs, backend, shared_ok, exe_ok]
```

Targets currently registered:

| Target | OS | Arch | ABI | Format | Outputs | Backend |
|---|---|---|---|---|---|---|
| `windows-x64` | windows | x86_64 | msvc-x64 | pe32+ | exe+shared | x64full |
| `windows-x86` | windows | x86 | cdecl-win32 | pe32 | exe | x86 |
| `android-arm64` | android | aarch64 | aapcs64 | elf64 | shared | arm64 |
| `android-x64` | android | x86_64 | sysv-amd64 | elf64 | shared | x64 |
| `linux-arm64` | linux | aarch64 | aapcs64 | elf64 | shared+exe | arm64 |
| `linux-x64` | linux | x86_64 | sysv-amd64 | elf64 | shared+exe | x64 |

### Windows x64 DLL (`--shared`)

```bat
lumoc.exe lib.lum -o lumono_test.dll --target windows-x64 --shared --runtime runtime.lum
```

This emits a PE32+ DLL with an export table for top-level user functions
(`main` and runtime helpers are not exported). Exports use C ABI wrappers with
0-4 signed 32-bit integer parameters and a signed 32-bit integer return value;
the wrapper tags arguments and untags the result for the Lumono runtime. The
DLL entry point initializes the heap and top-level globals on
`DLL_PROCESS_ATTACH`. It is callable through C/Python ctypes/C# P/Invoke/Java
FFM. `--jni` with `windows-x64 --shared` is not supported yet.

## 3. Compiler Interfaces

| Interface | Input | Output / side effect |
|---|---|---|
| `frontend_parse(src, base)` | source text | AST list; shared parse/rename/inference/validation/optimizer pipeline |
| `target_lookup(name)` | target name | target record or NUL |
| `target_compile(spec, inpath, outpath, shared, exe_mode, jni, rpath)` | target record and CLI paths | invokes the selected backend and writes output |
| `abi_lookup(name)` / `abi_syscall(name)` | ABI name / syscall key | ABI record / syscall number |
| `cfg_opt()` | global CFG instruction list | optimized CFG list in `g_cfg` |
| `format_lookup(name)` | format name | format metadata or NUL |
| `format_write_elf/pe64/pe32` | format-specific arguments | object file written to disk |
| `--emit-ir` | input file | textual CFG IR for the supported subset |
| `--opt-report` | input file | expression constant-fold count |
| `--module-cache-probe` | entry input file | JSON module-graph/source-SHA-256/AST roundtrip feasibility report (`MODULE_SYSTEM_DESIGN.md` §10) |
| `--module-cache <dir>` | pre-existing cache directory path | `.lumcache` entries named `mc_<key>.lumcache` (`<sha256(body)>\n<body>` format); corrupt entries fall back to source and are rewritten on successful load (`MODULE_SYSTEM_DESIGN.md` §10.7) |

Compiler symbols and module details: `ARCHITECTURE.md`; compiler-module contracts: `templates/compiler-module/`.

## 4. CFG IR Instruction Set

```text
const <int>            load <name>           store <name>
bin <op>               un <op>               dup / drop
call <fn> <argc>       print <argc> <types>
jmp <label>            jz <label>            label <name>            ret
str <literal>          concat                 strlen                  intstr
list <count>           list_len               list_get / list_set / list_push
map <count>            map_len                map_get / map_set
map_has / map_remove   map_keys
```

- `print` carries a type tag per argument (`i` = int, `s` = string).
- `cfg_opt()` removes `const|load; drop` pairs, performs local constant propagation and IR constant folding, folds `const c; jz`, removes integer identity operations, rewrites `store x; load x` to `dup; store x`, and performs basic-block dead-code/jump/label cleanup for all IR consumers.
- Current lowering covers int/bool/control-flow, strings, lists, and maps. Class/closure/`forin`/`break`/`continue`/`&&`/`||` are not lowered and fall back to AST backends.

## 5. JNI and Android

For shared targets, `--jni <package.Class>` emits JNI symbols named `Java_<mangled-package>_<Class>_<fn>`. Example:

```bat
lumoc.exe tests\cross_target.lum -o liblumono_demo.so --target android-arm64 --shared --jni com.example.lumono.NativeLib
```

The Kotlin sample declares:

```kotlin
external fun compute(n: Int): Int
```

and loads `liblumono_demo.so`. Android project/build commands and verified scope are in `android/README.md`.

## 6. Error Contract

Diagnostics should include:

1. location (`compile error ... (line N)` and, for parse/lex diagnostics, `(col M)`),
2. problem,
3. expected/actual values where relevant,
4. a corrective next step when possible.

Examples: `tests/parse_error.err`, `tests/semantic_error.err`, and `examples/features/*/error.err`.

## 7. Machine-Readable Feature Spec

`spec/features.json` is the authoritative inventory. Required feature record fields include:

```json
{
  "id": "feature_id",
  "name": "Human-readable name",
  "level": "core | advanced",
  "status": "implemented | partial | proposed",
  "syntax": "...",
  "example": "...",
  "semantics": "...",
  "cost": {"learning": 1, "implementation": 1, "maintenance": 1, "token": 1},
  "replaces_or_reuses": "...",
  "notes": "..."
}
```

`tests/run_tests.py` validates JSON structure, unique IDs, examples, semantics, and 1–5 cost values.

## 8. Current Limits

The target registry and IR consumers are implemented for the subsets above. Class/closure IR lowering, a backend-independent ELF/PE/Mach-O layout API, a unified runtime abstraction, modules/import, and complete map semantics remain future work. See `ROADMAP.md`.
