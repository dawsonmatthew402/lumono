# Lumono Language Specification (Draft)

> **Implementation status**: This document describes the target language. The currently runnable compiler surface is `LANGUAGE_SPEC.md` plus `lumoc.exe` behavior; the self-hosted interpreter is `lumono_self.lum` / `lumono.cmd`; `lumono_interp.py` is an old bootstrap subset. See Section 7. Features marked ❌ are not yet implemented.
>
> **Historical draft warning**: this is not the current implementation authority. The implemented surface is `LANGUAGE_SPEC.md` / `TYPE_SYSTEM.md` / `SEMANTICS.md`; the audit in `LANGUAGE_AUDIT.md` records the gaps. Target ideas below such as `float`, `any`, `Result`, and `import lumen.android` are proposals or historical material, not available APIs.

## 1. Design Philosophy

- **Lightweight**: concise syntax, small compiler (target < 2MB)
- **Readability**: code as concise as Python
- **Self-hosting**: the interpreter is written in Lumono itself (achieved; see `lumono_self.lum`)
- **Android native** (current native route): generate ARM64 ELF shared libraries with JNI via `lumoc`
- **Low Learning Cost**: aimed at humans and agents; minimize keywords and rules, prefer reusing existing mechanisms and type inference, avoid syntax sugar with no payoff; new language features must first go through a learning/implementation/maintenance/token cost review. Full guidelines in `LEARNING_COST.md`; machine-readable feature list and decisions in `spec/features.json`.

---

## 2. Language Features

### 2.1 Basic Types

| Type       | Description                          | Example            |
|------------|--------------------------------------|--------------------|
| `int`      | 64-bit signed integer                | `42`, `-1`         |
| `float`    | 64-bit floating point                | `3.14`, `1e-3`     |
| `string`   | UTF-8 string                         | `"Hello"`          |
| `bool`     | Boolean value                        | `true`, `false`    |
| `void`     | Empty type (function returns only)   | `fn main(): void`  |
| `any`      | Dynamic type (optionally enabled)    | `val x: any = 123` |

### 2.2 Syntax

#### 2.2.1 Variable Definitions
```lumono
// 静态类型（推荐）
val name: string = "Lumono"
const pi: float = 3.14159

// 动态类型（可选）
val x = 123  // 自动推断为 int
```

#### 2.2.2 Function Definitions
```lumono
fn add(a: int, b: int): int {
  return a + b
}

fn greet(name: string): void {
  print("Hello, " + name + "!")
}
```

#### 2.2.3 Control Flow
```lumono
if x > 0 {
  print("positive")
} elif x < 0 {
  print("negative")
} else {
  print("zero")
}

for i in 0..10 {
  print(i)
}

for x in items {
  print(x)
}

while x > 0 {
  x = x - 1
}
```

#### 2.2.6 Syntax Sugar (implemented in the self-hosted interpreter)
```lumono
var n = 0
n += 1            // 复合赋值:+= -= *= /= %=

for x in arr {     // for-in 遍历列表/字符串,数值区间仍用 a..b
  print(x)
}

if n == 1 {
  print("one")
} elif n == 2 {    // elif = else if
  print("two")
}

val name = "Lumono"
print("hi ${name}, 1+1=${1 + 1}")   // 字符串插值,表达式需合法;字面量 ${ 写 \${ 
```

#### 2.2.4 Arrays and Maps
```lumono
// 数组
val arr: []int = [1, 2, 3]
arr.push(4)

// 映射
val map: map<string, int> = {
  "one": 1,
  "two": 2
}
```

#### 2.2.5 Classes and Inheritance
```lumono
class Animal {
  name: string
  
  init(name: string) {
    self.name = name
  }
  
  fn speak(): string {
    return "..."
  }
}

class Dog: Animal {
  init(name: string) {
    super.init(name)
  }
  
  fn speak(): string {
    return "Woof!"
  }
}
```

---

## 3. Standard Library (Initial Version)

| Module       | Functionality            |
|--------------|--------------------------|
| `lumen.io` | `print`, `read_line`     |
| `lumen.android` | `Activity`, `Toast`, `Intent` |
| `lumen.math` | `sqrt`, `sin`, `PI`, etc. |

Example:
```lumono
import lumen.android

fn main(): void {
  val ctx = android.Activity.getContext()
  ctx.showToast("Lumono runs on Android!")
}
```

---

## 4. Compiler Architecture

### 4.1 Current Main Line: Python Bootstrap + Lumono Self-Hosting

```
lumono.cmd 程序.lum
   │
   ▼
lumono_interp.py     ← Python 引导宿主（最小 Lumono 子集解释器）
   │
   ▼
lumono_self.lum      ← 自托管解释器（Lumono 编写：词法/语法/求值）
   │
   ▼
目标程序.lum          ← 自动调用其 main()
```

## 5. Compilation Pipeline

```text
input.lum (Lumono source)
  -> shared frontend: lex, parse, block scope, inference, validation
  -> target-independent expression/CFG IR and optimizer
  -> native backend for x86-64 or ARM64 (direct machine-code emission)
  -> object writer: ELF64 shared library/static PIE or PE executable
```

Android JNI is an interop boundary: `lumoc` emits the native shared library and
the Kotlin/Java host loads it. Lumono source is not translated to Kotlin/Java
and no JVM bytecode is used as the ARM64/x86-64 compilation target.

## 6. Development Plan

| Phase | Goal | Status |
|-------|------|--------|
| 1 | Python bootstrap host can run the Lumono subset | ✅ |
| 2 | Self-hosted interpreter `lumono_self.lum` | ✅ |
| 3 | Language subset completion (class, map, closures) | ✅ Supported by both the self-hosted interpreter (`lumono_self.lum` / `lumono.cmd` chain) and the `lumoc` native compiler |
| 4 | Standard library (`lumen.io`, `lumen.android`) | ⏳ |

---

## 7. Implementation Status (as Defined by the Actual Code)

Currently runnable subset. The Windows x64 compiler and the self-hosted interpreter (`lumono_self.lum` / `lumono.cmd`) share the core language below unless a row says otherwise. `lumono_interp.py` run directly supports only the old bootstrap subset and does not run current `tests/basic.lum`. The self-hosted interpreter does not load `import` modules, `interface` declarations, or generic `<T>` syntax.

| Feature | Status |
|---------|--------|
| `fn` function definitions, recursion, first-class functions (passed/returned as values) | ✅ |
| `val` / `var` / `const` variables | ✅ |
| `if` / `else if` / `else`, `while`, `for i in a..b` | ✅ |
| `elif`, `for x in list`, string interpolation, compound assignment | ✅ self-hosted chain (`lumono.cmd`); the bootstrap host run directly supports only the old subset |
| `return` / `break` / `continue` | ✅ |
| Bitwise `&` `|` `^` `~` `<<` `>>`; compound assignment `&=` `|=` `^=` | ✅ (self-hosted chain; the Python bootstrap host supports bitwise operations but not compound assignment) |
| Integers, strings (`\n` `\t` `\\` `\"` escapes), character comparison | ✅ |
| List literals, index read/write, `.push` / `.len` | ✅ |
| Builtins: `print` `len` `str` `read_file` `argv` `write_bytes` | ✅ |
| Optional type annotations `: int`, etc., optional semicolons | ⚠️ (annotations parsed and stored; `--typecheck` warns and `--typecheck=error` rejects annotated return/argument/global/local-initializer/class-method mismatches, heterogeneous container-literal element/key/value mismatches, `: void`/bare-return shape errors, constructor `init` value-return errors, and unknown names with line:col:width diagnostics; not a full static type system) |
| Closures (nested functions, lexical environment capture, returning/passing functions) | ✅ self-hosted interpreter + `lumoc` native compilation (named nested fn; closures/environments managed by GC) |
| Block scope and closure capture | ✅ Compiler and interpreter agree: `if`/`while` branch and loop bodies get a fresh environment frame on each execution/iteration; `for`/`for-in` binds the loop variable and body locals per iteration; same-name shadowing; block-level `val` is read-only |
| `class` / inheritance / `super` / `init` construction | ✅ self-hosted interpreter + `lumoc` native compilation (`ClassName(args)` construction, `self.field`, `obj.method()`, bound method values) |
| Maps (`{}` literal, `m[k]` read/write, `len`, `has/get/remove/keys`, `for k in m`) | ✅ self-hosted interpreter + `lumoc` native compilation |
| `float` arithmetic | ❌ not implemented; a literal such as `3.14` is a parse error |
| Static type checking | ⚠️ `--typecheck` warns and `--typecheck=error` rejects annotated mismatches; execution remains dynamic |
| Native compilation | ✅ subset + self-hosting (`lumoc.exe` self-compiles to a byte-exact fixed point at 1,472,000 bytes); includes strings/lists/closures/class/map/file IO, GC, function/method parameters ≤16 on Windows x64; helper libraries live under `lib/` rather than an implicit `std` namespace |
| Modules, interfaces, generics | ✅ compiler: relative/named/package-qualified imports, top-level `export`, `interface`, and erased generic functions/classes; ❌ self-hosted interpreter for those three syntax groups |
| Error handling | ✅ `lumoc` compile-time fail-fast; interpreter lex/parse/runtime errors are printed and then `__exit(1)`; `val`/`const` read-only at compile time + interpreter runtime |
| Compiler diagnostics | ✅ errors include a diagnostic code and `(line N)`; parse and type diagnostics also carry `(col N)` / `(width N)` when a span is available |
| Multi-target compilation interface | ✅ `lumoc <src> -o <out> --target windows-x64|windows-x86|android-arm64|android-x64|linux-arm64|linux-x64 [--shared|--exe --jni <pkg.Class>]`; Linux targets support `--shared` shared libraries and `--exe` static PIE; legacy positional-argument invocations remain compatible |
| Shared frontend/backend layering | ✅ shared frontend `lex`/`parse_program`/`rename_program`; full Windows x64 backend + `runtime.lum`; first-stage AArch64 and x86-64 backends; `build_elf(machine)` unified ELF64 output (including minimal section header table) |
| Android/Linux ELF/JNI | ⚠️ first-stage minimal closed loop: `ET_DYN` (EM_AARCH64=183 / EM_X86_64=62), 16KB-aligned PT_LOAD, SysV hash, `.dynamic`/`.shstrtab` section headers, JNI named exports; AArch64 verified via ELF + instruction simulation; x86-64 real run in a real Android 16 x86_64 emulator APK/JNI shows `Lumono compute(10) = 183`; ARM64 real-device/emulator run and Linux host run unverified |
| ARM64/x86-64 backend language subset | ⚠️ integers/booleans, arithmetic/comparison/logic, `var/val`, assignment, `if/elif/else`, `while`, numeric `for`, `break/continue`, `return`, direct calls to top-level functions/recursion; strings/`print`/`str()`; list; map; closures; class (fields/methods/init/inheritance/super/bound method, field and method return-string type inference); ARM64 up to 8 parameters/JNI 6, x86-64 up to 6 parameters/JNI 4; nested list/map, top-level variables, and string comparison not yet supported |
| Shared string type inference | ✅ `infer_string_types` performs flow-insensitive string propagation (up to 16 rounds); `validate_string_program` performs strict string/integer checks on the new backends (mixing reports an error with line number); the backends select integer/string output accordingly |
| String concatenation and dynamic allocation | ✅ `+` concatenation allocates a new buffer on ELF via anonymous `mmap` (x86-64 9/ARM64 222), on Windows x86 via `VirtualAlloc`; verified by real runs on Windows x86 and two Linux static PIE emulators; allocation is managed by the GC heap |
| GC basics (three backends) | ⚠️ object header next/size/kind/mark (x86-32 16B, 64-bit 32B), 1MB-threshold conservative stack-root mark-sweep, free-list reuse before fresh allocation on all three phase-1 backends (x86-64/ARM64 allocate via mmap, Windows x86 via VirtualAlloc), x86-64 ELF additionally bump-allocates 16-byte-aligned objects from 1MB slabs, adaptive threshold, `gc()` returns the number of collected objects; ELF adds a writable PT_LOAD (0x10000), PE32 sections RWX; all three backends implement iterative marking of object payloads (covering list/data/map/closure/env/class instance lists); list+GC, map+GC, closure+GC stress tests pass liveness protection on all three backends; the full x64 compiler self-hosting fixed point with normal runtime GC is 1,472,000 bytes (`lumoc.exe lumoc.lum` produced a byte-identical compiler), and includes the startup `rt_gc_heads` guard |
| list support (three new backends) | ✅ x86-64/ARM64/Windows x86: list object `[len,cap,data_ptr]` + separate data object; literals, len, index get/set, push, for-in; int/string elements; shared `infer_list_info` + strict validation; Windows x86/phone/emulator runs output `4 1 20 4 28` / `3 a c`; nested list/map/class elements not supported |
| map support (three new backends) | ✅ x86-64/ARM64/Windows x86: x86-64 phase-1 uses `[buckets,keys,vals]` with a lazy hash index at 8+ keys; ARM64/Windows x86 use `[k0,v0,...]`; string keys, unified int/string value; literals, len, index get/set, has/get/remove/keys, for-in; `infer_map_info` + strict validation; all three backends run `map_basic` and `gc_map_stress`; `get` returns 0 when missing (phase one), nested map/list values and non-string keys unsupported |
| closure support (three new backends, phase one) | ✅ x86-64/ARM64/Windows x86: the new backends lift nested functions to `__cN`, closure object list `[function id, captured environment list]`; variables/parameters/lists can store function values; indirect calls dispatch at the call site by argument count + function id; self-recursive binding; capture is a snapshot at creation time; `gc_closure_stress` passes on all three backends; bound methods are implemented via closures by the class layer; multiple closures sharing outer writes not supported |
| class support (three new backends, phase one) | ✅ x86-64/ARM64/Windows x86: class metadata field flattening (inheritance), methods lifted to `__mN` + `["self"]` environment, instance subfield list, `Class(...)`/`init`, `super.init`/`super.method()`, field read/write, method calls, bound method (`val m = d.speak`); parse field type annotations and infer field/method/bound-method return types, string-class semantics support concatenation and print; `str()` builtin (int→string) and the full `tests/class.lum` pass on all three backends (real run on an ARM64 phone) |
| Windows x86 PE32 | ⚠️ phase-1 subset (32-bit integers, cdecl); supports strings/concatenation/dynamic allocation, `str()`, list, map, closures, class, strict type checking, `print`, `gc()` and main return value as exit code; PE32 EXE; no nested list/map/top-level variables/string comparison/shared; real runs under Windows x64 WOW64 output `183`, and string/GC/list/map/closure/class cases all pass |
| Linux static PIE executable | ⚠️ `linux-x64 --exe` / `linux-arm64 --exe`: ET_DYN static PIE, no PT_INTERP/libc, entry `_start` calls main then exits via syscall, print goes through the write syscall; real runs on Android 16 x86_64 and Android 9 ARM64 emulators output `183`, `hi 123 hello`; Linux host glibc environment unverified |
| Agent context/roadmap | ✅ root `AGENTS.md`, `ROADMAP.md`; `lumoc --targets`/`--help`/`--explain [<feature>]` |

How to run:

```bat
lumono.cmd selfhost_demo.lum
:: Equivalent full chain via Python bootstrap host
python lumono_interp.py lumono_self.lum selfhost_demo.lum
:: Or run directly with the Python bootstrap host (old subset)
python lumono_interp.py selfhost_demo.lum

:: Cross-target build (Android ARM64 shared library + JNI)
lumoc.exe tests\cross_target.lum -o liblumono_demo.so --target android-arm64 --shared --jni com.example.lumono.NativeLib
python tests\arm64_elf.py liblumono_demo.so
```

---
