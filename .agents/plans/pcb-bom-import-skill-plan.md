# PCB BOM → PLM part import — two skills (plan)

> Status: **`plm-kicad-export`: implemented + tested** (iteration 2, MC1210F `pcb.rev2`
> "main", 2026-12-13 — see `~/AI/plans/2026-12-13-plm-kicad-export-rev2-test.md`;
> iteration 4 re-test: 17 rows / 58 qty, same baseline).
> **`plm-parts-import`: implemented (script), end-to-end test pending** — the `plan`
> run aborts at the connectivity probe because the wiki PLM API currently 404s
> (`?plm=/api/v1/status`); known blocker, deferred with the import phase.
> 2026-12-13 (iteration 3): build artifacts moved from `<projekt>/build/` to the PLM
> plugin's `build/` dir; the `description` CSV column now carries the symbol's
> Description property (was: value copy).
> 2026-12-13 (iteration 4, approved + implemented): export/import artifacts are named
> **after the source schematic** (`<stem>-bom.csv`, `<stem>-manifest.json`,
> `<stem>-import-plan.json`, … — `<stem>` = file name without `.kicad_sch`, project-dir
> name for multi-file runs) so multiple schematics of one project never overwrite
> each other; config split into the required **global** `build/plm-config.json`
> (wiki/PLM-related, written by `init`) and the **optional per-project**
> `build/<projekt>/kicad-config.json` (`field_mapping` / `column_mapping`);
> `plm_parts_import.py` gained `--source <stem>` (unique export/plan → default, several →
> required). Datasheets/images stay shared and MPN-named.
> 2026-12-13 (iteration 5, approved + implemented, plan
> `~/AI/plans/2026-12-13-plm-kicad-export-help-summary.md`): the two export artifacts
> `<stem>-bom.csv` + `<stem>-manifest.json` were **merged into a single
> `<stem>-export.json`** — full BOM rows with the per-row datasheet/image
> references embedded (`{url, file, cached?}` or null; `file` relative to the
> artifact dir). `plm_kicad_export.py` gained a structured `--help` and a per-part
> summary (part / qty / ✓-marks + grouped fetch notes); the CSV writer and
> `CSV_COLUMNS` are gone. `plm_parts_import.py` reads the export via `read_export()`
> (same row shape as `read_bom`, `row` → `csv_row`); `--manifest` /
> `load_manifest` are gone, `--bom` dispatches by extension (`.json` → export,
> anything else → foreign BOM CSV, mapping path intact), the source copy is
> `<stem>-source-export.json` (CSV: `-source-bom.csv`) and the plan key is
> `bom` (was `bom_csv`). All artifact names in this plan below still show the
> iteration-4 layout — the iteration-5 note is authoritative.
> 2026-12-13 (iteration 6, approved + implemented, plan
> `~/AI/plans/2026-12-13-plm-kicad-export-datasheet-url.md`): the fetcher now
> tries the row's own `Datasheet` symbol property (verbatim in `extra`) as a
> direct datasheet URL **before** the provider loop (http(s) only; non-URL
> values → note; failure → provider fallback); `Fetcher.direct_datasheet_url()`
> + pre-loop step in `fetch_row()`.
> 2026-12-14 (round 2, plan `~/AI/plans/2026-12-14-kicad-import-round2.md`,
> approved + implemented): (a) KiCad references are stored in the **existing**
> `plm_part_item.designators` column — no schema change: `PlmMgrBOM::update()`
> now accepts `designators` (key absent → existing value preserved, fixing the
> silent-loss bug where quantity-only updates wiped designators), the Revision
> Children tab makes the column editable, and the import script implements
> §6.11 end-to-end (`plan --parent-revision`, BOM-link phase in `apply`,
> references → `designators`); (b) `apply --dry-run` simulates the full run
> (GETs only, `would …` report, exit 1 on would-fail rows); (c) the **export
> writes rows in the canonical import format** — `csv_row`, `ipn` (empty),
> `datasheet`/`image` as relative path strings, `datasheet_url`/`image_url`
> provenance-only — so the import reads it with **no field mapping** (strict
> reader; old-format artifacts rejected, deliberate break, no shim). §6.11 is
> implemented; the export-format notes in §5.3/§5.7 show the pre-round-2
> layout — this note is authoritative.
> Restructured 2026-12-13 (was: single skill with direct DB writes). All API facts below
> verified against the working tree (plugin at `89a6cf4`; BOM-link facts §4.3/§6.11
> re-verified 2026-12-13 at `c02a7e4`) and the live instance (DokuWiki 2026-07-14d
> "Mort", Apache2 + mod_php 8.5).
>
> This plan defines **two agent skills** under `<plm-plugin>/.agents/skills/`:
> 1. **`plm-kicad-export`** — read KiCad schematic(s) (`*.kicad_sch`, no other input) and produce
>    a canonical `<stem>-bom.csv` plus fetched datasheets and images per part.
> 2. **`plm-parts-import`** — read the canonical `<stem>-bom.csv` (or a foreign BOM CSV via column
>    mapping) and import parts, manufacturer links, datasheets and images into the PLM
>    **exclusively through the REST API** of a running DokuWiki/PLM instance.
>
> **No direct DB or media-library access anywhere.** The scripts never open
> `plmdb.sqlite3` and never touch `data/media/` — everything goes through HTTP.

---

## 1. Goal & non-goals

**Goal.** Give the agent a reusable, deterministic way to get PLM master data out of a PCB
project in two steps, with intermediate files under the **PLM plugin's `build/` directory**
(never in the KiCad project dir itself):

- **Step 1 — `plm-kicad-export`:** `*.kicad_sch` → canonical
  `build/plm-kicad-export/<stem>-bom.csv` (`<stem>` = source file name without
  `.kicad_sch`) + per-part datasheets and images (shared, MPN-named) fetched from
  the part's distributors (Mouser, Farnell, Reichelt, Völkner — API where available).
- **Step 2 — `plm-parts-import`:** `<stem>-bom.csv` → PLM via REST API (selected with
  `--source <stem>`; unique export → default, several → required). Existence check
  is **MPN-first** (KiCad files carry only the MPN). New parts get a generated IPN
  (naming template), a manufacturer company (created when missing) + MPN link, the
  datasheet attached to the revision (document category "Datasheet", created
  automatically) and the image attached as the revision logo.

Both skills share the required **global** config `build/plm-config.json` (created
on first use by the plm-kicad-export `init` wizard), the optional per-project
`build/<projekt>/kicad-config.json` (§3.2) and an auth file. The import presents
its full **import proposal** before applying — the user can modify rows or say
"accept" (analogous to a plan approval).

**Non-goals (this plan):**

- Importing BOM *structure* (which part is used where, quantities per parent) — that is the
  `plm_product`/`plm_product_variant`/`plm_part_item` world and a separate effort.
- Supplier (SPN) data.
- Any change to the PHP/JS UI or the plugin's PHP/DB layer. The skills are CLI/agent-side
  only; the known `content/*` role-gate gap (§9.1) is documented, not fixed.
- Direct DB writes, media-folder writes, or `sqlite3` usage of any kind.

## 2. Skill artifact layout

```
lib/plugins/plm/.agents/skills/plm-kicad-export/
├── SKILL.md                  # frontmatter (name/description) + agent-facing guide
└── plm_kicad_export.py           # the CLI (single file, stdlib only)

lib/plugins/plm/.agents/skills/plm-parts-import/
├── SKILL.md
└── plm_parts_import.py            # the CLI (single file, stdlib only)
```

Both scripts are **Python 3 standard library only** (`urllib`, `csv`, `json`, `argparse`,
`html`) — no `requests`, no new dependencies.

`SKILL.md` frontmatter (modelled on the existing `bye` skill), e.g. for plm-parts-import:

```yaml
---
name: Part Import
description: Import PCB parts (from a canonical <stem>-bom.csv or a foreign BOM CSV with column
  mapping) into the PLM via the REST API only. Generates IPNs from a naming template,
  checks/creates manufacturers, attaches datasheets and images. Always plan first, then
  apply only the user-accepted import plan. Use when the user asks to import a BOM or a
  KiCad project's parts into the PLM.
---
```

## 3. File layout & configuration

### 3.1 Intermediate files (in the PLM plugin, not checked in)

The skills read from a **PCB project directory** (the directory containing a
`.kicad_pro` or a named `<projekt>.kicad_pro` file) but write **all** intermediate
files into the PLM plugin's `build/` dir (`<plm-plugin>/build/`, ignored via the
plugin's `.gitignore`); the KiCad project dir itself is never written to.
Artifacts are **flat but named per source**: `<stem>` is the source schematic file
name without `.kicad_sch` (e.g. `synthhead_MC1210F - main-bom.csv`) — the project
directory name when several files are exported in one run. Multiple schematics of
one project therefore live side by side and never overwrite each other; the
datasheet/image files stay **shared and MPN-named** (project-independent).

```
<plm-plugin>/build/
├── plm-config.json            # global config — wiki/PLM-related, required (§3.2)
├── <projekt>/
│   └── kicad-config.json      # optional per-project config: field/column mapping
├── plm-kicad-export/
│   ├── <stem>-bom.csv         # canonical BOM, one per source schematic
│   ├── <stem>-manifest.json   # per-row assets: datasheet/image file + source URL
│   ├── datasheets/            # <mpn>.pdf (or <slug>.pdf when no MPN) — shared
│   └── images/                # <mpn>.<ext> — shared
└── plm-parts-import/
    ├── <stem>-import-plan.json   # the resolved, user-acceptance-ready plan (§6.8)
    ├── <stem>-source-bom.csv     # copy of the imported BOM next to the plan
    └── <stem>-import-result.json # apply report
```

`plm_parts_import.py` resolves the source automatically: with `--source <stem>` explicit,
or — when omitted — from the **single** existing export (for `plan`) / import plan
(for `apply`). Zero candidates → "run the plm-kicad-export skill first"; several
candidates → hard error listing the `--source <stem>` choices (no guessing).

### 3.2 Config — global `build/plm-config.json` + optional per-project `build/<projekt>/kicad-config.json`

The plugin is a **public GitHub repo**, so no instance-specific values ship with it;
both files are created on **first use** (§3.4) or edited by hand afterwards.
**Iteration 4** split the old single per-project file into two: everything
wiki/PLM-related is **global** (one file, all projects, written by `init`), the
KiCad-specific mappings stay **per project** and optional (code defaults apply):

`<plm-plugin>/build/plm-config.json` (required — missing = env error):

```json
{
  "wiki_url": "http://<host>/doku.php",
  "auth_file": "~/.config/dokuwiki/plm/credentials",
  "default_category": "ELP",
  "datasheet_category": "Datasheet",
  "company_type": "MAN",
  "naming": {
    "prefix": "ELP-",
    "templates": {
      "resistor":  "{prefix}R{value}-{power}-{size}",
      "capacitor": "{prefix}C{value}-{size}",
      "default":   "{prefix}{value}-{size}"
    },
    "normalization": { "1/10": "0.1", "100k": "R10k" }
  },
  "providers": {
    "order": ["mouser", "farnell", "reichelt", "voelkner"],
    "keys": { "mouser": "", "farnell": "" },
    "urls": { "reichelt": "", "voelkner": "" },
    "delay": 1.0
  }
}
```

`<plm-plugin>/build/<projekt>/kicad-config.json` (optional — created only when the
project's symbol property names deviate from the defaults):

```json
{
  "field_mapping": { "mpn": "mpn", "manufacturer": "manufacturer", "category": "category" },
  "column_mapping": {}
}
```

| Field | File | Meaning |
|---|---|---|
| `wiki_url` | global | Full URL of the wiki's `doku.php`. **Explicit, fail-closed** — never guessed from env vars or the network. All API calls go to `<wiki_url>?plm=/api/v1/…`. |
| `auth_file` | global | Path to the credentials file (§3.3). |
| `default_category` | global | Part category used for new parts (the API **requires** a valid `categoryId` — see §4.3); chosen interactively from `GET content/categories`. |
| `datasheet_category` | global | Document category name for datasheet uploads (default `Datasheet`; created automatically, §6.7). |
| `company_type` | global | Company type name for manufacturers (live DB: `MAN`/`SUP`/`BOT`; default `MAN`). |
| `field_mapping` | kicad | KiCad symbol property name (casefolded) → canonical BOM field (`mpn`, `manufacturer`, `category`); defaults `MPN`/`Manufacturer`/`Category` (§5.5). |
| `column_mapping` | kicad | Canonical-field → CSV-column map for **foreign** BOM CSVs (§6.1); empty for the canonical file. |
| `naming` | global | IPN generation template + value normalization (§6.4). |
| `providers` | global | Provider order + optional API keys / search-URL templates (§5.6). |

Merge order when a script starts: code defaults ← global file (required) ← kicad
file (optional). `--config` / `--kicad-config` override the paths. (DNP handling is
a hard rule — never exported — and is no longer a config field.)

### 3.3 Auth file

Created on first use by the wizard: `<auth_file>` (default
`~/.config/dokuwiki/plm/credentials`), **chmod 600**, two lines:

```
<username>
<password>
```

The wiki uses `authplain` (verified `conf/dokuwiki.php`). The scripts authenticate with
**HTTP Basic Auth** (`Authorization: Basic <user:pass>`) on every request — this is
supported natively by this DokuWiki version (§4.1), so no session cookies or form tokens
are involved. The file path (not the credentials) lives in the config, so the config can
safely sit inside the plugin's `build/` dir (git-ignored).

### 3.4 First-run wizard

Neither script ships config. The wizard is the plm-kicad-export `init` subcommand
(`python3 plm_kicad_export.py init` — no project dir needed, it writes the **global**
file only; runs when `build/plm-config.json` is missing):

1. Ask for `wiki_url`; verify reachability (`GET <wiki_url>?do=index` or a light API GET).
2. Ask for username + password; write the auth file (chmod 600); verify login
   (`GET content/status` authenticated; 401 = hard stop).
3. List `GET content/categories`, let the user pick `default_category`.
4. Show the naming template; let the user edit prefix/templates/normalization (the
   resistor example from the requirement: 100 kΩ, 1/10 W, 0805 → `ELP-R10k-0.1W-0805`).
5. Ask for provider API keys (Mouser/Farnell, optional) and provider order.
6. Write `build/plm-config.json`.

The wizard tolerates a down PLM API (warning, config still written — the export
works offline). The per-project `kicad-config.json` is **not** created by the
wizard; the agent creates it on demand when a project's symbol property names
deviate from the defaults. Re-runs skip the wizard; `--config PATH` /
`--kicad-config PATH` override the locations.

## 4. Verified API facts

### 4.1 Access & auth

- URL shape: `<wiki_url>?plm=/api/v1/…` — the `plm` input param is the API entry
  (`action.php`, hook `DOKUWIKI_STARTED`).
- **Basic Auth works for CLI clients:** `inc/auth.php` (Mort) parses
  `Authorization: Basic …` into the login flow (lines 84–97); the web server is
  Apache2 + **mod_php 8.5**, which passes the header to PHP natively.
- `AbstractApi::requireAuthentication()` treats empty `REMOTE_USER` as 401. The scripts
  treat **any 401/403 as a hard environment error** (exit 2) and stop.
- **Known gap (documented, out of scope):** `ContentApi` calls neither
  `requireAuthentication` nor `requireRole` — `content/*` routes are currently
  ungated. The scripts still authenticate and still fail on 401.

### 4.2 `ContentApi` — generic CRUD

| Method | Route | Notes |
|---|---|---|
| GET | `content/<view>` | list; optional query params passed to the service |
| GET | `content/<view>/<id>` | single object |
| POST | `content/<view>` | create; JSON body; server strips `id` |
| PUT | `content/<view>/<id>` | update; JSON body |
| DELETE | `content/<view>/<id>` | delete |

Errors: HTTP 400 + `{"status":400,"message":…,"trace":…}`; 401 when unauthenticated.
Views (from `PlmMgrService::getSubService`): `parts`, `versions`, `products`, `variants`,
`companies`, `companytypes`, `categories`, `documentcategories`, `status`, `bom`, …

### 4.3 Payloads (verified in `src/service/`)

- **Part** (`PlmMgrParts::create`): `ipn` (required, non-empty, unique),
  `categoryId` (**required** — must exist, `NULL` impossible, missing → throw),
  `description` (optional). Creating a part **auto-creates the revision**
  `"<ipn> / Rev. A"` with status id 1 (no separate revision call needed; old-plan §6.4 /
  §9.1 obsolete). `update` requires `id` + `ipn`; a missing `categoryId` defaults to 1.
- **Category** (`PlmMgrCategories::create`): `name` required; `description`/`active`/
  `sortorder`/`composite` optional (defaults `''`/`false`/`0`/`false`).
- **Company** (`PlmMgrCompanies::create`): `name` required, `typeId` required (must
  exist), `description` optional. Read shape: `{id, name, description, typeId}`.
  Live company types: **1=MAN**, 2=SUP, 3=BOT → manufacturers use `typeId` of type `MAN`
  (resolved by name from `GET content/companytypes`; a missing type is a hard env error).
- **Document category** (`PlmMgrDocumentCategories::create`): `name` required;
  `description`/`active`/`sortOrder` optional. The live DB currently has **no**
  "Datasheet" category (ROHS/REACH-Conformity, Schematic, CAD Drawing, PCB Drawing,
  Other) — the import creates it automatically and idempotently (§6.7).
- **Manufacturer part** (`PlmMgrPartManufacturer::create`): `partId` +
  `manufacturerId` + `mpn` (non-empty) required. **MPN is globally unique**
  (`assertMpnFree`); a duplicate (part, manufacturer) link is rejected; the company must
  exist.
- **Part read shape** (`WebObjectsFactory::buildPartData`):
  `{id, ipn, description, categoryId, manufacturer:[{manufacturerId, mpn}]}`.
- **Revision read shape** (`buildRevisionData`):
  `{id, revisionTag, statusId, part_id, part_ipn, …}`. `GET content/versions?partId=<id>`
  is **server-side** filtered (`PlmMgrVersions::getData` → `forPartId`; the query
  parameter is camelCase `partId` per `PlmMgrBase::partId` — `part_id` is only the
  read-shape field). Yields the auto-created revision's id (needed for the attachment
  routes and for BOM links).
- **BOM link** (`PlmMgrBOM::update`, verified 2026-12-13):
  `PUT content/bom/<childRevisionId>` with JSON `{parentId, quantity}` —
  `ContentApi::handleUpdate` injects `id` (child revision pk) from the URL path;
  `parentId` (parent **revision** pk) is required in the body. `quantity > 0` →
  `PartItemRef::addChild`, which is an **upsert** (existing parent/child pair: quantity
  updated; otherwise inserted) — idempotent by construction. `quantity ≤ 0` removes the
  link. `variantIDs` is optional (omitted → no variant assignment). **Both ids are
  revision pks (`plm_part_revision.id`), not part ids.** `POST content/parts` returns
  only the part (`{id, ipn, description, categoryId, manufacturer}`) — the
  auto-revision's id is **not** included, so the child revision is resolved via
  `GET content/versions?partId=<partId>` (for a created part: the
  `"<ipn> / Rev. A"` entry). Reading a parent's children:
  `GET content/bom?parentId=<revisionId>`.
- **Document upload** (`POST documents/<revisionId>`, role author): multipart field
  `file` + optional field `category` (category **name**, resolved server-side; unknown →
  default "Other"). Stored under the media base; bytes served only via the authed
  download route.
- **Logo upload** (`POST logo/<revisionId>`, role author): multipart `file`,
  **image extensions only**, one logo per revision (replace-on-reupload).

### 4.4 Provider facts (researched 2026-12-13)

- **Mouser** — official API (api.mouser.com, search by part number) — **API key required**.
- **Farnell / element14** — official API — **API key required**.
- **Reichelt**, **Völkner** — no public API → product-page extraction (datasheet PDF link
  + product image), best-effort.
- Without a key, a provider's API path is simply skipped (§9.6); without any working
  provider for a row, the row still exports/imports — attachments are optional.

## 5. Skill 1 — `plm-kicad-export`

### 5.1 Input

**Only** `*.kicad_sch` files (one or more per run). No CSV input — this skill's output is
the canonical CSV.

```
plm_kicad_export.py export FILE [FILE …] [--include-dnp] [--no-fetch]
```

- `--no-fetch` skips the provider fetcher (rows without datasheet/image in the manifest).
- Exit codes: `0` success (possibly with per-row fetch warnings), `1` parse/content
  error, `2` environment error (config missing → run the wizard; file not a kicad_sch).

### 5.2 Parsing — strict S-expression parser (fixed decision)

A ~80-line pure-stdlib tokenizer → tree (old-plan option **B1**): walk `(symbol …)`
nodes, read `(property "Value" …)` / `"Reference"` / `"Footprint"` / `"DNP"`, and **all
additional custom properties** (e.g. `MPN`, `Manufacturer`, `LCSC` — §5.5). Handles quoted
strings with spaces/parens/Ω correctly. Version guard: read `(version N)` from the
header; supported versions are those tested at implementation time (KiCad 8 = 20240101,
KiCad 7 = 20221018); unsupported → exit 2 with the version seen. No sheet instances, no
netlist — out of scope.

### 5.3 Canonical `<stem>-bom.csv`

Columns (header row, UTF-8, `csv` module):

| Column | Meaning | Required |
|---|---|---|
| `references` | designators `R1, R2, …` (reporting only — PLM parts carry no designators) | yes |
| `value` | raw symbol Value text | yes |
| `description` | the symbol's **Description** property, trimmed/whitespace-collapsed (first non-empty wins per group, a mismatch is a warning) — the part's textual description, not a copy of the value | yes |
| `mpn` | from custom symbol field when present (§5.5), else empty | no |
| `manufacturer` | from custom symbol field when present, else empty | no |
| `quantity` | integer ≥ 1 (instances of the same part are aggregated) | yes |
| `dnp` | `Y`/`N` | no |
| `category` | optional explicit category name | no |

Aggregation: instances are grouped by (casefolded `mpn` when present, else casefolded
`value`); quantities summed, references concatenated. Two *different* physical parts
colliding on the group key is a hard error (exit 1, both reference lists reported).

### 5.4 Footprint & DNP

- **Footprint is ignored** (not a PLM concept; fixed decision, old §9.3 A).
- **DNP rows are skipped by default** (fixed decision, old §9.4 A); `--include-dnp`
  exports them. Skipped rows are reported either way.

### 5.5 Custom symbol fields (open design point)

MPN/manufacturer/category are **not** standard schematic properties. The parser collects
**all** non-standard properties per symbol instance into the row; which field names map
to `mpn`/`manufacturer`/`category` (e.g. `MPN`, `Manufacturer`, `LCSC Part #`) is
project-library dependent and is decided on the **first real project** (then recorded in
the config as `field_mapping`). Until then: unknown field names are copied verbatim into
a free-form `extra` JSON column in `<stem>-bom.csv` so no information is lost, and `mpn` stays
empty.

### 5.6 Provider fetcher (datasheet + image per row)

For each aggregated row, in the configured provider order (default
`mouser → farnell → reichelt → voelkner`):

- **Mouser** (key set): API search by MPN (or value text when MPN empty) → datasheet
  URL + product-image URL.
- **Farnell** (key set): same via its API.
- **Reichelt / Völkner** (no API): site search by MPN/value, parse the first plausible
  product page, extract the datasheet PDF link and the main product image. Best-effort
  — any failure (network, layout change, no hit) logs a warning and moves to the next
  provider. **A provider failure never fails the export.**
- Politeness: short delay between requests; per-row cache — files already present in
  `datasheets/`/`images/` are not re-fetched (re-runs are cheap and idempotent).
- Downloads are validated: datasheets must be non-empty and PDF (or another document
  MIME); images must be a decodable image of an allowed extension (`png/jpg/jpeg/webp/
  svg` — the logo route allows exactly the image extensions the plugin uses). Anything
  else is discarded with a warning.

### 5.7 Output files & manifest

- `<stem>-bom.csv` per §5.3 (`<stem>` = source file name without `.kicad_sch`,
  project-dir name for multi-file runs).
- `datasheets/<mpn>.pdf` / `images/<mpn>.<ext>` — **shared across all exports and
  projects** (named by MPN, project-independent; one cached PDF serves every board
  that uses the part; `<slug>` derived from the value when the row has no MPN).
- `<stem>-manifest.json`:

```json
{
  "source": ["board.kicad_sch"],
  "generated": "2026-12-13T…",
  "rows": [
    {
      "csv_row": 1,
      "mpn": "RC0805FR-0710KL",
      "value": "10k",
      "datasheet": "datasheets/RC0805FR-0710KL.pdf",
      "image": "images/RC0805FR-0710KL.png"
    }
  ]
}
```

`datasheet` / `image` are the relative file path (relative to `build/plm-kicad-export/`)
or `null` when nothing was fetched. The plm-parts-import skill reads `<stem>-bom.csv`
**plus** `<stem>-manifest.json`; the asset paths are resolved against
`build/plm-kicad-export/`.

## 6. Skill 2 — `plm-parts-import`

### 6.1 Input

- **Canonical:** `<plm-plugin>/build/plm-kicad-export/<stem>-bom.csv` +
  `<stem>-manifest.json` + the asset files (the normal path after step 1). The stem is
  resolved by `--source <stem>`; omitted → the single existing export is used,
  0 → "run the plm-kicad-export skill first", several → hard error listing the candidates
  (no guessing which BOM to import).
- **Foreign BOM CSV** (JLC, Altium, …): `plan --bom /path/to/foreign.csv` (explicit
  `--bom` always wins over source resolution), mapped via `column_mapping` in the
  kicad config (`--mapping` CLI override). Must cover at least `description`
  (+ `references` when available); `quantity` defaults to 1 per unmapped row.
  Attachments are only available when a manifest is provided (`--manifest`); otherwise
  the row imports as part + MPN link only. The import artifacts are named after the
  CSV file name, so a foreign BOM never clashes with an export artifact. `SKILL.md`
  ships a worked JLC example.
- CSV rules: UTF-8 (BOM tolerated), delimiter sniffed (`,`/`;`), header matched
  case-insensitively; missing `description` → hard error; `quantity` must be an integer
  ≥ 1.

```
plm_parts_import.py plan  [--source STEM] [--bom FILE] [--manifest FILE]
                     [--mapping FILE | --map "…"] [--config FILE] [--kicad-config FILE]
                     [--project DIR] [--parent-revision REV]
plm_parts_import.py apply [--source STEM] [--plan FILE] [--config FILE]
                     [--project DIR]
```

`--parent-revision REV` (optional, `plan` only): the **revision pk** of the
parent part-revision this BOM is imported *into*; it is stored in the plan file and
executed by `apply` as BOM links (§6.11). Without it the import creates parts only.

### 6.2 Login & connectivity

- Credentials from `auth_file` (§3.3); every request carries `Authorization: Basic`.
- Startup checks (any failure → exit 2, nothing written): wiki reachable, login OK,
  `GET content/status` answers. **401/403 is always a hard stop.**

### 6.3 Existence check — **MPN-first** (fixed decision)

Matching index (loaded once, 6 GETs): `content/parts` (incl. `manufacturer[]`),
`content/categories`, `content/companies`, `content/companytypes`,
`content/documentcategories`, `content/status`. Resolution runs **client-side**:

1. **MPN (primary).** Row has `mpn` → exact match (trimmed, casefolded) against
   `parts[].manufacturer[].mpn`. A hit means: that part **is** the match
   (MPN is globally unique — unambiguous by construction). If the row also carries a
   `manufacturer` name that differs from the matched link's company name, the proposal
   notes the mismatch (the user can correct the row before acceptance).
   Rationale: KiCad files carry only the MPN — properties/IPN are not reliable keys.
2. **IPN (fallback, MPN-less rows only).** Exact match of the **generated IPN**
   (§6.4) against `parts[].ipn` — this makes re-runs idempotent.
3. **Description (last resort, MPN-less rows only).** Exact, casefold+normalized match
   against `parts[].description`. More than one candidate → **hard error** (ambiguous);
   the report lists all candidates.

A row that matches nothing is **planned for creation** (new part + generated IPN).

### 6.4 IPN generation (naming template)

For rows **planned for creation**, the IPN is generated from the row's attributes via
the `naming` config (§3.2):

- Attribute extraction from `value`/`description` text (value, power, size, …) using
  small per-type extractors (resistor/capacitor/…) plus the `normalization` map
  (e.g. `1/10 → 0.1`, `100k → R10k`).
- Template selection by part type; `{prefix}` etc. from config. Worked example (from the
  requirement): resistor `100k 1/10W 0805` → **`ELP-R10k-0.1W-0805`**.
- The generated IPN is **always shown in the import proposal** — the user may edit any
  generated IPN before acceptance (edits land in `<stem>-import-plan.json`, §6.8).
- Existing (matched) parts keep their IPN — generation never rewrites it.
- Determinism: same input + same config → same IPN, so re-runs match (step 2).

### 6.5 Category

- The API **requires** a valid `categoryId` on part creation (NULL impossible).
- Row carries `category` → resolve by name (casefold) against the index; unknown →
  planned **category creation** (`POST content/categories {name, description}`), listed
  in the proposal under "master data to create".
- No `category` on the row → `default_category` from the config (chosen in the wizard).
- An **inactive** category target is a hard error (retired rows would hide the part).

### 6.6 Manufacturer check & MPN link

For every row carrying an `mpn`:

- Resolve the manufacturer **company** by name (case-insensitive) against
  `content/companies`. Missing → planned **company creation**:
  `POST content/companies {name, typeId: <id of type MAN>, description: ""}`
  (type resolved by name from `content/companytypes`; a missing type is a hard env
  error — never guess).
- Plan the MPN link: `POST content/partmanu {partId, manufacturerId, mpn}`.
  - Matched part without that (company, mpn) link → planned.
  - Matched part **with** the link already → skipped (reported).
  - MPN already used by a *different* part than the row resolved to → **conflict** in
    the proposal (the global uniqueness makes a second link impossible); the user must
    edit the row (usually: accept the MPN-matched part instead of creating a new one).
- Row has `mpn` but no `manufacturer` name → **hard error** (an MPN without a
  manufacturer is meaningless — `manufacturerId` is a NOT NULL FK); the report tells
  the user to add the field (or fix the KiCad symbol fields).

### 6.7 Attachments (datasheet → document, image → revision logo)

- **Document category "Datasheet" is created automatically and idempotently** before
  the first upload: name check against `content/documentcategories`; missing →
  `POST content/documentcategories {name: "Datasheet"}`. (Live DB currently has no such
  category.)
- **Datasheet:** `POST documents/<revisionId>` — multipart `file` (the PDF from
  `build/plm-kicad-export/datasheets/`) + field `category` = `datasheet_category` config
  value.
- **Image:** `POST logo/<revisionId>` — multipart `file` (from `build/plm-kicad-export/
  images/`), image extension only (the route rejects anything else).
- **Revision id:** new parts' auto-revision (`"<ipn> / Rev. A"`) is resolved via
  `GET content/versions` filtered by `part_id` (read shape verified, §4.3).
- **Scope:** attachments are planned for **new parts** (their auto-revision). For
  matched (existing) parts, attachments are listed in the proposal as optional
  per-row actions (default: skipped) — the existing revision is likewise resolved via
  `content/versions`.
- Missing asset file (null in the manifest) → simply no attachment planned; never an
  error.

### 6.8 Interactive import proposal (mandatory before apply)

`plan` **never writes anything to the PLM**. It:

1. Loads the matching index (§6.3), resolves every row (match / create / conflicts),
   generates IPNs (§6.4), plans categories/companies/links/attachments.
2. Prints a human-readable report to stdout (format below) **and** writes the machine
   form `<plm-plugin>/build/plm-parts-import/<stem>-import-plan.json` (plus a copy of the
   source BOM as `<stem>-source-bom.csv` next to it) — **one entry per BOM row**,
   each carrying its `action` (`create` / `skip` / `skip-dnp`), plus the master data
   to create:

```json
{
  "generated": "2026-12-13T10:00:00+00:00",
  "project": "/path/to/projekt",
  "wiki_url": "https://wiki.example.org/doku.php",
  "bom_csv": "/path/to/plm-plugin/build/plm-parts-import/<stem>-source-bom.csv",
  "datasheet_category": "Datasheet",
  "company_type": "MAN",
  "parent_revision": null,
  "create_categories": ["ELP"],
  "create_companies": ["Yageo"],
  "rows": [
    { "csv_row": 2, "references": "R1, R2", "value": "100k 1/10W 0805", "quantity": 2,
      "mpn": "RC0805FR-0710KL", "ipn": "ELP-R10k-0.1W-0805", "category": "Resistor",
      "manufacturer": { "name": "Yageo", "company_id": 10, "exists": true },
      "action": "create", "description": "100k 1/10W 0805",
      "assets": { "datasheet": "build/plm-kicad-export/datasheets/RC0805FR-0710KL.pdf",
                  "image": "build/plm-kicad-export/images/RC0805FR-0710KL.png" },
      "assets_missing": [], "notes": [] },
    { "csv_row": 4, "references": "C1, C2", "value": "100n", "quantity": 2,
      "mpn": "GRM155R71C104KA88D", "ipn": null, "category": "Capacitor",
      "manufacturer": "Murata", "action": "skip", "match": "mpn",
      "existing_part_id": 7, "notes": ["part already exists (matched by mpn)"] },
    { "csv_row": 6, "references": "C9", "value": "100n", "quantity": 1, "mpn": "…",
      "ipn": null, "category": null, "manufacturer": null, "action": "skip-dnp",
      "notes": ["all instances DNP"] },
    { "csv_row": 8, "references": "R9", "value": "10k", "quantity": 1, "mpn": "",
      "ipn": "ELP-R10k", "category": "Resistor", "manufacturer": null,
      "action": "create", "error": true,
      "notes": ["IPN 'ELP-R10k' already used by part 51 but no MPN match — row flagged as error"] }
  ],
  "summary": { "total": 4, "create": 2, "skip_existing": 1, "skip_dnp": 1, "errors": 1 }
}
```

A `create` row's `manufacturer` is a resolved object (`exists` = company already
present, `company_id` when it is); `skip` / `skip-dnp` rows keep the raw string.
`assets` / `assets_missing` are the manifest files (datasheet PDF + logo image) that
`apply` will attach to the new part's auto-revision. When `parent_revision` is set,
every resolved row (create **and** matched, non-DNP) additionally carries the planned
BOM link: `bom_child_revision` (the revision pk to link — default for matched parts:
the latest revision; editable before acceptance) and `bom_quantity` (the row's
`quantity`) (§6.11).

3. **The agent then presents the proposal to the user — analogous to a plan:**
   the full report plus the per-row table (action, IPN, category, manufacturer+MPN,
   datasheet, image, match source). The user may **modify** any row (change IPN,
   category, manufacturer, skip a row, add/remove an attachment — the agent edits
   `<stem>-import-plan.json` accordingly and re-presents) or say **"accept"**.
4. Only the **accepted** plan file is applied:
   `apply --source <stem>` (resolves the plan as `plan` did; `--plan FILE` for an
   explicit path). The script refuses to
   apply a plan that has any row with `error: true`, and re-verifies each create row's
   preconditions (e.g. MPN still free) before issuing it; a precondition that no longer
   holds aborts with a clear message (the user re-runs `plan`).

Report format (stdout, `plan` and `apply` share it):

```
PLM part import — plan (bom: build/plm-kicad-export/<stem>-bom.csv, 23 rows → 18 aggregated)
Wiki: http://… (auth OK as <user>)

MATCHED (existing)                12
  R1,R2  10k 1/10W 0603   via mpn C12345 → part 7 "…"
NEW PARTS                          5
  C7     100n 0603        → "ELP-C100n-0603" (cat "ELP")
                               + mpn C2204210 @ LCSC (company exists)
                               + datasheet datasheets/C2204210.pdf (→ "Datasheet")
                               + image images/C2204210.png (→ revision logo)
MASTER DATA TO CREATE              2
  company "Yageo" (type MAN)      category "ELP"
CONFLICTS / ERRORS                 0
SKIPPED (DNP)                      2

RESULT: OK — plan written to build/plm-parts-import/<stem>-import-plan.json
        → present to user; apply only after "accept".
```

### 6.9 All-or-nothing & idempotency (API-only semantics)

- **Resolution-level gate:** if any row is unresolved (hard errors above), the plan is
  marked FAIL and **nothing** is applied — same semantics as the old plan, now enforced
  by the plan/accept flow instead of a DB transaction.
- **Idempotent re-runs:** a re-run after a successful apply matches every created part
  again (MPN or generated IPN), so the new plan is a no-op (or only the missing
  attachments).
- **Documented risk:** there is no cross-HTTP transaction. If `apply` dies mid-way
  (network drop, server 500), some operations may already be committed. Mitigations:
  the plan lists operations in a safe order (§6.10), every operation is individually
  idempotent or precondition-checked, and a re-run of `plan` + `apply` converges to the
  intended state. This is explicitly accepted ("wir versuchen den API-Weg").

### 6.10 Apply order

1. `create_doc_category` ("Datasheet") — once, if planned.
2. `create_company` entries (payloads carry the resolved `typeId`).
3. `create_category` entries.
4. Per row, in CSV order: `create_part` → capture `partId` → `GET content/versions`
   (filter `part_id`) → `create_partmanu` (manufacturer resolved to id) →
   `upload_document` → `upload_logo`.
   On the first **unexpected** error (not a precondition re-check failure) the apply
   **stops**, reports exactly which operations completed, and tells the user to re-run
   `plan` (the completed operations are then matched/skipped, the rest re-planned).
5. BOM links (only when `parent_revision` is set in the plan **and no row
   failed**): per row in CSV order, `PUT content/bom/<childRevisionId>` with
   `{parentId, quantity, designators: <row references>, variantIDs: null}`
   (§6.11, implemented 2026-12-14). Upsert — safe to re-apply.
6. Final report: operations executed, skipped (already present), failed.

Exit codes: `0` = success/no-op, `1` = resolution failure, apply stopped,
or `apply --dry-run` with would-fail rows, `2` = environment error (config,
auth, wiki unreachable, missing type, …).

### 6.11 BOM link — optional parent part-revision (implemented 2026-12-14)

A BOM is usually imported **into** an existing assembly (e.g. the main board). The
caller may pass the parent part-revision once, globally, so the PLM link is created
directly during import:

- `plan --parent-revision <revisionId>` — the **revision pk** of the parent part
  (`plm_part_revision.id`, e.g. the main board's `"<ipn> / Rev. A"`). Stored in
  `<stem>-import-plan.json` as `parent_revision`; the proposal header shows it with its
  `revisionTag` (resolved via `GET content/versions/<id>` for display).
- **Without the flag the import behaves exactly as before** (no BOM link).
- **Every resolved row** (create **and** matched, non-DNP) gets a planned link with the
  row's `quantity`. DNP rows never get one; `error: true` rows are refused by
  `apply` anyway.
- **Child revision:**
  - created part → its auto-revision (`"<ipn> / Rev. A"` — unique, no choice).
  - matched part → default **latest revision (highest pk)** of that part; the proposal
    prints the chosen `revisionTag` per row, and `bom_child_revision` is editable in
    the plan file before acceptance (a part may legitimately carry several revisions).
- **Apply (last step, §6.10.5):** `PUT content/bom/<childRevisionId>` with
  `{parentId, quantity}` — an **upsert** (`PartItemRef::addChild`, §4.3), so a re-run
  after a partial failure converges. No remove/delete is ever issued — deleting BOM
  links stays a manual PLM operation (out of scope).
- **Ref-duplicate warnings: not implemented.** Reference duplicates within a row are
  aggregated as before, silently (explicit user decision, 2026-12-13: "Refs dürfen
  unberücksichtigt bleiben").

**Implementation notes (2026-12-14, round 2):**
- PUT payload is `{parentId, quantity, designators, variantIDs: null}` —
  `variantIDs` is read unconditionally by `PlmMgrBOM::update()` (no `??`),
  so the key must be present; `null` cleanly skips the variant block. The
  KiCad references land in the **existing** `plm_part_item.designators`
  column (no schema change; `PlmMgrBOM::update()` preserves the existing
  value when the key is absent — fixes a silent-loss bug).
- `GET content/versions/<id>` answers **200 with body `null`** when the
  revision does not exist (verified against `PlmMgrVersions::forPk` +
  `AbstractApi`) — the original spec's "404 → exit 1" assumption was wrong;
  the script checks the body.
- `plan` validates the parent and fills `bom_child_revision` per row
  (create → `null` + note; matched → highest-pk revision + tag, editable
  in the plan file). `apply` links only as a **last phase**, after the
  whole row loop succeeded.

## 7. API call table (complete)

| When | Method + route | Payload / body |
|---|---|---|
| index (plan) | `GET content/parts` | — |
| index (plan) | `GET content/categories` | — |
| index (plan) | `GET content/companies` | — |
| index (plan) | `GET content/companytypes` | — |
| index (plan) | `GET content/documentcategories` | — |
| index (plan) | `GET content/status` | — (also the auth probe) |
| apply | `GET content/versions?partId=<partId>` | — (server-side filter; resolves the child revision for attachments + BOM links) |
| parent revision (plan, `--parent-revision`) | `GET content/versions/<id>` | — (200 + body `null` when missing; matched rows additionally use `GET content/versions?partId=<id>` → highest pk) |
| company missing | `POST content/companies` | `{name, typeId, description?}` |
| category missing | `POST content/categories` | `{name, description?}` |
| doc category missing | `POST content/documentcategories` | `{name}` |
| new part | `POST content/parts` | `{ipn, categoryId, description}` |
| MPN link | `POST content/partmanu` | `{partId, manufacturerId, mpn}` |
| datasheet | `POST documents/<revisionId>` | multipart `file` + `category` (name) |
| image | `POST logo/<revisionId>` | multipart `file` (image ext. only) |
| BOM link (apply, `--parent-revision` set) | `PUT content/bom/<childRevisionId>` | `{parentId, quantity, designators: <row references>, variantIDs: null}` (upsert — §4.3/§6.11) |

No `DELETE` is used anywhere; matched parts are never modified except for the
optional BOM link.

## 8. Test plan (executed only after implementation approval)

1. **Unit (pure, no network):** s-expr parser fixtures (values with spaces, parens, Ω,
   quotes), aggregation, DNP skip, delimiter sniffing, IPN generation + normalization
   (the `ELP-R10k-0.1W-0805` case), waterfall precedence (MPN beats description).
2. **Integration (live local instance, port 80):** the local wiki is the test target —
   test data is created through the API with a **distinctive IPN prefix** (e.g.
   `TST-…`) and deleted afterwards via `DELETE content/parts/<id>` (plus its
   `partmanu` link); companies/categories created in tests are likewise removed or kept
   only when harmless ("Datasheet" stays — it is desired state).
   - `plan` on a 3-row fixture CSV: report + plan JSON correct; **zero** writes
     (API-level: re-run `plan` produces an identical plan).
   - `apply` of the accepted plan: parts exist (verified via `GET content/parts`),
     manufacturer link present, datasheet + logo attached (verified via
     `GET documents/<rev>` / `GET logo/<rev>`).
   - BOM link (§6.11): `plan --parent-revision <rev>` + apply →
     `GET content/bom?parentId=<rev>` lists every created/matched child with the row
     quantity; a re-`apply` is a no-op (upsert semantics).
   - Re-run `plan` after apply: all rows MATCHED (idempotency).
   - Negative fixtures: MPN without manufacturer (exit 1, nothing applied);
     ambiguous description (exit 1, candidates listed); 401 (exit 2, nothing sent
     beyond the probe).
3. **Error paths (local mock server):** a tiny stdlib HTTP server mimicking the API —
   400 on `partmanu` (MPN taken), 500 mid-apply → verify the stop-and-report behavior
   and the converging re-plan.

## 9. Open points & known gaps

1. **`content/*` has no role gate** (verified gap in `ContentApi`) — documented here
   and in the skills' SKILL.md; fixing it is a separate plugin change, out of scope.
2. **Partial writes** on mid-apply failure are possible (no cross-HTTP transaction) —
   accepted, mitigated per §6.9/§6.10.
3. **Custom symbol field mapping** (§5.5): which KiCad fields carry MPN/manufacturer is
   project-library dependent — decided on the first real project, recorded in config.
4. **DNP** skipped by default (§5.4) — fixed.
5. **Reichelt/Völkner extraction** is scraping-fragile — best-effort only; layout
   changes degrade to "no asset for this row", never a failure (§5.6).
6. **Provider API keys** (Mouser/Farnell) are optional — without a key the provider's
   API path is skipped; keys live only in the project-local config, never in the repo.
7. **Naming templates** are project-specific — the wizard (§3.4) sets them on first use;
   sensible defaults ship in the script.
