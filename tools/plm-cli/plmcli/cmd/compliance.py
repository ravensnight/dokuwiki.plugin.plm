"""The 'compliance' / 'compliance set' command pair (RoHS/REACH status)."""

from ..commands import (
    Command,
    UsageError,
    _UNSET,
    _compliance_table,
    _put_with_confirm,
    _require_revision,
    emit,
)

COMPLIANCE_STATUSES = ("unknown", "auto_conform", "reviewed_conform", "non_conform")


def cmd_compliance(sess, args, flags):
    rev = _require_revision(sess)
    node = sess.resolved.get("bom_node") if sess.location.in_bom else None
    pal = sess.pal
    text = pal.bold("Compliance ") + pal.blue(
        "%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag"))
    )
    text += "\n" + _compliance_table(pal, sess.model, rev, node=node)
    if node is not None:
        text += "\n" + pal.dim(
            "calculated = aggregate over the BOM children of this node "
            "(only categories with the flag set count)"
        )
    emit(sess, text, json_data=dict(rev, node=node))


def cmd_compliance_set(sess, args, flags):
    if not args:
        raise UsageError("usage: compliance set <rohs|reach> [<status>] [--comment TEXT]")
    reg = args[0].lower()
    if reg not in ("rohs", "reach"):
        raise UsageError(
            "unknown regulation '%s'" % args[0], "valid: rohs, reach"
        )
    status = args[1].lower() if len(args) > 1 else None
    comment = flags.get("comment", _UNSET)
    if comment is None:
        comment = _UNSET  # flag default None means "not provided"
    if status is not None and status not in COMPLIANCE_STATUSES:
        raise UsageError(
            "invalid status '%s'" % status,
            "valid: %s" % ", ".join(COMPLIANCE_STATUSES),
        )
    rev = _require_revision(sess)
    existing_comment = (rev.get(reg + "Comment") or "").strip()
    new_comment = existing_comment
    if comment is not _UNSET:
        new_comment = str(comment).strip()
    if status in ("reviewed_conform", "non_conform") and not new_comment:
        raise UsageError(
            "status '%s' requires a comment" % status,
            "pass --comment TEXT (server-side rule)",
        )
    payload = {}
    if status is not None:
        payload[reg + "Status"] = status
    if comment is not _UNSET and new_comment != existing_comment:
        payload[reg + "Comment"] = new_comment
    if not payload:
        raise UsageError("nothing to change (status and comment already match)")

    result = _put_with_confirm(sess, "content/versions/%s" % rev.get("id"), payload)
    pal = sess.pal
    emit(
        sess,
        pal.green("updated ")
        + pal.blue("%s/%s" % (rev.get("part_ipn"), rev.get("revisionTag")))
        + ": "
        + ", ".join("%s=%s" % (k, v) for k, v in payload.items()),
        json_data=result,
    )


COMMANDS = [
    Command(
        name="compliance",
        handler=cmd_compliance,
        description="show RoHS/REACH status and comments",
        path_first=True,
        example="compliance",
        detail=(
            "Status and comment per regulation for the current revision, "
            "plus the category requirement flags. In a BOM context the "
            "calculated aggregate over the node's children is shown as well."
        ),
        context="revision",
    ),
    Command(
        name="compliance set",
        handler=cmd_compliance_set,
        description="change RoHS/REACH status and/or comment",
        usage="compliance set <rohs|reach> [<status>] [--comment TEXT]",
        path_first=True,
        write=True,
        example="compliance set rohs auto_conform --comment 'Mouser ROHS=Yes'",
        detail=(
            "Partial PUT to the revision. Status is one of: unknown, "
            "auto_conform, reviewed_conform, non_conform (client-side check "
            "with a clear error). reviewed_conform and non_conform require a "
            "comment (kept from the existing one when not given). Confirmed "
            "before the PUT in the interactive shell."
        ),
        flags=(("comment", True, None),),
        context="revision",
    ),
]
