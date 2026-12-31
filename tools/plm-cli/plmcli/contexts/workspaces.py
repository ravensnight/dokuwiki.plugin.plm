"""The workspaces context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 4).

One module per object type; this one owns the **pure collections / folders**
that hold other objects: the root (`/`, kind `root`), the parts workspace
(`/parts`, kind `parts`), a part category (`/parts/<cat>`, kind `category`)
and the BOM discovery root (`/bom`, kind `bom-root`). They list and `get`
their contents but hold nothing settable and nothing deletable themselves —
hence no `do_set` / `delete_info` hooks.

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py` and `cmd/get.py` is copied here verbatim and the `cmd/`
modules dispatch to these hooks. The hooks map to the plan §3.2 contract
(the `children`/`render_get` names arrive in Phase B, when the handlers
start returning structured data instead of rendering directly):

    list_content(sess, long)   # the `list` renderer for this context's kinds
    current_json(sess)         # the `get` data object (cmd/get.py renders it)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

from ..location import ROOT_ENTRIES, UNCAT, path_segment, quote_segment
from ..session import _cat_name
from ..cmd.errors import UsageError
from .shared import (
    _cat_seg,
    _emit_listing,
    _seg,
)


# -- list (cmd/list.py) ----------------------------------------------------------


def _list_root(sess, long):
    pal = sess.pal
    names = ["%s/" % name for name, _desc in ROOT_ENTRIES]
    rows = [[pal.for_kind("folder", "%s/" % name), desc] for name, desc in ROOT_ENTRIES]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS"],
        rows,
        [{"name": n, "description": d} for n, d in ROOT_ENTRIES],
        empty="no entries",
    )


def _list_parts(sess, long):
    pal, model = sess.pal, sess.model
    parts = model.parts()
    counts = {}
    for p in parts:
        cid = p.get("categoryId")
        counts[cid] = counts.get(cid, 0) + 1
    cats = sorted(model.categories(), key=lambda c: str(c.get("name") or "").casefold())
    # the cd-able form: the path segment is the RAW name (blanks
    # included — quote or backslash-escape it at the shell)
    names = [_cat_seg(c) for c in cats]
    rows = [
        [pal.for_kind("category", quote_segment(_cat_seg(c))), str(counts.get(c.get("id"), 0))]
        for c in cats
    ]
    json_data = [
        {"name": c.get("name"), "count": counts.get(c.get("id"), 0)} for c in cats
    ]
    if counts.get(None, 0):
        names.append(UNCAT)
        rows.append([pal.for_kind("category", UNCAT), str(counts[None])])
        json_data.append({"name": UNCAT, "count": counts[None]})
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "PARTS"],
        rows,
        json_data,
        empty="no parts",
        footer="drill in: cd <category>",
    )


def _list_category(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    cat = ctx["category"]  # None for _uncategorized
    cat_id = cat.get("id") if cat else None
    cat_seg = cat.get("name") if cat else UNCAT
    parts = [
        p
        for p in model.parts()
        if (cat_id is None and p.get("categoryId") is None)
        or p.get("categoryId") == cat_id
    ]
    parts.sort(key=lambda p: str(p.get("ipn") or "").casefold())
    names = [str(p.get("ipn") or "") for p in parts]
    rows = [[pal.for_kind("part", quote_segment(str(p.get("ipn") or ""))), p.get("description") or ""] for p in parts]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "DESCRIPTION"],
        rows,
        [
            {
                "ipn": p.get("ipn"),
                "description": p.get("description"),
                "path": "/parts/%s/%s" % (path_segment(str(cat_seg or UNCAT)), p.get("ipn")),
            }
            for p in parts
        ],
        empty="no parts in this category",
    )


def _list_bom_root(sess, long):
    pal, model = sess.pal, sess.model
    nodes = model.bom_discovery()
    names = [_seg(n) for n in nodes]
    rows = [
        [
            pal.for_kind("revision", quote_segment(_seg(n))),
            _cat_name(model, n.get("part_categoryId")),
        ]
        for n in nodes
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CATEGORY"],
        rows,
        [
            {"path": "/bom/" + _seg(n), "ipn": n.get("part_ipn"), "tag": n.get("revisionTag")}
            for n in nodes
        ],
        empty="no revisions with a BOM",
        footer="%d revision(s) with a BOM (sorted by IPN, then tag)" % len(nodes),
    )


def list_content(sess, long):
    """The `list` hook: render the current workspaces location
    (root / parts / category / bom-root)."""
    kind = sess.location.kind
    if kind == "root":
        _list_root(sess, long)
    elif kind == "parts":
        _list_parts(sess, long)
    elif kind == "category":
        _list_category(sess, long)
    elif kind == "bom-root":
        _list_bom_root(sess, long)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current workspaces
    location. cmd/get.py renders it (key-value table / count line)."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind == "root":
        return [{"name": n, "description": d} for n, d in ROOT_ENTRIES]
    if kind == "parts":
        return model.parts()
    if kind == "category":
        cat = resolved["category"]
        cat_id = cat.get("id") if cat else None
        return [
            p
            for p in model.parts()
            if (cat_id is None and p.get("categoryId") is None)
            or p.get("categoryId") == cat_id
        ]
    raise UsageError("get is not supported here")