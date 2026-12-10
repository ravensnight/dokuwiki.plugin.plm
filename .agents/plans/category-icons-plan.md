# Part category icons in the BOM tree (plmbom2) — plan

> Status: **PROPOSED — not implemented. Awaiting user approval (Change Management Protocol).**
> Authored 2026-12-10. All facts below verified against the working tree
> (plugin at `c1cd8d8`).

---

## 1. Requirement

- Every PLM **part category** (`plm_categories`) can carry an **icon** (Font Awesome
  class name).
- The icon must be assignable to **existing and new** categories through the
  existing Master Data UI (Categories tab).
- The category icon must be **visible in the plmbom2 part-revision tree**
  (`.node-row` in `res/html/bomnode.html`).
- Icon names **must stay within the shipped Font Awesome 4.5.0 set**
  (`lib/styles/font-awesome/css/font-awesome.css`, wiki root — 694 glyphs;
  `microchip`, `battery` (plain), `thermometer`, `shipping-cube`, `redo` do
  **not** exist in 4.5.0 — do not use them).

Scope note: this plan is about the **category** icon, not the existing
assembly/component type glyph (`fa-sitemap`/`fa-file-o`, Round 7b) which stays.

## 2. Ground truth (verified)

### 2.1 Schema & persistence

- `plm_categories` (`db/update0001.sql`): `id`, `name` UNIQUE, `description`,
  `sort_order`, `active`, `isComposite`. **No icon column yet.** Latest migration
  is `update0005.sql`, `db/latest.version` = `5`.
- `src/persist/Category.php`: fields assigned in `assign()`, constructed in
  `createNew()`, written in `save()` (both INSERT and UPDATE enumerate the
  columns explicitly — a new column needs **four** touch points: property,
  `assign()`, `createNew()`, `save()`×2).
- Migration mechanics (plugin AGENTS.md §3.5): new file `db/update0006.sql` +
  bump `db/latest.version` to `6`. SQLite `ALTER TABLE … ADD COLUMN` supports
  `NOT NULL` only with a constant default — fine for us.

### 2.2 Service & API

- `src/service/PlmMgrCategories.php`: `getCategoryData()` shapes the API row
  (`id, name, description, sortorder, active, composite`); `create()`/`update()`
  read the input keys. Adding one key in three places covers the API.
- The categories list is served by the generic `content/categories` route
  (`PlmMgrCategories` sub-service) — **no new route needed**.

### 2.3 Front-end

- **Master Data editor:** the Categories tab is an `ItemContainer`
  (`res/js/plm/Masterdata.js`, `content/categories`) with fields
  `id, name, description, sortorder, active, composite`. The generic editor
  (`res/html/ItemContainer.html`) renders `editable` fields as **text inputs** or
  **`choice` dropdowns** only — there is no custom-field hook, so "icon picker"
  means either a `choice` list or a free-text input (Options §4.3).
- **BOM tree data flow:** `BomControl.init()` already caches the full category
  list (`this.categories = (await new Api('content/categories')).all()`) and
  `BomNode` resolves per node via `control.isComposite(revision.part_categoryId)`
  — the node payload carries `part_categoryId` (from `buildPartData`).
  Therefore the tree needs **no payload change**: `PlmMgrCategories` gains the
  `icon` key, `BomControl` gains an `icon` lookup next to `isComposite()`, and
  `bomnode.html` renders it.
- (Side observation: `WebObjectsFactory::buildBOMNodeData()` already fetches
  `$category` per node and never uses it — pre-existing dead fetch; out of scope
  here, do not "fix" it in this change.)
- **Row layout** (`.node-row`, `bomnode.html`): CSS grid
  `chevron | type glyph | label | meta`; composites get the chevron link,
  non-composites a `.node-chevron-spacer`, so all rows share the same grid.
  A new icon needs either its own grid column (all rows) or to live inside the
  label span (Options §4.2).
- SCSS: `scss/userall/07-plugin-plm.scss` (`.plm-bom` scope) — new class(es) go
  here; `conf/userall.css` is regenerated via
  `python3 /mnt/synthhead/99-develop/www/synthhead-tools/web/scss-compile.py <wiki-root> userall`.
  Colors only from `scss/_colors.scss` (`$logo_color_blue`, `$logo_color_orange`).

## 3. What ships (summary of the recommended shape)

1. `db/update0006.sql` — `ALTER TABLE plm_categories ADD COLUMN icon TEXT NOT NULL DEFAULT 'fa fa-square-o';`
   + `db/latest.version` → `6`.
2. `Category.php` + `PlmMgrCategories.php` — persist/expose `icon`.
3. Master Data Categories editor — new `icon` field (curated dropdown, Option A of §4.3).
4. `BomControl` — `getCategoryIcon(categoryId)` helper; `BomNode`/`bomnode.html` —
   category icon glyph with the category name as tooltip, new grid slot.
5. `07-plugin-plm.scss` — `.node-cat-icon` styling + CSS rebuild.

## 4. Options (decision required — at least two per area, per protocol)

### 4.1 Schema: how to store the icon

| | **A — `icon TEXT NOT NULL DEFAULT 'fa fa-square-o'` (recommended)** | **B — `icon TEXT` (nullable)** |
|---|---|---|
| Pros | Every row always has a value → the tree can render unconditionally, no fallback branch; "assignable to existing and new categories" holds by construction (new rows get the default, edit it in the UI). | Smaller default coupling; explicit "unset" state if we ever want to hide the icon for a category. |
| Cons | "No icon" is not expressible (the default *is* the placeholder). | Every render site needs a NULL fallback; `NOT NULL` was the pattern the table already uses for `sort_order`/`active`/`isComposite`. |

Both are one `ALTER` statement; A matches the table's existing style.

### 4.2 Where the icon renders in the tree row

| | **A — new grid slot: `chevron \| type \| category \| label \| meta` (recommended)** | **B — inline inside the label, before the name** | **C — replace the type glyph** |
|---|---|---|---|
| Pros | Icon is a first-class column, identical position on every row (composites and leaves alike, because the chevron column already stabilizes the grid); trivially stylable (size, color, alignment); mirrors how the type glyph already works. | No grid-template change. | No extra glyph. |
| Cons | One more grid column (`.node-row` template update + a spacer-free column since *all* rows have the icon). | Icon sits in the text flow — vertical alignment with the TOP badge and IPN line needs care; visually "part of the name", which it isn't. | **Reject:** loses the assembly/component distinction established in Round 7b (`fa-sitemap`/`fa-file-o`) — the icon sets of the two features would clash in one slot. |

### 4.3 How the icon is edited in Master Data

| | **A — curated `choice` dropdown of FA 4.5.0 names (recommended)** | **B — free-text input, validated server-side** |
|---|---|---|
| Pros | Enforces the FA 4.5.0 constraint **at the UI level** (the user cannot type a 4.7-only name); zero new backend validation code; the `ItemContainer` already renders `choice` fields in both table and editor. | Any current/future glyph can be entered; no list to maintain. |
| Cons | The curated list (~40 sensible part-category glyphs) is a new constant to keep in `Masterdata.js`; a missing glyph means editing the list. | User can enter garbage or a 4.7-only name (`fa-microchip`!) that renders as an empty box in every tree; needs a backend allow-list (parsed from the FA css or hand-maintained) + an error path in the editor for a rejected save. |

The curated list (Option A) is generated once from the shipped
`font-awesome.css` and reviewed by hand to keep it category-plausible
(resistors, capacitors, ICs, connectors, mechanical, …). **Recommendation: A**,
with the list stored as a plain array in `Masterdata.js` next to the
`yesNo` helper.

### 4.4 Icon appearance

Single decision, no real alternative: `.node-cat-icon` in **`$logo_color_blue`**
(same as the type glyph and TOP badge — the card's established accent; orange is
reserved for hover/selection/quantity per the Round 7b token rules). Size matches
the type glyph (`.node-type`); `:title` carries the category name (fallback
"N/A" when the part has no category). No icon color options — keep the token
rules intact.

## 5. Implementation checklist (executed only after approval)

1. **Migration** `db/update0006.sql` (per §4.1 outcome) + `db/latest.version` → `6`.
   Verify with the scratch-DB replay pattern (plugin AGENTS.md §3.5): copy
   `data/meta/plmdb.sqlite3` to `/tmp/opencode/`, apply, confirm column present
   with correct default on the 8 existing category rows.
2. **`src/persist/Category.php`:** `public string $icon = 'fa fa-square-o';`
   (or `?string` per §4.1); `assign()` reads `icon` (tolerate `NULL` for
   pre-migration rows if Option B); `createNew()` gains an `$icon` parameter
   (default placeholder, appended at the end so existing callers are unaffected);
   `save()` adds the column to INSERT and UPDATE.
3. **`src/service/PlmMgrCategories.php`:** `getCategoryData()` adds `"icon" => …`;
   `create()` accepts `icon` (default placeholder when absent); `update()`
   accepts `icon` when present (same loose-comparison caution the `active`
   handling documents).
4. **`res/js/plm/Masterdata.js`:** add the `icon` field to the Categories
   `ItemContainer` metadata (`editable: true`, `choice` per §4.3 outcome) and to
   the new-item defaults; add the curated icon list constant.
5. **`res/js/plm/BomControl.js`:** `getCategoryIcon(categoryId)` mirroring
   `getCategoryName()` (null/unknown id → placeholder icon string).
6. **`res/html/bomnode.html`:** insert the category glyph in the row per §4.2
   outcome — `<i class="node-cat-icon" :class="getCatIcon()" :title="getCatName()"></i>`
   (helpers on `BomNode` delegating to `control`, matching how `isComposite` is
   resolved).
7. **`scss/userall/07-plugin-plm.scss`:** `.node-cat-icon` (slot sizing, blue);
   update the `.node-row` grid template if Option A of §4.2. **Rebuild**
   `conf/userall.css` via `scss-compile.py` and diff-check that only the expected
   rules changed.
8. **Docs:** plugin `AGENTS.md` §3.8 note (categories rows now carry `icon`) and
   a short §3.11 addendum (tree rows show the category icon); mark this plan
   implemented + closed here.

## 6. Verification

- Fresh-DB replay: `update0006.sql` applies cleanly after 0001–0005; existing rows
  carry the default icon.
- Live (or scratch-copy) DB: `ALTER` applied by the migration gate on next load
  (`dbversion` 5 → 6); the 8 existing categories render with the placeholder icon
  in the BOM tree before any assignment.
- UI: Master Data → Categories — pick an icon on an **existing** row (e.g. ELP →
  `fa-bolt`) and on a **new** row; both persist (re-open editor, check the API row
  via `content/categories`).
- BOM tree (plmbom2): the icon appears on every node (root, composite, leaf),
  colored blue, tooltip = category name; a part with `category_id = NULL` shows
  the placeholder glyph + "N/A" tooltip.
- FA check: every icon in the curated list grep-matches `\.fa-<name>:before` in
  `lib/styles/font-awesome/css/font-awesome.css` (scripted one-liner during review).
- CSS rebuild diff: only the new/changed `.node-*` rules appear in
  `conf/userall.css`.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Migration incident on the live DB (the v2 precedent, §3.5) | scratch-DB replay first; the statement is a single additive `ALTER` — no data rewrite; if the gate ever misbehaves, apply additively to `data/meta/plmdb.sqlite3` and reconcile `dbversion` (documented recovery path). |
| Curated list grows stale / someone picks a 4.7 glyph | the list is the only entry point (Option A); review-time grep check against the shipped FA css (§6). |
| Grid change shifts the existing row layout | the chevron column already normalizes composites vs leaves; verify visually on a tree with both node types + the TOP badge (Round 7b regression check). |
| `x-html`-injected fragment quirks (see §16.5 history) | no `:class` state binding is introduced — the icon is a static element with two bound attributes (`:class` for the *static* glyph string is fine, it is used today for the type glyph); no new visibility toggles. |
