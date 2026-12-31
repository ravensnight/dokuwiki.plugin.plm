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

A revision is deleted GLOBALLY in every tree (plan 2026-12-30 §2.5): the
revision belongs to the part, not to a BOM edge — `delete` on an edge node
(`…/assigned/<seg>` or `…/used-in/<seg>`) removes the whole revision
(the confirm text warns; `remove <node>` from the parent detaches the
link instead). The `assigned`/`used-in` folders and the `<rev>/part`
hard link are not deletable objects.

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

Server-side cascade behaviour (verified 2026-12-31 against the plugin
source; SQLite foreign-key enforcement is OFF, so only the explicit PHP
cascades apply — plugin plan 2026-12-31-plm-delete-cascade):
- part  → all of its revisions are deleted first (PlmMgrParts::delete);
  with each revision its BOM links, documents and logo (rows AND stored
  files); the part's MPN rows (with their SPN rows) and substitute links
  go first as well.
- mpn   → its SPN rows are deleted first (PlmMgrPartManufacturer::delete).
- document → the stored file is removed with the row (PlmMgrDocuments).
- product → its variants (and their link rows) are deleted first
  (PlmMgrProducts::delete).
- company → the server REJECTS the delete while manufacturer/supplier
  links reference the company (PlmMgrCompanies::delete, exit 4).
- category / enums → the server does NOT cascade: parts in a deleted
  category are left behind (server behaviour; the CLI warns where the
  count is known).

After a successful delete: caches are cleared; when the current location
pointed at the deleted object (or below it) the location is rewritten to
a sensible parent ('location now: …', validated, no back-stack push —
frozen §6 AGENTS.md), otherwise the context is refreshed in place.
"""

from dataclasses import dataclass

from .. import contexts
from ..contexts.shared import _MD_SUB_KIND, _announce_move, _rewrite_location
from ..location import Location, ModelError, join_path
from ..session import (
    _delete_with_confirm,
    _refresh_resolved,
    emit,
)
from .command import Command
from .errors import UsageError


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
        note="deletes all of the part's revisions (with their BOM links, "
        "documents and logo), its MPN/SPN rows and substitute links",
    ),
    Kind(
        name="revision",
        target="the revision in ANY tree: /parts/<cat>/<ipn>/revs/<tag>, "
        "/bom/<seg>, /products/<name>/<variant>/<seg>, <rev>/assigned/"
        "<seg> or <rev>/used-in/<seg>",
        note="deletes the GLOBAL revision (it belongs to the part, not to a "
        "BOM edge) — standing on an edge node deletes the whole revision; "
        "'remove <node>' from the parent detaches the link instead",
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
        note="deletes the product's variants (and their link rows) first",
    ),
    Kind(
        name="variant",
        target="/products/<name>/<variant>",
        note="deletes only the variant",
    ),
    Kind(
        name="company",
        target="/masterdata/firms/<name>",
        note="REJECTED while manufacturer/supplier links reference the "
        "company — remove those rows first (exit 4 with the counts)",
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

# (_DELETE_ROUTE, _MD_SUB_KIND and the move helpers live in
# contexts/shared.py — imported above; the per-kind delete-info builders
# live in the context modules — see the dispatch section below.)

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


# -- dispatch ------------------------------------------------------------------
# The delete-info builders (they receive the resolved target location +
# context and build the Target — the object comes from the target context,
# model.resolve already resolved it, NotFound -> exit 3; the cascade
# counts and the fallback rewrite are computed there) live in the context
# modules (plan 2026-12-30 Phase A): lazy lookup via importlib, because
# the context modules load at runtime.
#
# - part / mpn / spn / document / revision -> their own context modules
#   (contexts/part.py, contexts/supplier.py, contexts/document.py,
#   contexts/revision.py) via contexts.for_kind.
# - product / variant -> contexts/product.py via contexts.for_kind.
# - the five master-data enums (category, company, company-type, status,
#   doc-category) -> contexts/masterdata.py via contexts.module: the
#   object kind follows from the TARGET location (a category object is
#   deletable through /parts/<cat>, where that location kind lives in the
#   workspaces context; a doc-category through a revision's docs/ folder,
#   where it lives in the document context) — masterdata.delete_info
#   derives the enum kind from the location itself.
_HANDLERS = {
    kind: (
        lambda sess, loc, tctx, _k=kind: contexts.for_kind(_k).delete_info(
            sess, loc, tctx
        )
    )
    for kind in (
        "part",
        "mpn",
        "spn",
        "document",
        "revision",
        "product",
        "variant",
    )
}
_HANDLERS.update(
    {
        name: (
            lambda sess, loc, tctx: contexts.module("masterdata").delete_info(
                sess, loc, tctx
            )
        )
        for name in (
            "category",
            "company",
            "company-type",
            "status",
            "doc-category",
        )
    }
)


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
        "Server cascades (verified 2026-12-31): a part delete removes all of "
        "its revisions (with their BOM links, documents and logo), its "
        "MPN/SPN rows and substitute links; an MPN delete removes its SPN "
        "rows; a document delete removes the stored file; a product delete "
        "removes its variants. A company delete is REJECTED while "
        "manufacturer/supplier links reference it. Parts in a deleted "
        "category are still left behind (no category cascade). Deleting the "
        "object of the current location (or one below it) moves you to a "
        "parent ('location now: …')."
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