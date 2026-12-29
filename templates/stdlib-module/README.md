# Standard Library / Reusable Module Template

This template is a **runnable single-file library**. The compiler already supports relative, named, and package-qualified imports, but there is still no implicit `std.*` namespace, so the template stays copyable as one file.

## Standard Directory

```text
stdlib-module/
  README.md
  library.lum
  library.expected.out
  usage_example.lum
  usage_example.expected.out
```

- `library.lum`: reusable functions + one smoke-test `main`; the whole file can be compiled and run directly.
- `usage_example.lum`: complete application example (currently integrated by copying library functions).
- `*.expected.out`: corresponding real run output, used for regression.

## Interface Conventions

| Function | Parameters | Returns | Contract |
|---|---|---|---|
| `clamp(x, lo, hi)` | int, int, int | int | result clamped to `[lo, hi]`; caller guarantees `lo <= hi` |
| `max_int(a, b)` | int, int | int | returns the larger value |
| `repeat_text(s, n)` | string, int | string | returns an empty string when `n <= 0` |

Conventions:

- Parameters and return values use currently implemented types (int/string); no implicit float or `any` conversions.
- The current language has no exception mechanism; functions either return an explicit value or the caller validates input first. Do not write examples using "pseudo-exception syntax".
- Do not change language semantics to fit the template; if new syntax is needed, pass the `LEARNING_COST.md` gate first.
- Keep names lowercase snake_case; prefer pure functions with no dependence on global state.

## Integration Method

Under the current implementation, the integration steps are:

1. Copy the needed functions from `library.lum` into the target `.lum` file.
2. Call them in the target file; see `usage_example.lum`.
3. Compile and run both files:

```bat
lumoc.exe templates\stdlib-module\library.lum tests\_build\tpl_lib.exe runtime.lum
tests\_build\tpl_lib.exe
lumoc.exe templates\stdlib-module\usage_example.lum tests\_build\tpl_usage.exe runtime.lum
tests\_build\tpl_usage.exe
python templates\check_templates.py
```

Callers may copy these functions, or `export` them and import with `import "./library.lum" as lib` / `import { clamp } from "./library.lum"`. Keep this template self-contained unless a copied package intentionally becomes a multi-file module.

## Error Handling and Boundaries

- There is no exception-throwing mechanism; the return behavior for boundary conditions must be written in the table above.
- When input to an entry point is invalid, use an explicit return value or have the caller check before calling; do not use unimplemented error-handling syntax.
- When changing a function signature, sync-update the table, examples, expected output, and the relevant entry in `spec/features.json` (if it is a language/standard-library feature).
