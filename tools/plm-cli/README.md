# plm-cli

A console client for the [PLM DokuWiki plugin](../../README.md). It exposes
the PLM data (parts, revisions, products, variants, BOMs, documents,
compliance) as a navigable, filesystem-like structure and adds a small set of
restricted write operations.

- **Python ≥ 3.9, standard library only** — no pip, no venv, no third-party
  packages.
- Two modes:
  - `plm` — interactive shell with a persistent location (`cd`, `list`, …)
  - `plm <command> [path] [flags]` — single-shot (same command logic, no
    state) for testing and scripting
- Read-only navigation plus a small set of confirmed write operations:
  creating objects (`create`), deleting objects (`delete`), attribute edits
  (`set`), document uploads (`upload`), BOM structure edits
  (`assign`/`remove`), and `install`/`uninstall` of the tool itself.

## Running it

From this directory (`tools/plm-cli/`), any of:

```bash
./plm                       # direct (needs the executable bit; see note)
python3 -m plmcli           # from this directory
python3 plm                 # interpreter invocation (no executable bit needed)
```

Or install a small executable shim that points back at this source tree:

```bash
./plm install                     # default: ~/.local/bin/plm
./plm install --target ~/bin      # another directory
./plm remove                      # removes ~/.local/bin/plm
```

The installed shim is a few lines of generated Python; it pins the source
tree location on `sys.path`, so moving the tree invalidates it (re-run
`install`).

> Note: on filesystems without permission bits (e.g. exFAT mounts) the
> executable bit cannot be set; use `python3 plm` or the installed shim
> (created on a local filesystem) in that case.

## Configuration

The client needs the wiki base URL and (for authenticated access) a user
with the `plm_reader` or `plm_author` DokuWiki group. Precedence, highest
first:

1. CLI flags: `--config FILE`, `--url URL`, `--user USER`, `--password PASS`
2. Environment: `PLM_CLI_CONFIG`, `PLM_CLI_URL`, `PLM_CLI_USER`,
   `PLM_CLI_PASSWORD`
3. Config file: `$PLM_CLI_CONFIG` or `~/.config/plm-cli/config.json`

Config file format:

```json
{
  "url": "https://wiki.example.org",
  "user": "alice"
}
```

The URL is the wiki base (the client appends `/doku.php?plm=/api/v1` itself).
**The password is never read from a config file** (a `password` key in the
file is rejected) and never persisted; use `--password` or `PLM_CLI_PASSWORD`,
or let the client prompt for it (interactive terminals only).

Authentication is HTTP Basic, which also makes the client exempt from the
plugin's CSRF protection server-side — no token handling is needed.

Global flags:

| Flag | Meaning |
|---|---|
| `--url URL` | wiki base URL |
| `--user USER` | user name |
| `--password PASS` | password (**visible in the process list** — prefer `PLM_CLI_PASSWORD`) |
| `--json` | raw JSON output instead of formatted text |
| `--no-color` | disable ANSI colors (auto-disabled when stdout is not a TTY) |
| `--insecure` | skip TLS certificate verification (local self-signed wikis) |

## Colors

Every object kind gets one color, the same everywhere: the REPL prompt
path, `pwd` and every listing (`ls` plain, `ls -l`, `ls *`). All
structure/virtual folders render dim gray, so only the objects jump out.
Colors are truecolor ANSI, disabled with `--no-color`, in `--json` mode
and whenever stdout is not a TTY (completion candidates are always plain).

Default palette:

| Group | Object | Default |
|---|---|---|
| `category` | part category | violet `#AE8CFF` |
| `part` | part (IPN) | blue `#579DFF` |
| `revision` | part revision | green `#66BB6A` |
| `product` | product | magenta `#BA68C8` |
| `variant` | product variant | teal `#26A69A` |
| `mpn` | manufacturer part number | yellow `#FDD835` |
| `spn` | supplier part number | yellow, dim |
| `document` | revision document | light gray `#E0E0E0` |
| `md` | master-data entry (firms, ctypes, dcats, stats) | tan `#C89F6F` |
| `folder` | every folder / virtual directory | gray, dim |

The optional `colors` block in the config file overrides single groups —
everything not listed keeps its default:

```json
{
  "url": "https://wiki.example.org",
  "user": "alice",
  "colors": {
    "revision": "#FF5555",
    "mpn": {"color": "yellow", "dim": true},
    "product": null
  }
}
```

Each value is one of:

- `"#RRGGBB"` — a hex color (truecolor), or
- one of the named colors `blue`, `orange`, `green`, `red`, `gray`,
  `violet`, `magenta`, `teal`, `yellow`, `tan`, `white`, or
- `{"color": …, "dim": true|false}` — a color plus the dim attribute, or
- `null` — render plain (no color).

A missing or empty `colors` block (or a missing config file) silently
uses the defaults. A single invalid value (bad hex, unknown name, a
`colors` key that is not a group name above) prints a warning on stderr
and keeps the default for that group — it never crashes the client. A
`colors` block that is not a JSON object at all is a config error.

## The location model

The PLM data is mapped onto a path namespace. Absolute paths start at `/`;
relative paths (and `..`) resolve against the current location in the
interactive shell.

```
/                                       # root: the four workspaces
/parts                                  # part categories
/parts/<category>                       # the category's parts
/parts/<category>/<ipn>                 # one part (children: mparts/, revs/)
/parts/<category>/<ipn>/mparts/<mpn>    # one manufacturer part row (+ /sparts)
/parts/<category>/<ipn>/revs/<tag>      # one revision (attributes, compliance,
                                        #   documents, logo) — the revision is
                                        #   the SAME object in every tree:
<rev>/assigned                          #   its BOM children (folder)
<rev>/assigned/<seg>                    #   one child — you stand on the
                                        #   BOM edge (qty/designators/variants)
<rev>/candidates                        #   the revisions you could assign
                                        #   here (folder; ancestors + self
                                        #   excluded server-side)
<rev>/used-in                           #   the BOMs that use it (folder)
<rev>/used-in/<seg>                     #   one parent — edge context again
<rev>/docs                              #   its documents
<rev>/part                              #   hard link to the part itself
/bom                                    # discovery: every revision with a BOM
/bom/<seg>                              # a standalone BOM tree (always
                                        #   unfiltered), drilled down with
                                        #   the same <seg>/assigned/<seg>...
                                        #   steps
/products                               # all products
/products/<name>/<variant>              # a variant (root-revision entry)
/products/<name>/<variant>/<seg>...     # the variant-filtered BOM tree
                                        #   (same <seg>/assigned/<seg>... steps)
/masterdata/<sub>                       # pcats, firms, ctypes, dcats, stats
/masterdata/<sub>/<name>                # one master-data entry (enum row)
```

`<rev>` is any revision path (the three forms above are interchangeable —
`cd /bom/<seg>` and `cd /parts/<cat>/<ipn>/revs/<tag>` land on the same
revision); `<seg>` is the one composite BOM-node segment `<IPN> - <tag>`,
built from the RAW names (`ASY-MC1210F - Rev. A`). Revisions are addressed
by their RAW **tag** (`Rev. A`); the numeric revision ID is a fallback.
Documents are addressed by file name (numeric doc ID fallback), MPN rows by
MPN number.

**Names are raw — a path segment may contain spaces** (hard cut
2026-12-31; `/` is the only forbidden character, names carrying it stay
addressable by numeric ID). Type a blank-carrying segment shell-style, in
either form: double-quoted (`revs/"Rev. A"`) or backslash-escaped
(`revs/Rev.\ A`) — both arrive as one token (the REPL tokenizes
shlex-style, single-shot gets the shell's argv). Unquoted, unescaped
blanks split the path into several tokens — the first fragment is
resolved on its own and typically fails with exit 3, whose candidate
list shows the raw name (`known: Rev. A (id 30)`). `ls` shows
blank-carrying entries double-quoted (`"Rev. A"`) —
that form is directly reusable as input. `pwd` and the prompt stay RAW
and unquoted (`/parts/MAN/My Part/revs/Rev. A`); with a blank in a
segment a `pwd` line is therefore not re-typeable as-is — use the
quoted `ls` form or quote the path yourself. Tab completion inserts the
backslash-escaped form (`revs/Rev.\ A`).

Every revision looks and behaves the same in all three trees: the
sub-folders `assigned`/`candidates`/`used-in`/`docs` and the `part`
hard link exist below EVERY revision, in the parts tree, the `/bom`
tree and the product tree alike. The variant filter is a property of
the tree root — the same `assigned` step is unfiltered under `/bom`,
variant-filtered under a product tree.

The sub-folders are also `list`/`get` **targets** without moving
(Linux `ls` peek semantics), and `list *` shows one level of every
sub-directory of the current location:

```
plm:/parts/ASY/ASY-MC1210F/revs/Rev. A$ ls assigned     # the BOM children
plm:/parts/ASY/ASY-MC1210F/revs/Rev. A$ ls candidates   # the candidates
plm:/parts/ASY/ASY-MC1210F/revs/Rev. A$ ls part         # the part's contents
plm:/parts/ASY/ASY-MC1210F/revs/Rev. A$ ls *            # one level per sub-dir
plm:/parts/ASY/ASY-MC1210F/revs/Rev. A$ get assigned    # data of the target
```

`pwd` never changes from a peek. In single-shot mode the star must be
quoted (`plm list '*'`), or the shell expands it; `list **` (the old
recursive mode) is gone — use `list *`.

`cd` only changes the location when the target exists; a dead path is an
error listing candidates. `cd bom` jumps from a revision (or variant) into
its BOM; `cd part` jumps from a revision back to its part's workspace path
(`cd <rev>/part` does the same via the hard link — it is normalized to
`/parts/<cat>/<ipn>`). `cd -` / `back` returns to the previous location
(stack, like bash). The prompt abbreviates long paths to the last three
segments; `pwd` always shows the full canonical path.

## Commands

| Command | What it does |
|---|---|
| `list` (`ls`, `dir`) | list the cd-able targets at the current location (one name per line); `list -l`/`--long` adds the detail table (first column = the cd-able name, no full paths); `list <target>` peeks into a target location without moving (`list assigned`, `list candidates`, `list part`, `list used-in`, `list docs`, absolute paths); `list *` lists one level per sub-directory (replaces the old `list **`) |
| `cd <path>` / `cd -` / `cd bom` / `cd part` | change location (`-` and bare `back` return) |
| `back` | return to the previously visited location |
| `pwd` | print the full canonical path |
| `get [field ...]` (`attrs`) | the current location's object (human-readable per field, full JSON with `--json`); field names select fields; a single non-field argument is a target (`get assigned`, `get part` — same peek as `list <target>`, fields win over targets); in the key-value table *italic* fields are inherited/read-only, normal fields are the ones `set` can change |
| `tree [--depth N]` | recursive BOM tree below the current revision (any tree; the product tree applies the variant filter) |
| `search <text>` | substring search over part IPNs/descriptions + product names |
| `create <target> [key=value …]` | create an object mkdir-style: the target's last segment is the name, the parent folder decides the kind (write) |
| `delete <target> [--yes]` | delete the single object at a target path, resolved like a `create` target (write) |
| `set [target] KEY=VALUE [...]` | change attributes of the current part/revision/document/product/variant/BOM edge/MPN row/master-data entry — the field names are the ones `get` reads; `set <target> KEY=VALUE …` peeks at a target like `get <target>` does (write) |
| `upload [category=<name\|id>] <src>...` | import local files or http(s) URLs as documents of the current revision (write) |
| `assign <node> [--qty N] [--des D1,D2,...] [--variants NAME,...]` | upsert a BOM child of the current revision (write) |
| `remove <node>` | remove a BOM child from the current revision (write) |
| `refresh` | clear the session caches (REPL only) |
| `config` | show the effective configuration (password masked) |
| `install [--target DIR]` | install the `plm` entry script (local only, no auth) |
| `uninstall [--target DIR]` | remove the installed `plm` entry script (local only, no auth) |
| `help [command]` / `?` | help for all commands, or details for one (`<command> --help`/`-h` is the same, in the REPL and single-shot) |
| `exit` / `quit` | leave the interactive shell (REPL only) |

### Write commands

`create <target> [key=value …]` creates an object — **mkdir-style**: the
target path's **last segment** is the new object's name and its **parent
folder** decides the kind. There is no kind parameter of any form; the old
forms (`create part X`, `create -o part X`, `create revision tag=X`) no
longer work (breaking change 2026-12-29). The parent folder must exist (a
missing parent exits 3 like every lookup); a relative target resolves
against the current location, a single-shot run starts at `/` (absolute
targets work everywhere). Bare `create` shows the syntax for the current
location.

| Parent folder | Kind | Last segment | Required |
|---|---|---|---|
| `/parts`, `/parts/<cat>` | `part` | IPN | `category=` (outside `/parts/<cat>`) |
| `…/<ipn>/revs` | `revision` | tag | – (part auto) |
| `…/<ipn>/mparts` | `mpn` | MPN number | `company=<name\|id>` |
| `…/mparts/<mpn>/sparts` | `spn` | SPN number | `supplier=<name\|id>` |
| `/products` | `product` | name | – |
| `/products/<name>` | `variant` | name | – (product auto) |
| `/masterdata/pcats` | `category` | name | – |
| `/masterdata/firms` | `company` | name | `type=<name\|id>` |
| `/masterdata/ctypes` | `company-type` | name | – |
| `/masterdata/dcats` | `doc-category` | name | – |
| `/masterdata/stats` | `status` | name | – |

Optional attributes per kind (from `plm help create`): `desc=`, `active=0|1`
(enums), `composite=0|1` (category), `url=` (MPN/SPN), `root=<segment|<ipn>/<tag>>`
(variant), `status=<name|id>` (revision, default `In Progress`).

```text
plm:/parts/MAN$ create CLI-PART desc='10k 1%'
plm:/parts/MAN$ create "CLI Test Part" desc='10k 1%'   (quoted → verbatim)
plm:…/CLI-PART/revs$ create "Rev. B" status=In Progress
plm:…/CLI-PART/mparts$ create ABC-123 company=Murata Electronics
plm:/products/MC1210F$ create variant-a root=ELP-R10k-0805-0.125W/'Rev. A'
plm$ create /masterdata/pcats/RES desc='resistors'    (absolute, anywhere)
```

A name is one path segment, taken **verbatim** (raw since 2026-12-31 —
no sanitizing): `create /parts/MAN "CLI Test Part"` stores the IPN
exactly as typed (spaces included), `create "Rev. B"` in a `revs/`
folder stores the tag `Rev. B` — the quoted name may also be the whole
path (`create "/parts/MAN/CLI Test Part"`), and leading tokens are
joined into the target. Backslash escaping works the same way
(`create Rev.\ B` … as one REPL token). Created objects stay
addressable by that raw name (`get "/parts/MAN/CLI Test Part"` or
`get /parts/MAN/CLI\ Test\ Part`). Reserved names are rejected
(exit 1): revision tags
`bom`/`docs`/`used-in`/`assigned`/`part` and an MPN number `sparts` (they
would collide with sub-paths). Locations without an implied kind (`/`,
`/bom…`, a part or revision itself, `…/mparts/<mpn>`, an `assigned` or
`used-in` folder, …) reject a create with exit 1 and a hint pointing at
the derivation table — below an `assigned` folder the hint explains that
creating AND assigning a revision in one step is not supported (create it
under `…/revs` first, then `assign` it from the parent).

Created enums are active by default (`active=1`). A created part gets its
server-created initial revision `Rev. A` reported in the success message
(the location stays on the part). After a successful create the location is
rewritten to the new object's path where it has one (`location now: …`).

`delete <target>` deletes the single object at a target path — resolved
exactly like a `create` target (relative to the current location; a
single-shot run starts at `/`). The object kind follows from the path:
`/parts/<cat>` **is** the category, `/parts/<cat>/<ipn>` the part,
`…/revs/<tag>` the revision, `…/mparts/<mpn>` the MPN row,
`…/sparts/<spn>` a supplier row, `/products/<name>` the product,
`/products/<name>/<variant>` the variant, `/masterdata/<sub>/<name>` the
master-data entry, `…/docs/<doc-cat>/<doc>` a document. Folder and
collection targets are rejected (exit 1, "only single objects can be
deleted"). The old kind-token forms (`delete part <ipn>`,
`delete [path] <kind> <segment>`) no longer work (breaking change
2026-12-30). Names with spaces are shell-quoted:
`delete "/parts/MAN/CLI Test Part"`. Bare `delete` shows what is
deletable from the current location.

A revision is deleted **globally in every tree** — it belongs to the part,
not to a BOM edge. `delete` on an edge node (`<rev>/assigned/<seg>` or
`<rev>/used-in/<seg>`) removes the whole revision (the confirmation warns;
`remove <node>` from the parent detaches the link instead). The
`assigned`/`used-in` folders and the `<rev>/part` hard link are not
deletable objects.

Deleting a **part** also deletes all its revisions (with their BOM links,
documents and logo), its MPN/supplier rows and substitute links; deleting
an **MPN** also deletes its supplier rows; deleting a **document** removes
the stored file; deleting a **product** also deletes its variants. A
**company** delete is rejected while manufacturer/supplier links reference
it (remove those rows first). Parts in a deleted category are still left
behind (the CLI warns where the count is known). In the interactive shell a
confirmation is asked (`Proceed? [y/N]`, cascade note included);
single-shot requires `--yes` (checked before any request — a `delete`
without `--yes` exits 1 with a hint). Deleting the object of the current
location (or one below it) moves you to a parent (`location now: …`).

`set` is **field-oriented**: `set field=value …` changes attributes of
what you are standing on, and the field names are exactly the ones `get`
reads. Several fields ride in one call; a value carrying spaces needs
shell quoting (`set description="10k resistor 1%"`). `set <target>
field=value …` works from anywhere — the target is resolved like a
`get <target>` target (PEEK: the session stays put), so a rename there
only reports `new path: …` instead of moving. The old subcommand forms
(`set rohs status=…`, `set tag=`, `set desc <text>`, `set qty=`,
`set variants=`, `set category=`, `set company=`) are gone (breaking
change 2026-12-31).

| Context | Fields |
|---|---|
| part (`/parts/<cat>/<ipn>`) | `set description=<text>` · `set ipn=<new>` · `set categoryId=<name\|id>` |
| revision (ANY tree: `…/revs/<tag>`, `/bom/<seg>`, `/products/<name>/<variant>/<seg>`) | `set revisionTag=<tag>` · `set status=<name\|id>` · `set rohsStatus=<s>` · `set rohsComment=<c>` · `set reachStatus=<s>` · `set reachComment=<c>` · `set logo=<file>` (standalone upload — cannot be combined with other fields) |
| document (`…/docs/<cat>/<doc>`) | `set categoryId=<name\|id>` · `set fileName=<name>` |
| product (`/products/<name>`) | `set description=<text>` · `set name=<new>` |
| variant (`/products/<prod>/<var>`) | `set description=<text>` · `set name=<new>` |
| BOM edge (`<parent>/assigned/<child>` or `<child>/used-in/<parent>`) | the revision fields **plus** `set quantity=<n>` · `set designators=<D1,D2,...>` · `set variantIDs=<NAME,...>` (the attributes of the unique link you stand on) |
| MPN row (`…/mparts/<mpn>`) | `set description=<text>` · `set url=<url>` · `set mpn=<new>` · `set manufacturerId=<name\|id>` (or the name-only shorthand `set manufacturerName=<name>`) |
| master-data entry (`/masterdata/<sub>/<name>`) | `set description=<text>` · `set name=<new>` · `active=0\|1` · `sortorder=<n>` (part categories also: `composite=0\|1` · `rohsRequired=0\|1` · `reachRequired=0\|1`; companies: `name`/`description` only) |

Master-data entries are set AT the entry (`cd /masterdata/pcats/ELP`,
then `set active=0` — the old kind-token form `set category ELP active=0`
is gone). `set name=<new>` renames the entry (a duplicate is rejected,
exit 3) and moves you to the new path. This is the reactivation path for
inactive enum entries (e.g. a category set to `active=0` in the web UI and
back to `1` here) — and the only path to rename one.

Compliance status values: `unknown`, `auto_conform`, `reviewed_conform`,
`non_conform` — settable via `rohsStatus=`/`reachStatus=`. The comments
are settable fields themselves (`set rohsComment=<c>` /
`set reachComment=<c>`; an empty value clears the comment).
`reviewed_conform`/`non_conform` require a comment — the server rejects
them without one (exit 4 with its message). Categories cannot be cleared
via the API; empty category values are rejected client-side (exit 1).

`upload` takes local files and http(s) URLs, one request per file; the
optional `category=` key takes a document-category name or id, without it
the server default applies.

`assign <node>` / `remove <node>` take a BOM child identified by the
composite segment `<IPN> - <Tag>` or its numeric revision id. `assign`
resolves `<node>` against `list candidates` (ancestors and the node itself
are excluded server-side — cycle guard, exit 3 on a miss); `--qty` defaults
to 1, `--des` replaces the designator list and `--variants` replaces the
variant assignments (omit both to keep the current ones).

Standing *on* a BOM edge (`<parent>/assigned/<child>` or
`<child>/used-in/<parent>` — the edge context is the unique link you
stand on) you can change the link attributes with `set` on top of the
revision fields: `set quantity=<n>` (must be >= 1 — `quantity=0` would
delete the row, use `remove` for that), `set designators=<D1,D2,...>` (an
empty value clears the column) and `set variantIDs=<NAME,...>` (replaces
the node's variant assignments, at least one name). An edge node with
both field families does two PUTs (one per endpoint), each with its own
confirmation in the interactive shell. The old flat
`/bom/<root>/<child>` form is gone (breaking change 2026-12-30) — drill
down with `<seg>/assigned/<seg>` steps instead.

Standing *on* an MPN row (`/parts/<cat>/<ipn>/mparts/<mpn>`) you can
change the row itself with `set`: `set description=<text>`, `set
url=<url>` (a non-empty URL must use http(s); `set url=` with an empty
value clears the URL), `set mpn=<new>` and `set manufacturerId=<name|id>`
(or `set manufacturerName=<name>` — the manufacturer). The MPN number is
sent with every update (the server requires it); MPN numbers are globally
unique and a part may only carry one row per manufacturer — a duplicate is
rejected by the server (exit 4 with its message). The supplier rows of the
MPN are a collection below it (`…/sparts`), not an attribute of the row.

`set revisionTag=`, `set ipn=`, `set categoryId=` (on a part),
`set name=` (product/variant/master-data entry) and `set mpn=` (MPN row)
move you to the new path (`location now: …`); in target mode
(`set <target> …`) the session stays put and the new path is only reported
(`new path: …`). The caches are cleared after every write.

In the interactive shell, write commands (`create`, `delete`, `set`,
`upload`, `assign`, `remove`) are confirmed before the request is sent
(`Proceed? [y/N]`); single-shot mode runs them directly, except `delete`,
which requires `--yes` in single-shot (see above).

Run `plm help <command>` for usage, flags, details and an example of one
command — it is generated from the command registry, so it never drifts from
the implementation.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | usage error (unknown command, bad arguments, context mismatch, local file failure) |
| 2 | authentication failed (HTTP 401) |
| 3 | not found (HTTP 404 / unknown IPN, product, variant, revision tag) |
| 4 | other API error (HTTP 403, 400, 500, …, transport errors) |

## Session details

- List data (all parts, products, variants, …) is fetched once per session
  and cached; `refresh` (REPL), a successful write command, or starting a
  new single-shot invocation clears it.
- History of the interactive shell is stored under
  `$XDG_CACHE_HOME/plm-cli/history` (or `~/.cache/plm-cli/history`).
- With `--json`, every command's output is the raw JSON payload (machine
  readable), e.g.
  `python3 plm get --json "/parts/ELP/R10k-0805/revs/Rev. A" | jq .`
  (blank-carrying segments shell-quoted — see "Path grammar" above).
