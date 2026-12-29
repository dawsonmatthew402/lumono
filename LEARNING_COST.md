# Low Learning Cost — Lumono Design Gate

Lumono targets both human developers and AI agents. Before adding or modifying a language feature, you must first demonstrate that it reduces rather than increases overall learning and usage cost.

## Ten Principles

1. Minimize the number of core keywords and grammar rules.
2. Keep syntax, naming, types, and standard-library behavior consistent.
3. Prefer mature, intuitive designs from mainstream languages.
4. Support progressive learning; basic programs must not require advanced features.
5. Prefer type inference; add explicit types on demand.
6. Avoid unnecessary syntactic sugar, special rules, and implicit behavior.
7. Every new feature must be evaluated for learning, implementation, maintenance, and token cost.
8. Clear semantics take priority over minimum character count.
9. Error messages must be clear and actionable.
10. New features must provide concise examples and a machine-readable specification.

## Decision Rules

Before adding a feature, check these in order:

1. Can existing syntax, type inference, standard library, or compiler mechanisms express the same requirement?
2. Can it be expressed without introducing new keywords, new precedence rules, or new implicit behavior?
3. Is the new rule consistent with existing syntax/types/standard library?
4. Would it complicate basic programs or force beginners to understand advanced concepts?
5. Are the learning, implementation, maintenance, and token costs lower than the benefit?
6. Does it have clear, testable error semantics?

If any check fails, prefer reusing existing mechanisms; if the benefit is insufficient, defer or reject the feature and record the decision and alternatives in `spec/features.json`.

## Cost Dimensions and Scale

Use a 1–5 scale:

- **Learning**: the number of additional rules humans and agents must understand.
- **Implementation**: the scope of changes across the frontend, IR, multiple backends, runtime, and tests.
- **Maintenance**: the long-term semantic, documentation, and regression scope that must remain consistent.
- **Token**: the average expression cost in examples, specifications, prompts, and error explanations.

1 = very low, 3 = medium, 5 = very high.

## Current Feature Review

| Feature | Learning | Implementation | Maintenance | Token | Verdict |
|---|---:|---:|---:|---:|---|
| `var` / `val` / `const` and assignment | 1 | 1 | 1 | 1 | Keep; `val` is the preferred immutable form, `const` is an existing alias |
| Integers, booleans, arithmetic/comparison/logical/bitwise operators | 1 | 1 | 1 | 1 | Keep; follow mainstream semantics |
| `fn`, parameters, `return` | 1 | 2 | 1 | 1 | Keep; parameter types can be inferred |
| `if/elif/else`, `while` | 1 | 1 | 1 | 1 | Keep |
| Numeric `for` and `for-in` | 2 | 2 | 2 | 2 | Keep; semantics must be documented in the spec |
| `print` | 1 | 1 | 1 | 1 | Keep; uniform output format |
| String literals, `+` concatenation, `len`, `str()` | 2 | 2 | 2 | 2 | Keep; behavior stays consistent with interpolation |
| String interpolation `${...}` | 2 | 2 | 2 | 2 | Implemented; keep; new string features must be consistent with `+`/`str()` |
| Compound assignment `+=` et al. | 2 | 2 | 2 | 2 | Implemented; keep; do not add further assignment forms |
| list literals, indexing, `push`, `len` | 2 | 3 | 2 | 2 | Keep; a complete standard library is not a current goal |
| map literals, indexing, `has/get/keys` | 2 | 4 | 3 | 3 | Keep the core; full semantics and nesting to be assessed later |
| class, fields, methods, inheritance, `super` | 3 | 4 | 3 | 3 | Keep; advanced feature |
| Closures and function values | 4 | 4 | 4 | 3 | Keep; advanced feature |
| GC / memory management | 1 | 4 | 3 | 1 | Users do not write explicit memory-management code |
| Explicit type annotations | 3 | 2 | 3 | 2 | Partially supported; use as needed, not mandatory |
| `float`, `any` | 2 | 3 | 3 | 2 | Not currently in core; wait for real demand |
| Destructuring, operator overloading, and other syntactic sugar | 2 | 2 | 3 | 2 | Defer; reuse existing expressions first |
| modules/import, exceptions, macros | 3–5 | 4–5 | 4–5 | 3–5 | Require a separate project and full cost review |

This table is a review summary; machine-readable feature status, examples, and costs are authoritative in `spec/features.json`.

## New Feature Submission Template

Add a record to `features` in `spec/features.json`:

```json
{
  "id": "unique_snake_case_id",
  "name": "人类可读名称",
  "level": "core | advanced",
  "status": "implemented | partial | proposed",
  "syntax": "最小语法摘要",
  "example": "可直接运行的最小示例",
  "semantics": "人类可读的精确语义",
  "cost": {
    "learning": 1,
    "implementation": 1,
    "maintenance": 1,
    "token": 1
  },
  "replaces_or_reuses": "复用的现有机制，或明确写 none",
  "notes": "边界、限制与验证范围"
}
```

Also submit:

- A directly runnable feature example package (the `basic/practical/complex/error` categories, under `examples/features/<feature>/`)
- The corresponding reusable template (language feature package / compiler module / single-file library template)
- A description of the core compiler module's responsibilities, inputs/outputs, interfaces, and test sample (if applicable)
- Normal-path and error-path tests
- Updates to compiler error messages (if applicable)
- Synchronized updates to the actually affected human docs (`LANGUAGE_SPEC.md`, `GRAMMAR.md`, `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `AI_GUIDE.md`), `AGENTS.md`, and the machine-readable spec `spec/features.json`
- Run `python tests\run_examples.py`, `python templates\check_templates.py`, and `python tests\run_tests.py`

## Error Message Contract

Language errors should include as many of the following as possible:

1. Location: file and line number (compiler chain) or execution location (interpreter chain).
2. Problem: what happened.
3. Expected vs. actual: for example, `expects i, got s`.
4. Next step: how to fix it, or which feature to consult.

Example (keep the existing format):

```text
compile error: type mismatch: argument 1 of greet expects s, got i (line 10)
```

Do not replace a locatable problem with a vague `invalid syntax`.

## Agent Workflow

Before implementing any new language feature:

1. Read `AGENTS.md`, `LEARNING_COST.md`, and `spec/features.json`.
2. Search existing mechanisms first; only propose after confirming they cannot be reused.
3. Fill in the cost assessment and minimal example.
4. If the benefit is insufficient or the cost is too high, record it as deferred/rejected; do not implement.
5. After passing the gate, add tests and the specification first, then change the backend; keep the self-host fixed point and all regression tests passing.
