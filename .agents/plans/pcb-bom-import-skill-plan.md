# PCB BOM → PLM part import — new skill (plan)

> Status: **PROPOSED — not implemented. Awaiting user approval (Change Management Protocol).**
> Authored 2026-12-10. All schema/API facts below verified against the working tree
> (plugin at `c1cd8d8`).
>
> This plan defines a **new agent skill** under `<plm-plugin>/.agents/skills/` that
> imports **parts + part revisions** from a PCB bill of materials into the PLM
> database. It is deliberately scoped to **parts + revisions** only — no product,
> variant or BOM-structure (parent/child) import (see §2.4).

---

## 1. Goal & non-goals

**Goal.** Give the agent a reusable, deterministic way to get PLM master data out of a
PCB project:

- **Path A — CSV:** import a BOM CSV (default mapping: **KiCad** export; other
  exporters supported via a documented **column mapping**).
- **Path B — KiCad schematic:** read `*.kicad_sch` directly (symbols → parts)
  with the same resolution pipeline as Path A.

Both paths resolve rows against existing `plm_part` rows and, after a **dry-run** that
reports every resolution, import **all-or-nothing**: if any row cannot be resolved
satisfactorily, *nothing* is written.

**Non-goals (this plan):**

- Importing BOM *structure* (which part is used where, quantities per parent) — that is
  the `plm_product`/`plm_product_variant`/`plm_part_item` world and a separate effort.
- Supplier (SPN) data.
- Any change to the PHP/JS UI. The skill is CLI/agent-side only.

## 2. Decisions already fixed by the user (2026-12-10)

These were asked and answered; they are **not** open options:

1. **Input formats:** column mapping with **KiCad CSV as the default**; plus
   **direct KiCad schematic** support (Path B).
2. **Part identity:** waterfall **MPN → IPN → description**.
3. **Master-data gaps:** **dry-run first; all-or-nothing apply.** If any row would
   fail, reject the whole import and report which row(s) failed.
4. **Artifact location:** `<plm-plugin>/.agents/skills/part-import/` with `SKILL.md`
   and Python script(s) (name per §5).

## 3. Domain facts (verified)

### 3.1 Target tables

| Table | Columns (import-relevant) | Notes |
|---|---|---|
| `plm_part` | `id`, `ipn` **UNIQUE NOT NULL**, `description`, `category_id` (nullable FK → `plm_categories`) | The identity key is `ipn`; description is *data*, not an identity key at the DB level. |
| `plm_part_revision` | `id`, `part_id` (FK RESTRICT), `revision_tag` **UNIQUE (globally!)**, `status_id` | `revision_tag` is globally unique — import must generate tags, not reuse `v1` everywhere. |
| `plm_manufacturer_part` | `id`, `part_ipn_id` (FK RESTRICT), `manufacturer_id` (FK RESTRICT), `mpn` **UNIQUE NOT NULL**, `description` | MPN is globally unique across all parts; the waterfall's MPN step means: if MPN X is already attached to *any* part, that part is the match — regardless of which part the row "looks like". |
| `plm_categories` | `id`, `name` UNIQUE, `description`, `sort_order`, `active`, `isComposite` | `isComposite` must be set correctly: BOM parts imported here are **components** (typically `isComposite=0`); misclassifying as composite makes them appear expandable in the BOM tree. |
| `plm_companies` | `id`, `name` UNIQUE, `type_id` (FK → `plm_company_types`), `description` | Manufacturer companies. No `active` column. |
| `plm_company_types` | `id`, `name` UNIQUE, … | Live DB has `MAN`/`SUP`/`BOT` — manufacturer companies use type `MAN` (§3.2a). The script resolves the type by name (default `MAN`) and fails if it is absent. |
| `plm_status` | `id`, `name` UNIQUE, `active` | Revision status; import picks one (see §6.4). |

**Implication:** the import can create rows in `plm_categories`, `plm_companies`,
`plm_part`, `plm_part_revision`, `plm_manufacturer_part`. Everything else is read-only.

### 3.2 DB access

- Live DB file: `<wiki>/data/meta/plmdb.sqlite3` (per plugin AGENTS.md §3.5; the
  script must locate it by walking up from the script's own path to the wiki root —
  i.e. `<script>/../../../..` for `<plm>/.agents/skills/part-import/` — and **verify**
  by checking for the `plm_part` table before touching anything).
- The script is **idempotent** by design: it re-resolves against the *current* DB on
  every run; re-running after a successful import produces a no-op report.
- Writes happen in a **single `sqlite3` transaction** (all-or-nothing is then a
  property of the transaction, on top of the dry-run gate).
- Python 3 standard library only (`sqlite3`, `csv`, `argparse`) — no new dependencies
  (Python 3.14 verified available on this machine).

### 3.2a Live-DB facts (verified 2026-12-10, read-only)

- `plm_status`: `1 In Progress`, `2 Released`, `3 Obsolete` (all active) — **there is
  no "New" status.** The import's default status is therefore **`In Progress`**
  (override with `--status`); §6.4's "missing status → exit 2" guard still applies.
- `plm_company_types`: `1 MAN`, `2 SUP`, `3 BOT` — **there is no type literally named
  "Manufacturer"**; manufacturer companies carry type `MAN`. The script resolves the
  manufacturer type by name, defaulting to **`MAN`** (`--company-type` overrides);
  a missing type is a hard environment error, never a guess.
- `plm_categories` are short codes (`ELP`, `MEP`, `EMP`, `ASY`, `MOD`, `MAT`, `HMI`,
  `MAN`) — a KiCad BOM will essentially **never** carry a category column, so the
  common case is "no category" (§6.3: `category_id = NULL` + per-row warning) or a
  `default_category` from the mapping file.
- Live data at the time of writing: 28 parts, 28 revisions, 1 MPN, 3 companies
  (all type `BOT`). Import runs in this environment hit the small-data code paths
  first; the scratch-DB replay (§10.4) must also test against a DB with ≥2 rows
  colliding on the identity waterfall steps.

### 3.3 What a "row" is

A BOM row = one distinct part type. KiCad aggregates identical references into one
BOM row with a quantity; the script must also **re-aggregate** rows that differ only
in whitespace/case, so the same physical part is never imported twice.

## 4. Path A — CSV import

### 4.1 Canonical column set

The skill defines a **canonical model**; every input format is mapped onto it:

| Canonical field | Meaning | Required |
|---|---|---|
| `references` | designator string, e.g. `R1, R2, R3` (not stored — PLM parts carry no designators; used for reporting only) | yes |
| `description` | human-readable value, e.g. `10 kΩ resistor` | yes |
| `mpn` | manufacturer part number, may be empty | no |
| `manufacturer` | manufacturer name, may be empty (only used when `mpn` present) | no |
| `quantity` | integer ≥ 1 | yes |
| `category` | target PLM category name (see §6.3) | no |
| `dnp` | do-not-place flag (`Y`/`N`, KiCad) | no |

### 4.2 Default mapping — KiCad BOM CSV

KiCad "Build BOM" CSV export, first row the header:

```
Reference,Value,Footprint,DNP,Quantity,LCSC
R1, R2,10k,Resistor_SMD:R_0603_1608Metric,N,2,C12345
```

- Column names are matched **case-insensitively**, whitespace-trimmed, so
  minor header variations still work.
- Default canonical mapping: `Reference`→`references`, `Value`→`description`,
  `Footprint`→(stored nowhere by default; see §6.5 option), `DNP`→`dnp`,
  `Quantity`→`quantity`, `LCSC`→(`manufacturer`=LCSC, `mpn`=value of LCSC column).
  A `Manufacturer Part Number` column, if present, takes precedence over LCSC.

### 4.3 Custom mapping

For non-KiCad exporters (JLC, Altium, …) the script takes `--mapping FILE`
(or `--map "canonical=column,canonical=column,..."`):

- `FILE` is a two-column CSV or a simple `canonical=column` line list (no BOM,
  UTF-8). It must cover at least `description` and `references`;
  `quantity` defaults to `1` per row when unmapped.
- Unknown exporter columns are ignored (reported in the summary); unmapped
  canonical fields get their defaults (`mpn`/`manufacturer`/`category` empty,
  `dnp` = N).
- `SKILL.md` ships a worked example: **JLC extended BOM** (`Designator,
  Footprint,Description,Package,MPN,LCSC,Qty` → `references=Designator,
  description=Description, mpn=MPN, manufacturer=LCSC? no: MPN's manufacturer is
  not in the file, so `mpn=MPN` and `manufacturer` left empty, `quantity=Qty`).

### 4.4 CSV parsing rules

- UTF-8, BOM tolerated; `csv` module with sniffed delimiter (`,`/`;`) — KiCad on
  some locales exports `;`.
- A row missing `description` (after trimming) is a **hard error** (it is the
  fallback identity — §6.2).
- `quantity` must parse as an integer ≥ 1, else hard error.
- Blank lines and trailing whitespace are skipped silently.

## 5. Skill artifact layout

```
lib/plugins/plm/.agents/skills/part-import/
├── SKILL.md                  # frontmatter (name/description) + agent-facing guide
├── pcb_bom_import.py         # the CLI (single file, stdlib only)
└── README.md                 # human docs: mapping tables, examples (optional, thin)
```

`SKILL.md` frontmatter (modelled on the existing `finalize` skill):

```yaml
---
name: Part Import
description: Import parts + part revisions from a PCB BOM (CSV with column mapping,
  default KiCad) or directly from KiCad *.kicad_sch files into the PLM database.
  Always dry-run first, then apply all-or-nothing. Use when the user asks to import
  a BOM, a PCB's parts, or a KiCad project's parts into the PLM.
---
```

CLI contract:

```
pcb_bom_import.py preview --csv FILE [--mapping FILE | --map "…"] [--include-dnp]
pcb_bom_import.py preview --kicad FILE [FILE …] [--include-dnp]
pcb_bom_import.py apply   --csv FILE [same options as preview]
pcb_bom_import.py apply   --kicad FILE [FILE …] [same options as preview]
```

- `preview` **never writes** (it opens the DB read-only, `mode=ro`).
- `apply` runs the identical resolution, then writes in one transaction.
  Exit codes: `0` = nothing to do or success, `1` = resolution failure (details
  on stdout), `2` = environment error (DB not found, tables missing, …).
- The agent's workflow per `SKILL.md`: always `preview` first, show the user the
  report, get confirmation, then `apply`. The script itself refuses `apply`
  without the same resolution passing.

## 6. Resolution pipeline (shared by both paths)

### 6.1 Aggregation & normalization

Rows are normalized (trim, collapse internal whitespace, casefold for matching) and
grouped by the **identity key** of §6.2. Quantities of merged rows are summed;
reference lists concatenated (reporting only). If two *different* physical parts
end up with the same identity key, that is a **hard error** (ambiguous BOM),
reported with both reference lists.

### 6.2 Identity waterfall (per fixed decision)

For each aggregated row, in order:

1. **MPN** — `mpn` non-empty → look up `plm_manufacturer_part.mpn` (exact match
   after trim/casefold). If found: that MPN row's `part_ipn_id` **is** the part,
   unconditionally (MPN is globally unique, so this cannot be ambiguous).
2. **IPN** — `mpn` empty → the row must supply an IPN. In KiCad CSV the IPN is not a
   standard column; the default mapping therefore **derives the IPN from the
   description** (see §6.2a below) and looks it up in `plm_part.ipn`. A mapping file
   can map a real IPN column (e.g. an internal number column) and the lookup uses it.
3. **Description** — no IPN derivable/supplied → exact, casefold+normalized match
   against `plm_part.description` **within the row's category** (when the row has a
   category), else across all parts. If *more than one* part matches, it is a
   **hard error** (ambiguous description); the report lists every candidate with its
   IPN so the user can disambiguate by editing the BOM or the DB.

#### 6.2a Deriving an IPN (default, no IPN column)

Deterministic, reversible-ish derivation so re-imports hit the same rows:
`IPN = "P-" + sha1(casefold(description) + "|" + (mpn or ""))[:10]` (uppercase hex).
The mapping file may set `ipn=Column` to override with a real internal number
column; when it does, §6.2 step 2 uses that column value directly and step 3 is
still the last resort (description match) — a row with an IPN column whose value
matches no part is **created** with that exact IPN (never derived), because an
explicit internal number must be honored verbatim.

### 6.3 Category resolution

- Row carries a `category` (column-mapped) → resolve by name against
  `plm_categories` (casefold). Unknown → the row is **provisional**: the dry-run
  proposes to **create** the category (`isComposite = 0`, `active = 1`,
  `sort_order` = max+1, description from the row's category text if any) and the
  report lists it under "master data to create". All-or-nothing covers this: if the
  user disagrees, they fix the BOM or the DB and re-run.
- Row carries **no** category → the part is created/kept with `category_id = NULL`.
  A NULL category is legal (`plm_part.category_id` is nullable) but the report flags
  every such row as a warning (uncategorized parts are invisible to the
  composite/component tree logic — `isComposite()` returns false for unknown ids,
  which is actually correct for components).
- A mapping file may pin a default category for all rows
  (`default_category=Name` line) — still reported, still all-or-nothing.

### 6.4 Revision creation

- **Existing part** (matched in §6.2): the import does **not** create a revision —
  the part already has at least one revision; inventing revisions would be noise.
  The report says "existing, unchanged".
- **New part**: create one revision with
  `revision_tag = "v1" + suffix` where the suffix is a 4-char zero-padded counter
  scoped to the run to keep the *global* `revision_tag` UNIQUE column happy even
  when several parts are created in one import (e.g. `v1-0001`, `v1-0002`, …).
  (Alternative: per-part `v1` with a pre-check that `v1` is globally free — rejected
  because "v1 free" is not a meaningful invariant once multiple parts exist.)
- **Status**: resolved by name from `plm_status` (casefold, `active=1` rows only).
  Default **`In Progress`** (no "New" status exists in the DB — §3.2a);
  `--status NAME` overrides. Missing/unknown status name →
  environment error (exit 2) — the script will not guess.

### 6.5 Manufacturer/company & MPN link

When the row has `mpn` (and it was *not* already resolved by an existing MPN row —
that case is covered by "existing, unchanged"):

- `manufacturer` name present → resolve `plm_companies` by name (casefold, join
  `type_id` to a company type named **`MAN`** — the DB has no "Manufacturer" type,
  §3.2a — for validation; `--company-type NAME` overrides the type name). Unknown
  company → proposed company creation (type resolved by name; **hard error** if
  that type is missing — never guess a type).
- `manufacturer` empty but `mpn` present → **hard error**: an MPN without a
  manufacturer is meaningless in `plm_manufacturer_part` (NOT NULL FK). The report
  tells the user to add the manufacturer column to the BOM. (KiCad LCSC export
  always has the manufacturer implicit = LCSC; the default mapping sets it.)
- New MPN link: `mpn` must be globally unique — guaranteed because the row was
  unresolved (no existing MPN row with that value), and aggregation guarantees one
  link per MPN per run; a second row with the same MPN in the same file is merged
  in §6.1, a collision with an *existing* part is impossible by the waterfall order
  (MPN would have matched in step 1).

### 6.6 Edge cases (all hard errors unless stated)

| Case | Behavior |
|---|---|
| DNP row (`dnp = Y`) | **skipped by default**; `--include-dnp` imports it (it is still a part that exists in the catalogue). Report lists skipped DNP rows either way. |
| Duplicate reference lists within one file (same part, different rows) | merged in §6.1. |
| Same description, different MPN (or vice versa) | **hard error** — ambiguous; report both. |
| Description present, MPN present, but MPN belongs to a *different* part with a different description | the MPN wins (waterfall order); the report notes the mismatch so the user can see the part was identified by MPN, not by the BOM's value text. |
| Empty file / header only | exit 0, "nothing to import". |
| DB locked by another connection | exit 2, clear message (SQLite single-writer). |
| Non-UTF-8 CSV | exit 2 with the byte offset; suggest re-export. |
| `quantity` < 1 or non-numeric | hard error, row reported. |
| Category name maps to an **inactive** category | **hard error** (inactive rows are retired; importing into them would hide the part from dropdowns). |

## 7. Path B — KiCad schematic (`.kicad_sch`)

### 7.1 What it reads

A `*.kicad_sch` file's `(symbol (lib_id …) (at …) (property "Value" "…")
(property "Reference" "…") (property "Footprint" "…") (property "DNP" "Y"|"N"
(invisible …)) …)` instances. Per schematic: collect symbol instances; each
instance yields a raw row: `references` = its Reference, `description` = its Value,
plus optional DNP and footprint. Instances with an empty Value are **hard errors**
(unresolved symbols in the design). Multiple schematic files → rows merged through
the identical §6 pipeline (one BOM per run, same as Path A).

The **symbol's value text** is the only part-data KiCad reliably carries in the
schematic; footprint is metadata only. MPN/manufacturer/category are **not** in the
schematic → in Path B the waterfall always runs steps 2→3 (IPN-derived / description),
and category resolution uses `default_category` from a mapping file or none.
`SKILL.md` states this explicitly: Path B is for "get the *parts that exist*" when no
BOM CSV is available; for full fidelity use Path A.

### 7.2 Parsing approach — **two options (decision needed)**

Both are pure-stdlib, read-only, and stop at the per-symbol level (no sheet
instances, no netlist — out of scope).

| | **Option B1 — strict nested S-expression parser (recommended)** | **Option B2 — line-based heuristic** |
|---|---|---|
| How | ~80-line tokenizer → tree; walk `(symbol …)` nodes, read `(property "Value" …)` / `"Reference"` / `"Footprint"` / `"DNP"`. | Regex per line: match `(symbol` … collect `(property "X" "Y")` until balanced close; split on parentheses only inside quotes. |
| Pros | Correct on any valid KiCad file; handles quoted strings with spaces/parens (values like `"10 kΩ (±5%)"`); easy to unit-test with fixtures; the tree is reusable if Path B ever extends to footprints/units. | ~30 lines; zero parser edge cases to reason about in review. |
| Cons | A few more lines of code to review; must handle the file-level `(kicad_sch (version …) (symbol …)* )` wrapper. | Fragile to value strings containing `)` outside quotes (KiCad *does* quote them, but hand-edited or third-party files may not); silent data loss risk if a line wraps. |
| Risk | Low — KiCad's own format is strict; fixtures in the repo cover it. | Medium — hard failures are detectable (missing Reference/Value), *silent* mis-parses are not. |

**Recommendation: B1.** The strictness is exactly what makes Path B trustworthy; the
parser is small enough that the whole skill stays stdlib-only.

### 7.3 Version guard

Read `(version N)` from the header; the script supports the format versions it was
tested against (KiCad 8 = version 20240101, KiCad 7 = 20221018 — verified against
one sample of each at implementation time; unsupported → exit 2 with the version
seen). This prevents silent breakage when KiCad bumps its format.

## 8. Report format (stdout, identical for preview & apply)

```
PLM part import — preview (csv: kicad_bom.csv, 23 rows → 18 aggregated)
DB: /mnt/…/synthhead-wiki/data/meta/plmdb.sqlite3 (ro)

MATCHED (existing, unchanged)      12
  R1,R2  10k            [mpn C12345 → part 7 "Resistor 10kΩ 0603"]
  …
NEW PARTS                          5
  C7       100n 0603    → part "P-1A2B3C4D5E" (cat "ELP", status In Progress)
                              + mpn C2204210 @ LCSC (company exists)
MASTER DATA TO CREATE              1
  category "ELP" (isComposite=0)
SKIPPED (DNP)                      2
  J3         CONN USB
ERRORS                             1
  ✗ row 17: MPN "C999" without manufacturer (add a manufacturer column)

RESULT: FAIL — 1 error. Fix the BOM and re-run preview.
```

On `apply` success, the same report plus a final line
`RESULT: OK — 5 parts, 5 revisions, 1 category created (transaction committed).`

The report is deliberately human-shaped: the agent shows it verbatim to the user;
`SKILL.md` says so.

## 9. Options (open decisions — approval required)

### 9.1 Revision tagging for new parts (§6.4)

- **A (recommended):** `v1-NNNN` per run — globally unique by construction, no
  pre-check queries, monotonic within a run.
- **B:** plain `v1` with a global pre-check (skip/overwrite logic needed when `v1`
  is taken) — nicer tags, extra failure modes, and "v1 taken by another part" is
  normal after the first import, so the pre-check becomes a permanent error path.

### 9.2 Path B parsing (§7.2)

- **A (recommended = B1):** strict nested S-expression parser.
- **B (= B2):** line-based heuristic — smaller, riskier.

### 9.3 Footprint handling (both paths)

- **A (recommended):** ignore footprint (not a PLM concept; keep the model minimal).
- **B:** store in the part's `description` suffix (`"10k (0603)"`) — pollutes the
  identity-derivation input and the description shown in UI; rejected unless the
  user wants it.

### 9.4 DNP default (§6.6)

- **A (recommended):** skip DNP rows by default, `--include-dnp` to import them.
- **B:** import by default, `--skip-dnp` to drop them — DNP parts are still real
  catalogue parts (someone placed them once); but a BOM import's usual intent is
  "parts I actually use", hence A.

## 10. Implementation checklist (executed only after approval)

1. Create `<plm>/.agents/skills/part-import/` + files per §5.
2. `pcb_bom_import.py`:
   - DB discovery + `mode=ro` preview / single-transaction apply (§3.2).
   - CSV reading + canonical mapping + `--mapping`/`--map` (§4).
   - Normalization/aggregation (§6.1), waterfall (§6.2 incl. §6.2a IPN derivation),
     category/company/MPN resolution incl. proposed creations (§6.3, §6.5),
     revision + status handling (§6.4), edge cases (§6.6).
   - KiCad path: version guard (§7.3) + parser per the approved §9.2 option (§7).
   - Report per §8; exit codes per §5.
3. `SKILL.md`: workflow (always preview → user confirms → apply), the two input
   paths, the default KiCad mapping table, the JLC mapping example (§4.3), and the
   "parts+revisions only" scope note (§1).
4. Test fixtures: one KiCad CSV (default columns), one `;`-delimited variant, one
   JLC-style CSV + its mapping file, one `*.kicad_sch` (with a value containing
   spaces + a parenthesis inside quotes) — plus a scratch-DB replay (copy
   `plmdb.sqlite3` to `/tmp/opencode/`, run preview/apply against the copy, diff the
   `plm_*` tables; never touch the live DB from the test).
5. Verify all-or-nothing: a fixture with one bad row must leave **zero** changed
   rows after `apply` (transaction rollback observed, not just pre-check).
6. Docs: update plugin `AGENTS.md` (§2 skill location convention: "skills live in
   `.agents/skills/<name>/` with `SKILL.md`") — **only if** a second skill ever
   appears, otherwise skip to avoid premature documentation.

## 11. Verification

- `preview` on a clean scratch DB copy: all rows reported, zero writes
  (`PRAGMA integrity_check` before/after, plus table counts).
- `apply` on the same copy: report numbers match the preview exactly (determinism);
  re-running `preview` afterwards reports every row as MATCHED (idempotency).
- Negative fixture (MPN without manufacturer): `apply` exits 1, **and**
  `SELECT changes()` / table counts confirm no partial write.
- KiCad fixture: parsed value strings with spaces/quotes/Ω characters byte-identical
  in the report.
- Manual: one real BOM through the skill against a scratch copy, then the PLM UI's
  Parts list showing the new parts with correct category/composite flag.

## 12. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Importing into the **live** DB by accident | DB path derived from script location; `preview` opens `mode=ro`; the apply path refuses to run if the discovered DB is not under a `synthhead-wiki/data/meta` path (fail-closed). |
| IPN derivation colliding with a user-chosen IPN | derivation namespace is `P-` + 10 hex chars; a collision with an existing *user* IPN is detected in the waterfall (step 2 lookup would match it) — reported as MATCHED, which is the correct outcome either way. |
| KiCad format drift | version guard (§7.3) + fixtures per KiCad version at implementation time. |
| Globally-unique `mpn`/`revision_tag` surprises | both are handled structurally (§6.4, §6.5); no `INSERT OR REPLACE` anywhere — plain INSERTs so constraint violations surface as transaction aborts. |
