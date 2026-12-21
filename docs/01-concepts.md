# PLM Concepts

🔵 This chapter explains the domain model: the objects the PLM manages, how they
relate, and how the BOM and the RoHS/REACH compliance engine work. All facts
are verified against the source code and the database schema
(`db/update0001.sql`).

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

---

## 1. The object model at a glance

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#579DFF','primaryTextColor':'#F7F7F7','primaryBorderColor':'#ED830D','lineColor':'#579DFF','secondaryColor':'rgba(87,157,255,0.1)','tertiaryColor':'#0F0F0F','fontSize':'14px'}}}%%
classDiagram
    direction LR

    class Category {
        +id
        +name
        +isComposite
        +rohsRequired
        +reachRequired
    }
    class Status {
        +name
        +active
    }
    class Part {
        +ipn «unique»
        +description
        +categoryId
    }
    class Revision {
        +id
        +revisionTag
        +statusId
        +rohsStatus
        +reachStatus
        +rohsComment
        +reachComment
    }
    class BOMEdge {
        +quantity
        +designators
    }
    class Product {
        +productId «unique»
        +description
    }
    class Variant {
        +variantId «unique»
        +description
        +rootRevision
    }
    class VariantItem {
        +revision
        +quantity
    }
    class Company {
        +name
        +companyTypeId
    }
    class CompanyType {
        +name «unique»
    }
    class ManufacturerPart {
        +mpn «unique»
        +url
        +part
        +manufacturer
    }
    class SupplierPart {
        +mpn
        +supplier
        +spn «unique per supplier»
        +url
    }
    class Document {
        +fileName
        +categoryId
        +size
        +uploadedBy
    }
    class DocumentCategory {
        +name «unique»
    }
    class RevisionLogo {
        +fileName «one per revision»
    }
    class CategoryIcon {
        +fileName «one per category»
    }

    Part "1" --> "0..*" Revision : has (RESTRICT)
    Part "1" --> "0..1" Category : classified as (SET NULL)
    Revision "1" --> "0..1" Status : workflow state (SET NULL)
    Revision "1" --> "0..*" BOMEdge : as parent (CASCADE)
    Revision "1" --> "0..*" BOMEdge : as child (RESTRICT)
    BOMEdge "*" --> "0..*" Variant : applies to (any-match)
    Product "1" --> "0..*" Variant : ships (CASCADE)
    Variant "1" --> "0..1" Revision : root of BOM (SET NULL)
    Variant "1" --> "0..*" VariantItem : contains (CASCADE)
    VariantItem "1" --> "1" Revision : (RESTRICT)
    CompanyType "1" --> "0..*" Company : typed (SET NULL)
    Part "1" --> "0..*" ManufacturerPart : offered by (RESTRICT)
    Company "1" --> "0..*" ManufacturerPart : as manufacturer (RESTRICT)
    ManufacturerPart "0..1" --> "0..*" SupplierPart : referenced by (RESTRICT)
    Part "1" --> "0..*" SupplierPart : available from (RESTRICT)
    Company "1" --> "0..*" SupplierPart : as supplier (RESTRICT)
    Revision "1" --> "0..*" Document : carries (CASCADE)
    Document "1" --> "0..1" DocumentCategory : filed under (SET NULL)
    Revision "1" --> "0..1" RevisionLogo : shows (CASCADE)
    Category "1" --> "0..1" CategoryIcon : shows (CASCADE)
```

🟠 Reading the cardinalities: **RESTRICT** means the referenced row cannot be
deleted while it is referenced; **CASCADE** means referencing rows are deleted
together; **SET NULL** means the reference is cleared. The physical mapping of
every relationship to its table, foreign key and index is in
[developer/data-model.md](developer/data-model.md).

---

## 2. Core objects

### 2.1 Part

A **Part** is a reusable component or assembly identified by a unique **IPN**
(internal part number). It carries a free-text description and a reference to a
**Category**. The part itself is *revisionless master data* — all engineering
state lives on its revisions.

### 2.2 Revision

A **Revision** (table `plm_part_revision`) is a version of a part, identified
by a human-readable **revision tag** (e.g. `A`, `B`, `C`). Each revision has:

- a workflow **Status** (FK, `ON DELETE SET NULL`), and
- the four **RoHS/REACH compliance fields** (see [§6](#6-rohsreach-compliance)).

The revision is the unit of the BOM: BOM edges always connect
*revisions*, never parts. A part can have many revisions; a BOM references
exactly one revision per child.

**Workflow statuses** (master data, managed in *Master Data → Status*; a
typical setup uses `In Progress`, `Released`, `Obsolete`). Retired statuses
(`active = 0`) are rendered struck-through and must not be selected for new
revisions.

### 2.3 Category

A **Category** classifies parts. Two flags matter:

- **Composite** (`isComposite`): `1` = the category marks BOM *assemblies*
  (nodes that can have children); `0` = plain *components*. The flag is
  informational for the tree UI — the actual tree shape comes from the BOM
  edges.
- **Compliance requirement** (`rohsRequired` / `reachRequired`, both default
  `1`): whether this category *counts* toward the BOM-level RoHS/REACH
  aggregate (see [§6](#6-rohsreach-compliance)). E.g. mechanical categories
  can have both flags switched off.

Each category can carry an **icon** (image, one per category,
replace-on-reupload). In the BOM tree the icon **replaces** the default
assembly/component glyph.

Categories are free master data — e.g. `ASSEMBLY` (composite), `MODULE`
(composite), `CONNECTOR`, `MATERIAL` (both compliance flags off), …

### 2.4 Product & Variant

A **Product** (`plm_product`) is a sellable/deliverable thing identified by a
unique text `product_id` (e.g. `EXAMPLE-PRODUCT`). A **Variant**
(`plm_product_variant`) is a named configuration of a product
(`variant_id`, unique across all variants, e.g. `EXAMPLE-PRODUCT-A`).

A variant is the **anchor of the BOM engine**:

- `part_version_id` → the **root revision** of the variant's BOM (the top
  node; `ON DELETE SET NULL`).
- The variant's **applicability set**: BOM edges can be restricted to subsets
  of variants (see [§3](#3-the-bom-engine)).
- Optional **variant items** (`plm_product_variant_item`): direct
  revision + quantity pairs attached to the variant itself (distinct from the
  recursive BOM below the root).

🟠 The word *variant* in the BOM context always means a *product variant*
(row of `plm_product_variant`) — the BOM applicability table
`plm_part_item_variant` references it.

### 2.5 Companies, Manufacturers, Suppliers

A **Company** is a business entity with a **Company Type**
(`plm_company_types`, e.g. manufacturer / supplier). Two link tables attach
parts to companies:

| Object | Table | Key fields | Uniqueness |
|---|---|---|---|
| **Manufacturer part** (MPN row) | `plm_manufacturer_part` | `mpn`, `part_id`, `manufacturer_id`, `url` | `mpn` UNIQUE |
| **Supplier part** (SPN row) | `plm_supplier_part` | `mpn_id`, `part_id`, `supplier_id`, `spn`, `url` | `(supplier_id, spn)` UNIQUE |

- The MPN row is the canonical "this part is made by X under number Y" record.
- The SPN row *references an MPN row* (it is a supplier's equivalent for a
  given MPN) plus the supplier company.
- `url` (both tables, added in Round 13 / commit `9e0b36c`) stores the
  **product-page URL** of the part at that company — used by the
  `plm-parts-import` skill to attach supplier product pages, and shown in the
  BOM detail pane.

### 2.6 Documents, Logos, Category Icons

| Object | Scope | Table / storage | Notes |
|---|---|---|---|
| **Document** | many per revision | `plm_documents`, files under `data/media/plm/documents/revision/<revId>/` | per-row category, free-text name, 20 MB default limit |
| **Revision logo** | one per revision | `plm_revision_logo`, files under `data/media/plm/logos/revision/<revId>/` | replace-on-reupload; shown in the BOM detail pane header |
| **Category icon** | one per category | `plm_category_icon`, files under `data/media/plm/icons/partcategories/<categoryId>/` | replace-on-reupload; replaces the type glyph in the BOM tree |

All three store a random-hex file name on disk, keep the original name in the
database, and serve bytes **only** through authed, traversal-guarded download
routes — never from a direct URL. Details:
[developer/data-model.md §5](developer/data-model.md).

### 2.7 Part substitutes

`plm_part_substitutes` stores symmetric-substitution pairs of parts
(UNIQUE pair, `parent ≠ substitute` checked).

⚠️ The table exists in the schema (created in the consolidated snapshot), but
**no persistence DAO, service or API sub-service is registered for it yet** —
it is not reachable from the UI or the REST API at this time.

---

## 3. The BOM engine

### 3.1 Structure

A BOM is a **directed graph of revisions**: an edge row in
`plm_part_item` connects a *parent* revision to a *child* revision with

- `quantity` (`REAL`, `CHECK (quantity > 0)`), and
- `designators` (free text, e.g. `C1, C2, C3`).

Deletion semantics encode the integrity rules:

- deleting a parent revision **cascades** its outgoing edges (the BOM below
  it disappears with it);
- a child revision is **RESTRICT**ed — you cannot delete a revision that is
  still referenced as a BOM child.

### 3.2 Variant applicability (any-match)

An edge can be restricted to a set of product variants via
`plm_part_item_variant` (composite PK `part_item_id` + `variant_id`, both
CASCADE). The visibility rule used by every BOM query (recursive CTEs, count,
compliance) is the **any-match filter**:

> 🔵 An item row is visible for variant *V* when it has **no variant
> assignments at all**, or **at least one** assignment for *V*.

An edge assigned to variants *A* and *B* is shown in *A* **and** in *B*.
Without a variant (or with a variant that has no root revision) the filter is
inactive and all rows are visible.

### 3.3 Recursive queries

The BOM is walked with **recursive Common Table Expressions**
(`src/persist/PartItemRef.php`):

| Method | Purpose |
|---|---|
| `countBOM(rootRevisionId, variantId?)` | count of the full variant BOM (occurrences) |
| `compliancePairs(rootRevisionId, variantId?, extraRoots?)` | all (parent, child) pairs of the BOM, for compliance aggregation |
| ancestor queries | used for cycle prevention (an edge to an ancestor is rejected) |

All CTEs carry a **cycle guard** (element-wise path match). The count answer
is `{"count": N, "rohsAgg": …, "reachAgg": …}` — the aggregate is part of the
same response.

### 3.4 Adding / removing edges (API semantics)

The BOM `update` operation (`PlmMgrBOM::update`, sub-service `bom`) is
declarative per child:

- `quantity > 0` → the child **exists** in the parent (add or update quantity
  + designators; existing designators are preserved on add);
- `quantity ≤ 0` → the child is **removed**;
- a designators-only update changes the row in place.

Variant assignments of the edge are managed via `variantIDs` (list of variant
names): the current assignment set is replaced (remove-all-then-reassign).

🟠 Cycle prevention is enforced server-side: adding an edge whose child is an
*ancestor* of the parent is rejected.

---

## 4. Products and variant items

`plm_product_variant_item` attaches **direct revision + quantity pairs** to a
variant (UNIQUE `variant_id` + `version_id`, `CHECK (quantity > 0)`). This is
a flat list on the variant itself — it is *not* the recursive BOM below the
variant's root revision, and it is not subject to the any-match filter. The
Products view of the SPA renders this list per variant.

---

## 5. Document categories

`plm_document_categories` is seeded (idempotently) with six rows:
`ROHS-Conformity`, `REACH-Conformity`, `CAD Drawing`, `Schematic`,
`PCB Drawing`, `Other`. Categories are managed in *Master Data → Document
Categories* and drive the per-category drop canvases of the document upload
area. A document's category is optional (`ON DELETE SET NULL` → documents
keep their file, the category is cleared).

---

## 6. RoHS/REACH compliance

### 6.1 Per-revision status

Each revision carries two independent status pairs:

| Field | Values |
|---|---|
| `rohs_status` / `reach_status` | `unknown` (default), `auto_conform`, `reviewed_conform`, `non_conform` |
| `rohs_comment` / `reach_comment` | free text, nullable |

- `non_conform` is **never set automatically** — it is a manual decision only.
- `reviewed_conform` / `non_conform` **require a comment** (enforced in
  `PlmMgrVersions::update`, checked after the partial-update merge).
- `auto_conform` is what the `plm-parts-import` skill writes for explicit
  `conform` findings — and only while the stored status is still `unknown`
  (manual states are never overwritten).

### 6.2 Category requirement flags

A category's `rohsRequired` / `reachRequired` decides whether its parts
*count* toward the BOM aggregate. Only nodes whose category requires the
regulation are counted.

### 6.3 BOM aggregation (calculated, never stored)

The aggregate for a variant BOM is **always the worst status** of the counted
nodes, with the severity order

```
non_conform  >  unknown  >  auto_conform  >  reviewed_conform
```

and the result mapping:

| Counted nodes | Aggregate |
|---|---|
| none | `not_applicable` |
| any `non_conform` | `non_conform` |
| else any `unknown` | `unknown` |
| else any `auto_conform` | `auto_conform` |
| else | `reviewed_conform` |

The aggregate is **calculated on demand** (one `compliancePairs` CTE per BOM
fetch) and **never stored**: it appears in the `countBOM` response
(`rohsAgg` / `reachAgg`) and on every child node of a BOM fetch, but *not* in
the plain revision payload. The Revision view shows it read-only; the
plmbom2 tree renders per-node compliance dots and a root aggregate.

---

## 7. Where the objects live (quick map)

| Object | Table | Service sub-service | UI |
|---|---|---|---|
| Part | `plm_part` | `parts` | Parts view |
| Revision | `plm_part_revision` | `versions` | Revision view |
| Category | `plm_categories` | `categories` | Master Data |
| Status | `plm_status` | `status` | Master Data |
| Product | `plm_product` | `products` | Products view |
| Variant | `plm_product_variant` | `variants` | Products view / plmbom2 config |
| BOM edge | `plm_part_item` | `bom` | Revision → Children, plmbom2 |
| MPN row | `plm_manufacturer_part` | `partmanu` | Parts → Manufacturers, BOM details |
| SPN row | `plm_supplier_part` | `partsup` | Parts → Suppliers, BOM details |
| Document | `plm_documents` | `documents` | Revision → Documents |
| Doc category | `plm_document_categories` | `documentcategories` | Master Data |
| Revision logo | `plm_revision_logo` | `revisionlogo` | Revision → Logo |
| Category icon | `plm_category_icon` | `categoryicon` | Master Data → Categories |

Full API details for every sub-service:
[developer/api.md](developer/api.md).
