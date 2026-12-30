"""The 'list'/'ls'/'dir' command: the contents of the current location.

Per-location listings (round 2, plan 'Commands (Sequence 2)'), reworked
in round 5 (plan 'list-rework'): the standard listing is the plain list
of cd-able targets at the current location (one name per line); `-l` /
`--long` adds the detail table (first column NAME = the cd-able target
name, never the full path) plus the KV summary where the context has
one. `list **` (recursive, the only supported wildcard) and
`list assignable` are special modes with their own fixed output.
"""

from .. import contexts
from ..session import (
    _cat_name,
    _size,
    emit,
)
from ..display import qty_text, render_table
from .command import Command
from .errors import UsageError
from ..location import (
    UNCAT,
    composite_segment,
    sanitize_segment,
)


# -- shared helpers ------------------------------------------------------------
# (The per-kind listings, `MD_SUB_DESC` and `_emit_listing` live in the
# context modules and contexts/shared.py — plan 2026-12-30 Phase A; only
# the two special modes below and their `_seg` helper stay here.)


def _seg(node):
    """The composite BOM-node segment of a revision-like node (sanitized)."""
    return composite_segment(
        str(node.get("part_ipn") or ""), str(node.get("revisionTag") or "")
    )


# -- special modes -------------------------------------------------------------


def _list_recursive(sess):
    pal, model = sess.pal, sess.model
    loc = sess.location
    if loc.kind == "parts":
        parts = model.parts()
        rows = []
        for p in sorted(
            parts,
            key=lambda p: (
                str(_cat_name(model, p.get("categoryId")) or UNCAT).casefold(),
                str(p.get("ipn") or "").casefold(),
            ),
        ):
            cat_name = _cat_name(model, p.get("categoryId")) or UNCAT
            rows.append(
                [
                    "1",
                    pal.blue(
                        "/parts/%s/%s"
                        % (sanitize_segment(cat_name), p.get("ipn"))
                    ),
                    cat_name,
                    p.get("ipn") or "",
                    p.get("description") or "",
                ]
            )
        emit(
            sess,
            render_table(pal, ["LEVEL", "PATH", "CATEGORY", "IPN", "DESCRIPTION"], rows)
            if rows
            else pal.dim("no parts"),
            json_data=[
                {"category": _cat_name(model, p.get("categoryId")) or UNCAT, "ipn": p.get("ipn"), "description": p.get("description")}
                for p in parts
            ],
        )
        return
    if loc.kind in ("revision", "docs"):
        rev_id = model.current_revision_id(sess.resolved)
        docs = model.documents(rev_id)
        rows = []
        for d in sorted(
            docs,
            key=lambda d: (
                d.get("categoryId") is None,
                str(d.get("fileName") or "").casefold(),
            ),
        ):
            cat = model.find_doc_category(
                UNCAT if d.get("categoryId") is None else str(d.get("categoryId"))
            )
            cat_name = cat.get("name") if cat else UNCAT
            rows.append(
                [
                    "1",
                    pal.blue(
                        "docs/%s/%s"
                        % (
                            UNCAT if d.get("categoryId") is None else sanitize_segment(cat_name),
                            sanitize_segment(str(d.get("fileName") or "")),
                        )
                    ),
                    cat_name,
                    d.get("fileName") or "?",
                    _size(d.get("size")),
                ]
            )
        emit(
            sess,
            render_table(pal, ["LEVEL", "PATH", "CATEGORY", "FILE", "SIZE"], rows)
            if rows
            else pal.dim("no documents"),
            json_data=[
                {
                    "category": (model.find_doc_category(UNCAT if d.get("categoryId") is None else str(d.get("categoryId"))) or {}).get("name") or UNCAT,
                    "fileName": d.get("fileName"),
                    "size": d.get("size"),
                }
                for d in docs
            ],
        )
        return
    raise UsageError(
        "list ** is only supported in the /parts workspace and under a "
        "revision's docs/",
        "cd to /parts or to .../docs first",
    )


def _list_assignable(sess):
    pal, model, ctx = sess.pal, sess.model, sess.resolved
    if not sess.location.in_revision:
        raise UsageError(
            "list assignable needs a revision context",
            "cd into a revision first (/parts/<cat>/<ipn>/revs/<tag>, "
            "/bom/<seg>, a product tree root, <rev>/assigned or "
            "<rev>/used-in)",
        )
    parent_id = model.current_revision_id(ctx)
    rows = model.assignable(parent_id)
    table = [
        [
            pal.blue(_seg(c)),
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


# -- dispatch -------------------------------------------------------------------


def cmd_list(sess, args, flags):
    long = bool(flags.get("long"))
    if args:
        if args == ["**"]:
            _list_recursive(sess)
            return
        if args == ["assignable"]:
            _list_assignable(sess)
            return
        raise UsageError(
            "list takes no arguments (except '**' or 'assignable')"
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
    if kind in ("revision", "assigned", "assignable", "used-in"):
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
        usage="list | list -l | list ** | list assignable",
        flags=(("long", False, False, "l"),),
        path_first=True,
        example="list  ...  list -l  ...  list /bom  ...  list **  ...  list assignable",
        detail=(
            "The contents of the current location. Standard mode: the plain "
            "list of cd-able targets at the location (one name per line - "
            "details via 'get'). '-l'/'--long' adds the detail table (first "
            "column NAME is the cd-able target name, never the full path) "
            "plus the summary of the current object. Contexts: the "
            "workspaces at the root, categories/parts (mparts/, revs/)/"
            "revisions in any tree (a revision shows its subfolders "
            "assigned/, used-in/, docs/ and the part hard link; the "
            "assigned/ folder lists its BOM children; /bom lists the "
            "discovery entries), MPN/SPN rows, "
            "products/variants (a variant lists "
            "exactly one entry: its root revision), master data, and "
            "documents. 'list **' lists everything below the location in one "
            "table with a level column (only /parts and a revision's docs/"
            "are supported); 'list assignable' shows the assignable revisions "
            "of the current revision (cycle guard: ancestors + self "
            "excluded; already-assigned rows are marked with quantity, "
            "designators and the VARIANTS column (<product>/<variant> "
            "labels) - empty = all variants). Special case 'used-in': the "
            "targets are foreign BOM nodes, so its listing shows canonical "
            "full paths (the cd-able targets) in both modes."
        ),
        context="any",
    ),
]