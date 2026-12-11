# Part category icons in the BOM tree (plmbom2) — plan (image-based)

> Status: **IMPLEMENTED & CLOSED** (2026-12-11; all checklist steps done and
> verified, see §8). Approved 2026-12-11: "please continue implementing".
> Authored 2026-12-10; **revised 2026-12-11** after the requirement was restated:
> category icons are **own image files** (SVG, JPG, …) — **not** Font Awesome
> class names — uploaded through a **drag-and-drop area** in the Master Data
> Categories tab (mirroring the PartRevision logo/documents upload), and in the
> plmbom2 BOM tree the category icon **replaces** the Assembly/Component type
> glyph (`fa-sitemap`/`fa-file-o`) when one is set.

---

## 1. Requirement (as restated)

- Every PLM **part category** (`plm_categories`) can carry an **icon image**
  (SVG, JPG, PNG, …).
- The icon is the category's **own file**, stored under the DokuWiki media
  folder at `<media>/plm/icons/partcategories/` (plugin `plm` sub-area, same
  base dir as the revision logo / documents uploads).
- The icon is uploaded through a **drag-and-drop area** (plus a file picker),
  following the established upload convention used by the PartRevision logo
  and documents: random-hex on-disk name, original name kept in `file_name`,
  bytes served **only** through an authed + traversal-guarded download route
  (`data/.htaccess` denies direct URLs), image-extension allow-list
  enforced server-side, `uploaded_by` from `REMOTE_USER`.
- The icon must be assignable to **existing and new** categories through the
  existing Master Data UI (Categories tab).
- In the plmbom2 part-revision tree (`.node-row` in `res/html/bomnode.html`),
  the category icon — when present — **replaces** the existing Assembly/
  Component type glyph (the `<i>` currently at `bomnode.html` lines 13–16,
  `fa fa-sitemap` for composites / `fa fa-file-o` for components). When a
  category has no icon, the FA type glyph stays (it is the fallback).
- **Scope note:** this change does NOT keep a parallel type glyph — the icon
  takes over that slot. The assembly-vs-component distinction is still
  conveyed by the chevron (composites have a chevron, leaves do not); the
  tooltip continues to carry the category name.

## 2. Ground truth (verified against the working tree)

### 2.1 Storage convention to mirror (revision logo)

- `PlmMgrRevisionLogo` (`src/service/PlmMgrRevisionLogo.php`):
  - media base: `fullpath($conf['mediadir'] . '/plm')` (`dataDir()`, created on demand);
  - per-owner subdir: `<base>/logos/revision/<revisionId>/` (`STORED_ROOT = 'logos/revision'`, `revisionDir()`);
  - on-disk name: `bin2hex(random_bytes(16)) . '.' . $ext`;
  - stored columns (relative to the media base, so the base can move): `media_path`, `file_name` (original), `mime_type`, `size`, `uploaded_by`, `created_at`;
  - extension allow-list `TYPE_MIME_BY_EXT` (png, jpg, jpeg, gif, webp, svg, bmp) — **the same list applies to category icons**; a disallowed type is rejected before anything touches disk;
  - **replace-on-reupload**: when a row already exists for the owner, the old file is unlinked and the row deleted, then the new one inserted (logo uses a UNIQUE key on `revision_id`; the category equivalent is a UNIQUE key on `category_id`);
  - traversal guard: `resolve($relativePath)` = `realpath($dataDir . '/' . $relativePath)`, must stay under `realpath($dataDir)`;
  - download: `Content-Disposition: inline` (renders in `<img>`), `Content-Type` from the stored MIME;
  - upload validation order: `$_FILES['file']` present → `error === UPLOAD_ERR_OK` → `is_uploaded_file` → non-empty name → size > 0 → within `maxUploadSize()` (min of `upload_max_filesize`, `post_max_size`, 5 MB fallback) → extension in the allow-list;
  - `currentUser()` = `$INPUT->server->str('REMOTE_USER')` (null when empty);
  - transform exposes `id, categoryId, fileName, mimeType, size, created, uploadedBy, url` where `url = /doku.php?plm=/api/v1/categoryicon/<id>/download` — **the on-disk path is never exposed**.

- The logo **table** (`db/update0005.sql`, `plm_revision_logo`): `id` PK,
  owner FK (`revision_id`, UNIQUE, `ON UPDATE CASCADE ON DELETE CASCADE`),
  `media_path NOT NULL`, `file_name`, `mime_type`, `size`, `uploaded_by`,
  `created_at`. The category-icon table copies this shape with
  `category_id` instead.

- The logo **API** (`src/api/LogoApi.php`): routes
  `GET logo/<id>` (metadata or null, role: reader),
  `POST logo/<id>` (upload/replace, role: author, multipart `file`),
  `DELETE logo/<id>` (row + file, role: author),
  `GET logo/<id>/download` (inline bytes, role: reader). `PUT` → 405 (replaced, never edited in place).
  Dispatch: `case 'logo'` in `AbstractApi::handleRequest` → `new LogoApi($w)`;
  sub-service plumbing: `case 'revisionlogo'` in `PlmMgrService::getSubService`,
  plus `PlmMgrService::downloadLogo($revisionId)` delegating to the sub-service.

### 2.2 Categories: where the icon metadata must flow

- `src/persist/Category.php` — **four** touch points for any new column
  (property, `assign()`, `createNew()`, `save()` INSERT + UPDATE).
  For a **separate table** (recommended, see §4.1) `Category.php` itself is
  **untouched** — only `PlmMgrCategories` joins the icon data into its row.
- `src/service/PlmMgrCategories.php`: `getCategoryData()` shapes the API row
  (`id, name, description, sortorder, active, composite`); the categories list
  is served by the generic `content/categories` route — **no new list route
  needed**, the row just gains the icon URL(s).
- `db/latest.version` is currently `5` → next migration file is
  `db/update0006.sql`, bump to `6`. Live DB is `data/meta/plmdb.sqlite3`,
  version-gated by `dbversion` in the `opts` table (see plugin AGENTS.md §3.5).
- Side observation (unchanged from before, still out of scope):
  `WebObjectsFactory::buildBOMNodeData()` fetches `$category` per node and
  never uses it. Do not "fix" it in this change.

### 2.3 Front-end

- **BOM tree data flow:** `BomControl.init()` already caches the full
  category list (`this.categories = (await new Api('content/categories')).all()`);
  `BomNode` resolves per node via `control.isComposite(revision.part_categoryId)`
  and `control.getCategoryName(...)` (helpers at `BomControl.js` lines 422–434);
  the node payload carries `part_categoryId`. With the icon URL added to the
  category API row, the tree needs **no payload change**: `BomControl` gains a
  `getCategoryIcon(categoryId)` lookup next to the others, and `bomnode.html`
  renders an `<img>` in place of the type glyph when one exists.
- **`bomnode.html`** row layout: CSS grid `chevron | type | label | meta`
  (SCSS line 159–161: `grid-template-columns: 20px 18px minmax(0,1fr) auto`).
  The type glyph is the `<i :class="isComposite ? 'fa fa-sitemap node-type …' : 'fa fa-file-o node-type …'">`
  at lines 13–16. **Replacement** = the same grid slot renders either the FA
  `<i>` (fallback) or an `<img class="node-type node-cat-icon">`; no grid
  template change at all. The image must be sized to match the 18px column
  (square, `width: 18px; height: 18px; object-fit: contain`).
- **Master Data Categories tab:** an `ItemContainer`
  (`res/js/plm/Masterdata.js` lines 37–90; fields `id, name, description,
  sortorder, active, composite`) rendered by the generic `res/html/ItemContainer.html`,
  whose editor renders `editable` fields as text inputs or `choice`
  dropdowns **only** — there is no custom-field hook. The icon therefore
  cannot be a regular table/editor field; it is managed by a **per-row drop
  area**, following the Revision logo pattern (see §4.3 for the placement
  options).
- **Upload transport:** `res/js/plm/Api.js` already has `upload(file, onProgress, category)`
  (XHR multipart, field name `file`) and a `downloadUrl()` helper — both
  reusable; the category-icon handlers mirror `Revision.js` lines 561–631
  (`loadLogo`, `onLogoChosen`, `onLogoDragOver`, `onLogoDrop`, `uploadLogo`,
  `deleteLogo`).
- **Drop-area markup to mirror:** `res/html/revision.html` lines 240–296 —
  hidden `<input type="file" class="file-input-hidden">`, `.cat-canvas.logo-canvas`
  with `@dragover.prevent` / `@drop.prevent`, preview + Replace/Remove when
  attached, drag-or-pick area when not. SCSS lives at
  `scss/userall/07-plugin-plm.scss` (`.cat-canvas` 793, `.logo-canvas` 949,
  `.logo-attached` 966, `.file-input-hidden` 772; `.node-*` 159–339,
  `.node-type` 244). `conf/userall.css` is rebuilt via
  `python3 /mnt/synthhead/99-develop/www/synthhead-tools/web/scss-compile.py <wiki-root> userall`.
  Colors only from `scss/_colors.scss` (`$logo_color_blue`, `$logo_color_orange`);
  orange reserved for hover/selection/quantity.
- **`x-html`-injected fragment rules** (plugin AGENTS.md §3.6 + Round 10):
  `:class` state toggles are unreliable in `x-html` fragments — use
  `x-if`/`x-show`. Both candidate renderings (img vs fallback glyph) can be
  plain `x-if` pairs on `hasCategoryIcon()` — same mechanism the type glyph
  already uses for its composite/leaf split, which works today.
  `BomNode`/`BomControl` providers must stay globally registered (they are —
  `res/js/plm/init.js`), no new provider needed.

## 3. What ships (recommended shape)

1. **`db/update0006.sql`** — new table `plm_category_icon` (one row per
   category, `category_id` UNIQUE `ON DELETE CASCADE`,
   `media_path NOT NULL`, `file_name`, `mime_type`, `size`, `uploaded_by`,
   `created_at`) — a direct copy of `plm_revision_logo` with the owner
   swapped; + `db/latest.version` → `6`.
2. **`src/persist/CategoryIcon.php`** — new DAO mirroring
   `RevisionLogo.php` (`byCategoryId`, `byPK`, `createNew`, `save`, `delete`,
   `fileName()` fallback).
3. **`src/service/PlmMgrCategoryIcon.php`** — new sub-service mirroring
   `PlmMgrRevisionLogo` (`STORED_ROOT = 'icons/partcategories'`,
   per-category subdir, `getData`/`create`/`delete`/`download`,
   `transform` with the `/api/v1/categoryicon/<id>/download` URL), plus
   `PlmMgrService` `case 'categoryicon'` + `downloadCategoryIcon($id)`,
   `AbstractApi` `case 'categoryicon'`, `init.php` requires.
4. **`src/api/CategoryIconApi.php`** — new route class mirroring
   `LogoApi.php`: `GET categoryicon/<id>` (reader), `POST` (author),
   `DELETE` (author), `GET …/download` (reader, inline bytes), `PUT` → 405.
5. **`src/service/PlmMgrCategories.php`** — `getCategoryData()` adds
   `iconUrl` (+ `iconName` if shown in the UI) by joining
   `CategoryIcon::byCategoryId`; no schema change to `plm_categories`.
6. **`res/js/plm/Masterdata.js`** — Categories `ItemContainer` gets an
   **icon action** (per-row drop area, options §4.3) with the state +
   handlers mirroring the Revision logo handlers (hidden file input,
   drag/drop, upload, delete).
7. **`res/js/plm/BomControl.js`** — `getCategoryIcon(categoryId)` (returns
   the URL from the cached category row, or null) next to `getCategoryName()`.
8. **`res/html/bomnode.html`** — the type-glyph `<i>` becomes an `x-if`
   pair: category icon `<img>` when `getCatIcon()` is non-null, otherwise
   the existing FA glyph (unchanged classes/tooltip semantics).
9. **`scss/userall/07-plugin-plm.scss`** — `.node-cat-icon` (18px square,
   `object-fit: contain`) + the per-row icon upload widget styles if
   Option A of §4.3 is chosen; **rebuild** `conf/userall.css`.
10. **Docs:** plugin `AGENTS.md` new §3.12 (category icons) + this plan marked
    implemented & closed.

## 4. Options (decision required — at least two per area, per protocol)

### 4.1 Schema: separate icon table vs column on `plm_categories`

| | **A — separate `plm_category_icon` table, one row per category (recommended)** | **B — `icon` columns on `plm_categories`** |
|---|---|---|
| Pros | Directly mirrors the proven logo/document pattern (`media_path`, `file_name`, `mime_type`, `size`, `uploaded_by`, `created_at`, UNIQUE owner, `ON DELETE CASCADE`) — the upload/replace/delete code is a near-verbatim copy of `PlmMgrRevisionLogo`; "no icon" is natural (no row); icon metadata is never a burden on the category CRUD path; deleting the last icon row is a plain `DELETE`. | One query per category (no join) in `getCategoryData`; no new DAO/service/API class (a plain `ALTER` + `Category.php` field). |
| Cons | One extra `LEFT JOIN`-style lookup per category in `getCategoryData()` (8 categories — negligible); more new classes. | The `plm_categories` row grows file-metadata columns that don't belong to the enum; **all four** `Category.php` touch points change; replace-on-reupload means writing NULL into every column on delete, which is fiddlier than deleting a row; the established "files under the media base, relative path, metadata in their own table" convention (AGENTS.md §3.9/§3.10) would be broken. |

**Recommendation: A** — it is the same convention the codebase already uses
twice (documents, logo), keeps `Category.php` untouched, and makes
"assignable to existing and new categories" trivial: any category, old or
new, gets an icon by uploading to its row; "no icon" needs no sentinel value.

### 4.2 On-disk layout under `<media>/plm/icons/partcategories/`

| | **A — one dir per category: `<base>/icons/partcategories/<categoryId>/<hex>.<ext>` (recommended)** | **B — flat: `<base>/icons/partcategories/<hex>.<ext>`** |
|---|---|---|
| Pros | Mirrors the logo layout exactly (`logos/revision/<revisionId>/`); the per-owner dir makes manual inspection and cleanup per-category obvious; category-id dir naming matches how documents do `documents/revision/<revisionId>/`. | One fewer level of directories. |
| Cons | Slightly longer path. | No owner grouping — the only record of which file belongs to which category is the DB row; an orphaned file cannot be attributed. |

**Recommendation: A.**

### 4.3 Where the drop area lives in the Master Data Categories tab

| | **A — per-row "Icon" column with a small drop canvas (recommended)** | **B — icon block inside the editor (focus mode only)** |
|---|---|---|
| Pros | One glance shows which categories already have icons (the canvas shows a thumbnail when attached, a dashed outline when not); upload/replace/remove is reachable without opening the editor; mirrors the per-canvas pattern users already know from the Revision documents tab. | Editor stays as it is (fields only) — the icon UI is a self-contained block under the field form, exactly like the Revision logo tab. |
| Cons | `ItemContainer.html` is generic; the cleanest way to add a column that is *not* a data field is a custom **action** rendered per row (the actions column already exists) or an `html` field callback — both require small, local extensions (see checklist step 6). | Users must open the editor for every category they want to change; the table view gives no at-a-glance icon state. |

**Recommendation: A**, implemented as a new **`icon` field** in the
categories `ItemContainer` metadata with an `html` callback (the table already
supports per-field `html` — `ItemContainer.fieldHtml()` line 85–88 calls
`field['html'](item)` verbatim) rendering the drop canvas / thumbnail per row,
plus the upload/delete handlers on the `Masterdata` controller (mirroring
`Revision.js`'s logo handlers). No change to the editor form is required, and
`ItemContainer.html` stays untouched because the table's field cells already
render `html` callbacks. If the user prefers B, the canvas block goes into a
custom section rendered below the category table in `masterdata.html` with the
currently-selected category as the target — same handlers, different host.

### 4.4 BOM-tree rendering detail

Single decision with one real variant:

- **A — replace in place (recommended, matches the restated requirement):**
  in `bomnode.html` the type-glyph element becomes
  `<img class="node-type node-cat-icon" x-if="hasCatIcon()" :src="getCatIcon()" :title="getCatName()">`
  with the existing `<i>` (unchanged classes, tooltip kept as the category
  name when available, "Assembly"/"Component" as today when there is no
  category icon) as the `x-if="!hasCatIcon()"` branch. Grid template
  **unchanged** (the icon lives in the existing 18px column, square
  `object-fit: contain`). Tooltip: the category name (the icon is the
  category's, so "Assembly"/"Component" would be wrong on the image); when
  the category is unknown, fall back to the type glyph anyway (no icon to show).
- **B — img beside the glyph** (two slots, icon + type glyph) — rejected by
  the requirement (the icon *replaces* the type glyph).

## 5. Implementation checklist (executed only after approval)

1. **Migration** `db/update0006.sql` (table per §4.1/§4.2) +
   `db/latest.version` → `6`. Verify with the scratch-DB replay pattern
   (plugin AGENTS.md §3.5): copy `data/meta/plmdb.sqlite3` to `/tmp/opencode/`,
   run the plugin's migration gate against the scratch copy, confirm the
   table exists and the live DB is untouched.
2. **`src/persist/CategoryIcon.php`** — copy of `RevisionLogo.php` with
   `category_id`; `byCategoryId()` (mirrors `byRevisionId`), `createNew()`,
   `save()`, `delete()`, `fileName()`.
3. **`src/service/PlmMgrCategoryIcon.php`** — copy of `PlmMgrRevisionLogo`
   with `STORED_ROOT = 'icons/partcategories'`, `categoryDir()`, and the
   transform URL `/doku.php?plm=/api/v1/categoryicon/{id}/download`.
4. **Registration:** `init.php` requires (persist + service + api, in the
   existing section order); `PlmMgrService` `case 'categoryicon'` +
   `downloadCategoryIcon(int $iconId)`; `AbstractApi::handleRequest`
   `case 'categoryicon'` → `new CategoryIconApi($w)`.
5. **`src/api/CategoryIconApi.php`** — mirror of `LogoApi.php`
   (GET/POST/DELETE/download, `PUT` → 405, `positiveInt` helper).
6. **`src/service/PlmMgrCategories.php`** — `getCategoryData()`: fetch
   `CategoryIcon::byCategoryId($db, $cat->pk)` and add
   `"iconUrl" => $icon ? $icon->url : null, "iconName" => $icon ? $icon->fileName() : null`
   to the row (the URL is derived exactly like the logo transform — never the
   on-disk path).
7. **`res/js/plm/Masterdata.js`** — categories metadata: add an `icon` field
   (`editable: false`, `html` callback rendering the per-row canvas/thumbnail
   per §4.3 outcome) + controller state/handlers mirroring `Revision.js`:
   `iconFile`, `iconUploading`, `iconError`, `onIconChosen`,
   `onIconDragOver`, `onIconDrop`, `uploadIcon(categoryId)` (
   `new Api('categoryicon/' + categoryId).upload(file)`), `removeIcon(categoryId)`
   (`Api('categoryicon/' + id).delete()`), then `this.categories.loadItems(true)`
   to refresh the rows.
8. **`res/js/plm/BomControl.js`** — `getCategoryIcon(categoryId)`: find the
   row in `this.categories`, return `iconUrl` or null (null/unknown id →
   null), next to `getCategoryName()`; `BomNode.js` — thin
   `hasCatIcon()` / `getCatIcon()` / `getCatName()` delegating to `control`
   (same pattern as `isComposite`), so `bomnode.html` only calls node-level
   helpers.
9. **`res/html/bomnode.html`** — replace lines 13–16 with the `x-if` pair per
   §4.4 (img when `hasCatIcon()`, FA glyph otherwise; tooltip = category name
   on the image branch, existing tooltip text on the glyph branch).
10. **`scss/userall/07-plugin-plm.scss`** — `.node-cat-icon` (18px square,
    `object-fit: contain`, aligned in the existing grid cell) + the icon
    upload-widget styles (reusing `.cat-canvas` / `.logo-attached`-style
    classes where possible — new classes only where the markup differs);
    **rebuild** `conf/userall.css` via `scss-compile.py` and diff-check that
    only the expected rules changed.
11. **Docs:** plugin `AGENTS.md` new §3.12 "Part category icons" (routes,
    storage layout, UI wiring) + mark this plan implemented & closed.

## 6. Verification

- Fresh-DB replay: `update0006.sql` applies cleanly after 0001–0005 on a
  scratch copy of `data/meta/plmdb.sqlite3`; the live DB gains
  `dbversion` 5 → 6 on next load, table present.
- Upload path: Master Data → Categories — on an **existing** category, drop an
  SVG and a JPG (both accepted); a `.txt` is rejected with the
  "Only image files are allowed" message; re-uploading replaces the old file
  (old hex file gone from disk, new row, old row deleted); Remove deletes
  row + file. `content/categories` shows `iconUrl` for the set rows only.
- Download path: `GET …/categoryicon/<id>/download` serves the bytes with the
  right `Content-Type` for an authenticated reader; a raw URL into
  `data/media/…` is still denied by `data/.htaccess`; a hand-crafted
  traversal `media_path` resolves to `null` (guard) → 400 "file is missing".
- BOM tree (plmbom2): nodes of a category with an icon show the image in the
  type-glyph slot (composites and leaves alike); nodes of categories without
  an icon show the old `fa-sitemap`/`fa-file-o` glyph unchanged; a part with
  `category_id = NULL` shows the FA glyph; hover tooltip = category name on
  the image. Expand/collapse/search/refresh all still work (Round 7b/8/10
  regression check — the node-row markup changed in the glyph slot only).
- CSS rebuild diff: only the new/changed `.node-*` / icon-widget rules appear
  in `conf/userall.css`.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Migration incident on the live DB (the v2 precedent, AGENTS.md §3.5) | scratch-DB replay first; the migration is a pure `CREATE TABLE` (no data rewrite, no `ALTER`); if the gate ever misbehaves, apply additively to `data/meta/plmdb.sqlite3` and reconcile `dbversion` (documented recovery path). |
| `ItemContainer` is generic — a per-row canvas is a new kind of table cell | the field `html` callback already exists (`fieldHtml()` passes `field['html'](item)` straight into `x-html`); no changes to `ItemContainer.html` or `ItemContainer.js` are needed for Option A of §4.3 — only a new field entry + controller handlers. |
| `x-html`-injected fragment quirks (Round 10, §20.3) | no `:class` state toggles are introduced — the img/glyph switch is an `x-if` pair on a simple getter, the same mechanism as the existing composite/leaf split in that slot; no new Alpine provider. |
| Icon images larger than 18px look blurry / smaller ones look stretched | `object-fit: contain` in a fixed 18×18 cell; uploads are size-capped (PHP limits, ≤ 5 MB fallback) but not dimension-capped — acceptable for enum-sized icons; no client-side downscaling in v1. |
| Orphaned files (row deleted via a path that skips the service) | `category_id ON DELETE CASCADE` removes the row; the file-removal only happens in the service `delete()` (same limitation as the logo today — consistent, not a regression). |

## 8. Implementation record (2026-12-11)

All checklist steps 1–11 executed. Files:

- `db/update0006.sql` (new) + `db/latest.version` → `6`; scratch-DB replay
  verified (copy of `data/meta/plmdb.sqlite3` at v5; replayed with a faithful
  port of `dokuwiki\plugin\sqlite\Tools::SQLstring2array`; table created,
  `PRAGMA foreign_key_check` clean, live DB untouched).
- `src/persist/CategoryIcon.php`, `src/service/PlmMgrCategoryIcon.php`,
  `src/api/CategoryIconApi.php` (new) — all PHP-lint clean.
- `src/service/PlmMgrCategories.php` — `iconUrl`/`iconName` in
  `getCategoryData()`.
- `init.php`, `src/service/PlmMgrService.php` (`case 'categoryicon'` +
  `downloadCategoryIcon()`), `src/api/AbstractApi.php` — registration.
- `res/js/plm/Masterdata.js` — icon field + state/handlers; `res/html/masterdata.html`
  — the single hidden `x-ref="iconInput"` file input in the categories tab.
- `res/js/plm/BomControl.js` (`getCategoryIcon`), `res/js/plm/BomNode.js`
  (`hasCatIcon`/`getCatIcon`/`getCatName`), `res/html/bomnode.html` (x-if pair
  in the type-glyph slot).
- `scss/userall/07-plugin-plm.scss` — `.node-cat-icon`, `.icon-canvas`,
  `.icon-widget*`, `.icon-error`; `conf/userall.css` rebuilt (+90 lines,
  only the new icon rules in the diff).

Deviations from the plan (both additive, both deliberate):

1. **`res/html/ItemContainer.html` gained one additive change** — the
   `noEditor` field flag honored by the editor loop
   (`x-show="!f.hidden && !f.noEditor"`). The icon field is `editable: false`
   + `noEditor: true`, so it renders in the table but gets no readonly input
   in the editor. §4.3 said "ItemContainer.html stays untouched"; that held
   for the *table* path (the `html` callback works as-is) but the *editor*
   path would have shown a pointless readonly "Icon" input without this.
2. **One shared hidden file input** in `masterdata.html` (armed per row via
   `pendingIconId` in `pickIconFile`), not one per row — the per-row inputs
   would live inside `x-html`-injected cells that are re-created on
   `loadItems()`, making `$refs` lookups fragile; a single stable input in the
   fragment matches the Revision logo's "single input, always present"
   pattern. The canvas state is also click-to-pick (`@click.prevent="pickIconFile(id)"`),
   mirroring the "Choose Image…" affordance of the logo upload area.

