# Installation

🔵 Installing the plugin means: the plugin directory is present, the `sqlite`
plugin is installed, the database is migrated on first use, two groups exist,
and the ACL grants access to the PLM pages.

> Badge legend: 🔵 info · 🟠 note/warning · ✅ verified · ⚠️ quirk · 🔴 blocker

## 1. Prerequisites

- DokuWiki `Mort` (`2026-07-14d`), PHP ≥ 8.1 (see [02-dependencies.md](02-dependencies.md)).
- The **`sqlite` plugin** installed and enabled — it provides the database
  layer *and* the schema migration mechanism the PLM uses.
- A writable `data/meta/` directory (the database file lives there).

## 2. Install the plugin

The plugin is installed in `lib/plugins/plm` as a **git submodule**:

```bash
# .gitmodules entry
[submodule "lib/plugins/plm"]
    path = lib/plugins/plm
    url  = git@github.com:ravensnight/dokuwiki.plugin.plm.git
```

```bash
git submodule update --init lib/plugins/plm
```

The plugin registers itself through the standard DokuWiki plugin files:
`plugin.info.txt` (metadata: base `plm`, type `syntax`), `action.php`,
`syntax.php`. No DokuWiki configuration options are registered (the `conf/`
directory of the plugin is empty — there is nothing to set in the
configuration manager).

## 3. Database — automatic migration

The live database is **`data/meta/plmdb.sqlite3`** (WAL mode). It is created
and migrated **automatically on the first request** that touches the plugin
— there is no manual install step.

### 3.1 Migration mechanism (SQList)

`SQLiteDB::applyMigrations()` (in the `sqlite` plugin) runs the schema files
from the plugin's `db/` directory:

1. **Version-gated:** the current version is read from the `opts` table
   (`dbversion`), the latest from `db/latest.version`. Migrations run **only
   upwards**, one `update%04d.sql` per iteration, each in its own transaction.
2. **Convergence:** when `currentDbVersion() == latestDbVersion()` nothing
   happens (and no `VACUUM` runs).

### 3.2 The consolidated migration set (since 2026-12-21)

| File | Content |
|---|---|
| `db/update0001.sql` | **Complete live-schema snapshot**: all 18 PLM tables with their foreign keys, check constraints, indexes, plus the 6 idempotent seed rows for `plm_document_categories` |
| `db/update0002.sql` | **Index delta**: `idx_plm_part_revision_part`, `idx_plm_part_revision_status`, `idx_plm_product_variant_product` |
| `db/latest.version` | `2` |

A fresh install plays `update0001` + `update0002` and ends at version 2 —
identical to the live database. The historical files `update0003.sql`…
`update0008.sql` were **deleted** in the consolidation (they are subsumed by
the snapshot; see [08-troubleshooting.md §1](08-troubleshooting.md) for why
deleting migrations is safe in this case and how the existing database was
migrated).

🟠 **Next future migration:** create `db/update0003.sql` and bump
`db/latest.version` to `3`. Never re-use a version number that an existing
installation might already be at — migrations are one-way.

### 3.3 Verifying the database state

```bash
php -r '
$db = new PDO("sqlite:/path/to/wiki/data/meta/plmdb.sqlite3");
echo "dbversion: " . $db->query("SELECT val FROM opts WHERE opt=\"dbversion\"")->fetchColumn() . "\n";
foreach ($db->query("SELECT count(*) FROM plm_part") as $r) echo "parts: {$r[0]}\n";
'
```

`dbversion` must read `2` on a current installation.

## 4. Groups and users

The plugin recognizes exactly two DokuWiki groups
([05-permissions.md](05-permissions.md)):

| Group | Grants |
|---|---|
| `plm_reader` | read access (API role `reader`) |
| `plm_author` | read + write (API role `author`) |

Users get the group in the DokuWiki user backend (e.g. a `maintainers` group
→ `plm_author`, a `contributors` group → `plm_reader`). Legacy group names
(`plm_read`/`plm_editor`/`plm_admin`) were migrated out and are gone — they
grant nothing anymore.

## 5. Page ACL

The PLM pages live in a namespace of your choice — the examples in this
documentation use `plm:`. The ACL (`conf/acl.auth.php`) for that namespace is:

```text
plm:*	@ALL	0
plm:*	@plm%5fauthor	8
plm:*	@plm%5freader	1
```

- `@ALL` denied, `plm_reader` (`@plm%5freader`, URL-encoded underscore) read,
  `plm_author` (`@plm%5fauthor`) edit.
- This is the **page** layer. The API and macro layers enforce their own
  checks independently — a user missing both groups gets 401/403 on the API
  *and* an empty page body (see [05-permissions.md §4](05-permissions.md)).

## 6. Create the entry page

1. Create a wiki page in your PLM namespace (e.g. `plm:admin`).
2. Put the manager macro on it:

   ```text
   <!plm:manager!>
   ```

3. For a BOM explorer page, use `bom2` with its JSON config:

   ```text
   <!plm:bom2
   {"variant": "EXAMPLE-PRODUCT-A", "admin-page": "plm:admin"}
   !>
   ```

All macro parameters, deep links and error behavior:
[06-page-integration.md](06-page-integration.md).

## 7. Styling (theme coupling)

The plugin ships **its own compiled CSS** — `style.css` in the plugin root,
loaded automatically by DokuWiki's `css_pluginstyles()` *before* the wiki
user CSS. The SCSS sources are `scss/_plm-theme.scss` + `scss/style/01-plm-bom.scss`
+ `scss/style/02-plm-app.scss`; the wiki-level
`scss/userall/07-plugin-plm.scss` only re-themes the 27 `--plm-*` custom
properties.

🟠 **Deploy both halves together**: the plugin `style.css` and the wiki
`:root` override are a pair. The CSS is a generated file — rebuild it with
`scss-compile.py` (the wiki's own tooling, not part of this plugin) after any
SCSS edit; never
edit `style.css` by hand. Build details: [developer/frontend.md §7](developer/frontend.md).

## 8. Rollback

- **Plugin code:** the plugin is a git repo — `git revert` / `git reset` to
  the previous commit, `git submodule update`.
- **Database:** back up `data/meta/plmdb.sqlite3` before any manual
  intervention. The migration mechanism itself never rolls back; to undo an
  additive migration you drop the objects manually (e.g. `DROP INDEX`) and
  set `opts.dbversion` accordingly. See [08-troubleshooting.md](08-troubleshooting.md).
