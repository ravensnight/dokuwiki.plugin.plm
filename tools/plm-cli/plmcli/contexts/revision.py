"""The revision context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A, commit 2).

One module per object type; this one owns the **revision** object wherever
it appears in the tree: the revision itself (`/parts/<cat>/<ipn>/revs/<tag>`,
kind `revision`), the BOM hard link (`<tag>/bom`, kind `rev-bom`), a BOM
node (`/bom/…`, kind `bom`) and the reverse-BOM view (`<tag>/used-in`, kind
`used-in`). Phase B adds the `assigned` / `used-in/<seg>` / `rev-part`
grammar to this module (plan §2/§4).

Phase A is a behaviour-neutral move: the per-kind logic that used to live
in `cmd/list.py`, `cmd/get.py`, `cmd/set.py` and `cmd/delete.py` is copied
here verbatim and the `cmd/` modules dispatch to these hooks. The four
hooks map to the plan §3.2 contract (the `children`/`render_get` names
arrive in Phase B, when the handlers start returning structured data
instead of rendering directly):

    list_content(sess, long)   # the `list` renderer for this context's kinds
    current_json(sess)         # the `get` data object (cmd/get.py renders it)
    do_set(sess, args, flags)  # the `set` handler
    delete_info(sess, loc, tctx)  # the `delete` Target (contract: delete_info)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

from ..display import kv_table, qty_text
from ..location import ModelError, sanitize_segment
from ..session import (
    COMPLIANCE_STATUSES,
    _cat_name,
    _post_json_with_confirm,
    _put_with_confirm,
    _refresh_resolved,
    _status_name,
    emit,
)
from ..cmd.errors import UsageError
from .shared import (
    Target,
    _DELETE_ROUTE,
    _announce_move,
    _bom_target_path,
    _current_refs_object,
    _emit_listing,
    _find_status,
    _finish,
    _kv,
    _node_label,
    _normalize,
    _part_path,
    _resolve_variant,
    _rewrite_location,
    _seg,
    _single_value,
    _subcommand,
    _target_segment,
)

# The valid subcommands per context (named in the usage errors).
_REV_SUBS = ("rohs", "reach", "tag", "status")
_BOM_SUBS = ("qty", "designators", "variants")


# -- list (cmd/list.py) ----------------------------------------------------------


def _revision_subfolders(sess):
    """The subfolders of a revision (bom/ link, docs/, used-in) with their
    counts, for the revision listing. Returns [(name, contents), ...]."""
    model = sess.model
    rev_id = model.current_revision_id(sess.resolved)
    children = model.bom_children(rev_id)
    docs = model.documents(rev_id)
    used = model.used_in(rev_id)
    return [
        (
            "bom/",
            "%d parts" % len(children)
            if children
            else "0 parts (no BOM children)",
        ),
        ("docs/", "%d document(s)" % len(docs)),
        (
            "used-in",
            "%d parent BOM(s)" % len(used)
            if used
            else "0 parent BOMs",
        ),
    ]


def _list_revision(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev = model.revision_context(ctx)
    kv = [
        ("IPN", rev.get("part_ipn") or ""),
        ("tag", rev.get("revisionTag") or ""),
        ("status", _status_name(model, rev.get("statusId"))),
        ("compliance", "%s / %s" % (rev.get("rohsStatus") or "unknown", rev.get("reachStatus") or "unknown")),
    ]
    subs = _revision_subfolders(sess)
    names = [name for name, _count in subs]
    rows = [[pal.blue(name), count] for name, count in subs]
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "CONTENTS"],
        rows,
        {
            "revision": rev,
            "mpnCount": len(model.part_manufacturers(rev.get("part_id"))),
            "docCount": len(model.documents(rev.get("id"))),
        },
        empty="no entries",
        prefix=kv_table(pal, kv),
    )


def _list_bom(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    node = ctx["bom_node"] if ctx["bom_node"] is not None else ctx["bom_root_node"]
    parent_id = node.get("id")
    variant_id = ctx["variant_id"]
    children = model.bom_children(parent_id, variant_id)
    names = [_seg(c) for c in children]
    rows = [
        [
            pal.blue(_seg(c)),
            qty_text(pal, c.get("quantity")),
            c.get("designators") or "",
            _cat_name(model, c.get("part_categoryId")),
            ", ".join(model.variant_labels(c.get("variantIDs")))
            or pal.dim("-  (all variants)"),
        ]
        for c in children
    ]
    footer = (
        "%d children (variant-filtered: any-match of '%s')"
        % (len(children), ctx["variant"].get("name"))
        if variant_id is not None
        else "%d children (unfiltered)" % len(children)
    )
    _emit_listing(
        sess,
        long,
        names,
        ["NAME", "QTY", "DESIGNATORS", "CATEGORY", "VARIANTS"],
        rows,
        {
            "node": node,
            "children": children,
            "variantId": variant_id,
        },
        footer=footer,
        empty="no BOM children",
        prefix=pal.bold(
            "%s  (%s)" % (node.get("part_ipn") or "?", node.get("revisionTag") or "?")
        ),
    )


def _list_used_in(sess, long):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev_id = ctx["revision"].get("id")
    parents = model.used_in(rev_id)
    if not parents:
        emit(
            sess,
            pal.dim("not used in any BOM"),
            json_data=[],
        )
        return
    # Sonderfall: die Zeilen sind Fremdknoten - der cd-Target ist zwingend
    # der (kanonische, sanitisierte) Vollpfad, nicht ein lokaler Name.
    targets = [_bom_target_path(model, p) for p in parents]
    names = targets
    rows = [
        [
            pal.blue(targets[i]),
            qty_text(pal, p.get("quantity")),
            p.get("designators") or "",
            ", ".join(model.variant_labels(p.get("variantIDs"))) or pal.dim("-"),
        ]
        for i, p in enumerate(parents)
    ]
    _emit_listing(
        sess,
        long,
        names,
        ["TARGET", "QTY", "DESIGNATORS", "VARIANTS"],
        rows,
        [
            {
                "target": targets[i],
                "parent": p.get("part_ipn"),
                "tag": p.get("revisionTag"),
            }
            for i, p in enumerate(parents)
        ],
        empty="not used in any BOM",
        footer="the target paths are cd-able (canonical, sanitized); "
        "'- ' in VARIANTS = all variants",
    )


def list_content(sess, long):
    """The `list` hook: render the current revision-context location
    (revision / bom node / used-in)."""
    kind = sess.location.kind
    if kind == "revision":
        _list_revision(sess, long)
    elif kind == "bom":
        _list_bom(sess, long)
    elif kind == "used-in":
        _list_used_in(sess, long)
    else:
        raise UsageError("list is not supported here")


# -- get (cmd/get.py) -------------------------------------------------------------


def current_json(sess):
    """The `get` hook: the full JSON object of the current revision-context
    location. cmd/get.py renders it (key-value table / count line)."""
    model, loc, resolved = sess.model, sess.location, sess.resolved
    kind = loc.kind
    if kind in ("revision", "rev-bom"):
        rev = resolved["revision"]
        manufs = model.part_manufacturers(rev.get("part_id"))
        data = dict(rev)
        data["manufacturers"] = manufs
        data["suppliers"] = [
            s for m in manufs for s in model.mpn_suppliers(m.get("id"))
        ]
        data["documents"] = model.documents(rev.get("id"))
        data["logo"] = model.logo(rev.get("id"))
        return data
    if kind == "bom":
        # the current object is the BOM node itself (a part + revision with
        # quantity/designators/variantIDs); 'list' shows its children
        node = (
            resolved["bom_node"]
            if resolved["bom_node"] is not None
            else model.revision_by_id(resolved["root_revision_id"])
        )
        return node
    if kind == "used-in":
        return model.used_in(resolved["revision"].get("id"))
    raise UsageError("get is not supported here")


# -- set (cmd/set.py) -------------------------------------------------------------


def _bom_parent_and_node(sess):
    """The (parent, node) pair of the current BOM location: the path link
    whose parent is the node above it in the path. UsageError at the BOM
    root — there the current object IS the revision (its attributes are
    set on the revision path), the BOM link attributes live one level
    down. A node with several parents is edited on the link to the PATH
    parent (/bom/<root>/<A>/<B> → the A→B link)."""
    loc, model, ctx = sess.location, sess.model, sess.resolved
    node = ctx.get("bom_node")
    if node is None:
        raise UsageError(
            "the BOM root node has no BOM link attributes to set",
            "cd below the root (…/<root>/<child>) to set quantity, "
            "designators or variants of that link — at the root the "
            "current object is the revision itself",
        )
    parent = ctx.get("bom_root_node")
    parent_id = ctx["root_revision_id"]
    for seg in loc.bom_path[1:-1]:
        parent = model.find_bom_node(parent_id, ctx["variant_id"], seg)
        parent_id = parent.get("id")
    if parent is None or node.get("id") is None:
        raise UsageError(
            "the BOM node has no revision id",
            "the node payload is incomplete — try 'refresh'",
        )
    return parent, node


def _set_revision(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _REV_SUBS), _REV_SUBS, "a revision")
    rev = sess.resolved["revision"]
    payload = {}
    new_tag = None

    if sub in ("rohs", "reach"):
        kv = _kv(rest, ("status", "comment"), sub)
        if not kv:
            raise UsageError(
                "'set %s' needs at least one of status=, comment=" % sub,
                "e.g. set %s status=reviewed_conform comment=checked" % sub,
            )
        status = kv.get("status")
        if status is not None:
            if status not in COMPLIANCE_STATUSES:
                raise UsageError(
                    "invalid status '%s'" % status,
                    "valid: %s" % ", ".join(COMPLIANCE_STATUSES),
                )
            payload[sub + "Status"] = status
        if "comment" in kv:
            payload[sub + "Comment"] = kv["comment"]
        # reviewed_conform/non_conform require a comment - the server
        # enforces that (exit 4 with its message), no client pre-check.
    elif sub == "tag":
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("the revision tag must not be empty")
        if "/" in value:
            raise UsageError(
                "the revision tag must not contain '/'",
                "path-addressing convention (the server rejects it too)",
            )
        payload = {"revisionTag": value}
        new_tag = value
    else:  # status
        value = _single_value(sub, rest)
        if not value.strip():
            raise UsageError("set status needs a name or id")
        status = _find_status(model, value)  # NotFound -> exit 3
        payload = {"statusId": status["id"]}

    # The revision PUT is partial: only the changed keys are sent.
    result = _put_with_confirm(
        sess, "content/versions/%s" % rev.get("id"), payload
    )
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue("%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in payload.items())
    )
    if new_tag is not None:
        new = None
        try:
            new = _rewrite_location(
                sess,
                "/parts/%s/%s/revs/%s"
                % (
                    sess.location.category,
                    sess.location.part_ipn,
                    sanitize_segment(new_tag),
                ),
            )
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    emit(sess, text, json_data=result)


def _set_bom(sess, args):
    model, pal = sess.model, sess.pal
    sub, rest = _subcommand(_normalize(args, _BOM_SUBS), _BOM_SUBS, "a BOM node")
    parent, node = _bom_parent_and_node(sess)
    parent_id = parent.get("id")
    child_id = node.get("id")

    if sub == "qty":
        value = _single_value(sub, rest)
        if not value.strip().isdigit():
            raise UsageError(
                "qty must be an integer", "got '%s'" % value
            )
        qty = int(value)
        if qty < 1:
            raise UsageError(
                "qty must be a positive integer (got %s)" % qty,
                "qty=0 would DELETE the BOM row — use 'remove <node>' "
                "instead",
            )
        # The server preserves the designators when the key is absent and
        # skips the variant processing when variantIDs is null (the key
        # itself must always be present — direct subscript; null, never
        # [], an empty list would delete all variant assignments).
        payload = {
            "parentId": parent_id,
            "quantity": qty,
            "variantIDs": None,
        }
        changes = {"quantity": qty}
    elif sub == "designators":
        value = _single_value(sub, rest)
        # Server semantics: an empty string explicitly clears the column;
        # an absent key would preserve it — so the key is always sent.
        payload = {
            "parentId": parent_id,
            "designators": value,
            "variantIDs": None,
        }
        changes = {"designators": value if value else "(cleared)"}
    else:  # variants
        value = _single_value(sub, rest)
        names = [n.strip() for n in value.split(",") if n.strip()]
        if not names:
            raise UsageError(
                "set variants needs at least one variant name",
                "e.g. set variants=Euro,US — clearing all variant "
                "assignments is not a set operation",
            )
        # Name resolution as in 'assign --variants' (casefolded, global;
        # ambiguity/miss -> exit 3 with candidates). Replace semantics on
        # the server: all current assignments of the node are removed and
        # the resolved ids are assigned.
        payload = {
            "parentId": parent_id,
            "variantIDs": [_resolve_variant(model, n) for n in names],
        }
        changes = {"variantIDs": payload["variantIDs"]}

    result = _put_with_confirm(sess, "content/bom/%s" % child_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = (
        pal.green("updated ")
        + pal.blue(_node_label(node))
        + ": "
        + ", ".join(
            "%s=%s" % (k, ",".join(str(v) for v in val) if isinstance(val, list) else val)
            for k, val in changes.items()
        )
        + pal.dim("  (link %s -> %s)"
                 % (_node_label(parent), _node_label(node)))
    )
    emit(sess, text, json_data=result)


def do_set(sess, args, flags):
    """The `set` hook: change one revision-context attribute. The revision
    itself takes rohs/reach/tag/status; a BOM node takes its link
    attributes (qty/designators/variants); the BOM hard link is not
    settable (cd into the canonical BOM path instead)."""
    kind = sess.location.kind
    if kind == "revision":
        _set_revision(sess, args)
    elif kind == "bom":
        _set_bom(sess, args)
    elif kind == "rev-bom":
        raise UsageError(
            "'set' does not apply to the revision's BOM hard link",
            "cd into the canonical BOM path (/bom/<root>/<child>) and set "
            "qty/designators/variants there",
        )
    else:
        raise UsageError("'set' does not apply to %s locations" % kind)


# -- delete (cmd/delete.py) -------------------------------------------------------


def delete_info(sess, loc, tctx):
    """The `delete` hook (contract §3.2): build the Target for a revision.
    The revision is deleted globally (it belongs to the part, not to a BOM
    edge); when the current location references it the session lands on the
    part (the revs folder is skipped — the old behaviour)."""
    rev = tctx["revision"]
    part = tctx["part"]
    label = "%s/%s" % (part.get("ipn"), rev.get("revisionTag"))
    fallback = None
    if _current_refs_object(sess, rev, "revision"):
        fallback = _part_path(sess.resolved or {})
    return Target(
        "revision",
        "%s/%s" % (_DELETE_ROUTE["revision"], rev["id"]),
        rev["id"],
        label,
        "",
        None,
        fallback,
    )


# -- create (cmd/create.py) ---------------------------------------------------------


def _create_revision(sess, kind, name, ctx, kv):
    model = sess.model
    part = ctx.get("part")
    if part is None:
        raise UsageError(
            "'create revision' needs a part context",
            "create inside a part's revs/ folder "
            "(/parts/<cat>/<ipn>/revs)",
        )
    # The tag IS the target's last segment: a quoted tag keeps its spaces
    # verbatim (R3 Change 4 — `create "Rev. CLI"` stores 'Rev. CLI'); a
    # clean tag follows the sanitized-segment convention ('Rev.-B'). A
    # missing/empty tag is structurally impossible (the target must end
    # with a name segment).
    tag = name

    # User decision 2026-12-28: status default = id 1 (In Progress), the
    # same the plugin uses for its auto revision; status= overrides.
    status_id = 1
    if "status" in kv:
        status = _find_status(model, kv["status"])  # NotFound -> exit 3
        status_id = status["id"]

    payload = {
        "partId": part["id"],
        "statusId": status_id,
        "revisionTag": tag,
    }
    result = _post_json_with_confirm(sess, "content/versions", payload)
    _finish(
        sess,
        "revision",
        "%s/%s" % (part.get("ipn"), tag),
        result,
        rewrite_path="/parts/%s/%s/revs/%s"
        % (
            sanitize_segment(str((ctx.get("category") or {}).get("name"))),
            sanitize_segment(str(part.get("ipn"))),
            _target_segment(tag),
        ),
    )


def do_create(sess, kind, name, ctx, kv):
    """The create hook (dispatched by cmd/create.py): revision.py owns
    the revision kind."""
    if kind.name == "revision":
        return _create_revision(sess, kind, name, ctx, kv)
    raise UsageError(
        "cannot create a %s here" % kind.name,
        "the parent folder decides the kind - see 'create --help' "
        "for the derivation table",
    )