# Lumono Templates

These templates standardize the delivery format for future language features, compiler modules, reusable library modules, and multi-file module packages. The templates use only currently implemented Lumono syntax; the module package template uses relative namespace and named `import`/`export`.

## Template Directory

| Template | Purpose | Entry |
|---|---|---|
| `language-feature/` | Delivery package checks for a new language feature: examples, manifest, verification script, documentation sync | `language-feature/README.md` |
| `compiler-module/` | Lexer/Parser/AST/Type Checker/IR/Optimizer/Codegen/Runtime module contracts and test samples | `compiler-module/README.md` |
| `stdlib-module/` | Reusable single-file library module, usage example, interface/parameter/return conventions | `stdlib-module/README.md` |
| `module-package/` | Relative namespace and named import/export package with private helper and expected output | `module-package/README.md` |

## Current Module Support

The current compiler accepts relative namespace `import "./lib.lum" as lib`, named `import { name } from "./lib.lum"`, package-qualified imports resolved by `--package name=path` or native `--registry <dir>`, and top-level `export` for `fn`, `class`, `interface`, `val`/`const`, and `var`. Opt-in `--module-cache` / `--module-interface-cache` exist. Separate compilation is not implemented. Therefore:

- `templates/module-package/` is a verified multi-file package covering namespace and named imports.
- `templates/stdlib-module/` remains a **single-file library template** because there is still no implicit `std.*` namespace; callers may also import exported helpers with the implemented import forms.
- Named imports and package-qualified imports are runnable. Package-qualified imports need `--package name=path` or `--registry <dir>`.

## Copy and Verification Rules

1. Copy the template directory and rename it to an explicit feature/module name.
2. Keep runnable examples and tests; do not leave only comments or pseudocode.
3. Unimplemented syntax must be marked planned and must not be placed in runnable examples.
4. Examples must provide at least basic / practical / complex / error, and must actually be compiled and run.
5. Sync-update the documentation that is actually affected (do not change unrelated documents for the sake of form):
   `LANGUAGE_SPEC.md`, `GRAMMAR.md`, `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `AI_GUIDE.md`.
6. Record the new feature's examples, semantics, and four-dimensional costs in `spec/features.json`.
7. Finally run:
   ```bat
   python tests\run_examples.py
   python tests\run_tests.py
   ```

Template verification script: `templates\check_templates.py` (runs template libraries, usage examples, and compiler module samples).
