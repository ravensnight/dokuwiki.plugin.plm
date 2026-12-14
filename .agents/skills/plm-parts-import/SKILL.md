---
name: plm-parts-import
description: Step 2 of the PLM PCB workflow. Import a canonical PLM BOM (<stem>-export.json from the plm-kicad-export skill, with the per-row datasheet/image references embedded, or a foreign BOM CSV with a column mapping) into the PLM exclusively via the REST API: MPN-first existence check, generated IPNs, manufacturer company + MPN link, datasheet as document (category "Datasheet", auto-created) and image as revision logo. Import artifacts are named per source (<stem>-import-plan.json etc.); --source picks the source when several exports exist. Always plan first, present the proposal, and only apply after the user accepts. Use when the user wants to import a BOM into the PLM, sync parts from a KiCad export, or register manufacturers/MPNs.
---

# plm-parts-import — PLM BOM → PLM (REST API only)

Step 2 of the two-step workflow (master plan:
`.agents/plans/pcb-bom-import-skill-plan.md`). Step 1 is the `plm-kicad-export`
skill, which produces a single `<stem>-export.json` (full BOM rows with the
per-row datasheet/image references) under the PLM plugin's
`build/plm-kicad-export/` directory, named after the source schematic file. All
import artifacts carry the same `<stem>`: `<stem>-import-plan.json`,
`<stem>-source-export.json` (or `-source-bom.csv` for a foreign CSV),
`<stem>-import-result.json` under `build/plm-parts-import/`.

The script is `plm_parts_import.py` next to this file. Python 3 standard library
only. **All PLM access goes through the REST API** (`doku.php?plm=/api/v1/…`)
with HTTP Basic Auth — the script never touches the database, the media
folder, the KiCad project dir, or any file outside the PLM plugin's `build/`
dir.

## Hard rules

- **Plan first, always.** `plan` writes nothing to the PLM. Present the
  proposal to the user. **Only run `apply` after the user explicitly
  accepts** ("accept", "ja, importiere", …). If the user modifies rows,
  edit the `<stem>-import-plan.json` (or the BOM and re-plan) and
  re-present.
- **Existence check is MPN-first.** KiCad files carry only the MPN; IPN /
  description matching is only a fallback for rows without an MPN.
- **Fail closed.** Missing config, unreadable auth file, or HTTP 401/403
  aborts with exit 2 — never proceed with a guessed login.
- **Stop on the first failure during apply** and report it; the run is
  idempotent, so the user can fix the cause and re-run `apply` — already
  created parts are detected as existing and skipped.
- Never invent data: empty fields in the BOM stay empty; a row without any
  resolvable IPN is flagged as an error, not guessed.

## Workflow

1. **Preconditions:** the global config
   `<plm-plugin>/build/plm-config.json` exists (created by the plm-kicad-export
   `init` wizard — it holds `wiki_url`, `auth_file`, `default_category`,
   `datasheet_category`, `company_type`, `naming`). The optional per-project
   config `<plm-plugin>/build/<projekt>/kicad-config.json` adds
   `field_mapping` / `column_mapping` when they deviate from the defaults.
   The auth file (two lines: username / password, chmod 600) is readable.
2. **Plan:**
   ```sh
   python3 plm_parts_import.py plan --source <stem>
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
     a table: per line — action, IPN, MPN, category, manufacturer, assets;
     plus planned company/category creation.
   - Exit 1 if any row is flagged (e.g. IPN collision without MPN match).
3. **Present** the proposal to the user. Wait for the decision.
4. **Apply** (only after explicit acceptance):
   ```sh
   python3 plm_parts_import.py apply --source <stem>
   ```
   `<stem>` resolution as for `plan` (unique plan → default, several →
   required). Re-checks preconditions against the live PLM (IPN still free),
   then per
   row: create part (auto-revision "… / Rev. A"), resolve/create the
   manufacturer company (type from config, default `MAN`), link the MPN
   (globally unique in the PLM), upload the datasheet as a document into the
   (auto-created) "Datasheet" document category, upload the image as the
   revision logo. Writes
   `<plm-plugin>/build/plm-parts-import/<stem>-import-result.json`.

## Foreign BOM CSVs (no plm-kicad-export)

`plan --bom /path/to/foreign.csv --mapping "mpn=PartNumber,manufacturer=Vendor,value=Value,quantity=Qty,description=Desc,references=Designator,category=Cat,ipn=IPN"`

The mapping (canonical field = source column) is required when the header is
not the canonical one; it can also live in the config as `column_mapping`.
A foreign CSV carries no assets — parts are imported without
datasheet/image. The import artifacts are named after the CSV file name
(`foreign.csv` → `<stem>-import-plan.json` etc.), so a foreign BOM never
clashes with a plm-kicad-export artifact unless it shares the exact file name.

## API facts relied on (verified against the plugin source)

- `POST content/parts` requires `ipn`, `description`, `categoryId` (a part
  category id — `default_category` from the config is the fallback) and
  **auto-creates** an active revision; the response carries the part `id`.
- The revision is resolved via `GET content/versions?partId=<id>` (pick
  `statusId == 1`).
- `POST content/partmanu` needs `partId` + `manufacturerId` + `mpn`; the MPN
  is **globally unique** — a collision is a hard error from the API.
- `POST content/companies` needs `name` + `typeId` (resolved live from
  `GET content/companytypes` by the config `company_type` name, default MAN).
- Document upload: `POST documents/<revisionId>` multipart field `file`,
  form field `category` = **name** of the document category (unknown names
  fall back to the default — so the script pre-creates "Datasheet" with
  `active: true`; created categories are inactive by default).
- Logo upload: `POST logo/<revisionId>` multipart field `file`, image
  extensions only.
- Part category create: `POST content/categories` with `active: true`
  (also inactive by default).
- All read shapes: parts `{id, ipn, description, categoryId,
  manufacturer: [{manufacturerId, mpn}]}`.

## Exit codes

0 ok · 1 content error (CSV, flagged rows, IPN/MPN collision, apply stopped)
· 2 environment error (config/auth/wiki)
