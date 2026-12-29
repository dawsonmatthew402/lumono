# Lumono Semantics

> Current implementation semantics. Backend differences are explicit; examples must not hide them.

## 1. Bindings and Scope

- `var` creates a mutable binding.
- `val` creates an immutable binding.
- `const` is an immutable alias in the current implementation; new examples prefer `val`.
- Blocks (`if`, `while`, `for`, function bodies) create local scopes; block-scope variables are renamed/mangled by the frontend.
- Assignment targets are variables, list/map indices, class fields, and (where supported) class/closure captured slots.
- Statement-terminating semicolons are optional.

## 2. Values and Truthiness

- Integers are signed; conditions treat 0 as false and non-zero as true.
- `false` and `0` are falsey; other values are truthy where a condition accepts them.
- Strings are values; concatenation and length follow the string model below.
- There is no implicit conversion between runtime value kinds except historical `str()`/print formatting and the full backend's permissive string/int concatenation. New strict backends reject mismatches where validation applies.

## 3. Operators

- Assignment is right-associative. `+= -= *= /= %= &= |= ^=` are parsed as `x = x op rhs` for the target; see `GRAMMAR.md`.
- Arithmetic precedence and associativity follow `GRAMMAR.md`.
- `+` with a string operand performs string concatenation in the full language; otherwise it is numeric addition.
- `&&`/`||` short-circuit in the full AST backends. Current CFG IR lowering does not handle `&&`/`||`; such programs fall back to legacy AST codegen on newer targets.
- Division/modulo by zero (`/` or `%` with a zero right operand) is a fatal runtime error on the full chain and on user `/`/`%` sites of all three phase-1 backends: prints `runtime error [rt.div_zero]: division by zero` to stdout and exits with status 1, with `(line L) (col C) (width W)` on AST paths (`expr_span(e)` of the binary expression, matching full x64 `emit_rt_loc(e)`) and `(line L) (col C) (width W)` on CFG IR paths (optional trailing IR `bin` span; legacy span-less IR dumps fall back to canonical unspanned text). `INT_MIN / -1` overflow is intentionally **not** guarded (non-portable; see §11). Compile-time constant folding (`ir_fold_bin`) is unchanged and leaves `/ 0` / `% 0` expressions to runtime.
- On full `windows-x64`, compiling with `--diagnostics=json` makes runtime fatal traps emit one JSON object matching the `lumono_diag.py` payload fields (`exit_code`, `diagnostics[].kind`/`severity`/`code`/`message`/`line`/`column`/`width`, `output`) and exit 1 instead of the default text line; default text output and phase-1/interpreter behavior are unchanged.

## 4. Control Flow

- `if`/`elif`/`else` selects the first truthy condition; `else if` is accepted.
- `while` repeats while the condition is truthy.
- `for i in start..end` uses `start` inclusive and `end` exclusive.
- `for x in collection` iterates list elements or map keys (insertion order in current maps).
- `break` exits the innermost loop; `continue` starts the next iteration.
- `return` exits the current function; a missing return value yields the default value (0 in current backends).

## 5. Functions and Closures

- Top-level functions may recurse and are called with positional arguments only.
- Nested `fn` declarations produce function values (closures).
- Closures capture an environment snapshot at creation. A closure may update its own captured slot (for example, a counter), but closures created at different times do not share a live outer cell.
- Function values can be stored in variables/lists, passed as arguments, returned, and called indirectly.
- Default arguments, named arguments, variadics, and overloading are not implemented.

## 6. Strings and Interpolation

- String literals are double-quoted; `str(int)` produces a decimal string.
- `+` concatenates strings; `len(s)` returns character count.
- `"text ${expr}"` evaluates and stringifies `expr`; `\${` produces a literal `${`.
- String comparison/ordering is not part of the supported subset; do not rely on it.

## 7. Lists and Maps

- List: `[a, b, c]`; `len(xs)`; `xs[i]`; `xs[i] = v` returns/stores the value; `xs.push(v)` appends; `for x in xs` iterates elements. In-bounds reads with `0 <= i < len(xs)` are portable; out-of-bounds and negative-index handling is target-dependent during guard rollout (see §11). On all three phase-1 backends (`windows-x86`, `linux-x64`/`android-x64` ELF, `linux-arm64`/`android-arm64` ELF), user list index **reads** (`xs[i]`) and list index **writes** (`xs[i] = v`) are guarded on both AST and CFG IR paths: `i < 0` or `i >= len(xs)` prints `runtime error [rt.index_range]: index out of range` to stdout and exits with status 1, with `(line L) (col C) (width W)` on the AST path (read target span for `xs[i]`, assignment span `xs[i] = v` for writes, matching full x64 `emit_rt_loc(e)`) and on the CFG IR path from optional trailing IR span metadata (`["list_get", [L, C, W]]` / `["list_set", [L, C, W]]`), so IR list traps also carry the same `(line L) (col C) (width W)`; legacy span-less IR instructions remain valid and fall back to the unspanned canonical message. Negative indices do **not** wrap on phase-1 (full x64 wraps `i` to `n + i` before checking). Low-level helpers (`YH_list_*`/`XH_list_*`/`AH_list_*`) remain unchecked internally so compiler-internal closure/map/class/loop callers are unaffected; user division/modulo by zero is guarded as specified in §3 (only compiler-internal arithmetic is unguarded).
- Map: `{"k": v, ...}`; `len(m)`; `m[k]`; `m[k] = v`; `m.has(k)`; `m.get(k)`; `m.remove(k)`; `m.keys()`; `for k in m` iterates keys.
- Current key type is string; phase-1 values are uniform int/string. Mixed values, non-string keys, complete nested-container semantics, and null/missing-key standardization remain partial/planned.

### Known Map Semantic Differences

- Full interpreter/Windows x64 chain: `m.get(missing)` yields `null`; `m.remove(k)` yields a boolean (`true`/`false`).
- Full x64 runtime maps use a lazy 64-bucket hash index at 8+ keys (FNV-style byte hash) while keeping insertion order through the keys/vals arrays; smaller maps scan linearly, and the index is an internal implementation detail, not a language-visible ordering rule.
- The x86-64 phase-1 backend uses the same lazy-hash threshold with a `[buckets, keys, vals]` map layout; ARM64 and Windows x86 phase-1 maps still linear-scan their list-payload representation.
- Phase-1/new backends: missing `get` yields `0`; `remove` returns a boolean as `1`/`0` (verified empirically on Windows x86 for both IR and AST paths, and from `XH_map_remove`/`AH_map_remove` helper sources for the ELF backends). No current backend returns the removed value.
- Map iteration and `keys()` preserve insertion order on every current backend; this is part of the portable contract below.
- Portable examples avoid printing these runtime-dependent results. The eventual decision must be made explicitly before tightening the standard library.

## 8. Classes

- `class Name: Parent { fields; methods }` with optional `fn` on methods.
- `init(...)` is the constructor; `Class(...)` constructs an instance.
- Fields declared in a parent are flattened into derived instances; `super.init(...)` and `super.method(...)` work in the supported class path.
- `self` refers to the instance; fields/methods are accessed with `.`; `val m = obj.method` binds a bound method.
- Class programs currently use a separate/permissive validation path; strict string/int validation is not applied to class programs.

## 9. Runtime and Memory

- Dynamic strings, lists, maps, closures, and class instances are managed automatically; there is no user-facing manual-free syntax.
- `gc()` is exposed by phase-1/new backends and their tests, but is **not** a function in the full Windows x64 compiler (using `gc()` there is an undefined-function error). Portable examples demonstrate allocation without calling `gc()`.
- GC object graphs are marked conservatively by the runtimes; each target has its own helper implementation (`XH_*`, `YH_*`, `AH_*`).

## 10. Errors and Diagnostics

- Compile errors use a `compile error:` prefix and include a line number when available; some tool/link failures use a more specific message.
- Current errors may occur at compile time or runtime. Examples record the actual expected error in `error.err`; `tests/run_examples.py` accepts either phase while checking the exact message.
- Error messages must be actionable; see the error contract in `LEARNING_COST.md`.
- There is no exception/try/catch language feature; do not write fake exception syntax.

## 11. Target Differences (Summary)

Verified matrix (2026-12-23). "Full chain" = Windows x64 compiler + self-hosted interpreter. Phase-1 = Windows x86 PE32, x86-64 ELF (linux-x64/android-x64), ARM64 ELF (linux-arm64/android-arm64).

| Behavior | Full chain (windows-x64) | windows-x86 phase-1 | x86-64 ELF phase-1 | ARM64 ELF phase-1 |
|---|---|---|---|---|
| Integer width | 64-bit signed | 32-bit signed, wraps silently | 64-bit signed | 64-bit signed |
| `print(true)` / `print(false)` | `true` / `false` | `1` / `0` | `1` / `0` (int-style) | `1` / `0` (int-style) |
| `print(1 == 1)` | `true` | `1` | `1` | `1` |
| Missing map `get` | `null` | `0` | `0` | `0` |
| Map `remove` return | boolean `true`/`false` | boolean as `1`/`0` | boolean as `1`/`0` | boolean as `1`/`0` |
| Map layout | `[buckets, keys, vals]`, lazy 64-bucket hash at 8+ keys | list payload `[k0,v0,...]`, linear scan | `[buckets, keys, vals]`, lazy hash | list payload, linear scan |
| Map iteration / `keys()` order | insertion order | insertion order | insertion order | insertion order |
| Explicit `gc()` | compile error: undefined function | intrinsic, returns freed count | intrinsic | intrinsic |
| Monotonic clock `__os_time_ms()` | `GetTickCount64` ms since system start | low 32 bits of `GetTickCount()` ms since start via PE32 IAT (AST and IR; signed 32-bit view wraps at `2^31`/`2^32` ms) | non-negative ms via raw Linux `clock_gettime(CLOCK_MONOTONIC)` syscall (AST and IR) | non-negative ms via raw Linux `clock_gettime(CLOCK_MONOTONIC)` syscall (AST and IR) |
| Wall-clock `__os_time_unix_ms()` | Unix ms via `GetSystemTimeAsFileTime` | low 32 bits of Unix epoch ms via `GetSystemTimeAsFileTime` + PE32 IAT (`(ft - 116444736000000000) / 10000` mod `2^32`, AST and IR) | Unix ms via raw Linux `clock_gettime(CLOCK_REALTIME)` syscall (AST and IR) | Unix ms via raw Linux `clock_gettime(CLOCK_REALTIME)` syscall (AST and IR) |
| String index `s[i]` | byte index (UTF-8 bytes) | compile error: indexing requires a list or map | compile error | compile error |
| `len(string)` | byte count | byte count | byte count | byte count |
| `/` and `%` | truncate toward zero | truncate toward zero | truncate toward zero | truncate toward zero |
| Division/modulo by zero (`a / 0`, `a % 0`) | `rt.div_zero` + exit 1 with `line:col:width` (via `RT_DIV0`/`rt_die`) | user AST/IR sites: `rt.div_zero` + exit 1 (AST `line:col:width`; IR line:col:width); zero checked before `idiv` | same user-site guard before `idiv` (AST `line:col:width`; IR line:col:width) | same user-site guard before `sdiv`/`msub` (AST `line:col:width`; IR line:col:width); x86 CPU `idiv`/`sdiv` hardware div-zero fault replaced by deterministic exit 1 |
| List index out of bounds (`xs[i]` read or `xs[i] = v` write) | `runtime error [rt.index_range]` with span, exit 1 (negative `i` first wraps to `n+i`) | guarded on user list index read and write (AST + IR): `rt.index_range` + exit 1 (`line:col:width` on both AST and IR; legacy span-less IR unspanned); negative `i` does not wrap | guarded on user list index read and write (AST + IR): `rt.index_range` + exit 1 (`line:col:width` on both AST and IR; legacy span-less IR unspanned); negative `i` does not wrap | guarded on user list index read and write (AST + IR): `rt.index_range` + exit 1 (`line:col:width` on both AST and IR; legacy span-less IR unspanned); negative `i` does not wrap |
| String + int | historically permissive | strict validation rejects | strict validation rejects | strict validation rejects |
| Class/closure IR | AST paths | AST fallback (not in CFG IR) | AST fallback | AST fallback |

Verification scope: full chain and windows-x86 rows were executed on this Windows host (`tests/semantic_contract_portable.lum`, `tests/semantic_contract_x64.lum`, `tests/target_cases/semantic_contract_x86.lum`). The ELF list-index OOB/negative trap rows and phase-1 division/modulo-by-zero trap rows (`windows-x86` executed natively under WOW64) are verified by end-to-end instruction-level execution of static PIE ELF `--exe` binaries via `tests/elf_trap_emu.py` (ARM64 `arm64_elf.py` `Emu` subclass; x86-64 capstone-decoded user-mode runner) plus `tests/elf_exe_check.py` static-PIE structure checks; other ELF map/GC rows rely on static-PIE structure checks, helper-source inspection (`XH_map_remove`/`AH_map_remove` return `1`/`0`), and earlier emulator runs recorded in `TESTING.md`, not device re-execution.

### Portable Semantic Contract

Guaranteed identical on all current targets (exercised by `tests/semantic_contract_portable.lum`, which must produce byte-identical output on the full chain, the interpreter, and windows-x86, and must compile for both Linux static-PIE targets):

- Integer arithmetic whose results stay in signed 32-bit range, including negative `/` and `%` truncation toward zero.
- `if`/`while`/numeric `for` (`start..end` exclusive upper bound)/`for-in` control flow; `break`/`continue` in the supported paths.
- ASCII string literals, `+` concatenation, `len` (byte count); avoid non-ASCII literals in portable output because byte indexing/formatting is runtime-visible.
- Lists of int/string elements: literals, `len`, index get/set at indices guaranteed in bounds (`0 <= i < len(xs)`), `push`, `for-in`.
- Maps with string keys and uniform int/string values: literals, `len`, index get/set on existing keys, `has` used only in conditions, `keys()` and `for-in` in insertion order, `remove` used only for its effect (then observe `len`).
- `str(int)` and `print` of ints/strings.

Explicitly NON-portable (do not rely on these across targets; guard or avoid):

- Integer results outside signed 32-bit range: windows-x86 wraps; 64-bit targets do not. There is no overflow error on any target.
- Printing bools or comparison results: `true`/`false` vs `1`/`0`. Convert through `if` to an int or string in portable code.
- `m.get(missing)` result: `null` vs `0`. Guard with `m.has(k)` first.
- Printing `m.remove(k)` or `m.has(k)` results directly (bool formatting differs even though remove is boolean everywhere).
- String indexing `s[i]`: full chain only.
- `gc()`: phase-1 targets only; undefined-function compile error on the full chain.
- Clock helpers `now_ms`/`now_unix_ms`/`unix_seconds` (`lib/time.lum` module): module wrapper remains windows-x64 only — importing the module pulls in `lib/strings.lum` (string indexing `s[i]`) and `lib/result.lum` (`Result` member lowering) that phase-1 backends cannot lower (verified by compile probe on `windows-x86`, `linux-x64`, `linux-arm64`), not because of clock intrinsics. Raw intrinsics: `__os_time_ms()` and `__os_time_unix_ms()` are both available on `linux-x64` and `linux-arm64` phase-1 (AST and IR, raw `clock_gettime(CLOCK_MONOTONIC/CLOCK_REALTIME)`) and on `windows-x86` (AST and IR, PE32 kernel32 IAT imports `GetTickCount` and `GetSystemTimeAsFileTime`). On `windows-x86` ints are untagged signed 32-bit: `__os_time_ms()` returns `GetTickCount()` uptime ms (low 32 bits, wraps mod `2^32` ms, values with bit 31 set print negative) and `__os_time_unix_ms()` returns the low 32 bits of Unix epoch ms (`ms mod 2^32` as signed int, wrapping every ~49.7 days); modular subtraction `u2 - u1` still yields exact small elapsed deltas across `2^31`/`2^32` wrap boundaries. `android-*` still rejects both clock intrinsics, and non-zero argument counts on phase-1 targets emit `__os_time_ms expects 0 arguments` / `__os_time_unix_ms expects 0 arguments`. Monotonic clock origin and wall-clock epoch values are non-portable across machines and targets; compare elapsed deltas only within one run.
- Division/modulo-by-zero `INT_MIN / -1` (and `INT_MIN % -1`) overflow: zero-only guards check divisor `== 0` and intentionally do not check signed overflow (same policy as full x64 `gen_expr`). Therefore `INT_MIN / -1` overflow behavior is non-portable: x86-64 ELF `idiv` and full-x64 `idiv` raise hardware `#DE` (Linux `SIGFPE`, Windows `0xC0000095` integer-overflow exception); `windows-x86` 32-bit `idiv` traps for `INT32_MIN / -1` (`-2147483648 / -1`) whereas 64-bit targets compute `2147483648` normally (32-bit result fits in 64-bit); ARM64 `sdiv`+`msub` wraps `INT64_MIN / -1` to `INT64_MIN` without trapping and yields remainder `0`. Avoid `INT_MIN / -1` in portable code. Only user AST/IR `/` and `%` emission sites are guarded; compiler-internal and formatter arithmetic helpers are unchanged.
- Out-of-bounds or negative list indexing: all three phase-1 backends trap user list reads and writes (`rt.index_range`, exit 1, negative indices do not wrap), whereas full x64 wraps negative indices (`n + i`) then traps with spans. Low-level phase-1 list helpers remain unguarded (see `ERROR_HANDLING_DESIGN.md` §11).
- Mixed string/int `+`: permissive only in the historical full chain; strict targets reject at compile time.

This contract documents current behavior; it does not change any runtime semantics. Aligning non-portable items (missing-key standardization, bool formatting, integer-width policy) requires an explicit decision per `TECHNICAL_DEBT.md` TD-006/TD-007 before any runtime change.

## 12. Modules

- A file is a module. Relative `import "./path.lum" as alias` loads the canonical path once. Package-qualified imports such as `import "mathlib/src/mathlib.lum" as math` resolve through `--package name=path` or native `--registry <dir>`: a direct `<dir>/<pkg>/lumono.toml` wins, otherwise the highest local `<dir>/<pkg>/<version>/` subdirectory is selected.
- `export` exposes top-level `fn`, `class`, `val`/`const`, and `var`; unexported declarations are private. Exported mutable `var` bindings are shared through imported names or namespace aliases.
- Module top-level content is declarations/imports only; no executable module initializers are supported.
- The dependency graph is loaded depth-first; import cycles are compile errors. Modules are lowered in dependency-first order into one translation unit, with dependency top-level names mangled and imported names resolved to the exported mangled symbols.
- Importing a missing member or a private member is a compile error; a module alias used as a value is rejected.
- Named imports (`import { add, PI as pi }`) bind local aliases to exported symbols; missing exports, duplicate aliases, and collisions with local declarations are compile errors. Classes can be used as parents through named imports or namespace-qualified `class Child: alias.Parent` syntax.
- Current limits: modules are deduplicated by canonical path within one compile; opt-in cross-process caching (`--module-cache <dir>`) reuses only pre-rename raw ASTs plus side-table deltas of unchanged module sources, re-running import resolution, visibility/cycle checks, rename, whole-program type checking, optimization, and native code generation on every compile (no incremental native codegen and no separate compilation). Imported classes can be constructed through `alias.Class(...)` or named imports.

Examples and expected outputs: `examples/`. Compiler module contracts: `templates/compiler-module/`.
