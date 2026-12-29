# Lumono Examples

All examples in this directory use currently implemented syntax and are actually compiled and run for verification by `tests/run_examples.py`. Each feature package contains at least:

- `basic.lum`: minimal usage
- `practical.lum`: practical scenario
- `complex.lum`: combined scenario
- `error.fail.lum` + `error.err`: incorrect usage and expected error

Run verification:

```bat
python tests\run_examples.py
```

## Feature Package List

| Directory | Covered features | Status | Expected output/error |
|---|---|---|---|
| `features/basics` | `var`/`val`, integers, booleans/comparisons, `if/elif/else`, `while`, numeric `for`, compound assignment | implemented | `basic.out` / `practical.out` / `complex.out` / `error.err` |
| `features/functions` | functions, parameters, return values, recursion | implemented | same as above |
| `features/strings` | strings, concatenation, `len`, `str()`, interpolation | implemented | same as above |
| `features/lists` | list literals, indexing, assignment, `push`, `len`, `for-in` index traversal | implemented | same as above |
| `features/maps` | map literals, indexing, `has/get/keys`, `for-in` traversal of lists | implemented | same as above |
| `features/classes` | class, fields, methods, `init`, inheritance, `super`, bound method | implemented | same as above |
| `features/closures` | nested `fn`, closure values, snapshot capture, callbacks | implemented | same as above |
| `features/runtime` | string/list dynamic allocation and automatic memory management behavior | implemented (explicit `gc()` is not exposed in the full-language compiler) | same as above |
| `features/modules` | relative namespace and named imports, aliases, parent paths, top-level `export`, private members, nested modules, imported class constructors, Result/Error/IO helpers, math/collections/strings/maps/time helpers | implemented for the compiler; interpreter skipped | same as above plus `result`, `io`, `io_write`, `math`, `collections`, `strings`, `maps`, `time` examples; interpreter skipped for module programs |

## Error Example Notes

`run_examples.py` also supports:

- Compile-time errors: require the compiler to return non-zero and include `compile error` and the text from `error.err`.
- Runtime errors: when the compiler accepts the program but it fails at runtime, run the generated executable and check the non-zero exit code and the `error.err` text.

## Features Not Currently Included in Runnable Examples

The following items are still planned/partial and should not be written as runnable examples:

- exceptions, complete standard library modules
- types not yet implemented, such as float / any
- non-string map keys, unified null semantics for missing keys, mixed values, and nested containers
- class/closures entering the shared CFG IR
- complete platform ecosystems such as HTML/HTTP (if added in the future)

## Templates

- Language feature delivery template: `templates/language-feature/`
- Compiler module template: `templates/compiler-module/`
- Single-file standard library template: `templates/stdlib-module/`

The current compiler supports relative namespace `import "./path.lum" as alias`, named `import { name } from "./path.lum"`, package-qualified imports resolved by `--package name=path` or native `--registry <dir>`, and top-level `export`. Runnable examples under `features/modules` cover relative namespace and named imports. Package-qualified imports need a `--package` or `--registry` map and are verified by `tests/run_tests.py`. The standard-library template remains single-file because there is still no implicit `std.*` namespace.
