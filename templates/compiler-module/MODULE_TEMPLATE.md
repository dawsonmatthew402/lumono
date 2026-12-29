# <Module Name> Module Contract

## Status

- Status: `<implemented | partial | planned>`
- Owner files / code anchors: `<lumoc.lum functions or path>`
- Last verified: `<date + command>`

## Responsibilities

<what this module alone is responsible for; explicitly state what it is not responsible for.>

## Input

- Type: `<AST | tokens | source string | CFG list | machine state>`
- Shape: `<fields/node structure/constraints>`
- Preconditions: `<conditions that must be met before calling>`

## Output

- Type: `<AST | CFG | token list | diagnostics | machine code | file>`
- Shape: `<structure/fields>`
- Failure behavior: `<error messages, return codes, whether partial results are preserved>`

## Inter-module Interface

| Caller | Interface | Return/side effects |
|---|---|---|
| `<Lexer/Parser/...>` | `<function signature>` | `<result>` |

## Minimal Implementation Example

```lumono
fn example_interface(input) {
  // 必须是当前可编译的 Lumono 语法；如果模块尚未实现，标记 planned 并不要放入可运行示例。
  return input
}
```

## Test Sample

- Runnable sample: `<path to .lum>`
- Command:
  ```bat
  lumoc.exe <sample.lum> tests\_build\sample.exe runtime.lum
  tests\_build\sample.exe
  ```
- Expected output: `<exact output>`
- Error-path test: `<path / expected error>`

## Integration Checklist

- [ ] Caller updated
- [ ] Success-path test passes
- [ ] Error-path test passes
- [ ] Self-hosting fixed point has not regressed
- [ ] Documentation sync complete (only change affected documents)

## Known Limitations

<explicitly unsupported features and reasons; do not use comments to pretend something is implemented.>

## Documentation Sync

<files actually affected among LANGUAGE_SPEC / GRAMMAR / TYPE_SYSTEM / SEMANTICS / STANDARD_LIBRARY / AI_GUIDE; write none if unaffected>
