"""The 'get' command: the data of the current location. Human-readable by
default (key-value for single objects, a count line for collections - use
'list' for tables), raw JSON with --json."""

import json

from .. import contexts
from ..contexts.shared import _resolve_target
from ..session import emit
from .command import Command
from .errors import NotFoundError, UsageError
from ..display import kv_table
from ..fields import EDITABLE_FIELDS, EDGE_FIELDS


def _current_json(sess):
    """The full JSON object for the current location (the context modules
    own the per-kind data — plan 2026-12-30 Phase A; this function keeps
    the supported-kind set and the rendering in cmd_get/_human)."""
    kind = sess.location.kind
    if kind in ("root", "parts", "category"):
        # the workspaces context owns these (contexts/workspaces.py current_json)
        return contexts.for_kind(kind).current_json(sess)
    if kind in ("part", "rev-part", "mparts", "mpn"):
        # the part context owns these (contexts/part.py current_json;
        # rev-part is the <rev>/part hard link - the part object itself)
        return contexts.for_kind(kind).current_json(sess)
    if kind in ("revision", "assigned", "assignable"):
        # the revision context owns these (contexts/revision.py
        # current_json — the same unified revision object in every tree)
        return contexts.for_kind(kind).current_json(sess)
    if kind in ("products", "product", "variant"):
        # the product context owns these (contexts/product.py current_json)
        return contexts.for_kind(kind).current_json(sess)
    if kind in ("sparts", "spn"):
        # the supplier context owns these (contexts/supplier.py current_json)
        return contexts.for_kind(kind).current_json(sess)
    if kind in ("docs", "docs-cat", "document"):
        # the document context owns these (contexts/document.py current_json)
        return contexts.for_kind(kind).current_json(sess)
    if kind == "used-in":
        return contexts.for_kind(kind).current_json(sess)
    if kind in ("masterdata-entry", "masterdata-sub"):
        # the masterdata context owns these (contexts/masterdata.py current_json)
        return contexts.for_kind(kind).current_json(sess)
    raise UsageError("get is not supported here")


def _human(sess, data):
    """A human-readable line for the current location. Single objects get
    a key-value table, collections a count line (the tables live in
    'list')."""
    pal, loc = sess.pal, sess.location
    if isinstance(data, dict):
        keys = [
            k
            for k in (
                "id",
                "ipn",
                "part_ipn",
                "description",
                "part_description",
                "name",
                "revisionTag",
                "status",
                "rohsStatus",
                "reachStatus",
                "active",
                "sortorder",
                "composite",
                "rohsRequired",
                "reachRequired",
                "typeId",
                "manufacturer",
                "manufacturerName",
                "mpn",
                "spn",
                "url",
                "fileName",
                "mimeType",
                "size",
                "quantity",
                "designators",
                "variantIDs",
            )
            if data.get(k) not in (None, "", [])
        ]
        rows = [[k, data.get(k)] for k in keys]
        if not rows:
            return pal.dim("(empty)")
        # fields `set` can change render normally; the rest (id, inherited
        # names like part_ipn, derived fields like mimeType/size) are
        # inherited/read-only and get italicized. Kinds outside the map
        # (collections, master-data enums, …) render unchanged. On an edge
        # node the edge fields (quantity/designators/variantIDs) join the
        # editable set — they are settable there (plan 2026-12-30 §4.3).
        editable = EDITABLE_FIELDS.get(loc.kind)
        if editable is not None and (sess.resolved or {}).get("edge") is not None:
            editable = editable | EDGE_FIELDS
        if editable is None:
            return kv_table(pal, rows)
        return kv_table(
            pal, rows, italic_keys=[k for k in keys if k not in editable]
        )
    if isinstance(data, list):
        return "%d entries - run 'list' for the table" % len(data)
    return str(data)


def _get_target(sess, target):
    """`get <target>`: render the data of the TARGET location (the same
    peek swap as `ls <target>`, plan `2026-12-30-plm-cli-ls-targets`;
    restored in `finally`, so a failing target leaves the session
    untouched)."""
    loc, ctx = _resolve_target(sess, target)
    old_loc, old_ctx = sess.location, sess.resolved
    try:
        sess.location, sess.resolved = loc, ctx
        data = _current_json(sess)
        emit(sess, _human(sess, data), json_data=data)
    finally:
        sess.location, sess.resolved = old_loc, old_ctx


def cmd_get(sess, args, flags):
    data = _current_json(sess)
    if not args:
        emit(sess, _human(sess, data), json_data=data)
        return
    if isinstance(data, dict) and all(key in data for key in args):
        # field selection — fields-first: the field set is closed, so a
        # field name always wins over a target of the same name
        if len(args) == 1:
            value = data[args[0]]
            if isinstance(value, (dict, list)):
                print(json.dumps(value, indent=2, ensure_ascii=False))
            else:
                print(value)
        else:
            print(
                json.dumps(
                    {key: data[key] for key in args},
                    indent=2,
                    ensure_ascii=False,
                )
            )
        return
    if len(args) == 1:
        # a single non-field token: target mode (the `ls <target>` peek)
        try:
            _get_target(sess, args[0])
            return
        except (NotFoundError, UsageError):
            if isinstance(data, dict):
                raise UsageError(
                    "unknown field or target: '%s'" % args[0],
                    "available fields: %s — or pass a target path below "
                    "the current location (e.g. 'assigned', 'part')"
                    % ", ".join(sorted(data)),
                )
            raise UsageError(
                "field selection only works in single-object contexts "
                "(part, revision, category, product, variant, BOM edge, "
                "MPN/SPN row, document, master-data entry)",
                "or pass a target path (e.g. 'assigned', 'part')",
            )
    if not isinstance(data, dict):
        raise UsageError(
            "field selection only works in single-object contexts "
            "(part, revision, category, product, variant, BOM edge, "
            "MPN/SPN row, document, master-data entry)"
        )
    missing = [key for key in args if key not in data]
    raise UsageError(
        "unknown field(s): %s" % ", ".join(missing),
        "available: %s" % ", ".join(sorted(data)),
    )


COMMANDS = [
    Command(
        name="get",
        aliases=("attrs",),
        handler=cmd_get,
        description="show the data of the current location (JSON with --json)",
        usage="get [field ...] | get <target>",
        path_first=True,
        example="get  ...  get part_ipn description  ...  get assigned",
        detail=(
            "Without arguments: human-readable - a key-value table for "
            "single objects (part, revision, category, product, variant, "
            "BOM edge, MPN/SPN row, document, master-data entry) and a "
            "count line for "
            "collections (use 'list' for tables). With --json: the "
            "complete raw JSON object of the current location. With field "
            "names: only those fields (single-object contexts only).\n"
            "A single argument that is not a field of the current object "
            "is a TARGET: 'get <target>' renders the data of that "
            "location WITHOUT moving there (the same peek as "
            "'list <target>'; e.g. 'get assigned' or 'get part' below a "
            "revision). Field names win over targets (the field set is "
            "closed).\n"
            "In the key-value table, italic fields are inherited or "
            "read-only for the current object (id, part_ipn, mimeType, "
            "size, …); the normal-weight fields are the ones 'set' can "
            "change here."
        ),
        context="any",
    ),
]
