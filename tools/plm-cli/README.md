# plm-cli

A console client for the [PLM DokuWiki plugin](../../README.md). It exposes
the PLM data (parts, revisions, products, variants, BOMs, documents,
compliance) as a navigable, filesystem-like structure and adds a small set of
restricted write operations.

- **Python ≥ 3.9, standard library only** — no pip, no venv, no third-party
  packages.
- Two modes:
  - `plm` — interactive shell with a persistent location (`cd`, `ls`, …)
  - `plm <command> [path] [flags]` — single-shot (same command logic, no
    state) for testing and scripting
- Read-only operations plus: document import into a revision, RoHS/REACH
  compliance status changes, and `install`/`remove` of the tool itself.
  Everything else (creating parts, BOM editing, …) is intentionally not part
  of this round.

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

## The location model

The PLM data is mapped onto a path namespace. Absolute paths start at `/`;
relative paths (and `..`) resolve against the current location in the
interactive shell.

```
/                                  # root: folders + entry points
/parts                             # all parts (IPN, description, revision tags)
/parts/IPN-A1                      # one part (details + its revisions)
/parts/IPN-A1/7                    # one part revision (attributes, compliance,
                                   #   MPN/SPN, documents, logo)
/products                          # all products
/products/EXAMPLE-PRODUCT          # one product (its variants)
/products/EXAMPLE-PRODUCT/V1       # one variant
/products/EXAMPLE-PRODUCT/bom      # the BOM of the product's single variant
                                   #   (error with the variant list when there
                                   #   is more than one variant)
/products/EXAMPLE-PRODUCT/V1/bom   # the BOM of one variant (root node)
/products/EXAMPLE-PRODUCT/V1/bom/IPN-B2/12
                                   # a BOM node (one level of children,
                                   #   quantity, compliance aggregate)
/categories, /companies, ...       # master data folders
```

Revisions are addressed by their **numeric revision ID** (the `ID` column
of the part-detail and BOM tables) — revision tags usually contain `/`
and spaces and are not valid path segments. A tag that contains neither
is accepted as a fallback.

`cd` only changes the location when the target exists; a dead path is an
error. `cd -` / `back` returns to the previous location (stack, like bash).
The prompt abbreviates long paths to the last three segments; `pwd` always
shows the full path.

## Commands

| Command | What it does |
|---|---|
| `ls` | list the contents of the current location (table) |
| `cd <path>` / `cd -` | change location (REPL only) |
| `back` | return to the previously visited location (REPL only) |
| `pwd` | print the full current path |
| `get [field ...]` | full JSON of the current location, or selected fields |
| `tree [--depth N]` | recursive BOM tree (BOM context) |
| `search <text>` | substring search over part IPNs/descriptions + product names |
| `compliance` | RoHS/REACH status + comments of the current revision |
| `compliance set <rohs\|reach> [<status>] [--comment TEXT]` | change status/comment (write) |
| `doc import <src>... [--category NAME\|ID]` | import local files or http(s) URLs as documents of the current revision (write) |
| `refresh` | clear the session caches (REPL only) |
| `config` | show the effective configuration (password masked) |
| `install [--target DIR]` | install the `plm` entry script (local only, no auth) |
| `remove [--target DIR]` | remove the installed `plm` entry script (local only, no auth) |
| `help [command]` / `?` | help for all commands, or details for one |
| `exit` / `quit` | leave the interactive shell (REPL only) |

Compliance status values: `unknown`, `auto_conform`, `reviewed_conform`,
`non_conform` (checked client-side). `reviewed_conform` and `non_conform`
require a comment — the existing one is kept when `--comment` is not given.
`doc import` resolves `--category` by name client-side (unknown name is an
error with the list of available categories); a numeric value is used as the
category id directly; without the flag the server default applies.

In the interactive shell, write commands (`compliance set`, `doc import`)
are confirmed before the request is sent (`Proceed? [y/N]`); single-shot
mode runs them directly.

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
  and cached; `refresh` (REPL) or starting a new single-shot invocation
  clears it.
- History of the interactive shell is stored under
  `$XDG_CACHE_HOME/plm-cli/history` (or `~/.cache/plm-cli/history`).
- With `--json`, every command's output is the raw JSON payload (machine
  readable), e.g. `python3 plm get --json /parts/IPN-A1/A | jq .`.
