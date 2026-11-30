# AGENTS.md — PLM DokuWiki Plugin

## 1. Project Purpose

This plugin provides Product Lifecycle Management (PLM) capabilities for DokuWiki.

It implements PLM functionality for managing products, parts, master data, companies, versions, and related business objects.

The plugin extends DokuWiki and must follow its plugin architecture, lifecycle, security model, and conventions.

The existing source code is the primary reference for the actual implementation.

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

### 3.6 SPA rendering flow (verified)

- `syntax.php` renders the SPA shell from `res/html/plmadmin.html` via the `PlmAdmin` macro (`PlmBom2` uses `bommain.html`).
- `PlmManager.loadView(view, context)` instantiates the per-view controller, then fetches the fragment with `GET pages/<view>` (served by `src/api/PagesApi.php` from `PLM_HTML_DIR/<view>.html`) and injects it via `x-html="html"`.
- Alpine.js (bundled at `res/js/alpine.min.js`, **Alpine v3.17.4**) initializes the fragment's directives **at injection time**. Anything a fragment references (`x-data` providers, magics, helper functions) must therefore be **globally available** before the fragment is rendered.
- Alpine providers are registered in `res/js/plm/init.js` via `Alpine.data(name, factory)`. New providers must be added there, and the JS file that defines them must be registered in `script.js`.
- Only Alpine v3 directives are valid in fragments. Plain `ref="..."` is **not** an Alpine directive (use `x-ref`); `$wireModel`-style magics are only usable if explicitly registered with `Alpine.magic(...)`.
- Fragments must not rely on classes that are not styled: the site-wide stylesheet only styles the classes present in the SCSS (see 3.7).

### 3.7 Styles and CSS build (verified)

- The PLM UI has **no CSS of its own in the plugin**. It is styled by the wiki-level stylesheet at the repository root.
- Source of truth: `../scss/userall/07-plugin-plm.scss` (PLM rules) plus `../scss/_colors.scss` (color variables such as `$logo_color_blue`).
- **The compile script is `scss-compile.py` in the sibling `synthhead-tools` repo** (`<wiki>/../synthhead-tools/web/scss-compile.py`). The VS Code on-save task linked in the developer's setup runs this script; it is not committed to the wiki repo.
- What the script does (read it before relying on the build):
  - **Regenerates the manifest `scss/userall.scss`** from the filesystem — it imports every `_*.scss` base partial and every `userall/*.scss` component partial, both sorted. So `userall.scss` is itself a **generated file**; never edit its import list by hand.
  - Reads `scss-compile.source` / `scss-compile.target` from `pipeline.yaml` at the wiki root (`scss` / `conf`).
  - Compiles each component (sub-directory of `scss/`, currently `userall`) to `conf/<component>.css` using **python-sass (libsass), `output_style='expanded'`** — not Dart Sass, and not the npm `sass` package. A direct Dart Sass compile produces subtly different output (e.g. string quoting); prefer the official script.
  - Invocation: `python3 <synthhead-tools>/web/scss-compile.py <wiki-root> userall` (arguments: workspace dir, component name).
- Rules:
  - `conf/userall.css` and `scss/userall.scss` are **generated** — never edit them by hand; change the partials (e.g. `07-plugin-plm.scss`) instead.
  - New PLM UI markup must use classes that exist in `07-plugin-plm.scss`, or the SCSS must be updated in the same change.
  - Building from a **dirty working tree** compiles uncommitted SCSS edits into the CSS as well (the on-save build behaves the same). Expect the CSS diff to contain other people's/in-progress SCSS changes; review it before committing.
  - The committed CSS can **lag behind** the working-tree SCSS if the on-save build has not run since the last edit. Verify with a rebuild, not by eye.
  - Never style PLM UI in DokuWiki core CSS or theme files.
  - A hidden-but-clickable file input pattern (for file pickers) needs explicit CSS; without it the native control stays visible and duplicates a custom button.

### 3.8 REST API routing (verified)

- All API requests go through `PlmMgrService::getSubService(name)`; the registered sub-service names are: `parts`, `versions`, `products`, `variants`, `companies`, `status`, `companytypes`, `categories`, `bom` (plus `pages`, served by `PagesApi`, for fragments).
- There is **no** `upload`/`documents` sub-service yet. Adding one means a new `src/service/PlmMgr*` class, a `case` in `PlmMgrService`, persistence in `src/persist`, and a schema script in `db/update*.sql`.

### 3.9 Known gap: revision.html "Documents" tab (status: incomplete feature)

The upload section in `res/html/revision.html` is **markup only** and currently non-functional:

- Alpine providers `uploadArea()` and `documentUpload()` are referenced but **defined nowhere**.
- `$wireModel` and the helpers `getFileTypeName`, `formatFileSize`, `removeFile`, `isDocumentPdf`, `isDocumentDoc`, `isDocumentXls`, `getDocumentUrl` are **defined nowhere**.
- **CSS: done** (2026-11-30) — all upload-related classes (`file-input-hidden`, `file-drop-zone`, `upload-*`, `status-badge`, `progress-*`, `doc-*`, `empty-state`, `explanation`) are now styled in `07-plugin-plm.scss` under `.plm-app .plm-module`. This fixes the visible symptoms (hidden native file input, visible drop zone).
- **JS + backend: still missing** — the tab remains non-functional until the providers/magics (above) and an upload endpoint exist.
- There is no backend upload endpoint and no document storage.

See `revision-upload-plan.md` for the full analysis and the remaining work (Option B).

---

## 4. JavaScript Class Architecture

### 4.1 Core Classes

| Class | Responsibility |
|---|---|
| `PageFragment` | Abstract interface defining the contract for page fragments that can render HTML content |
| `ItemContainer` | Manages containers for PLM items, including CRUD operations |

### 4.2 Service Classes

| Class | Responsibility |
|---|---|
| `AppControl` | Application control functionality |
| `BOMControl` | BOM (Business Object Model) control functionality |
| `PartDetails` | Version management functionality |
| `Masterdata` | Master data management functionality |
| `Part` | Part management functionality |
| `Product` | Product management functionality |
| `Company` | Company management functionality |

### 4.3 Utility Classes

| Class | Responsibility |
|---|---|
| `Page` | Page loading and rendering utilities |

Important rules:

- Preserve the existing class responsibilities.
- Follow existing initialization and lifecycle patterns.
- Avoid unnecessary global variables and shared mutable state.
- Keep business logic separate from presentation where the existing architecture allows it.
- Check whether existing classes already provide the required functionality before adding new methods or classes.

### 4.4 JS class names — current state (verified)

The class table in section 4.2 is **out of date**. The controller/provider files that actually exist in `./res/js/plm` are:

- `PlmManager` — the SPA controller (loads views, injects fragments).
- `Application` — base class for controllers (`loadHtml`, `init`).
- `Parts`, `Products`, `Companies`, `Masterdata`, `Revision` — per-view controllers.
- `BomControl`, `BomNode` — BOM tree.
- `ItemContainer`, `PageFragment` — reusable building blocks.
- `Api` — thin REST client.
- `init.js` — registers Alpine providers via `Alpine.data(...)`.

Update the 4.2 table to match before relying on it.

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

- Respect DokuWiki's existing CSRF protection mechanisms.
- Verify protection for state-changing API requests.
- Do not introduce state-changing endpoints without appropriate authorization and CSRF protection.

### 9.5 Filesystem and Execution Security

- Prevent path traversal.
- Restrict filesystem operations to explicitly intended locations.
- Never execute untrusted input as shell commands, PHP code, or SQL.
- Never expose
