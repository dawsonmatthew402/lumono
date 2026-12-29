# Language Feature Package Template

Used when delivering a language feature to package "implementation + examples + specification + verification" together. The template itself contains no fake syntax examples; for complete reference packages of implemented features, see `examples/features/` (for example `examples/features/functions/`).

## Standard Directory

```text
<feature-id>/
  feature_manifest.json
  basic.lum
  basic.out
  practical.lum
  practical.out
  complex.lum
  complex.out
  error.fail.lum
  error.err
  check_feature_package.py
```

- `basic.lum`: minimal runnable usage
- `practical.lum`: complete usage with practical meaning
- `complex.lum`: combined scenario
- `error.fail.lum` + `error.err`: incorrect usage and expected error
- `feature_manifest.json`: machine-readable manifest, fields per `feature_manifest.template.json`
- `check_feature_package.py`: validation script copied from this directory, checks this package directly

## Delivery Steps

1. Choose an adjacent feature from `examples/features/` as a structural reference.
2. Write real `.lum` examples, all compiled by the current `lumoc.exe`.
3. If the error is a runtime error, `error.err` should hold the actual error text; the validation script supports both compile-time and runtime errors.
4. Run:
   ```bat
   python check_feature_package.py <本目录>
   ```
5. Update the documentation that is actually affected, and register in `spec/features.json`.
6. Run the full regression:
   ```bat
   python tests\run_examples.py
   python tests\run_tests.py
   ```

## Constraints

- Do not use unimplemented syntax.
- Do not write planned features as runnable examples.
- Do not change the language design to accommodate examples.
- Status must be explicit: `implemented` / `partial` / `planned`.
- References: `LEARNING_COST.md`, `LUMONO_SPEC.md`, `spec/features.json`.
