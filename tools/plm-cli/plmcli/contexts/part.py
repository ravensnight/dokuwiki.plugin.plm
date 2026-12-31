"""The part context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 3).

One module per object type; this one owns the **part** object and its
manufacturer side: the part itself (`/parts/<cat>/<ipn>`, kind `part`),
its revision folder (`…/revs`, kind `revs`), the manufacturer rows folder
(`…/mparts`, kind `mparts`) and a single manufacturer part row
(`…/mparts/<mpn>`, kind `mpn`). The supplier rows below an MPN live in
supplier.py.

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py`, `cmd/get.py`, `cmd/set.py` and `cmd/delete.py` is copied
here verbatim and the `cmd/` modules dispatch to these hooks. The hooks
map to the plan §3.2 contract (the `children`/`render_get` names arrive
in Phase B, when the handlers start returning structured data instead of
rendering directly):

    list_content(sess, long)   # the `list` renderer for this context's kinds
    current_json(sess)         # the `get` data object (cmd/get.py renders it)
    do_set(sess, fields, flags)  # the `set` handler (fields: dict[str, str],
                                 # parsed + roughly validated by cmd/set.py)
    delete_info(sess, loc, tctx)  # the `delete` Target (contract: delete_info)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

from ..display import kv_table
from ..location import UNCAT, ModelError, path_segment, quote_segment
from ..session import (
    _post_json_with_confirm,
    _put_with_confirm,
    _refresh_resolved,
    _status_name,
    emit,
)
from ..cmd.errors import NotFoundError, UsageError
from .shared import (
    Target,
    _DELETE_ROUTE,
    _announce_set_move,
    _cat_seg,
    _current_refs_object,
    _emit_listing,
    _find_company,
    _finish,
    _mpn_seg,
    _part_path,
    _seg_or_id,
    _seg_or_none,
    _target_segment,
)


# -- list (cmd/list.py) ----------------------------------------------------------


def _list_part(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    part = ctx["part"]
    rev_count = len(
        [r for r in model.versions() if r.get("part_id") == part.get("id")]
    )
    cat = ctx["category"]
    cat_name = (cat or {}).get("name") or UNCAT
    kv = [
        ("IPN", part.get("ipn") or ""),
        ("description", part.get("description") or ""),
        ("category", cat_name),
    ]
    mpn_count = len(model.part_manufacturers(part.get("id")))
    names = ["mparts/", "revs/"]
    rows = [
        ["mparts/", "%d row(s)" % mpn_count],
        ["revs/", "%d revision(s)" % rev_count],
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS"],
        rows,
        {
            "part": part,
            "mpnCount": mpn_count,
            "revCount": rev_count,
        },
        empty="no entries",
        prefix=kv_table(pal, kv),
    )


def _list_revs(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    part = ctx["part"]
    revs = sorted(
        (r for r in model.versions() if r.get("part_id") == part.get("id")),
        key=lambda r: str(r.get("revisionTag") or "").casefold(),
    )
    cat = ctx["category"]
    cat_name = (cat or {}).get("name") or UNCAT
    kv = [
        ("IPN", part.get("ipn") or ""),
        ("category", cat_name),
    ]
    names = []
    rows = []
    for r in revs:
        ref = _seg_or_id(r, "revisionTag")
        names.append(ref)
        rows.append(
            [
                pal.for_kind("revision", quote_segment(ref)),
                r.get("revisionTag") or "?",
                _status_name(model, r.get("statusId")),
            ]
        )
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "TAG", "STATUS"],
        rows,
        {
            "revisions": revs,
        },
        empty="no revisions",
        prefix=kv_table(pal, kv),
    )


def _list_mparts(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rows = model.part_manufacturers(ctx["part"]["id"])
    names = [_mpn_seg(m) for m in rows]
    table = [
        [
            pal.for_kind("mpn", quote_segment(_mpn_seg(m))),
            m.get("manufacturerName") or "?",
            m.get("mpn") or "",
            m.get("url") or pal.dim("-"),
        ]
        for m in rows
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "MANUFACTURER", "MPN", "URL"],
        table,
        rows,
        empty="no MPN rows (manufacturer rows) for this part",
    )


def _list_mpn(sess, long):
    pal, ctx = sess.pal, sess.resolved
    mpn = ctx["mpn"]
    sparts = sess.model.mpn_suppliers(mpn.get("id"))
    kv = [
        ("manufacturer", mpn.get("manufacturerName") or ""),
        ("MPN", mpn.get("mpn") or ""),
        ("description", mpn.get("description") or ""),
        ("url", mpn.get("url") or ""),
        ("spn rows", "%d row(s)" % len(sparts)),
    ]
    _emit_listing(
        sess,
        long,
        ["sparts/"],
        ["NAME", "CONTENTS"],
        [[pal.for_kind("folder", "sparts/"), "%d row(s)" % len(sparts)]],
        {"mpn": mpn, "supplierCount": len(sparts)},
        empty="no entries",
        prefix=kv_table(pal, kv),
    )


def list_content(sess, long):
    """The `list` hook: render the current part-context location
    (part / revs / mparts / mpn)."""
    kind = sess.location.kind
    if kind in ("part", "rev-part"):
        # rev-part is the <rev>/part hard link — the same part listing
        _list_part(sess, long)
    elif kind == "revs":
        _list_revs(sess, long)
    elif kind == "mparts":
        _list_mparts(sess, long)
    elif kind == "mpn":
        _list_mpn(sess, long)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current part-context
    location. cmd/get.py renders it (key-value table / count line)."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind in ("part", "rev-part"):
        # rev-part is the <rev>/part hard link — the part object itself
        return resolved["part"]
    if kind == "mparts":
        return model.part_manufacturers(resolved["part"].get("id"))
    if kind == "mpn":
        # the current object is the MPN row itself; its supplier rows are
        # the collection below it (…/sparts)
        return resolved["mpn"]
    raise UsageError("get is not supported here")


# -- set (cmd/set.py) -------------------------------------------------------------


def _set_part(sess, kv):
    """The part fields (plan 2026-12-31 set-fields — the names `get`
    reads): description / ipn / categoryId in ONE full PUT (the part PUT
    is NOT partial — PlmMgrParts::update always writes ipn, description
    and categoryId, so the live part is GET-ted first and the full payload
    with the changed fields is sent). ipn=/categoryId= move the part's
    path (/parts/<cat>/<ipn>) — announced peek-aware."""
    model, pal = sess.model, sess.pal
    part = sess.resolved["part"]
    part_id = part.get("id")
    changes = {}
    if "description" in kv:
        text = kv["description"].strip()
        if not text:
            raise UsageError(
                "set description needs text",
                'e.g. set description="10k resistor 1%"',
            )
        changes["description"] = text
    if "ipn" in kv:
        value = kv["ipn"]
        if not value.strip():
            raise UsageError("set ipn needs a value")
        changes["ipn"] = value
    if "categoryId" in kv:
        value = kv["categoryId"]
        if value == UNCAT or not value.strip():
            raise UsageError(
                "the category cannot be cleared via the API",
                "set it to an existing category instead "
                "(empty values are rejected)",
            )
        cat = model.find_category(value)  # NotFound -> exit 3
        changes["categoryId"] = cat["id"]

    # The part PUT is NOT partial: GET the live part and send the full
    # payload with the changed fields.
    live = model.client.get("content/parts/%s" % part_id)
    payload = {
        "id": part_id,
        "ipn": live.get("ipn"),
        "description": live.get("description") or "",
        "categoryId": live.get("categoryId"),
    }
    payload.update(changes)
    result = _put_with_confirm(sess, "content/parts/%s" % part_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(str(payload["ipn"]))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in changes.items())
    )
    if "ipn" in changes or "categoryId" in changes:
        # both fields move the part's path — derive it from the (possibly
        # new) category name + ipn; a name that is not a usable path
        # segment (ModelError) leaves the session untouched (the write
        # itself already succeeded).
        derived = None
        cat = model.category_by_id(payload["categoryId"])
        cat_name = (cat or {}).get("name")
        if cat_name:
            try:
                derived = "/parts/%s/%s" % (
                    path_segment(cat_name),
                    path_segment(str(payload["ipn"])),
                )
            except ModelError:
                derived = None
        text = _announce_set_move(sess, text, derived)
    emit(sess, text, json_data=result)


def _set_mpn(sess, kv):
    """The MPN row fields (plan 2026-12-31 set-fields — the names `get`
    reads): description / url / mpn / manufacturerId (or the
    name-only shorthand manufacturerName) in ONE PUT. The PUT requires
    id + mpn (the server reads mpn unguarded and rejects empty values;
    the id rides in from the URL path); the other keys are
    isset()-guarded, so only the changed keys ride along with the live
    MPN number. mpn= moves the row's path — announced peek-aware."""
    model, pal = sess.model, sess.pal
    mpn = sess.resolved["mpn"]
    mpn_id = mpn.get("id")
    live_mpn = str(mpn.get("mpn") or "")
    payload = {}
    changes = []

    if "description" in kv:
        text = kv["description"].strip()
        if not text:
            raise UsageError(
                "set description needs text",
                "e.g. set description=order code, suffix per package size",
            )
        payload["description"] = text
        changes.append("description=%s" % text)
    if "url" in kv:
        url = kv["url"].strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise UsageError(
                "URL must use the http or https scheme",
                "e.g. set url=https://example.com/part/123 — "
                "set url= (empty) clears the URL",
            )
        # The server normalizes a blank URL to null (clears the column)
        # and validates a non-blank one (invalid -> server error, exit 4).
        payload["url"] = url
        changes.append("url=%s" % (url or "(cleared)"))
    if "mpn" in kv:
        value = kv["mpn"].strip()
        if not value:
            raise UsageError(
                "set mpn needs a value",
                "the MPN number cannot be cleared (it identifies the row)",
            )
        payload["mpn"] = value
        changes.append("mpn=%s" % value)
    if "manufacturerId" in kv or "manufacturerName" in kv:
        # Both keys are accepted (EDITABLE_FIELDS["mpn"]): manufacturerId
        # takes a name OR a numeric id (_find_company), manufacturerName
        # is the name-only shorthand — both end in the same
        # manufacturerId payload key (an explicit manufacturerId wins
        # when both are given).
        ref = kv.get("manufacturerId")
        if ref is None:
            ref = kv["manufacturerName"]
        ref = ref.strip()
        if not ref:
            raise UsageError(
                "set manufacturerId needs a value",
                "e.g. set manufacturerName=Resistor-King (or a numeric id)",
            )
        company = _find_company(model, ref)  # NotFound -> exit 3
        payload["manufacturerId"] = company["id"]
        changes.append("manufacturer=%s" % company.get("name"))

    # The MPN PUT requires id + mpn (the server reads mpn unguarded and
    # rejects empty values; the id rides in from the URL path); the other
    # keys are isset()-guarded, so only the changed keys ride along with
    # the live MPN number.
    payload.setdefault("mpn", live_mpn)
    result = _put_with_confirm(
        sess, "content/mparts/%s" % mpn_id, payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated MPN ")
        + pal.blue(live_mpn)
        + ": "
        + ", ".join(changes)
    )
    if "mpn" in kv:
        loc = sess.location
        # the new number must be a usable path segment (a '/'-carrying
        # one is not — the row stays addressable by its old path/ID and
        # the session is left untouched; the write already succeeded)
        derived = None
        try:
            derived = "/parts/%s/%s/mparts/%s" % (
                loc.category,
                loc.part_ipn,
                path_segment(str(payload["mpn"])),
            )
        except ModelError:
            derived = None
        text = _announce_set_move(sess, text, derived)
    emit(sess, text, json_data=result)


def do_set(sess, fields, flags):
    """The `set` hook (contract: `do_set(sess, fields, flags)`, fields a
    dict parsed + roughly validated by cmd/set.py — plan 2026-12-31
    set-fields): the part takes description/ipn/categoryId; the MPN row
    takes description/url/mpn/manufacturerId (or manufacturerName)."""
    kind = sess.location.kind
    if kind in ("part", "rev-part"):
        # rev-part is the <rev>/part hard link — set edits the part itself
        _set_part(sess, fields)
    elif kind == "mpn":
        _set_mpn(sess, fields)
    else:
        raise UsageError("'set' does not apply to %s locations" % kind)


# -- delete (cmd/delete.py) -------------------------------------------------------


def _delete_part(sess, loc, tctx):
    model = sess.model
    part = tctx["part"]
    cat = tctx["category"]
    revs = [r for r in model.versions() if r.get("part_id") == part["id"]]
    suffix = ""
    note = None
    if revs:
        suffix = " — this also deletes its %d revision(s)" % len(revs)
        note = "all %d revision(s) were deleted with it" % len(revs)

    fallback = None
    cur = sess.resolved or {}
    if _current_refs_object(sess, part, "part"):
        c = _seg_or_none(cat.get("name"))
        fallback = "/parts/%s" % c if c else None

    return Target(
        "part",
        "%s/%s" % (_DELETE_ROUTE["part"], part["id"]),
        part["id"],
        str(part.get("ipn") or ""),
        suffix,
        note,
        fallback,
    )


def _delete_mpn(sess, loc, tctx):
    model = sess.model
    row = tctx["mpn"]
    spn_count = len(model.mpn_suppliers(row["id"]))
    suffix = ""
    note = None
    if spn_count:
        suffix = " — this also deletes its %d supplier row(s)" % spn_count
        note = "its %d supplier row(s) were deleted with it" % spn_count

    fallback = None
    if _current_refs_object(sess, row, "mpn"):
        # land on the part (skip the mparts folder — the old behaviour)
        fallback = _part_path(sess.resolved or {})

    return Target(
        "mpn",
        "%s/%s" % (_DELETE_ROUTE["mpn"], row["id"]),
        row["id"],
        str(row.get("mpn") or ""),
        suffix,
        note,
        fallback,
    )


def delete_info(sess, loc, tctx):
    """The `delete` hook (contract §3.2): build the Target for a part or an
    MPN row (the part cascades its revisions, the MPN row cascades its SPN
    rows — server-side; the counts ride in the prompt suffix/note)."""
    kind = loc.kind
    if kind == "part":
        return _delete_part(sess, loc, tctx)
    if kind == "mpn":
        return _delete_mpn(sess, loc, tctx)
    raise NotFoundError("cannot delete a %s" % kind)


# -- create (cmd/create.py) ---------------------------------------------------------


def _create_part(sess, kind, name, ctx, kv):
    model = sess.model
    cat_ref = (kv.get("category") or "").strip()
    if cat_ref:
        if cat_ref == UNCAT:
            raise UsageError(
                "create part needs a real category",
                "empty values are rejected - parts are never created "
                "without a category",
            )
        category = model.find_category(cat_ref)  # NotFound -> exit 3
    else:
        # category auto from the parent (/parts/<category>) — cmd_create
        # rejects the create earlier when neither is present
        category = ctx.get("category")
        if category is None:
            raise UsageError(
                "create part needs a category",
                "syntax: %s" % kind.syntax,
            )

    payload = {
        "ipn": name,
        "categoryId": category["id"],
        "description": kv.get("desc", ""),
    }
    result = _post_json_with_confirm(sess, "content/parts", payload)
    _finish(
        sess,
        "part",
        str((result or {}).get("ipn") or name),
        result,
        note="the server created the initial revision 'Rev. A' "
        "(status: In Progress)",
        rewrite_path="/parts/%s/%s"
        % (
            path_segment(str(category.get("name"))),
            _target_segment(name),
        ),
    )


def _create_mpn(sess, kind, name, ctx, kv):
    model = sess.model
    part = ctx.get("part")
    if part is None:
        raise UsageError(
            "'create mpn' needs a part context",
            "create inside a part's mparts/ folder "
            "(/parts/<cat>/<ipn>/mparts)",
        )
    company = _find_company(model, kv["company"])  # NotFound -> exit 3
    payload = {
        "partId": part["id"],
        "manufacturerId": company["id"],
        "mpn": name,
        "description": kv.get("desc", ""),
        "url": kv.get("url"),
    }
    result = _post_json_with_confirm(sess, "content/mparts", payload)
    _finish(
        sess,
        "mpn",
        name,
        result,
        rewrite_path="/parts/%s/%s/mparts/%s"
        % (
            path_segment(str((ctx.get("category") or {}).get("name"))),
            path_segment(str(part.get("ipn"))),
            _target_segment(name),
        ),
    )


def do_create(sess, kind, name, ctx, kv):
    """The create hook (dispatched by cmd/create.py): part.py owns the
    part and the MPN row kinds."""
    if kind.name == "part":
        return _create_part(sess, kind, name, ctx, kv)
    if kind.name == "mpn":
        return _create_mpn(sess, kind, name, ctx, kv)
    raise UsageError(
        "cannot create a %s here" % kind.name,
        "the parent folder decides the kind - see 'create --help' "
        "for the derivation table",
    )