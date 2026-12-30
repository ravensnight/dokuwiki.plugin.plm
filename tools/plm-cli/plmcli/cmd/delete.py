"""The 'delete' command: removes an object at a target path (round 3 R3,
plan 2026-12-29 Change 2 — the delete target form).

    delete <target> [--yes]

The target is a **single-object path**, resolved exactly like a create
target (`join_path` onto the current location, `Location.parse`,
`model.resolve`): the object kind follows from the location kind —
`/parts/<cat>` IS the category, `/parts/<cat>/<ipn>` is the part,
`…/revs/<tag>` the revision, `/masterdata/pcats/<name>` the category
entry, and so on (see the KINDS table). Folder and collection targets are
rejected ('only single objects can be deleted'). A relative target
resolves against the current location; a single-shot run starts at `/`.
Names with spaces are shell-quoted (`delete "/parts/MAN/CLI Test Part"`).

The old kind-token forms (`delete part <ipn>`, `delete [path] <kind>
<segment>`) are gone — the target path carries the kind (hard cut, the
same breaking change as `create` R2). The target is always resolved to
its numeric id first; the delete itself is `DELETE <route>` (the server
answers null).

Because a delete is destructive and irreversible, single-shot runs
require the `--yes` flag (exit 1 with a hint otherwise, checked before
any network round); in the REPL the command confirms with a question
naming the object and any cascade (`Proceed? [y/N]`), which `--yes` also
skips. Bare `delete` (no target) shows the context overview.

Server-side cascade behaviour (verified 2026-12-29 against the plugin
source; SQLite foreign-key enforcement is OFF, so only the explicit PHP
cascades apply):
- part  → all of its revisions are deleted first (PlmMgrParts::delete);
  revisions that root a variant leave a rootless variant row (server
  behaviour, not a CLI fix).
- mpn   → its SPN rows are deleted first (PlmMgrPartManufacturer::delete).
- document → the stored file is removed with the row (PlmMgrDocuments).
- product / company / category / enums → the server does NOT cascade:
  variant rows of a deleted product, MPN/SPN rows referencing a deleted
  company and parts in a deleted category are left behind (server
  behaviour; the CLI warns where the count is known).

After a successful delete: caches are cleared; when the current location
pointed at the deleted object (or below it) the location is rewritten to
a sensible parent ('location now: …', validated, no back-stack push —
frozen §6 AGENTS.md), otherwise the context is refreshed in place.
"""

from dataclasses import dataclass

from ..location import Location, ModelError, join_path, sanitize_segment
from ..session import (
    _delete_with_confirm,
    _refresh_resolved,
    emit,
)
from .command import Command
from .errors import UsageError
from .set import _announce_move, _rewrite_location


# -- the kind table (single source of truth: handlers + help) ------------------


@dataclass(frozen=True)
class Kind:
    name: str
    target: str  # target-path shape (help + bare-delete overview)
    note: str  # cascade / limitation (help)


KINDS = (
    Kind(
        name="part",
        target="/parts/<category>/<ipn>",
        note="deletes all of the part's revisions; a revision that roots a "
        "variant leaves a rootless variant row (server behaviour)",
    ),
    Kind(
        name="revision",
        target="/parts/<category>/<ipn>/revs/<tag>",
        note="deletes only the revision",
    ),
    Kind(
        name="mpn",
        target="/parts/<category>/<ipn>/mparts/<mpn>",
        note="deletes the MPN row and its SPN rows",
    ),
    Kind(
        name="spn",
        target="/parts/<category>/<ipn>/mparts/<mpn>/sparts/<spn>",
        note="deletes only the SPN row",
    ),
    Kind(
        name="product",
        target="/products/<name>",
        note="the server does NOT delete the product's variant rows "
        "(they become orphans)",
    ),
    Kind(
        name="variant",
        target="/products/<name>/<variant>",
        note="deletes only the variant",
    ),
    Kind(
        name="company",
        target="/masterdata/firms/<name>",
        note="the server does NOT delete the MPN/SPN rows referencing the "
        "company",
    ),
    Kind(
        name="company-type",
        target="/masterdata/ctypes/<name>",
        note="the server does NOT re-type the companies of this type",
    ),
    Kind(
        name="category",
        target="/parts/<category>   (also /masterdata/pcats/<name>)",
        note="the server does NOT re-categorise the parts in the category",
    ),
    Kind(
        name="status",
        target="/masterdata/stats/<name>",
        note="deletes the enum row",
    ),
    Kind(
        name="doc-category",
        target="/masterdata/dcats/<name>   (also …/docs/<doc-category>)",
        note="deletes the enum row",
    ),
    Kind(
        name="document",
        target="/parts/<category>/<ipn>/revs/<tag>/docs/<doc-category>/<doc>",
        note="deletes the document row and its stored file",
    ),
)

_KIND_BY_NAME = {k.name: k for k in KINDS}

# The DELETE route per object kind (the documents route is not under
# content/ and carries the revision id as well).
_DELETE_ROUTE = {
    "part": "content/parts",
    "revision": "content/versions",
    "mpn": "content/partmanu",
    "spn": "content/partsup",
    "product": "content/products",
    "variant": "content/variants",
    "company": "content/companies",
    "company-type": "content/companytypes",
    "category": "content/categories",
    "status": "content/status",
    "doc-category": "content/documentcategories",
}

# masterdata-entry subfolder -> the object kind it addresses.
_MD_SUB_KIND = {
    "pcats": "category",
    "firms": "company",
    "ctypes": "company-type",
    "dcats": "doc-category",
    "stats": "status",
}

# Location kinds whose resolved object is a single deletable object.
_OBJECT_LOCATION_KINDS = frozenset(
    [
        "part",
        "revision",
        "mpn",
        "spn",
        "product",
        "variant",
        "category",
        "docs-cat",
        "document",
    ]
)

# Location kinds that are folders / collections (never deletable). Their
# presence here is documentation; the reject is the default (anything not
# resolved to an object kind).


# -- small helpers -------------------------------------------------------------


def _seg(name):
    """Sanitized path segment for a display name (None when not derivable —
    e.g. a name of only whitespace or '/')."""
    try:
        return sanitize_segment(str(name))
    except ModelError:
        return None


def _refs(obj, target):
    """True when two resolved payloads are the same object (by id)."""
    return (
        obj is not None
        and target is not None
        and obj.get("id") is not None
        and obj.get("id") == target.get("id")
    )


def _current_refs_object(sess, obj, kind_name):
    """True when the CURRENT location references the object being deleted —
    it IS the object or hangs below it (so its location must be rewritten
    after the delete). Kind-aware to avoid cross-kind id collisions."""
    cur = sess.resolved or {}
    loc = sess.location
    direct = {
        "part": "part",
        "revision": "revision",
        "mpn": "mpn",
        "spn": "spn",
        "product": "product",
        "variant": "variant",
        "document": "document",
    }
    if kind_name in direct:
        return _refs(cur.get(direct[kind_name]), obj)
    if kind_name == "category":
        if _refs(cur.get("category"), obj):
            return True
        return (
            loc.kind == "masterdata-entry"
            and loc.masterdata_sub == "pcats"
            and _refs(cur.get("md_entry"), obj)
        )
    if kind_name == "doc-category":
        if _refs(cur.get("doc_category"), obj):
            return True
        return (
            loc.kind == "masterdata-entry"
            and loc.masterdata_sub == "dcats"
            and _refs(cur.get("md_entry"), obj)
        )
    # company / company-type / status: an md-entry of the matching subfolder
    sub_for = {"company": "firms", "company-type": "ctypes", "status": "stats"}
    return (
        loc.kind == "masterdata-entry"
        and loc.masterdata_sub == sub_for[kind_name]
        and _refs(cur.get("md_entry"), obj)
    )


def _part_path(cur):
    """'/parts/<cat>/<ipn>' from a resolved context (None when the context
    carries no category/part)."""
    cat, part = cur.get("category"), cur.get("part")
    if cat is None or part is None:
        return None
    c, i = _seg(cat.get("name")), _seg(part.get("ipn"))
    if not c or not i:
        return None
    return "/parts/%s/%s" % (c, i)


# -- the delete target ----------------------------------------------------------


@dataclass
class Target:
    kind_name: str  # object kind (messages / json)
    delete_path: str  # the DELETE route (content/<view>/<id> or documents/<rev>/<doc>)
    id: object
    label: str
    prompt_suffix: str = ""  # appended to the REPL question (cascade note)
    note: str = None  # success-message addendum (dim)
    fallback_path: str = None  # location rewrite after the delete


# -- the kind handlers ----------------------------------------------------------
# Each handler receives the resolved target location + context and builds the
# Target. The object comes from the target context (model.resolve already
# resolved it, NotFound -> exit 3); the cascade counts and the fallback
# rewrite are computed here.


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
        c = _seg(cat.get("name"))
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


def _delete_revision(sess, loc, tctx):
    model = sess.model
    rev = tctx["revision"]
    part = tctx["part"]
    label = "%s/%s" % (part.get("ipn"), rev.get("revisionTag"))
    fallback = None
    if _current_refs_object(sess, rev, "revision"):
        # land on the part (skip the revs folder — the old behaviour)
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


def _delete_product(sess, loc, tctx):
    model = sess.model
    product = tctx["product"]
    vcount = len(model.variants_for_product(product["id"]))
    suffix = ""
    note = None
    if vcount:
        suffix = " — this does NOT delete its %d variant row(s) " \
                 "(server behaviour)" % vcount
        note = "%d variant row(s) were left behind (server behaviour)" % vcount

    fallback = None
    if _current_refs_object(sess, product, "product"):
        fallback = "/products"
    return Target(
        "product",
        "%s/%s" % (_DELETE_ROUTE["product"], product["id"]),
        product["id"],
        str(product.get("name") or ""),
        suffix,
        note,
        fallback,
    )


def _delete_variant(sess, loc, tctx):
    variant = tctx["variant"]
    product = tctx["product"]
    fallback = None
    if _current_refs_object(sess, variant, "variant"):
        p = _seg(product.get("name"))
        fallback = "/products/%s" % p if p else None
    return Target(
        "variant",
        "%s/%s" % (_DELETE_ROUTE["variant"], variant["id"]),
        variant["id"],
        "%s/%s" % (product.get("name"), variant.get("name")),
        "",
        None,
        fallback,
    )


def _delete_document(sess, loc, tctx):
    doc = tctx["document"]
    rev = tctx["revision"]
    # the documents route carries the revision id and is not under content/
    delete_path = "documents/%s/%s" % (rev["id"], doc["id"])
    fallback = None
    if _current_refs_object(sess, doc, "document"):
        # a document has no children: the current location IS the document,
        # its parent is the docs-cat folder.
        fallback = sess.location.parent().path
    return Target(
        "document",
        delete_path,
        doc["id"],
        str(doc.get("fileName") or ""),
        "",
        None,
        fallback,
    )


def _delete_enum(sess, loc, tctx, kind_name):
    """The master-data enums (category, company, company-type, status,
    doc-category): the object is the resolved md-entry (or the category /
    doc-category payload when addressed through the parts tree)."""
    if kind_name == "category" and loc.kind == "category":
        obj = tctx["category"]
    elif kind_name == "doc-category" and loc.kind == "docs-cat":
        obj = tctx["doc_category"]
    else:
        obj = tctx["md_entry"]

    fallback = None
    if _current_refs_object(sess, obj, kind_name):
        if kind_name == "category":
            fallback = (
                "/masterdata/pcats"
                if sess.location.kind == "masterdata-entry"
                else "/parts"
            )
        elif kind_name == "doc-category":
            if sess.location.kind == "masterdata-entry":
                fallback = "/masterdata/dcats"
            elif sess.location.kind == "document":
                # the docs-cat folder dies with the category too - move up
                # to the revision's docs folder (the grandparent).
                fallback = sess.location.parent().parent().path
            else:  # the docs-cat folder itself
                fallback = sess.location.parent().path
        else:
            # company / company-type / status: back to the subfolder
            fallback = "/masterdata/%s" % sess.location.masterdata_sub

    return Target(
        kind_name,
        "%s/%s" % (_DELETE_ROUTE[kind_name], obj["id"]),
        obj["id"],
        str(obj.get("name") or ""),
        "",
        None,
        fallback,
    )


# -- dispatch ------------------------------------------------------------------


_HANDLERS = {
    "part": _delete_part,
    "revision": _delete_revision,
    "mpn": _delete_mpn,
    "spn": _delete_spn,
    "product": _delete_product,
    "variant": _delete_variant,
    "document": _delete_document,
}


def _delete_kind_for(loc):
    """The deletable object kind a resolved target location addresses, or
    None when it is a folder / collection."""
    kind = loc.kind
    if kind in _OBJECT_LOCATION_KINDS:
        if kind == "category":
            return "category"
        if kind == "docs-cat":
            return "doc-category"
        return kind  # part, revision, mpn, spn, product, variant, document
    if kind == "masterdata-entry":
        return _MD_SUB_KIND.get(loc.masterdata_sub)
    return None


def _enum_handler(kind_name):
    """Build a handler closure for an enum kind (the signature differs from
    the object handlers: it needs the kind name)."""

    def handler(sess, loc, tctx):
        return _delete_enum(sess, loc, tctx, kind_name)

    return handler


_HANDLERS.update(
    {
        name: _enum_handler(name)
        for name in ("category", "company", "company-type", "status", "doc-category")
    }
)


def _show_context_overview(sess):
    """Bare `delete`: what is deletable from the current location — the
    object you stand on (when it is one) plus the full target-shape table
    (mirrors bare `create`)."""
    pal = sess.pal
    loc = sess.location
    lines = []
    cur_kind = _delete_kind_for(loc) if loc.kind != "root" else None
    if cur_kind is not None and sess.resolved:
        # the current location is itself a deletable object
        kind = _KIND_BY_NAME[cur_kind]
        lines.append(pal.bold("delete at %s:" % loc.path))
        lines.append("  " + pal.blue("delete %s" % loc.path))
        lines.append("      " + pal.dim("(%s)" % kind.note))
        lines.append("")
    lines.append(pal.bold("deletable object kinds (targets resolve against here):"))
    for kind in KINDS:
        lines.append("  %-13s %s" % (kind.name, kind.target))
    lines.append("")
    lines.append(
        pal.dim(
            "delete <target> — quote names with spaces; single-shot needs "
            "--yes; 'help delete' for the cascade notes"
        )
    )
    emit(
        sess,
        "\n".join(lines),
        json_data={
            "location": loc.path,
            "current_kind": cur_kind,
            "kinds": [
                {"kind": k.name, "target": k.target, "note": k.note}
                for k in KINDS
            ],
        },
    )


def _help_detail():
    """Static `help delete` detail, generated from the KINDS table (it can
    never drift from the implementation)."""
    lines = [
        "Deletes the single object at <target> — a path resolved like a "
        "create target (relative to the current location; a single-shot "
        "run starts at /). The object kind follows from the path; folder "
        "and collection targets are rejected ('only single objects can be "
        "deleted'). Quote names with spaces: delete \"/parts/MAN/CLI Test "
        "Part\". The target is resolved first (exit 3 with candidates on a "
        "name miss); single-shot runs require --yes (a delete is "
        "irreversible), the REPL confirms with 'Proceed? [y/N]'. Bare "
        "'delete' shows the context overview.",
    ]
    for kind in KINDS:
        lines.append("")
        lines.append("  " + kind.name)
        lines.append("    target: " + kind.target)
        lines.append("    note: " + kind.note)
    lines.append("")
    lines.append(
        "Server cascades (verified): a part delete removes all of its "
        "revisions; an MPN delete removes its SPN rows; a document delete "
        "removes the stored file. The server does NOT cascade otherwise "
        "(SQLite FK enforcement is off): variant rows of a deleted product, "
        "MPN/SPN rows referencing a deleted company and parts in a deleted "
        "category are left behind. Deleting the object of the current "
        "location (or one below it) moves you to a parent ('location now: …')."
    )
    return "\n".join(lines)


def cmd_delete(sess, args, flags):
    # 1. bare delete -> context overview (like bare create)
    if not args:
        _show_context_overview(sess)
        return

    # 2. exactly one target path (names with spaces are shell-quoted)
    if len(args) > 1:
        raise UsageError(
            "delete takes exactly one target path",
            "quote names with spaces, e.g. "
            "delete \"/parts/MAN/CLI Test Part\" --yes",
        )
    target = args[0]

    # 3. --yes gate BEFORE the location resolution: a single-shot delete
    #    without --yes fails on the flag, never on the (possibly
    #    unreachable) server.
    confirmed = bool(flags.get("yes"))
    if sess.confirm is None and not confirmed:
        raise UsageError(
            "delete is destructive — single-shot needs --yes",
            "e.g. plm delete /parts/<category>/<ipn> --yes",
        )

    # 4. join onto the current location; the target must parse to a location
    joined = join_path(sess.location.path, target)
    try:
        tloc = Location.parse(joined)
    except ModelError as exc:
        raise UsageError(str(exc))

    # 5. resolve the target (NotFound -> exit 3); a folder / collection is
    #    not deletable
    tctx = sess.model.resolve(tloc)
    kind_name = _delete_kind_for(tloc)
    if kind_name is None:
        raise UsageError(
            "only single objects can be deleted",
            "'%s' is a folder or collection (kind '%s') — target one object "
            "(see 'help delete' for the target shapes)" % (tloc.path, tloc.kind),
        )

    # 6. build the Target and delete
    tgt = _HANDLERS[kind_name](sess, tloc, tctx)

    prompt = None
    if sess.confirm is not None and not confirmed:
        prompt = "delete %s '%s' (id %s)%s?" % (
            kind_name,
            tgt.label,
            tgt.id,
            tgt.prompt_suffix,
        )

    _delete_with_confirm(sess, tgt.delete_path, prompt)

    # -- post-delete finish (frozen §6: caches + context/rewrite + output) --
    model, pal = sess.model, sess.pal
    model.client.clear_caches()

    text = pal.green("deleted %s " % kind_name) + pal.blue("'%s'" % tgt.label)
    text += pal.dim(" (id %s)" % tgt.id)
    if tgt.note:
        text += "\n" + pal.dim(tgt.note)

    if tgt.fallback_path is not None:
        try:
            new = _rewrite_location(sess, tgt.fallback_path)
        except ModelError:
            new = None
        text = _announce_move(text, pal, new)
    else:
        _refresh_resolved(sess)

    emit(
        sess,
        text,
        json_data={
            "kind": kind_name,
            "id": tgt.id,
            "label": tgt.label,
            "note": tgt.note,
        },
    )


COMMANDS = [
    Command(
        name="delete",
        handler=cmd_delete,
        description="delete the single object at a target path - part, "
        "revision, product, variant, company, MPN/SPN, master-data entry "
        "or document (single-shot: --yes)",
        usage="delete <target> [--yes]",
        write=True,
        context="any",
        flags=(("yes", False, False),),
        example=(
            "delete /parts/ELP/ELP-R10k-0805-0.125W --yes  ·  "
            "delete '/parts/MAN/CLI Test Part'  ·  "
            "delete /masterdata/pcats/RES --yes"
        ),
        detail=_help_detail(),
    ),
]