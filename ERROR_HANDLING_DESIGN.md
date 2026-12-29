# Lumono Error Handling Design (Proposal)

Status: **P1-B dynamic Result/Error library, typecheck-only `Result<T,E>` generic annotations, helper type contracts, and `if r.ok`/`else`/`not r.ok`/`is_ok`/`is_err`/`&&`/`||` RHS control-flow narrowing, compile/typecheck/runtime diagnostic codes (including `type.override_mismatch`), JSON wrapper, native compiler JSON diagnostics, parse/lex line:col:width, expression-width type spans, and windows-x64 hooked runtime line:col:width spans implemented; non-x64 runtime spans and full-coverage spans remain proposals**.
Current behavior is documented in `SEMANTICS.md` and `LANGUAGE_AUDIT.md`: compile errors print `compile error:` and exit; fatal runtime errors call `rt_die` and exit; no exceptions exist. `lib/result.lum` provides dynamic `Result`/`Error` values with `ok`, `err`, `is_ok`, `is_err`, `value_or`, and `error_code`; `lib/io.lum` provides `read_text(path)` (`io.not_found`) and `write_text(path, text)` (`io.write_failed`). There is no compiler-level Result syntax, and success uses the integer `0` sentinel for `error` because general `null` is not a user value.

Typecheck diagnostics now include stable codes, for example `type warning [type.return_mismatch]: ...` and `type error [type.argument_mismatch]: ...`. Compile diagnostics also include codes such as `compile error [parse.error]: ...` and `compile error [module.error]: ...`. Runtime fatal diagnostics include codes such as `runtime error [rt.index_range]: ...`; hooked windows-x64 runtime errors and expression-based type/parse/lex diagnostics append `(line L) (col C) (width W)` (all type warnings now emit line:column:width via expression-end spans or declaration/method/field header spans). JSON output adds `"width"` without changing existing keys or values.

## 1. Goals and Constraints

Goals:

- Separate compile-time diagnostics, fatal runtime errors, and recoverable operation failures.
- Give library APIs a consistent way to report failure without changing existing dynamic behavior unexpectedly.
- Keep cross-target behavior deterministic and compatible with GC, direct machine-code backends, and self-hosting.
- Avoid hidden control flow and avoid adding syntax until a design is approved.
- Make error values inspectable (code, message, context) and testable.

Constraints:

- No exception unwinding currently exists in any backend.
- No generics/type aliases exist until the type-system design is approved.
- Existing map/index behavior has target differences and is a compatibility risk.
- The self-host compiler depends on current CLI/error exit behavior; changes must be additive and staged.

## 2. Error Classes

Lumono should explicitly distinguish three classes:

1. **Compile-time errors**: lex/parse/resolve/type/validation failures. They are reported with source location and never exist at runtime. They must not be catchable.
2. **Fatal runtime errors**: violated runtime invariants such as invalid index, division by zero, unknown member, or allocation failure. Current behavior aborts with a message and exit code 1. Keep this behavior for the first error-handling stage; add structured diagnostics and optional context later.
3. **Recoverable failures**: expected failures from library operations, such as missing file, malformed input, failed network call, or a parse error. These should be returned explicitly rather than aborting the process.

This classification prevents `try/catch` from becoming a universal replacement for the existing compiler and runtime error path.

## 3. Recommended Model: Explicit Result Values First

Recommendation: adopt an **explicit `Result`/`Error` model** first. Do not add exceptions in the initial implementation.

### Minimal dynamic shape

Until generics are implemented, a runtime/library result can be an ordinary object with a stable shape (implemented as a standard class later; exact name and namespace require the module design):

```text
Result:
  ok: bool
  value: any
  error: Error or null

Error:
  code: string
  message: string
  context: string or null
```

Example usage (target API, not currently valid syntax until modules/stdlib exist):

```lumono
val r = read_file("data.txt")
if not r.ok {
  print(r.error.code)
  print(r.error.message)
} else {
  print(r.value)
}
```

After generics are available, this becomes:

```lumono
Result<T, Error>
```

No `?` or `!` propagation operator is proposed for the first version. Explicit `if` checks are simple, type-friendly, and easy to lower on every backend.

### Rules

- `ok(value)` constructs a successful result; `err(error)` constructs a failure.
- `r.ok` is the only required discriminant; `r.value` is meaningful only when true, `r.error` only when false.
- `Error.code` is a stable machine-readable identifier (`io.not_found`, `parse.unexpected_token`, etc.).
- `Error.message` is human-readable and localizable later; library code must not depend on message text.
- `Error.context` is optional; source location is separate for compile diagnostics.
- Fatal runtime errors remain fatal (`rt_die` path); they are not converted to `Result` automatically.
- Recoverable functions must not return a sentinel such as an empty string or zero to mean failure. Existing APIs that already use sentinels need an explicit migration plan.

## 4. Exceptions Versus Explicit Errors

| Dimension | Exceptions | Explicit `Result` |
|---|---|---|
| Syntax | `try`/`catch`/`throw` | library return values; no new syntax initially |
| Control flow | non-local unwinding | explicit checks at call sites |
| Backend work | stack unwinding, landing pads, cleanup, tables | ordinary function returns |
| GC interaction | needs careful root/cleanup handling | ordinary values/GC objects |
| Self-host risk | high across three direct codegen paths | medium; checker/libraries only |
| Error contract | easy to miss in signatures | visible in signatures/usages |
| Ergonomics | concise on deep call chains | verbose until propagation helpers or `?` exist |
| Determinism | catch handlers can hide control flow | explicit, predictable |
| Type-system dependency | exception type declarations needed | generic `Result` needs type system; dynamic Result works before generics |

Recommendation:

- **Result-first.** It preserves deterministic native code, works without unwinding machinery, and matches the current explicit/limited language style.
- **Exceptions deferred.** Reconsider only if user evidence shows deep call chains make Result too verbose, and only after a complete runtime/backend unwinding design.
- Do not add both mechanisms in the same initial release. Two error models would increase learning and implementation cost.

Alternative designs:

- **Panic-only** (current behavior plus structured fatal errors): simplest, but library failures cannot be handled.
- **Error codes with a global last-error slot**: small, but not composable and causes concurrency/target-state problems. Not recommended.
- **Typed `Result<T,E>` immediately:** strongest static contract but blocked on generics and the type system; use dynamic Result first, then migrate.

## 5. Relationship to the Type System

- `Result` is standard-library infrastructure, not a new core control-flow construct.
- Dynamic shape first; typed `Result<T,E>` when generics exist.
- The type checker must model `ok`/`value`/`error` relationships. Do not claim exhaustive checking until typed Result and control-flow narrowing exist.
- Do not add `T?`, `try`, `throw`, or `?` propagation before the type/error designs are approved.

## 6. Runtime and Standard Library Policy

Proposed policy:

- **Compile errors**: `compile error: ...` with file/line and error code; never catchable.
- **Fatal runtime errors**: message + exit code 1; resource cleanup is process termination; add stack/context diagnostics in a later stage without changing the fatal contract.
- **Recoverable APIs**: return `Result`; document error codes.
- **Indexing/map access**: preserve current semantics until a migration plan is approved. Do not silently change `m.get`/`m.remove` across targets while introducing Result.
- **File APIs**: existing `read_file`/`write_bytes` have sentinel/low-level behavior; add new Result-returning APIs first (e.g. a future `io.read_text`), or introduce a versioned migration. Do not change old functions in place without tests and release notes.
- **`argv`/allocation errors**: fatal or documented; no ad hoc `Result` wrapper unless a caller can recover.
- **GC/allocation failure**: fatal in the first stage; a recoverable allocation failure would require runtime-wide propagation and is out of scope.

## 7. Diagnostics and Error Codes

Compile-time diagnostics should eventually include:

```text
compile error [type.mismatch] at src/main.lum:10:12:
  argument 1 of add_one expects int, got string
```

Minimum fields:

1. category,
2. stable code,
3. file/line (and column when spans exist),
4. problem,
5. expected/actual or observed value,
6. an action/hint when useful.

Error codes are part of the contract; message wording may improve between releases. JSON diagnostics can be added later without changing the human-readable channel.

## 8. Compatibility and Migration

- Existing programs using valid dynamic behavior must continue to run.
- Add Result-returning APIs as new names first; migrate old sentinel APIs only after examples, docs, and cross-target tests are updated.
- Keep current target-specific errors visible in tests until semantics are unified; do not hide them with a generic Result.
- Preserve `rt_die` exit status for fatal errors.
- Run self-host fixed point and all regression tests after every small change; error handling is expected to touch frontend/runtime code and can threaten the bootstrap.

## 9. Implementation Plan

### P1-A: Error contract and diagnostics

- Define `Error` codes and `Result` shape in documentation.
- Add compile diagnostic codes/spans in the frontend.
- Add tests for message/code stability, without changing runtime behavior.

### P1-B: Dynamic Result library

- Add minimal Result/Error constructors and tests on the full x64 and interpreter paths.
- Add a couple of Result-returning APIs only when stdlib/module design is approved.
- Keep current sentinel APIs unchanged.

### P1-C: Typed Result (after generics)

- Define `Result<T,E>` and `Error` in the type system.
- Add static error-path tests and negative type tests.
- Only then consider `?` propagation or exceptions as a separate feature proposal.

### P2: Propagation syntax / exceptions

Not planned for implementation now. Re-evaluate with measured ergonomics; any proposal must include backend/GC unwinding design, cross-target tests, and Low Learning Cost review.

## 10. Test Plan

- Compile diagnostics: exact error text/code/line; compile errors never catchable.
- Fatal runtime paths: index out of range, division by zero, unknown member; exit code and message.

## 11. Phase-1 Runtime Guard and Span Decision (P0-2 / TD-013)

Status: decision accepted for phased rollout; user list index **read** and **write** guards implemented on AST and CFG IR paths on all three phase-1 backends: `windows-x86` (verified on Windows WOW64), x86-64 ELF (`XH_list_get`/`XH_list_set` user sites) and ARM64 ELF (`AH_list_get`/`AH_list_set` user sites), both ELF targets verified by end-to-end instruction-level ELF emulators (`tests/elf_trap_emu.py`) plus `elf_exe_check.py` static-PIE checks. Low-level helpers themselves remain unguarded. Semantic contract updated in `SEMANTICS.md` §7 and §11 before/with each behavior change.

### Verified starting point

- The three phase-1 list helpers (`XH_list_get` on x86-64 ELF, `YH_list_get` on Windows x86, `AH_list_get` on ARM64 ELF) are unchecked raw loads (`[data_ptr + i*4]` with no comparison against `len` at `[list+0]`). Out-of-bounds list reads previously returned adjacent heap data or caused an OS fault (for example Windows access violation exit code `0xC0000005`), never a deterministic Lumono diagnostic.
- Division/modulo by zero on phase-1 backends previously fell through to raw `idiv` (x86/x86-64 hardware `#DE` fault with non-Lumono exit/signal) or `sdiv` (`AH`/`arm` sdiv by zero yields `0` on ARM64 `sdiv` hardware rather than trapping). User `/` and `%` sites are now guarded as described below; compiler-internal arithmetic and formatter loops remain unguarded.
- Unlike full x64 `rt_die` (which formats packed `rt_err_span` at runtime), phase-1 runtimes do not carry a general runtime int formatter coupled to error paths, and building one per ISA just for trap spans is unnecessary complexity.

### Decision

1. **Compile-time static per-site message + existing write/exit helpers.** Line, column, and width are already compile-time integers in AST `expr_span(e)`. Format the complete fatal message as an ASCII string literal in the compiler string pool (`pool_label`) at codegen time and emit the trap path with the backend's existing write and exit primitives — on Windows x86: `YH_print_str` (which uses `YH_write` -> `GetStdHandle(-11)` + `WriteFile`) followed by `push 1; call IAT_ExitProcess`. No per-ISA runtime number formatting is added.
2. **Canonical text and exit contract shared with full x64 `rt_die`.** Message base is `runtime error [rt.index_range]: index out of range`; suffix `(line L)`, then `(col C)`, then `(width W)` (only when line>0, col>0, width>0/col>0 respectively, matching `runtime.lum` `rt_die`), terminated by a single `\n`; process exit code is `1`. Output stream is stdout on both full x64 (`rt_die` -> `__write_block`) and phase-1 Windows x86 (`YH_print_str` -> `YH_write`). `lumono_diag.py` `RUNTIME_RE` therefore parses phase-1 trap lines into `kind: "runtime"`, `code: "rt.index_range"`, and matching `line`/`column`/`width` fields without wrapper changes.
3. **Guard at user list-read emission sites, not inside `YH_list_get` itself (first slice).** `YH_list_get` is also called for compiler-internal closure environment slots and map internals whose callers already maintain valid indices. Leaving the low-level helper unchanged avoids perturbing those invariants. Instead, inline bounds checks are emitted at both user list-read paths so IR-vs-AST selection never bypasses the guard:
   - AST path (`y_gen_expr`, `k == "index"` list branch): index moved from `eax` to `ecx` (`89 C1`), list length loaded from `[list]` into `edx` (`8B 10`), `test ecx, ecx` (`85 C9`) + `JS` traps negative indices, `cmp ecx, edx` (`39 D1`) + `JB` branches to normal execution only when `i < len` unsigned; otherwise the trap block runs. After `l_ok`, `eax` is restored from `ecx` (`89 C8`) so existing argument-push/`YH_list_get` codegen is unchanged.
   - CFG IR path (`y_ir_emit_inst`, `op == "list_get"`): after popping index and list and pushing `[list][index]` on the machine stack, index is moved to `ecx` and length loaded into `edx` via the same check emitter, leaving the cdecl argument stack `[list][index]` untouched for `YH_list_get`. IR `list_get` instructions carry no span metadata today, so IR trap messages omit `(line ...)` (a future IR span-field addition can fill them without changing the trap ABI).
   - List index **write** guards (second slice): AST `y_gen_stmt` list assignment branch checks `t[1]` (list) and `t[2]` (index) temp slots before `y_gen_expr(e[2])` and calls the same helper with `y_index_range_msg(expr_span(e))` — using the assignment node span `xs[i] = v` exactly like full x64 `emit_rt_loc(e)` at `Frt_index_set`. IR `y_ir_emit_inst` `list_set` pushes `[list][index][value]` first, then checks `index` (`ecx` from `pop`) against `[list]` length via `edx` (`89 D0` list ptr into `eax`, `8B 10` len into `edx`), leaving the 12-byte cdecl argument block untouched for `YH_list_set` (`add esp, 12`). Note one fatal-path side-effect ordering difference: an out-of-bounds `windows-x86` AST list write traps before evaluating RHS `e[2]`, whereas full x64 evaluates `v` before `rt_index_set` traps; this occurs only on non-portable fatal paths and is acceptable.
4. **Negative index policy on all phase-1 user list reads/writes: trap, do not wrap.** Full x64 wraps `i < 0` to `n + i` in `rt_index`; phase-1 previously had no negative-index feature (it raw-loaded/raw-stored relative to the data array). Guarding negative indices as `rt.index_range` on all three phase-1 backends turns silent memory corruption into a deterministic error and is explicitly marked non-portable relative to full x64 negative indexing. The message builder is now backend-neutral `index_range_msg(sp)` (renamed from `y_index_range_msg`, same format as `rt_die`).

### x86-64 ELF and ARM64 ELF user list guard slices

- **x86-64 ELF** (`x_emit_list_oob_regs(msg)`): expects list pointer in `rdi` and index in `rsi`. Emits `mov rax, [rdi]` (`48 8B 07`, length), `test rsi, rsi` (`48 85 F6`) + `JS l_oob` (signed negative check), `cmp rsi, rax` (`48 39 C6`) + `JB l_ok` (unsigned `i < len` skips trap). Trap block at `l_oob`: `lea rdi, [rip+msg]` (`48 8D 3D rel32`, label from `pool_label(msg)`), `call XH_print_str` (fd 1 via `XH_write`), `mov edi, 1`, `mov eax, abi_syscall("exit")`, `syscall` (`0F 05`), `ud2`. On `l_ok`, `rdi`, `rsi`, and `rdx` (list-set value) are unchanged; only caller-saved `rax` is clobbered. Inserted before `XH_list_get`/`XH_list_set` in `x_gen_expr` user index read, `x_gen_expr` assign-to-index list branch (AST write span `expr_span(e)`), and `x_ir_emit_inst` `list_get`/`list_set` (unspanned `[0, 0, 0]` message). Internal `XH_list_get`/`XH_list_set` callers in closure env/captures, class fixed member slots, `for-in` loops, and map helpers are not guarded; `XH_list_get`/`XH_list_set` bodies are byte-identical to before.
- **ARM64 ELF** (`arm_emit_list_oob_regs(msg)`): expects list pointer in `x0` and index in `x1`. Emits `a_ldr(3, 0, 0)` (`ldr x3, [x0]`, length), `a_subs_imm(31, 1, 0)` (`cmp x1, #0`) + `a_bcond(11, l_oob)` (`B.LT`, `cond = 11` since condition code 10 is `GE`), then `a_subs_reg(31, 1, 3)` (`cmp x1, x3`) + `a_bcond(3, l_ok)` (`B.CC`/`B.LO`, unsigned `i < len` skips trap). Trap block at `l_oob`: `a_adr(0, pool_label(msg))`, `a_bl("AH_print_str")` (fd 1 via `svc #0`, write syscall 64), `a_mov_imm(0, 1)`, `a_mov_imm(8, abi_syscall("exit"))` (93), `svc #0` (`0xD4000001`), `brk #0`. On `l_ok`, `x0`, `x1`, `x2` are unchanged (`x3` scratch is not an input register to `AH_list_get`/`AH_list_set`). Inserted before `AH_list_get`/`AH_list_set` in `arm_gen_expr` user index read and list index assign, and `arm_ir_emit_inst` `list_get`/`list_set` (unspanned message). Low-level `AH_list_get`/`AH_list_set` bodies are byte-identical (verified by exact 5/6-instruction word patterns in tests), and closure/map/class/`for-in` callers are unaffected.
- **AST write trap side-effect order**: on x86-64 ELF and ARM64 ELF AST writes the check sits immediately before `XH_list_set`/`AH_list_set` after list, index, and RHS `v` are evaluated into registers, so RHS side effects run before the trap on fatal paths (matching full x64 evaluation order). On `windows-x86` AST writes the earlier slice checks before RHS `e[2]` evaluation; this fatal-path-only difference is non-portable.
- **IR span metadata (list and `bin` `/`/`%` traps implemented)**: CFG IR `list_get`/`list_set` instructions carry an optional trailing span field: `["list_get", [line, col, width]]` and `["list_set", [line, col, width]]` (`cfg_lower_expr` passes `expr_span(e)` of the `index` node for `list_get` and of the `assign` node for `list_set`). Reader `ir_span_field(inst)` validates `len(inst) >= 2`, list `__typeof == 3` of length 3 with three integer (`__typeof == 1`) elements and `sp[0] > 0`, returning `[0, 0, 0]` for legacy 1-element instructions or malformed/zero spans (unspanned fallback). All six phase-1 IR sites (`x_ir_emit_inst`, `y_ir_emit_inst`, `arm_ir_emit_inst` `list_get`/`list_set`) pass `index_range_msg(ir_span_field(inst))`, so IR list traps emit the same `line:col:width` text as AST. `cfg_opt` and other CFG passes push existing instruction objects unchanged, so the trailing span travels with its instruction through constant folding, peephole, jump cleanup and unreachable-block elimination. `cfg_inst_text` returns only `list_get`/`list_set` for these ops, keeping `--emit-ir` text dumps byte-identical in format and old IR dumps valid. IR `bin` `/` and `%` instructions carry an optional trailing span at `inst[2]` validated by `ir_bin_span` (legacy span-less dumps fall back to `[0, 0, 0]`), so IR division-by-zero traps emit the same `line:col:width` text as AST paths; `cfg_inst_text` ignores the trailing field, keeping `--emit-ir` dumps unchanged.

### Phase-1 division/modulo-by-zero guard contract

- Message builder `div_zero_msg(sp)` produces `runtime error [rt.div_zero]: division by zero` plus `(line L) (col C) (width W)` when `sp` is nonzero (`expr_span(e)` of the AST `bin` node) and newline; zero span `[0, 0, 0]` yields canonical unspanned text. Strings are registered per site via `pool_label(msg)` (pooled/deduplicated ASCII, no per-ISA integer formatter).
- Guard emitters check the divisor register after both left and right operands are evaluated, preserving operand evaluation order and non-zero results:
  - `y_emit_div_zero(msg)` (`windows-x86`): divisor in `eax`, dividend in `ecx`; `test eax, eax` (`85 C0`) + `JNZ l_ok` (`0F 85`) skips trap on nonzero; pass path preserves `eax`/`ecx`. Trap path `mov eax, abs32(msg)` + `push eax` + `call YH_print_str` + `add esp, 4` + `push 1` + `call [IAT_ExitProcess]`.
  - `x_emit_div_zero(msg)` (x86-64 ELF): divisor in `rax`, dividend in `rcx`; `test rax, rax` (`48 85 C0`) + `JNZ l_ok` skips trap; pass path preserves `rax`/`rcx`. Trap path `lea rdi, [rip+msg]` + `call XH_print_str` + `mov edi, 1` + `mov eax, abi_syscall("exit")` + `syscall` + `ud2`.
  - `arm_emit_div_zero(msg)` (ARM64 ELF): divisor in `x0`, dividend in `x1`; `cmp x0, #0` (`a_subs_imm(31, 0, 0)`) + `B.NE l_ok` (`a_bcond(1, l_ok)`, `cond = 1` is NE) skips trap; pass path preserves `x0`/`x1`. Trap path `a_adr(0, msg)` + `AH_print_str` + `mov x0, #1` + `mov x8, #exit(93)` + `svc #0` + `brk #0`.
- Guarded sites (user paths only): `y_gen_expr` `bin` non-string-concat branch and `y_ir_emit_inst` `bin` `/`/`%` branch (`windows-x86`); `x_gen_expr` `bin` and `x_ir_emit_inst` `bin` `/`/`%` (`linux-x64`/`android-x64`); `arm_gen_expr` `bin` and `arm_ir_emit_inst` `bin` `/`/`%` (`linux-arm64`/`android-arm64`, where AST and IR both call `a_bin_op` after setting `x1`=dividend, `x0`=divisor). The shared `y_bin_op`/`x_bin_op`/`a_bin_op` bodies and internal `a_sdiv`/`idiv` helper loops (int formatters, ELF helpers) are untouched, so internal callers cannot hit these guards.
- `INT_MIN / -1` overflow contract (matches full x64 zero-only check policy): no overflow guard is added. On x86-64 (`linux-x64` and full x64 `windows-x64`) `idiv` `#DE` on `INT64_MIN / -1` still traps at hardware/OS level (`SIGFPE` on Linux, `0xC0000095` on Windows); on `windows-x86` 32-bit `idiv` traps on `INT32_MIN / -1` (`0xC0000095`) while 64-bit targets compute `2147483648`; on ARM64 `sdiv`+`msub` wraps `INT64_MIN / -1` to `INT64_MIN` and `%` to `0` per ARM64 architecture. This is documented as non-portable in `SEMANTICS.md` §3/§11.
- Verification: `tests/run_tests.py` inline AST (`break`-in-loop non-IR sources, including function-body `a / b` and `a % b` after a successful nonzero call) and CFG IR cases on `windows-x86` (native WOW64 run) and `linux-x64`/`linux-arm64` (`tests/elf_trap_emu.py` end-to-end execution, `lumono_diag.parse_lines` + `attach_context` caret count, `elf_exe_check.py` static-PIE check), plus `blockscope`/`cross_target`/`opt_fold` `/`/`%` regressions.

### Native runtime JSON diagnostics (full x64)

- Compiling `windows-x64` with `--diagnostics=json` bakes `rt_diag_json=1` into generated startup (runtime global, after runtime initializers); default compiles leave it 0 and keep byte-identical text output. `rt_die` checks this flag and emits one JSON object followed by newline, then exits 1: `{"exit_code":1,"diagnostics":[{"kind":"runtime","severity":"error","code":"rt....","message":"...","line":L,"column":C,"width":W}],"output":[]}`. `rt.die` text/codes/spans are parsed from the existing canonical message (`runtime error [code]: detail` starts after the `]: ` delimiter); absent spans use JSON `null`.
- Runtime messages contain only compiler/runtime-generated text and identifier tokens (no user string literals), so the slice performs no extra JSON string escaping. Phase-1 backends and the interpreter are unaffected; `lumono_diag.py` wrapper behavior is unchanged. Tests cover index range, div-zero, unknown field/member assignment, and key-missing JSON payloads plus default text parity.

### Which target behaviors change (and what does not)

- Changed on all three phase-1 backends' user list index **reads** (`xs[i]`) and **writes** (`xs[i] = v`): `i < 0` or `i >= len(xs)` now writes the canonical `runtime error [rt.index_range]` line to stdout and exits with status 1 (previously raw out-of-bounds load/store: silent memory corruption/garbage value, adjacent heap data reads, or OS crash/fault with non-Lumono exit code). Bounds errors reuse `rt.index_range` on both read and write, matching `rt_index_set` in `runtime.lum` (`rt.index_assign` is reserved for non-list index target on full x64).
- In-bounds list reads and writes produce identical values and side effects; `SEMANTICS.md` portable list contract is unchanged and explicitly states the `0 <= i < len(xs)` precondition.
- Unchanged: internal `YH_list_*`/`XH_list_*`/`AH_list_*` callers (map helpers, closure capture/env slots, class fixed member field loads/stores, compiler-controlled `for-in` loop element loads, closure call dispatch — these call `YH_list_*`/`XH_list_*`/`AH_list_*` directly and are NOT guarded by the user-index branches), low-level helper bodies themselves, phase-1 compiler-internal and formatter division/modulo paths, and all full x64 compiler/runtime semantics. User `/` and `%` by-zero behavior on phase-1 changes from raw hardware fault (`idiv` `#DE`) or silent ARM64 `sdiv` zero result to canonical `rt.div_zero` + exit 1 (`SEMANTICS.md` §3/§11). Phase-1 binaries grow slightly by one small check block plus a pooled string per distinct trap site/span.

### Follow-up rollout (remaining unimplemented parts)

1. (Done) `YH_list_set` user-source bounds guard on `windows-x86` AST and IR paths (code `rt.index_range` for bounds, negative indices trap, AST assignment span). Direct internal `YH_list_set` calls in map/set/closure/env code remain intentionally unguarded and were verified by full x86 closure/class/map regressions.
2. (Done) `XH_list_get`/`XH_list_set` and `AH_list_get`/`AH_list_set` user-site checks (plus IR `list_get`/`list_set` emission on x86-64 ELF/ARM64 ELF) using static pooled strings, `XH_print_str`/`AH_print_str` (fd 1) and `abi_syscall("exit")` (code 1) — verified end-to-end with `tests/elf_trap_emu.py` instruction-level execution (stdout text, spans via `lumono_diag.parse_lines`, exit status 1), `tests/arm64_elf.py` `Emu` base, and `tests/elf_exe_check.py` static-PIE structure checks.
3. (Done) IR `list_get`/`list_set` span metadata (optional trailing `[line, col, width]` field validated by `ir_span_field` with legacy unspanned fallback, compatible with `cfg_opt` and all three IR backends, unchanged `--emit-ir` dump format) so IR list traps emit the same `line:col:width` text as AST. (Done) IR `bin` `/`/`%` optional span metadata (`cfg_lower_expr` passes `expr_span(e)` as `inst[2]`, validated by `ir_bin_span` with legacy unspanned fallback; all three IR backends use it in `div_zero_msg`) so IR division-by-zero traps emit the same `line:col:width` text as AST.
4. (Done) Phase-1 division/modulo-by-zero guard (`rt.div_zero`) on user AST and CFG IR `/`/`%` sites across all three phase-1 backends using static pooled messages and existing write/exit helpers; `INT_MIN / -1` overflow explicitly left unguarded and documented as non-portable in `SEMANTICS.md` §3/§11 and above.

- Dynamic Result: success/failure, `ok`/`error` fields, stable error codes, no sentinel leakage.
- Typed Result: generic arguments, missing `ok` branch checks, invalid error type.
- Cross-target: the same Result/Error APIs on full x64, interpreter, and supported phase-1 targets; explicitly record unsupported targets.
- Compatibility: existing map/index/file tests still produce their current outputs until migration.
- Self-host and examples/templates checks after each stage.

This document is a design proposal. It does not authorize exception syntax, a `Result` implementation, or changes to existing error behavior without approval.
