"""The supplier context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 3).

One module per object type; this one owns the supplier rows below a
manufacturer part row: the supplier folder (`…/mparts/<mpn>/sparts`, kind
`sparts`) and a single supplier row (`…/sparts/<spn>`, kind `spn`). The
MPN row itself lives in part.py.

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py`, `cmd/get.py` and `cmd/delete.py` is copied here verbatim
and the `cmd/` modules dispatch to these hooks (supplier rows have no
`set` — the `cmd/set.py` else-branch keeps rejecting them). The hooks map
to the plan §3.2 contract:

    list_content(sess, long)   # the `list` renderer for this context's kinds
    current_json(sess)         # the `get` data object (cmd/get.py renders it)
    delete_info(sess, loc, tctx)  # the `delete` Target (contract: delete_info)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

from ..display import kv_table
from ..location import quote_segment
from ..session import _post_json_with_confirm, emit
from ..cmd.errors import UsageError
from .shared import (
    Target,
    _DELETE_ROUTE,
    _current_refs_object,
    _emit_listing,
    _find_company,
    _finish,
    _spn_seg,
)


# -- list (cmd/list.py) ----------------------------------------------------------


def _list_sparts(sess, long):
    pal, ctx, model = sess.pal, sess.resolved, sess.model
    rows = model.mpn_suppliers(ctx["mpn"]["id"])
    names = [_spn_seg(s) for s in rows]
    table = [
        [
            pal.for_kind("spn", quote_segment(_spn_seg(s))),
            s.get("supplierName") or "?",
            s.get("spn") or "",
            s.get("url") or pal.dim("-"),
        ]
        for s in rows
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "SUPPLIER", "SPN", "URL"],
        table,
        rows,
        empty="no SPN rows (supplier rows) for this MPN",
    )


def _list_spn(sess):
    pal, ctx = sess.pal, sess.resolved
    row = ctx["spn"]
    kv = [
        ("supplier", row.get("supplierName") or ""),
        ("SPN", row.get("spn") or ""),
        ("url", row.get("url") or ""),
    ]
    emit(sess, kv_table(pal, kv), json_data=row)


def list_content(sess, long):
    """The `list` hook: render the current supplier-context location
    (sparts / spn)."""
    kind = sess.location.kind
    if kind == "sparts":
        _list_sparts(sess, long)
    elif kind == "spn":
        _list_spn(sess)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current supplier-context
    location. cmd/get.py renders it (key-value table / count line)."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind == "sparts":
        return model.mpn_suppliers(resolved["mpn"].get("id"))
    if kind == "spn":
        # the current object is the supplier row itself
        return resolved["spn"]
    raise UsageError("get is not supported here")


# -- delete (cmd/delete.py) -------------------------------------------------------


def _delete_spn(sess, loc, tctx):
    row = tctx["spn"]
    fallback = None
    if _current_refs_object(sess, row, "spn"):
        # A supplier row has no children: the current location IS the row,
        # so its parent (the MPN) is the landing spot.
        fallback = sess.location.parent().path
    return Target(
        "spn",
        "%s/%s" % (_DELETE_ROUTE["spn"], row["id"]),
        row["id"],
        str(row.get("spn") or ""),
        "",
        None,
        fallback,
    )


def delete_info(sess, loc, tctx):
    """The `delete` hook (contract §3.2): build the Target for a supplier
    row (no server-side cascade; the location lands on the MPN row)."""
    if loc.kind != "spn":
        raise UsageError("cannot delete a %s" % loc.kind)
    return _delete_spn(sess, loc, tctx)


# -- create (cmd/create.py) ---------------------------------------------------------


def _create_spn(sess, kind, name, ctx, kv):
    model = sess.model
    mpn = ctx.get("mpn")
    if mpn is None:
        raise UsageError(
            "'create spn' needs an MPN context",
            "create inside an MPN's sparts/ folder "
            "(/parts/<cat>/<ipn>/mparts/<mpn>/sparts)",
        )
    supplier = _find_company(model, kv["supplier"])  # NotFound -> exit 3
    payload = {
        "mpnId": mpn["id"],
        "supplierId": supplier["id"],
        "spn": name,
        "description": kv.get("desc", ""),
        "url": kv.get("url"),
    }
    result = _post_json_with_confirm(sess, "content/sparts", payload)
    # No location rewrite: SPN rows live under the MPN's sparts/ listing
    # (plan §3.4a).
    _finish(sess, "spn", name, result)


def do_create(sess, kind, name, ctx, kv):
    """The create hook (dispatched by cmd/create.py): supplier.py owns
    the SPN kind."""
    if kind.name == "spn":
        return _create_spn(sess, kind, name, ctx, kv)
    raise UsageError(
        "cannot create a %s here" % kind.name,
        "the parent folder decides the kind - see 'create --help' "
        "for the derivation table",
    )