# Developer Guide — Data Model

🔵 This chapter documents the physical data model: the complete schema
(source: `db/update0001.sql` + `db/update0002.sql`), the object↔table mapping,
the migration mechanism, the BOM CTEs, and the file storage layout. The
*logical* object model (what the objects mean) is in
[01-concepts.md](../01-concepts.md); this is the *physical* view.

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

---

## 1. Physical schema (ERD)

🔵 18 PLM tables, all in the SQLite file `data/meta/plmdb.sqlite3` (WAL mode),
plus the bookkeeping table `opts` which is created by the SQList plugin
itself, not by the schema files.

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#579DFF','primaryTextColor':'#F7F7F7','primaryBorderColor':'#ED830D','lineColor':'#579DFF','secondaryColor':'rgba(87,157,255,0.1)','tertiaryColor':'#0F0F0F','fontSize':'14px'}}}%%
erDiagram
    plm_categories ||--o{ plm_part : "category_id (SET NULL)"
    plm_categories ||--o| plm_category_icon : "category_id (CASCADE, UNIQUE)"
    plm_status |o--o{ plm_part_revision : "status_id (SET NULL)"
    plm_part ||--o{ plm_part_revision : "part_id (RESTRICT)"
    plm_part_revision ||--o{ plm_part_item : "parent_version_id (CASCADE)"
    plm_part_revision ||--o{ plm_part_item : "child_version_id (RESTRICT)"
    plm_part_item ||--o{ plm_part_item_variant : "part_item_id (CASCADE)"
    plm_product_variant ||--o{ plm_part_item_variant : "variant_id (CASCADE)"
    plm_part ||--o{ plm_part_substitutes : "parent_ipn_id (CASCADE)"
    plm_part ||--o{ plm_part_substitutes : "substitute_ipn_id (RESTRICT)"
    plm_product ||--o{ plm_product_variant : "product_id (CASCADE)"
    plm_part_revision |o--o{ plm_product_variant : "part_version_id (SET NULL)"
    plm_product_variant ||--o{ plm_product_variant_item : "variant_id (CASCADE)"
    plm_part_revision ||--o{ plm_product_variant_item : "version_id (RESTRICT)"
    plm_company_types |o--o{ plm_companies : "type_id (SET NULL)"
    plm_part ||--o{ plm_manufacturer_part : "part_ipn_id (RESTRICT)"
    plm_companies ||--o{ plm_manufacturer_part : "manufacturer_id (RESTRICT)"
    plm_manufacturer_part ||--o{ plm_supplier_part : "mpn_id (RESTRICT)"
    plm_companies ||--o{ plm_supplier_part : "supplier_id (RESTRICT)"
    plm_part_revision ||--o{ plm_documents : "revision_id (CASCADE)"
    plm_document_categories |o--o{ plm_documents : "category_id (SET NULL)"
    plm_part_revision ||--o| plm_revision_logo : "revision_id (CASCADE, UNIQUE)"

    plm_categories {
        int id PK
        string name "UNIQUE"
        int isComposite "1 = assembly-capable"
        int rohs_required "default 1"
        int reach_required "default 1"
    }
    plm_part {
        int id PK
        string ipn "UNIQUE"
        int category_id FK
    }
    plm_part_revision {
        int id PK
        int part_id FK "RESTRICT"
        string revision_tag
        string rohs_status "enum, default 'unknown'"
        string reach_status "enum, default 'unknown'"
    }
    plm_part_item {
        int id PK
        int parent_version_id FK "CASCADE"
        int child_version_id FK "RESTRICT"
        real quantity "CHECK > 0"
        string designators
    }
    plm_part_item_variant {
        int part_item_id PK, FK
        int variant_id PK, FK
    }
    plm_product {
        int id PK
        string product_id "UNIQUE (external id)"
    }
    plm_product_variant {
        int id PK
        string variant_id "UNIQUE (external id)"
        int product_id FK
        int part_version_id FK "root revision, SET NULL"
    }
```

### 1.1 Reading the ERD

- 🔵 **BOM edges are revision-scoped.** `plm_part_item` connects a *parent
  revision* to a *child revision*, not parts to parts. The variant
  applicability of an edge lives in the join table
  `plm_part_item_variant` (composite primary key).
- 🔵 **RESTRICT on `child_version_id`** means a revision that is used
  anywhere in a BOM cannot be deleted — the `RESTRICT` on
  `plm_manufacturer_part.part_ipn_id` and on
  `plm_part_substitutes.substitute_ipn_id` works the same way (a part with
  MPN rows / as substitute target cannot be deleted).
- ⚠️ `plm_part_substitutes` and `plm_product_variant_item` exist in the
  schema but are **reserved**: no DAO, no service, no API route, no UI
  references them. `plm_product_variant_item` was the historical flat
  variant-level list; the recursive BOM (`plm_part_item` + CTE) is the
  working structure. See [08-troubleshooting.md §4](../08-troubleshooting.md).

### 1.2 Indexes

✅ 24 `idx_*` indexes exist in the final state. Highlights:

| Index | Table(column) | Purpose |
|---|---|---|
| `idx_plm_part_revision_part` | `plm_part_revision(part_id)` | "all revisions of a part" |
| `idx_plm_part_revision_status` | `plm_part_revision(status_id)` | status filters |
| `idx_plm_product_variant_product` | `plm_product_variant(product_id)` | variants of a product |
| `idx_plm_part_item_parent` / `_child` | `plm_part_item` | BOM traversal |
| `idx_plm_documents_revision` | `plm_documents(revision_id)` | document listing |
| `idx_*_active_order` | the 4 enum-like tables | active + sorted listing |

🟠 The first three were **missing in the live database** for a long time
(the v2 migration incident, [08 §2](../08-troubleshooting.md)); they exist in
`update0002.sql` so that fresh and live installations converge.

---

## 2. Object ↔ table mapping

🔵 Every table has exactly one DAO class in `src/persist/` (16 DAOs; the two
reserved tables have none — see §1.1). Base classes: `DbObject` (generic) and
`DbEnum` (the `name/description/sort_order/active` shape, shared by
`Category`, `Status`, `CompanyType`, `DocumentCategory`).

| Table | DAO | Notes |
|---|---|---|
| `plm_categories` | `Category` (`DbEnum`) | `isComposite`, RoHS/REACH requirement flags |
| `plm_status` | `Status` (`DbEnum`) | |
| `plm_part` | `Part` | |
| `plm_part_revision` | `Revision` | compliance fields |
| `plm_part_item` | `PartItemRef` | + static BOM CTE helpers (§4) |
| `plm_part_item_variant` | `PartItemVariant` | |
| `plm_part_substitutes` | — (reserved) | |
| `plm_product` | `Product` | |
| `plm_product_variant` | `Variant` | |
| `plm_product_variant_item` | — (reserved) | |
| `plm_company_types` | `CompanyType` (`DbEnum`) | |
| `plm_companies` | `Company` | |
| `plm_manufacturer_part` | `PartManufacturer` | |
| `plm_supplier_part` | `PartSupplier` | |
| `plm_document_categories` | `DocumentCategory` (`DbEnum`) | |
| `plm_documents` | `Document` | |
| `plm_revision_logo` | `RevisionLogo` | one row per revision (UNIQUE) |
| `plm_category_icon` | `CategoryIcon` | one row per category (UNIQUE) |

Full class reference: [persistence.md](persistence.md).

---

## 3. Migration mechanism

🔵 Migrations are handled entirely by the **SQList plugin**
(`dokuwiki\plugin\sqlite\SQLiteDB`); the PLM plugin only supplies the files.
The live DB file is **`data/meta/plmdb.sqlite3`** — `db/` holds only the
migration files (`update*.sql` + `latest.version`).

### 3.1 How it runs

✅ `SQLiteDB::applyMigrations()` is called from the `SQLiteDB` constructor,
i.e. on **every** request that opens the database:

1. `currentDbVersion()` — read from the `opts` table (`dbversion` row).
2. `latestDbVersion()` — read from `db/latest.version`.
3. If **equal** → return immediately (no work, no `VACUUM`).
4. If **differing** → replay `update%04d.sql` for every version between the
   two, **each in its own transaction** (rollback on failure); a single
   `VACUUM` runs once at the end. A missing/failing file leaves the DB at
   the old version and every subsequent request retries the same failure.

Migrations are **upwards-only**: lowering `dbversion` never replays SQL
downwards — it just makes the *next* run replay the higher-numbered files
again.

### 3.2 The consolidated migration set (since 2026-12-21)

| File | Content |
|---|---|
| `db/update0001.sql` | **Complete live-schema snapshot**: all 18 tables with FKs, check constraints, indexes + 6 idempotent seed rows for `plm_document_categories` |
| `db/update0002.sql` | **Index delta**: `idx_plm_part_revision_part`, `idx_plm_part_revision_status`, `idx_plm_product_variant_product` |
| `db/latest.version` | `2` |

A fresh install plays both files and ends at version 2 — identical to the
live state. The historical `update0003…0008` files were deleted during the
2026-12-21 consolidation (one live installation, schema verified via
scratch-DB replay before deleting).

### 3.3 Adding a new migration

🔵 The next migration is **`db/update0003.sql`** + bumping
`db/latest.version` to `3`:

- Statements `;`-terminated, no embedded semicolons in string literals
  (split by SQList's `SQLstring2array()` state machine).
- `CREATE TABLE IF NOT EXISTS` / idempotent `INSERT … WHERE NOT EXISTS`
  are the safe patterns; the files run exactly once, but idempotency costs
  nothing.
- Take a fresh backup of `data/meta/plmdb.sqlite3` before any manual SQL
  work on the live DB.
- ⚠️ If a migration ever leaves the DB at version *N* with a missing or
  partial table, it will **not** be re-applied automatically (both versions
  read as *N*). This exact incident happened with v2 / `plm_documents` —
  full recipe in [08-troubleshooting.md §2](../08-troubleshooting.md).

---

## 4. The BOM CTEs

🔵 The BOM is stored as flat edges in `plm_part_item` (parent revision →
child revision, quantity, designators). All tree building happens in SQL
recursive CTEs inside `PartItemRef` (`src/persist/PartItemRef.php`); there is
no PHP-side tree assembly.

### 4.1 Semantics (must stay in sync across the CTEs)

- An item row is **visible for variant V** when it has **no variant
  assignments at all**, or **at least one** assignment for V (*any-match*: an
  item assigned to A and B is shown for A). `variantId = null` disables the
  filter (all rows visible).
- Each `plm_part_item` row counts as **one occurrence** — a part used twice
  appears twice (matches what an expanded tree renders).
- The root revision itself is included (the "TOP" row).

### 4.2 Cycle guard

✅ The recursion carries the visited path as **comma-delimited ids** and the
cycle guard matches a child id as a **whole path element**:

```sql
path NOT LIKE '%,' || :child_id || ',' || '%'
```

- The **trailing wildcard is mandatory**: an end-anchored `%,id,` never
  fires in practice and the recursion hangs on cyclic data (the code carried
  exactly that broken pattern until 2026-12-16).
- Element-wise matching also avoids the false positive of a plain substring
  form (child id `3` matching ancestor `13` in `%,13,`).

### 4.3 Entry points

| Method | Used by | Returns |
|---|---|---|
| `PartItemRef::byParentVersionId()` | BOM tree fetch (children of a node) | the child rows + child revisions |
| `PartItemRef::countBOM()` | tree footer "N parts" | recursive count of the full variant BOM |
| `PartItemRef::compliancePairs()` | RoHS/REACH aggregation | (part, worst status) pairs over the same tree walk |
| `PartItemRef::appliesToVariant()` / `fetchVariants()` | variant applicability of a single edge | see §4.1 |

`compliancePairs()` aggregates **the worst status** of the counted nodes per
regulation, counting only nodes whose *category* requires the regulation;
the aggregate is calculated on demand and never stored. Details:
[01-concepts.md §6](../01-concepts.md#6-rohsreach-compliance).

---

## 5. Constraint and default summary

| Table | Notable constraints |
|---|---|
| `plm_categories` | `name` UNIQUE; `isComposite`, `rohs_required`, `reach_required` default 1 |
| `plm_part` | `ipn` UNIQUE; `category_id` → SET NULL |
| `plm_part_revision` | `revision_tag` NOT NULL; compliance statuses NOT NULL default `'unknown'` (enum: `unknown` / `auto_conform` / `reviewed_conform` / `non_conform` — validated in the service layer, not by a CHECK) |
| `plm_part_item` | `CHECK (quantity > 0)`; parent FK CASCADE, child FK RESTRICT |
| `plm_part_item_variant` | composite PK `(part_item_id, variant_id)` |
| `plm_part_substitutes` | `UNIQUE (parent, substitute)`; `CHECK (parent <> substitute)` |
| `plm_product` | `product_id` (external text id) UNIQUE |
| `plm_product_variant` | `variant_id` (external text id) UNIQUE |
| `plm_product_variant_item` | `UNIQUE (variant_id, version_id)`; `CHECK (quantity > 0)` |
| `plm_manufacturer_part` | `mpn` UNIQUE (globally, not per part) |
| `plm_supplier_part` | `UNIQUE (supplier_id, spn)` |
| `plm_documents` | `revision_id` CASCADE |
| `plm_revision_logo` | `UNIQUE (revision_id)` — replace-on-reupload |
| `plm_category_icon` | `UNIQUE (category_id)` — replace-on-reupload |

---

## 6. Seed data

✅ `update0001.sql` ends with **6 idempotent INSERTs** into
`plm_document_categories` (each guarded by `WHERE NOT EXISTS`):
`ROHS-Conformity`, `REACH-Conformity`, `CAD Drawing`, `Schematic`,
`PCB Drawing`, `Other` (the default category for uploads without an
explicit category). No other table is seeded.

---

## 7. File storage layout

🔵 Uploaded bytes are **never** in the database — the DB stores only metadata
and a *relative* path. The on-disk files live under the DokuWiki **media
base** (`$conf['mediadir']`), in a `plm/` subtree:

```
<mediadir>/plm/
├── documents/revision/<revisionId>/<random-hex>.<ext>   # uploaded documents
├── logos/revision/<revisionId>/<random-hex>.<ext>       # revision logos (images only)
└── icons/partcategories/<categoryId>/<random-hex>.<ext> # category icons (images only)
```

Rules (✅ verified in `PlmMgrDocuments` / `PlmMgrRevisionLogo` /
`PlmMgrCategoryIcon`):

- On-disk names are **random hex ids** (`bin2hex(random_bytes(16))`); the
  original upload name is kept in the `file_name` column.
- Extensions are resolved against an explicit allow-list (documents: the
  supported document types; logos/icons: `png/jpg/jpeg/gif/webp/svg/bmp`).
- Files are **never served from a direct URL**: `data/.htaccess` denies the
  whole `data/` tree; the only byte-serving routes are the authed,
  traversal-guarded `…/download` API routes
  (`str_starts_with($resolved, $dataDir)` check after `realpath`).
- The relative `media_path` makes the base movable without a DB migration.
- Documents carry self-terminating, idempotent **layout migrations**
  (`migrateLegacyFiles()` / `migrateLayout()` in `PlmMgrDocuments`) that
  move pre-existing files into the current layout on first access.
  Details: [persistence.md §5](persistence.md#5-data-dir-layout-migrations-documents).
- Upload size limit: 20 MB per file (default in `PlmMgrDocuments`).
