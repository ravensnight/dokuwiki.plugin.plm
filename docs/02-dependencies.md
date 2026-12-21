# Dependencies

🔵 The plugin has exactly **one plugin dependency** (the `sqlite` plugin) and
a small set of runtime prerequisites. Everything else is bundled with the
plugin or provided by the wiki.

> Badge legend: 🔵 info · 🟠 note/warning · ✅ verified · ⚠️ quirk · 🔴 blocker

## 1. Plugin dependencies

| Dependency | Required for | Verified |
|---|---|---|
| **`sqlite` plugin** (SQList) | SQLite database access, the schema-dir migration mechanism (`SQLiteDB::applyMigrations`), the `opts` version bookkeeping | ✅ |

🟠 `plugin.info.txt` intentionally has **no** `depends` line anymore: an
earlier version declared `depends struct`, but the struct plugin is not
used anywhere in the code (grep-verified) and the declaration was removed in
the 2026-12-21 metadata cleanup.

## 2. Runtime prerequisites

| Requirement | Version | Notes |
|---|---|---|
| **DokuWiki** | `Mort` (`2026-07-14d`) | verified from the wiki `VERSION` file; the plugin uses the `DOKUWIKI_STARTED`/`DOKUWIKI_STARTED_BEFORE` events, `$_SESSION[DOKU_COOKIE]`, `fullpath()`, and the `$INPUT` global — all standard Mort APIs |
| **PHP** | ≥ 8.1 (running: **8.5.4**) | the code uses readonly properties, `#[Override]`, `str_starts_with`, and the `never` return type |
| **SQLite** (bundled with PHP) | — | the live DB file is `data/meta/plmdb.sqlite3` (WAL mode) |
| **Web server** | Apache (mod_php or PHP-FPM) | the CSRF Basic-auth exemption falls back to `$_SERVER['PHP_AUTH_USER']` (mod_php) when `HTTP_AUTHORIZATION` is absent |

## 3. Bundled JavaScript (ships with the plugin, `res/js/`)

| File | Purpose |
|---|---|
| `alpine.min.js` | **Alpine.js 3.17.4** — the SPA framework; loaded *last*, after all plugin scripts |
| `htmx.min.js` | ⚠️ bundled but **not referenced** by any plugin script or HTML fragment (grep-verified); legacy of an earlier architecture |

The plugin scripts in `res/js/plm/` are loaded by `script.js` in a **fixed
order** (init → Api → PageFragment → ItemContainer → Revision → Parts →
Products → Masterdata → Application → BomNode → BomControl → PlmManager).
New files must be registered there — nothing is auto-discovered. Details:
[developer/frontend.md](developer/frontend.md).

## 4. Provided by the wiki (not bundled)

| Asset | Version / location | Used for |
|---|---|---|
| **Font Awesome** | **4.5.0** (wiki theme) | all icon glyphs. ⚠️ Only FA 4.5.0 icon names exist — 4.7+ names (e.g. `fa-user-circle-o`) do **not** render |
| **Wiki theme + `:root` PLM override** | `scss/userall/07-plugin-plm.scss` | re-themes the 27 `--plm-*` custom properties to the wiki palette (loads after the plugin CSS and wins per cascade) |
| **SCSS build** | `scss-compile.py` — a standalone compile script from the wiki's own tooling (not part of this plugin), driven by a `pipeline.yaml` | compiles the plugin `scss/` partials into `style.css` |

The plugin's own SCSS (`scss/_plm-theme.scss`, `scss/style/01-plm-bom.scss`,
`scss/style/02-plm-app.scss`) sets `:root` defaults with identical values, so
the plugin is styled even without the wiki override block — but the two halves
**ship together** (deploying only one loses or breaks PLM styling). Full
build rules: [developer/frontend.md §7](developer/frontend.md).

## 5. Optional tooling (development / skills only)

| Tool | Required for |
|---|---|
| `pdftotext` (poppler-utils) | `plm-kicad-export` skill: parsing RoHS/REACH mentions from datasheet PDFs |
| `curl` | provider fetching in the export skill; ntfy notifications |
| `git` | changelog (the git history of the plugin repo is the changelog — see the root README) |
| PHP CLI | all database verification scripts (the snippets in [08-troubleshooting.md](08-troubleshooting.md) use PHP PDO — no `sqlite3` CLI needed) |
