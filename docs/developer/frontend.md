# Developer Guide — Front-End

🔵 This chapter documents the front-end: the Alpine.js SPA wiring, the REST
client (`Api.js`), the generic list/CRUD container (`ItemContainer`), the
BOM tree (`BomControl`/`BomNode`), the per-view controllers, and the SCSS
build.

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

---

## 1. What is loaded

✅ The plugin ships **Alpine v3.17.4** (`res/js/alpine.min.js`, bundled —
no CDN) and loads all project JS via `script.js` (DokuWiki injects it on
pages that register it). There is **no module system, no bundler, no
build step** for the JS: every file defines a plain global class. The
`DOKU_BASE` global (set by DokuWiki) is the base for all script URLs.

`script.js` load order (dependency order — base classes first, frameworks
last):

1. `plm/init.js` — Alpine provider registration + the column-filter
   click-outside handler
2. `plm/Api.js` — REST client
3. `plm/PageFragment.js` — fragment base interface
4. `plm/ItemContainer.js` — generic list/CRUD container
5. `plm/Revision.js`, `plm/Parts.js`, `plm/Products.js`,
   `plm/Masterdata.js` — view controllers
6. `plm/Application.js` — controller base class
7. `plm/BomNode.js`, `plm/BomControl.js` — BOM tree
8. `plm/PlmManager.js` — the admin SPA controller
9. `htmx.min.js` — ⚠️ **legacy, referenced nowhere** in the plugin
10. `alpine.min.js` — Alpine boots *after* every class exists, so
    `alpine:init` handlers can reference them all

🟠 **Every new `res/js/plm/*.js` file must be added to `script.js`** at the
right position. Nothing is discovered automatically — an unregistered file
is never loaded.

---

## 2. Alpine wiring

### 2.1 Provider registration (`res/js/plm/init.js`)

✅ Registered once, on `alpine:init`:

```js
document.addEventListener('alpine:init', () => {
    Alpine.data('plmCreateAdmin', (context) => new PlmManager(context));
    Alpine.data('plmCreateBom', (context) => new BomControl(context));
    // + document-level click handler: closes any open .col-filter
    //   <details> dropdown when the click lands outside of it
});
```

- The **admin SPA** shell (`res/html/plmadmin.html`) binds
  `x-data="plmCreateAdmin($plmContext)"`.
- The **BOM view** shell (`res/html/bommain.html`) binds
  `x-data="plmCreateBom($bomContext)"`.
- `BomNode` and every `ItemContainer` instance are **not** providers — they
  are plain classes whose instances become Alpine scopes via `x-data`
  expressions inside the fragments fetched at runtime.

### 2.2 The SPA flow (admin)

`PlmManager` (extends `Application`):

- **context** — the shell carries a JSON context with `config`, `params`
  (URL parameters), `permissions` (the user's PLM permissions, e.g.
  `['plm_read', 'plm_write']`), and `csrf`.
- **`init()`** — sets the static `Api.csrfToken` from the context, picks the
  default view (`params.view`, else `products`), and forwards the per-view
  URL parameters (`viewParams`: `revision → [revisionId, tab]`,
  `parts → [partId, tab]`).
- **`loadView(view, context)`** — instantiate the controller
  (`getViewControl`: `parts → Parts`, `revision → Revision`,
  `products → Products`, `masterdata → Masterdata`, else throw), fetch the
  fragment with `loadHtml(view)` (`GET pages/<view>` as plain text), then
  call the controller's `setup()` if it has one. The old view's content
  stays rendered until the new fragment arrives (the shell has a `loading`
  flag, not a blank screen).
- **`canWrite`** — `permissions.includes('plm_write')`; containers without
  write permission render no write UI (see §3.1).

---

## 3. `ItemContainer` — the generic list/CRUD container

🔵 Almost every table in the admin UI is an `ItemContainer`
(`res/js/plm/ItemContainer.js`, fragment `res/html/ItemContainer.html`).
It implements the `PageFragment` interface and wraps one `content/<view>`
endpoint.

### 3.1 Construction

```js
new ItemContainer(contentUri, metadata, defaultData, permissions)
```

- `contentUri` — the sub-service name (e.g. `'parts'`);
- `metadata` — the field and action definitions:
  - `fields[]` — each with `name`, `editable`, optional `hidden`,
    `noEditor`, `html` (a function `(item) => htmlString` for the table
    cell), `value` (a function for the plain display value), `choice`
    (the enum options, rendered as a dropdown in the editor and as a
    checkbox filter in the table header when `filter: true`), `selectFilter`
    + `selectState` (checkbox filter over a computed state, e.g. "selected
    in this variant"), `noFocus` (row action without focus-mode collapse);
  - `actions{}` — row buttons (icon + callback); when `null`, the defaults
    `edit` (pencil) and `delete` (trash) are installed. An action with
    `visibleToReaders: true` is shown to read-only users; `noRefresh: true`
    skips the post-action reload (navigation actions).
- `defaultData` — JSON used as the starting row for "create";
- `permissions` — gates the write UI (`canWrite`).

### 3.2 Data flow

| Method | Behavior |
|---|---|
| `loadItems(force)` | `GET content/<view>` (with the `hardFilter` query); refreshes the checkbox-filter state against the new content |
| `loadFiltered(filter)` | sets the `hardFilter` and reloads — used for server-side scoped tables (e.g. the revision's children table loads `{'parentId': revisionId}`) |
| `save()` | `PUT content/<view>/<id>` when the row has an id, else `POST`; then force-reload |
| `doEdit(item)` / `doCreate()` | enter edit mode with the row (or a clone of `defaultData`) |
| `doSubmit(action)` | `save` / `cancel` / `reset` / `delete` — the editor's button handler |

🔵 **Filtering is client-side** (the `filtersMatch(item)` row condition in
the fragment): checkbox filters (choice columns, select-state columns) and
text filters (case-insensitive substring over the plain field value). An
untouched/empty checkbox selection matches all rows — "all checked" is the
default, there is no separate "All" option. Retired enum values
(`active = 0`) render struck-through in tables and disabled with an
"(inactive)" suffix in editor dropdowns.

🟠 `html` callbacks produce **markup** — they run in `fieldHtml` (table
only), never in the editor or the filters. `value` callbacks must be
**synchronous** (they are used by the text filters' row condition).

---

## 4. `Api.js` — the REST client

✅ `res/js/plm/Api.js` — a thin client over `fetch`, one instance per
sub-service:

```js
const api = new Api('parts');          // → /doku.php?plm=/api/v1/content/parts
await api.all({ partId: 5 });          // GET, query params
await api.get(7);                      // GET <uri>/7
await api.put(7, payload);             // PUT <uri>/7   (JSON)
await api.post(payload);               // POST <uri>    (JSON)
await api.delete(7);                   // DELETE <uri>/7
await api.upload(file, onProgress, category);  // XHR, multipart
```

- **CSRF:** the static `Api.csrfToken` (set by `PlmManager.init()`) is
  added as the `X-Plm-Csrf` header on every `PUT`/`POST`/`DELETE` — by
  `fetch` and by the XHR upload alike.
- **Uploads use XHR, not fetch**, so `xhr.upload.onprogress` can drive a
  real progress percentage; the file is sent under the field name `file`,
  with an optional `category` field.
- **Errors:** `extractErrorMessage(xhr|response)` parses the JSON error
  body (`{"status", "message", "trace": null}`) and surfaces `message` to
  the user — even when the transport reports a generic content type.
- Fragments: `loadHtml(view)` in `Application.js` fetches
  `pages/<view>` with `all(null, false)` and returns the text.

---

## 5. The BOM tree — `BomControl` + `BomNode`

🔵 The BOM view (`plmbom2` macro, shell `bommain.html`) is a two-column
layout: a tree card on the left (search box, Expand all / Collapse all /
Refresh, the recursive tree, a live part-count footer) and a detail pane
on the right (part / revision / logo / usage / manufacturers / suppliers /
documents / compliance cards).

### 5.1 `BomControl` (the Alpine provider)

State: `searchQuery`/`searching`, `expandBusy`, `refreshing`, `rootCompliance`,
the cached `content/categories` payload. Notable methods:

| Method | Behavior |
|---|---|
| `init()` | resolves the variant from the context, loads the root node (the variant's root revision), `fetchPartCount()` |
| `expandAll()` | recursive, bottom-up fetch of **every** not-yet-loaded composite, then opens the whole tree; re-entrancy guard (`expandBusy`) + spinner |
| `collapseAll()` | `toggleAll(false)` on loaded nodes only |
| `refreshAll()` | `refreshLoaded()` — refetches the children of every **already loaded** composite, never touches unloaded nodes, never collapses |
| `fetchPartCount()` | `GET content/bom?variantId=…` → `{count, rohsAgg, reachAgg}` (server-side, any-match variant filter — the footer count can never drift from the tree) |
| `setNodeDetails(node)` | detail-pane fetch with a generation counter — the previous content stays (dimmed via the `switching` class) until the new fetch resolves, so selecting a node never flashes |
| `fetchManufacturers(partId)` / `fetchSuppliers(mpnId)` / `fetchDocuments(revisionId)` / `fetchLogo(revisionId)` | the detail-pane section fetches |
| `complianceManual(reg)` / `complianceAgg(reg)` / `complianceStatusLabel(value)` | the Compliance cards (manual status per regulation + the calculated aggregate, with deviation coloring) |
| `getCategoryIcon(categoryId)` / `getCategoryName(categoryId)` / `isCompositeCategory(categoryId)` | resolve against the cached categories payload |

### 5.2 `BomNode` (per-node Alpine scope)

Each tree row is a `<div x-data="sn">` whose `sn` is a `BomNode` instance
(fragment `bomnode.html`, fetched **once** via `pages/bomnode` — the row
renders itself recursively). State per node: `open`, `subnodes`
(`null` = "never fetched"), `searchVisible`, `searchDim`.

| Method | Behavior |
|---|---|
| `acquireSubNodes()` | lazy fetch `content/bom?id=<revisionId>&variantId=…` on first open; **reuses the existing child `BomNode` objects in place** (matched by occurrence index) instead of rebuilding them — each child is also the Alpine scope of its row, and rebuilding would leave rows rendering stale copies while the graph pointed at fresh objects. A reused, still-loaded composite is re-fetched recursively (this recursion is what gives `refreshLoaded()` its "refetch every loaded level" semantics). A `null` response is guarded as an empty list. |
| `load(revisionId)` / `assign(revision)` | add / re-point a BOM edge (the "add child" flow, using the `?parentId=…` assignable list) |
| `openClose()` | toggle `open` |
| `applySearch(query)` / `clearSearch()` / `matchesSearch(q)` | description/IPN substring match; matches + ancestors visible, non-matching siblings dimmed (`node-search-dim`); the open/close state is snapshotted when a search starts and restored on clear. **Subtree visibility is `x-show="control.searching ? searchVisible : open"`** — a `:class` state binding, not a `:class` toggle, because `:class` state bindings do not reliably apply in the `x-html`-injected fragment. |
| `expandAll()` / `refreshLoaded()` / `toggleAll(open)` | the recursive helpers the control drives |
| `complianceDots()` | the per-node RoHS/REACH dots (manual status vs. category requirement) |
| `hasCatIcon()` / `getCatIcon()` / `getCatName()` | the category-icon branch of the type-glyph slot |

### 5.3 Row rendering

The row is a grid: `chevron | type glyph | label | meta`.

- **Chevron** — `fa-angle-down`, only for composites.
- **Type glyph** — the **category icon** (`<img class="node-cat-icon">`)
  when the category has one, otherwise the FA glyph: `fa-sitemap`
  (assembly) / `fa-file-o` (component), both blue. The wiki ships
  **Font Awesome 4.5.0** — icon names must stay in that set.
- **Label** — optional `TOP` badge (root row only) + description + muted
  IPN.
- **Meta** — orange quantity pill + muted designators line (the root shows
  no meta).
- **States** — hover: orange tint; selected: orange tint + orange left
  accent bar.
- While children load: a centered `fa-spinner fa-spin` note; an empty
  composite shows an italic `fa-leaf` note.

---

## 6. The per-view controllers

| Controller | View | Responsibilities |
|---|---|---|
| `Products` | `products` | product/variant table, variant-parts table (category cell with icon), navigation into `parts`/`revision` views |
| `Parts` | `parts` | part table + the part-manufacturer / part-supplier sub-containers, category cell with icon |
| `Revision` | `revision` | the revision editor + tabs: **Documents** (default), **Children**, **Compliance**, **Logo** — tab from the URL param `tab` (only `documents` / `structure` / `compliance` / `logo` are honored). `docList` is an `ItemContainer` over `documents/<revisionId>` (edit = name + category, delete = row + file); `childList` is an `ItemContainer` with the `{'parentId': …}` hard filter; `saveCompliance()` issues a partial PUT of the four compliance fields; the Logo tab manages the per-revision logo upload/replace/remove |
| `Masterdata` | `masterdata` | the enum tables (categories with the icon upload widget, status, company types, document categories, companies) |

All of them extend `Application` (base class: `loadHtml(view)` =
`Api('pages/…').all(null, false)`; `init()` is a no-op — controllers expose
`setup()` instead, called by `PlmManager.loadView`).

---

## 7. SCSS / CSS build

🔵 The plugin styles its own UI — the source of truth is `scss/`:

| File | Scope |
|---|---|
| `scss/_plm-theme.scss` | the shared `:root` theme defaults (`--plm-*` custom properties) |
| `scss/style/01-plm-bom.scss` | the `.plm-bom` scope (BOM tree, detail pane) |
| `scss/style/02-plm-app.scss` | the `.plm-app` scope (admin views, tables, editors) |

They compile (python-sass/libsass, `output_style='expanded'`) to the
plugin's **`style.css`**, which DokuWiki's automatic `css_pluginstyles()`
loads **before** the wiki user CSS — no PHP registration needed. A
wiki-level `:root` override block re-themes the `--plm-*` properties to the
site theme; it loads later and wins per cascade.

Constraints that are easy to break:

- **libsass does not substitute SCSS variables in custom-property values** —
  `--x: $y;` emits the literal `$y`; interpolation (`--x: #{$y};`) is
  required.
- `rgba($y, a)` inside a custom property compiles to `rgba(#hex, a)`, which
  the CSS post-processor mangles to `#000`. Use pre-evaluated numeric
  `rgba(r, g, b, a)` (in the wiki override: `#{rgba($y, a)}`).
- Every color in the plugin SCSS references a custom property; there is one
  property per (color, alpha) pair — `rgba(var(--x), a)` must never be
  written.

🟠 **Deployment coupling:** the wiki `:root` override and the plugin
`style.css` ship together — deploying only one half breaks PLM styling.
The compile script lives in the wiki's own tooling (a standalone script,
not part of this plugin); the manifest files (`style.scss` etc.) are
**generated** — never edit them by hand, and rebuilding after an SCSS edit
is mandatory before the CSS can be committed.

🟠 New front-end markup must use classes that exist in the plugin SCSS (or
the SCSS must be updated in the same change) — there are no "inherited"
DokuWiki styles for the PLM UI.
