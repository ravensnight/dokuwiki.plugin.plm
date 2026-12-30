"""Per-object-type context modules (plan 2026-12-30
`plm-cli-unified-revision-contexts` Phase A).

One module per object type; a folder lives in the module of the object it
lists (`revs` -> part.py, `docs` -> document.py, …). Each context module
owns the per-kind logic for its location kinds: listings, `get` rendering,
`set` handlers, delete cascade info, and (revision.py) upload/assign/
remove/tree. The `cmd/` modules keep argument parsing and the COMMANDS
registry and become thin dispatch stubs: they call `for_kind(kind)` and
invoke the hook the context offers.

Import rules (AGENTS.md §3 — the contexts layer obeys the same circular
import law as the cmd package, plus one extra):

- `contexts/` modules import from `..session` only names defined ABOVE the
  registry-assembly line in session.py (the same law as `cmd/`).
- `contexts/` modules import `..model`, `..location`, `..display`,
  `..fields` and `cmd.errors` (self-contained) — never `cmd.command` or
  cmd handlers.
- The direction is strictly `cmd/` -> `contexts/`: a context module never
  imports a cmd module except the self-contained `cmd.errors`.
- THIS package must not bind any `..session` name at import time (the
  lazy `for_kind` lookup below is the reason: context modules load at
  runtime via importlib, long after session.py finished initializing).
"""

import importlib

# Location kind -> context module name. The mapping declares the target
# structure (plan §3.1); the modules appear in the Phase A commits that
# move the respective kind logic. Kinds not listed here have no context
# module (yet).
_KIND_MODULE = {
    # workspaces.py — pure collections / folders
    "root": "workspaces",
    "parts": "workspaces",
    "category": "workspaces",
    "bom-root": "workspaces",
    # part.py — the part and its manufacturer side (rev-part is the
    # <rev>/part hard link: the part object seen through a revision)
    "part": "part",
    "revs": "part",
    "mparts": "part",
    "mpn": "part",
    "rev-part": "part",
    # supplier.py — the supplier rows below an MPN
    "sparts": "supplier",
    "spn": "supplier",
    # revision.py — the revision object everywhere it appears. The kinds
    # `bom`/`rev-bom` are gone (hard cut 2026-12-30): a BOM node is a
    # `revision` (with `resolved["edge"]`), its children folder is
    # `assigned`, the reverse-BOM folder is `used-in`.
    "revision": "revision",
    "assigned": "revision",
    "candidates": "revision",
    "used-in": "revision",
    # product.py — products and variants
    "products": "product",
    "product": "product",
    "variant": "product",
    # document.py — a revision's documents
    "docs": "document",
    "docs-cat": "document",
    "document": "document",
    # masterdata.py — the enum workspaces and their entries
    "masterdata": "masterdata",
    "masterdata-sub": "masterdata",
    "masterdata-entry": "masterdata",
}

_MODULE_CACHE = {}


def for_kind(kind):
    """The context module responsible for a location kind (loaded lazily
    via importlib — see the import rules above). KeyError for a kind
    without a context module."""
    if kind not in _MODULE_CACHE:
        name = _KIND_MODULE[kind]
        _MODULE_CACHE[kind] = importlib.import_module(
            "plmcli.contexts." + name
        )
    return _MODULE_CACHE[kind]


def module(name):
    """The context module by name (lazy importlib lookup — the same
    import rules as `for_kind`; importlib itself caches the module).
    cmd modules use this when they address a context directly rather
    than via a location kind (e.g. cmd/delete.py routes the five
    master-data enum kinds to masterdata.delete_info, because the
    category/doc-category objects are also deletable through the parts
    tree, where those location kinds live in other modules)."""
    return importlib.import_module("plmcli.contexts." + name)