# Lumono Quick Guide for Agents

Minimal, tested reference. Deeper details live in `LANGUAGE_SPEC.md`, `SEMANTICS.md`, and `STANDARD_LIBRARY.md`.

## Compile and Run (Windows x64)

```bat
lumoc.exe prog.lum prog.exe runtime.lum
prog.exe
lumoc.exe prog.lum -o prog.exe --typecheck=error --runtime runtime.lum
```

## Minimal Syntax

```lumono
fn add(a, b) {
  return a + b
}

class Counter {
  n: int
  init() { self.n = 0 }
  fn inc() { self.n = self.n + 1; return self.n }
}

fn main() {
  var total = 0
  while total < 3 {
    total = total + 1
  }
  for i in 1..4 {
    total = total + i
  }
  val xs = [1, 2, 3]
  val m = {"a": 1, "b": 2}
  val s = "sum=${total}"
  val c = Counter()
  print(add(2, 3), total, len(xs), m["a"], s, c.inc())
}
```

## Modules

```lumono
// lib.lum
export fn double(x) { return x * 2 }

// main.lum
import { double } from "./lib.lum"
fn main() { print(double(21)) }
```

Relative `"./lib.lum"`, named imports with `{ ... }`, `import "./lib.lum" as lib`, and package-qualified imports through `--package name=path` or `--registry <dir>` are supported.

## Rules and Pitfalls

- `var` is mutable, `val`/`const` are immutable. `float` and `any` are not implemented.
- Integer division `/` truncates toward zero and `%` matches it. Division by zero and invalid list indexes are fatal runtime errors.
- Portable list index precondition: `0 <= i < len(xs)`.
- Maps: `m[k]`, `m.get(k)`, `m.has(k)`, `m.remove(k)`, `m.keys()`; `for k in m` iterates keys.
- Compile diagnostics carry stable codes and source spans. Parse errors look like `compile error [parse.error]: ... (line 3) (col 13) (width 1)`. `--typecheck=error` reports `type error [type.argument_mismatch]: ... (line 2) (col 13) (width 13)`.
- `--typecheck=error` rejects type diagnostics; `--diagnostics=json` emits machine-readable diagnostics.
- `gc()` exists only on phase-1 backends; full Windows x64 manages memory automatically without `gc()`.
- Check `SEMANTICS.md` §11 for non-portable target behavior before relying on it.
