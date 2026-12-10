# Spec feature: CSV delimiter

- Source: the user's request · Date: 2026-12-09
- Production repo: example/exporter · Branch: loop/csv-delimiter

## Goal
Let a caller of `export_rows` choose the delimiter, so a semicolon file opens in locales that use one.

## Requirements
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When `export_rows` is called with `delimiter=";"`, every cell is joined by `;` | unit |
| R2 | Unchanged: with no delimiter given, rows are joined by `,` as today | unit |

## Not doing
- Quoting of cells that contain the delimiter.

## Size
quick · one function and its test
