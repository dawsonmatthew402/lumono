# Lumono Type System Design (Proposal)

Status: **first warning-first checker implemented (including inherited/self/super lookup, override checks, field/index assignment checks, index key/type checks, loop-variable type propagation, container-method inference/argument/count checks including map.remove, builtin return typing for file_exists/write_text_raw, string index typing, function/constructor/method argument-count checks, numeric for-bound checks, and for-in container checks); full design remains a proposal**.
Scope: future type checking and type syntax. The current implemented behavior is in `TYPE_SYSTEM.md` and must remain the source of truth until this design is approved and implemented. The current increment uses annotation metadata and `--typecheck` warnings; AST type nodes, spans, and enforced checking are still pending.

## 1. Goals and Constraints

Goals:

- Make annotations meaningful without turning Lumono into a statically typed language.
- Keep dynamic code valid: unannotated programs continue to run as today.
- Provide a small, predictable type vocabulary that fits the existing syntax.
- Make type checking a frontend pass that can be shared by all targets.
- Keep annotations runtime-erased so current backends, GC, and self-hosting are not destabilized by type metadata.
- Support a path to generic containers, generic functions/classes, and nominal interfaces.
- Produce precise diagnostics with source locations and expected/actual types.

Non-goals for the first stage:

- Full Hindley-Milner inference or automatic generalization.
- Runtime type reification, specialization, or monomorphization.
- Multiple inheritance, operator overloading, type classes, dependent types, or implicit conversions.
- Changing current dynamic behavior of unannotated code.
- Adding `float` as part of the type-system project; `float` needs separate numeric/runtime/formatting decisions.

## 2. Current Baseline and Problems

Current implementation, summarized from `TYPE_SYSTEM.md`:

- Annotations are parsed as raw type text; many forms are skipped or ignored.
- Inference is flow-insensitive and limited to string/list/map/class metadata.
- Strict validation covers non-class programs on newer backends; the historical Windows x64 path is permissive in places.
- No checked generics, interfaces/traits, generic constraints, or function types.
- No general `any`/`float` type; runtime values are dynamically typed.

The design must not paper over these gaps with new syntax. It should first make existing annotations reliable and give the frontend one type representation.

## 3. Recommended Model: Gradual, Optional Typing

Lumono should use **gradual typing with erased annotations**:

- Every binding and expression has either a checked static type or the dynamic type `any`.
- An explicit annotation opts a declaration into checking.
- An unannotated declaration remains dynamic, except for local inference where the initializer gives an unambiguous type.
- `any` is an explicit opt-out and an interop boundary. Untyped code is treated as dynamic without requiring every declaration to write `any`.
- Static types are checked in the frontend; they are erased before code generation. No target receives type IDs or generic metadata.

This preserves the current dynamic language while giving library authors and larger projects a way to state contracts.

### Type vocabulary for the first version

| Type | Meaning | Notes |
|---|---|---|
| `int` | Integer | Target width remains `LANGUAGE_SPEC.md` behavior; width differences are not hidden by the type name |
| `bool` | Boolean | No implicit conversion to/from `int` in checked code |
| `string` | UTF-8 string | `+`, `len`, interpolation remain the string operations |
| `void` | No useful return value | Current backends return 0; typing does not change the runtime value |
| `any` | Dynamic/unknown type | Explicit boundary; operations on `any` are unchecked |
| `ClassName` | Class instance | Nominal; subtyping follows single class inheritance |
| `list<T>` | List of `T` | Runtime lists hold arbitrary GC values (nested lists/maps, closures, class instances); type-level `T` is erased at runtime and checked statically only under `--typecheck` |
| `map<K, V>` | Map with key type `K` and value type `V` | Runtime maps support string and non-string keys (`map<K,V>` key inference aligned in Task 46); `K` is checked statically where known and erased at runtime |
| `fn(A, B) -> R` | Function/closure type | Supports positional parameters; no named/variadic parameters yet |
| `Result<T, E>` | Recoverable result | **Typecheck-only annotation node implemented**: structural equality and `lib/result.lum` `ok`/`value_or`/`map_ok`/`and_then` typing; runtime remains dynamic/erased |
| `Option<T>` | Optional value | Deferred; do not introduce `T?` before error/null semantics are settled |

`float` and `char` are separate future feature proposals. `void` is normalized to a unit-like type in the checker but keeps the current runtime return value.

### Checking rules

1. **Annotations are optional.** A missing annotation produces an inferred type when locally derivable; otherwise it is `any`.
2. **No implicit conversions** between `int`, `bool`, `string`, and `any` in checked expressions. Historical dynamic code keeps its current runtime behavior, but checked signatures reject mismatches.
3. **Operators are typed.** Arithmetic and bitwise operators require `int`; logical operators require `bool`; `+` accepts `int+int` or `string+string`; equality requires compatible operand types in checked code.
4. **Indexing is typed.** `list<T>[int]` yields `T`; `map[string,V][string]` yields `V`. Missing-key behavior remains a separate error-handling decision.
5. **Assignments check the declared type.** `val` and `const` remain immutable; `var` requires compatible reassignment. Flow-sensitive narrowing is not required initially.
6. **Functions check arguments and returns.** Unannotated parameters/returns are `any` at the boundary; a checked function call from dynamic code is not made sound by the checker.
7. **Local inference is deliberately small.** Literal initializers, `len`, list/map constructors, and annotated function returns are sufficient for the first stage. No program-wide constraint solver is required.

Current checked-mode expansion note: when a container literal is heterogeneous or nested-heterogeneous so its whole-literal inferred type is unknown, `tc_check_container_lit` checks its known-typed items/keys/values against the expected `list<T>`/`map<K,V>` element/key/value node (`type.literal_element_mismatch` at each offending sub-expression's exact `line:col:width`). Dynamic (`""`) non-literal items and empty literals remain unchecked at this boundary. Explicit return annotations also check `void` functions and methods returning a value and known non-`void` functions/methods executing a bare `return` (`type.return_mismatch`). For constructors (`init`), `return value` is always reported under `type.return_mismatch` because runtime construction discards body return values and returns the instance; bare `return` in `init` is allowed for unannotated or `: void` `init` declarations (and reported when an explicit known non-`void` return annotation is present). Unannotated non-`init` methods remain dynamic at the return boundary. Slice 3 adds strict operator operand checks (`type.operator_mismatch`) on binary `-`, `*`, `/`, `%`, `&`, `|`, `^`, `<<`, `>>` and unary `-`/`~`, plus `+` only when neither operand is known `string` (preserving full-x64 permissive `string + int` concatenation); `bool`, `void`, `any`/`*`, and unknown (`""`) operands are skipped and each offending operand is reported at its own `expr_span` `line:col:width`. Slice 4 adds `is_err`/`not is_err` guard narrowing and short-circuit `&&`/`||` `if`-condition RHS narrowing (`tc_scan_cond`). Slice 5 adds read-only return-type inference for single-parameter named `map_ok`/`and_then` callbacks lacking return annotations (`tc_result_cb_eff_r`/`tc_cb_infer_rtype`): an unannotated callback parameter borrows the receiver's concrete non-`any` `Result<T,E>` element type `T` only inside a temporary parameter type list, body inference requires a terminal top-level value `return` plus homogeneous `tc_expr_kind` return types and closed parameter/global value references, and the inferred return type flows into `map_ok`/`and_then` result types and the `and_then` `Result`-return check. Mutable variable-indirect callbacks, non-linear or `var`-using local-temporary returns (straight-line top-level immutable local `val` returns are inferred since slice 17 via `tc_cb_infer_rtype`), mixed/non-terminal returns, and untracked closures are left dynamic. Slice 6 extends `tc_check_container_lit` (with the enclosing site's mismatch `code` passed in) so `int`/`string`/`bool`/`class` expected nodes receiving a `list`/`map` literal AST emit `<ctx> expects <expected>, got list/map literal` at the literal's exact `expr_span`, closing the `at == ""` heterogeneous-literal gap across initializer, assignment, argument, and return boundaries. Slice 7 adds `tc_narrow_conj_guards` so `&&` guard conjunctions narrow all conjunct variables in `if` then-branches and `while` bodies (loop narrowing saved/restored via `tc_narrow_snapshot`), while `||` then-branches and conjunction `else` branches deliberately stay un-narrowed. Slices 8-9 add `tc_check_missing_return` (`tc_body_guarantees_return`, `tc_body_has_bare_return`) for annotated known non-`void` top-level functions and non-`init` class methods whose bodies are not guaranteed to hit a value `return` on all paths (sequential value `return`s, exhaustive `if`/`elif`/`else` branches, and slice-18 literal `while true` loops whose bodies contain no `break` per `tc_body_has_break`), reporting `type.return_mismatch` at the declaration span while skipping bodies with bare `return` so existing bare-return diagnostics do not duplicate. Immutable `val` aliases of named functions (`val f = cb`, tracked in `g_tc_cb_alias` via `tc_cb_target_name` with backward lookup, self-alias skip, and cycle-bounded multi-hop chains up to 16 hops since slice 16, reset with `g_tc_locals` per function/global check) resolve to the target function for `map_ok`/`and_then` callback parameter, `and_then` return-`Result`, and result-type inference; mutable `var` aliases and dynamic callback targets are not resolved. Slice 11 adds sound `||` `else`-branch inverted disjunct narrowing (`tc_narrow_disj_guards` pushing `[name, 1 - state]` over top-level `||` disjuncts, skipping nested `&&`/non-guard disjuncts), replacing the single-`ng` `else` push without changing non-`||` behavior while leaving `||` then-branches unnarrowed. These checks warn under `--typecheck` and fail compilation under `--typecheck=error`; default builds without `--typecheck` are unchanged. Slice 12 adds `value_or` fallback container-literal checking: in `tc_check_result_call` `value_or` branch when the receiver `T` is known non-`any` and `ft = tc_expr_kind(fallback)` is `""`, `tc_check_container_lit` checks element/key/value shapes (`type.literal_element_mismatch` at offending item spans) and scalar/class-expected list/map literal shapes (`type.argument_mismatch` at the literal span), keeping wildcard `any`/`*` and dynamic receivers clean (`tests/typecheck/vo_lit_bad.lum`/`vo_lit_ok.lum`). Slice 13 extends numeric `for` start/stop bound checking so `fstart == ""` / `fstop == ""` list/map literal bounds call `tc_check_container_lit` against `"int"`, emitting `type.for_bound_mismatch` (`for start`/`for stop expects int, got list/map literal`) at exact literal spans while unannotated/non-literal unknown bounds stay clean (`tests/typecheck/for_lit_bad.lum`/`for_lit_ok.lum`). Slice 14 adds strict builtin string-argument unknown-kind literal coverage: `file_exists`, `read_file`, and `write_text_raw` call `tc_check_container_lit` with expected `"string"` and `type.argument_mismatch` when `at == ""` (in addition to the existing `at != "" and at != "string"` checks), reporting list/map literal shapes at exact literal spans while non-literal dynamic arguments stay clean (`tests/typecheck/bstr_lit_bad.lum`/`bstr_lit_ok.lum`). Slice 15 confirms method-argument (`tc_check_arg_types`) and member/index/id assignment literal paths already call `tc_check_container_lit`, and adds the missing unknown-kind `index` literal fallback in `tc_scan_expr`: map keys use expected `kt` and `type.index_key_mismatch`, list/string indices use expected `"int"` and `type.index_type_mismatch`, both at exact literal `expr_span` positions and leaving dynamic untyped index expressions unflagged (`tests/typecheck/idx_lit_bad.lum`/`idx_lit_ok.lum`). Slice 15 confirms method-argument (`tc_check_arg_types`) and member/index/id assignment literal paths already call `tc_check_container_lit`, and adds the missing unknown-kind `index` literal fallback in `tc_scan_expr`: map keys use expected `kt` and `type.index_key_mismatch`, list/string indices use expected `"int"` and `type.index_type_mismatch`, both at exact literal `expr_span` positions and leaving dynamic untyped index expressions unflagged (`tests/typecheck/idx_lit_bad.lum`/`idx_lit_ok.lum`).

## 4. Generics

### Syntax

```lumono
fn identity<T>(x: T): T { return x }

class Box<T> {
  value: T
  init(value: T) { self.value = value }
}

val n = identity(42)       // T inferred as int
val b = Box<int>(1)        // explicit application
```

Rules:

- Generic parameters declare type parameters on functions and classes.
- Type arguments use `<...>` after the declaration name or class type.
- Inference uses argument types and expected result types; if inference is ambiguous, the user supplies explicit type arguments.
- Runtime representation is erased: `Box<int>` and `Box<string>` use the same class implementation; no reified type checks or casts are promised.
- Generics are invariant (`list<int>` is not assignable to `list<any>` or vice versa) in the initial design. Variance can be studied later.
- Generic constraints are introduced only with interfaces (section 5).

### Alternatives

- **Monomorphization** would improve performance for some targets but requires generic code generation in every backend and conflicts with the runtime-erased model. Not recommended initially.
- **Dynamic-only generics** (treat `T` as `any`) avoids type checking but provides little user value. Not recommended as the final design.
- **No generics** blocks typed containers and `Result<T,E>`. Not recommended once modules/types are approved.


### Generic type-node and erasure implementation plan (Task 58)

Status split (Task 65 update): container and `Result` generic **type-node shapes** plus **top-level user generic functions** `fn identity<T>(x: T): T` are implemented and checked under `--typecheck` (runtime-erased, inference-only calls, direct `T` parameter binding; `g_type_decls` optional 6th tparams field so AST tuple layout and raw module cache are preserved). **Generic classes `class Box<T>` (first bounded slice) are now IMPLEMENTED in Task 75**; explicit `<T>` call-site syntax, generic-class generic bases and generic-class interface conformance lists are still NOT IMPLEMENTED; `T: Iface` type-parameter bounds are implemented in Task 80 and generic classes with a non-generic base are implemented in Task 81. See `### Generic classes (`class<T>`) bounded slice and follow-up plan (Task 75)` below for details. Earlier statement retained in Task 65 notes: Container-parameter binding (`list<T>`, `map<K,V>`, `Result<T,E>` and nested combinations) was added in Task 72 via recursive `tc_gen_unify_nodes` unification over `tc_type_node` patterns (only concrete non-`any` argument nodes bind unbound tparams; unbound tparams still fall back to `any` wildcards so heterogeneous/dynamic arguments never false-warn). Original Phase A–C plan below is kept for history and remaining phases; Task 65 stores tparams in `g_type_decls` instead of a non-cacheable side table and uses `['tparam', name]` nodes (`tc_node_same` name equality, `tc_expr_kind` maps tparam identifiers to dynamic `*` inside bodies for zero operator false positives while concrete wrong returns like `return 123` against `: T` still warn `type.return_mismatch`).

1. **Canonical type-node representation (implemented foundation)**: annotations are parsed into string forms (`[]T` ≡ `list<T>` at any nesting depth) and converted on demand by `tc_type_node(t)` into structural nodes: `["int"]`, `["string"]`, `["bool"]`, `["void"]`, `["any"]` (from `*`), `["class", name]`, `["list", elem]`, `["map", key, val]`, `["result", t, e]`, or `["bad", raw]`. `tc_node_valid` rejects unknown/malformed shapes (`type.unknown_type`), and `tc_node_same` compares structurally with `any`/`*` as a gradual wildcard and class types compared nominally by resolved name. Container string constructors (`"[]" + elem`, `"map<" + k + "," + v + ">"`, `"Result<" + t + ",*>"`) are restricted to checker inference results and always converted back through `tc_type_node` before comparison, never compared by raw string slicing.
2. **Erasure decision**: Lumono generics use **runtime erasure**, never monomorphization in phase 1. At runtime a `list<int>` and `list<string>` are the same list representation, a `map<string, int>` and `map<string, string>` the same map representation, and `Result<int, E>` is the ordinary dynamic `Result` class instance (`ok`/`value`/`error` fields from `lib/result.lum`). Annotations emit no runtime type checks, tags, or vtables, so `--typecheck` never changes executable bytes relative to a default compile of the same source (pinned by tests). Monomorphization is explicitly rejected for phase 1 because it would duplicate function/class code in every AST/IR backend (`x_*`, `y_*`, `arm_*`, x64) and break self-host simplicity.
3. **Checked generic-shape rules (implemented slices)**: expected-type checking flows from function return annotations, parameter types, local/global initializers, field/member assignments, and literal shapes into `tc_check_container_lit` (nested `list<T>`/`map<K,V>` literal element/key/value checks) and `Result<T,E>` `ok`/`err`/`map_ok`/`and_then`/`value_or` typing. Slice 19 (Task 58) closes the remaining `ok` inner-literal escape: `ok(arg)` with `tc_expr_kind(arg) == ""` previously produced `Result<*,*>` whose wildcard payload matched any expected `Result<T,E>` and skipped `tc_check_container_lit` because outer `at != ""`. `tc_check_result_ok_arg` now checks `arg` against concrete `T` (`et[1]` valid and non-`any`) at all seven expected-type boundaries, reporting only statically-known inner item mismatches (`type.literal_element_mismatch` at exact item `expr_span`, or enclosing `code` for a list/map literal given where `T` is scalar/class) and leaving dynamic `ok(dyn)` calls untouched.
4. **Path to user type parameters (future, gated)**:
   - Phase A (parser/type AST only, behind `--typecheck`): extend `fn` and `class` headers to accept `<T, U>` parameter lists into an explicit `type_params` field on declaration AST nodes (empty by default so existing AST indices are untouched — or stored in a side table `g_decl_tparams` keyed by declaration node identity to preserve all AST node indices and legacy lowering!). Storing type parameters in a side table is mandatory so AST tuple layout never changes for default codegen.
   - Phase B (scoped type-param nodes): extend `tc_type_node` to resolve identifiers bound in a function/class type-parameter scope (`g_tc_tparams` stack pushed per declaration check, never global-leaked) to `["tparam", name]` nodes; `tc_node_same` treats `["tparam", name]` as equal only to the same parameter of the same declaration (invariant, no implicit capture between unrelated declarations). Inside a generic body `T` behaves like `any` for concrete runtime operations (no arithmetic/indexing unless constrained later) except passing `x: T` through to returns/fields of `T` position.
   - Phase C (call-site inference): at `f(arg)` calls where `f` declares `type_params`, bind each `Ti` from argument `tc_expr_kind` nodes that are non-empty and non-`any` (unbound `Ti` defaults to `any`/`*` with **no warning**, never inventing a constraint), substitute `tparam` occurrences in annotated parameter/return nodes via a substitution map, and run ordinary `tc_same` argument/assignment checks only on concretely bound parameters. Class `Box<T>` constructor inference binds `T` from `init` parameter annotations matching `T` positions.
   - Explicitly out of scope until separately designed: variance (`in`/`out`), higher-kinded types, reified `is T`/`as T` runtime checks, and `float` builtin support.

## 5. Interfaces and Traits

Lumono needs a way to express method contracts without multiple inheritance.

Proposed nominal interfaces:

```lumono
interface Printable {
  fn to_string(): string
}

class Dog: Animal, Printable {
  fn to_string(): string { return self.name }
}
```

Design decisions:

- A class has at most one class base; additional names in the class header are interfaces.
- Interfaces are nominal, not structural, in the first version. A class must explicitly list an interface.
- Interfaces contain method signatures only initially; default methods and properties are deferred.
- Generic constraints can reference interfaces:

```lumono
fn print_any<T: Printable>(x: T) { print(x.to_string()) }
```

- No operator overloading is added with interfaces.

**Alternative:** structural protocols would avoid explicit implementation declarations and fit dynamic languages better, but method-name matching, accidental conformance, and diagnostics are harder. They can be reconsidered after nominal interfaces are tested.


### Nominal interface phase-1 specification (Task 58 design; Slice I1 + conformance checking implemented in Task 66)

Implementation status (Task 66): Slice I1 and the conformance half of I2 are **implemented** — `interface` is in `kw_in`, module-local `interface` signature declarations, class header conformance lists, strict non-wildcard method signature conformance checks (`type.interface_mismatch`) and cache-serialized `g_type_decls` `"iface"`/`"cls_ifaces"` entries (validated by `mc_valid_ty_entry`) are implemented and tested. **Not implemented yet**: interface-typed value annotations (`x: Printable`), `export interface` / cross-module interface imports, interface inheritance, interface inheritance constraints on generics. Original spec kept below for reference (note: `export interface` and forward interface references are not in this first slice; interfaces are module-local and must be declared before class header use): Compatibility note: `interface` does not occur as an identifier in any `tests/**/*.lum` or `examples/**/*.lum` file (only inside string literals/messages in `lumoc.lum`), so reserving the keyword `interface` has zero repository test/fixture breakage once a feature gate is added.

1. **Declaration syntax** (parser not yet implemented):
   ```lumono
   interface Named {
     fn name(): string
     fn describe(prefix: string): string
   }
   ```
   - Bodies are forbidden inside interface declarations (`fn ... { ... }` inside `interface` is a parse error). Fields, `init`/constructors, `const`, operators, and default method bodies are not allowed in phase 1.
   - Method names must be unique within one interface (duplicate signature -> parse/declaration error).
2. **Class header and conformance syntax**:
   - `class Dog: Animal, Printable, Serializable { ... }` — at most **one class base**, and if present it must be the **first** name after `:` (deterministic order rule, avoids order-dependent resolution); remaining names must resolve to declared interfaces (unknown interface name -> declaration error). A class with only interfaces writes `class Dog: Printable { ... }` (resolution checks the declared symbol table: if the sole name after `:` resolves to an interface, it is an interface; class bases and interfaces live in separate symbol namespaces and sharing a name between a class and an interface is rejected).
   - Conformance is **nominal**: a class satisfies `I` only if `I` appears (or a superclass listed it) in its explicit conformance list — never by accident of method names. Duplicate interface in one header or already inherited from class base is a declaration error.
   - Interface inheritance (`interface A: B`) is deferred to keep phase-1 conformance transitive closure trivial (only superclass chain lookup, depth-bounded by class inheritance depth).
3. **Method matching rules** (checked at the class declaration):
   - Every method signature `fn m(p1: T1, ...): R` in `I` must be implemented by a class method (in the class itself or inherited from its class base) with the **same name**, **same arity** (parameter count must equal), and **exactly matching parameter type nodes and return type node** under `tc_type_node`/`tc_node_same` after resolving module-local class names, **excluding `any` wildcard matching for declared interface signatures**: require structural node equality with `any` equal only to `any` (so an interface `fn m(x: string): string` is not satisfied by `fn m(x): string` — untyped parameters are implicit `any` and would silently bypass the contract).
   - Constructors (`init`) never satisfy interface methods. Interface methods are instance methods (no static interface methods).
   - Failure to implement, wrong arity, or mismatched parameter/return types reports a future dedicated diagnostic code `type.interface_mismatch` (warn under `--typecheck`, error under `--typecheck=error`, exact interface-name or offending-method span). Default non-`--typecheck` compiles remain dynamic and unaffected (conformance declarations without `--typecheck` still parse and lower away with zero runtime metadata/vtable emission — method calls remain ordinary dynamic `mcall` dispatch on Lumono classes!).
4. **Type-position use and boundaries**:
   - An interface name may appear in type annotations (`x: Printable`, `list<Printable>`) represented by a `tc_type_node` node `["interface", name]`.
   - Assignment/passing a class instance `c` to `x: Printable` is allowed only when `c`'s class nominally conforms to `Printable` (or the static type is already `Printable` or `any`/unannotated). Interface-typed values support member method calls `x.to_string()` returning the interface signature return type; passing an interface value to a parameter expecting a concrete unrelated class type warns (`type.argument_mismatch`).
   - `T: Interface` generic parameter constraints are **deferred until P0-3 user type parameters** (Task 58 section above) exist. Operator overloading, multiple class inheritance, interface fields, and structural (duck-typed) conformance remain non-goals for phase 1.
5. **Implementation slices when approved**:
   - Slice I1: parser + AST side-table representation of interfaces (`g_interfaces` list of `{name, methods}` side entries keyed by source path + name, no AST tuple shape changes for classes/functions), symbol table, parse negatives. Reserved-keyword gate review before adding to `kw_in`.
   - Slice I2: `--typecheck` conformance checker (`type.interface_mismatch`) at class declarations plus `tc_type_node` `["interface", ...]` support and annotation-only tests (zero executable byte change).
   - Slice I3: interface-typed member call return-kind lookup and assignment compatibility checks (`type.assignment_mismatch`/`type.argument_mismatch`) with cross-module nominal lookup fixtures.

## 6. Classes, Inheritance, and Nullability

- Single class inheritance remains; parent fields/methods are flattened by the runtime as today.
- A subclass must satisfy the declared parent method signatures; method overrides must be compatible.
- `self` has the class type; `super` refers to the parent type in the checked class body.
- Generic classes may be extended and instantiated; type arguments must match.
- There is no general nullable type. Do not add `T?` until the error-handling and missing-value design is approved.
- `map.get`/missing values must be standardized at the semantic level before the checker assigns them a guaranteed type.

## 7. Gradual Boundaries and Soundness

The erased model is intentionally best-effort at dynamic boundaries:

```lumono
fn add_one(x: int): int { return x + 1 }

fn call_dynamic(f, x) { return f(x) }   // unchecked dynamic call
```

- `any` is an unchecked boundary. A dynamic value passed to a checked function is not automatically runtime-checked in the first stage.
- No runtime type tags are added for generics or annotations.
- If runtime checks are needed later, they should be an explicit option with documented cost, not a hidden semantic change. They would also need a common runtime type-tag contract across all backends.
- The checker must still reject violations visible statically; it must not advertise soundness it cannot guarantee.

## 8. Diagnostics

Type errors should include:

1. file path and source location (start/end position when spans become available),
2. error code, e.g. `type.mismatch`,
3. problem statement,
4. expected and actual types,
5. a short action or example when useful.

Example:

```text
compile error [type.mismatch] at src/main.lum:10:12:
  argument 1 of add_one expects int, got string
  hint: convert with str() or change the declaration
```

Current typecheck diagnostics carry `line:col:width` spans (statement-start column plus expression span width for expression checks, declaration spans for signature checks), and native `--diagnostics=json` emits `line`, `column`, and additive `width`. Stable codes include `type.return_mismatch`, `type.argument_mismatch`, `type.local_initializer_mismatch`, `type.initializer_mismatch`, `type.assignment_mismatch`, `type.literal_element_mismatch`, `type.operator_mismatch`, `type.unknown_type`, and container/index/override/member codes.

## 9. Compatibility and Rollout

To avoid breaking the existing dynamic language and self-host:

- Stage 0: add structured type metadata to the AST without enforcing it.
- Stage 1: warn on invalid annotated declarations (`--typecheck` currently implements the first subset).
- Stage 2: reject invalid annotated code in checked files; unannotated code keeps current behavior.
- Stage 3: enable by default for typed declarations after the examples/regression suite is updated.
- The simulator/interpreter and all native backends must stay on the same frontend; annotations remain erased.
- The Windows x64 self-host compiler is an acceptance gate: it must still compile itself byte-identically after each stage.
- Keep the existing permissive runtime behavior for legacy untyped code; do not silently change `string + int` semantics without an explicit migration decision.

## 10. Test Plan

For each rule add:

- positive tests showing annotation-satisfying programs;
- negative tests with exact diagnostic assertions;
- tests for `any` boundaries and legacy untyped code;
- tests for classes/inheritance and generic inference;
- tests that run on the shared frontend but do not require target-specific runtime changes;
- examples/templates and a machine-readable feature record;
- regression and self-host fixed-point checks.

Minimum initial negative cases: argument mismatch, return mismatch, invalid operator, wrong container element type, unknown type name, invalid generic arity, bad interface implementation, and unsupported nested-container runtime claim.

## 11. Implementation Cost and Order

| Stage | Scope | Main cost | Dependency |
|---|---|---|---|
| TS-0 | AST type nodes, spans, annotation parser; warnings only | parser/AST changes, diagnostics | **PARTIAL**: annotation text is parsed/stored; AST type nodes and spans pending |
| TS-1 | primitive/local type checking; checked signatures; warnings | frontend checker, tests | **PARTIAL**: `--typecheck` covers basic return/argument/global-initializer warnings |
| TS-2 | generics and type inference; erased runtime | checker, module visibility | TS-1 and module system |
| TS-3 | interfaces/parent checks; warnings then errors | class checker | TS-2 |
| TS-4 | typed `Result`/`Option` integration | error handling design | **PARTIAL**: `Result<T,E>` typecheck-only nodes and `lib/result.lum` helper contracts implemented (tests `tests/typecheck/result_ok.lum`/`result_bad.lum`, plus unannotated named callback return inference and `is_err`/`&&`/`||` guard narrowing in `cb_infer_ok.lum`/`cb_infer_bad.lum` and `result_guard_ok.lum`/`result_guard_bad.lum`); mutable variable-indirect callback inference (multi-hop immutable `val` done in slice 16) and `Option<T>` deferred |

This is a large frontend project. It is not approved for implementation by this document; the stages above are the recommended increments for review.

### Exported interfaces and cross-module visibility (Task 82)

**Implemented slice**:

1. **Syntax and storage**: `export` may prefix `interface` in entry and module scope. Interface declarations record owner and export state in a 5th field `["iface", name, msigs, line, [owner_mod_id, exported]]`; `mc_valid_ty_entry` accepts the legacy 4-field and the new 5-field shape, so raw-AST module caches round-trip and validate it.
2. **Export mapping**: exported interface names join the module export table **unrenamed** (interface declarations are never module-renamed), so `import { Iface } from "./m.lum"` and namespace-qualified class headers (`class C: m.Iface`) resolve; duplicate-export detection covers interfaces and `mod_export_sigs` keeps skipping them because interfaces emit no runtime declaration.
3. **Deferred class-header conformance**: `resolve_deferred_iface_headers(fs)` runs in `frontend_finish_renamed` before `cls_collect`. A class parent that resolves to a declared interface (forward-declared in the same module, imported by name, or namespace-qualified) becomes a `cls_ifaces` conformance entry with the runtime parent cleared, so `tc_check_interfaces` validates it and codegen emits no bogus base; a parent interface that is not visible to the class's module is a clear compile error instead of the previous `undefined variable` failure.
4. **Visibility**: `iface_visible_to(name, ref_mod_id)` accepts same-module interfaces, exported interfaces and legacy entries without owner info. `tc_check_iface_visibility()` runs from `tc_program` over `fn`/`method`/`field`/`var` declaration type texts and interface method signatures and reports `type.interface_not_exported` for cross-module private interfaces; referencing module ids come from the existing `__m<id>_` rename prefix.

**Remaining work**: interface inheritance, visibility checks for `local` annotations and local function signatures (unrenamed, so no module attribution), interface type arguments in conformance lists, and `list<Iface>` element inference beyond concrete static types.

### Generic classes (`class<T>`) bounded slice and follow-up plan (Task 75)

**Task 75 implemented slice (runtime-erased, type-position type arguments + inference-only constructors)**:

1. **Declaration and storage**: `class Box<T>` / `class Pair<A, B>` at top level parses `<...>` identifier tparam lists after `class Name` (previously `expect("{")` rejected `<`, so zero previously valid programs change parsing). Rejects duplicate tparam names and empty `<>` with `parse error:`. Type parameters are stored in `g_type_decls` entry `["cls_tparams", cname, ctparams, cline]` (4 fields, validated by `mc_valid_ty_entry`, class name mapped by module rename via `mod_own_get`, tparam list untouched). **AST layout and runtime erasure**: class AST stays `["class", name, parent, fields, methods]` and codegen builds one ordinary dynamic class (field slots hold any runtime value; methods execute normally). Generic and non-generic instances of `Box` share the same runtime class representation — no monomorphization, no vtable/type-argument emission.
2. **Type arguments and `gclass` nodes**: annotations `Box<int>` or `Pair<int, string>` already parse via `take_type_text`. `tc_type_node` parses `Base<...>` when `tc_find_cls_tparams(base) != NUL` into `["gclass", base, arg_nodes]` (arity mismatch or unknown tparam base -> `["bad", t]` -> `type.unknown_type`); bare generic class name maps to erased `["gclass", t, []]` (empty arg list = erased wildcard matching any instantiation of the same class in `tc_node_same`; `tc_node_valid` checks all arg nodes; `tc_node_type_str` renders back). `gclass` is a distinct node kind from nominal non-generic `["class", name]` so generic and non-generic class types never silently equate.
3. **Constructor type inference (`Box(5)`) and member substitution**: constructor calls remain inference-only (`Box(5)`). `tc_gclass_ctor_tvals` unifies `init` parameter annotations (with class tparams in scope) against argument `tc_expr_kind` kinds and `tc_gclass_ctor_type_str` returns instantiation string `"Box<int,...>"` (unbound tparams become `"*"` wildcard). At receivers whose type is a `gclass` instance, `tc_base_cls_name(bt)` resolves field/method lookup on base class `B` while `tc_member_type_sub`/`tc_member_type_sub_list` substitutes class tparams into field types and method param/return annotations via `tc_gen_subst_list` (using existing `tc_node_same` structural equality without new unsound wildcards). Inside generic class method/field bodies, `g_tc_tparams` is bound to the class tparams (set before method annotation and missing-return checks as well as field annotation checks and method body scans), so `T` annotations are valid and `tc_eff_expr_type` treats tparam-typed values dynamically for operator safety while concrete wrong returns (`return 123` against `: T`) still warn `type.return_mismatch`.

### Type-parameter bounds `T: Iface` bounded slice (Task 80)

**Implemented slice (parse + cache-safe storage + `--typecheck` conformance)**:

1. **Syntax**: an optional `: IfaceName` (dotted path accepted) may follow each type parameter of a top-level generic function or generic class: `fn describe<T: Printable>(x: T): string`, `class Holder<T: Printable>`, `class Pair<T: I, U: J>`. In `fn` headers a bound must be followed by `,` or `>` (otherwise `parse error: generic parameter bound must be followed by , or >`) and a missing bound name is `parse error: generic parameter bound expects an interface name`. In class headers `:` starts a bound only when a bounded token scan (`tparam_bound_scan_ok`, 512-token guard) after the bound path reaches `>` before `{`, so existing `class B<T>: P {` and `class B<T>: P, Q {` headers keep their deferred base / interface-list parse errors and a bound can be combined with a base header (`class B<T: I>: P {`).
2. **Storage (cache-safe)**: bounds are a parallel string list appended only when at least one bound is non-empty, `["fn", name, ptypes, rtype, fline, tparams, tbounds]` and `["cls_tparams", cname, ctparams, cline, cbounds]`, so bound-free generics keep byte-identical previous entries and default compilation is unchanged. `mc_valid_ty_entry` accepts the 7-field `fn` and 5-field `cls_tparams` shapes and requires `len(bounds) == len(tparams)`, so raw-AST module caches round-trip and validate; interface declarations are never module-renamed, so bound names need no module mapping.
3. **Checking** (only under `--typecheck` / `--typecheck=error`): `tc_program_tparam_bounds()` runs from `tc_program` and reports `type.bound_unknown` once per unknown bound name per declaration (order-independent, so forward-referenced and imported interfaces resolve) plus `type.bound_mismatch` for every `gclass` type argument appearing in any `g_type_decls` type text (fn/method params and returns, fields, globals, locals). `tc_check_tparam_bounds(...)` reports `type.bound_mismatch` at generic function call sites and generic class constructor call sites in `tc_scan_expr` using the already inferred `tvals`; `tc_expr_kind` never reports, so each site reports at most once. Conformance is the nominal Task 76 rule via `tc_type_compat_to_expected` (`cls_ifaces` plus superclass chain), so interface-typed arguments, conforming classes and inherited conformance satisfy a bound while primitives, containers and non-conforming classes do not. Type-parameter, `*`, unknown (`bad`) and empty arguments are skipped, so untyped and dynamic code gets zero new diagnostics.

**Remaining bound work**: multiple bounds per parameter and `where` clauses, bounds that are not a single declared interface (dotted bound paths currently diagnose as `type.bound_unknown` because interface declarations are never module-renamed), bounds on generic-class base/interface lists (still deferred in the parser), and bound-aware member access on bounded type parameters.

### Generic classes with a non-generic base (Task 81)

**Implemented slice**:

1. **Parser**: `class C<T>: Base` is accepted when `Base` does not resolve to a declared generic class; a base that already resolves to a generic class is rejected with `parse error: generic classes do not support a generic class base in phase 1`. Generic-class interface lists stay deferred (`generic class interface lists are deferred in phase 1`), so `class C<T>: I` and `class C<T>: Base, I` keep their existing errors, and a bound can be combined with a base (`class C<T: I>: Base`).
2. **Typecheck guard**: `tc_check_generic_bases()` walks every `cls_tparams` declaration, resolves the class parent through `cls_find` and reports `type.generic_base_unsupported` when the resolved parent is itself generic, covering forward-declared and module-qualified generic bases that the parser cannot resolve yet. Default no-flag compilation stays unchanged because erasure keeps the runtime behavior well defined; only the static model is incomplete.
3. **Conformance precision**: `tc_type_compat_to_expected` resolves `gclass` receivers to their base class name before the nominal conformance walk, so a generic class that inherits interface conformance from a non-generic base satisfies interface-typed value positions and Task 80 `T: Iface` bounds; non-conforming generic classes still fail.
4. **Constructor override rule**: `tc_check_override` no longer compares `init` signatures. Constructors are not virtual overrides (a subclass `init` may add parameters and chain through `super.init(...)`), and the previous arity/type comparison produced a false positive for every subclass constructor that extends its base signature; this was verified as pre-existing behavior on non-generic classes before this slice. Override checks for all other methods are unchanged.

**Remaining work**: generic bases (`class C<T>: Base<U>`), generic-class interface conformance lists, and bound-aware inherited member substitution for generic bases.

**Remaining P0-3 follow-up plan (bounded slices)**:

- **Generic class inheritance and interface conformance lists**: a **non-generic** base class is implemented in Task 81 (see `### Generic classes with a non-generic base (Task 81)` below). Remaining work is generic bases (`class C<T>: Base<U>` has no syntax to bind base type arguments, so a resolvable generic base is rejected at parse time and a forward or module-qualified generic base reports `type.generic_base_unsupported` under `--typecheck`) and generic-class interface conformance lists, which still need interface type arguments `I<T>` in conformance lists (defer until an explicit `Interface<...>` type node design exists).
- **Explicit `<T>` call/constructor type arguments (`identity<int>(5)`, `Box<int>(5)`)**: disambiguation rule must never re-parse `a < b > (c)` comparisons for non-generic identifiers. Safe rule: only attempt `<...>` explicit type-argument parsing when callee identifier resolves to a **known generic function or generic class name** (`tc_find_fn_decl` with `len >= 6` / `tc_find_cls_tparams`) AND tokens inside `<...>` pass a strict type-token lookahead (identifiers, commas, dots, `<`, `>`, `[`, `]`, `>>` — no arithmetic operators, semicolons, or literals) immediately followed by `(`. Store explicit targs in a cache-serializable representation (either desugaring into an explicit-typing helper node only when cache serializes all node lists, or recording in `g_type_decls` metadata per call index — must test raw-AST module cache hits so explicit targs never get dropped on cache hit).
- **Bounds `T: Iface`**: implemented in Task 80 (see `### Type-parameter bounds `T: Iface` bounded slice (Task 80)` above). Remaining bound work: multiple bounds per parameter and `where` clauses, bounds that are not a single declared interface, bounds on generic-class base/interface lists, and bound-aware member access on bounded type parameters.
