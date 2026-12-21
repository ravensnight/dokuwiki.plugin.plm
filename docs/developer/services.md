# Developer Guide — Service Layer

🔵 This chapter documents the business layer: the `PlmMgrService` facade and
registry, the 16 sub-service classes, the payload factory
(`WebObjectsFactory`), and the validation rules per sub-service.

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

---

## 1. `PlmMgrService` — facade and registry

✅ `src/service/PlmMgrService.php` is a **singleton** (`PlmMgrService::get()`)
holding a lazily populated registry of sub-service instances. It has exactly
two kinds of methods:

| Method | Role |
|---|---|
| `getSubService(string $name)` | private; maps the 15 names to `PlmMgr*` classes, caches the instance; unknown name → `Exception("SubService not defined: <name>")` |
| `getData($view, $params)` / `create($view, $input)` / `update($view, $input, $attrNames)` / `delete($view, $input)` | the facade methods called by `ContentApi` — one call per sub-service |
| `downloadDocument(int $docId)` / `downloadLogo(int $revisionId)` / `downloadCategoryIcon(int $categoryId)` | called by `DocumentsApi` / `LogoApi` / `CategoryIconApi`; each returns `array{headers: array<string,string>, body: string}` — the API layer writes the headers, the service only prepares the payload |

The 15 sub-service names and their classes:

| Name | Class |
|---|---|
| `parts` | `PlmMgrParts` |
| `versions` | `PlmMgrVersions` |
| `products` | `PlmMgrProducts` |
| `variants` | `PlmMgrVariants` |
| `companies` | `PlmMgrCompanies` |
| `status` | `PlmMgrStatus` |
| `companytypes` | `PlmMgrCompanyTypes` |
| `categories` | `PlmMgrCategories` |
| `documents` | `PlmMgrDocuments` |
| `documentcategories` | `PlmMgrDocumentCategories` |
| `partmanu` | `PlmMgrPartManufacturer` |
| `partsup` | `PlmMgrPartSupplier` |
| `bom` | `PlmMgrBOM` |
| `revisionlogo` | `PlmMgrRevisionLogo` |
| `categoryicon` | `PlmMgrCategoryIcon` |

---

## 2. `PlmMgrBase` — the abstract base

✅ All 15 sub-services extend `PlmMgrBase`. What it provides:

- **Param helpers** (static): `id()`, `partId()`, `productId()`, `variantId()`,
  `variantName()` — pull the corresponding key from the query-param array.
- **`getData(array $params)`** — abstract; every sub-service implements it.
- **`create` / `update` / `delete`** — default implementation *throws*
  (`Function "create" not implemented.` → 400). A read-only sub-service
  therefore needs no extra code.
- **`normalizeUrl($value)`** — for the product-page URL fields on
  `partmanu`/`partsup` rows: `null` → `null`, blank → `null`, anything that
  fails `filter_var(…, FILTER_VALIDATE_URL)` → exception.
- **`transformEnum` / `transformEnumList`** — render a `DbEnum` row as
  `{id, name, description, sortorder, active}` (list variant: array of those).

---

## 3. `WebObjectsFactory` — row → payload

✅ `src/service/WebObjectsFactory.php` has three static builders; every other
payload assembly happens in the sub-services themselves.

| Builder | Input | Output |
|---|---|---|
| `buildPartData(Part)` | a part row | `{id, ipn, description, categoryId, manufacturer: [{manufacturerId, mpn}, …]}` |
| `buildRevisionData(Revision)` | a revision row | `{id, revisionTag, statusId, rohsStatus, reachStatus, rohsComment, reachComment}` + every part field prefixed `part_` (i.e. `part_ipn`, `part_description`, `part_categoryId`, `part_manufacturer`) |
| `buildBOMNodeData(Revision, ?PartItemRef, ?int $variantId)` | a child revision + its BOM edge | `buildRevisionData` + `{quantity, designators, variantIds, …}`; returns **`null`** when the edge is not visible for the selected variant (see below) |

🔵 **Variant visibility in `buildBOMNodeData` (any-match, Round 9):** an item
row is returned when it has *no* variant assignments at all, or *at least
one* assignment matching `$variantId`. Only when it is assigned to other
variant(s) but not the selected one does the builder return `null` (the row
is dropped). The server-side count query (`PartItemRef::countBOM`) implements
the same rule, so the tree footer count can never diverge from the tree.
`$variantId = null` disables the filter.

🔵 **BOM independence of plain payloads:** the compliance *aggregates*
(`rohsAgg`/`reachAgg`) are **never** in `buildRevisionData` — they are
attached by `PlmMgrBOM` so that plain revision payloads stay BOM-independent.

---

## 4. Validation rules per sub-service

🔵 Every sub-service validates its input in the service layer and throws
plain `Exception`s; the API layer turns them into 400 responses with the
message. The rules (✅ verified against the `throw` statements):

### 4.1 `parts`

- create: `ipn` required; `categoryId` must resolve to an existing
  `plm_categories` row. A **default revision** is created automatically
  (`<ipn> / Rev. A`, status id 1); a failure to create it is logged, not
  fatal (the part still exists).
- update: `id` must resolve to an existing part; `ipn` required.
- delete: `id` must resolve.
- IPN uniqueness is enforced by the database (UNIQUE index), not re-checked
  in the service.

### 4.2 `versions`

- `id` required and must resolve.
- `partId` / `statusId` (when present) must resolve to existing rows.
- `rohsStatus` / `reachStatus`: enum check against
  `unknown` / `auto_conform` / `reviewed_conform` / `non_conform`.
- `rohsComment` / `reachComment` is **required** when the corresponding
  status is `reviewed_conform` or `non_conform`.
- Partial PUTs are fine — absent keys leave the column untouched.

### 4.3 `products` / `variants`

- products: `name` required on create; `id` must resolve on update.
- variants: `name` required; `productId` and `partVersionId` must resolve
  when present.

### 4.4 `companies` / `status` / `companytypes` / `categories`

- The four `DbEnum`-backed sub-services share the same shape: `name`
  required; enum rows carry `description`, `sortorder`, `active`.
- `categories` additionally exposes `isComposite` (1 = assembly-capable) and
  the RoHS/REACH requirement flags `rohsRequired` / `reachRequired` (1/0).

### 4.5 `partmanu` (manufacturer link rows)

- `partId`, `manufacturerId`, `mpn` required; the part and the company must
  exist.
- **Uniqueness rules** (checked in the service, not only by the DB):
  - the same manufacturer may be assigned to a part at most once
    ("This manufacturer is already assigned to the part.");
  - an MPN is globally unique ("MPN already in use: <mpn>") — the UNIQUE
    index is a backstop.
- `url` (product page) passes `normalizeUrl()`.

### 4.6 `partsup` (supplier link rows)

- `mpnId` (the manufacturer-link row id), `supplierId`, `spn` required.
- The same supplier may be assigned to a manufacturer part at most once;
  an SPN is unique **per supplier** ("Supplier already has this SPN: <spn>").
- `url` (product page) passes `normalizeUrl()`.

### 4.7 `bom`

- PUT: `id` (child revision) and `parentId` (parent revision) both required.
  `quantity > 0` → add/update the edge; `quantity ≤ 0` → remove the edge;
  `quantity` omitted + `designators` present → update designators of an
  existing edge only. An empty-string `designators` explicitly clears the
  column; an absent `designators` key preserves the existing value.
- `variantIDs` (when present) replaces the edge's whole variant
  assignment set (delete-all-then-insert).
- Cycle prevention is enforced by the CTEs' visited-path guard
  ([data-model.md §4.2](data-model.md#42-cycle-guard)); the assignable list
  (`?parentId=…`) excludes the parent and all of its ancestors.

### 4.8 `documents`

- `revisionId` required and must exist; a revision with no such row →
  "Revision not found: …".
- upload: the file must be present and non-empty, the extension must be on
  the allow-list, and the size ≤ **20 MB** (`DEFAULT_MAX_SIZE`).
- The reported MIME is sanitized (`safeMime`): it must contain only
  `[a-z0-9/+-]` characters, otherwise the extension-based default is used.
- update: `fileName` / `categoryId` optional; an unknown category resolves
  to the default `Other` row.

### 4.9 `revisionlogo` / `categoryicon`

- Image extensions only; one row per revision/category (replace-on-reupload).
- `getData` returns `null` when no logo/icon is attached (the front-end
  renders the placeholder in that case).

### 4.10 `documentcategories`

- Plain CRUD on the seeded category table (see
  [data-model.md §6](data-model.md#6-seed-data)); the `Other` row is the
  fallback for uploads without an explicit category.

---

## 5. Adding a new sub-service

🔵 Checklist (mirrors the established pattern, see
[AGENTS.md §3.8](../../AGENTS.md)):

1. `src/persist/<Row>.php` — DAO extending `DbObject` (or `DbEnum`).
2. `src/service/PlmMgr<Name>.php` — extends `PlmMgrBase`, implements
   `getData` (and the CRUD methods it supports).
3. `case '<name>':` in `PlmMgrService::getSubService()` + `require_once` in
   `init.php` (persistence block for the DAO, service block for the class).
4. Schema in a new `db/updateNNNN.sql` + bump `db/latest.version` (see
   [data-model.md §3](data-model.md#3-migration-mechanism)).
5. A route only if the generic `content/*` CRUD is not enough (file uploads,
   downloads) — then add a `src/api/<Name>Api.php`, a `case` in
   `AbstractApi::handleRequest`, and the `require_once`.
