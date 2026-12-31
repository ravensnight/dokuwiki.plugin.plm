"""The revision context (plan 2026-12-30 `plm-cli-unified-revision-contexts`
Phase A commit 2; Phase B commit 3 unifies it across the trees).

One module per object type; this one owns the **revision** object wherever
it appears — one object, one behaviour in EVERY tree (plan §2.1/§2.4):

    kind `revision`  the revision itself, in the parts tree
                     (/parts/<cat>/<ipn>/revs/<tag>), under /bom
                     (/bom/<seg>) and under a product tree
                     (/products/<name>/<variant>/<seg>) — and on an EDGE
                     node (`<parent>/assigned/<seg>` /
                     `<child>/used-in/<seg>`, `resolved["edge"]` set)
    kind `assigned`  the BOM-children folder of a revision
    kind `candidates` the candidate-revisions folder of a revision
                     (the `assign` candidate set; a leaf — no children)
    kind `used-in`   the reverse-BOM (parent) folder of a revision

The old kinds `bom` and `rev-bom` are gone (hard cut): a BOM node is a
`revision` with an edge context, its children live at `assigned`, the
`<tag>/bom` hard link raises the ModelError from location.py. The
`<rev>/part` hard link is kind `rev-part` and lives in part.py (it IS the
part object).

The hooks map to the plan §3.2 contract:

    list_content(sess, long)   # the `list` renderer for this context's kinds
    current_json(sess)         # the `get` data object (cmd/get.py renders it)
    do_set(sess, fields, flags)  # the `set` handler (fields: dict[str, str],
                                 # parsed + roughly validated by cmd/set.py;
                                 # rev fields everywhere, edge fields only
                                 # with an edge context)
    delete_info(sess, loc, tctx)  # the `delete` Target (contract: delete_info)

Import rules (AGENTS.md §3.1): `..session` names only from above the
registry-assembly line; `..model`/`..location`/`..display`/`cmd.errors`
are fine; never a `cmd/` module except the self-contained `cmd.errors`;
cross-context helpers come from `.shared`.
"""

import os

from ..display import kv_table, qty_text, render_table
from ..fields import EDGE_FIELDS
from ..location import ModelError, composite_segment, path_segment, quote_segment
from ..session import (
    COMPLIANCE_STATUSES,
    _cat_name,
    _post_json_with_confirm,
    _post_with_confirm,
    _put_with_confirm,
    _refresh_resolved,
    _size,
    _status_name,
    emit,
)
from ..cmd.errors import UsageError
from .shared import (
    Target,
    _DELETE_ROUTE,
    _announce_set_move,
    _bom_target_path,
    _current_refs_object,
    _emit_listing,
    _find_status,
    _finish,
    _node_label,
    _part_path,
    _resolve_variant,
    _seg,
    _target_segment,
)


# -- list (cmd/list.py) ----------------------------------------------------------


def _revision_subfolders(sess):
    """The sub-path vocabulary under a revision node (plan 2026-12-30 §2.1):
    `assigned/`, `used-in/`, `docs/` and the `part` hard link, with their
    counts. Returns [(name, contents), ...]."""
    model = sess.model
    rev_id = model.current_revision_id(sess.resolved)
    children = model.bom_children(rev_id)
    docs = model.documents(rev_id)
    used = model.used_in(rev_id)
    return [
        (
            "assigned/",
            "%d parts" % len(children)
            if children
            else "0 parts (no BOM children)",
        ),
        # one cached API call (content/bom?parentId=) for the count
        ("candidates/", "%d candidate(s)" % len(model.assignable(rev_id))),
        (
            "used-in/",
            "%d parent BOM(s)" % len(used)
            if used
            else "0 parent BOMs",
        ),
        ("docs/", "%d document(s)" % len(docs)),
        ("part", "hard link to the part"),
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
    if ctx["edge"] is not None:
        # edge node: the link attributes of exactly this parent->child link
        link = ctx["edge"]["link"]
        kv.append(
            (
                "link",
                "qty=%s, designators=%s"
                % (
                    link["quantity"] if link["quantity"] is not None else "-",
                    link["designators"] or "-",
                ),
            )
        )
    subs = _revision_subfolders(sess)
    names = [name for name, _count in subs]
    rows = [[pal.for_kind("folder", name), count] for name, count in subs]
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


def _list_assigned(sess, long):
    """The `assigned` folder: the BOM children of the current revision
    (the tree's variant filter passes through)."""
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    rev = model.revision_context(ctx)
    parent_id = rev.get("id")
    variant_id = ctx["variant_id"]
    children = model.bom_children(parent_id, variant_id)
    names = [_seg(c) for c in children]
    rows = [
        [
            pal.for_kind("revision", quote_segment(_seg(c))),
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
            "node": rev,
            "children": children,
            "variantId": variant_id,
        },
        footer=footer,
        empty="no BOM children",
        prefix=pal.bold(
            "%s  (%s)" % (rev.get("part_ipn") or "?", rev.get("revisionTag") or "?")
        ),
    )


def _list_candidates(sess, long):
    """The `candidates` folder: the revisions assignable to the current
    revision (the same candidate set `assign` resolves against — the
    server excludes ancestors + self). Moved 1:1 from the old
    `list assignable` special mode (cmd/list.py, folder renamed
    2026-12-30); the output is byte-identical (`long` deliberately does
    not change it)."""
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    if not sess.location.in_revision:
        raise UsageError(
            "list candidates needs a revision context",
            "cd into a revision first (/parts/<cat>/<ipn>/revs/<tag>, "
            "/bom/<seg>, a product tree root, <rev>/assigned or "
            "<rev>/used-in)",
        )
    parent_id = model.current_revision_id(ctx)
    rows = model.assignable(parent_id)
    table = [
        [
            pal.for_kind("revision", quote_segment(_seg(c))),
            c.get("part_ipn") or "?",
            c.get("revisionTag") or "?",
            _cat_name(model, c.get("part_categoryId")),
            qty_text(pal, c.get("quantity")) or pal.dim("-"),
            c.get("designators") or pal.dim("-"),
            ", ".join(model.variant_labels(c.get("variantIDs"))) or pal.dim("-  (all variants)"),
        ]
        for c in rows
    ]
    emit(
        sess,
        render_table(
            pal,
            ["SEGMENT", "IPN", "TAG", "CATEGORY", "QTY", "DESIGNATORS", "VARIANTS"],
            table,
        )
        + "\n"
        + pal.dim(
            "%d assignable revision(s) (ancestors + this node are excluded "
            "server-side); QTY/DESIGNATORS are set when already assigned; "
            "empty VARIANTS = all variants"
            % len(rows)
        ),
        json_data=rows,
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
    # der (kanonische, rohe) Vollpfad, nicht ein lokaler Name.
    targets = [_bom_target_path(model, p) for p in parents]
    names = targets
    rows = [
        [
            pal.for_kind("revision", quote_segment(targets[i])),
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
        footer="the target paths are cd-able (canonical, raw); "
        "'- ' in VARIANTS = all variants",
    )


def list_content(sess, long):
    """The `list` hook: render the current revision-context location
    (revision / edge node -> subfolders, assigned/ -> children,
    candidates/ -> candidates, used-in/ -> parents)."""
    kind = sess.location.kind
    if kind == "revision":
        _list_revision(sess, long)
    elif kind == "assigned":
        _list_assigned(sess, long)
    elif kind == "candidates":
        _list_candidates(sess, long)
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
    if kind in ("revision", "assigned", "candidates"):
        # the same unified revision object in every tree (plan §2.4); on an
        # edge node the link attributes ride along (plan §2.3)
        rev = resolved["revision"]
        manufs = model.part_manufacturers(rev.get("part_id"))
        data = dict(rev)
        data["manufacturers"] = manufs
        data["suppliers"] = [
            s for m in manufs for s in model.mpn_suppliers(m.get("id"))
        ]
        data["documents"] = model.documents(rev.get("id"))
        data["logo"] = model.logo(rev.get("id"))
        if resolved["edge"] is not None:
            link = resolved["edge"]["link"]
            data["quantity"] = link["quantity"]
            data["designators"] = link["designators"]
            data["variantIDs"] = link["variantIDs"]
        return data
    if kind == "used-in":
        return model.used_in(resolved["revision"].get("id"))
    raise UsageError("get is not supported here")


# -- set (cmd/set.py) -------------------------------------------------------------


def _rev_path_with_tag(sess, new_tag):
    """The canonical path of the current revision after a tag change: the
    tree base (the part's revs/ folder, /bom, /products/<name>/<variant>)
    plus the revision's own segment with the new tag, plus the edge chain
    below an edge node with its LAST step's segment carrying the new tag.
    Segment forms: the parts tree addresses a revision by its BARE tag
    (rev_ref); the bom/product trees and every edge step use the composite
    <ipn> - <tag>. Below an edge chain the revision's own segment (root_seg
    in the bom/product trees, rev_ref in the parts tree) sits between the
    base and the chain — it belongs to an ancestor revision and is not
    changed by the tag change."""
    loc = sess.location
    head = loc.segments[0] if loc.segments else ""
    ipn = str(sess.resolved["revision"].get("part_ipn") or "")
    if loc.edge_steps:
        # every edge-step segment is the composite <ipn> - <tag> (in ALL
        # trees); the replaced LAST one is the current revision's
        new_seg = composite_segment(ipn, new_tag)
    elif head == "parts":
        # the revision's own segment in the parts tree is the BARE tag
        new_seg = path_segment(new_tag)
    else:
        # ... and a composite <ipn> - <tag> in the bom/product trees
        new_seg = composite_segment(ipn, new_tag)
    if head == "parts":
        base = "/parts/%s/%s/revs" % (loc.category, loc.part_ipn)
        own = loc.rev_ref
    elif head == "bom":
        base = "/bom"
        own = loc.root_seg
    else:
        base = "/products/%s/%s" % (loc.product_name, loc.variant_name)
        own = loc.root_seg
    if loc.edge_steps:
        chain = []
        last = len(loc.edge_steps) - 1
        for i, (direction, seg) in enumerate(loc.edge_steps):
            chain.append(direction)
            chain.append(new_seg if i == last else seg)
        return "/".join([base, own] + chain)
    return "/".join([base, new_seg])


def _set_revision_logo(sess, rev, value):
    """`set logo=<file>`: upload/replace the revision logo image.

    The one revision write that is NOT a content/revs PUT: a
    multipart POST logo/<id> (field `file`). The server replaces an
    existing logo on re-upload — there is no in-place edit. It cannot be
    combined with other fields (do_set enforces that)."""
    if not value.strip():
        raise UsageError("the logo path must not be empty")
    if not os.path.isfile(value):
        raise UsageError("file not found: %s" % value)
    display = os.path.basename(value)
    result = _post_with_confirm(
        sess, "logo/%s" % rev.get("id"), value, None, display
    )
    sess.model.client.clear_caches()
    _refresh_resolved(sess)
    text = (
        sess.pal.green("uploaded logo for ")
        + sess.pal.blue("%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag")))
        + sess.pal.dim("  %s, %s" % (display, _size(result.get("size"))))
    )
    emit(sess, text, json_data=result)


def _revision_payload(sess, kv):
    """Build the partial content/revs PUT payload from the revision fields
    (plan 2026-12-31 set-fields — no more per-field subcommands: only the
    given keys ride along). Returns (payload, new_tag); new_tag is the
    renamed tag or None. Fine validation per AGENTS.md §6: the tag must be
    non-empty and '/'-free (path-addressing convention, the server rejects
    it too); status resolves to its id via _find_status (unknown → exit 3);
    the compliance statuses are the server enum — reviewed_conform/
    non_conform require a comment, but the SERVER enforces that (exit 4
    with its message), no client pre-check. An empty comment value clears
    the comment column."""
    model = sess.model
    payload = {}
    new_tag = None
    if "revisionTag" in kv:
        value = kv["revisionTag"]
        if not value.strip():
            raise UsageError("the revision tag must not be empty")
        if "/" in value:
            raise UsageError(
                "the revision tag must not contain '/'",
                "path-addressing convention (the server rejects it too)",
            )
        payload["revisionTag"] = value
        new_tag = value
    if "status" in kv:
        value = kv["status"]
        if not value.strip():
            raise UsageError("set status needs a name or id")
        status = _find_status(model, value)  # NotFound -> exit 3
        payload["statusId"] = status["id"]
    for key in ("rohsStatus", "reachStatus"):
        if key in kv:
            if kv[key] not in COMPLIANCE_STATUSES:
                raise UsageError(
                    "invalid %s '%s'" % (key, kv[key]),
                    "valid: %s" % ", ".join(COMPLIANCE_STATUSES),
                )
            payload[key] = kv[key]
    for key in ("rohsComment", "reachComment"):
        if key in kv:
            payload[key] = kv[key]
    return payload, new_tag


def _set_revision(sess, built):
    """Write the built revision payload (ONE partial PUT content/revs/<id>;
    the builder is _revision_payload) and announce it — rename-aware via
    _announce_set_move."""
    model, pal = sess.model, sess.pal
    rev = sess.resolved["revision"]
    payload, new_tag = built
    # The revision PUT is partial: only the changed keys are sent.
    result = _put_with_confirm(
        sess, "content/revs/%s" % rev.get("id"), payload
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
        # peek-aware: in target mode (`set <target> …`) the session stays
        # put and only the new path is reported (plan 2026-12-31 §3.2).
        # The derivation may fail (a tag of '.'/'..'/'/'-carrying name is
        # not a usable path segment) — the write itself already succeeded.
        try:
            derived = _rev_path_with_tag(sess, new_tag)
        except ModelError:
            derived = None
        text = _announce_set_move(sess, text, derived)
    emit(sess, text, json_data=result)


def _edge_payload(sess, kv):
    """Build the content/bom/<childId> PUT payload from the edge fields
    (quantity/designators/variantIDs — the field names `get` reads since
    plan 2026-12-31 set-fields). They edit the BOM link of the unique edge
    the location stands on (`resolved["edge"]` — plan 2026-12-30 §2.5):
    the old "path parent" rule is gone, the edge IS the link. Validation
    only — no write (do_set builds both payloads up front so a bad value
    aborts BEFORE any write). Returns (payload, changes, parent_id,
    child_id)."""
    model = sess.model
    edge = sess.resolved["edge"]
    parent_id = edge["parent_id"]
    child_id = edge["child_id"]
    # The variantIDs key must ALWAYS be present (the server reads it via
    # direct subscript): null = keep the current assignments, never []
    # (an empty list would delete all variant assignments of the node).
    # The server preserves the designators when their key is absent.
    payload = {"parentId": parent_id, "variantIDs": None}
    changes = {}
    if "quantity" in kv:
        value = kv["quantity"]
        if not value.strip().isdigit():
            raise UsageError(
                "quantity must be an integer", "got '%s'" % value
            )
        qty = int(value)
        if qty < 1:
            raise UsageError(
                "quantity must be a positive integer (got %s)" % qty,
                "quantity=0 would DELETE the BOM row — use 'remove <node>' "
                "instead",
            )
        payload["quantity"] = qty
        changes["quantity"] = qty
    if "designators" in kv:
        value = kv["designators"]
        # Server semantics: an empty string explicitly clears the column;
        # an absent key would preserve it — so the key is always sent.
        payload["designators"] = value
        changes["designators"] = value if value else "(cleared)"
    if "variantIDs" in kv:
        names = [n.strip() for n in kv["variantIDs"].split(",") if n.strip()]
        if not names:
            raise UsageError(
                "set variantIDs needs at least one variant name",
                "e.g. set variantIDs=Euro,US — clearing all variant "
                "assignments is not a set operation",
            )
        # Name resolution as in 'assign --variants' (casefolded, global;
        # ambiguity/miss -> exit 3 with candidates). Replace semantics on
        # the server: all current assignments of the node are removed and
        # the resolved ids are assigned.
        payload["variantIDs"] = [_resolve_variant(model, n) for n in names]
        changes["variantIDs"] = payload["variantIDs"]
    return payload, changes, parent_id, child_id


def _put_edge(sess, built):
    """Write the built edge payload (one PUT content/bom/<childId>) and
    announce it with the link context."""
    model, pal = sess.model, sess.pal
    payload, changes, parent_id, child_id = built
    result = _put_with_confirm(sess, "content/bom/%s" % child_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    child = model.revision_by_id(child_id)
    parent = model.revision_by_id(parent_id)
    text = (
        pal.green("updated ")
        + pal.blue(_node_label(child))
        + ": "
        + ", ".join(
            "%s=%s" % (k, ",".join(str(v) for v in val) if isinstance(val, list) else val)
            for k, val in changes.items()
        )
        + pal.dim("  (link %s -> %s)"
                 % (_node_label(parent), _node_label(child)))
    )
    emit(sess, text, json_data=result)


def do_set(sess, fields, flags):
    """The `set` hook (contract: `do_set(sess, fields, flags)`, fields a
    dict parsed + roughly validated by cmd/set.py — plan 2026-12-31
    set-fields): the revision fields (revisionTag/status/rohsStatus/
    rohsComment/reachStatus/reachComment/logo) work on EVERY revision node
    (any tree, with or without an edge context); the edge fields
    (quantity/designators/variantIDs) additionally only where the location
    resolves an edge (`resolved["edge"]` set).

    One payload per endpoint: the revision fields ride in one partial
    PUT content/revs/<id>, the edge fields in one PUT content/bom/
    <childId> — an edge node with both field families therefore does TWO
    PUTs, each with its own REPL confirm (deliberately explicit). Both
    payloads are built BEFORE any write, so a validation error (bad
    status, quantity=0, unknown variant name, ...) aborts before the
    first write. `logo=<file>` is the one standalone multipart write and
    cannot be combined with other fields."""
    kind = sess.location.kind
    if kind != "revision":
        raise UsageError(
            "'set' does not apply to the %s folder" % kind,
            "cd into the revision itself or an edge node "
            "(<rev>/assigned/<child>) to set attributes",
        )
    rev = sess.resolved["revision"]
    rev_fields = {k: v for k, v in fields.items() if k not in EDGE_FIELDS}
    edge_fields = {k: v for k, v in fields.items() if k in EDGE_FIELDS}
    if edge_fields and sess.resolved["edge"] is None:
        raise UsageError(
            "the fields %s edit the BOM link — they need an edge context"
            % ", ".join(sorted(edge_fields)),
            "cd into <parent>/assigned/<child> (or <child>/used-in/<parent>) "
            "to set them",
        )
    if "logo" in rev_fields:
        if len(rev_fields) > 1 or edge_fields:
            raise UsageError(
                "logo cannot be combined with other fields",
                "set logo=<file> is a standalone multipart upload "
                "(re-uploading replaces the current logo)",
            )
        _set_revision_logo(sess, rev, rev_fields["logo"])
        return
    rev_built = _revision_payload(sess, rev_fields) if rev_fields else None
    edge_built = _edge_payload(sess, edge_fields) if edge_fields else None
    if rev_built is not None:
        _set_revision(sess, rev_built)
    if edge_built is not None:
        _put_edge(sess, edge_built)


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
    suffix = ""
    if (tctx or {}).get("edge") is not None:
        # the TARGET stands on an edge: the whole revision goes, not just
        # the link (the edge context belongs to the target resolution,
        # not to the current location)
        suffix = (
            " (this target is an edge - the WHOLE revision is deleted, not "
            "just the link; 'remove <node>' from the parent detaches the "
            "link instead)"
        )
    return Target(
        "revision",
        "%s/%s" % (_DELETE_ROUTE["revision"], rev["id"]),
        rev["id"],
        label,
        suffix,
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
    # The tag IS the target's last segment, taken verbatim (RAW since
    # the 2026-12-31 hard cut — `create "Rev. CLI"` stores 'Rev. CLI',
    # `create Rev.\ B` stores 'Rev. B'; blank-carrying tags are quoted
    # or backslash-escaped at the shell). A missing/empty tag is
    # structurally impossible (the target must end with a name segment).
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
    result = _post_json_with_confirm(sess, "content/revs", payload)
    _finish(
        sess,
        "revision",
        "%s/%s" % (part.get("ipn"), tag),
        result,
        rewrite_path="/parts/%s/%s/revs/%s"
        % (
            path_segment(str((ctx.get("category") or {}).get("name"))),
            path_segment(str(part.get("ipn"))),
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