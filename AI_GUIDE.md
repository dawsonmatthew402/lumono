# Lumono AI Guide

Entry point for coding agents and human contributors. Read this index first, then load only the documents needed for the task. English is the official technical-documentation language; code identifiers, commands, error strings, and established technical terms are not translated.

## Documentation Index

| Document | Read when |
|---|---|
| `AGENTS_QUICK.md` | Shortest runnable quick reference for agents; start here for a minimal program |
| `AI_GUIDE.md` | Always; index, workflow, and terminology |
| `LANGUAGE_SPEC.md` | Need the currently implemented language surface and target scope |
| `GRAMMAR.md` | Writing or changing syntax; parser behavior |
| `TYPE_SYSTEM.md` | Inference, validation, annotations, and type limits |
| `SEMANTICS.md` | Behavior of operators, containers, closures, classes, runtime, and target differences |
| `STANDARD_LIBRARY.md` | Built-in functions and container methods |
| `ARCHITECTURE.md` | Compiler layers, extension points, and boundaries |
| `API_REFERENCE.md` | CLI, JNI, intrinsic, and machine-readable target/feature interfaces |
| `TESTING.md` | Test suites, commands, and verification scope |
| `DATASET_CARD.md` | Dataset/benchmark status and token-efficiency measurements |
| `DISCLAIMER.md` | Liability disclaimer and third-party-use terms |
| `LANGUAGE_AUDIT.md` | Current language/compiler audit, evidence, gaps, and risks |
| `TECHNICAL_DEBT.md` | Prioritized debt register and remediation order |
| `TYPE_SYSTEM_DESIGN.md` | Proposed gradual type system; not current behavior |
| `MODULE_SYSTEM_DESIGN.md` | File-as-module design notes; implemented import/`--registry` behavior is authoritative in `LANGUAGE_SPEC.md` and live compiler tests |
| `ERROR_HANDLING_DESIGN.md` | Proposed Result-first error model; not current behavior |
| `INSTALLER_REQUIREMENTS.md` | Future installer/registry/runtime checklist; not implemented |
| `PACKAGE_SYSTEM.md` | Local package manifest, dependency graph, lockfile, and `lumono_build.py` prototype |
| `TOOLING.md` | JSON diagnostic wrapper, conservative formatter, installer scripts, planned LSP work |
| `CONCURRENCY_DESIGN.md` | Concurrency/GC design draft (isolated worker heaps, Futures, future safepoint work) |
| `LEARNING_COST.md` | Feature cost review, delivery rules, and documentation gate |
| `spec/features.json` | Machine-readable feature status, examples, costs, and deferred decisions |
| `examples/README.md` | Runnable feature examples; inspect a target feature package |
| `templates/README.md` | Reusable feature, compiler-module, and single-file library templates |
| `LUMONO_SPEC.md` | Historical target-language draft; not the current implementation authority |

If two documents conflict, resolve in this order: live behavior and tests -> current implementation docs (`LANGUAGE_SPEC.md`, `GRAMMAR.md`, `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `ARCHITECTURE.md`, `API_REFERENCE.md`, `TESTING.md`) -> `LUMONO_SPEC.md` and older notes. Report unresolved conflicts instead of guessing.

## Status Labels

- **implemented / ✅**: verified in the current compiler/interpreter or documented runtime path.
- **partial / ⚠️**: available with explicit limits or only on a subset of targets/modules.
- **planned / ⏳**: not implemented; never present it as runnable code.

## Task-Based Reading

- **Use Lumono to write a program:** `LANGUAGE_SPEC.md` -> `GRAMMAR.md` -> relevant topic under `examples/features/`.
- **Add or change a language feature:** `LEARNING_COST.md` -> `spec/features.json` -> `GRAMMAR.md` -> `TYPE_SYSTEM.md` -> `SEMANTICS.md` -> compiler map in `ARCHITECTURE.md`.
- **Plan a large feature:** `LANGUAGE_AUDIT.md` -> relevant `*_DESIGN.md` -> `ROADMAP.md`; design documents are proposals, not current behavior.
- **Work on a compiler module:** `ARCHITECTURE.md` -> `templates/compiler-module/` -> relevant functions/tests named there.
- **Add a reusable library/module:** `STANDARD_LIBRARY.md` -> `templates/stdlib-module/` or `templates/module-package/`; the current compiler supports relative namespace/named imports, package-qualified imports through `--package` / `--registry`, and top-level exports. Separate compilation is not implemented.
- **Verify changes:** `TESTING.md`; run the commands listed there.
- **Review examples or templates:** `examples/README.md`, `templates/README.md`, and `spec/features.json`.

## Current Language in One Minute

```lumono
fn fib(n) {
  if n < 2 { return n }
  return fib(n - 1) + fib(n - 2)
}

fn main() {
  var sum = 0
  for i in 1..6 { sum += i }
  print("sum=${sum}, fib(10)=${fib(10)}")
}
```

Implemented syntax includes `var`/`val`/`const`, integers, booleans, operators, `if/elif/else`, `while`, numeric and collection `for`, functions, strings (including `${...}` interpolation), lists, maps, classes, closures, automatic GC, modules (relative/named/package imports and top-level exports including mutable `var`), and a first package/build/tooling layer. `float`, `any`, and exceptions are not implemented. Target-specific behavior is in `SEMANTICS.md`.

## Common Commands

```bat
:: Full language on Windows x64
lumoc.exe program.lum program.exe runtime.lum
program.exe

:: Interpreter chain
lumono_self.exe program.lum

:: IR inspection / optimizer report
lumoc.exe --emit-ir program.lum
lumoc.exe --opt-report program.lum

:: Target registry and unified build
lumoc.exe --targets
lumoc.exe --target-info android-arm64
lumoc.exe program.lum -o libdemo.so --target android-arm64 --shared --jni com.example.lumono.NativeLib
lumoc.exe program.lum -o program.out --target linux-x64 --exe

:: Verification
python tests\run_tests.py
python tests\run_examples.py
python templates\check_templates.py
python tests\check_docs_language.py
```

## Delivery Rule for Every New Feature or Module

1. Reuse existing syntax, library, or compiler mechanisms first.
2. Record the feature and its cost in `spec/features.json`; follow `LEARNING_COST.md`.
3. Provide a runnable feature package with `basic.lum`, `practical.lum`, `complex.lum`, `error.fail.lum`, and expected `.out`/`.err` files under `examples/features/`.
4. Provide a copyable, non-empty template:
   - language feature package: `templates/language-feature/`
   - compiler module contract/test: `templates/compiler-module/`
   - reusable single-file library: `templates/stdlib-module/`
5. For compiler modules (Lexer, Parser, AST, Type Checker, IR, Optimizer, Code Generator, Runtime), document responsibility, inputs/outputs, interfaces, a minimal real example, and a test sample.
6. Update only affected documents among `LANGUAGE_SPEC.md`, `GRAMMAR.md`, `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `AI_GUIDE.md`; keep headings stable for targeted retrieval.
7. Do not change language design to make an example convenient. If a spec or module interface is ambiguous, propose options for confirmation first.
8. State status honestly (`implemented` / `partial` / `planned`) and list known limits.

## Compiler Quick Map

- Frontend: `lex`, `parse_program`, `rename_program`, `infer_string_types`, `validate_string_program`, `frontend_parse`
- Module loader: `load_program`, `load_program_full`, `load_module_file`, `mod_rewrite_expr`
- Expression optimizer: `ir_opt_program`, `ir_fold_bin`, `ir_opt_expr`
- CFG IR: `cfg_lower_expr`, `cfg_lower_stmt`, `cfg_lower_stmts`, `cfg_opt`, `--emit-ir`
- Target registry: `target_specs`, `target_lookup`, `target_compile`, `--target-info`
- ABI/format: `abi_specs`, `abi_syscall`, `format_specs`, `format_write_*`
- Backends: Windows x64 full (`gen_*`), Windows x86 IR (`y_ir_*`), x86-64 ELF IR (`x_ir_*`), ARM64 ELF IR (`arm_ir_*`)
- Tests: `tests/run_tests.py`, `tests/run_examples.py`, `templates/check_templates.py`

## Known Limits

- Module system is partial: relative namespace/named `import`, package-qualified imports through `--package` / `--registry`, top-level `export`, visibility, cycle rejection, named-imported class inheritance, and opt-in `--module-cache` / `--module-interface-cache` exist. Separate compilation does not.
- No `float`/`any`; type annotations are partial. `--typecheck` warns and `--typecheck=error` rejects annotated mismatches with codes and `(line N) (col N) (width N)` spans. This is not a complete static type system.
- Map behavior is incomplete: string keys, limited values, and runtime-dependent missing-key/remove results.
- `&&`/`||` are supported by AST backends but not lowered to CFG IR yet.
- `gc()` is available in phase-1/new backends but is not exposed by the full Windows x64 compiler; see `SEMANTICS.md`.
- Class and closure IR migration, full map semantics, independent ELF/PE/Mach-O layouts, and a unified runtime abstraction remain future work.
