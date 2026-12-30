# AGENTS.md — PLM DokuWiki Plugin

## 1. Project Purpose

This plugin provides Product Lifecycle Management (PLM) capabilities for DokuWiki.

It implements PLM functionality for managing products, parts, master data, companies, versions, and related business objects.

The plugin extends DokuWiki and must follow its plugin architecture, lifecycle, security model, and conventions.

The existing source code is the primary reference for the actual implementation.

The plugin's living enhancement plan is `~/AI/plans/02-working/plm-enhancements-plan.md`
(rounds 1–13) — the source of truth for in-flight work. It lives in the local
plans repository (`~/AI/plans/`, outside this public repo); future per-round
plan files go there as well (status directories `0X-*`).

---

## 2. General Agent Instructions

### 2.1 Understand Before Changing

- Always inspect the relevant existing source files before implementing changes.
- Understand the existing architecture, class responsibilities, dependencies, and execution flow.
- Follow established implementation patterns instead of introducing alternative approaches.
- Search for existing implementations of similar functionality before creating new classes or methods.
- Reuse existing services, utilities, persistence classes, and JavaScript components whenever appropriate.
- Do not duplicate functionality that already exists.
- Do not introduce architectural changes unless explicitly requested or technically necessary.

### 2.2 Scope of Changes

- Implement only what is required for the requested task.
- Prefer small, focused, maintainable changes.
- Avoid unrelated refactoring.
- Never silently remove or change existing functionality.
- Preserve backward compatibility wherever reasonably possible.
- Do not modify DokuWiki core files.
- Do not modify third-party libraries unless explicitly requested.
- Do not introduce new dependencies without explaining their necessity.

### 2.3 Handling Uncertainty

- Never invent existing classes, methods, APIs, configuration options, database tables, or event hooks.
- Verify unfamiliar functionality against the actual source code or reliable documentation.
- If an implementation detail is unclear, investigate before making assumptions.
- If requirements are ambiguous, ask for clarification rather than implementing potentially incorrect behavior.

### 2.4 Commit Messages

Commit messages must always explain **what the change does and why**, not just name a file or use a
generic label.

- The subject line summarizes the change concisely (imperative mood, e.g. "Fix document upload 400…").
- The body explains **what** was changed and **why** — the problem it solves, the root cause if a fix,
  and any non-obvious decisions.
- Reference the relevant context (plan section, issue, or file) so a reader can trace the change.
- When a commit fixes a reported issue or implements a plan step, name it explicitly.
- Never use empty, placeholder, or vague messages (e.g. "fix", "changes", "update").
- One logical change per commit; if a commit contains unrelated changes, the message must cover each.
- Do not push unless explicitly asked; commit and push are separate actions.

---

## 3. Project Architecture

### 3.1 Dependencies

The project currently depends on:

- **Alpine.js:** JavaScript interaction framework.
- **SQLite:** Database functionality through the SQList DokuWiki plugin, which handles integration of SQLite database tables.

Respect the existing integration mechanisms.

Do not introduce alternative database access mechanisms or additional frontend frameworks without explicit justification.

### 3.2 PHP Files and Directories

| Location | Responsibility |
|---|---|
| `./action.php` | Main entry point for DokuWiki interactions and API requests |
| `./syntax.php` | Main entry point for macro rendering |
| `./init.php` | Loads and registers the plugin's custom PHP files |
| `./src/api` | REST API service implementations |
| `./src/macro` | PLM macro implementations and entry points for PLM functionality on DokuWiki pages |
| `./src/persist` | Database connectors and DAO implementations |
| `./src/service` | Business service implementations |
| `./src/util` | Shared helper and utility classes |

Important architectural rules:

- `action.php` and `syntax.php` include `init.php`.
- Keep the existing initialization and registration mechanism intact.
- Register new PHP classes and files according to the established conventions in `init.php`.
- Do not move responsibilities between architectural layers without a clear reason.

### 3.3 JavaScript Files and Directories

| Location | Responsibility |
|---|---|
| `./script.js` | Initializer that loads all required JavaScript files |
| `./res/js` | External JavaScript libraries |
| `./res/js/plm` | Project-specific JavaScript implementations |

Important rules:

- Every new project JavaScript file must be registered in `script.js`.
- Follow the existing loading order and dependency relationships.
- Do not assume that a JavaScript file is automatically loaded.
- Reuse existing frontend classes and utilities.
- Use Alpine.js according to the patterns already established in the project.

### 3.4 HTML Fragments

Location: `./res/html`

Contains HTML fragments and snippets loaded through the REST API into sections of the PLM manager page.

Rules:

- Follow existing fragment naming and organization conventions.
- Preserve the expected HTML structure and identifiers used by JavaScript.
- Avoid introducing duplicated markup.
- Escape dynamic output appropriately.
- Keep frontend fragments compatible with the existing Alpine.js components.

### 3.5 Database Scripts

Location: `./db/update*.sql`

Contains SQL initialization and update scripts responsible for maintaining the database schema.

Rules:

- Inspect the existing database schema before modifying it.
- Follow the established naming and versioning conventions for update scripts.
- Preserve existing data during schema changes.
- Consider existing installations when introducing schema updates.
- Avoid destructive operations unless explicitly required.
- Ensure update scripts behave correctly when applied according to the project's migration mechanism.
- Keep database changes compatible with SQLite and the existing SQList integration.
- Never assume that SQLite supports syntax or functionality from other database engines.

Migration facts (verified, SQList `SQLiteDB::applyMigrations`):

- The **live DB file is `data/meta/plmdb.sqlite3`** (from `$conf['metadir']`), *not* `db/`. `db/` only holds the `update*.sql` + `latest.version` migration files; `PlmDB::init()` passes `DOKU_PLUGIN.'plm/db'` as the *schema dir*, not the DB file location.
- Migrations are **version-gated**: `applyMigrations()` only runs when `currentDbVersion() < latestDbVersion()`. `currentDbVersion()` is read from the `opts` table (`dbversion`); `latestDbVersion()` from `db/latest.version`. Bumping `latest.version` to N does **not** re-apply migration N if the DB is already recorded at N.
- The SQL in each `update%04d.sql` is split by `dokuwiki\plugin\sqlite\Tools::SQLstring2array()` (a small state machine that handles `--` comments, `'...'` strings, and `;` statement separators). Keep statements `;`-terminated and free of embedded semicolons in strings.
- **If a migration leaves the DB at version N with a missing/partial table, it will NOT be re-applied automatically** (both versions read as N). Diagnose with a scratch-DB replay of the `update` file, then apply the SQL directly to `data/meta/plmdb.sqlite3` (additively) and reconcile `dbversion`. This exact incident happened for v2 / `plm_documents` on 2026-12-01 (see `~/AI/plans/02-working/plm-enhancements-plan.md` §10.2).

Consolidated migration set (2026-12-21, "1 snapshot + 1 delta"):

- `db/update0001.sql` = **live-schema snapshot** (all 18 tables as of 2026-12-21 + the 6 idempotent seed INSERTs). `db/update0002.sql` = the 3 `CREATE INDEX` statements. `db/latest.version` = `2`; live `opts.dbversion` = `2`. Fresh installs replay both files; existing installs are already at version 2 and get no-op checks.
- **The next new migration is `db/update0003.sql` + `latest.version` → 3.**
- Migration-file references elsewhere in this file (e.g. "added in `db/update0007.sql`") are **historical**: they name the original migration that introduced each change, superseded by the consolidation — the schema content they describe is now inside `update0001.sql`.

### 3.6 SPA rendering flow (verified)

- `syntax.php` renders the SPA shell from `res/html/plmadmin.html` via the `PlmAdmin` macro (`PlmBom2` uses `bommain.html`).
- `PlmManager.loadView(view, context)` instantiates the per-view controller, then fetches the fragment with `GET pages/<view>` (served by `src/api/PagesApi.php` from `PLM_HTML_DIR/<view>.html`) and injects it via `x-html="html"`.
- Alpine.js (bundled at `res/js/alpine.min.js`, **Alpine v3.17.4**) initializes the fragment's directives **at injection time**. Anything a fragment references (`x-data` providers, magics, helper functions) must therefore be **globally available** before the fragment is rendered.
- Alpine providers are registered in `res/js/plm/init.js` via `Alpine.data(name, factory)`. New providers must be added there, and the JS file that defines them must be registered in `script.js`.
- Only Alpine v3 directives are valid in fragments. Plain `ref="..."` is **not** an Alpine directive (use `x-ref`); `$wireModel`-style magics are only usable if explicitly registered with `Alpine.magic(...)`.
- Fragments must not rely on classes that are not styled: the PLM stylesheet only styles the classes present in the SCSS (see 3.7).

### 3.7 Styles and CSS build (verified)

- The PLM UI has **its own CSS in the plugin** (since 2026-12-17, CSS split; since 2026-12-18, split into BOM/App files): the **source of truth** for all functional PLM styles is `scss/_plm-theme.scss` (the shared `:root` theme defaults), `scss/style/01-plm-bom.scss` (the `.plm-bom` scope) and `scss/style/02-plm-app.scss` (the `.plm-app` scope); together they compile to the plugin's **`style.css`**, which DokuWiki's automatic `css_pluginstyles()` loads **before** the wiki user CSS — no PHP registration needed (the component dir must stay named `style`, output basename `style.css`).
- The wiki-level `07-plugin-plm.scss` (`<wiki>/scss/userall/07-plugin-plm.scss`) is now **only a `:root` theme-override block** (27 `--plm-*` custom properties) that re-themes the plugin colors to the wiki theme (values from `<wiki>/scss/_colors.scss`). The plugin SCSS sets `:root` defaults with identical values; the wiki block loads later and **wins per cascade** (verified in the rendered stream: plugin `:root` first, wiki `:root` second).
- All colors in the plugin SCSS reference CSS custom properties (`var(--plm-blue)`, `var(--plm-orange-15)`, …). There is **one dedicated property per (color, alpha) pair** — `rgba(var(--x), a)` must never be used, because LesserPHP (DokuWiki's `css.php`) mangles `rgba(var(...))`.
- **libsass/LesserPHP constraints (verified, do not re-test blindly):**
  - libsass does **not** substitute SCSS variables in custom-property values: `--x: $y;` emits literal `$y`. `#{}` interpolation is required (`--x: #{$y};`).
  - `rgba($y, a)` inside a custom-property value compiles to `rgba(#hex, a)`, which **LesserPHP mangles to `#000`**. The wiki override file therefore uses `#{rgba($y, a)}`, forcing libsass to pre-evaluate to numeric RGB `rgba(r, g, b, a)`, which LesserPHP leaves intact.
  - Compliance badge colors (`#2E7D32`, `#66BB6A`, …) are **literals** in the plugin SCSS, deliberately not theme variables.
- **The compile script is `scss-compile.py` in the wiki's own tooling** (a sibling local git repo next to the wiki, so `git revert` is the rollback). The VS Code on-save task runs it; it is not committed to the wiki repo.
- What the script does (read it before relying on the build):
  - Reads a **required `jobs:` list** from `<projectdir>/pipeline.yaml` under the `scss-compile:` key (missing/malformed `jobs` = hard error, no legacy flat fallback). Each job has `source` (scss dir) and `target` (css dir), both relative to the project dir. The wiki pipeline has two jobs: `scss → conf` (component `userall`) and `lib/plugins/plm/scss → lib/plugins/plm` (component `style`).
  - **Regenerates the manifest** `<scssdir>/<component>.scss` from the filesystem — it imports every `_*.scss` base partial and every component partial, both sorted (e.g. `scss/userall.scss`, `scss/style.scss`). The manifests are **generated files**; never edit their import lists by hand.
  - Compiles each component to `<cssdir>/<component>.css` using **python-sass (libsass), `output_style='expanded'`** — not Dart Sass, and not the npm `sass` package. A direct Dart Sass compile produces subtly different output (e.g. string quoting); prefer the official script.
  - **Incremental:** `python3 scss-compile.py <projectdir> <savedFile>` (VS Code passes `${relativeFile}`) rebuilds only the components affected by the saved file (base partial → all components of that job; component partial → only that component; manifest/CSS or file outside the job → skip). No second argument = full rebuild of all jobs. Edge case: **deleting** a partial triggers no save → stale manifest → run a manual full rebuild.
- Rules:
  - `conf/userall.css`, `scss/userall.scss`, `style.css` and `scss/style.scss` are all **generated** — never edit them by hand; change the partials instead.
  - New PLM UI markup must use classes that exist in the plugin SCSS (`scss/style/01-plm-bom.scss` for `.plm-bom`, `scss/style/02-plm-app.scss` for `.plm-app`), or the SCSS must be updated in the same change.
  - Building from a **dirty working tree** compiles uncommitted SCSS edits into the CSS as well (the on-save build behaves the same). Expect the CSS diff to contain other people's/in-progress SCSS changes; review it before committing.
  - The committed CSS can **lag behind** the working-tree SCSS if the on-save build has not run since the last edit. Verify with a rebuild, not by eye.
  - **Deployment coupling:** wiki `:root` override + plugin `style.css` ship together — deploying only one half loses or breaks PLM styling (the old `userall.css` no longer contains the functional PLM rules).
  - Never style PLM UI in DokuWiki core CSS or theme files.
  - A hidden-but-clickable file input pattern (for file pickers) needs explicit CSS; without it the native control stays visible and duplicates a custom button.

### 3.8 REST API routing (verified)

- All API requests go through `PlmMgrService::getSubService(name)`; the registered sub-service names are: `parts`, `versions`, `products`, `variants`, `companies`, `status`, `companytypes`, `categories`, `documents`, `documentcategories`, `partmanu`, `partsup`, `bom`, `revisionlogo` (added 2026-12-05) (plus `pages`, served by `PagesApi`, for fragments). `partmanu` (`PlmMgrPartManufacturer`) and `partsup` (`PlmMgrPartSupplier`) were added in Round 5 (2026-12-04, `beb558c`) for the MPN-scoped
manufacturer/supplier management.
- The `documentcategories` sub-service (`src/service/PlmMgrDocumentCategories.php`, added 2026-12-04, enum of the `plm_document_categories` table) backs the **Master Data → Document Categories** table (full CRUD via the generic `content/documentcategories` route → `ContentApi`, no dedicated API class) and feeds the per-category drop canvases on the Revision upload area. A document's category is stored on `plm_documents.category_id` (nullable FK → `plm_document_categories(id)`, `ON DELETE SET NULL`).
- The `documents` sub-service (`src/service/PlmMgrDocuments.php`, added 2026-12-01) backs the Revision "Documents" tab: it lists uploads for a revision, stores new uploads (multipart `file` field) under the plugin data dir, edits a document's name/category, deletes row + file, and serves a traversal-guarded download. Routes are handled by `src/api/DocumentsApi.php` (`case 'documents'` in `AbstractApi::handleRequest`):
  - `GET    documents/<revisionId>` → list (role: reader)
  - `POST   documents/<revisionId>` → upload (role: author); reads `$_FILES['file']`, **not** `php://input` JSON
  - `PUT    documents/<revisionId>/<docId>` → update name/category (role: author); reads JSON `php://input` (`{fileName, categoryId}`), calls `PlmMgrDocuments::update()` — name applied only when non-blank, category resolved via `resolveCategoryId()` (unknown → default `Other`); response is the transformed document
  - `DELETE documents/<revisionId>/<docId>` → delete (role: author)
  - `GET    documents/<revisionId>/<docId>/download` → stream bytes (role: reader)
- Adding a future sub-service means a new `src/service/PlmMgr*` class, a `case` in `PlmMgrService`, persistence in `src/persist`, a schema script in `db/update*.sql`, a `case` in `AbstractApi::handleRequest`, and the `require_once` lines in `init.php`.
- **Authorization & CSRF (implemented 2026-12-15):** `src/util/PlmAuth.php` is the **single** mapping from DokuWiki groups to internal PLM permissions: `plm_reader` → `plm_read`; `plm_author` → `plm_read`, `plm_write`. Legacy groups (`plm_read`/`plm_editor`/`plm_admin`) were migrated out and are **gone**. `AbstractApi::requireRole()` keeps the role names `reader`/`author` but resolves them via `PlmAuth::PERM_READ`/`PERM_WRITE`; **every** sub-service is gated, including the previously open `content/*` (`ContentApi`: GET → reader, POST/PUT/DELETE → author) and `pages/*` (`PagesApi`: reader). A user without either group gets 401/403 on the API and no PLM content at all. Macros (`PlmMacro::requireReadAccess`, used by `PlmAdmin`/`PlmBom2`) render only `<p class="plm-not-authorized">PLM not authorized.</p>` for users without `plm_read` — a second layer on top of the page ACL (`plm:*` is denied for `@ALL`, granted to `@plm%5freader`/`@plm%5fauthor`).
- **CSRF:** `src/util/PlmCsrf.php` — token is a 32-byte hex in `$_SESSION[DOKU_COOKIE]['plm']['csrf']`, exposed to the front-end as `csrf` in the macro context (alongside `permissions`); `res/js/plm/Api.js` sends it as the **`X-Plm-Csrf`** header on every state-changing request (`put`/`post`/`delete`/`upload`, fetch **and** XHR); `AbstractApi::handle()` verifies it **before** `handleCreate/handleUpdate/handleDelete` (missing/invalid → 403, after `requireAuthentication()` so an unauthenticated request still gets 401). **Basic-auth exemption:** requests with an `Authorization: Basic` header (curl, the `plm-parts-import` skill) skip CSRF verification — a browser cannot send Basic auth cross-site, so CSRF is structurally impossible there. The token is created in a `DOKUWIKI_STARTED` hook in `action.php` (`ensureCsrfToken`), **not** during macro rendering: `doku.php` calls `session_write_close()` *before* `act_dispatch()`, so a token minted later would never reach the session file and every subsequent API request would 403 with "CSRF token missing or invalid".

### 3.9 Revision "Documents" tab (implemented 2026-12-01)

The upload section in `res/html/revision.html` is **fully wired** (front-end + backend) and implemented end-to-end on 2026-12-01. No more "known gap". Current wiring:

- **Front-end:** state + handlers live on the **`Revision` controller** (`res/js/plm/Revision.js`) — `selectedFiles` (per file: `categoryId` assigned on arrival), `uploading`, `activeUpload`, `docCategories`, `dragCat` (per-canvas drag highlight), plus `onFileChosen`, `addFiles(files, categoryId)`, `defaultCategoryId()`, `categoryName()`, the per-canvas handlers `onCatDragEnter/Over/Leave/Drop`, `removeFile`, `uploadFiles`, `editDocument`, `getDocumentUrl`, `isDocumentPdf/Doc/Xls`, `getFileTypeName`, `formatFileSize`. The **upload area** renders **one small drop canvas per document category** (`.cat-canvas-list` / `.cat-canvas` in `revision.html`, styled in `scss/style/02-plm-app.scss`): dropping a file on a canvas assigns that category; the file picker (Choose File) assigns the default category (the row named `Other`). The old single `.file-drop-zone` is **gone** — do not reintroduce it. The pending-file preview table and the **attached-documents table** both show a Category column. `docList` is a `docList` `ItemContainer` built by `buildDocumentList()`: **edit + delete** actions — edit (icon `fa fa-pencil-square-o`, callback `editDocument` delegating to `this.docList.doEdit(item)`) opens the shared editor for the two editable fields `fileName` (free text) and `categoryId` (dropdown from `docCategories`); delete (callback `deleteDocument()`) removes row + file. Fields: name (download link + type icon via `html`; editable) / type / categoryId (display name via `html`; editable dropdown) / size / uploadedBy / uploaded-on, plus `formatDate()` and `escapeHtml()` helpers. Saving the editor issues `PUT documents/<revisionId>/<docId>` (`DocumentsApi::handleUpdate` → `PlmMgrDocuments::update()`). The fragment renders it exactly like `childList` (`<div x-data="docList" x-html="html()">`); the old `<ul class="doc-list">`, the `documents` array, the `uploadArea()` / `documentUpload()` providers and the `$wireModel` magic are **gone** — do not reintroduce them.
- **Upload transport:** `res/js/plm/Api.js::upload(file, onProgress, category)` uses **XHR** (not `fetch`) so real upload progress percent is available; the file is sent as `multipart/form-data` under the field name **`file`**, with the optional **`category`** field (omitted when null). Sequential single-file uploads (one request per file) to match the per-row status UI.
- **Backend:** `src/service/PlmMgrDocuments.php` (sub-service `documents`). Stored files live on the filesystem under the DokuWiki media folder `<wiki>/data/media/plm` (resolved from `$conf['mediadir']` via `fullpath()`, created on demand), named `documents/revision/<revisionId>/<bin2hex(random_bytes(16))>.<ext>` (layout introduced 2026-12-05 via `STORED_ROOT`; see `~/AI/plans/02-working/plm-enhancements-plan.md` §12.2). Only metadata + the **relative** `media_path` are stored in `plm_documents` (relative to the media base, so the base can move without a DB migration). Files are **never served from a direct URL** — `data/` is denied by `data/.htaccess`, and the download route (`.../<docId>/download`) is the only byte-serving route, authed + traversal-guarded (`str_starts_with($resolved, $dataDir)`). Two self-terminating, idempotent migrations run at the top of the data paths: `migrateLegacyFiles()` (legacy `DOKU_PLUGIN.'plm/data/documents'` → media base, run from `create()`) and `migrateLayout()` (bare `<base>/<revisionId>/` dirs → `documents/revision/<revisionId>/` + `media_path` rewrite, run from `getData()`/`create()`/`delete()`/`download()`).
- **Schema:** `plm_documents` (`db/update0002.sql` creates the table; `db/update0003.sql` adds the name column; `db/update0004.sql` adds `category_id`): `id`, `revision_id` (FK → `plm_part_revision(id)` ON DELETE CASCADE), `media_path`, `file_name`, `mime_type`, `size`, `uploaded_by`, `created_at`, `category_id` (nullable FK → `plm_document_categories(id)` ON UPDATE CASCADE ON DELETE SET NULL, added 2026-12-04). The on-disk name under `media_path` is a random hex id; the **original upload name** is kept in the `file_name` column (added v3, 2026-12-02). `Document::fileName()` returns `$file_name` when set, else falls back to `basename(media_path)` for legacy v2 rows where `file_name` is NULL.
- **Response shape** (from `PlmMgrDocuments::transform`): `{ id, revisionId, fileName, mimeType, size, created, uploadedBy, categoryId, categoryName, url }` — the on-disk path is **never** exposed; legacy rows return NULL for both category fields.

Full plan, design decisions, the v2 migration incident, and the (then) open issues: see `~/AI/plans/02-working/plm-enhancements-plan.md` (§10 = implementation status; §10.3 = open issues still to be filled in by the user).

### 3.10 Revision "Logo" (implemented 2026-12-05)

Per-revision logo, mirroring the document-upload pattern: dedicated `plm_revision_logo` table (`db/update0005.sql`, one row per revision, replace-on-reupload), files under the media base `<wiki>/data/media/plm/logos/revision/<revisionId>/<random-hex>.<ext>` (image extensions only), bytes served **only** via the authed + traversal-guarded `logo/…` routes in `src/api/LogoApi.php`:

- `GET    logo/<revisionId>` → object or `null` (role: reader)
- `POST   logo/<revisionId>` → upload/replace (role: author); multipart `file`
- `DELETE logo/<revisionId>` → delete row + file (role: author)
- `GET    logo/<revisionId>/download` → inline image bytes (role: reader)

Front-end: the Revision view manages the logo in a dedicated **"Logo" tab** (tab order **Documents, Children, Logo** — re-sequenced 2026-12-06, plugin `0ae318a`; Documents is the default; the `tab` URL param honors `documents`/`logo`/`structure`). In the BOM detail pane (`bommain.html`) the logo image sits in the panel header, **top right** (`.details-header`), with a default "profile image" placeholder (`fa-user` glyph — the wiki ships **Font Awesome 4.5.0**, so 4.7+ icons like `fa-user-circle-o` do not exist) when none is attached; the pane no longer flickers on node selection (previous content stays, dimmed via the `switching` class, until the new fetch resolves — `BomControl.setNodeDetails()` + generation counter). The same `db/update0005.sql` also drops the unused `plm_part_revision.reference` column — **do not re-add it**. Full details: `~/AI/plans/02-working/plm-enhancements-plan.md` §15.

### 3.11 BOM view — tree card (Round 7/7b, implemented 2026-12-09/10)

The BOM view (`PlmBom2` macro, `bommain.html`) is a two-column float layout:

- **Tree card (left, `.bom-tree-card`, 58%):** toolbar header (left: `fa-sitemap` glyph + "Bill of Materials" title + variant-name subtitle; right: search box with `fa-search` / `fa-times` clear, and three flat icon buttons **Expand all** `fa-search-plus` / **Collapse all** `fa-search-minus` / **Refresh** `fa-refresh` — the old **Toggle** `fa-compress` was removed in Round 8, §18.9), a tree body (`.bom-tree`) and a part-count footer (`.bom-tree-foot`, "N parts in tree", live). **Card chrome (Round 7b):** transparent background, thin blue border `rgba($logo_color_blue, 0.35)`, no shadow, 2% right gutter (`margin: 0 2% 20px 0`). **No internal scroll** — the card grows with the tree and the page scrolls.
- **Detail pane (right, `.bom-details`, 40%):** see §3.10 for the logo header; per-section cards for part / revision / logo / usage-in-BOM / manufacturers / documents, fed by `@node-details` from the tree rows. **Uniform attribute-name column (Round 11, §21.6):** every detail-pane table's first column (the `<th>` attribute name — IPN, Manufacturer, Revision Tag, …) has a fixed width of **112px** (`th:first-child { width: 112px; min-width: 112px }` under `.plm-bom .bom-details .section table` in `scss/style/01-plm-bom.scss`). The constant is the measured width of the longest label ("MANUFACTURER", 11px bold Open Sans + 0.03em letter-spacing + 16px padding ≈ 110.4px, content-box), rounded up — re-measure and re-apply it if an attribute label is ever lengthened.
- **Node rows (`.bomnode.html`, recursive fragment, served once via `pages/bomnode`):** grid row `chevron | type glyph | label | meta`. Chevron `fa-angle-down` (only for composites); type glyph **`fa-sitemap` (assembly) / `fa-file-o` (component), both blue** (Round 7b — replaced the `fa-folder`/`fa-cube` pair, which also existed in 4.5.0; icon names must stay in the shipped FA 4.5.0 set). Label: optional **TOP badge** (root row only) + description + muted IPN. Meta: **orange quantity pill** (`.qty-pill`, Round 7b) + muted designators line; the root part shows no meta (quantity is `0`/null in the payload). While children load, a centered `fa-spinner fa-spin` "Loading children…" note; an empty composite shows an italic `fa-leaf` "No children in this variant" note. **Row states (Round 7b):** hover = orange tint (0.08) + orange name; selection = orange tint (0.14) + orange underlined name + **orange left accent bar** (`$logo_color_orange` — the working-tree edit briefly kept the bar blue, the approved Option B of Round 7b unified it).
- **Subtree visibility:** `x-show="control.searching ? searchVisible : open"` — **not** a `:class` toggle (`:class` state bindings do not reliably apply in the `x-html`-injected fragment; see `~/AI/plans/02-working/plm-enhancements-plan.md` §16.5). Search: description/IPN substring match, matches + ancestors visible, non-matching siblings dimmed (`.node-search-dim`); the open/close state is snapshotted when a search starts and restored on clear.
- **Data flow:** lazy, unchanged — `BomNode.acquireSubNodes()` fetches `content/bom/<revisionId>?variantId=…` on first open, a `null` response is guarded as an empty list, collapsing caches `subnodes` (re-expand is instant). `BomControl` holds toolbar state (`searchQuery`, `searching`, `expandBusy`, `refreshing`) and `expandAll`/`collapseAll`/`refreshAll`/`partCount` (the `toggleAll` controller method was removed in Round 8, §18.9). **`partCount` is server-side (Round 9, §19):** it is a pure getter over `partCountValue`, which `fetchPartCount()` fills from `GET content/bom?variantId=…` → `{"count": N}` (`PartItemRef::countBOM` — recursive-CTE count of the full variant BOM, occurrences, any-match variant filter mirroring `buildBOMNodeData`); it is re-fetched on view init **and** on Refresh only — expand/collapse/search never touch it. The client-side node walk (`BomNode.countNodes`) is gone. **Expand all fetches (Round 8, §18.8):** `BomControl.expandAll()` → `BomNode.expandAll()` recursively fetches every not-yet-loaded composite bottom-up before opening the whole tree (`subnodes == null` ⇒ "never fetched"); a re-entrancy guard (`expandBusy`) makes a second click a no-op, and the button shows a spinner while the loop runs. **Refresh (Round 8, §18.9):** `BomControl.refreshAll()` → `BomNode.refreshLoaded()` refetches the children of every composite that is *already loaded* — never touches unloaded nodes, never collapses the tree; guarded by `refreshing` + spinner. `BomNode.toggleAll(open)` is kept for Collapse all (it still only flips `open` on loaded nodes). **Child reuse on refetch (Round 10, §20.3 A1):** `acquireSubNodes()` reuses the existing child `BomNode` objects *in place* (matched by occurrence index) instead of rebuilding them, because each child is also the Alpine `x-data` scope of its row (`bomnode.html` binds `x-data="sn"` once at row init and `x-for` keeps the row element for a known key without re-evaluating `x-data`) — rebuilding left rows rendering stale copies while the graph pointed at fresh objects, so **Expand all / Collapse all / search appeared dead after a Refresh**. A reused, still-loaded composite is re-fetched recursively (that recursion is what gives `refreshLoaded()` its "refetch every loaded level" semantics). The Round 8 snapshot machinery (`_snapshot()`) is deleted — no longer needed.
- **Design tokens:** all in `scss/style/01-plm-bom.scss` (`.plm-bom` scope, top-level `margin-bottom: 15px`); colors via the `--plm-*` custom properties (blue for card border / toolbar / type glyphs / TOP badge, orange for hover / selection / quantity pill; defaults equal the wiki theme values, re-themed by the wiki `:root` override — see §3.7).
- Full history and decisions: `~/AI/plans/02-working/plm-enhancements-plan.md` **§16 (Round 7)** and **§17 (Round 7b)**.

### 3.12 Part category icons (implemented 2026-12-11)

Each PLM part category (`plm_categories`) can carry an **icon image** — its own file, **not** a Font Awesome class — uploaded via a drag-and-drop area in the Master Data **Categories** tab. In the plmbom2 BOM tree the icon **replaces** the Assembly/Component type glyph when one is set. Plan: `~/AI/plans/04-done/category-icons-plan.md` (IMPLEMENTED & CLOSED 2026-12-11).

- **Schema:** `plm_category_icon` (`db/update0006.sql`, `db/latest.version` → 6): `id`, `category_id` (UNIQUE, FK → `plm_categories(id)` **ON DELETE CASCADE**), `media_path` (relative to the media base), `file_name` (original upload name), `mime_type`, `size`, `uploaded_by`, `created_at`. One row per category, replace-on-reupload (mirrors `plm_revision_logo`).
- **Storage:** `<media>/plm/icons/partcategories/<categoryId>/<random-hex>.<ext>` (`STORED_ROOT = 'icons/partcategories'`). Image extensions only (`png/jpg/jpeg/gif/webp/svg/bmp` via `TYPE_MIME_BY_EXT`); original name in `file_name`; bytes served **only** via the authed + traversal-guarded download route (`str_starts_with($resolved, $dataDir)`), never a direct URL.
- **Backend:** `src/persist/CategoryIcon.php` (CRUD, mirrors `RevisionLogo`); `src/service/PlmMgrCategoryIcon.php` (sub-service `categoryicon`: `getData` / `create` (multipart `file` from `$_FILES`) / `delete` / `download(int $categoryId)`); `src/api/CategoryIconApi.php` (routes, own private `positiveInt`). Registered in `init.php` (three `require_once`s), `PlmMgrService` (`case 'categoryicon'` + `downloadCategoryIcon(int $categoryId)`), and `AbstractApi::handleRequest` (`case 'categoryicon'`).
- **API routes** (role gates mirror the logo routes):
  - `GET    categoryicon/<categoryId>` → object or `null` (reader)
  - `POST   categoryicon/<categoryId>` → upload/replace (author), multipart `file`
  - `DELETE categoryicon/<categoryId>` → delete row + file (author)
  - `GET    categoryicon/<categoryId>/download` → inline image bytes (reader); URL shape `/doku.php?plm=/api/v1/categoryicon/{categoryId}/download`
- **Payload:** `PlmMgrCategories::getCategoryData()` adds **`iconUrl`** (the download-route URL, or `null`) and **`iconName`** (original file name, or `null`). The BOM tree caches `content/categories` once at init, so no extra fetch per node.
- **Master Data UI:** the Categories tab's per-row **"Icon"** field. The field spec is `editable: false`, **`noEditor: true`**, `html: (item) => this.iconRowHtml(item)` (it is deliberately **not** `hidden` — hidden fields don't render in the table; `noEditor` suppresses the pointless readonly input in the editor). `res/html/ItemContainer.html` gained one additive change: the editor loop honors the `noEditor` flag (`x-show="!f.hidden && !f.noEditor"`). `iconRowHtml` renders three states: **staged** (local object-URL thumbnail + upload spinner or cancel → `clearIconFile()` revokes the URL), **attached** (preview + Replace/Remove), **none** (a clickable drop canvas). Upload is `new Api('categoryicon/' + categoryId).upload(file)` then `loadItems(true)`; remove is a confirm + `new Api('categoryicon').delete(categoryId)`.
- **File picker:** a **single shared hidden input** in `masterdata.html` (the Categories tab: `x-ref="iconInput"`, `class="file-input-hidden"`, `accept` = png/jpeg/gif/webp/svg+bmp), armed per row via `pendingIconId` in `pickIconFile(categoryId)`; `onIconChosen($event)` resets `input.value` so re-picking the same file re-fires. The drop canvas is also **click-to-pick** (`@click.prevent="pickIconFile(id)"`, title "Drop an image here, or click to choose"), mirroring the revision-logo canvas. One shared input rather than one per row: per-row inputs would live inside `x-html`-injected cells re-created on `loadItems()`, making `$refs` lookups fragile.
- **BOM tree:** `bomnode.html` type-glyph slot is an `x-if` pair — `<img class="node-type node-cat-icon">` when the category has an icon, the FA glyph (`fa-sitemap`/`fa-file-o`) otherwise; grid template unchanged; tooltip/alt = category name on the image branch. `BomControl.getCategoryIcon(categoryId)` (null-safe) and `BomNode.hasCatIcon()`/`getCatIcon()`/`getCatName()` delegate to the control. Markup-only change — the Round 10 in-place child reuse means no rebuild logic is affected.
- **Category tables (2026-12-11, plan §9.8 → revised §9.9):** four tables render their Category cell as **`<icon> Name`** — the *category's* icon inline left of the name, plain `Name` when the category has no icon, empty for null/unknown category: **Parts** (the `categoryId` field's table `html`), **Part Revisions** (a `part_categoryId` field with `choice` + `html`), **Revision → Children** (`Revision.js` childList `part_categoryId`, `html` added), **Products → root part selection** (`Products.js` variantParts `part_categoryId`, `html` added). No backend field, no migration: each controller's `categoryCellHtml(item, key)` resolves the id against its cached `content/categories` payload and renders `<img class="part-cat-icon">` (the authed download-route URL only) + escaped name; `html` callbacks affect the table only, so the editor dropdowns are untouched. (The first §9.8 shape — a separate leading icon column — was reverted per user feedback; see plan §9.9.) SCSS: `.part-cat-icon` (inline-block 16×16, `object-fit: contain`, `vertical-align: middle`) under `.plm-app .plm-module table` in `scss/style/02-plm-app.scss`.
- **SCSS:** `.node-cat-icon` (18×18px square, `object-fit: contain`, the same 18px grid column as the glyph) in `scss/style/01-plm-bom.scss`; the `.icon-canvas` / `.icon-widget*` / `.icon-error` block in `scss/style/02-plm-app.scss`. `style.css` is generated — rebuild after any SCSS edit (§3.7).

### 3.13 RoHS/REACH compliance (implemented 2026-12-16, Round 12)

Per-revision RoHS/REACH status + per-category requirement flags + recursive BOM aggregation. Full history: `~/AI/plans/02-working/plm-enhancements-plan.md` §23; approved plan `~/AI/plans/2026-12-16-plm-rohs-reach-compliance.md`.

- **Schema (`db/update0007.sql`, `db/latest.version` → 7):** `plm_part_revision`: `rohs_status`/`reach_status` (TEXT NOT NULL DEFAULT 'unknown'; enum `unknown`/`auto_conform`/`reviewed_conform`/`non_conform`) + `rohs_comment`/`reach_comment` (TEXT NULL, two separate columns); `plm_categories`: `rohs_required`/`reach_required` (INTEGER NOT NULL DEFAULT **1** — both on; switch off via Master Data). `non_conform` is never set automatically.
- **API:** no new sub-service/route — the four revision fields are in the `content/versions` payload (`WebObjectsFactory::buildRevisionData()`) and editable via the existing `PUT content/versions/<id>` (`PlmMgrVersions::update()`: enum check + comment required for `reviewed_conform`/`non_conform`, partial PUTs OK). Category flags ride the category CRUD (`rohsRequired`/`reachRequired`, 1/0).
- **Aggregation:** `PartItemRef::compliancePairs(db, rootRevisionId, variantId?, extraRoots?)` — recursive Pairs-CTE (cycle guard, any-match variant filter like `countBOM`); per regulation only nodes whose category requires it count, and the aggregate is **always the worst status** of the counted nodes (severity order `non_conform` > `unknown` > `auto_conform` > `reviewed_conform`): none → `not_applicable`, one `non_conform` → `non_conform`, else one `unknown` → `unknown`, else one `auto_conform` → `auto_conform`, else `reviewed_conform` (`combineCompliance()`). The legacy aggregate value `conform` is never produced anymore but is still mapped defensively by the front-end. `PlmMgrBOM::countBOM()` answers `{"count", "rohsAgg", "reachAgg"}`; `getChildren()` attaches `rohsAgg`/`reachAgg` to every child node (one query per fetch). The aggregate is **calculated, never stored**, and BOM-scoped (not in the plain revision payload).
- **BOM GET semantics (verified 2026-12-26):** `GET content/bom` is one route with parameter-driven branches in `PlmMgrBOM::getData()`: no params → `getAll` (every revision as a BOM node, the CLI's `/bom` discovery source); path form `content/bom/<revisionId>` (or `?id=`) → `getChildren` (optionally `?variantId=`); `?variantId=` alone → `countBOM`; `?parentId=` → the revisions assignable to that parent (server-side cycle guard: ancestors + self excluded, already-assigned rows with qty>0 **included**); `?usedin=<revisionId>` → **reverse BOM** (added 2026-12-26, commit `c6abf65`, via `PartItemRef::byChildVersionId()`): one `buildBOMNodeData` payload per parent item row carrying the parent's `variantIDs` — the basis of the CLI's `used-in` view and the round 2/3 `assign`/`remove` cycle guards.
- **Front-end:** Revision view tab order **Documents / Children / Compliance / Logo** (the Compliance tab: status dropdowns per regulation, comment, requirement indicator, read-only calculated aggregate; `Revision.js` `saveCompliance()` → partial PUT). plmbom2: per-node compliance dots in the tree (`BomNode.complianceDots()`, `.node-compliance` in `bomnode.html`), detail-pane Compliance section with manual + calculated status + deviation coloring (`complianceDeviation()`: orange warn / red bad), root aggregate from the `countBOM` call (`BomControl.rootCompliance`), deep link into the revision tab. Master Data: the two requirement checkboxes on the Categories tab (`Masterdata.js`).
- **Skill pair:** `plm-kicad-export` produces the per-row `compliance` findings (provider structured data first — Mouser `ROHSStatus`/`REACH-SVHC`, Farnell `rohsStatusCode` + SVHC attribute — then `pdftotext` document parsing; signals `conform`/`non_conform`/`mention`; `--no-fetch` ⇒ null); `plm-parts-import` pushes only explicit `conform` as `auto_conform` + composed comment (`Auto: <quelle>[, <datum>]: <befund>`) via the partial `PUT content/versions/<revId>`, **only when the stored status is still `unknown`** — a manual (or already auto) status is never overwritten and is reported per row. `non_conform`/`mention` are review notes only, never auto-set.

### 3.14 Part IPN & description generation in the import/export skills (implemented 2026-12-16)

The `plm-kicad-export` → `plm-parts-import` skill pair (`.agents/skills/`) now enriches part master data — **no plugin or schema change**, pure skill-script behavior. Plan: `~/AI/plans/2026-12-16-plm-desc-ipn-enrichment.md` (closed, with before/after table of the first live run).

- **Export `specs` object** (per BOM row): footprint-derived `size`/`metric`/`package`/`package_token` (always, from `parse_footprint()`; custom footprints → null, never guessed) + `polarity` (`polar`/`unpolar`, symbol Description first — "Unpolarized" checked before "polarized" — then lib_id base name `Device:C`→unpolar, `Device:CP*`→polar) + best-effort `power`/`voltage`/`tolerance` from the datasheet PDF via `pdftotext` (label-anchored; a label line carrying ≥2 value matches is discarded as a table row — the KEMET family-datasheet case; `--no-fetch` ⇒ all null).
- **Import IPN/description:** `kind_of()` picks the part kind (designator prefix primary, `C`-designated + `polarity == 'polar'` ⇒ `electrolytic`; text-keyword fallback, else `default`). The IPN comes from the templates in the local (gitignored) config `build/plm-config.json` `naming.templates` — resistor `{prefix}R{value}-{size}-{power}`, capacitor `{prefix}C{value}-{size}-{voltage}`, electrolytic `{prefix}EC{value}-{size}-{voltage}`, inductor `{prefix}L{value}-{size}`, diode `{prefix}D{value}-{size}`, ic `{prefix}IC{value}-{package}`, switch `{prefix}SW-{value}`, default `{prefix}{value}`. Value notation: decimal separator takes the unit letter (`4,7nF` → `4n7`), tolerance deliberately **not** in the IPN; non-SMD packages fall back to `package_token` (`SOD123`, `TQFP32`). The description is English with **only present** attributes in fixed order (power, voltage, tolerance, polarity `polar`/`unpolar`, package). Text types (diode/ic/switch/…) use the normalized KiCad description, **not** the PDF values (family-datasheet values can contradict the symbol description; the PDF values still ride in `specs` for reference). Foreign-CSV rows without `specs` keep the legacy path unchanged.
- **Re-import of an existing MPN** (skip rows with `specs`): `plan` recomputes IPN/description and, when they differ from the live part, schedules a migration (`updates` block) with a **collision check** against the live IPNs *and* all IPNs planned elsewhere in the same run (`planned_ipns` map, casefolded); a collision flags the row `error: true` (plan exit 1, `apply` stops on it). Apply issues **one** full-payload `PUT content/parts/<id>` per migrated part (the service always writes `ipn` + `description` + `categoryId`, so the live part is re-read and unchanged fields passed back) and refreshes its indexes so a later row cannot plan into a just-migrated IPN. Idempotent: re-planning after an apply yields 0 updates.

### 3.15 Revision tag convention (enforced 2026-12-24, commit `c2923e0`)

A revision tag must be **addressable as a single path segment** and **must not repeat the part IPN** — the CLI path already carries `/parts/<category>/<ipn>/<tag>`. Two rules, enforced on write:

- **No `/` in a tag** — hard-rejected in `src/persist/Revision.php::save()` (the single choke point for part-creation auto-revision *and* the `versions` create/update API used by web UI + CLI). Error: `Revision tag must not contain "/" (path-addressing convention).` Existing data no longer contains `/` (see below); any new write with `/` fails with HTTP 400 and leaves the stored tag unchanged.
- **IPN-free, plain tag** — `src/service/PlmMgrParts.php::create()` now creates the auto-revision with the plain tag **`Rev. A`** (previously `"<IPN> / Rev. A"`). The `plm-parts-import` skill creates parts via the API and therefore inherits `Rev. A` automatically — no skill change was needed.

**Data migration (WP1, done 2026-12-24):** the 40 pre-existing tags (all of which carried the IPN prefix + ` / ` separator) were rewritten in one transaction to the plain form — **39 × `Rev. A`** + **1 × `v1.rev1`** (id 32, whose separator was `_`). Backup: `~/AI/backups/plmdb-2026-12-24-tag-migration.sqlite3`. Plan + full 40-row mapping table: `~/AI/plans/02-working/2026-12-24-plm-tag-migration.md`. Verified after the run: 0 tags outside `{Rev. A, v1.rev1}`, 0 tags containing `/`, no `(part_id, tag)` duplicates, composite `ipn - tag` globally unique.

> Note: the composite BOM-node segment used by the CLI (`<IPN> - <Tag>`) is built *from* the (now IPN-free) tag, so after the migration every composite is `<IPN> - Rev. A`-style and unambiguous. IPN-prefix *discouragement* in tags remains a soft convention (no enforcement beyond the `/` hard-reject).

---

## 4. JavaScript Class Architecture

### 4.1 Controller / Service Classes (verified)

The controller/provider files that exist in `./res/js/plm` are:

| Class | Responsibility |
|---|---|
| `PlmManager` | SPA controller: loads views, injects fragments |
| `Application` | Base class for controllers (`loadHtml`, `init`) |
| `Parts`, `Products`, `Companies`, `Masterdata`, `Revision` | Per-view controllers |
| `BomControl`, `BomNode` | BOM tree (toolbar state + per-node state) |
| `ItemContainer` | Container building block (item lists, CRUD) |
| `Api` | Thin REST client |
| `init.js` | Registers Alpine providers via `Alpine.data(...)` |

### 4.2 Utility Classes

| Class | Responsibility |
|---|---|
| `PageFragment` | Abstract interface for page fragments that can render HTML content |

Important rules:

- Preserve the existing class responsibilities.
- Follow existing initialization and lifecycle patterns.
- Avoid unnecessary global variables and shared mutable state.
- Keep business logic separate from presentation where the existing architecture allows it.
- Check whether existing classes already provide the required functionality before adding new methods or classes.

---

## 5. PHP Development Guidelines

- Follow the PHP version and coding conventions actually supported by the project.
- Respect existing namespace, class naming, and file naming conventions.
- Use clear and descriptive method and variable names.
- Prefer small methods with well-defined responsibilities.
- Use appropriate type declarations when compatible with the project's PHP requirements.
- Handle null values and missing data explicitly.
- Validate external input before using it.
- Handle exceptions and errors consistently with existing project conventions.
- Avoid deprecated PHP functionality.
- Avoid unnecessary dependencies and abstractions.
- Do not suppress errors using the `@` operator.
- Do not introduce strict typing globally without considering compatibility with existing code.

---

## 6. DokuWiki Integration Guidelines

- Follow the actual DokuWiki plugin architecture used by this project.
- Respect the distinction between action, syntax, service, API, persistence, and utility responsibilities.
- Use existing DokuWiki integration points and APIs.
- Verify unfamiliar DokuWiki methods, events, hooks, and plugin interfaces before using them.
- Respect DokuWiki's page rendering and request lifecycle.
- Use the existing plugin initialization mechanism.
- Respect DokuWiki's configuration and localization conventions.
- Never bypass DokuWiki's authentication or authorization mechanisms.
- Never modify DokuWiki core files to implement plugin functionality.

The actual supported DokuWiki version must be determined from the project configuration and compatibility requirements. Do not assume a particular version.

---

## 7. REST API and Service Layer

The API implementation resides in `./src/api`.

Business services reside in `./src/service`.

Rules:

- Follow existing API routing and request-handling patterns.
- Keep HTTP/API concerns separate from business logic.
- Reuse existing service classes whenever appropriate.
- Validate all incoming parameters.
- Validate object identifiers and relationships before performing operations.
- Return consistent response structures.
- Handle invalid requests and exceptional conditions gracefully.
- Respect authorization requirements for every operation.
- Do not expose internal exceptions, filesystem paths, credentials, or sensitive information in API responses.
- Do not create new API conventions when an established pattern already exists.

The main service entry point for API calls is `PlmMgrService`.

Inspect its existing implementation before extending API functionality.

---

## 8. Database and Persistence Guidelines

The persistence layer resides in `./src/persist`.

Rules:

- Keep database access within the established persistence layer.
- Follow existing connector and DAO patterns.
- Reuse existing database utilities.
- Avoid embedding SQL statements directly in presentation or frontend code.
- Use parameterized queries for values originating from external input.
- Validate database identifiers and dynamically constructed SQL fragments separately.
- Handle missing records and database errors explicitly.
- Respect existing transaction handling.
- Preserve referential and business-data integrity.
- Consider the impact of schema changes on existing installations.
- Never delete or overwrite existing business data as a side effect of an unrelated operation.

For database changes, inspect the relevant SQL update scripts and existing DAO implementations first.

---

## 9. Security Requirements

Security is mandatory and must not be sacrificed for convenience.

### 9.1 Input Validation

Treat all external input as untrusted, including:

- HTTP request parameters.
- REST API payloads.
- User-provided form values.
- Database values.
- Uploaded files.
- URL parameters.

Validate data according to its expected type, format, and business meaning.

### 9.2 Output Encoding

- Escape output according to its context.
- Use HTML escaping for HTML content.
- Use appropriate escaping for HTML attributes.
- Handle URLs safely.
- Never assume database content is safe for HTML output.
- Avoid unsafe DOM insertion and HTML rendering.

### 9.3 Authorization and Access Control

- Respect DokuWiki ACL permissions.
- Verify authorization on the server side for every protected operation.
- Never rely solely on frontend visibility or disabled buttons for access control.
- Do not bypass DokuWiki authentication or permission checks.

### 9.4 CSRF and State-Changing Operations

- The DokuWiki core ships **no** CSRF tokens; the PLM plugin implements its own (`PlmCsrf`, `X-Plm-Csrf` header, Basic-auth exemption) — see §3.8.
- Verify protection for state-changing API requests.
- Do not introduce state-changing endpoints without appropriate authorization and CSRF protection.

### 9.5 Filesystem and Execution Security

- Prevent path traversal.
- Restrict filesystem operations to explicitly intended locations.
- Never execute untrusted input as shell commands, PHP code, or SQL.
- Never expose internal paths, credentials, or sensitive information in API responses.
- All file uploads are stored under the DokuWiki media base (see §3.9/§3.10); on-disk names are random hex ids, and bytes are served only via authed + traversal-guarded download routes (`str_starts_with($resolved, $dataDir)`), never from a direct URL.
- Resolve upload extensions against an explicit allow-list (e.g. image extensions for the logo, document types for uploads) before writing to disk.
