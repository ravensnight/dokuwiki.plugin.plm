---
name: plm-parts-import
description: Step 2 of the PLM PCB workflow. Import a canonical PLM BOM (<stem>-export.json from the plm-kicad-export skill, with the per-row datasheet/image references, RoHS/REACH compliance findings and per-provider supplier product-page links embedded, or a foreign BOM CSV with a column mapping) into the PLM exclusively via the plm CLI (tools/plm-cli, driven as a subprocess): MPN-first existence check, generated IPNs (per-kind templates from the config `naming` block) and generated English part descriptions — for re-imports of existing parts, IPN/description migration with a collision check —, manufacturer company + MPN link, datasheet as document (category "Datasheet", auto-created), image as revision logo, and — for export artifacts only — auto-set of RoHS/REACH `auto_conform` statuses on the new revision (never overwriting a manual status) and best-effort creation of one supplier link row per providing provider (supplier company type SUP, SPN + product-page URL, attached to the MPN row). Optionally links every non-DNP row as BOM child of a parent part revision (`plan --parent-revision <rev>`; KiCad references → `designators`); `apply --dry-run` simulates the full run without writing anything. Import artifacts are named per source (<stem>-import-plan.json etc.); --source picks the source when several exports exist. Always plan first, present the proposal, and only apply after the user accepts. Use when the user wants to import a BOM into the PLM, sync parts from a KiCad export, register manufacturers/MPNs, push export compliance findings into the PLM, or collect supplier product-page links.
---

# plm-parts-import — PLM BOM → PLM (plm CLI only)

Step 2 of the two-step workflow. Step 1 is the `plm-kicad-export`
skill, which produces a single `<stem>-export.json` (full BOM rows with the
per-row datasheet/image references) under the PLM plugin's
`build/plm-kicad-export/` directory, named after the source schematic file. All
import artifacts carry the same `<stem>`: `<stem>-import-plan.json`,
`<stem>-source-export.json` (or `-source-bom.csv` for a foreign CSV),
`<stem>-import-result.json` under `build/plm-parts-import/`.

The script is `plm_parts_import.py` next to this file. Python 3 standard library
only. **All PLM access goes through the plm CLI** (`tools/plm-cli` in the same
repo, driven as a subprocess; password via the `PLM_CLI_PASSWORD` env, wiki URL
and user from the config) — the script has no REST plumbing of its own and
never touches the database, the media folder, the KiCad project dir, or any
file outside the PLM plugin's `build/` dir.

The export artifact's rows are already in the **canonical import format**
(the exact row dicts this script reads: `csv_row`, `references`, `value`,
`description`, `mpn`, `ipn`, `manufacturer`, `quantity`, `dnp`, `category`,
`extra`, plus the per-row `specs` object (footprint size/package +
symbol polarity + datasheet power/voltage/tolerance — the input for
IPN/description generation, see below), the per-row `compliance` object
from the plm-kicad-export RoHS/REACH pass and the per-row `links` object — supplier product-page links
`{provider: {"url": str|null, "spn": str}}` for every provider that yielded
data for the row; see "Supplier product-page links" below), so importing a
plm-kicad-export artifact needs **no field mapping**
— the KiCad→canonical mapping lives in the export. The reader is strict:
`csv_row` must be present, `quantity` an int ≥ 1, `dnp` a bool; old-format
exports (no `csv_row`, asset objects instead of path strings) are rejected
with a clear error — re-run plm-kicad-export. `datasheet` / `image` are
relative path strings (resolved against the artifact dir); `datasheet_url` /
`image_url` are provenance-only and ignored by the import.

## Hard rules

- **Plan first, always.** `plan` writes nothing to the PLM. Present the
  proposal to the user. **Only run `apply` after the user explicitly
  accepts** ("accept", "ja, importiere", …). If the user modifies rows,
  edit the `<stem>-import-plan.json` (or the BOM and re-plan) and
  re-present.
- **Existence check is MPN-first.** KiCad files carry only the MPN; IPN /
  description matching is only a fallback for rows without an MPN.
- **Fail closed.** Missing config, unreadable auth file, or a CLI auth
  failure (exit 2) aborts with exit 2 — never proceed with a guessed login.
- **Stop on the first failure during apply** and report it; the run is
  idempotent, so the user can fix the cause and re-run `apply` — already
  created parts are detected as existing and skipped.
- Never invent data: empty fields in the BOM stay empty; a row without any
  resolvable IPN is flagged as an error, not guessed.

## Workflow

1. **Preconditions:** the global config
   `<plm-plugin>/build/plm-config.json` exists (created by the plm-kicad-export
   `init` wizard — it holds `wiki_url`, `auth_file`, `default_category`,
   `datasheet_category`, `company_type`, `naming`, and optionally `plm_cli`
   (plm CLI location override; default `<plm-plugin>/tools/plm-cli`)). The
   optional per-project config `<plm-plugin>/build/<projekt>/kicad-config.json`
   adds `field_mapping` / `column_mapping` when they deviate from the
   defaults. The auth file (two lines: username / password, chmod 600) is
   readable.
2. **Plan:**
   ```sh
   python3 plm_parts_import.py plan --source <stem> [--parent-revision <rev>]
   ```
   `<stem>` is the source key (schematic file name without `.kicad_sch`).
   Omitted when there is exactly one export in `build/plm-kicad-export/`; with
   several exports it is **required** (hard error with the candidate list —
   no guessing which BOM to import).
   - Reads `<plm-plugin>/build/plm-kicad-export/<stem>-export.json` (assets
     are embedded per row, resolved relative to the artifact directory)
     and probes the live PLM (`categories`, `companies`, `companytypes`,
     `documentcategories`, `parts` incl. their MPN links).
   - Resolves each row: existing by MPN → `skip`; new → `create` with
     generated IPN (config `naming`: prefix, per-class templates,
     `normalization` map) or the IPN from the CSV for foreign BOMs.
   - Writes `<plm-plugin>/build/plm-parts-import/<stem>-import-plan.json` (plus a
     copy of the source as `<stem>-source-export.json` next to it) and prints
     a table: per line — action, IPN (for skip rows with a planned IPN
     migration the **target** IPN; `*` flags rows that carry an error),
     MPN, category, manufacturer, assets
     (incl. `links:mouser,farnell,…` when the row carries supplier links);
     plus planned company/category/supplier-company creation.
   - Exit 1 if any row is flagged (e.g. IPN collision without MPN match).
   - `--parent-revision <rev>` (optional): the **pk** of the parent part
     revision (e.g. the main board's revision — the BOM is imported *into*
     that assembly). Validated via `GET content/versions/<id>` (missing
     revision → error, exit 1). When set, the plan stores
     `parent_revision` (+ tag/IPN for display, shown in the proposal
     header) and every non-DNP row carries a planned BOM link:
     create rows → the auto-revision created on apply
     (`bom_child_revision: null` + note); matched rows → that part's
     **latest revision (highest pk)** (`bom_child_revision` +
     `bom_child_revision_tag`, editable in the plan file before
     acceptance). Without the flag the import behaves exactly as before
     (no BOM link).
3. **Present** the proposal to the user. Wait for the decision.
4. **Apply** (only after explicit acceptance):
   ```sh
   python3 plm_parts_import.py apply --source <stem> [--dry-run]
   ```
   `<stem>` resolution as for `plan` (unique plan → default, several →
   required). Re-checks preconditions against the live PLM (IPN still free),
   then per
   row: create part (auto-revision "Rev. A" — tags are IPN-free, no `/`), resolve/create the
   manufacturer company (type from config, default `MAN`), link the MPN
   (globally unique in the PLM), upload the datasheet as a document into the
   (auto-created) "Datasheet" document category, upload the image as the
   revision logo, then **RoHS/REACH compliance** (export artifacts only,
   see below) onto the new auto-revision, and — export artifacts with
   `links` only — the **supplier product-page links** (see below): one row
   per providing provider on the MPN row just linked (best-effort, never
   aborts the import). **Last phase** (only when the plan carries
   `parent_revision` and no row failed): link every non-DNP row as BOM
   child of the parent revision — `PUT content/bom/<childRevisionId>`
   with `{parentId, quantity, designators, variantIDs: null}`; the
   row's KiCad **references** land in the PLM's `designators` column.
   Upsert semantics → a re-apply converges; the script **never**
   deletes BOM links. Writes
   `<plm-plugin>/build/plm-parts-import/<stem>-import-result.json`
   (includes a `bom_links` count).
   - **`--dry-run`** (simulation only): simulates the full apply with
     **GETs only** — per row a `would create …` / `would skip …` line,
     a `would set compliance (rohs/reach) → auto_conform …` line per create
     row with planned compliance targets, a `would create supplier link <company>
     (SPN …)` line per create row (and a `would attach supplier link …` line
     per matched row resolved against its live MPN row), and a `would link BOM: parent <rev> (tag), qty N, designators
     '<refs>'` line per linked row; the IPN-collision re-check flags
     `WOULD FAIL` rows. Footer: `would create N, would skip M, would
     fail K — dry-run made no changes`. Exit `0` if nothing would fail,
     else `1` (a pre-apply gate). **No file is written** (no result
     JSON, no plan edit).

## Foreign BOM CSVs (no plm-kicad-export)

`plan --bom /path/to/foreign.csv --mapping "mpn=PartNumber,manufacturer=Vendor,value=Value,quantity=Qty,description=Desc,references=Designator,category=Cat,ipn=IPN"`

The mapping (canonical field = source column) is required when the header is
not the canonical one; it can also live in the config as `column_mapping`.
A foreign CSV carries no assets — parts are imported without
datasheet/image. The import artifacts are named after the CSV file name
(`foreign.csv` → `<stem>-import-plan.json` etc.), so a foreign BOM never
clashes with a plm-kicad-export artifact unless it shares the exact file name.

## RoHS/REACH compliance (plm-kicad-export artifacts only)

The per-row `compliance` object of the export (`{"rohs": {"signal", "source",
"value", "date"}, "reach": {...}}` — see the plm-kicad-export skill) is read
by `plan` and turned into a `compliance` block on the plan row. Only an
explicit `conform` signal becomes a target: the apply step issues
`PUT content/versions/<revisionId>` with `rohsStatus: "auto_conform"` /
`reachStatus: "auto_conform"` plus the composed comment
(`Auto: <source>[, <date>]: <value>`), **only** when the revision's stored
status for that regulation is still `unknown` — a manual `reviewed_conform` /
`non_conform` is never overwritten (skipped regulations are reported per row:
`compliance: übersprungen (…)`). `non_conform` / `mention` signals never
auto-set anything; they appear as review notes in the plan. Foreign-CSV
imports and `--no-fetch` exports carry no compliance data and are unaffected.

## Supplier product-page links (plm-kicad-export artifacts only)

The per-row `links` object of the export (`{provider: {"url": str|null, "spn":
str}}` — one entry per provider that yielded data for the row: Mouser SPN =
`MouserPartNumber` + `ProductDetailUrl`, Farnell SPN = SKU with **no URL**
(not derivable from the API; fill it in via the PLM UI later), Reichelt/
Völkner SPN = MPN + search-page URL) is read by `plan` and turned into a
`supplier_links` list on the plan row (provider key capitalized → supplier
company name: `mouser` → Mouser, `voelkner` → Voelkner; unknown companies
are flagged and scheduled for creation with **company type SUP**, not the
manufacturer type — live type name `SUP`, overridable per config as
`supplier_company_type`).

Apply attaches each link to the row's **MPN row** (`plm_manufacturer_part`):
create rows → the MPN row just linked; matched rows (action `skip`) → the
part's existing MPN row resolved via `GET content/partmanu?partId=`
(MPN match first, then manufacturer name). Without an MPN row the links are
logged and skipped. Each link: dedupe check against `GET
content/partsup?mpnId=<mpnRowId>`, then `POST content/partsup` with
`{mpnId, supplierId, spn, description, url}`. Conflicts (supplier already
assigned to the MPN row, SPN already used by the supplier) and other API
errors are logged per link and **never abort the import** — the links are a
convenience, not part of the import itself. Per-link outcomes land in the
result JSON (`supplier_links`, and per created part under
`created[].supplier_links`), and the apply footer prints a
`supplier links: K/N created` summary. Re-applies converge (dedupe check).
Foreign-CSV imports and `--no-fetch` exports carry no links and are
unaffected.

## IPN & description generation (export rows with `specs`)

For export rows that carry a `specs` object (plm-kicad-export artifacts;
foreign-CSV rows have none and keep the legacy path below), `plan` derives
the IPN and the English part description from the row's own data — never
invented, every missing attribute simply stays out of the result.

**Kind detection (`kind_of`)** — decides the template + value/description
handling. Primary: the designator prefix of the *first* reference
(`R`→resistor, `C`→capacitor, `L`→inductor, `D`→diode, `U`→ic,
`Q`→transistor, `J`→connector, `X`→crystal, `F`→fuse, `T`→transformer,
`K`→thermistor, `SW`/`S…`→switch). One refinement: a `C`-designated part
whose `specs.polarity` is `polar` becomes kind `electrolytic` (different
IPN type letter, `EC` vs `C`). Fallback without a usable reference:
text keywords in value/description (resistor/ohm/Ω, capacitor/µf/nf/pf/…,
inductor/µh, diode), then `default`.

**IPN value (`ipn_value`)** — per kind:

- Passive (resistor/capacitor/inductor/electrolytic): the KiCad value with
  separators replaced by `n` and spaces removed — `4,7nF` → `4n7` (the
  decimal separator takes the unit letter; `100nF` → `100n`), `10µH` →
  `10uH`, `10k` → `10k`. Tolerance is **deliberately not** in the IPN.
- `ic`: the MPN (spaces removed), else the value — e.g. `ATMEGA8A-AU`.
- `diode`: the MPN (spaces removed), else the value — e.g. `1N4148W-TP`.
- Text types (switch/transistor/connector/crystal/fuse/transformer/
  thermistor/default): the value's words joined with `-` (MPN fallback) —
  e.g. `Kailh MX Hotswap Socket`.

**IPN assembly (`generate_ipn`)** — picks the template from the config
`naming` block: `templates[kind]` (falls back to `templates.default`, then
`{prefix}{value}`) and fills the tokens `{prefix}` (config `naming.prefix`),
`{value}`, `{size}`, `{power}`, `{voltage}`, `{tolerance}`, `{package}`.
From `specs`: `{size}` = `size` (SMD code) falling back to `package_token`
(for non-SMD packages: `SOD123`, `TQFP32`, …), `{power}`/`{voltage}`/
`{tolerance}` = the compacted spec values (`0.125 W` → `0.125W`),
`{package}` = `package_token`. Empty tokens leave no trace — consecutive
dashes are collapsed, leading/trailing dashes stripped. Tolerance is a
token (available for templates) but no default template uses it.

**Description (`build_description`)**:

- Passive: `<TypeWord> <display value>` + comma-separated **only-present**
  attributes in fixed order: power, voltage, tolerance, polarity
  (`polar`/`unpolar`), package. The display value gets a unit for
  resistors (`22` → `22 Ohm`, `10k` → `10 kOhm`, `M`-suffix → `MOhm`,
  decimal comma → dot) and a space before the unit for
  capacitor/inductor values (`4,7nF` → `4.7 nF`, `10µH` → `10 µH`).
  Example: `Resistor 22 Ohm, 0.125 W, 1 %, 0805 (2012 Metric)`,
  `Capacitor 4.7 nF, unpolar, 0805 (2012 Metric)`.
- Text types (diode/ic/switch/…): `<TypeWord> <MPN or value>` + the
  **normalized KiCad description** (first letter lowercased, a space
  before a standalone `V`/`A` after a digit, a trailing type word and a
  leading duplicate of the value/MPN stripped) + the package — **only if**
  the package is not already mentioned. The datasheet-extracted
  power/voltage/tolerance are deliberately **not** used for text types:
  those specs can come from a family datasheet and would contradict the
  symbol's description (they still ride along in `specs` for reference).
  Example: `Diode 1N4148W-TP, 75 V 0.15 A Fast switching, SOD-123`.
- No `specs` (foreign CSV): the row's own `description`, unchanged.

**IPN migration on re-import (skip rows with `specs`)** — when a row
resolves to an **existing** part (MPN-first match) and the row carries
`specs`, `plan` recomputes the IPN/description and schedules a migration
when the computed value differs from the live one: the plan row gets an
`updates` block (`{ipn: {old, new}, description: {old, new}}`) and notes
showing the `old → new` values. The **IPN collision check** runs against
both the live IPNs *and* all IPNs planned elsewhere in this run
(`planned_ipns` map): if the planned IPN is already owned by another part,
the row is flagged `error: true` and the IPN update is skipped (the
description update still applies). `plan` exits 1 on any flagged row, and
`apply` stops on the first failure — a flagged row is never applied.
Foreign-CSV rows (no `specs`) keep the old behavior: matched rows are
skipped without updates.

**Apply of updates** — per skip row with an `updates` block, **one**
`PUT content/parts/<id>` with the **full** part payload: the service
always writes `ipn`, `description` *and* `categoryId` (missing keys fall
back to `''`/1), so the live part is re-read first and unchanged fields
are passed back as-is. After the PUT the script refreshes its local
indexes, so a later row in the same run cannot plan into the IPN that
was just migrated. Re-planning after an apply yields `updates: null`
everywhere (idempotent — the live values already match). `apply --dry-run`
prints `would update ipn/description: old → new` per field without
writing anything.

**Legacy path (foreign CSV, no `specs`)** — `generate_ipn` applies the
config `naming.normalization` map to the value/description text, extracts
value/power/size from it (fractional or absolute wattage, first SMD size
code) and fills the same template tokens; `build_description` returns the
row's description unchanged.

## API facts relied on (verified against the plugin source)

The skill drives the **plm CLI**, which talks to the very same endpoints —
the facts below still hold and are what the CLI commands (`list` / `get` /
`create` / `set` / `upload` / `assign`) rest on:

- `POST content/parts` requires `ipn`, `description`, `categoryId` (a part
  category id — `default_category` from the config is the fallback) and
  **auto-creates** an active revision; the response carries the part `id`.
- The revision is resolved via `GET content/versions?partId=<id>` (pick
  `statusId == 1`).
- `POST content/partmanu` needs `partId` + `manufacturerId` + `mpn`; the MPN
  is **globally unique** — a collision is a hard error from the API. The
  response carries the MPN row's `id` (`mpnId`).
- `GET content/partmanu?partId=<id>` lists a part's MPN rows (`{id,
  partId, manufacturerId, manufacturerName, mpn, description, url}`).
- Supplier links: `GET content/partsup?mpnId=<mpnRowId>` (MPN-scoped
  listing) and `POST content/partsup` with `{mpnId, supplierId, spn,
  description?, url?}` — the (supplier, MPN-row) pair and the per-supplier
  SPN are each unique; violations are API errors the skill logs and skips.
- `POST content/companies` needs `name` + `typeId` (resolved live from
  `GET content/companytypes` by the config `company_type` name, default MAN).
- Document upload: `POST documents/<revisionId>` multipart field `file`,
  form field `category` = **name** of the document category (unknown names
  fall back to the default — so the script pre-creates "Datasheet" with
  `active: true`; created categories are inactive by default).
- Logo upload: `POST logo/<revisionId>` multipart field `file`, image
  extensions only.
- BOM link: `PUT content/bom/<childRevisionId>` with `{parentId,
  quantity, designators, variantIDs: null}` — upserts the `plm_part_item`
  row (quantity + designators). `variantIDs: null` is **required** in
  the body: the service reads the key unconditionally; `null` skips the
  variant block.
- `GET content/versions/<id>` answers **200 with body `null`** for a
  missing revision (not 404) — validation must check the body, not the
  status code.
- Part category create: `POST content/categories` with `active: true`
  (also inactive by default).
- All read shapes: parts `{id, ipn, description, categoryId,
  manufacturer: [{manufacturerId, mpn}]}`.

## Exit codes

0 ok · 1 content error (CSV, flagged rows, IPN/MPN collision, apply
stopped; `apply --dry-run` with would-fail rows) · 2 environment error
(config/auth/wiki)
