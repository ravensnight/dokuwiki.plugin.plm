# Developer Guide — Persistence Layer

🔵 This chapter documents the persistence layer: the `PlmDB` access wrapper,
the abstract DAO base classes, the 16 DAOs, and the filesystem layout
migrations for stored documents.

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

---

## 1. `PlmDB` — database access

✅ `src/persist/PlmDB.php` is a **singleton** (`PlmDB::get()`) that wraps the
SQList plugin's `SQLiteDB` — the **only** class in the plugin that touches
PDO. All DAOs receive a `PlmDB` instance as their first argument.

| Member | Behavior |
|---|---|
| `init()` (private) | checks `plugin_isdisabled('sqlite')` (throws "Plugin sqlite is disabled or not installed.") and opens `new SQLiteDB('plmdb', DOKU_PLUGIN.'plm/db')` — the second argument is the **schema directory** (where `update*.sql` + `latest.version` live), *not* the DB file location. The live DB file is `data/meta/plmdb.sqlite3` (SQList resolves it from `$conf['metadir']`). Opening the DB also runs SQList's migration check — see [data-model.md §3](data-model.md#3-migration-mechanism). |
| `querySingle(string $sql, ?array $params)` | prepared statement, single associative row; returns `[]` when there is no row. On a PDO error it throws with the SQL text, the params (JSON), and the original message. |
| `fetchAll(string $sql, ?array $params)` | prepared statement, all rows as an array of associative arrays. |
| `lastInsertedId(string $table)` | `PDO::lastInsertId()` scoped to the table (SQLite's per-table `sqlite_sequence`). |

🟠 Query helpers throw, they don't return error values — the exceptions
propagate up to the API layer's 400 handler.

---

## 2. DAO base classes

### 2.1 `DbObject`

✅ Abstract base for all row objects. Contract:

- `public ?int $pk` — set from the row's `id` field in the protected
  constructor (which takes an optional associative row).
- `protected abstract assign(array $fields)` — map row columns to
  properties.
- `protected abstract save(PlmDB $db)` — upsert.
- `protected abstract delete(PlmDB $db, bool $approve)` — the `$approve`
  flag lets a caller delete unconditionally (used when the service has
  already validated).
- `public static abstract byPK(PlmDB $db, int $pk): ?static`.
- `getLastInsertedId(PlmDB, string $table)` — convenience wrapper.

### 2.2 `DbEnum`

✅ Extends `DbObject` for the four "enum-like" tables
(`plm_categories`, `plm_status`, `plm_company_types`,
`plm_document_categories`). Adds:

- fields `name`, `description`, `sort_order`, `active`;
- `abstract static getTableName()` — the one table-specific constant;
- `static byPK` / `static byName` / `static fetchAll` — implemented once,
  generic over `getTableName()`;
- `static fetchName(PlmDB, int $pk)` — the row's `name` or `"N/A"`;
- `static createNew(name, description?, active, sortorder)`.

🟠 Note the typo preserved in the API: `DbEnum::createNew()`'s last
parameter is named `sort_oder` (sic) — callers pass it positionally, so it
works, but don't "fix" the name without checking all call sites.

---

## 3. The 16 DAOs

✅ One DAO per table in `src/persist/` (the two reserved tables
`plm_part_substitutes` and `plm_product_variant_item` have none — see
[data-model.md §1.1](data-model.md#11-reading-the-erd)):

| DAO | Base | Notable static / instance helpers |
|---|---|---|
| `Category` | `DbEnum` | `isComposite`, RoHS/REACH requirement flags |
| `Status` | `DbEnum` | — |
| `CompanyType` | `DbEnum` | — |
| `DocumentCategory` | `DbEnum` | — |
| `Company` | `DbObject` | name, `type_id` |
| `Part` | `DbObject` | `createNew(category, ipn, description)`, `fetchManufacturers(db)` |
| `Revision` | `DbObject` | `createNew(part, status, revisionTag)`, `byRevisionTag`, `byPartId`, `fetchAllExcept(db, ?keys)` (exclusion list used by the BOM assignable-revisions query), `isChildOf`, `fetchChildren`, `fetchParents`, `fetchPart`, `fetchStatus` |
| `PartItemRef` | `DbObject` | the BOM edge — see §4 |
| `PartItemVariant` | `DbObject` | composite-PK join rows (edge ↔ variant) |
| `Product` | `DbObject` | external `product_id` |
| `Variant` | `DbObject` | external `variant_id`, `productId`, root `revisionId` |
| `PartManufacturer` | `DbObject` | MPN link rows (`partIpnId`, `manufacturerId`, `mpn`, `description`, `url`) |
| `PartSupplier` | `DbObject` | SPN link rows (`mpnId`, `supplierId`, `spn`, `description`, `url`) |
| `Document` | `DbObject` | `fileName()` falls back to `basename(media_path)` for legacy rows where `file_name` is NULL |
| `RevisionLogo` | `DbObject` | one row per revision (UNIQUE) |
| `CategoryIcon` | `DbObject` | one row per category (UNIQUE) |

🟠 The DAO layer is deliberately thin: no business rules here. Validation
lives in the service layer, SQL tree logic in the `PartItemRef` statics.

---

## 4. `PartItemRef` — BOM edge + SQL tree helpers

✅ All BOM tree logic is in the static methods of `PartItemRef`
(`src/persist/PartItemRef.php`); there is no PHP-side tree assembly.

| Method | Purpose |
|---|---|
| `byParentVersionId(db, $id)` | children of one revision node (lazy tree fetch) |
| `byChildVersionId(db, $id)` | parents of a revision (incoming edges) |
| `entry(db, $parent, $child)` | the single edge row, if any |
| `entries(db)` | all edge rows |
| `hasChild(db, $parent, $child)` | quick edge existence check |
| `addChild(db, $parent, $child, ?amount, ?designators)` | upsert the edge |
| `removeChild(db, $parent, $child)` | delete the edge (+ its variant assignments) |
| `getAncestors(db, $childId)` | **recursive CTE** — all ancestor revision ids (used by the cycle guard of the assignable-revisions query) |
| `countBOM(db, $rootRevisionId, ?variantId)` | **recursive CTE** — full-BOM occurrence count, any-match variant filter |
| `compliancePairs(db, $rootRevisionId, ?variantId, ?extraRoots)` | **recursive CTE** — (part, worst compliance status) pairs for the RoHS/REACH aggregation |

Semantics that must stay in sync across the CTEs (any-match variant
filter, occurrence counting, root inclusion) and the cycle guard
(`path NOT LIKE '%,' || :id || ',' || '%'` — the trailing wildcard is
mandatory): [data-model.md §4](data-model.md#4-the-bom-ctes).

---

## 5. Data-dir layout migrations (documents)

🔵 Stored document bytes live under the media base
(`PlmMgrDocuments::dataDir()` = `fullpath($conf['mediadir'] . '/plm')`,
created on demand). Two **self-terminating, idempotent** migrations keep
pre-existing installs on the current layout:

| Method | Where it runs | What it does |
|---|---|---|
| `migrateLegacyFiles()` | `create()` only (before the first upload on a live install) | moves files from the legacy location `DOKU_PLUGIN.'plm/data/documents'` into the media base and rewrites their `media_path` values |
| `migrateLayout()` | `getData()` / `create()` / `delete()` / `download()` | moves files from the bare `<base>/<revisionId>/` layout into the current `documents/revision/<revisionId>/` layout and rewrites `media_path` |

Both are no-ops once everything is in place — the check is cheap
(directories exist / rows need rewriting), so running them on every data
path costs nothing on a current install.

The logo and icon services use the same pattern with their own roots
(`logos/revision/…`, `icons/partcategories/…`) but have no legacy
migration (they never existed in another layout).

Full layout + storage rules:
[data-model.md §7](data-model.md#7-file-storage-layout).
