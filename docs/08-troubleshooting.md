# Troubleshooting

Diagnosis recipes for the recurring failure modes: migration state, the
historical v2 incident, CSRF 403s, database hygiene, and known quirks.

**Tooling note:** if the `sqlite3` CLI is not available on your host, all
database inspection can be done through PHP PDO — the snippets below are
copy-paste ready.

## 1. Migration state — how to check and how it can break

### 1.1 Check the current state

```bash
php -r '
$db = new PDO("sqlite:/path/to/wiki/data/meta/plmdb.sqlite3");
echo "dbversion: " . $db->query("SELECT val FROM opts WHERE opt=\"dbversion\"")->fetchColumn() . "\n";
echo "latest:    " . trim(file_get_contents("lib/plugins/plm/db/latest.version")) . "\n";
'
```

Both numbers must be equal on a healthy installation (`2` since the
2026-12-21 consolidation). The exact runtime behavior
(`SQLiteDB::applyMigrations()`, called from the `SQLiteDB` constructor, i.e.
on **every** request that opens the database):

- **equal** → the method returns immediately — no work at all, no `VACUUM`.
- **differing** → the pending migration files (`update%04d.sql` for every
  version between the two numbers) are replayed,
  each in its own transaction; the version number advances per file and a
  single `VACUUM` runs once at the end. If a file is missing or fails, the
  transaction rolls back, the error surfaces, and the database stays at the
  old version — every subsequent request retries and fails the same way
  until the file is restored or the version numbers are reconciled.

### 1.2 Why migrations can silently *not* run (version gating)

Migrations are **version-gated**: `applyMigrations()` runs only
`for ($v = current + 1 … latest)`. Two consequences that have actually bitten
this project:

- **A broken migration file that already advanced the version number is never
  re-applied.** The DB records the version *after* the file's transaction
  committed, so a later discovery that the file was incomplete (missing
  table, wrong column) does not trigger a replay.
- **Downgrading the version number replays nothing backwards** — it only
  causes *newer* files to be re-played; already-applied SQL is never undone.

### 1.3 The historical v2 / `plm_documents` incident (2026-12-01)

**Blocker:** What happened: the v2 migration created the `plm_documents` table
incompletely; the DB ended up recorded at version 2 with a broken/missing
table. Because current = latest, **no re-run ever happened** and the
Documents tab 500'd.

**Verified:** The fix procedure (the standard recipe, reusable for any future case):

1. **Diagnose with a scratch-DB replay:** copy the migration SQL files into a
   fresh scratch database in order, compare its `sqlite_master` against the
   live DB — the delta *is* what is missing.
2. **Apply the missing SQL directly** to the live DB (additively — here:
   create the table), keeping `dbversion` consistent.
3. **Reconcile** `opts.dbversion` with `db/latest.version` afterwards.

For the 2026-12-21 consolidation the same recipe was used in the safe
direction (live DB set to 1, the real `update0002.sql` played by the
mechanism itself — see [03-installation.md §3.2](03-installation.md)).

## 2. "Everything suddenly 403s" — CSRF diagnosis

The single most common auth failure: `{"status":403,"message":"CSRF token
missing or invalid"}` on state-changing requests.

Checklist, in order:

1. **Is the token minted at the right time?** It is created in a
   `DokuWIKI_STARTED`/`BEFORE` hook in `action.php`. `doku.php` calls
   `session_write_close()` right after that event — a token minted later
   (e.g. only during macro rendering) **never reaches the session file**, so
   every subsequent API request 403s. Verify: the macro context JSON
   (search the rendered page for `"csrf"`) carries a 64-char hex token.
2. **Is the header sent?** The SPA sets `Api.csrfToken` from the context in
   `PlmManager.init()`; `Api.js` attaches it as **`X-Plm-Csrf`** on every
   `put`/`post`/`delete`/`upload`. Check the request headers in the browser
   dev tools.
3. **Session vs. Basic auth:** with a browser session, CSRF is mandatory.
   Only requests carrying `Authorization: Basic …` (curl, the import skill)
   are exempt. A page opened with Basic auth and a session simultaneously
   still gets the session path.
4. **401 vs. 403:** 401 (`Authentication required`) = not logged in at all;
   403 (`Forbidden`) = logged in but missing `plm_read`/`plm_write` (wrong
   or no group — [05-permissions.md §1](05-permissions.md)); 403
   (`CSRF token missing or invalid`) = token problem per above.

## 3. Database hygiene — the known pre-existing FK violations

**Note:** `PRAGMA foreign_key_check` on the reference database reported **10
pre-existing violations** (verified 2026-12-21). They are **legacy test
data**, not corruption introduced by a migration, and are deliberately *not*
"fixed" by deleting business rows without a decision:

| Table | Rows | Dangling reference | Content |
|---|---|---|---|
| `plm_part_item` | 3 rows (2 FKs each) | `parent_version_id` and `child_version_id` point at revisions that no longer exist | BOM edges with small quantities and a handful of designators — clearly test data |
| `plm_manufacturer_part` | 2 rows (2 FKs each) | `part_ipn_id` and `manufacturer_id` point at a part and a company that no longer exist | MPNs of the form `TST-MPN-*` — clearly test data |

Reproduce:

```bash
php -r '
$db = new PDO("sqlite:/path/to/wiki/data/meta/plmdb.sqlite3");
foreach ($db->query("PRAGMA foreign_key_check") as $r) echo json_encode($r) . "\n";
'
```

**Note:** Consequence: the dangling BOM edges are **not visible** in the BOM engine
(the CTEs follow existing `plm_part_revision` rows), so they are inert but
should be cleaned up with an explicit decision: delete the rows (test data)
or restore the missing parents. Do *not* rely on `ON DELETE CASCADE` to find
them — the parents are already gone.

## 4. Known quirks (documented, not bugs)

| # | Quirk | Where | Status |
|---|---|---|---|
| 1 | Stale macro docblocks: `PlmAdmin.php` / `PlmBom2.php` still document the classic `{{plm:manager}}` form, but the real syntax is the **container** form `<!plm:…!>` | `src/macro/` | **Quirk:** docblock only — the code is correct; see [06-page-integration.md §1](06-page-integration.md) |
| 2 | `htmx.min.js` is bundled in `res/js/` but **not referenced** by any script or fragment | `res/js/` | **Quirk:** legacy of an earlier architecture, harmless |
| 3 | **Font Awesome 4.5.0** is the wiki's icon set — FA 4.7+ icon names (e.g. `fa-user-circle-o`) do not render; only 4.5.0 names are safe | wiki theme | **Quirk:** constraint, see [02-dependencies.md §4](02-dependencies.md) |
| 4 | `plm_part_substitutes` exists in the schema (with FKs + indexes) but has **no DAO, service, API or UI** — the table is unreachable from the application | `db/update0001.sql` | **Quirk:** reserved structure, see [01-concepts.md §8](01-concepts.md) |
| 5 | `admin-page` values may be legacy page IDs with a `:content` suffix; DokuWiki resolves them via redirect — plain page IDs are the clean choice | wiki content | **Quirk:** works, but keep the value in sync with the manager page |
| 6 | `plm_product_variant_item` (flat variant-level revision+quantity list) is a **separate** table from the recursive BOM (`plm_part_item`) — they can drift | schema | **Quirk:** design fact, see [01-concepts.md §6.2](01-concepts.md) |

## 5. Quick failure → cause table

| Symptom | First check |
|---|---|
| Manager page shows `PLM not authorized.` | user has no `plm_reader`/`plm_author` group (and the page ACL is fine) |
| Page renders, SPA says `Html could not be loaded.` | the `pages/<view>` fragment fetch failed — check the view name in the URL and the `pages` API (403 if not `plm_read`) |
| SPA renders but a section 500s | PHP error log (the macro never renders traces into the page — see [06-page-integration.md §7](06-page-integration.md)) |
| BOM tree stays empty | `variant` name in the macro config doesn't match any `plm_product_variant.variant_id` (case-sensitive) |
| `Unknown PLM component: <type>` | typo in the first macro line (`manager` / `bom2` only) |
| Upload fails with 400/500 | file > 20 MB (`DEFAULT_MAX_SIZE`), or `$_FILES['file']` missing (the upload field name is literally `file`) |
| Document/logo/icon download 403/404 | download is only served through the authed `…/download` routes — direct media URLs are denied by `data/.htaccess` (deny-all); see [05-permissions.md](05-permissions.md) |
| BOM pane shows stale data after a refresh | check the `Refresh` button actually ran (spinner); the child-reuse mechanism refetches only *loaded* levels by design |
| Plugin errors out with a SQL error on every request | `opts.dbversion` < `db/latest.version` and a pending migration file is missing or failing — see §1.1 |

## 6. Backups & rollback

- **Database:** the live file is `data/meta/plmdb.sqlite3` (WAL mode — back
  up `*.sqlite3`, `*.sqlite3-wal`, `*.sqlite3-shm` together, or run
  `VACUUM INTO` for a consistent single-file copy). Take a fresh backup
  before any manual SQL work.
- **Stored files** (documents/logos/icons) live under
  `data/media/plm/…` — they are *not* in the DB backup; the DB only stores
  the relative `media_path`.
- **Plugin code:** git repo — `git revert` / `git reset` + `git submodule
  update` in the wiki repo.
- **Migrations never roll back.** To undo an additive migration manually:
  drop the objects (`DROP INDEX` / `DROP TABLE`) and set `opts.dbversion`
  back accordingly.
