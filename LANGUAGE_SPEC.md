# Lumono Language Specification

> Scope: this document describes the **currently implemented and verified** language surface. `LUMONO_SPEC.md` is an older target-language draft; when they conflict, this document and the tests are authoritative. Status: ✅ implemented, ⚠️ partial, ⏳ planned.

## 1. Source and Lexical Form

- UTF-8 source text.
- Statement-terminating semicolons are optional.
- Line comments start with `//`.
- Identifiers: letters/underscore followed by letters, digits, or underscore; see the lexer for the exact character rules.
- Integer literals: decimal integers; unary `-` is an operator.
- String literals: double-quoted; `${expr}` interpolation is implemented; `\${` is a literal escape.
- Boolean literals: `true`, `false`.
- No `float` or `any` literals/types in the current implementation.

## 2. Declarations

```lumono
var count = 0          // mutable
val limit = 10         // immutable
const fixed = 3        // immutable alias; val is the preferred spelling
count = count + 1
```

Optional type annotations may appear in declarations and parameters (for example `x: int`); the parser accepts the common primitive forms and nested generic forms such as `list<list<int>>` / `map<string,list<int>>` / `Result<int,string>`, and class field types are used by class inference. General type annotations are not a complete static type system. `--typecheck` warns on annotated mismatches; `--typecheck=error` rejects them with codes and `(line N) (col N) (width N)` spans. Unannotated dynamic code still compiles unless another error is present.

## 3. Expressions

Operator precedence, from low to high:

1. assignment (`=`, `+=`, `-=`, `*=`, `/=`, `%=`, `&=`, `|=`, `^=`)
2. `||` / `or`
3. `&&` / `and`
4. equality: `==`, `!=`
5. comparison: `<`, `<=`, `>`, `>=`
6. bitwise `|`
7. bitwise `^`
8. bitwise `&`
9. shifts: `<<`, `>>`
10. additive: `+`, `-`
11. multiplicative: `*`, `/`, `%`
12. unary: `!` / `not`, `-`, `~`
13. postfix: call `f(...)`, index `a[i]`, member `a.x`, method call `a.m(...)`

`+` concatenates strings when a string operand is present; otherwise it is integer addition. Integer arithmetic is signed; the current backend width is documented per target (Windows x64, ARM64, and x86-64 use 64-bit values; Windows x86 phase-1 uses 32-bit values).

### Literals and Containers

```lumono
var xs = [1, 2, 3]
var s = "hi"
var b = true
var m = {"a": 1, "b": "two"}
```

## 4. Control Flow

```lumono
if x > 0 {
  print("positive")
} elif x == 0 {
  print("zero")
} else {
  print("negative")
}

while x > 0 {
  x -= 1
}

for i in 1..5 {       // 1, 2, 3, 4: end is exclusive
  print(i)
}

for item in items {   // list elements or map keys
  print(item)
}
```

- `break` and `continue` are supported inside loops.
- Blocks create local scopes.
- `return` without an expression returns the default value (0 on current backends).

## 5. Functions and Closures

```lumono
fn add(a, b) { return a + b }

fn make_adder(x) {
  fn add_one(y) { return x + y }
  return add_one
}
```

- Functions have positional parameters and return values.
- Nested functions may be returned/stored as values and called indirectly.
- Current closure capture uses a creation-time snapshot; see `SEMANTICS.md`.
- Default parameters, named arguments, variadics, and overloading are not implemented.

## 6. Classes

```lumono
class Animal {
  name: string
  init(name: string) { self.name = name }
  fn speak() { return self.name + " makes a sound" }
}

class Dog: Animal {
  fn init(name: string) { super.init(name) }
  fn speak() { return self.name + " says woof" }
}
```

Supported: flattened fields, methods, `init`, inheritance, `super.init`, `super.method`, `self`, and bound methods (`val f = d.speak`). Class programs use their own validation path; full strict validation is not applied to class programs.

## 7. Strings, Lists, Maps, Runtime

- Strings: literals, `+`, `len`, `str(int)`, interpolation.
- Lists: literals, `len`, index get/set, `push`, `for-in`.
- Maps: literals, `len`, index get/set, `has`, `get`, `remove`, `keys`, `for-in` (keys).
- Runtime: dynamic allocation and automatic GC; no manual-free syntax.
- Integer width is target-dependent: 64-bit signed on windows-x64 and ELF64 targets, 32-bit signed with silent wrap on windows-x86; no overflow errors. The portable vs non-portable behavior contract (bool print, missing map `get`, `remove`, `gc()`, string indexing) is defined in `SEMANTICS.md` §11.
- Full x64/interpreter utilities `argv()`, `read_file(path)`, and `write_bytes(path, values)` exist with the limits documented in `STANDARD_LIBRARY.md`; they are not part of the verified phase-1 subset.
- Clock intrinsics (not portable across all targets): `__os_time_ms()` returns monotonic milliseconds (`GetTickCount64` ms since system start on full `windows-x64`; raw Linux `clock_gettime(CLOCK_MONOTONIC)` `tv_sec * 1000 + tv_nsec / 1000000` on `linux-x64` and `linux-arm64` phase-1 AST and IR paths). `__os_time_unix_ms()` returns wall-clock Unix milliseconds (`GetSystemTimeAsFileTime` on full `windows-x64`; raw Linux `clock_gettime(CLOCK_REALTIME)` `tv_sec * 1000 + tv_nsec / 1000000` on `linux-x64` and `linux-arm64` phase-1 AST and IR paths). `windows-x86` also supports both clock intrinsics on AST and IR paths via PE32 kernel32 IAT imports (`GetTickCount` and `GetSystemTimeAsFileTime`); because windows-x86 ints are untagged signed 32-bit, `__os_time_ms()` returns uptime ms low 32 bits and `__os_time_unix_ms()` returns Unix epoch ms mod `2^32` (both wrap modulo `2^32` — compare deltas, not absolute values). `android-*` still rejects both clock intrinsics, and non-zero argument counts on `windows-x86` or Linux phase-1 fail with `__os_time_ms expects 0 arguments` or `__os_time_unix_ms expects 0 arguments`. `lib/time.lum` wraps them as `now_ms()`, `now_unix_ms()`, and `unix_seconds()`; the `lib/time.lum` module wrapper itself remains windows-x64-only.

## 8. Modules

The first module core is implemented:

```lumono
// lib.lum
export fn add(a, b) { return a + b }
export val BASE = 10

// main.lum
import "./lib.lum" as lib

fn main() {
  print(lib.add(2, 3))
  print(lib.BASE)
}
```

Current rules and limits:

- A `.lum` file is a module; there is no `module` declaration.
- Namespace imports use a path and alias (`import "./lib.lum" as lib`). Named imports and package-qualified imports are listed below.
- Named imports are supported: `import { add, PI as pi, Box } from "./lib.lum"`; local aliases must not collide with other imports or top-level declarations.
- Package-qualified imports use a bare package path (`import "mathlib/src/mathlib.lum" as math`); `lumoc --package name=path` (or native `--registry <dir>` local `<dir>/<pkg>/lumono.toml` or highest-version `<dir>/<pkg>/<version>/lumono.toml` lookup) / `lumono_build.py` supplies the package root map.
- `export` is allowed on top-level `fn`, `class`, `val`/`const`, and `var`; exported mutable variables can be read or assigned through their imported name or namespace alias.
- Unmarked top-level declarations are private.
- Nominal interfaces (phase-1, Task 66): top-level module-local `interface Name { fn m(p: T): R }` method-signature declarations and explicit class conformance lists `class C: Iface` or `class C: Base, I1` (at most one class base first). `interface` is a reserved keyword; `typecheck` modes check conformance (`type.interface_mismatch`) and interface-typed value positions (`x: Iface` in locals/params/returns/assignments) plus interface receiver method calls nominally (`Task 76`; classes without declared conformance are rejected even with matching method shapes); interfaces emit no runtime metadata and execute via normal method dispatch. `export interface` is supported (Task 82): exported interface names join the module export table unrenamed, so `import { Iface } from "./m.lum"` and `class C: m.Iface` resolve, class headers that name an interface from another module become conformance entries validated by `--typecheck`, and a cross-module interface that its module did not export reports `type.interface_not_exported` in declaration type texts and is a clear compile error in class headers. Interface inheritance and visibility checks for `local` annotations are not implemented yet.
- Top-level generic functions (phase-1 erasure slice, Task 65): `fn name<T>(x: T): T { ... }` declares type parameters on top-level functions. Calls are inference-only (`name(arg)`, explicit `<T>` at call sites is not implemented) and execution is runtime-erased (the function compiles once and runs dynamically). `--typecheck` checks tparam-annotated return positions and direct `T` or container-pattern (`list<T>`, `map<K,V>`, `Result<T,E>`) argument/return substitutions (Task 65/72). Generic classes (Task 75): `class Box<T>` / `class Pair<A, B>` are supported at top level with runtime erasure, inference-only constructors `Box(5)`, and type-position type arguments in annotations `Box<int>` (field/method types substituted under `--typecheck`). Type-parameter bounds (Task 80): an optional `: IfaceName` after each type parameter in `fn f<T: Iface>(x: T)`, `class C<T: Iface>` and `class C<T: I, U: J>` is parsed and checked under `--typecheck` (`type.bound_unknown` for undeclared bound names; `type.bound_mismatch` at generic call sites, generic constructor calls and `gclass` type arguments in annotations; conformance is the nominal Task 76 rule and the runtime stays erased). Generic classes may extend a **non-generic** base class (Task 81: `class C<T>: Base`; a resolvable generic base is a parse error and a forward or module-qualified generic base reports `type.generic_base_unsupported` under `--typecheck`; inherited conformance from the base satisfies interface value positions and `T: Iface` bounds; constructors are not override-checked). Generic-class generic bases and interface conformance lists, explicit `<T>` call-site arguments and local generic functions are not implemented.
- Imported names are accessed through the alias (`alias.fn`, `alias.VALUE`, and `alias.Class(...)` constructors).
- Direct and indirect import cycles are rejected with an `import cycle` compile error.
- Reachable modules are loaded once per compilation and lowered into the current whole-program backend; no linker or separate-compilation object format is involved.
- Module top-level code is restricted to declarations and imports; imported modules cannot contain executable top-level statements.
- Opt-in `--module-cache <dir>` reuses pre-rename raw ASTs of unchanged modules and still runs whole-program rename, type checking, and code generation; warm and cold outputs are byte-identical. Opt-in `--module-interface-cache <dir>` caches export-signature headers. `--module-cache-probe` is a read-only import-graph report. Separate compilation and incremental native codegen are not implemented.
- Imported classes can be constructed through a module alias or a named import and used as class parents with either syntax (`class Child: Box`, `class Child: alias.Parent`).

Module loading is shared by the native compiler entry paths. The current regression covers full Windows x64, Windows x86, and Linux x64 compilation; ARM64 module runtime behavior has the same source loader but remains subject to the normal ARM64 verification limits.

## 9. Target Support Summary

| Target | Status | Notes |
|---|---|---|
| windows-x64 | implemented | Full language path and self-host; runtime differences are listed in `SEMANTICS.md` |
| windows-x86 | partial | Phase-1 AST backend supports strings/list/map/closures/classes; the IR subset covers int/string/list/map; 32-bit values |
| linux-x64 | partial | Phase-1 subset; class/closure use the AST fallback; IR covers int/string/list/map |
| linux-arm64 | partial | Phase-1 subset; class/closure use the AST fallback; IR covers int/string/list/map |
| android-arm64 | partial | ELF shared/JNI subset; Kotlin compilation was verified, and the Kotlin APK ran on an Android 16 x86_64 emulator |
| android-x64 | partial | ELF shared/JNI subset |

Machine-readable feature inventory, examples, costs, and planned/rejected decisions: `spec/features.json`. Grammar: `GRAMMAR.md`. Types: `TYPE_SYSTEM.md`. Semantics: `SEMANTICS.md`. Library: `STANDARD_LIBRARY.md`. Architecture: `ARCHITECTURE.md`. Testing: `TESTING.md`.
