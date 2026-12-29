# Lumono Architecture

This document describes the current compiler layering and the extension points used by the cross-platform refactor. The migration is incremental: existing AST backends remain available as fallbacks.

## Layers

### 1. Frontend

`lumoc.lum` contains one shared frontend:

- `lex` / `parse_program`: source -> AST
- `rename_program`: block-scope variable renaming
- `infer_string_types`: shared flow-insensitive string/list/map/class type inference
- `validate_string_program`: strict string/int/list/map validation for non-class programs
- class metadata collection and closure/class lifting passes used by backends

All targets use this frontend. Target-specific code must not add a separate parser or type system.

Module loading sits immediately before the shared frontend pipeline:

- `load_program` parses the entry file and reachable `import` files, detects cycles, builds export tables, resolves namespace and named imports, and returns a combined AST.
- `load_program_full` combines the runtime AST with the module graph for the Windows x64 full backend.
- The loader is shared by the target entry paths. It supports top-level `export`, namespace `import "./path.lum" as alias`, named `import { name } from "./path.lum"`, and package-qualified imports resolved by `--package name=path` or native `--registry <dir>` (direct `<pkg>/lumono.toml` or highest local `<pkg>/<version>/` subdirectory). Separate compilation is not implemented.

### 2. Target-independent IR and optimizer

- **Expression IR optimizer**: `ir_const_kind`, `ir_const_val`, `ir_fold_bin`, `ir_opt_expr`, `ir_opt_stmts`, and `ir_opt_program` run in `frontend_parse` and fold integer/bool constants.
- **CFG-style linear stack IR**: `cfg_lower_expr`, `cfg_lower_stmt`, `cfg_lower_stmts` produce instructions such as:
  - `const`, `load`, `store`, `bin`, `un`, `dup`, `drop`
  - `call`, `print` (with argument type tags)
  - `jmp`, `jz`, `label`, `ret`
  - `str`, `concat`, `strlen`, `intstr`
  - `list`, `list_len`, `list_get`, `list_set`, `list_push`
  - `map`, `map_len`, `map_get`, `map_set`, `map_has`, `map_remove`, `map_keys`

- **Shared optimizer** `cfg_opt()`:
  - remove `const|load; drop` pairs
  - local constant propagation (`load` -> `const` when the scalar is provably constant in the block) and IR constant folding
  - fold `const c; jz` constant condition branches
  - remove integer identity operations such as `x + 0`, `x - 0`, `x * 1`, `x / 1`, `x | 0`, `x << 0`
  - rewrite `store x; load x` to `dup; store x`
  - basic-block reachability + unreachable block removal
  - remove fall-through jumps and unreferenced labels

Use `--emit-ir <input.lum>` to inspect the IR; `--opt-report <input.lum>` reports AST constant folds.

### 3. Target registry and driver

`target_specs()` is the single source of truth for targets. Each record contains:

```text
[name, os, arch, abi, format, outputs, backend, shared_ok, exe_ok]
```

- `target_lookup(name)` resolves a target
- `target_compile(...)` validates `--shared`/`--exe`/JNI/output defaults and dispatches to a backend
- `--targets` prints the registry
- `--target-info <name>` prints JSON including `os`, `arch`, `abi`, `format`, `backend`, and `ptr_size`

### 4. ABI / platform adapter

`abi_specs()` is table-driven:

- `sysv-amd64`: pointer size 8, Linux/Android syscalls
- `aapcs64`: pointer size 8, Linux/Android syscalls
- `msvc-x64`, `cdecl-win32`: pointer sizes and no Linux syscalls

`abi_syscall(...)` is used by x86-64 and ARM64 helpers. `target_compile` sets `g_abi` from the target descriptor.

### 5. ISA backends

- **Windows x64 full backend**: existing `gen_*` + `runtime.lum` + `build_pe`; full language and self-host. Not yet migrated to CFG IR.
- **Windows x86 backend**: AST backend `y_*` plus CFG IR consumer `y_ir_*`; IR supports int/bool/string/list/map subset, AST fallback otherwise.
- **x86-64 ELF/shared backend**: AST backend `x_*` plus CFG IR consumer `x_ir_*`; IR supports int/bool/string/list/map subset.
- **ARM64 ELF/shared backend**: AST backend `arm_*` plus CFG IR consumer `arm_ir_*`; IR supports int/bool/string/list/map subset.

Backends record function ranges in `g_compiled_ranges` for shared-library exports and JNI stubs.

### 6. Object formats

`format_specs()` registers `elf64`, `pe32+`, and `pe32`. `format_lookup()` validates target format names.

`format_write_elf`, `format_write_pe64`, and `format_write_pe32` are the object-build/write adapters used by compiler backends. ELF/PE layout construction is still backend-owned inside `build_elf`, `build_pe`, and `build_pe32`; a fully backend-independent format layout API is future work.

### 7. Runtime helpers

Each backend emits its own platform runtime helpers (`XH_*`, `YH_*`, `AH_*`): allocation, GC marking, strings, lists, maps, class/closure payloads, integer/string printing, and `str(int)`. They share equivalent semantics and object layouts, but are not yet a single shared code emitter.

## Adding a new target

1. Add a record to `target_specs()` with OS, CPU architecture, ABI, object format, output types, and backend id.
2. Add an ABI entry in `abi_specs()` if the target uses syscall numbers.
3. Implement a backend entry with a unique backend id:
   - preferred: consume the shared CFG IR via a new `*_ir_*` emitter
   - fallback: an AST backend for features not in the IR subset
4. Add/extend a format writer in `format_specs()` and the `format_write_*` layer.
5. Add target cases to `tests/run_tests.py` and ELF/PE validators.
6. Verify Windows x64 self-host fixed point and the complete test suite.

## Verification baseline

- Windows x64 self-host fixed point: see `README.md` / `ROADMAP.md` for the current byte size.
- Test suite: `python tests\run_tests.py`.
- IR consumers are tested for Windows x86, x86-64 ELF, and ARM64 ELF.
- Android x86-64 executable tests have been run on an Android 16 emulator; ARM64 runtime tests use the AArch64 emulator.

## Not yet migrated

- Class and closure IR support in the CFG IR and its consumers
- Windows x64 full-language backend consuming the shared IR
- Full map semantics and nested containers
- Fully independent ELF/PE/Mach-O layout interfaces
- Unified platform runtime abstraction and additional optimizer passes (algebraic simplification, register allocation)
