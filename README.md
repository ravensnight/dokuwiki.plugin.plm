# PLM Plugin for DokuWiki

**What it is:** a self-contained Product Lifecycle Management (PLM) system that
runs *inside* a DokuWiki installation. It ships a full Single Page Application
(SPA) for managing parts, part revisions, products, variants, bills of
materials (BOM), manufacturers/suppliers, documents, logos and category icons —
plus a read-only BOM explorer for any wiki page.

The plugin stores all data in a SQLite database (managed by the `sqlite`
plugin) and serves it through its own REST API. No external services are
required.

---

## Features

| Area | What you get |
|---|---|
| **Parts & revisions** | IPN-unique parts, revision tags, workflow status (e.g. In Progress / Released / Obsolete) |
| **Products & variants** | Products with named variants; each variant pins a *root revision* (the BOM top node) |
| **BOM engine** | Revision-to-revision BOM structure with quantity + designators, per-variant applicability (any-match filter), recursive CTE queries (count, ancestors, compliance) |
| **Manufacturers / suppliers** | MPN rows (unique manufacturer part number, optional product-page URL) and SPN rows (unique supplier part number per supplier, optional URL) |
| **Documents** | Per-revision document uploads (20 MB default limit) with document categories, rename, per-category drop canvases, authed download |
| **Logos & icons** | Per-revision logo (replace-on-reupload), per-category icon (used in the BOM tree) |
| **RoHS / REACH compliance** | Per-revision manual/auto status + comment, per-category requirement flags, worst-status BOM aggregation (calculated, never stored) |
| **BOM explorer** | `bom2` macro: interactive tree (search, expand/collapse, refresh, part count, compliance dots) with a detail pane |
| **Permissions** | Two DokuWiki groups (`plm_reader`, `plm_author`), CSRF protection, three-layer access gating (API / macro / UI) |

## Documentation index

| Document | Contents |
|---|---|
| [`docs/01-concepts.md`](docs/01-concepts.md) | Domain model: parts, revisions, BOM, compliance — with the logical object model diagram |
| [`docs/02-dependencies.md`](docs/02-dependencies.md) | DokuWiki, PHP, `sqlite` plugin, Alpine.js, SCSS build, optional tools |
| [`docs/03-installation.md`](docs/03-installation.md) | Setup, database auto-migration, groups, ACL, page examples |
| [`docs/04-configuration.md`](docs/04-configuration.md) | Macro JSON config, URL parameters, theme variables |
| [`docs/05-permissions.md`](docs/05-permissions.md) | Groups → permissions, API roles, CSRF, three-layer model |
| [`docs/06-page-integration.md`](docs/06-page-integration.md) | Macro syntax `<!plm:…!>`, parameters, deep links, error behavior |
| [`docs/07-user-guide.md`](docs/07-user-guide.md) | Per-view walkthrough: Products, Parts, Revision, Master Data, BOM |
| [`docs/08-troubleshooting.md`](docs/08-troubleshooting.md) | Migrations, CSRF 403s, known data issues, recovery procedures |
| [`docs/developer/README.md`](docs/developer/README.md) | Architecture overview, layers, SPA flow, file inventory |
| [`docs/developer/data-model.md`](docs/developer/data-model.md) | All 18 tables, physical ERD, migration mechanism, file storage |
| [`docs/developer/api.md`](docs/developer/api.md) | Complete REST API reference (all routes, payloads, status codes) |
| [`docs/developer/services.md`](docs/developer/services.md) | Service layer: facade, the 15 sub-services, factories, validation |
| [`docs/developer/persistence.md`](docs/developer/persistence.md) | Persistence layer: DAOs, base classes, layout migrations |
| [`docs/developer/frontend.md`](docs/developer/frontend.md) | Front-end: Alpine providers, controllers, ItemContainer, SCSS build |
| [`tools/plm-cli/README.md`](tools/plm-cli/README.md) | Console client (`plm-cli`): filesystem-like PLM navigation (`cd`/`ls`/`get`/`tree`/`search`) + confirmed writes (`create`, `delete`, `set`, `upload`, `assign`, `remove`) |

## Quick start

```text
<!plm:manager!>
```

```text
<!plm:bom2
{"variant": "EXAMPLE-PRODUCT-A", "admin-page": "plm:admin"}
!>
```

**Note:** The macro syntax is the **container form** `<!plm:…!>` — *not* the classic
DokuWiki `{{plm:…}}` double-brace form. Details and all parameters:
[`docs/06-page-integration.md`](docs/06-page-integration.md).

## Command line client

A native Python 3 console client for the PLM REST API ships in
[`tools/plm-cli/`](tools/plm-cli/) — standard library only, Python ≥ 3.9, no
pip packages. It exposes the PLM data as a navigable, filesystem-like
structure (`cd`, `ls`, `get`, `tree`, `search`, …) and adds confirmed
writes: `create`, `delete`, `set`, `upload` (documents into a revision),
`assign`/`remove` (BOM edges). Run `plm` for the interactive shell or
`plm <command> [path] [flags]` for a single-shot invocation. Full
reference: [`tools/plm-cli/README.md`](tools/plm-cli/README.md).

## Repository layout (short)

```
lib/plugins/plm/
├── action.php          # DokuWiki action plugin: REST API routing + CSRF token hook
├── syntax.php          # DokuWiki syntax plugin: <!plm:…!> container macro
├── init.php            # loads/registers all plugin PHP classes
├── script.js           # loads all JavaScript in fixed order
├── plugin.info.txt     # plugin metadata
├── db/                 # SQL migrations (update0001 = full schema, update0002 = index delta)
├── src/
│   ├── api/            # REST API route handlers
│   ├── macro/          # macro implementations (PlmAdmin, PlmBom2)
│   ├── persist/        # DAOs + database access (PlmDB, DbObject)
│   ├── service/        # business logic (PlmMgrService + 15 sub-services)
│   └── util/           # helpers (PlmAuth, PlmCsrf, writers, HTML builders)
├── res/
│   ├── html/           # SPA shell + per-view HTML fragments
│   ├── js/plm/         # Alpine.js controllers and helpers
│   └── js/             # bundled frameworks (alpine.min.js, htmx.min.js)
├── scss/               # SCSS sources (compiled to style.css)
├── tools/plm-cli/      # plm-cli console client (Python, stdlib only)
└── docs/               # this documentation
```

Full file inventory and layer responsibilities:
[`docs/developer/README.md`](docs/developer/README.md).

## Changelog

The plugin lives in a git repository; the authoritative changelog is the git
history. From inside the plugin directory:

```bash
git log --oneline
git log --stat -n 20
```

## Conventions used in these docs

- Status markers are plain text: **Verified:** checked against code ·
  **Note:** note/warning · **Quirk:** quirk/discrepancy · **Blocker:**
  error/blocker
- All diagrams are Mermaid, themed with the plugin palette (blue `#579DFF`,
  orange `#ED830D`).
- Code facts were verified against the source; file/line references point at
  the state this documentation was written.
