# AGENTS.md — plm-cli (PLM console client)

## 1. Project Purpose

`tools/plm-cli/` is **plm-cli**, the Python console client for the PLM
DokuWiki plugin. It exposes the PLM data (parts, revisions, products,
variants, BOMs, documents, compliance) as a navigable, filesystem-like
structure and adds a small set of confirmed write operations.

This file is the **single source of truth** for the CLI's architecture and
its conventions. User-facing documentation (usage, command reference,
examples) lives in [`README.md`](README.md); this file documents how the
code is organized, which invariants must hold, and how changes are
verified. The historical round plans live in `~/AI/plans/04-done/` as an
archive only — nothing in the CLI depends on them, and new design
decisions are written HERE, not into a separate plan document.

Keep this file in sync with the code: when the architecture or a
convention below changes, update the matching section in the same change.
Rules marked **(frozen)** were verified against the plugin's actual API
behavior — if one turns out wrong, fix the source plan and this section
together.

## 2. General Agent Instructions

### 2.1 Understand before changing

- Always inspect the relevant existing source files before implementing
  changes; the existing source code is the primary reference.
- Follow the established patterns — the `cmd/` → `contexts/` dispatch,
  `emit` for output, raised errors — instead of introducing alternatives.
- Do not duplicate functionality that already exists; reuse the shared
  helpers (`contexts/shared.py`, `display.py`, `location.py`).

### 2.2 Scope of changes

- Implement only what is required; prefer small, focused changes.
- **Standard library only** — no new dependencies, no new frameworks, no
  build step (Python >= 3.9).
- Avoid unrelated refactoring; never silently remove or change existing
  behavior.
- Keep the two run modes (REPL / single-shot) sharing one command
  implementation — do not fork command logic per mode.

### 2.3 Handling uncertainty

- Never invent plugin API behavior, field names, routes or exit codes.
  Verify against the actual plugin source or a live smoke; the **(frozen)**
  rules in §8 were verified this way.
- If an implementation detail is unclear, investigate before assuming; if
  requirements are ambiguous, ask rather than implement potentially
  incorrect behavior.

### 2.4 Commit messages

- Imperative subject with the `plm-cli: …` prefix; the body explains
  **what** changed and **why** (the problem it solves, the root cause if a
  fix, and any non-obvious decision).
- One logical change per commit; reference the relevant plan section so a
  reader can trace the change.
- Commit and push are separate actions — **no push without an explicit
  request** (see §11).

## 3. Stack & scope

- Python >= 3.9, **standard library only** (no third-party dependencies,
  no build step). Entry points: the `plm` source script and
  `python3 -m plmcli` (both call `plmcli.cli.main()`).
- Talks to the PLM plugin REST API only (`PlmClient` in `api.py`) — never
  to SQLite or DokuWiki internals.
- Two run modes share one command implementation:
  - `plm` → interactive REPL (`shell.py`): persistent location, back
    stack for `cd -`/`back`, state-changing commands are confirmed
    (`Proceed? [y/N]`).
  - `plm <command> [path] [flags]` → single-shot (`cli.py`): no state,
    writes run directly (no confirmation).
- The local commands (`install`/`uninstall`, `cmd/local.py`) are the only
  ones that run before config/auth is touched — they are pure file
  operations (`install.py`).
- Global flags are parsed with `parse_known_args()` on purpose (an
  argparse positional would drop tokens after a flag); everything not
  recognized is the command line, in order.

## 4. Layout

| File | Responsibility |
|---|---|
| `plmcli/cli.py` | arg parsing, REPL bootstrap, single-shot dispatch, `path_first` path extraction |
| `plmcli/shell.py` | interactive REPL: prompt (path rendered through `colorize_path`, abbreviated to the last 3 segments, the WHOLE prompt wrapped through `display.readline_wrap` — `\001`/`\002` around the ANSI so readline measures the visible width; without the wrap the redisplay after history recall garbles the line, fix 2026-12-31), readline tab-completion (the revision sub-path vocabulary below a revision node mirrors `REV_SUBPATHS`; `candidates` is a leaf — no child tokens; a later word carrying a `/` is completed at EVERY depth via `_absolute_candidates`/`_relative_candidates` — the prefix's own location, relative anchored at the current one, so `ls revs/R<tab>` → `revs/Rev.\ A`), command loop, confirm wiring. Completion is RAW-segment based (hard cut 2026-12-31): the readline delims carry NO space, the completer parses the word run escape-aware itself (`_scan_tokens`/`_plain_word` — `\ ` escapes and quoted spans are not word boundaries, unbalanced quotes never crash) and inserts candidates backslash-escaped (`_escape_token`), re-attaching the head words verbatim |
| `plmcli/session.py` | `Session` dataclass (incl. `target_peek` — the `set <target>` peek flag, plan `2026-12-31-plm-cli-set-fields`), `parse_flags`, `emit`, shared render/confirm helpers, `COMPLIANCE_STATUSES`, REGISTRY assembly, `find_command`/`match_command`/`check_context`/`dispatch` |
| `plmcli/api.py` | `PlmClient` (HTTP, `get`/`put_json`/`post_json`/`post_multipart`/`delete`/`fetch_file`, response cache + `clear_caches`) and `ApiError` |
| `plmcli/config.py` | config resolution (flags > env `PLM_CLI_*` > config file), `Config`, `ConfigError`; `Config.colors` carries the raw optional `colors` override block (a non-object block is a `ConfigError`, per-key merges happen in `display.build_palette`) |
| `plmcli/location.py` | `Location` (path → `kind` + segments + `root_seg`/`edge_steps`), `Location.seg_kinds()` (the per-segment object-kind color key, derived from the parse grammar + `REV_SUBPATHS` — kept next to `_classify` so grammar and colors change together), `path_segment` (RAW validation: non-empty, not whitespace-only, not `.`/`..`, no `/` — never rewrites), `quote_segment` (double-quote display for blank-carrying names in `ls` listings), `composite_segment` (RAW `<ipn> - <tag>`), `join_path`, `REV_SUBPATHS`, `ModelError`/`NotFound` — the path grammar of plan 2026-12-30 (§7), raw segments since 2026-12-31 |
| `plmcli/model.py` | `Model`: cached API access + all lookups (`find_*`, `resolve`, `_walk_edges`, `revision_context`, `part_by_id`, `find_used_in_parent`, …) |
| `plmcli/display.py` | `Palette` (ANSI, incl. `italic`; `for_kind(kind, text)`), the object-kind color system (plan 2026-12-30 object-colors): `KIND_COLORS` (the single source of truth — one color per object kind), `CHILD_COLOR_KEYS` (location kind → the entry kind below it), `build_kind_colors`/`build_palette` (config `colors` overrides merged over the defaults, invalid single specs warn instead of crashing), `colorize_path` (the prompt/pwd path renderer), `readline_wrap` (wraps every SGR sequence in `\001`/`\002` — ONLY for the readline prompt, never for ordinary output; unmarked ANSI in the prompt garbles history recall, fix 2026-12-31), plus `render_table`, `kv_table` (optional `italic_keys`), `render_tree`, `compliance_badge`, `qty_text`, … |
| `plmcli/fields.py` | `EDITABLE_FIELDS` (Location-kind → the fields `set` can change); flat, no imports — `get` italicizes the keys outside it |
| `plmcli/install.py` | install/uninstall of the tool shim (no API) |
| `plmcli/cmd/` | one file per command: handler function(s) + a `COMMANDS` list (see §6) |
| `plmcli/cmd/command.py` | the `Command` dataclass (self-contained, §5) |
| `plmcli/cmd/errors.py` | the `CommandError` hierarchy + `raise_from_api` (self-contained, §5) |
| `plmcli/contexts/` | one module per object type (root of the unification plan 2026-12-30): the per-kind logic (`list`/`get`/`set`/`create`/delete info, revision: upload/assign/remove/tree); `cmd/` keeps parsing + registry and dispatches via `contexts.for_kind(kind)` (see §5.1) |
| `plmcli/contexts/shared.py` | helpers used by more than one context (listing emitter, segment builders incl. `_node_label`, location rewrite — `_validate_relocation`/`_rewrite_location`/`_announce_move` + the peek-aware set announcement `_announce_set_move` (plan `2026-12-31-plm-cli-set-fields`; the old set-parse helpers `_subcommand`/`_single_value`/`_normalize`/`_kv` are gone with the field-oriented `set` — field parsing lives in `cmd/set.py`) —, resolvers incl. `_resolve_variant` — both also consumed by `cmd/assign.py`, BOM-node builder, create finisher) plus the read-only listing-target helpers of plan `2026-12-30-plm-cli-ls-targets` (`_resolve_target`, `_entries`, `_list_star` — `ls <target>`/`get <target>`/`ls *`, and the `set <target>` peek); the `_seg` collision is resolved (`_seg` = BOM-node builder, `_seg_or_none` = the old delete.py name builder) |

### 4.1 The object-kind color system (plan 2026-12-30 object-colors)

One color per object kind, the same everywhere — the REPL prompt path,
`pwd` and every listing. Rules that must hold when touching display code:

- `KIND_COLORS` in `display.py` is the **single source of truth** for the
  defaults; every render site goes through `Palette.for_kind(kind, text)`
  (or `colorize_path` for paths). All structure/virtual folders are the
  `folder` group (dim gray) so the objects jump out.
- **Plain listings** (`_emit_listing`) derive the entry kind from
  `child_color_key(sess.location.kind, …)` — callers pass no color hint.
  **`-l` tables** color the FIRST cell with the object's own kind.
  Success/confirm messages keep the plain blue accent (deliberately out
  of the kind system).
- **Prompt/pwd** render through `colorize_path(pal, loc, last=…)`; the
  per-segment kind comes from `Location.seg_kinds()`, which mirrors the
  `_classify` grammar + `REV_SUBPATHS` vocabulary — when the path grammar
  changes, `seg_kinds()` changes with it (they live side by side in
  `location.py` for exactly that reason).
- The config file's optional `colors` block (README "Colors") is a strict
  override layer: missing block/file → silent defaults; a single invalid
  spec → stderr warning + default kept; a non-object block → `ConfigError`.
  `--no-color`, non-TTY stdout and `--json` stay color-free; completion
  candidates are always plain.
- `render_table` pads via `_visible_length` (strips ANSI), so pre-colored
  cells never shift columns.

## 5. Import rules (circular import — read before touching imports)

`session.py` ends with `from .cmd import COMMANDS`, which starts the `cmd`
package while `session.py` is still initializing. Therefore:

1. Every name a `cmd/` module imports from `..session` must be defined in
   `session.py` **above** that line (the "registry assembly" section marks
   the boundary).
2. `cmd/command.py` and `cmd/errors.py` are **self-contained**: they must
   not import anything from `..session`.
3. In `cli.py`/`shell.py`, `from .session import …` must come **before**
   `from .cmd.errors import …` (importing `.cmd.errors` first would start
   the `cmd` package while `session.py` has not run yet).
4. Names defined in `session.py` **below** the `from .cmd import …` line
   (REGISTRY, `find_command`, `match_command`, `check_context`, `dispatch`)
   must not be imported at module level by `cmd/` modules — lazy-import
   them inside the handler (pattern: `cmd/help.py`).

`session.py` itself never imports `cmd.command`: it uses command objects
from the REGISTRY without naming the class.

### 5.1 The `contexts/` package (plan 2026-12-30 `plm-cli-unified-revision-contexts` Phase A)

One module per object type (`workspaces`, `part`, `supplier`, `revision`,
`product`, `document`, `masterdata`); a folder lives in the module of the
object it lists (`revs` → `part.py`, `assigned` → `revision.py`, …).
`cmd/<name>.py` keeps argument parsing + the `COMMANDS` registry and
becomes a thin dispatch stub: `contexts.for_kind(sess.location.kind)` →
call the hook the context offers. The kind → module table and the lazy
`for_kind` (importlib, runtime lookup) live in `contexts/__init__.py`.

**Hooks (the implemented contract):** each context module offers the
hooks its object type supports — `list_content(sess, long)` (`list`),
`current_json(sess)` (the `get` data; the human-readable rendering stays
in `cmd/get.py::_human`), `do_set(sess, fields, flags)` (`set` — `fields`
a `dict[str, str]` parsed + roughly validated by `cmd/set.py`, plan
`2026-12-31-plm-cli-set-fields`: the context handler does value
resolution, fine validation and the PUTs),
`do_create(sess, kind, name, ctx, kv)` (`create`, added after Phase A —
see below) and `delete_info(sess, loc, tctx)` (cascade counts + REPL
prompt + fallback path for `delete`). Not every module offers all of
them: `workspaces` is list+get only (pure collections/folders) and
`supplier` has no `do_set` (supplier rows carry no editable fields — cf.
`fields.py`). Which kinds a command accepts (the supported-kind set) is
per-command gate logic and stays in the `cmd/` modules — each command
declares it as one `_SUPPORTED_KINDS`-style `frozenset` (`_LIST_KINDS`
in `cmd/list.py`, `_GET_KINDS` in `cmd/get.py`, `_SET_KINDS` in
`cmd/set.py`; the sets deliberately differ per command) and dispatches
with a single `contexts.for_kind(kind).<hook>(…)` call — no per-kind
if-chains; an unsupported kind reaches the same `UsageError` text as
before the refactor.

**`create` moved into the contexts (2026-12-30, user decision after
Phase A):** the per-kind POST handlers live in the context modules as a
`do_create(sess, kind, name, ctx, kv)` hook; `cmd/create.py` keeps the
argument parsing, the derivation table (`_derive_kind`), the mandatory
checks, the keyword guards and the help text, and dispatches via
`_CREATE_MODULE` (create kind → context module) →
`contexts.module(...).do_create(...)`. `create` still does not fit the
`for_kind(sess.location.kind)` shape — it is not `path_first` and the kind
comes from the *parent* folder — so its dispatch table is keyed by the
DERIVED kind name, not by the current location kind. The cross-kind
helpers (`_finish`, `_target_segment`, `_find_company_type`,
`_find_revision_ref`) live in `contexts/shared.py`; the enum-only
`_ENUM_VIEWS`/`_flag01` live in `contexts/masterdata.py`. Verified with a
create+delete round-trip per context module (the golden-output diff only
covers the read-only paths). A pre-existing server bug found by the
smoke — creating a variant WITHOUT `root=` inserted the row but the
response transform crashed (`Variant::fetchRevision` →
`Revision::byPK(null)`, no null guard) — was fixed plugin-side on
2026-12-31 (null guard in `Variant::fetchRevision`, plan
`2026-12-31-plm-delete-cascade`).

Import rules (they extend the rules above — the contexts layer obeys the
same circular-import law as `cmd/`, plus one extra):

1. `contexts/` modules import from `..session` **only** names defined
   *above* the registry-assembly line in `session.py` (the same law as
   `cmd/`).
2. `contexts/` modules import `..model`, `..location`, `..display`,
   `..fields` and `cmd.errors` (self-contained) — **never**
   `cmd.command` or cmd handlers.
3. The direction is strictly `cmd/` → `contexts/`: a context module never
   imports a cmd module except the self-contained `cmd.errors`.
4. `contexts/__init__.py` binds **no** `..session` name at import time
   (the lazy `for_kind` lookup is the reason: context modules load at
   runtime via importlib, long after `session.py` finished
   initializing).
5. `cli.py`, `shell.py`, `session.py`, `api.py`, `config.py`,
   `install.py`, `display.py`, `location.py`, `model.py`, `fields.py`
   stay independent of `contexts/` (Phase A moves nothing into them;
   Phase B touches `location.py`/`model.py`/`fields.py` only).

Cross-context helpers live in `contexts/shared.py` (the former private
helpers of `cmd/list.py`, `cmd/set.py`, `cmd/assign.py`, `cmd/delete.py`
and `cmd/create.py`); cmd modules and context modules both import them
from there — never from each other.

## 6. Command conventions

- A command = one `plmcli/cmd/<name>.py` with handler function(s)
  `cmd_<name>(sess, args, flags)` and a `COMMANDS = [Command(...), …]`
  list.
- Registering a new command: add the module to `cmd/__init__.py`
  (import alias `_NAME` + append to the `COMMANDS` tuple — that order is
  the help/completion order).
- `Command` fields (see `cmd/command.py`): `name`, `handler`,
  `description` (help table), `aliases`, `usage`, `detail` (long help),
  `example`, `context` (`any` | `revision` — enforced by
  `check_context`; the old `bom` context is gone, tree/assign/remove/
  upload all use `revision`),
  `flags` (`((name, has_value, default) | (name, has_value, default,
  short), …)` — the name carries **no leading dashes**: `("qty", True,
  None)` is `--qty`; `parse_flags` strips `--` from the token before the
  lookup, so a `"--qty"` spec silently becomes an "unknown flag" — found
  by the live round-3 test. The optional 4th element `short` is a
  single-letter alias **without** the dash (`"l"` for `-l`); `parse_flags`
  resolves single-dash 2-char tokens through it, and `cli.py`
  `_extract_path` skips such tokens so they are never mistaken for the
  path_first location (a value-taking short flag skips flag AND value),
  `path_first` (single-shot: the first positional is the location path),
  `write` (state-changing → confirm in the REPL), `local` (no
  config/auth), `repl_only`.
- `<command> --help|-h` routes to that command's own detail help in BOTH
  run modes: `session.dispatch` rewrites the tokens to `help <command>`
  (no command defines its own `-h`/`--help` flag, so the rewrite is
  conflict-free); `cli.py::_route_command_help` additionally pre-scans the
  single-shot argv because argparse would otherwise swallow `--help`
  before command parsing.
- **`list`/`get` target mode + `ls *`**: a single
  `list`/`get` argument is a TARGET — `contexts/shared.py::_resolve_target`
  resolves it against the current location and the handler swaps
  `sess.location`/`sess.resolved`, renders, and restores in `finally`
  (Linux `ls` peek; a failing target leaves the session untouched).
  `get` is fields-first: a field of the current object always wins over a
  target of the same name. `set <target> field=value …` uses the SAME
  peek machinery (`cmd/set.py` parses the leading non-`=` target token
  itself — set is not `path_first`, like `create`/`delete` — resolves it
  via `_resolve_target`, swaps location/resolved + sets
  `Session.target_peek` and restores in `finally`; a rename field then
  only reports `new path: …` instead of moving). `list *` (and only
  `list`) runs
  `_list_star` — one section per sub-directory via `_entries` (a
  deliberately independent, read-only per-kind table, so the context
  render paths stay untouched); `list **` is a hard-cut UsageError.
  `cli.py::_extract_path` passes the positional tokens `*` and `**`
  through as arguments (never as path_first paths), so single-shot
  `plm list '*'` works (the shell must quote the star) and other
  path_first commands receive the stars in args → their normal usage
  errors.
- Errors are **raised, not printed**: `UsageError` / `NotFoundError` /
  `ApiFailure` (+ `raise_from_api`) from `cmd/errors.py`; both run modes
  translate `CommandError.code` into the process exit code (§7).
- Output goes through `emit(sess, text, json_data=…)` (JSON-mode aware) —
  never raw `print` for command results.

## 7. Exit codes (frozen)

`0` ok · `1` usage · `2` auth (HTTP 401) · `3` not found (404 + `NotFound`)
· `4` API error (403, 5xx, …). Mapped in `cmd/errors.py`
(`raise_from_api`); `ExitRequested` is a `CommandError` with code 0 (clean
REPL end).

## 8. Write-command rules (frozen, verified against the plugin API)

Verified 2026-12-26/27 against `PlmMgrParts::update`,
`PlmMgrVersions::update`, `PlmMgrDocuments::update`, `PlmMgrBOM::update`).

- **Confirm:** in the REPL every write goes through
  `_put_with_confirm` / `_post_with_confirm` (`Proceed? [y/N]`);
  single-shot runs directly.
- **Cache invalidation:** after every successful write call
  `sess.model.client.clear_caches()` **and** `_refresh_resolved(sess)`
  (re-resolves the current location into `sess.resolved`) so the next
  `list`/`get` shows the new state (same as `refresh`). `clear_caches()`
  alone is not enough: `sess.resolved` is the snapshot taken when the
  location was entered, and `get` renders from it.
- **Full vs partial PUT (verified plugin semantics):**
  - `PUT content/parts/<id>` is **not partial** — it always writes
    `ipn`, `description`, `categoryId`. GET the part first, send the
    full payload with the changed field.
  - `PUT content/products/<id>` is **not partial** — it always writes
    `name` (required, empty rejected) + `description`. GET the product
    first, send the full payload with the changed field.
  - `PUT content/revs/<id>`, `PUT docs/<revId>/<docId>` and
    `PUT content/variants/<id>` **are partial** — send only the changed
    keys (the variant service guards every key with `isset()`; `name`
    must not be empty when present).
  - `PUT content/mparts/<id>` **is partial** (`description`/`url`/
    `manufacturerId` are isset()-guarded) **but always requires `mpn`** —
    the server reads it unguarded and rejects empty values; the client
    therefore always sends the (possibly unchanged) live MPN number.
    `url` blank → the server clears the column (`normalizeUrl`);
    non-blank must be a valid http(s) URL. MPN uniqueness is global
    (`assertMpnFree`, own row excluded) and a part may only carry one row
    per manufacturer (`hasManufacturer` check) — both server-side,
    duplicate → exit 4.
- **BOM structure** `PUT content/bom/<childRevId>`: `quantity > 0` =
  upsert (assign), `quantity = 0` = remove (never null). `variantIDs`
  has **replace semantics** and the server reads it via direct subscript:
  the key is always present — explicit `null` when there is nothing to
  assign, **never `[]`** (an empty list is not null and would delete all
  `plm_part_item_variant` rows of the node).
- **`set` on a BOM edge** (`<parent>/assigned/<child>` or
  `<child>/used-in/<parent>`, plan 2026-12-30 §2.5): the edge context
  (`resolved["edge"]` — parent_id, child_id, link: quantity/designators/
  variantIDs) is resolved by `Model._walk_edges` walking `loc.edge_steps`
  (each `assigned` step resolves the child over the unique parent->child
  link via `find_bom_node`, variant-filtered; each `used-in` step
  resolves the parent over the reverse link via `used_in` +
  `find_used_in_parent`; the LAST step's link is the edge context). The
  edge fields (`quantity`/`designators`/`variantIDs` — the names `get`
  reads since the 2026-12-31 field-oriented `set` hard cut: no
  subcommands anymore, `set field=value …`, plan
  `2026-12-31-plm-cli-set-fields`) are settable ONLY where an
  edge resolves; the revision fields (`revisionTag`/`status`/
  `rohsStatus`/`rohsComment`/`reachStatus`/`reachComment`/`logo`) work on
  EVERY revision node with or without an edge (`contexts/revision.py
  do_set` splits the field dict via `fields.EDGE_FIELDS`, not the
  location — both payloads are built BEFORE any write, so a bad value
  aborts before the first PUT; an edge node with both families does TWO
  PUTs, each with its own REPL confirm). `set logo=<file>` is
  the one revision write that is NOT a PUT: a multipart POST `logo/<id>`
  (re-upload replaces, image extensions enforced server-side), and it
  cannot be combined with other fields. `set quantity=0` is
  rejected client-side (that is `remove`), `set designators=` with an
  empty value clears the column (the key is always sent), `set
  variantIDs=` needs >= 1 name and reuses `shared._resolve_variant` (the
  same helper `assign` uses). The
  `variantIDs` key is always present (`null` = keep) so a
  quantity/designators PUT cannot touch the assignments. The old flat
  `/bom/<root>/<child>` form and the "node with several parents → path
  parent" rule are gone (hard cut); the old subcommand tokens (`set rohs
  status=…`, `set qty=`, `set variants=`, `set tag=`) fail with a
  replacement hint (`_REMOVED_SUBS`/`_RENAMED_KEYS` in `cmd/set.py` —
  the hint fires only AFTER a failed target resolution, so a real object
  named like an old subcommand is not blocked).
- **`set` on an MPN row** (`/parts/<cat>/<ipn>/mparts/<mpn>`): edits the
  manufacturer part row itself (`description`/`url`/`mpn`/
  `manufacturerId` — or the name-only shorthand `manufacturerName`, both
  end in the same payload key, an explicit `manufacturerId` wins when
  both are given; field-oriented since 2026-12-31, the old `desc`/
  `company` subcommands are gone); the
  supplier rows are the collection below (`…/sparts`), not an attribute.
  The PUT always carries the (possibly unchanged) `mpn` number (server
  requires it); `set url=` (empty) clears the URL, a non-blank URL must
  use http(s) (client-side prefix check, exit 1; full validation server-
  side, exit 4). `manufacturerId=` resolves via `_find_company` from
  `contexts/shared.py` (name OR numeric id; the MPN set handler lives in
  `contexts/part.py`). The
  current object of the `mpn` kind is the row itself (`get` returns
  `resolved["mpn"]`, not the supplier list).
- **Location rewrite (rename fields):** `set revisionTag=` / `set ipn=` /
  `set categoryId=` (part) / `set name=` (product/variant/master-data
  entry) / `set mpn=` (MPN row) announce the new RAW path via
  `shared._announce_set_move` (peek-aware; hard cut 2026-12-31 — the name
  IS the segment, no sanitizing): OUTSIDE target mode
  `sess.location`/`sess.resolved` are rewritten (validated first via
  `Location.parse` + `model.resolve`, `_rewrite_location`) and the CLI
  announces `location now: …` (raw, unquoted); in TARGET mode
  (`set <target> …`, `sess.target_peek`) the session stays put and the
  derived path is only validated + reported (`new path: …`). A derivation
  that fails (a name that is not a usable path segment — `ModelError`
  from `path_segment`) warns instead (`the new path could not be derived`);
  the write itself already succeeded. **No back-stack push** (it is not a
  `cd`; single-shot has no stack).
- **Resolver choice:** lookups in write commands use the `NotFound`-based
  `Model.find_*` methods (unknown → exit 3 with candidates), never
  `session._resolve_doc_category` (which exits 1 and passes numeric
  strings through).
- **Category fields cannot be cleared via the API (verified 2026-12-28):**
  `PlmMgrParts::update` applies `categoryId ?? 1` (a missing/null value
  silently becomes category 1), and `PlmMgrDocuments::update` treats a
  missing/null/empty `categoryId` as "no change" (unknown values degrade to
  the default category via `resolveCategoryId`). The client therefore
  rejects empty `category=` values (exit 1) and always sends the explicitly
  resolved id — there is no "clear category" operation.
- **Create (round 4; reworked
  2026-12-29 R2 — strict mkdir semantics, verified live):** `create <target>
  [key=value …]` — the target path's LAST SEGMENT is the new object's name
  and its PARENT FOLDER decides the kind (`_derive_kind`, a pure table over
  `parent.kind` + `parent.masterdata_sub`): `parts`/`category` → `part`,
  `revs` → `revision`, `mparts` → `mpn`, `sparts` → `spn`, `products` →
  `product`, `product` → `variant`, `masterdata-sub`
  pcats/firms/ctypes/dcats/stats → `category`/`company`/`company-type`/
  `doc-category`/`status`. **No kind parameter of any form** (no kind
  token, no `-o`, no `-k` — the R1 `-o/--object` form was superseded the
  same day and the old forms fail naturally). `create` is NOT
  `path_first`: `cmd_create` joins the target onto the current location
  itself (`join_path`), so REPL and single-shot behave identically (the
  single-shot location is always `/`). Resolution order: bare `create` →
  context overview for the CURRENT location only (K2); the first argument
  must not contain `=` (usage error); the target must end with a name
  segment (`.`/`..`/self-resolution → exit 1); no derivation → exit 1 with
  a hint; keyword guards (exit 1, compared against the RAW name
  casefolded): revision tags `bom`/`docs`/`used-in`/`assigned`/
  `candidates`/`assignable`/`part` (2026-12-30: `assigned`/
  `candidates` guard the sub-path vocabulary; `bom` stays guarded as a
  historical name, `assignable` likewise — the folder was renamed to
  `candidates` the same day), MPN number `sparts`; a parent of
  kind `assigned`/`used-in`/`rev-part` gets the explicit out-of-scope
  hint (create + assign in one step is not supported — create under
  `.../revs`, then `assign`);
  **verbatim quoted names (R3 Change 4):** the leading positional tokens
  are joined into the target (a shell-quoted name with spaces is its own
  token — `create /parts/MAN "CLI Test Part"`), the last one is the name
  and is sent verbatim; the location rewrite uses `_target_segment`
  (RAW since the 2026-12-31 hard cut — the name IS the segment, blanks
  included; `/bom` composite segments are raw `<ipn> - <tag>` too);
  mandatory KVs the context cannot derive are checked
  BEFORE any network round (exit 1): `category=` for a part outside
  `/parts/<cat>`, `company=` for an MPN, `supplier=` for an SPN, `type=`
  for a company. The parent must exist (`model.resolve` → exit 3 on a
  miss). Contract defaults: enums create with `active=1` unless overridden
  (the server defaults to inactive); revision defaults `status=` to
  `In Progress` (id 1); `create part` reports the server-created `Rev. A`
  auto-revision in the success message (the location stays on the part, no
  rewrite to the auto-revision). `DELETE content/<view>/<id>` answers
  `null` (`PlmClient.delete`).
- **Delete (R3 target form,
  breaking hard cut 2026-12-30):** `delete <target> [--yes]` —
  the target is a **single-object path**, joined onto the current location
  (`join_path`, resolves `.`/`..`), parsed (`Location.parse`) and resolved
  (`model.resolve`) exactly like a create target; the object kind follows
  from the target location kind (`_delete_kind_for`: part, revision, mpn,
  spn, product, variant, document, category (`/parts/<cat>` AND
  `/masterdata/pcats/<name>`), doc-category (`…/docs/<doc-cat>` AND
  `/masterdata/dcats/<name>`), company/company-type/status via the
  `masterdata-entry` subfolder). Folder/collection targets → exit 1
  ("only single objects can be deleted"). A revision is deleted
  **globally in every tree** (plan 2026-12-30 §2.5): edge nodes
  (`<rev>/assigned/<seg>`, `<rev>/used-in/<seg>`) are kind `revision`,
  so `delete` on one deletes the whole revision — the confirm suffix
  warns and points at `remove` (the suffix keys off the TARGET
  resolution `tctx["edge"]`, not the current location). The
  `assigned`/`used-in` folders and the `<rev>/part` hard link are not
  deletable objects (folder reject / hard link). `delete` is NOT `path_first`
  anymore (like `create`); the old kind-token forms are gone. Bare
  `delete` → context overview (object you stand on + the target-shape
  table). Resolution order: bare → overview; >1 positional → usage error
  (quoting hint); `--yes` gate BEFORE the location resolution (exit 1);
  parse error → usage error; resolve miss → exit 3. The kind handlers
  (`_delete_*`) receive `(sess, loc, tctx)` and compute the cascade counts,
  the REPL prompt suffix and the fallback path from the TARGET context
  (`_current_refs_object` decides when the current location must be
  rewritten — kind-aware id comparison). The per-kind delete-info
  builders live in the context modules: product/variant via
  `contexts.for_kind`, the five master-data enum kinds via
  `contexts.module('masterdata').delete_info` (the enum kind follows
  from the TARGET location — a category object is deletable through
  `/parts/<cat>`, where that location kind lives in the workspaces
  context). `delete.py` imports `_announce_move`/`_rewrite_location`/
  `_MD_SUB_KIND` from `contexts/shared.py`.
- **Delete semantics (verified 2026-12-31, plugin plan
  `2026-12-31-plm-delete-cascade`):** server-side cascades (SQLite FK
  enforcement is OFF — `PRAGMA foreign_keys=0` — the PHP delete paths do
  the cleanup): part→revisions (each with its BOM links, documents and
  logo rows+files) + part→mpn/spn rows + part→substitutes, mpn→spn rows,
  document→stored file, product→variants (+ their link rows). A company
  delete is REJECTED server-side while manufacturer/supplier links
  reference it (exit 4 with the counts — the one deliberate non-cascade).
  Parts in a deleted category are still left behind (no category
  cascade). After a successful delete: cache
  invalidation + location rewrite — when the current location's object is
  gone (or hangs below it), fall back to a sensible parent (announced like
  every rewrite; `_current_refs_object` in `cmd/delete.py`).
- **`--yes` (delete, single-shot):** `delete` **requires** `--yes` in
  single-shot; the check runs before any network round (exit 1 with a hint
  otherwise). In the REPL the confirm question carries the cascade note;
  `--yes` skips the prompt there too.
- **Master-data entry set (R3 Change 3,
  breaking hard cut 2026-12-30):** `set` works AT the entry location
  (`/masterdata/<sub>/<name>` → kind `masterdata-entry`): `name=`/
  `description=`/`active=0|1`/`sortorder=<n>` on every enum (field-
  oriented since 2026-12-31 — the old `desc <text>` two-token form is
  gone); part
  categories also `composite=0|1`/`rohsRequired=0|1`/`reachRequired=0|1`
  (`_MD_ENTRY_FIELDS`, keyed by the resolved long sub — wrong flag on
  wrong enum → exit 1 with a hint; companies have no active/sortorder
  column → same). The old kind-token form (`set <kind> <name> …` at a
  `masterdata-sub` folder, `_MD_KINDS`/`_resolve_md_entry`) is gone. The
  enum PUTs are partial (the live `name` rides along — the category
  service reads `$inputData['name']` unguarded; the others are
  isset()-guarded); the COMPANY PUT is NOT partial
  (`PlmMgrCompanies::update` always writes name (required) /
  description / typeId — a missing key would CLEAR them — the full live
  payload is sent). `set name=` renames: collision check against the
  enum list (`match_name`, own id excluded → exit 3), then the
  peek-aware rename announcement `_announce_set_move` (outside target
  mode: location rewrite to the new RAW segment; in `set <target>` mode:
  only reported).

## 9. Location model

`Location.parse(path)` classifies the path into a `kind` (the single
source of truth for context checks): `root`, `parts`, `category`, `part`,
`mparts`, `mpn`, `sparts`, `spn`, `revs`, `revision`, `assigned`,
`used-in`, `candidates`, `rev-part`, `docs`, `docs-cat`, `document`, `bom-root`,
`products`, `product`, `variant`, `masterdata`, `masterdata-sub`,
`masterdata-entry`. The old kinds `rev-bom` and `bom` are GONE (hard cut
2026-12-30, plan `2026-12-30-plm-cli-unified-revision-contexts` §2).

- **One revision object everywhere** (§2.4): a revision is the same
  object in the parts tree (`/parts/<cat>/<ipn>/revs/<tag>`), under
  `/bom/<seg>` (unfiltered) and under a product tree
  (`/products/<name>/<variant>/<seg>`, variant-filtered) — all three are
  kind `revision`. Below EVERY revision node the same sub-path vocabulary
  applies (`REV_SUBPATHS`, §2.1): `assigned` (BOM children folder),
  `candidates` (candidate-revisions folder, `content/bom?parentId=`,
  a LEAF — children raise a ModelError; added 2026-12-30 by plan
  `2026-12-30-plm-cli-ls-targets`), `used-in` (parent BOMs folder),
  `docs`, `part` (hard link to
  `/parts/<cat>/<ipn>`).
- **Edge steps** (§2.5): `<seg>/assigned/<seg>` and
  `<seg>/used-in/<seg>` nest arbitrarily; the chain lands in
  `loc.edge_steps` as `(direction, composite segment)` pairs and
  `root_seg` holds the segment directly below the tree root.
  `Model._walk_edges` resolves each step (assigned → `find_bom_node`
  over the unique parent->child link, variant-filtered; used-in →
  `used_in` + `find_used_in_parent` over the reverse link) and puts the
  LAST step's link into `resolved["edge"]` (parent_id, child_id,
  quantity, designators, variantIDs). Edge nodes are kind `revision`
  with non-empty `edge_steps`; the variant filter is a property of the
  tree root and passes through every step.
- **`rev-part`** (`<rev>/part`) is a hard link to a PART — kind
  `rev-part`, in `model.REV_KINDS` but NOT in `Location.in_revision`;
  `cd` normalizes it to `/parts/<cat>/<ipn>` (`cmd/cd.py::_go`).
- Hard cut (2026-12-30, §2.7): the flat `/bom/<seg>/<seg>` chains, the
  `<tag>/bom` hard link and the kinds `bom`/`rev-bom` raise a
  ModelError/UsageError pointing at the new form.
- Revisions live under the part's `revs/` folder:
  `/parts/<cat>/<ipn>/revs/<tag>` (since 2026-12-29; the part is a pure
  container like `/products`, the revision context is unambiguous).
- A single supplier row is addressable since R3 Change 2 (2026-12-30):
  `/parts/<cat>/<ipn>/mparts/<mpn>/sparts/<spn>` → kind `spn` (field
  `spn`, resolved via `Model.find_spn` — `match_name` + id fallback,
  mirrors `find_mpn`). It exists so `delete` can target one supplier row;
  `get`/`list` render the row.
- `/masterdata/<sub>/<name>` is a `masterdata-entry` — one enum row
  (since 2026-12-30, R3 plan `2026-12-29-plm-cli-delete-set-quoting`
  Change 1; the field `entry` carries the raw segment). `model.resolve`
  fills `masterdata_sub` + `md_entry` (via `Model.find_md_entry`) for
  it; unknown subs stay a hard ModelError, entries have no children.
  `get` renders the entry row (key-value table; `EDITABLE_FIELDS`
  `masterdata-entry`), `set` works at it since Change 3 of the same plan
  (`name=`/`desc`/`active=`/`sortorder=`, categories also
  `composite=`/`rohsRequired=`/`reachRequired=` — see §8).
- `in_revision` = `kind ∈ {revision, assigned, candidates, used-in, docs,
  docs-cat, document}` (a revision is the current object somewhere below —
  edge nodes included; `rev-part` is a hard link to a PART, not a revision
  context; `revs` is the folder, not the revision — it resolves `part`
  only). `in_bom` is GONE (the `bom` kind does not exist anymore).
- **Path segments are RAW (hard cut 2026-12-31, plan
  `2026-12-31-plm-cli-raw-segments`):** `location.path_segment(value)`
  validates only the structural rules (non-empty, not whitespace-only,
  not `.`/`..`, no `/`) — it never rewrites the value. Spaces inside a
  segment are legal; the input forms are shell quoting
  (`"Rev. A"`) or backslash escaping (`Rev.\ A`), both delivered
  ready-tokenized by shlex (REPL) or the invoking shell (single-shot).
  `/` stays the only forbidden character — names carrying it remain
  addressable through the numeric-ID fallback. Invalid segments raise a
  clear error instead of a silent rewrite. Display: `ls`-style listings
  render blank-carrying entries double-quoted (`"Rev. A"`,
  `quote_segment()` — shlex-compatible, directly reusable as input);
  `pwd`/prompt/rewrite announcements stay RAW and unquoted (deliberate:
  a `pwd` line with blanks is not re-typeable as-is — documented).
  Composite BOM-node segments (tree root + every edge step) are
  `<ipn> - <tag>` with RAW parts (`composite_segment`, separator
  `" - "` unchanged).
- **Name matching (hard cut 2026-12-31):** `model.match_name(segment,
  display)` is the single matching convention — a segment addresses a
  display name when it equals it **casefolded, RAW only**. The old
  sanitized-alias form is GONE (`Rev.-A` no longer addresses `Rev. A` —
  it exits 3); error messages reference the raw form. Applied in every
  `Model.find_*` name resolver (category, part, revision, product,
  variant, doc category, document, MPN, md entry) and in the local
  `_find_company`/`_find_company_type` copies (create.py) and
  `_find_company`/`_find_status` in `contexts/shared.py` (the `set name=`
  collision check on master-data entries uses it too). Composite BOM-node
  matching is computed-vs-computed on the raw composite (`find_bom_node`/
  `find_bom_root_node`). Tab-completion offers RAW segments
  (`_segment_ref`: raw name when typeable, numeric ID otherwise) and
  inserts them backslash-escaped.
- `model.resolve(location)` returns the context dict `sess.resolved`
  (keys per kind, e.g. `part`, `revision`, `edge`, `document`, …;
  `bom_node` is GONE — a revision node is `revision`, its link context
  is `edge`); `model.revision_context(ctx)` /
  `model.current_revision_id(ctx)` give the revision object/id from any
  revision-ish context (`revision_context`: revision/assigned/candidates/
  used-in/rev-part; `current_revision_id` adds the folders below and
  documents).

## 10. Verification

There is no test suite; verify every change with:

1. Import-cycle check:
   `python3 -c "import plmcli.cli, plmcli.shell, plmcli.session, plmcli.cmd.command, plmcli.cmd.errors"`
2. Offline smoke (no network needed): `plm --help`, `plm help`,
   `plm help <cmd>`.
3. Live read-only smoke against the test wiki: `plm config`, `plm list`,
   `plm get …`.
4. Write commands: run in the REPL (confirm `y`) **and** single-shot,
   verify the effect read-only right after, then **revert** it (full
   Seq-4 test plan in the write-commands plan file).

Test environment (recreated on demand; the password is never written into
any file or the repo):

```
# config (write once)
mkdir -p /tmp/opencode/plmcli-test
echo '{"url": "http://wiki", "user": "syntheadSuper"}' > /tmp/opencode/plmcli-test/config.json

# run (password = line 2 of the credential file)
cd tools/plm-cli
PLM_CLI_CONFIG=/tmp/opencode/plmcli-test/config.json \
PLM_CLI_PASSWORD="$(sed -n '2p' ~/.config/dokuwiki/plm/credentials)" \
python3 plm …
```

## 11. Git & change discipline

- Commits for plm-cli changes touch `tools/plm-cli/` only; other dirty
  files in the wiki repo stay uncommitted (they are someone else's
  context).
- No push without an explicit request; commit and push are separate
  actions.
- Commit messages: what + why, imperative subject with a `plm-cli: …`
  prefix, one logical change per commit.
- No new dependencies, no new frameworks; standard library only
  (Python >= 3.9).
- `README.md` = user documentation (usage, command reference) — update
  it when the command surface changes; this file = the architecture
  reference.

## 12. Pitfalls & incidents (dated)

A dated index of the gotchas that cost real debugging time — each entry
points at the section that owns the detail; nothing is re-explained here.

- **2026-12-31 — readline garbles the prompt after history recall.**
  Unmarked ANSI SGR sequences in the REPL prompt made readline measure
  the wrong visible width. Fix: `display.readline_wrap` wraps every SGR
  sequence in `\001`/`\002` — **only** for the readline prompt, never for
  ordinary output. (see §4, `shell.py`/`display.py`)
- **2026-12-31 — path segments are RAW (hard cut).** The name IS the
  segment (blanks included); `location.path_segment` validates but never
  rewrites; tab completion parses the word run escape-aware itself
  (`\ ` escapes and quoted spans are not word boundaries). Never
  reintroduce percent/space encoding in segments. (see §9)
- **2026-12-31 — field-oriented `set` (hard cut).** The old `desc <text>`
  two-token form is gone; `set` works AT the entry location and field
  parsing lives in `cmd/set.py`; `set <target>` is a peek flag
  (`Session.target_peek`), not a move. (see §8)
- **2026-12-31 — plugin-side variant bug found by the CLI smoke.**
  Creating a variant WITHOUT `root=` inserted the row but the response
  transform crashed (`Variant::fetchRevision` → `Revision::byPK(null)`,
  no null guard). Fixed plugin-side (null guard, plan
  `2026-12-31-plm-delete-cascade`). Lesson: live smokes catch server
  bugs the golden-output diff cannot. (see §5.1, §10)
- **2026-12-30 — flag specs carry NO leading dashes.** `("qty", True,
  None)` is `--qty`; a `"--qty"` spec silently becomes an "unknown
  flag" because `parse_flags` strips `--` before the lookup. Found by
  the live round-3 test. Single-letter short aliases carry no dash
  either (`"l"` for `-l`). (see §6)
- **2026-12-30 — hard cuts on the path grammar.** The flat
  `/bom/<seg>/<seg>` chains and the old delete/set shapes were removed
  without aliases (plan 2026-12-30 §2.7); edge nodes are addressable
  globally in every tree. (see §9)
- **Standing — the circular-import law.** `session.py` ends with
  `from .cmd import COMMANDS`, so every name `cmd/`/`contexts/` modules
  import from `..session` must be defined **above** that line;
  `cmd/command.py` and `cmd/errors.py` stay self-contained. Read §5
  before touching ANY import.
