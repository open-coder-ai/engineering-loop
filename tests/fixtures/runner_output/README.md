# Runner output samples

Each file is one run's console output, read by `tests/test_verify_runner_lines.py`. Scratch paths are replaced by
`/work`.

| Folder | Where it came from |
| --- | --- |
| `phpunit/` | PHPUnit 9.6.17 (Ubuntu package), run on two-test classes, on 2026-12-22 |
| `ctest/` | CTest 3.28.3, projects whose tests are `true` and `false`; disabled and skipped through test properties |
| `minitest/` | Minitest 5.20.0 on Ruby 3.3.6, `--seed 1` |
| `exunit/` | ExUnit on Elixir 1.14.0, `seed: 1` |
| `go/` | `go test -v` of go1.27.5 |
| `bats/` | Bats 1.10.0, `bats --tap` |
| `xctest/` | Not run here (no Swift toolchain). `pass`, `pass-with-skip` and `fail` follow the expected output of swift-corelibs-xctest's functional tests (`TestCaseLifecycle`, `SkippingTestCase`, `SingleFailingTestCase`) with times filled in; `nothing` is the same line with a count of 0, written by hand |
