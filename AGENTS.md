# AGENTS.md — Lumono (agent context)

Read this file before exploring the whole repository. It is the shortest path to
safe edits. Human overview: `README.md`; current language surface: `LANGUAGE_SPEC.md`.
`LUMONO_SPEC.md` is an older draft.

## Goals (short)

Lumono is a small Python-like language with:
- low learning cost for humans and agents,
- self-hosted compiler with a Windows x64 PE backend,
- Windows x86 PE32 backend (phase-1 subset: 32-bit integers, strings/print,
  lists, maps, closures, classes, and `gc()`; no nested containers, top-level
  variables, or string comparison),
- native AArch64 and x86-64 backends targeting Android/Linux ELF64 `.so` via
  JNI/plain exports (same phase-1 language subset as Windows x86, plus `--exe`
  on Linux targets),
- consistent semantics between interpreter and compiler where both support a feature.

Simplicity means cheap to learn/use/modify, not few features or novelty.

## Low Learning Cost gate (mandatory)

- Read `LEARNING_COST.md` and `spec/features.json` before adding or changing a
  language feature.
- First reuse existing syntax, inference, library, or compiler mechanisms. Do not
  add keywords, sugar, special precedence rules, or implicit behavior unless the
  benefit clearly exceeds learning/implementation/maintenance/token cost.
- Every new feature needs a concise runnable example, a machine-readable record
  in `spec/features.json`, tests (including an error path when relevant), and a
  human-doc update. If the benefit is insufficient, record a defer/reject
  decision instead of implementing it.
- Keep diagnostics actionable: location, problem, expected/actual, and next
  step. Do not replace specific errors with vague syntax errors.
- Progressive learning is required: basic programs must not need advanced
  features (closures, classes, explicit type annotations).
- Every feature delivery must include `basic.lum`, `practical.lum`,
  `complex.lum`, and `error.fail.lum` + expected error under `examples/features/`;
  all runnable examples must compile and be tested (`python tests\run_examples.py`).
- Reusable code must ship a real copyable template (not comment-only):
  language feature package under `templates/language-feature/`, compiler module
  contract/test under `templates/compiler-module/`, or single-file library under
  `templates/stdlib-module/`.
- Compiler module changes (Lexer/Parser/AST/Type Checker/IR/Optimizer/Codegen/
  Runtime) must document responsibility, inputs/outputs, interfaces, a minimal
  real example, and a test sample.
- Sync only the affected docs among `LANGUAGE_SPEC.md`, `GRAMMAR.md`,
  `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `AI_GUIDE.md`; do not
  rewrite unrelated docs for appearance.
- Do not invent extra import syntax. The current compiler accepts relative
  namespace `import "./path.lum" as alias`, named
  `import { name } from "./path.lum"`, package-qualified imports resolved by
  `--package name=path` or native `--registry <dir>`, and top-level `export`.
  Use the verified module package template when multi-file delivery is
  appropriate. For further module-design changes, propose options first.

## Documentation language and token-efficiency policy

- Official technical documentation is written in concise, technically precise
  English. Code blocks, identifiers, command lines, API names, and literal
  diagnostic strings are not translated.
- `AI_GUIDE.md` is the central index. Read only the documents relevant to the
  current task; reference authoritative sections instead of copying content.
- Keep section headings stable and document structure modular for targeted
  retrieval. Preserve complete examples only where needed for understanding or
  verification.
- Update only documents affected by the change. Do not duplicate information
  across files; report ambiguous terms or conflicting definitions for review.
- Run `python tests\check_docs_language.py` after documentation edits.

## Commands

```bat
:: Legacy (KEEP WORKING): compile with default runtime -> Windows x64 exe
lumoc.exe program.lum program.exe
lumoc.exe program.lum program.exe runtime.lum

:: Unified target CLI
lumoc.exe --targets
lumoc.exe --target-info android-arm64
lumoc.exe --opt-report tests/opt_fold.lum
lumoc.exe --emit-ir tests/ir_cfg.lum
lumoc.exe program.lum --target windows-x64 -o program.exe
lumoc.exe program.lum --target windows-x86 -o program.exe
lumoc.exe program.lum -o libdemo.so --target android-arm64 --shared --jni com.example.lumono.NativeLib
lumoc.exe program.lum -o libdemo.so --target android-x64 --shared --jni com.example.lumono.NativeLib
lumoc.exe program.lum -o libdemo.so --target linux-x64 --shared
lumoc.exe program.lum -o libdemo.so --target linux-arm64 --shared
lumoc.exe program.lum -o program.out --target linux-x64 --exe
lumoc.exe program.lum -o program.out --target linux-arm64 --exe

:: Self-host fixed point (must stay byte-identical)
lumoc.exe lumoc.lum new.exe runtime.lum

:: Regress suite (compiled x64 + self-hosted interpreter + ARM64 ELF/emulation)
python tests\run_tests.py

:: Examples and reusable templates (all runnable templates must pass)
python tests\run_examples.py
python templates\check_templates.py

:: ARM64 ELF validation + instruction-level emulation
python tests\arm64_elf.py path\to\lib.so

:: Interpreter shortcuts
lumono.cmd program.lum
lumono_self.exe program.lum
```

## Files

| file | role |
|---|---|
| `lumoc.lum` | self-hosted compiler: lexer/parser/rename/block-scope prep, module loader, x64/x86/AArch64/x86-64 backends, PE and ELF64 writers, CLI |
| `runtime.lum` | platform-independent-ish x64 runtime (strings/lists/maps/classes/closures, GC), compiled into x64 outputs only |
| `lumono_self.lum` | self-hosted interpreter (closures/classes/maps, block scopes, fail-fast errors; no `import`, `interface`, or generic `<T>` syntax) |
| `lumono_interp.py` | Python bootstrap host (old subset; runs `lumono_self.lum`) |
| `lumoc.exe` | built compiler; rebuild after any `lumoc.lum`/`runtime.lum` change |
| `tests/` | `run_tests.py`, feature `.lum/.out`, `.err` diagnostics, `arm64_elf.py` |
| `android/` | Kotlin sample + Gradle files calling JNI export `compute`; see `android/README.md` |
| `examples/` | Runnable feature packages (basic/practical/complex/error + expected output/error); see `examples/README.md` |
| `templates/` | Copyable language-feature, compiler-module, and single-file library templates; see `templates/README.md` |
| `spec/features.json` | Machine-readable feature inventory, examples, costs and deferred decisions |
| `LANGUAGE_SPEC.md`, `GRAMMAR.md`, `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `AI_GUIDE.md` | Current implementation docs; sync only affected files |

## Architecture (current)

- **Shared frontend** in `lumoc.lum`: `lex` → `parse_program` → `rename_program`
  (block-scope variable mangling) → `frontend_parse`. All targets use it.
- **Target registry / unified driver**: `target_specs()` records
  `name/os/arch/abi/format/outputs/backend`; `target_lookup`, `print_targets`,
  `print_target_info` (`--target-info` JSON) and `target_compile` centralize
  validation and dispatch; `main` has no target-specific if-chain.
- **Shared expression IR + optimizer**: `ir_const_kind` / `ir_fold_bin` /
  `ir_opt_expr` / `ir_opt_stmts` / `ir_opt_program` fold integer/bool constants
  in `frontend_parse` for every target; `--opt-report` reports fold count.
  ISA backends still consume AST directly; backend migration to IR is pending.
- **Minimal CFG-style linear IR**: `cfg_lower_expr` / `cfg_lower_stmt` /
  `cfg_lower_stmts` emit stack IR (`const/load/store/bin/un/dup/drop/call/
  print/jz/jmp/label/ret`, string `str/concat/intstr/strlen`, list
  `list/list_len/list_get/list_set/list_push`, map `map/map_len/map_get/map_set/
  map_has/map_remove/map_keys`) for
  int/bool/string/list/map, locals, assignment, if, while, numeric for, calls/returns;
  print carries per-arg type tags; `cfg_opt` removes no-op `const|load; drop`
  pairs, performs local constant propagation and IR constant folding, folds
  constant branches (`const c; jz`), removes integer identity operations,
  rewrites `store x; load x` to `dup; store x`, and eliminates unreachable
  basic blocks, fall-through jumps and unreferenced labels; all three IR
  backends call it. `--emit-ir` prints it.
  Unsupported constructs (class/closure/
  forin/break/continue/&&/||) report an IR error.
- **CFG IR backend consumers**: Windows x86 (`y_ir_gen_fn`/`y_ir_emit_inst`)
  compiles the IR subset directly to PE32; x86-64 ELF/shared
  (`x_ir_gen_fn`/`x_ir_emit_inst`) compiles it to ELF64 with SysV ABI; ARM64
  ELF/shared (`arm_ir_gen_fn`/`arm_ir_emit_inst`) uses AAPCS64. Legacy AST
  fallback remains for other programs; `cross_target.lum` and `ir_cfg.lum`
  run via `PE32, IR` and `ELF64, IR`.
- **ABI / platform adapter**: `abi_syscall("read"/"write"/"mmap"/"munmap"/"exit")`
  resolves Linux/Android syscall numbers from `g_abi` via table-driven
  `abi_specs()` (`sysv-amd64`/`aapcs64`), set by `target_compile`; x86-64 and
  ARM64 helpers no longer hardcode them. `format_specs()`/`format_lookup`
  describe ELF/PE formats.
- **Object write adapter**: `format_write_elf` / `format_write_pe64` /
  `format_write_pe32` centralize object build + write; ELF/PE layout remains
  backend-owned until the full format adapter migration.
- **Windows x64 backend**: existing `gen_expr`/`gen_stmt`/`gen_fn`, `emit_runtime`,
  `lay_data`, `build_pe`; full language; self-host fixed point.
- **AArch64 backend**: `arm_*` functions, up to 8 params (JNI 6), llvm-free PIC
  code, strings/print/list/map/class/closure/GC; `--exe` compiles `main`,
  shared targets skip it.
- **x86-64 ELF backend**: `x_*` functions, SysV ABI (6 reg args), JNI max 4 int
  params, same extended language subset as ARM64; android-x64/linux-x64.
- **Target file formats (currently backend-owned)**: `build_pe` (x64) and
  `build_elf` (ELF64 ET_DYN
  shared object, 16KB aligned PT_LOAD, PT_PHDR/PT_DYNAMIC/PT_GNU_STACK, SysV
  DT_HASH, dynsym/dynstr with `Java_<pkg>_<Class>_<fn>` JNI exports; machine
  param 183/62; minimal section headers incl `.dynamic`/`.shstrtab` needed by
  Android 16 bionic).
- **x86-32 backend**: `y_*` functions + `build_pe32` PE32 executable
  with kernel32 imports (GetStdHandle/WriteFile/ExitProcess), cdecl, 32-bit
  integers, strings/list/map/class/closure/GC, `print`, main return as exit
  code; Windows only, no shared output.
- **Strings + print (ARM64/x86-64 ELF, Windows x86)**: static string pool,
  string literals/local vars/params/returns, print(int/string) via raw write
  syscall or WriteFile, space-separated args + newline. Shared frontend
  `infer_string_types` (flow-insensitive string propagation, max 16 rounds)
  feeds backend print/type decisions; `validate_string_program` enforces
  string/int type checks on new backends. String `+` concatenation allocates
  via mmap (ELF) or VirtualAlloc (Windows x86), managed by the GC heap below.
- **GC foundation (all three new backends)**: heap object header
  next/size/kind/mark (16 bytes x86-32, 32 bytes 64-bit), per-object page
  allocation (x86-64 ELF now bump-allocates 16-byte-aligned objects from 1MB
  slabs, falling back to mmap for >1MB), threshold-triggered conservative mark-sweep scanning stack
  roots, munmap/VirtualFree; all three phase-1 backends (x86-64 ELF, ARM64 ELF,
  and Windows x86 PE32) keep freed blocks on a GC free list and reuse them
  before fresh allocation; `gc()` intrinsic returns freed
  object count.
  ELF now has RW PT_LOAD at vaddr 0x10000; PE32 section is RWX. Only dynamic
  strings/lists/maps/closures exist as heap objects; all three backends
  iteratively mark object payload graphs (verified by gc_list_stress,
  gc_map_stress, gc_closure_stress); class payloads still to come.
- **Lists (x86-64, ARM64, Windows x86)**: list object `[len, cap, data_ptr]`
  plus data object; literals, len, index get/set, push, for-in; element types
  int/string only (no nested list/map/class). Shared `infer_list_info` /
  `expr_is_list` + strict validation. All three GCs recursively mark payloads.
- **Maps (x86-64, ARM64, Windows x86)**: ARM64/Windows x86 use list payload
  `[k0,v0,k1,v1,...]`; x86-64 phase-1 uses `[buckets,keys,vals]` with a lazy
  64-bucket hash index at 8+ keys; string keys, uniform int/string values; literals, len,
  index get/set, has/get/remove/keys, for-in over keys; missing get returns 0
  (phase 1); no nested map/list values. Shared `infer_map_info` +
  `expr_is_map` + strict validation. The full x64 runtime also uses a lazy
  64-bucket hash index at 8+ keys while preserving insertion order.
- **Closures (x86-64, ARM64, Windows x86, phase 1)**: `new_lift_program`
  lifts nested `fn` statements to top-level `__cN` and replaces them with a
  `closure` AST node. Closure object = list `[func_id, captured_env]`;
  capture is a snapshot of all visible outer locals/params at creation time.
  Lifted functions get a hidden `__env__` parameter (extra last argument) and
  read/write captures through list get/set. Indirect calls dispatch on
  closure id at the call site by matching parameter count. Self recursion is
  bound by writing the closure back into its own env. Bound methods/classes and
  shared outer-cell write-back are not supported yet (bound methods are provided
  by the separate class layer below).
- **Classes (x86-64, ARM64, Windows x86, phase 1)**: shared class metadata
  (`cls_collect`) flattens fields across inheritance and lifts methods to
  `__mN` functions with a `["self"]` capture env. Instances are lists of field
  values. Supports `Class(args)`/`init`, inherited fields/methods,
  `super.init`/`super.method`, field read/write, method calls and bound method
  values via closure `[method_id, [self]]`. Field type annotations are captured
  by the parser; class metadata infers flattened field types, method return
  types and bound-method return types, so string fields/method returns work in
  `+` and `print`. `str()` (int-to-string helper XH/AH/YH_int_to_str) is
  implemented across all three backends, and full tests/class.lum passes.
- **Runtime GC**: full x64 runtime self-host fixed point verified with the
  normal GC runtime at 1,472,000 bytes; `lumoc.exe lumoc.lum new.exe runtime.lum`
  produced a byte-identical compiler. Added a startup guard in
  `rt_gc_run`: return early while `rt_gc_heads` is still NIL, so very low
  thresholds no longer crash during runtime global init.
- **Linux exe**: `linux-x64 --exe` / `linux-arm64 --exe` static PIE (ET_DYN,
  no PT_INTERP), entry calls main then exit syscall; verified on Android
  emulator kernels.
- **Platform runtime**: x64 uses `runtime.lum`. Windows x86, x86-64 ELF, and
  ARM64 ELF emit their own helpers for strings, lists, maps, closures, classes,
  and GC; they do not compile `runtime.lum`.

## Language semantics you must not break

- Integers `/` and `%` truncate toward zero; bool separate (false/true); for
  `a..b` is exclusive upper bound; strings byte-indexed in compiler chain.
- Block scopes: `if`/`while`/`for`/`for-in` body locals are fresh per execution/
  iteration; `val`/`const` immutable; `for` counter hidden (modifying loop var
  does not change iteration); end/len expressions evaluated once.
- Compiler chain: compile-time fail-fast errors with a diagnostic code and
  `(line N)`; parse errors also carry `(col N)` / `(width N)`. Interpreter and
  Python host: fail-fast runtime errors, val/const enforced at runtime.
- Closures/classes/maps: implemented in the Windows x64 compiler, Windows x86,
  x86-64 ELF, ARM64 ELF, and the self-hosted interpreter. The Python bootstrap
  host remains an old subset and does not run current `tests/basic.lum`.
  The self-hosted interpreter does not load `import` modules, `interface`, or
  generic `<T>` declarations.
- Legacy CLI positional form must stay compatible with self-host builds.
- `lumoc.lum` itself must stay compilable by the previous compiler; after changes
  rebuild and verify byte-identical fixed point.

## Verification status / honesty rules

- Verified here: Windows x64 tests + interpreter dual-chain, ELF structure checks
  and AArch64 instruction-level emulation (JNI and plain ABI); **x86-64 ELF/JNI
  verified on a real Android 16 x86_64 emulator (WHPX) via a minimal APK showing
  `Lumono compute(10) = 183`**; Android ARM64 TCG emulator not usable
  (system_server instability); Linux hosts not run. Kotlin Gradle APK **build
  verified** (Gradle 8.9 wrapper, AGP 8.7.3, Kotlin 2.2.10, compileSdk 36) and
  installed/run on the x86_64 emulator with logcat
  `LumonoDemo: Lumono compute(10) = 183`; Kotlin APK ARM64 runtime remains
  unverified (ARM64 JNI `.so` verified on physical phone via Java Activity APK).
- Also verified: `windows-x86` PE32 executable compiles and runs on this Windows
  x64 host via WOW64 (`cross_target` prints 183, exit 0).
- Also verified: strings/print on Windows x86 (`hi 123 hello`); Linux static PIE
  on x86_64 Android 16 and ARM64 Android 9 emulators (`183`, `hi 123 hello`).
- Also verified: string params/returns (`hello lumono` / `hello world`) on
  Windows x64/x86 and both Linux static PIE targets (x86_64/ARM64 emulators).
- Also verified: string concat (`hello lumono` / `ab 42`) on Windows x86 and
  both Linux static PIE targets; type errors rejected with line numbers.
- Also verified: GC stress (800 dynamic concats, `gc()` freed 34 objects,
  subsequent concat still works) on Windows x86 and both Linux static PIE
  targets (x86_64/ARM64 emulators).
- Also verified: list test output `4 1 20 4 28` / `3 a c` on Windows x86 and
  physical ARM64 phone (Android 17); physical phone JNI APK logcat
  `LumonoDemo: Lumono compute(10) = 183` with native loader ok.
- Also verified: gc_list_stress (`3 hello world !` / `86` / `3 !`) on Windows
  x86, x86-64 emulator and ARM64 emulator: live list survives GC.
- Also verified: closure test (`1 2 3` / `15 17 105` / `1 2 3` / `120` / `6`)
  on Windows x86, x86-64 emulator and physical ARM64 phone; gc_closure_stress
  (`1 2 3` / `220` / `4`) on Windows x86, x86-64 emulator and physical ARM64
  phone.
- Also verified: class_basic (`1 2 3` / `1 2 3 6` / `3` / `10 2 15` / `3`) on
  Windows x86, x86-64 emulator and physical ARM64 phone.
- Also verified: class_strings (`hi hi!` / `yo yo!?` / `hi!` / `changed!`) on
  Windows x86, x86-64 emulator and physical ARM64 phone.
- Also verified: full tests/class.lum (`Generic makes a sound 2 2` /
  `Rex says woof Rex 2` / `Rex says woof` / `Max says woof` / `5 n4`) on
  Windows x86, x86-64 emulator and physical ARM64 phone.
- Always run `python tests\run_tests.py` after compiler/runtime/interpreter edits.
- Update `README.md`/`LUMONO_SPEC.md` only for implemented+verified behavior;
  mark pending items explicitly.

## Agent-first rules for new features

1. One recommended spelling per concept; reuse existing mechanisms first.
2. Predictable, consistent semantics across interpreter and compiler; avoid
   implicit behavior/sugar unless it clearly lowers total task tokens.
3. Keep diagnostics precise and short (line numbers, user names; no mangled
   `$f/$b` names in messages — use `demangle`).
4. Document each new feature with a minimal example + machine-readable fact
   (`lumoc.exe --targets` reflects target support).
5. Do not copy whole backends: share frontend/AST/semantic helpers; add target
   backends behind small `arm_*`/`a_*` style interfaces and separate format writers.
