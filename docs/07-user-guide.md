# User Guide

🔵 Two interfaces: the **manager SPA** (`<!plm:manager!>`, four views:
Products / Parts / Revision / Master Data) and the read-only **BOM explorer**
(`<!plm:bom2 …!>`). This guide covers both, per view.

> Badge legend: 🔵 info · 🟠 note/warning · ✅ verified · ⚠️ quirk · 🔴 blocker

All write operations need the `plm_author` group; readers see the same pages
but without the create/edit/delete/upload affordances (server-side the
requests would be 403 anyway — see [05-permissions.md](05-permissions.md)).

## 1. Manager — Products view

The default view when the manager page loads. Three stacked sections:

| Section | Table columns | Purpose |
|---|---|---|
| **Product Management → products** | ID, Name, Description | the product catalog (`plm_product`) |
| **variants** | ID, Name, Description, Product, Revision Tag | the product variants (`plm_product_variant`); "Revision Tag" is the tag of the variant's *root part revision* |
| **Master Part Selection** | category icon + name, … | the part revisions selectable as a variant's BOM root — a revision can become a root by assigning it to a variant here |

Typical flow: create the product → create its variants (name = the `variant_id`,
e.g. `EXAMPLE-PRODUCT-A`) → pick the master part revision that forms the BOM
root of each variant.

⚠️ The variant **name** is what `<!plm:bom2 {"variant": "…"}!>` resolves
(case-sensitive) — the spelling in the macro config must match the
`variant_id` exactly.

## 2. Manager — Parts view

| Part | What it is |
|---|---|
| **Part Overview** table | ID, IPN, Description, Category (rendered as *category icon + name* when the category has one) |
| **Header checkbox filter** | the category column header carries checkboxes for the categories present in the table — tick to filter, untick to reset |
| **Detail panel** (after selecting a part) | three tabs: **Revisions** / **Manufacturers** / **Suppliers** |

- **Revisions tab:** the part's revisions with their revision tags; per row:
  **Edit**, **Delete**, and **Open revision** (jumps to the Revision view for
  that revision).
- **Manufacturers tab:** the part's manufacturer part numbers (MPNs) —
  manufacturer, MPN, datasheet/image references, the product-page URL
  (Round 13), and per-MPN supplier links. New MPNs are added here; the
  manufacturer itself (company) is managed in Master Data.
- **Suppliers tab:** disabled until an MPN row is selected; shows the
  supplier part numbers (SPNs) of that MPN, including the product-page URL.

🟠 The IPN is the internal part number — keep it unique and stable, the BOM
and the skills key on it.

## 3. Manager — Revision view (deep link only)

The **Revision\*** nav button does not navigate — the view is reached by
clicking **Open revision** (Parts view, Revisions tab or Children tab) or via
deep link `?view=revision&revisionId=…`. It shows the selected part/revision
header plus four tabs:

| Tab key | Label | Content |
|---|---|---|
| `documents` (default) | Documents | attached documents + upload area |
| `structure` | **Children** | the BOM children of this revision |
| `compliance` | Compliance | RoHS/REACH status + comment + calculated BOM aggregate |
| `logo` | Logo | the revision's logo image |

⚠️ The tab key for "Children" is `structure` (URL: `?tab=structure`), not
`children`.

### 3.1 Documents

- **Upload area** (writers only): one **drop canvas per document category**
  (Master Data → Document Categories). Drag a file onto the canvas that fits;
  **Choose File…** assigns the default category (`Other`). The pending files
  appear in a preview table with their assigned category; **Upload** submits
  them (sequential single-file uploads with a progress indicator, max
  20 MB per file).
- **Attached documents** table: name (download link), type, category (editable
  dropdown), size, uploaded by, uploaded on. Per row: **edit** (name +
  category) and **delete**.
- Confirm dialog (exact): `Delete document "<name>"? The stored file and its
  record will be removed.`

### 3.2 Children (the BOM)

- **Part Version Children** table: ID, Revision (child description + tag),
  part category (icon + name), quantity, designators, variant applicability.
  Per row: **edit** (quantity / designators) and **Open revision** (follows
  the child into the Revision view — the breadcrumb keeps the parent path).
- Selecting a child row additionally shows the **variant applicability**
  editor: the set of product variants this child occurrence applies to
  (the any-match semantics — a child with no variant assignment applies to
  all variants; see [01-concepts.md §6](01-concepts.md)).
- 🟠 **Revisions of non-composite parts cannot have children** — the tab then
  shows "Part / Revision cannot contain children." (composites = categories
  flagged `composite` in Master Data, live: `ASY`, `MAN`).

### 3.3 Compliance

- Per regulation (RoHS, REACH) a **status dropdown**: `unknown`,
  `auto_conform`, `reviewed_conform`, `non_conform`.
- **Comment** — *required* for `reviewed_conform` and `non_conform`
  (the server rejects a save without it).
- **Requirement indicator**: whether this revision's *category* marks the
  regulation as required (Master Data → Categories).
- **Calculated aggregate** (read-only): the worst status over the revision's
  whole BOM subtree, counting only nodes whose category requires the
  regulation — the same value the BOM explorer shows on the root.
- 🔵 `non_conform` is never set automatically; the `plm-parts-import` skill
  only ever writes `auto_conform`, and only while the stored status is still
  `unknown`.

### 3.4 Logo

- One image per revision, **drop canvas / click-to-pick**, replace or remove
  (image extensions only).
- Confirm dialog (exact): `Remove the logo from this revision? The stored
  image and its record will be deleted.`
- The logo is what the BOM detail pane and the part tables show.

## 4. Manager — Master Data view

Five tabs, all backed by the generic `content/*` CRUD:

| Tab | Table | Notes |
|---|---|---|
| **Categories** | ID, Name, **Icon** (upload widget), Description, Sort Order, Active, Composite, RoHS required, REACH required | the icon widget: click the canvas or **Replace** to pick an image (shared hidden input, writers only), **Remove** deletes it |
| **Status** | ID, Name, Description, Sort Order, Active | the part lifecycle states (live: 1 In Progress / 2 Released / 3 Obsolete) |
| **Company Types** | ID, Name, Description, … | e.g. manufacturer / supplier |
| **Companies** | ID, Name, Description, Type, … | referenced by MPN/SPN rows |
| **Document Categories** | ID, Name, Description, … | feeds the per-category upload canvases (3.1) |

### 4.1 Retirement instead of delete (enum tables)

🟠 The four **enum-like** tables (Categories, Status, Company Types,
Document Categories) deliberately have **no delete action**. A value is
**retired by toggling Activity Status to No** (`active=0`):

- existing references stay intact (no dangling FKs);
- retired values are **not offered** in the editor dropdowns and are not
  pre-selected for new items;
- retired rows are rendered **struck-through** in the table.

Companies (referenced by MPN/SPN rows) are handled the same way in practice.

### 4.2 Category icons

The **Icon** column: attached → thumbnail + **Replace** / **Remove**;
none → a clickable drop canvas (image types: png, jpeg, gif, webp, svg, bmp).
Confirm dialog (exact): `Remove the icon from this category? The stored image
and its record will be deleted.`

An attached category icon **replaces** the Assembly/Component glyph in the
BOM tree for all parts of that category.

## 5. BOM explorer (`bom2`)

Read-only. Two columns:

- **Tree card (left):** toolbar with search box + **Expand all** /
  **Collapse all** / **Refresh** buttons, the tree, and a live "N parts in
  tree" footer (server-side count). Node rows: chevron (composites only),
  type glyph or **category icon**, TOP badge (root only), description + IPN,
  orange quantity pill, designators line, RoHS/REACH **compliance dots**
  (green/amber/red per worst-status aggregate of the subtree).
- **Detail pane (right):** the selected node's part/revision/logo/
  usage-in-BOM/manufacturers/documents sections, plus a Compliance section
  with the node's manual status, the calculated subtree aggregate, and
  deviation coloring (orange = worse than aggregate, red = non-conform).
  **Expand all** fetches the whole tree bottom-up (spinner while running);
  **Refresh** refetches only already-loaded levels; search dims non-matching
  nodes and restores the expand state on clear.

Deep links into the manager (only when `admin-page` is set in the macro
config): "Open Part Editor", "Manage" (manufacturers/suppliers tab), and
revision/compliance links — see [06-page-integration.md §5](06-page-integration.md).

## 6. Reader restrictions — what changes

| Area | `plm_reader` sees |
|---|---|
| all tables / trees / detail panes | full content |
| create/edit/delete/upload buttons | **absent** |
| document upload area | **absent** (whole section) |
| category icon pick/replace widget | **absent** (writers only) |
| file download links, logo display | present |

🟠 The UI hides, the server enforces — a reader calling the API directly
still gets 403 on every state-changing route.
