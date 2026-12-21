# Developer Guide — Overview

🔵 This chapter (`docs/developer/`) is the multi-file developer reference for the
PLM plugin: the layer architecture, the SPA rendering flow, and one document per
layer (data model, API, services, persistence, front-end). The user-facing
chapters ([01](../01-concepts.md)–[08](../08-troubleshooting.md)) explain what the
plugin *does*; this chapter explains how it is *built*.

> Badge legend used across all docs:
> 🔵 core concept / info · 🟠 note / warning · ✅ verified against code ·
> ⚠️ quirk / discrepancy · 🔴 error / blocker

| File | Contents |
|---|---|
| [README.md](README.md) | Layer architecture, file inventory, SPA rendering flow, script load order |
| [data-model.md](data-model.md) | Physical schema (18 tables), object↔table mapping, migration mechanism, BOM CTEs, file storage layout |
| [api.md](api.md) | Complete REST API reference: routing, all 15 sub-services, special routes, error format, CSRF |
| [services.md](services.md) | `PlmMgrService` facade, the 16 `PlmMgr*` sub-services, `WebObjectsFactory`, validation rules |
| [persistence.md](persistence.md) | `PlmDB`, `DbObject`/`DbEnum`, the 16 DAOs, data-dir migrations |
| [frontend.md](frontend.md) | Alpine.js SPA: providers, controllers, `ItemContainer`, `Api.js`, BOM tree, SCSS build |

---

## 1. Layer architecture

🔵 The plugin follows a strict layered architecture. Dependencies point
downwards only; no layer reaches across another.

```
┌─────────────────────────────────────────────────────────────────┐
│ Front-end (browser)                                             │
│   res/js/plm/*.js  (Alpine.js SPA, vanilla JS, no build step)   │
│   res/html/*.html  (HTML fragments, fetched at runtime)         │
│   script.js        (loads all JS in dependency order)           │
│   scss/            (compiled to style.css, loaded automatically)│
└────────────────────────────────┬────────────────────────────────┘
                                 │  HTTP  /doku.php?plm=/api/v1/...
┌────────────────────────────────▼────────────────────────────────┐
│ API layer  (src/api)                                            │
│   AbstractApi   routing + auth + CSRF + error handling          │
│   ContentApi    generic content/* CRUD                          │
│   DocumentsApi / LogoApi / CategoryIconApi   file routes        │
│   PagesApi      serves res/html fragments as text/html          │
├─────────────────────────────────────────────────────────────────┤
│ Service layer  (src/service)                                    │
│   PlmMgrService  singleton facade, sub-service registry         │
│   PlmMgr*        one business service per sub-service           │
│   WebObjectsFactory  row → API-payload transforms               │
├─────────────────────────────────────────────────────────────────┤
│ Persistence layer  (src/persist)                                │
│   PlmDB        singleton PDO access (SQList/SQLiteDB wrapper)   │
│   DbObject / DbEnum   abstract DAO base classes                 │
│   16 DAOs      one class per table (+ static query helpers)     │
├─────────────────────────────────────────────────────────────────┤
│ Database  (db/ → SQLite via the SQList plugin)                  │
│   data/meta/plmdb.sqlite3   (live DB, WAL mode)                 │
│   db/update*.sql + db/latest.version   migrations               │
└─────────────────────────────────────────────────────────────────┘
```

Two side channels bypass the API layer entirely:

- **Macros** (`src/macro/`) — `PlmAdmin` and `PlmBom2` render the SPA shell
  (a single `<div>` with `x-data`) directly during page rendering, with a
  server-side authorization check (`PlmAuth`). See
  [06-page-integration.md](../06-page-integration.md).
- **File storage** (`data/media/plm/`) — uploaded bytes live on the
  filesystem; only the API download routes serve them. See
  [data-model.md §7](data-model.md#7-file-storage-layout).

### 1.1 Entry points and initialization

| File | Role |
|---|---|
| `action.php` | Registers two `DOKUWIKI_STARTED` hooks: `handleAjax` (all `/doku.php?plm=/api/v1/...` requests) and `ensureCsrfToken` (persists the CSRF token in the session) |
| `syntax.php` | Registers the two macros (`plm` admin + BOM views) |
| `init.php` | Loads **all** PHP classes via `require_once`, in dependency order: utilities → persistence → factories/services → API → macros. Defines `PLM_HTML_DIR` |
| `script.js` | Loads all front-end JS (see §3.3) |

✅ `action.php::handleAjax` calls `$event->preventDefault()` +
`stopPropagation()` for every request whose `?plm=` parameter starts with
`/api/v1/`, so DokuWiki never continues processing the request after the API
handler runs. Anything else (e.g. a plain wiki page URL) is passed through
untouched.

---

## 2. File inventory

```
lib/plugins/plm/
├── action.php                  # API dispatch + CSRF-token hook
├── syntax.php                  # macro registration
├── init.php                    # PHP class loading (dependency order)
├── script.js                   # front-end JS loader (dependency order)
├── plugin.info.txt             # plugin metadata
├── db/
│   ├── update0001.sql          # complete schema snapshot (18 tables + seeds)
│   ├── update0002.sql          # index delta (3 indexes)
│   └── latest.version          # 2
├── src/
│   ├── api/                    # AbstractApi, ContentApi, DocumentsApi,
│   │                           # LogoApi, CategoryIconApi, PagesApi
│   ├── service/                # PlmMgrService, 16× PlmMgr*, WebObjectsFactory,
│   │                           # HtmlBaseFactory, PartFormFactory, PartListFactory
│   ├── persist/                # PlmDB, DbObject, DbEnum + 16 DAOs
│   ├── macro/                  # PlmMacro, PlmAdmin, PlmBom2, RenderContext
│   └── util/                   # PlmAuth, PlmCsrf, Writer, RenderWriter,
│                               # ResponseWriter, HtmlBuilder, HtmlContext,
│                               # SubstitutionUtility
├── res/
│   ├── html/                   # plmadmin.html, bommain.html, bomnode.html,
│   │                           # parts.html, products.html, masterdata.html,
│   │                           # revision.html, ItemContainer.html
│   ├── js/
│   │   ├── alpine.min.js       # bundled Alpine v3.17.4
│   │   ├── htmx.min.js         # bundled but referenced nowhere (legacy)
│   │   └── plm/                # init.js, Api.js, PageFragment.js,
│   │                           # ItemContainer.js, Application.js, PlmManager.js,
│   │                           # Parts.js, Products.js, Masterdata.js,
│   │                           # Revision.js, BomNode.js, BomControl.js
│   └── (font assets)
├── scss/                       # _plm-theme.scss, style/01-plm-bom.scss,
│                               # style/02-plm-app.scss  → compiled style.css
└── docs/                       # this documentation
```

⚠️ `res/js/htmx.min.js` is loaded by `script.js` but **no code in the plugin
references htmx** — it is a legacy artifact of an earlier iteration. See
[08-troubleshooting.md §4](../08-troubleshooting.md) for the quirk table.

---

## 3. The SPA rendering flow

🔵 The UI is a single-page application that lives on a normal DokuWiki page.
A macro embeds the SPA shell; the views are HTML fragments fetched from the
API and injected by Alpine.js.

### 3.1 Sequence

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#579DFF','primaryTextColor':'#F7F7F7','primaryBorderColor':'#ED830D','lineColor':'#579DFF','secondaryColor':'rgba(87,157,255,0.1)','tertiaryColor':'#0F0F0F','fontSize':'14px'}}}%%
sequenceDiagram
    participant U as Browser
    participant W as DokuWiki (page render)
    participant M as Macro (PlmAdmin/PlmBom2)
    participant P as PagesApi
    participant A as Alpine.js
    participant C as ContentApi

    U->>W: GET wiki page
    W->>M: render macro
    M->>M: PlmAuth check (no plm_read → static "not authorized" <p>)
    M-->>U: SPA shell div (x-data, x-init, context JSON)
    U->>A: Alpine boots shell
    A->>A: PlmManager.init() → Api.csrfToken set
    A->>P: GET pages/<view> (text/html fragment)
    P-->>A: fragment HTML
    A->>A: x-html inject → Alpine initializes fragment directives
    A->>C: GET content/<subservice>?filter (JSON)
    C-->>A: data rows → rendered by the view controller
```

Key facts (✅ verified):

1. **Macro rendering is the only server-side HTML.** The shell div carries
   the view name, URL parameters, the permission list, and the CSRF token as
   a JSON context; the fragment is fetched *after* Alpine boots.
2. **Fragments initialize at injection time.** Alpine v3 initializes
   `x-data`/directives when the fragment HTML is injected via `x-html`.
   Everything a fragment references (providers, helpers) must therefore be
   **globally available** before injection — which is why all providers are
   registered once at `alpine:init` (see §3.2) and all JS is loaded eagerly
   (see §3.3).
3. **Fragment routing is flat.** `PagesApi` serves exactly one file:
   `PLM_HTML_DIR/<view>.html`. The recursive BOM tree is special:
   `bomnode.html` is a fragment that renders *itself* recursively (each node
   row is its own `<div x-data="sn">`), so one `pages/bomnode` fetch serves
   the whole tree at any depth.
4. **View switching is fetch-and-inject.** `PlmManager.loadView(view,
   context)` instantiates the per-view controller, fetches the fragment,
   injects it, then calls the controller's `setup()` — the old view's content
   stays on screen until the new one is ready (no flash).

### 3.2 Alpine provider registration

🔵 Alpine providers are registered in `res/js/plm/init.js`, once, on
`alpine:init`:

```js
document.addEventListener('alpine:init', () => {
    Alpine.data('plmCreateAdmin', (context) => new PlmManager(context));
    Alpine.data('plmCreateBom', (context) => new BomControl(context));
    // + a document-level click handler that closes open column-filter
    //   dropdowns (.col-filter details) when clicking outside of them
});
```

- The **admin SPA** (`plmadmin.html`) binds `x-data="plmCreateAdmin($plmContext)"`
  → `PlmManager`.
- The **BOM view** (`bommain.html`) binds `x-data="plmCreateBom($bomContext)"`
  → `BomControl`.
- The per-row BOM node state `BomNode` and every `ItemContainer` are *not*
  providers — they are plain classes whose instances become Alpine scopes via
  `x-data` expressions inside the injected fragments.

🟠 Rule for new fragments: never reference a class or helper that is not
globally defined by the time the fragment is injected. There is no module
system and no lazy loading.

### 3.3 JavaScript load order

✅ `script.js` appends `<script>` tags in this exact order (base classes
before derived classes; the frameworks last, so `alpine:init` fires after
every class definition exists):

1. `plm/init.js` — provider registration (see §3.2)
2. `plm/Api.js` — REST client
3. `plm/PageFragment.js` — fragment base interface
4. `plm/ItemContainer.js` — generic list/CRUD container
5. `plm/Revision.js`, `plm/Parts.js`, `plm/Products.js`, `plm/Masterdata.js` —
   view controllers
6. `plm/Application.js` — controller base class
7. `plm/BomNode.js`, `plm/BomControl.js` — BOM tree state + controller
8. `plm/PlmManager.js` — admin SPA controller
9. `htmx.min.js` — legacy, unused (see §2)
10. `alpine.min.js` — bundled Alpine v3.17.4

🟠 Every new `res/js/plm/*.js` file **must** be added to `script.js` at the
right position in this chain. A file that is not registered is never loaded —
nothing is discovered automatically.

---

## 4. Cross-cutting mechanisms

### 4.1 Authorization

✅ All authorization is server-side. `src/util/PlmAuth.php` is the **single**
mapping from DokuWiki groups to PLM permissions (`plm_reader` → read,
`plm_author` → read+write). Every API route calls `requireRole('reader'|
'author')` (see [api.md §2](api.md#2-authentication--authorization)); the macros render
a static "not authorized" paragraph instead of the SPA shell when the user
lacks read permission; the wiki page ACL is a second, independent layer. See
[05-permissions.md](../05-permissions.md).

### 4.2 CSRF

✅ State-changing requests (POST/PUT/DELETE) carry the header
`X-Plm-Csrf`; the token lives in the session and is minted during
`DOKUWIKI_STARTED` (before DokuWiki closes the session). Requests with a
`Authorization: Basic` header (curl, scripts) are exempt. Full details:
[api.md §5](api.md#5-csrf-protection).

### 4.3 Styling

🔵 The plugin styles its own UI via `scss/` → compiled `style.css` (loaded
automatically by DokuWiki *before* the wiki user CSS). All colors reference
`--plm-*` custom properties so the wiki can re-theme the plugin without
touching it. Build system, libsass/LesserPHP constraints, and the deployment
coupling: [frontend.md §7](frontend.md#7-scss--css-build).
