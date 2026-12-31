"""The 'set' command: field-oriented attribute writes — plan
2026-12-31-plm-cli-set-fields (hard cut: the old subcommand grammar is
gone). Grammar:

  set [<target>] field=value [field=value ...]

- the field names are the names `get` reads (fields.EDITABLE_FIELDS /
  EDGE_FIELDS) — there are NO subcommands;
- a single bare token BEFORE the first field=value is an optional target,
  resolved exactly like `get <target>` (contexts/shared.py::_resolve_target:
  joined onto the current location, absolute wins). The session stays put
  (PEEK — restored in `finally`); a rename field in target mode only
  REPORTS the new path;
- values are single tokens — multi-word values must be quoted
  (description="10k resistor 1%").

The fields per kind (the `get` names):

  part     /parts/<cat>/<ipn>                description=<text> · ipn=<new> · categoryId=<name|id>
  revision <rev>  (any tree)                 revisionTag=<t> · status=<name|id> · rohsStatus=<s>
                                          · rohsComment=<c> · reachStatus=<s> · reachComment=<c>
                                          · logo=<file> (multipart POST, replaces)
  edge     <parent>/assigned/<child>       quantity=<n> · designators=<D1,D2> · variantIDs=<NAME,...>
                                          (in addition to the revision fields:
                                          the attributes of the unique BOM link
                                          you stand on)
  document …/revs/<tag>/docs/<cat>/<doc>   categoryId=<name|id> · fileName=<name>
  product  /products/<name>                description=<text> · name=<new>
  variant  /products/<prod>/<variant>      description=<text> · name=<new>
  mpn      /parts/<cat>/<ipn>/mparts/<mpn>  description=<text> · url=<url> · mpn=<new>
                                          · manufacturerId=<name|id> (or manufacturerName=<name>)
  masterdata-entry /masterdata/<sub>/<name>  name=<new> · description=<text> · active=0|1 · sortorder=<n>
                                          (part categories also: composite=0|1,
                                          rohsRequired=0|1, reachRequired=0|1;
                                          companies have no active/sortorder)

PUT semantics (verified against the plugin): the part, product and
company PUTs are NOT partial - the live object is GET-ted first and the
full payload is sent; the revision, document, variant, MPN and
master-data enum PUTs are partial (only the changed keys — the enum
services guard every field with isset(), the category service reads
`name` unguarded, so the live name rides along unchanged; the MPN PUT
always carries the (possibly unchanged) mpn number because the server
reads it unguarded and requires a non-empty value). revisionTag=/ipn=/
categoryId= (part), name= (product/variant/master-data entry) and mpn=
(MPN row) move the session to the new RAW path — in target mode the
session stays put and only 'new path: …' is reported; every successful
write clears the session caches (AGENTS.md §6).

`set` is NOT path_first anymore (the old first-positional-path form would
swallow a leading `field=value` token): the handler resolves the target
itself, so REPL and single-shot behave identically.

The per-kind logic lives in the context modules (plan 2026-12-30 Phase
A, commit 4): contexts/part.py (part, MPN), contexts/revision.py
(revision, BOM node), contexts/document.py (document),
contexts/product.py (product, variant) and contexts/masterdata.py
(master-data entry); this module keeps the grammar (target + field
parsing, the removed-form hints), the field validation and the COMMANDS
registry.
"""

from .. import contexts
from ..contexts.shared import _resolve_target
from ..fields import EDITABLE_FIELDS, EDGE_FIELDS
from .command import Command
from .errors import CommandError, UsageError


# -- grammar -----------------------------------------------------------------------


# The location kinds `set` applies to (the per-kind handlers live in the
# context modules; this set is the command's gate).
_SET_KINDS = frozenset(
    {
        "part",
        "mpn",  # part
        "revision",
        "assigned",
        "candidates",
        "used-in",  # revision (the folder kinds raise the "not settable"
        # UsageError in contexts/revision.py do_set)
        "document",  # document
        "product",
        "variant",  # product
        "masterdata-entry",  # masterdata
    }
)

_KIND_HINT = (
    "cd into a part (/parts/<cat>/<ipn>), a revision "
    "(…/revs/<tag>, /bom/<seg> or a BOM edge <parent>/assigned/<child>), "
    "a document (below a revision's docs/), a product or variant "
    "(/products…), an MPN row (/parts/<cat>/<ipn>/mparts/<mpn>) or a "
    "master-data entry (/masterdata/<sub>/<name>) first — or pass a "
    "target: set <path> field=value"
)

# The removed subcommand grammar (hard cut 2026-12-31): bare tokens that
# used to open a `set` call. When such a token fails to resolve as a
# target — or trails as a stray word — the error names the field form
# that replaces it instead of a bare "not found"/"quote your values".
_REMOVED_SUBS = {
    "rohs": "set rohsStatus=<status> [rohsComment=<comment>]",
    "reach": "set reachStatus=<status> [reachComment=<comment>]",
    "tag": "set revisionTag=<tag>",
    "status": "set status=<name|id>",
    "logo": "set logo=<file>",
    "desc": "set description=<text>",
    "qty": "set quantity=<n>",
    "designators": "set designators=<D1,D2,...>",
    "variants": "set variantIDs=<NAME,...>",
    "category": "set categoryId=<name|id>",
    "ipn": "set ipn=<new>",
    "company": "set manufacturerId=<name|id> (or manufacturerName=<name>)",
    "url": "set url=<url>",
    "mpn": "set mpn=<new>",
    "name": "set name=<new>",
    "fileName": "set fileName=<name>",
    "active": "set active=0|1",
    "sortorder": "set sortorder=<n>",
    "composite": "set composite=0|1",
    "rohsRequired": "set rohsRequired=0|1",
    "reachRequired": "set reachRequired=0|1",
}

# Renamed field keys (the old `set` vocabulary -> the `get` name that
# replaces it); attached to the unknown-field error.
_RENAMED_KEYS = {
    "tag": "revisionTag",
    "desc": "description",
    "comment": "rohsComment or reachComment",
    "category": "categoryId",
    "qty": "quantity",
    "variants": "variantIDs",
    "company": "manufacturerId (or manufacturerName)",
}


def _split_args(args):
    """Split the command line into (target, fields). The target is the
    bare token BEFORE the first field=value (there may be none); every
    `key=value` token is a field. A duplicate key, a stray bare word (an
    unquoted multi-word value) or the removed two-token subcommand forms
    are usage errors — the removed forms get their replacement hint."""
    target = None
    fields = {}
    for tok in args:
        if "=" in tok:
            key, _, value = tok.partition("=")
            if not key.strip():
                raise UsageError(
                    "field name must not be empty",
                    "e.g. set description=<text>",
                )
            if key in fields:
                raise UsageError("field '%s=' given twice" % key)
            fields[key] = value
        elif target is None and not fields:
            target = tok  # the target comes before the first field
        elif target is not None and target in _REMOVED_SUBS:
            raise UsageError(
                "'set %s …' is gone — the subcommands were replaced by "
                "fields" % target,
                _REMOVED_SUBS[target],
            )
        else:
            raise UsageError(
                "expected field=value, got '%s'" % tok,
                'quote multi-word values (e.g. '
                'description="10k resistor 1%")',
            )
    return target, fields


def _validate_fields(sess, fields):
    """Reject unknown field names before any network round. The field
    vocabulary is per kind: EDITABLE_FIELDS + the edge fields where an
    edge resolves + logo on revisions. Renamed old keys and the edge
    fields get their specific hint."""
    kind = sess.location.kind
    editable = EDITABLE_FIELDS.get(kind)
    if editable is None:
        return  # folder kinds: the context handler raises its own error
    allowed = set(editable)
    if sess.resolved.get("edge") is not None:
        allowed |= EDGE_FIELDS
    if kind == "revision":
        allowed.add("logo")
    valid = "valid fields: %s" % ", ".join(sorted(allowed))
    for key in fields:
        if key in allowed:
            continue
        if key in EDGE_FIELDS:
            raise UsageError(
                "unknown field '%s' for a %s" % (key, kind),
                "quantity/designators/variantIDs edit the BOM link — "
                "they need an edge context (<parent>/assigned/<child> or "
                "<child>/used-in/<parent>) — %s" % valid,
            )
        if key in _RENAMED_KEYS:
            raise UsageError(
                "unknown field '%s' for a %s" % (key, kind),
                "renamed: use '%s=' — %s"
                % (_RENAMED_KEYS[key], valid),
            )
        raise UsageError(
            "unknown field '%s' for a %s" % (key, kind), valid
        )


# -- dispatch -------------------------------------------------------------------


def cmd_set(sess, args, flags):
    if not args:
        raise UsageError("'set' needs at least one field=value", _USAGE_HINT)
    target, fields = _split_args(args)
    if not fields:
        raise UsageError("'set' needs at least one field=value", _USAGE_HINT)
    # Renamed keys get their hint regardless of location/kind (the old
    # names are valid nowhere) — before the kind gate, so `set tag=…`
    # from the root still explains the rename.
    for key in fields:
        if key in _RENAMED_KEYS:
            raise UsageError(
                "'%s' was renamed — use '%s=' instead"
                % (key, _RENAMED_KEYS[key]),
                _USAGE_HINT,
            )
    if target is not None:
        _set_target(sess, target, fields, flags)
    else:
        _set_current(sess, fields, flags)


def _set_current(sess, fields, flags):
    """`set field=value …` at the current location (the classic form)."""
    kind = sess.location.kind
    if kind not in _SET_KINDS:
        raise UsageError(
            "'set' does not apply to %s locations" % kind, _KIND_HINT
        )
    _validate_fields(sess, fields)
    contexts.for_kind(kind).do_set(sess, fields, flags)


def _set_target(sess, target, fields, flags):
    """`set <target> field=value …`: resolve the target like `get
    <target>` (PEEK — the session stays put and is restored in finally,
    a failing target leaves the session untouched). The removed
    subcommand tokens get their replacement hint when they fail to
    resolve (resolution FIRST, hint second — a real object named like an
    old subcommand is not blocked)."""
    try:
        loc, ctx = _resolve_target(sess, target)
    except CommandError:
        if target in _REMOVED_SUBS:
            raise UsageError(
                "'set %s …' is gone — the subcommands were replaced by "
                "fields" % target,
                _REMOVED_SUBS[target],
            )
        raise
    old_loc, old_ctx = sess.location, sess.resolved
    sess.location, sess.resolved = loc, ctx
    sess.target_peek = True
    try:
        kind = loc.kind
        if kind not in _SET_KINDS:
            raise UsageError(
                "'set' does not apply to %s locations" % kind, _KIND_HINT
            )
        _validate_fields(sess, fields)
        contexts.for_kind(kind).do_set(sess, fields, flags)
    finally:
        sess.location, sess.resolved = old_loc, old_ctx
        sess.target_peek = False


_USAGE_HINT = (
    "fields (the names `get` reads): "
    "part: description/ipn/categoryId · "
    "revision: revisionTag/status/rohsStatus/rohsComment/reachStatus/"
    "reachComment/logo · edge: quantity/designators/variantIDs · "
    "document: categoryId/fileName · product/variant: description/name · "
    "mpn: description/url/mpn/manufacturerId · "
    "master-data entry: name/description/active/sortorder "
    "(categories also composite/rohsRequired/reachRequired)"
)


COMMANDS = [
    Command(
        name="set",
        handler=cmd_set,
        description="change attributes of the current (or a target) part, "
        "revision, document, product, variant, BOM node, MPN row or "
        "master-data entry — field=value, the field names `get` reads",
        usage="set [<target>] field=value [field=value ...]",
        write=True,
        context="any",
        example=(
            'set description="10k resistor 1%"  ·  set ipn=NEW-IPN  ·  '
            'set revisionTag="Rev. B"  ·  set rohsStatus=reviewed_conform '
            "rohsComment=checked  ·  set logo=logo.png  ·  "
            "set name=Monitor-27  ·  set quantity=3  ·  "
            "set variantIDs=Euro,US  ·  set mpn=NEW-MPN  ·  "
            "set active=0  (at a master-data entry)  ·  "
            "set /parts/ASY/ASY-MC1210F rohsStatus=auto_conform  "
            "(a target — the session stays put)"
        ),
        detail=(
            "Changes attributes of the current object — or of a TARGET "
            "(`set <path> field=value`, resolved like `get <target>`: the "
            "session stays put, and a rename field only reports the new "
            "path instead of moving you).\n"
            "The fields are the names `get` reads — there are no "
            "subcommands anymore (hard cut 2026-12-31; the old forms "
            "error with a hint):\n"
            "  part     (parts/<cat>/<ipn>):        description=<text> · "
            "ipn=<new> · categoryId=<name|id>\n"
            "  revision (ANY tree: /parts/<cat>/<ipn>/revs/<tag>,\n"
            "            /bom/<seg>, /products/<name>/<variant>/<seg>):\n"
            "                                       revisionTag=<tag> · "
            "status=<name|id> · rohsStatus=<s> [rohsComment=<c>]\n"
            "                                       reachStatus=<s> "
            "[reachComment=<c>] · logo=<file>\n"
            "  document (…/docs/<cat>/<doc>):       categoryId=<name|id> · "
            "fileName=<name>\n"
            "  product  (/products/<name>):         description=<text> · "
            "name=<new>\n"
            "  variant  (/products/<prod>/<var>):   description=<text> · "
            "name=<new>\n"
            "  BOM edge (<parent>/assigned/<child>   or <child>/used-in/"
            "<parent>):\n"
            "                                       quantity=<n> · "
            "designators=<D1,D2,...> · variantIDs=<NAME,...>\n"
            "                                       (in addition to the "
            "revision fields — the edge fields need the edge context;\n"
            "                                       revision + edge fields "
            "in one call = one PUT each)\n"
            "  mpn      (…/mparts/<mpn>):           description=<text> · "
            "url=<url> · mpn=<new> · manufacturerId=<name|id> "
            "(or manufacturerName=<name>)\n"
            "  masterdata entry (/masterdata/<sub>/<name>):  description=<text> · "
            "name=<new> · active=0|1 · sortorder=<n>\n"
            "                                       (part categories also: "
            "composite=0|1 · rohsRequired=0|1 · reachRequired=0|1; "
            "companies have no active/sortorder)\n"
            "\n"
            "Values are single tokens — quote multi-word values "
            '(description="10k resistor 1%", revisionTag="Rev. B").\n'
            "Compliance statuses: unknown, auto_conform, reviewed_conform, "
            "non_conform - the last two require a comment (the server "
            "rejects them without, exit 4 with its message).\n"
            "Logo: set logo=<file> is a multipart POST (the one revision "
            "write that is not a PUT) - re-uploading replaces the current "
            "logo; the server accepts image extensions only. It cannot be "
            "combined with other fields.\n"
            "A revision tag must be non-empty and must not contain '/' (the "
            "server rejects it too). Categories cannot be cleared via the "
            "API - empty category values are rejected.\n"
            "Master-data entries: cd into the entry "
            "(/masterdata/<sub>/<name>) and set. name= renames the entry "
            "(a duplicate is rejected, exit 3) and moves you to the new "
            "path. The enum PUTs are partial (only the changed keys); the "
            "company PUT is not.\n"
            "BOM edges: the edge fields (quantity/designators/variantIDs) "
            "edit the UNIQUE link you stand on (<parent>/assigned/<child> "
            "or <child>/used-in/<parent>) — the old 'several parents → the "
            "path parent' rule is gone. quantity= must be >= 1 — "
            "quantity=0 would DELETE the BOM row (use 'remove <node>' for "
            "that). designators= with an empty value clears the column. "
            "variantIDs= replaces the node's variant assignments (at least "
            "one name; clearing all is not a set operation). The variantIDs "
            "key is always sent (null = keep the current assignments, "
            "never an empty list).\n"
            "MPN rows: the PUT always carries the (possibly unchanged) MPN "
            "number — the server requires it. url= with an empty value "
            "clears the URL; a non-empty URL must use http(s). MPN numbers "
            "are globally unique and a part may only carry one row per "
            "manufacturer — both are server-side checks (a duplicate is "
            "rejected, exit 4 with the server message).\n"
            "revisionTag=, ipn=, categoryId= (on a part), name= "
            "(product/variant/master-data entry) and mpn= (MPN row) move "
            "you to the new path ('location now: …') — in target mode the "
            "session stays put and only 'new path: …' is reported; the "
            "caches are cleared after every write."
        ),
    ),
]