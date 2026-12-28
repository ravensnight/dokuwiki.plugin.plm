"""The 'assign'/'remove' commands: BOM structure writes (round 3 write
commands, plan 2026-12-26 §assign/remove).

Both operate on the current revision as the BOM *parent*: `assign <node>`
upserts the child row (quantity, optional designators, optional variant
assignments), `remove <node>` deletes it. The API is `PUT
content/bom/<childRevId>` with `{parentId, quantity, variantIDs}` — the
same route the web UI uses.

Frozen semantics (verified against PlmMgrBOM::update, 2026-12-26/27):

- quantity > 0 = addChild upsert; the server preserves the designators
  when the key is absent, so a re-assign only changes what the flags say.
- The `variantIDs` key is ALWAYS present in the payload (the server reads
  it via direct subscript — a missing key is PHP warning noise):
  `--variants` given → the resolved id list (replace semantics on the
  server); absent → explicit `null`, never `[]` (an empty list is not
  null and would delete every existing plm_part_item_variant row).
- `remove` sends `{parentId, quantity: 0}` (the server's removeChild
  branch is `quantity <= 0`, never null).

The cycle guard is client-side via the assignable set: `assign <node>`
resolves `<node>` against exactly what `list assignable` shows (the
server excludes ancestors + self there), so assigning an ancestor or the
node itself fails with exit 3. `remove` resolves against the current
children (`model.find_bom_node`, composite segment or numeric id).
"""

from ..location import composite_segment
from ..session import (
    _put_with_confirm,
    _refresh_resolved,
    _require_revision,
    emit,
)
from .command import Command
from .errors import NotFoundError, UsageError


def _node_label(node):
    """The composite display segment of a BOM node payload ('<ipn> - <tag>')."""
    return composite_segment(
        str(node.get("part_ipn") or "?"), str(node.get("revisionTag") or "?")
    )


def _candidates(nodes):
    return ", ".join(
        "%s (id %s)" % (_node_label(n), n.get("id")) for n in nodes
    ) or "-"


def _find_assignable(rows, seg):
    """Resolve one node against the assignable set (composite segment
    casefolded, numeric revision id as fallback). Membership IS the cycle
    guard: the server's assignable listing excludes ancestors + self, so
    an unknown segment here means 'not assignable (ancestor, self, or
    nonexistent)'."""
    hits = [
        r
        for r in rows
        if _node_label(r).casefold() == seg.casefold()
    ]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise NotFoundError(
            "node '%s' is ambiguous (candidates: %s)" % (seg, _candidates(hits))
        )
    if seg.isdigit():
        for r in rows:
            if str(r.get("id")) == seg:
                return r
    raise NotFoundError(
        "'%s' is not assignable to this BOM (ancestors and the node itself "
        "are excluded; candidates: %s)" % (seg, _candidates(rows)),
        "see 'list assignable' for the full candidate list",
    )


def _resolve_variant(model, name):
    """Variant name -> id (casefolded, global over all variants; the
    assign command does not know a product scope). Ambiguity and misses
    are NotFound-based errors with candidates."""
    variants = model.all_variants()
    hits = [
        v
        for v in variants
        if str(v.get("name") or "").casefold() == name.casefold()
    ]
    if len(hits) == 1:
        return hits[0].get("id")
    if len(hits) > 1:
        raise NotFoundError(
            "variant '%s' is ambiguous (candidates: %s)"
            % (
                name,
                ", ".join(
                    "%s (id %s)" % (v.get("name"), v.get("id")) for v in hits
                ),
            )
        )
    raise NotFoundError(
        "no variant named '%s' (known: %s)"
        % (
            name,
            ", ".join(str(v.get("name")) for v in variants) or "-",
        )
    )


def _parent_payload(sess):
    """The parent revision object of the BOM write (UsageError outside a
    revision context, NotFoundError without a resolved object)."""
    return _require_revision(sess)


def _parse_qty(flags):
    raw = flags.get("qty")
    if raw is None:
        # frozen design (plan 2026-12-26 §assign): quantity defaults to 1
        return 1
    if str(raw).strip() == "":
        raise UsageError("--qty needs a positive integer", "e.g. --qty 3")
    try:
        qty = int(str(raw).strip())
    except ValueError:
        raise UsageError(
            "--qty must be a positive integer (got '%s')" % raw,
            "e.g. --qty 3",
        )
    if qty < 1:
        raise UsageError(
            "--qty must be a positive integer (got %s)" % qty,
            "use 'remove <node>' to delete the child row",
        )
    return qty


def _parse_variants(model, flags):
    """--variants NAME[,NAME...] -> list of variant ids, or None when the
    flag is absent (the server then skips the variant processing and the
    existing assignments survive). An empty list is a usage error - it
    would be sent as `[]` semantics nowhere, but it signals a typo."""
    raw = flags.get("variants")
    if raw is None:
        return None
    names = [n.strip() for n in str(raw).split(",") if n.strip()]
    if not names:
        raise UsageError(
            "--variants needs at least one variant name",
            "e.g. --variants Euro,US",
        )
    return [_resolve_variant(model, n) for n in names]


def _parse_designators(flags):
    """--des D1,D2,... -> the joined designator string, or None when the
    flag is absent (the server preserves the existing designators)."""
    raw = flags.get("des")
    if raw is None:
        return None
    parts = [d.strip() for d in str(raw).split(",")]
    if not any(parts):
        raise UsageError(
            "--des needs at least one designator",
            "e.g. --des R1,R2 (omit the flag to keep the current designators)",
        )
    return ",".join(p for p in parts if p)


def cmd_assign(sess, args, flags):
    pal, model = sess.pal, sess.model
    if len(args) != 1:
        raise UsageError(
            "usage: assign <node> [--qty N] [--des D1,D2,...] "
            "[--variants NAME[,NAME...]]",
            "<node> is a BOM node under the current revision: the composite "
            "segment '<ipn> - <tag>' or the numeric revision id",
        )
    parent = _parent_payload(sess)
    parent_id = parent.get("id")
    seg = args[0]

    qty = _parse_qty(flags)
    designators = _parse_designators(flags)
    variant_ids = _parse_variants(model, flags)

    # Cycle guard + node resolution: the node must be in the assignable
    # set (the server excludes ancestors + self from that listing).
    node = _find_assignable(model.assignable(parent_id), seg)
    child_id = node.get("id")
    if child_id is None:
        raise NotFoundError("the assignable node '%s' has no revision id" % seg)

    payload = {
        "parentId": parent_id,
        "quantity": qty,
        # Decision 3 (plan 2026-12-26): the key is always present - the
        # server reads it via direct subscript; null (never []) when no
        # --variants was given, so the server skips the variant
        # processing and the existing assignments survive.
        "variantIDs": variant_ids,
    }
    if designators is not None:
        payload["designators"] = designators

    _put_with_confirm(sess, "content/bom/%s" % child_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = pal.green("assigned ") + pal.blue(_node_label(node)) + pal.green(
        " to "
    ) + pal.blue(_node_label(parent)) + pal.dim(
        "  qty %s%s%s"
        % (
            qty,
            ", designators: %s" % designators if designators else "",
            ", variants: %s" % ", ".join(str(v) for v in variant_ids)
            if variant_ids
            else "",
        )
    )
    emit(sess, text, json_data=payload)


def cmd_remove(sess, args, flags):
    pal, model = sess.pal, sess.model
    if len(args) != 1:
        raise UsageError(
            "usage: remove <node>",
            "<node> is a BOM child of the current revision: the composite "
            "segment '<ipn> - <tag>' or the numeric revision id",
        )
    parent = _parent_payload(sess)
    parent_id = parent.get("id")
    seg = args[0]

    # The node must be a current child (find_bom_node: composite segment
    # or numeric id, NotFound with candidates on a miss).
    node = model.find_bom_node(parent_id, None, seg)
    child_id = node.get("id")
    if child_id is None:
        raise NotFoundError("the BOM child '%s' has no revision id" % seg)

    payload = {
        "parentId": parent_id,
        "quantity": 0,
        # Same rule as assign: the key is always present; null skips the
        # variant processing (removeChild already deleted the row).
        "variantIDs": None,
    }
    _put_with_confirm(sess, "content/bom/%s" % child_id, payload)
    model.client.clear_caches()
    _refresh_resolved(sess)

    text = pal.green("removed ") + pal.blue(_node_label(node)) + pal.green(
        " from "
    ) + pal.blue(_node_label(parent))
    emit(sess, text, json_data=payload)


COMMANDS = [
    Command(
        name="assign",
        handler=cmd_assign,
        description="assign a revision to the current revision's BOM (upsert)",
        usage="assign <node> [--qty N] [--des D1,D2,...] [--variants NAME[,NAME...]]",
        # flag names carry NO leading dashes (parse_flags strips "--" from
        # the token before the specs lookup; see cmd/local.py, cmd/tree.py)
        flags=(("qty", True, None), ("des", True, None), ("variants", True, None)),
        path_first=True,
        write=True,
        context="revision",
        example="assign RES-10k-0402 - Rev. A --qty 2 --des R1,R2",
        detail=(
            "Upserts a BOM child of the current revision (quantity defaults "
            "to 1; --qty must be a positive integer). <node> is resolved "
            "against exactly the 'list assignable' candidates - ancestors "
            "and the node itself are excluded (cycle guard, exit 3 on a "
            "miss). --des replaces the designator list (omit it to keep "
            "the current ones); --variants takes comma-separated variant "
            "names and replaces the node's variant assignments (omit it to "
            "keep the current ones)."
        ),
    ),
    Command(
        name="remove",
        handler=cmd_remove,
        description="remove a child from the current revision's BOM",
        usage="remove <node>",
        path_first=True,
        write=True,
        context="revision",
        example="remove RES-10k-0402 - Rev. A",
        detail=(
            "Removes a BOM child from the current revision (the server's "
            "removeChild branch). <node> is resolved against the current "
            "children of the revision: the composite segment "
            "'<ipn> - <tag>' or the numeric revision id."
        ),
    ),
]