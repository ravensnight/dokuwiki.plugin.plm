"""The 'list'/'ls'/'dir' command: the contents of the current location.

Per-location listings (round 2, plan 'Commands (Sequence 2)'), reworked
in round 5 (plan 'list-rework'): the standard listing is the plain list
of cd-able targets at the current location (one name per line); `-l` /
`--long` adds the detail table (first column NAME = the cd-able target
name, never the full path) plus the KV summary where the context has
one. Plan `2026-12-30-plm-cli-ls-targets`: a single argument is a
TARGET — `ls <target>` peeks into that location's listing without
moving the session there (the location swap is restored in `finally`,
Linux `ls` semantics), and `ls *` lists one level per sub-directory
(`contexts/shared.py::_list_star`). The old `list **` mode is gone
(hard cut: usage error pointing at `list *`); the former special mode
`list assignable` is now the ordinary target `candidates` (the folder
was renamed 2026-12-30 — `assigned`/`assignable` shared the prefix
`assign`, so tab-completion was never unique).
"""

from .. import contexts
from ..contexts.shared import _list_star, _resolve_target
from .command import Command
from .errors import UsageError


# -- target mode ----------------------------------------------------------------


def _list_target(sess, target, long):
    """`ls <target>`: render the listing of the TARGET location without
    moving the session there (Linux `ls` peek semantics) — the location
    swap is restored in `finally`, so a failing target leaves the session
    untouched."""
    loc, ctx = _resolve_target(sess, target)
    old_loc, old_ctx = sess.location, sess.resolved
    try:
        sess.location, sess.resolved = loc, ctx
        cmd_list(sess, [], {"long": long})
    finally:
        sess.location, sess.resolved = old_loc, old_ctx


# -- dispatch -------------------------------------------------------------------


def cmd_list(sess, args, flags):
    long = bool(flags.get("long"))
    if args:
        if args == ["**"]:
            # hard cut (plan 2026-12-30 §4): the recursive mode is gone
            raise UsageError(
                "list ** is gone — use 'list *' (one level per "
                "sub-directory, Linux-style)",
                "single-shot: quote the star so the shell does not "
                "expand it (plm list '*')",
            )
        if args == ["*"]:
            _list_star(sess)  # `-l` deliberately ignored (fixed output)
            return
        if len(args) == 1:
            _list_target(sess, args[0], long)
            return
        raise UsageError(
            "list takes at most one target (or '*')",
            "e.g. 'list assigned' or 'list *'",
        )

    kind = sess.location.kind
    if kind in ("root", "parts", "category", "bom-root"):
        # the workspaces context owns these (contexts/workspaces.py list_content)
        contexts.for_kind(kind).list_content(sess, long)
        return
    if kind in ("part", "rev-part", "revs", "mparts", "mpn"):
        # the part context owns these (contexts/part.py list_content;
        # rev-part is the <rev>/part hard link - the part object itself)
        contexts.for_kind(kind).list_content(sess, long)
        return
    if kind in ("revision", "assigned", "candidates", "used-in"):
        # the revision context owns these (contexts/revision.py list_content)
        contexts.for_kind(kind).list_content(sess, long)
        return
    if kind in ("sparts", "spn"):
        # the supplier context owns these (contexts/supplier.py list_content)
        contexts.for_kind(kind).list_content(sess, long)
        return
    if kind in ("products", "product", "variant"):
        # the product context owns these (contexts/product.py list_content)
        contexts.for_kind(kind).list_content(sess, long)
        return
    if kind in ("masterdata", "masterdata-sub"):
        # the masterdata context owns these (contexts/masterdata.py list_content)
        contexts.for_kind(kind).list_content(sess, long)
        return
    if kind in ("docs", "docs-cat", "document"):
        # the document context owns these (contexts/document.py list_content)
        contexts.for_kind(kind).list_content(sess, long)
        return
    raise UsageError("list is not supported here")


COMMANDS = [
    Command(
        name="list",
        handler=cmd_list,
        description="list the contents of the current location",
        aliases=("ls", "dir"),
        usage="list | list -l | list <target> | list *",
        flags=(("long", False, False, "l"),),
        path_first=True,
        example="list  ...  list -l  ...  list assigned  ...  list *",
        detail=(
            "The contents of the current location. Standard mode: the plain "
            "list of cd-able targets at the location (one name per line - "
            "details via 'get'). '-l'/'--long' adds the detail table (first "
            "column NAME is the cd-able target name, never the full path) "
            "plus the summary of the current object. Contexts: the "
            "workspaces at the root, categories/parts (mparts/, revs/)/"
            "revisions in any tree (a revision shows its subfolders "
            "assigned/, candidates/, used-in/, docs/ and the part hard "
            "link; the assigned/ folder lists its BOM children; /bom lists "
            "the discovery entries), MPN/SPN rows, "
            "products/variants (a variant lists "
            "exactly one entry: its root revision), master data, and "
            "documents.\n"
            "A single argument is a TARGET: 'list <target>' renders the "
            "listing of that location WITHOUT moving there (Linux ls "
            "peek semantics - relative targets like 'assigned', 'candidates', "
            "'used-in', 'docs', 'part' below a revision; absolute paths like "
            "'/bom/<seg>' work too). 'list *' lists one level per "
            "sub-directory of the current location (a header per "
            "sub-directory + its entry names; '-l' is ignored). The old "
            "'list **' mode is gone - use 'list *'. Single-shot: quote the "
            "star (plm list '*'), or the shell expands it. Special case "
            "'used-in': the targets are foreign BOM nodes, so its listing "
            "shows canonical full paths (the cd-able targets) in both modes."
        ),
        context="any",
    ),
]