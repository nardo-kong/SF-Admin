# RBP Permission workbook pipeline

The permission workbook is generated from the captured snapshot in four pure steps:

```
capture.py   →  model.py   →  sheets.py   →  xlsx.py
(SF OData)       (JSON model)   (sheet specs)   (zero-dep writer)
```

All code lives in `app/configuration/rbp/`.

## Layers

| Module | Role |
|---|---|
| `rbp/capture.py` | The only module doing network I/O. Fetches `DynamicGroup`, `DynamicGroupDefinition`, `getUsersByDynamicGroup`, `RBPRole?$expand=permissions,rules`, `RBPRule?$expand=accessGroups,targetGroups`, the `User` displayName sweep and `getPermissionMetadata?locale='en_GB'`. Everything is stored in the version's `raw.json`. |
| `rbp/labels.py` | Parses the `getPermissionMetadata` XML into the label index (section / permission / sub / group / entity). |
| `rbp/model.py` | Pure: `raw → model` (`groups`, `roles`, `catalog`, `coverage`). Same shape the sf-odata CLI builds (v47/v48). |
| `rbp/sheets.py` | Pure: model → the four Excel sheets (`Permission Group`, `Permission ROLE`, `Permission Setting`, `Metadata`) and the browser sheet payloads. |
| `rbp/xlsx.py` | Zero-dependency XLSX writer, ported from `sf-odata/scripts/lib/xlsx.js`. Sparse cells: the Permission Setting sheet is 2,400 × ~6,450 but only ~110k cells are written. |

## Guarantees

* **Immutable per version.** `raw.json` is captured once; `snapshot.json` (the model),
  `permission.xlsx` and the UI sheets are all derived from it.
* **Excel parity.** Rendering the golden model reproduces the sf-odata CLI workbook
  cell for cell — `tests/test_rbp_port.py::test_golden_workbook_parity` compares
  against `tests/fixtures/rbp-golden.xlsx` (fixtures: `rbp-golden-model.json.gz`).
* **UI = Excel.** `workbook.py` and the router read the same `rbp/sheets.py` builders.
* **No PDF-derived data.** Every value comes from the SF OData APIs (or from static
  code maps that only mirror `$metadata` labels, e.g. `ENTITY_LABELS`).
* **Deterministic ordering.** Roles are sorted with an ICU-root-compatible collation
  (`model.collate_key`, same order as JS `localeCompare` on macOS/Linux). Catalogue rows
  sort by `type|section|permission`; rows that tie on all three are tie-broken by
  level-3 / level-4 / sub / key. (The CLI leaves ties in async Map insertion order,
  which is not reproducible between runs — same rows, different order inside a tie.)

## Sheet layout

* **Permission Group** — A–J: Group Name, Granted/Target, User Type, Static/Dynamic,
  People Pool / Values (include), People Pool / Values (exclude), Total Members
  (`activeMembershipCount`), Resolved Members (API).
* **Permission ROLE** — 19 columns: Role Name (: #ruleId), Assignment Status,
  Description, Permission Group block (D–I), Role block (J–S).
* **Permission Setting** — A Type, B Section, C Permission (level 3), D Sub Permission
  (level 4), then one 16-column block per role (sorted with locale collation).
* **Metadata** — version / tenant / capture facts and counts.

## UI sheet viewer

`/api/configurations/versions/{id}/workbook` lists `metadata`, `role`, `group`, `settings`.
The `settings` sheet in the browser shows the catalogue columns (Type / Section /
Permission / Sub Permission + count of roles) because a 6,450-column HTML table is not
usable; the Excel download has the full matrix.

## Version schema

`SCHEMA_VERSION = permission.v2`, `NORMALIZER_VERSION = 2.0`. Versions captured before
this schema (permission.v1: flat `role_settings` / `assignments`) are still readable but
only their Metadata sheet is browseable and comparisons against v2 snapshots report
`legacy_schema` in `not_comparable`.
